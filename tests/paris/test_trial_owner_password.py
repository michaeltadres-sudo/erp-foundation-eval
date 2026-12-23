"""TRIAL-HOST (23 Dec): the owner sets his trial password himself from his Oracle Cloud Shell (bash pw.sh). The password must never be on a
command line (process list), in a file or a log: it goes on standard input from his typing to the program's own password tool.
Run with fake ssh/docker/sg that record their arguments and what reaches the program."""
import os
import pathlib
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
PW = "Secret-Pass-123456-xyz"


def _world():
    t = pathlib.Path(tempfile.mkdtemp())
    (t / "bin").mkdir()
    srv = t / "home" / "paris" / "deploy" / "trial"
    srv.mkdir(parents=True)
    (srv / "set_owner_password.sh").write_text((ROOT / "deploy/trial/set_owner_password.sh").read_text())
    (t / "home" / "pw.sh").write_text((ROOT / "deploy/trial/owner_password.sh").read_text())
    (t / "home" / ".paris_trial_ip").write_text("10.1.2.3\n")
    (t / "bin" / "ssh").write_text(f'#!/bin/bash\necho "ARGV ssh $*" >> {t}/argv.log\ncd {t}/home && bash -c "cd paris && bash deploy/trial/set_owner_password.sh"\n')
    (t / "bin" / "docker").write_text(f'#!/bin/bash\necho "ARGV docker $*" >> {t}/argv.log\n'
                                      f'if [[ "$*" == *"cat > /tmp/paris_set_owner_pw.py"* ]]; then cat > {t}/program.py; exit 0; fi\n'
                                      f'read -r line; printf "%s" "$line" > {t}/reached.txt; echo "OK lab.owner@test.example"\n')
    (t / "bin" / "sg").write_text('#!/bin/bash\nshift; exec bash -c "$1"\n')
    for f in (t / "bin").iterdir():
        f.chmod(0o755)
    return t


def _run(t, first, second):
    env = dict(os.environ, HOME=str(t / "home"), PATH=f"{t}/bin:" + os.environ["PATH"])
    return subprocess.run(["bash", str(t / "home" / "pw.sh")], input=f"{first}\n{second}\n", capture_output=True, text=True, env=env, timeout=60)


def test_the_password_reaches_the_program_on_stdin_and_nowhere_else():
    t = _world()
    p = _run(t, PW, PW)
    assert p.returncode == 0 and "اتغيّر" in p.stdout
    assert (t / "reached.txt").read_text() == PW                      # the program's tool got exactly what he typed
    assert PW not in (t / "argv.log").read_text()                     # never on a command line (ps would show it)
    assert PW not in p.stdout + p.stderr                               # never echoed
    others = [f for f in t.rglob("*") if f.is_file() and f.name != "reached.txt" and PW in f.read_text(errors="ignore")]
    assert others == []                                               # in no file (the fake program's own record aside)
    assert PW not in (t / "program.py").read_text()                   # the program sent to the container holds no password


def test_refused_under_12_and_when_the_two_differ():
    t = _world()
    p = _run(t, "short", "short")
    assert p.returncode == 1 and "12" in p.stdout and not (t / "reached.txt").exists()
    p = _run(t, PW, PW + "x")
    assert p.returncode == 1 and not (t / "reached.txt").exists()


def test_the_server_side_also_refuses_under_12():
    t = _world()
    env = dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"])
    p = subprocess.run(["bash", str(t / "home/paris/deploy/trial/set_owner_password.sh")], input="short\n", capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 2 and "REFUSED" in p.stdout and not (t / "reached.txt").exists()


def test_no_secret_in_the_scripts_and_no_password_printed_by_the_setup():
    for f in ("owner_password.sh", "set_owner_password.sh", "bootstrap.sh", "trial_up.sh"):
        s = (ROOT / "deploy/trial" / f).read_text()
        assert "OWNER_START_PASSWORD" not in s and "TRIAL_OWNER_START" not in s
    s = (ROOT / "deploy/trial/owner_password.sh").read_text()
    assert "read -rs" in s and "BatchMode=yes" in s
