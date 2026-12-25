"""TRIAL (review of f2c11d2, M2): an update that stops after the new program went into the containers must say so. trial_up.sh writes
lab_state/update_incomplete (the commit being installed) just before the first app goes in and removes it only at the end; every stop while it is
there says HALF-UPDATED and what to do; a start after a reboot reports it first. Runs the real trial_up.sh with fakes (docker, curl, the build,
the app copy). Also the reboot path's own check, which lives outside the checkout (bootstrap.sh puts the old commit back on disk after a stop)."""
import os
import pathlib
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _repo():
    r = pathlib.Path(tempfile.mkdtemp())
    for d in ("deploy/trial", "scripts", "lab", "trial", "bin", "lab_state", "apps/arabic_translations", "apps/paris_erp", "var"):
        (r / d).mkdir(parents=True)
    shutil.copy(ROOT / "deploy/trial/trial_up.sh", r / "deploy/trial/trial_up.sh")
    (r / "trial/TARGET").write_text("lab\n")
    (r / "trial/EXTRA_APPS").write_text("# test\nposawesome\nparis_erp\narabic_translations\n")
    (r / "apps/arabic_translations/pyproject.toml").write_text("")
    (r / "apps/paris_erp/pyproject.toml").write_text("")
    rev = next(ln for ln in (ROOT / "scripts/demo_up.sh").read_text().splitlines() if ln.startswith("SETUP_REV="))
    (r / "scripts/demo_up.sh").write_text(f"#!/bin/bash\n{rev}\necho 'READY (lab)'\n")
    (r / ".demo_ready").write_text(f"lab@{rev.split('=')[1]}\n")
    (r / "lab_state/owner_locked").write_text("")
    (r / "scripts/app_runtime.sh").write_text('#!/bin/bash\necho "$2" >> "$PARIS_TEST_APPS"\n[ "$2" = "${PARIS_TEST_FAIL_APP:-}" ] && { echo "fake: $2 failed"; exit 1; }\nexit 0\n')
    (r / "deploy/trial/topup.sh").write_text("#!/bin/bash\necho 'DONE: LAB_TOPUP {}'\n")
    (r / "lab/snapshot.sh").write_text("#!/bin/bash\nexit 0\n")
    (r / "bin/curl").write_text('#!/bin/bash\ncase "$*" in *api/method/ping*) echo pong;; *--data*) cat >/dev/null; printf 401;; *) printf 200;; esac\n')
    (r / "bin/docker").write_text('#!/bin/bash\n[[ "$*" == *backup* ]] && [ -n "${PARIS_TEST_FAIL_BACKUP:-}" ] && exit 1\nexit 0\n')
    for f in (r / "bin").iterdir():
        f.chmod(0o755)
    g = ["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(g + ["init", "-q"], check=True)
    subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "x"], check=True)
    head = subprocess.run(g + ["rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    return r, head


def _up(r, mode="--deploy", **env):
    e = dict(os.environ, PATH=f"{r}/bin:" + os.environ["PATH"], TRIAL_HOSTNAME="1-2-3-4.sslip.io", PARIS_OPEN_FLAG=str(r / "var/open"),
             PARIS_TEST_APPS=str(r / "apps.log"))
    e.update(env)
    return subprocess.run(["bash", str(r / "deploy/trial/trial_up.sh"), mode], cwd=r, env=e, capture_output=True, text=True, timeout=120)


MARK = "lab_state/update_incomplete"


def test_a_stop_after_paris_erp_went_in_says_half_updated_and_keeps_the_mark():
    r, head = _repo()
    p = _up(r, PARIS_TEST_FAIL_APP="arabic_translations")
    assert p.returncode == 1 and "STOP: the update of arabic_translations failed" in p.stdout
    assert "HALF-UPDATED" in p.stdout and "run the same update again" in p.stdout and "backup" in p.stdout, p.stdout
    assert (r / MARK).read_text().strip() == head
    assert (r / "apps.log").read_text().split() == ["paris_erp", "arabic_translations"]


def test_a_stop_in_the_first_app_copy_is_half_updated_too():
    r, head = _repo()
    p = _up(r, PARIS_TEST_FAIL_APP="paris_erp")
    assert p.returncode == 1 and "HALF-UPDATED" in p.stdout and (r / MARK).exists()


def test_a_stop_before_any_app_went_in_is_not_half_updated():
    r, _h = _repo()
    p = _up(r, PARIS_TEST_FAIL_BACKUP="1")
    assert p.returncode == 1 and "backup" in p.stdout and "HALF-UPDATED" not in p.stdout and not (r / MARK).exists()
    assert not (r / "apps.log").exists()


def test_a_good_update_removes_the_mark_in_the_lab_test_and_on_the_server():
    r, _h = _repo()
    p = _up(r, TRIAL_UPDATE_ONLY="1")
    assert p.returncode == 0 and "UPDATE DONE" in p.stdout and not (r / MARK).exists() and "HALF-UPDATED" not in p.stdout
    r, _h = _repo()
    p = _up(r)
    assert p.returncode == 0 and "DONE (--deploy)" in p.stdout and not (r / MARK).exists()


def test_after_a_half_update_the_next_stops_and_a_reboot_say_so_and_a_good_run_clears_it():
    r, head = _repo()
    _up(r, PARIS_TEST_FAIL_APP="arabic_translations")
    p = _up(r, PARIS_TEST_FAIL_BACKUP="1")                        # a later run that stops even before the apps: still half-updated
    assert p.returncode == 1 and "HALF-UPDATED" in p.stdout and (r / MARK).exists()
    p = _up(r, "--start")                                         # a reboot: the first line says so, and the mark stays
    first = [ln for ln in p.stdout.splitlines() if ln.startswith("[trial")][0]
    assert "HALF-UPDATED" in first and head in first and (r / MARK).exists(), p.stdout
    p = _up(r)                                                    # the same update again: done, the mark goes
    assert p.returncode == 0 and "DONE (--deploy)" in p.stdout and not (r / MARK).exists()


def test_a_rebuild_drops_the_mark():
    r, _h = _repo()
    _up(r, PARIS_TEST_FAIL_APP="arabic_translations")
    assert (r / MARK).exists()
    _up(r, "--rebuild")
    assert not (r / MARK).exists()


def test_the_reboot_check_outside_the_checkout_and_the_readme():
    setup = (ROOT / "deploy/trial/server_setup.sh").read_text()
    assert "/usr/local/sbin/paris-trial-half-check" in setup and "ExecStartPre=-/usr/local/sbin/paris-trial-half-check" in setup
    assert "lab_state/update_incomplete" in setup and "HALF-UPDATED" in setup
    up = (ROOT / "deploy/trial/trial_up.sh").read_text()
    # the mark is written before the first app goes in, and removed only after the end of a good update
    assert up.index(MARK) < up.index("bash scripts/app_runtime.sh apps/paris_erp paris_erp")
    assert up.rindex('rm -f "$HALF"') > up.index('say "DONE ($MODE)"') - 400
    readme = (ROOT / "deploy/trial/README.md").read_text()
    assert "if an update fails and the code is put back, the site stays on the holding page (safe)" not in readme
    assert "HALF-UPDATED" in readme


def test_the_check_script_itself_reports_the_mark(tmp_path):
    """The script server_setup.sh installs for the reboot unit (it runs whatever commit is on disk)."""
    setup = (ROOT / "deploy/trial/server_setup.sh").read_text()
    start = setup.index("cat > /usr/local/sbin/paris-trial-half-check <<'HALF'") + len("cat > /usr/local/sbin/paris-trial-half-check <<'HALF'\n")
    body = setup[start:setup.index("\nHALF\n", start)]
    s = tmp_path / "half.sh"
    s.write_text(body + "\n")
    (tmp_path / "lab_state").mkdir()
    p = subprocess.run(["sh", str(s)], cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert p.returncode == 0 and p.stdout == ""
    (tmp_path / "lab_state/update_incomplete").write_text("abc123\n")
    p = subprocess.run(["sh", str(s)], cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert p.returncode == 0 and "HALF-UPDATED" in p.stdout and "abc123" in p.stdout


def test_n3_the_rollback_steps_remove_the_marker_and_the_self_heal_case_is_written_down():
    """Review (25 Dec), N3: after a rollback by hand (backup + older commit) the marker would stay and every later stop would say HALF-UPDATED."""
    rm = "rm /home/ubuntu/paris/lab_state/update_incomplete"
    up = (ROOT / "deploy/trial/trial_up.sh").read_text()
    half = up[up.index("half_msg() {"):up.index("on_exit()")]
    assert "restore the backup" in half and rm in half and half.index("restore the backup") < half.index(rm)
    readme = (ROOT / "deploy/trial/README.md").read_text()
    head = readme[:readme.index("## What gets installed")]
    assert "Roll back" in head and rm in head and head.index("Roll back") < head.index(rm)
    m2 = readme[readme.index("- M2 HALF-UPDATED"):]
    assert rm in m2[:1500]
    assert "self-heal" in readme and "before the marker" in readme
    setup = (ROOT / "deploy/trial/server_setup.sh").read_text()
    chk = setup[setup.index("paris-trial-half-check <<'HALF'"):]
    assert rm in chk[:chk.index("\nHALF\n")]


def test_n3_a_stop_while_half_updated_names_the_marker_to_remove_after_a_rollback():
    r, _ = _repo()
    p = _up(r, PARIS_TEST_FAIL_APP="arabic_translations")
    assert p.returncode == 1 and "HALF-UPDATED" in p.stdout and "rm /home/ubuntu/paris/lab_state/update_incomplete" in p.stdout, p.stdout


def test_nit_the_top_up_comment_says_yesterday():
    up = (ROOT / "deploy/trial/trial_up.sh").read_text()
    line = next(ln for ln in up.splitlines() if "fake sales from the last fake day" in ln)
    assert "up to yesterday" in line and "up to today" not in line


def _reset_marks_block():
    s = (ROOT / "lab/reset.sh").read_text()
    start = s.index("  PT=${PARIS_TRIAL_STATE")
    return s[start:s.index("\n  fi\n", start) + len("\n  fi\n")]


def test_nit_a_lab_reset_says_the_pages_may_open_again_only_when_their_marks_went(tmp_path):
    body = 'say() { echo "$*"; }\n' + _reset_marks_block()
    sh = tmp_path / "marks.sh"
    sh.write_text(body)
    pt = tmp_path / "pt"
    for d in ("fp", "fp-used"):
        (pt / d).mkdir(parents=True)
    for f in ("fp/password-set", "fp/cashier-password-set", "fp-used/owner"):
        (pt / f).write_text("")
    p = subprocess.run(["bash", str(sh)], env=dict(os.environ, PARIS_TRIAL_STATE=str(pt)), capture_output=True, text=True, timeout=10)
    assert "may be opened again" in p.stdout and not (pt / "fp-used/owner").exists(), p.stdout
    (pt / "fp-used/owner").mkdir()                     # a mark that cannot be removed (a folder in its place: also fails as root)
    (pt / "fp-used/owner/x").write_text("")
    p = subprocess.run(["bash", str(sh)], env=dict(os.environ, PARIS_TRIAL_STATE=str(pt)), capture_output=True, text=True, timeout=10)
    assert "may be opened again" not in p.stdout and "could not" in p.stdout, p.stdout
