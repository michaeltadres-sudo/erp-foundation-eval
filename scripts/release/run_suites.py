#!/usr/bin/env python3
"""run_suites.py: part (a) of the integration CI, the full regression.
The four existing workflows (paris-erp, paris-pos-api, paris-pos-ui, paris-audit) do not offer workflow_call and must not be edited, so each is
dispatched (workflow_dispatch) at the ref given in REF with its own input app_commit = TARGET: the app under test is the target commit, the tests are the
ones on REF (their rule: "tests always come from the branch head"). The script waits for the four runs, then reads every job's log and keeps the
RESULT / FAILED / CHECK summary lines. Output: JSON in OUT; exit 1 if any suite did not conclude success.
env: GH_TOKEN, REPO (owner/name), REF, TARGET, OUT, WAIT_MIN (default 230), SUITES (comma list of workflow files, default all four)"""
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time

REPO, REF, TARGET, OUT = (os.environ[k] for k in ("REPO", "REF", "TARGET", "OUT"))
WAIT = int(os.environ.get("WAIT_MIN", "230")) * 60
FILES = [f for f in os.environ.get("SUITES", "paris-erp.yml,paris-pos-api.yml,paris-pos-ui.yml,paris-audit.yml").split(",") if f]
HERE = os.path.dirname(os.path.abspath(__file__))


def gh(*args, stdin=None, check=True):
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True, input=stdin)
    if check and r.returncode:
        raise RuntimeError(f"gh api {' '.join(args)[:150]}: {(r.stderr or r.stdout)[:300]}")
    return r


def jget(path):
    return json.loads(gh(path).stdout)


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def parse_time(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))


res = {"repo": REPO, "ref": REF, "target_commit": TARGET, "suites": {}}
t0 = now() - datetime.timedelta(seconds=20)
claimed = set()
for f in FILES:
    entry = res["suites"][f] = {"workflow": f, "dispatched_at": None, "run_id": None}
    try:
        gh("-X", "POST", f"repos/{REPO}/actions/workflows/{f}/dispatches", "-f", f"ref={REF}", "-f", f"inputs[app_commit]={TARGET}")
        entry["dispatched_at"] = now().isoformat()
        print(f"INFO paris_release dispatched {f} at {REF} with app_commit={TARGET[:7]}", flush=True)
    except Exception as e:  # noqa: BLE001
        entry["error"] = str(e)
        print(f"CHECK paris_release suite_dispatch_{f}=FAIL expected=dispatched actual={str(e)[:200]}", flush=True)
    time.sleep(3)

# find the run ids
deadline = time.time() + 600
while time.time() < deadline and any(e.get("dispatched_at") and not e["run_id"] for e in res["suites"].values()):
    for f, e in res["suites"].items():
        if e["run_id"] or not e.get("dispatched_at"):
            continue
        runs = jget(f"repos/{REPO}/actions/workflows/{f}/runs?event=workflow_dispatch&branch={REF}&per_page=10")["workflow_runs"]
        for r in sorted(runs, key=lambda r: r["created_at"]):
            if r["id"] not in claimed and parse_time(r["created_at"]) >= t0:
                e["run_id"], e["url"] = r["id"], r["html_url"]
                claimed.add(r["id"])
                print(f"INFO paris_release {f}: run {r['id']} {r['html_url']}", flush=True)
                break
    time.sleep(10)

# wait
end = time.time() + WAIT
while time.time() < end:
    pending = []
    for f, e in res["suites"].items():
        if not e["run_id"]:
            continue
        r = jget(f"repos/{REPO}/actions/runs/{e['run_id']}")
        e.update({"status": r["status"], "conclusion": r["conclusion"], "head_sha": r["head_sha"], "created_at": r["created_at"], "updated_at": r["updated_at"]})
        if r["status"] != "completed":
            pending.append(f"{f}:{r['status']}")
    print(f"INFO paris_release waiting for {pending or 'nothing'} ({int((end - time.time()) / 60)} min left)", flush=True)
    if not pending:
        break
    time.sleep(120)

# jobs and logs
sys.path.insert(0, HERE)
for f, e in res["suites"].items():
    if not e["run_id"]:
        e.setdefault("conclusion", "not_dispatched")
        continue
    e["jobs"] = []
    for j in jget(f"repos/{REPO}/actions/runs/{e['run_id']}/jobs?per_page=100")["jobs"]:
        jd = {"job_id": j["id"], "name": j["name"], "status": j["status"], "conclusion": j["conclusion"],
              "failed_steps": [s["name"] for s in j.get("steps", []) if s.get("conclusion") == "failure"]}
        if j["status"] == "completed":
            with tempfile.NamedTemporaryFile("w+", suffix=".log", delete=False) as tmp:
                r = subprocess.run(["gh", "api", "--allow-escape-sequences", f"repos/{REPO}/actions/jobs/{j['id']}/logs"], stdout=tmp, stderr=subprocess.PIPE, text=True)
            if r.returncode == 0:
                out = subprocess.run([sys.executable, os.path.join(HERE, "collect_results.py"), tmp.name], capture_output=True, text=True)
                try:
                    jd["log_summary"] = list(json.loads(out.stdout).values())[0]
                except Exception:  # noqa: BLE001
                    jd["log_summary"] = {"error": "collect_results failed"}
            else:
                jd["log_summary"] = {"error": "log not readable: " + r.stderr[:200]}
            os.unlink(tmp.name)
        e["jobs"].append(jd)
    print(f"CHECK paris_release suite_{f.replace('.yml', '')}_conclusion={'PASS' if e.get('conclusion') == 'success' else 'FAIL'} expected=success actual={e.get('conclusion')} run={e['run_id']}", flush=True)
    for jd in e["jobs"]:
        ls = jd.get("log_summary", {})
        print(f"INFO paris_release   job {jd['job_id']} {jd['name']}: {jd['conclusion']}; RESULT lines: {ls.get('result')}; failed steps: {jd['failed_steps']}", flush=True)
res["all_success"] = all(e.get("conclusion") == "success" for e in res["suites"].values())
json.dump(res, open(OUT, "w"), indent=1)
sys.exit(0 if res["all_success"] else 1)
