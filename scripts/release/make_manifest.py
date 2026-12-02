#!/usr/bin/env python3
"""make_manifest.py: part (d), the release-candidate manifest. Read-only on git and on the artifacts of the other jobs; writes JSON to $OUT.
env: TARGET PREVIOUS REPO RUN_ID EVENT REF ART OUT RC_LABEL FRAPPE_REF ERPNEXT_REF GH_TOKEN
ART holds the downloaded artifacts of the other jobs (one folder each, release-<job>/).
The manifest is written even when parts failed: every part carries its own status, and `verdict` lists what blocks the candidate."""
import datetime
import glob
import json
import os
import pathlib
import subprocess
import sys

E = os.environ
TARGET, PREVIOUS, REPO, RUN_ID = E["TARGET"], E.get("PREVIOUS", ""), E["REPO"], E["RUN_ID"]
ART, OUT = pathlib.Path(E["ART"]), E["OUT"]
HERE = pathlib.Path(__file__).resolve().parent
FRAPPE_REF, ERPNEXT_REF = E.get("FRAPPE_REF", "v16.60.2"), E.get("ERPNEXT_REF", "v16.60.0")


def run(*cmd, check=False):
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.stdout.strip() if (r.returncode == 0 or not check) else None


def jload(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except Exception:  # noqa: BLE001
        return default


def art(job, name):
    hits = glob.glob(str(ART / f"release-{job}" / name)) + glob.glob(str(ART / f"release-{job}" / "**" / name), recursive=True)
    return hits[0] if hits else None


def checks(job):
    p = art(job, "checks.tsv")
    out = []
    if p:
        for line in open(p, encoding="utf-8", errors="replace"):
            f = line.rstrip("\n").split("\t")
            if len(f) == 4:
                out.append({"name": f[0], "status": f[1], "expected": f[2], "actual": f[3]})
    return out


m = {"schema": 1, "kind": "paris-erp release candidate manifest", "rc_label": E.get("RC_LABEL") or f"RC-{TARGET[:7]}",
     "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "state": "Candidate (D-038): not verified until the independent review and the evidence below are read"}
subject = run("git", "log", "-1", "--format=%s", TARGET)
m["source"] = {"repository": f"https://github.com/{REPO}", "commit": TARGET, "subject": subject,
               "committed_at": run("git", "log", "-1", "--format=%cI", TARGET),
               "app_tree": run("git", "rev-parse", f"{TARGET}:apps/paris_erp"),
               "previous_commit": PREVIOUS or None,
               "commits_since_previous": int(run("git", "rev-list", "--count", f"{PREVIOUS}..{TARGET}") or 0) if PREVIOUS else None,
               "integration_ci": {"run_id": int(RUN_ID), "url": f"https://github.com/{REPO}/actions/runs/{RUN_ID}", "event": E.get("EVENT"), "ref": E.get("REF")}}
def fd_from_git():
    for line in (run("git", "show", f"{TARGET}:scripts/demo_up.sh") or "").splitlines():
        if line.strip().startswith("FD_COMMIT="):
            return line.strip().split("=", 1)[1][:40]


fdp = art("upgrade-rollback", "frappe_docker_commit.txt")
fd_commit = open(fdp).read().strip() if fdp else fd_from_git()
imgs = open(art("upgrade-rollback", "compose_images.txt")).read().split() if art("upgrade-rollback", "compose_images.txt") else None
bv = open(art("upgrade-rollback", "bench_version.txt")).read().split("\n") if art("upgrade-rollback", "bench_version.txt") else None
m["upstream_pins"] = {"frappe": FRAPPE_REF, "erpnext": ERPNEXT_REF, "erpnext_image": f"frappe/erpnext:{ERPNEXT_REF}", "frappe_docker_commit": fd_commit,
                      "compose_images_in_the_test_stack": imgs, "bench_version_seen_in_the_test_stack": [x for x in (bv or []) if x]}

# patches: list, with the commit that introduced each (git log)
pl = run(sys.executable, str(HERE / "patch_list.py"), TARGET, PREVIOUS or "")
m["patches"] = json.loads(pl) if pl else None
# site config keys
tmp = pathlib.Path("/tmp/manifest_app"); subprocess.run(f"rm -rf {tmp} && mkdir -p {tmp} && git archive {TARGET} apps/paris_erp | tar -x -C {tmp}", shell=True)
keys = run(sys.executable, str(HERE / "site_config_keys.py"), str(tmp / "apps" / "paris_erp"))
NOTES = {"admin_login_ips": "REQUIRED decision for production: addresses (one per entry) from which the Administrator account may sign in besides the server itself (OD-10, D-041). Empty = server loopback only. Read from site_config.json on every Administrator sign-in.",
         "paris_ci_mode": "TEST ONLY: enables fault injection in the CI suites. Must NOT be set in production.",
         "paris_stepup_window": "Optional: may only SHORTEN the owner step-up window (seconds); never above the app's cap.",
         "paris_stepup_ticket": "Optional: may only SHORTEN the step-up ticket life (seconds); never above the app's cap."}
m["required_site_config_keys"] = {"found_by": "scripts/release/site_config_keys.py (AST and regex over apps/paris_erp)", "keys": json.loads(keys) if keys else None,
                                  "notes": NOTES, "framework_keys_needed_by_any_site": ["encryption_key (created on first use; back it up with the site, a restore without it cannot decrypt stored secrets)", "db_name/db_password (created by bench new-site)", "host_name or the proxy host header"]}
m["fixtures_and_hooks"] = {"fixtures_hook": run("git", "show", f"{TARGET}:apps/paris_erp/paris_erp/hooks.py").split("fixtures =")[1].split("\n")[0].strip() if "fixtures =" in (run("git", "show", f"{TARGET}:apps/paris_erp/paris_erp/hooks.py") or "") else None,
                           "fixture_files": [x for x in run("git", "ls-tree", "-r", "--name-only", TARGET, "apps/paris_erp/paris_erp/fixtures").splitlines()]}

# suites (a)
reg = jload(art("regression", "regression.json") or "/nonexistent")
m["suites"] = reg or {"status": "NOT RUN or not collected (the regression job did not produce regression.json)"}

# upgrade / rollback (b, c)
uc = checks("upgrade-rollback")
smoke = jload(art("upgrade-rollback", "smoke_results.json") or "/nonexistent", {}) or {}
pre = jload(art("upgrade-rollback", "probe_pre.json") or "/nonexistent")
m["upgrade_test"] = {"previous_commit": PREVIOUS or None, "target_commit": TARGET,
                     "checks": [c for c in uc if c["name"].startswith(("backup", "upgrade", "patches", "smoke_target"))],
                     "smoke_logs": {k: v for k, v in smoke.items() if k.startswith("smoke_target")},
                     "probe_before": {"counts": (pre or {}).get("counts"), "paris": (pre or {}).get("paris"), "patches": (pre or {}).get("patches")},
                     "backup_sha256_and_size": (open(art("upgrade-rollback", "backup_sha256.txt")).read().strip() if art("upgrade-rollback", "backup_sha256.txt") else None)}
m["rollback_test"] = {"checks": [c for c in uc if c["name"].startswith(("rollback", "restore", "smoke_rollback"))],
                      "smoke_logs": {k: v for k, v in smoke.items() if k.startswith("smoke_rollback")}}
if not uc:
    m["upgrade_test"]["status"] = m["rollback_test"]["status"] = "NOT TESTED (no previous commit, or the job did not run)"

# image (e)
img = jload(art("rc-image", "rc_image.json") or "/nonexistent")
m["rc_image"] = img or {"built": False, "status": "NOT RUN or no result"}
m["rc_image"]["checks"] = checks("rc-image")

# jobs of this run
jobs = run("gh", "api", f"repos/{REPO}/actions/runs/{RUN_ID}/jobs?per_page=100")
m["integration_ci"] = {"jobs": [{"job_id": j["id"], "name": j["name"], "conclusion": j["conclusion"] or j["status"], "url": j["html_url"]} for j in (json.loads(jobs).get("jobs") or [])]} if jobs else None

# verdict
blocking = []
if reg:
    for f, e in (reg.get("suites") or {}).items():
        if e.get("conclusion") != "success":
            blocking.append(f"suite {f}: {e.get('conclusion')} (run {e.get('run_id')})")
else:
    blocking.append("regression: not run")
for c in uc:
    if c["status"] == "FAIL":
        blocking.append(f"check {c['name']}")
if PREVIOUS and not uc:
    blocking.append("upgrade/rollback: no checks recorded")
if not (img or {}).get("built"):
    blocking.append("rc image: not built")
m["verdict"] = {"ready_for_independent_review": not blocking, "blocking": blocking,
                "image_in_a_registry": bool((img or {}).get("pushed_ghcr")),
                "note": "READY means the machine evidence is complete and green. It does not replace the independent review report or Michael's approval (D-038, D-053); a finding recorded as open with the owner's awareness is decided by the lead, not by this file."}
json.dump(m, open(OUT, "w"), indent=1, ensure_ascii=False)
print(f"manifest written: {OUT} ({os.path.getsize(OUT)} bytes); ready_for_independent_review={m['verdict']['ready_for_independent_review']}; blocking={blocking}")
