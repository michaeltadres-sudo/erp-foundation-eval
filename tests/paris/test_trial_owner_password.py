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
    (srv / "pw_tty.sh").write_text((ROOT / "deploy/trial/pw_tty.sh").read_text())
    (srv / "set_owner_password.sh").write_text((ROOT / "deploy/trial/set_owner_password.sh").read_text())
    (srv / "fp_guard.sh").write_text((ROOT / "deploy/trial/fp_guard.sh").read_text())       # review of f2c11d2 M1: the tool's guard, next to it
    (t / "home" / "pw.sh").write_text((ROOT / "deploy/trial/owner_password.sh").read_text())
    (t / "home" / ".paris_trial_ip").write_text("10.1.2.3\n")
    (t / "bin" / "ssh").write_text(f'#!/bin/bash\necho "ARGV ssh $*" >> {t}/argv.log\ncd {t}/home && exec bash -c "${{@: -1}}"\n')   # runs the real remote command
    (t / "bin" / "docker").write_text(f'#!/bin/bash\necho "ARGV docker $*" >> {t}/argv.log\n'
                                      f'if [[ "$*" == *"cat > /tmp/paris_set_owner_pw_"* ]]; then cat > {t}/program.py; exit 0; fi\n'
                                      f'read -r line; printf "%s" "$line" > {t}/reached.txt; echo "OK lab.owner@test.example"\n')
    (t / "bin" / "id").write_text('#!/bin/bash\necho "ubuntu docker"\n')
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
    for f in ("owner_password.sh", "pw_tty.sh", "set_owner_password.sh", "bootstrap.sh", "trial_up.sh"):
        s = (ROOT / "deploy/trial" / f).read_text()
        assert "OWNER_START_PASSWORD" not in s and "TRIAL_OWNER_START" not in s
    s = (ROOT / "deploy/trial/owner_password.sh").read_text()
    assert "read -rs" in s and "BatchMode=yes" in s and "sg docker" not in s
    assert "read -rs" in (ROOT / "deploy/trial/pw_tty.sh").read_text()
    t = (ROOT / "deploy/trial/trial_up.sh").read_text()
    assert "TRIAL_SECRETS_STDIN\" = 1" not in t and 'grep -qx "owner password locked"' in t and "lab_state/owner_locked" in t and "snapshot.sh take" in t and "--data @-" in t


def test_the_server_prompt_over_ssh_t():
    """The main way: ssh -t ubuntu@<IP> paris-password. The prompt runs on the server's terminal (a pseudo terminal here)."""
    import pty
    import select
    import time
    t = _world()
    env = dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"], PARIS_DIR=str(t / "home" / "paris"))
    m, s = pty.openpty()
    proc = subprocess.Popen(["bash", str(t / "home/paris/deploy/trial/pw_tty.sh")], stdin=s, stdout=s, stderr=s, env=env, close_fds=True)
    os.close(s)
    out = b""
    for line in (PW, PW):
        time.sleep(0.5)
        os.write(m, (line + "\n").encode())
    end = time.time() + 20
    while time.time() < end and proc.poll() is None:
        r, _, _ = select.select([m], [], [], 0.2)
        if r:
            try:
                out += os.read(m, 4096)
            except OSError:
                break
    proc.wait(timeout=10)
    try:
        out += os.read(m, 65536)
    except OSError:
        pass
    text = out.decode(errors="ignore")
    assert proc.returncode == 0, text
    assert "اتغيّر" in text and PW not in text                          # hidden as he types, never echoed
    assert (t / "reached.txt").read_text() == PW
    assert PW not in (t / "argv.log").read_text()


def test_the_server_prompt_refuses_without_a_terminal():
    t = _world()
    env = dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"], PARIS_DIR=str(t / "home" / "paris"))
    p = subprocess.run(["bash", str(t / "home/paris/deploy/trial/pw_tty.sh")], input=f"{PW}\n{PW}\n", capture_output=True, text=True, env=env, timeout=30)
    assert p.returncode == 1 and "ssh -t" in p.stdout and not (t / "reached.txt").exists()


def test_the_lock_cleans_the_login_files():
    """trial_up.sh's cleanup step (run on a copy in the lab_up.sh format): no owner password, second-factor key or Administrator password left."""
    import json
    import re
    t = (ROOT / "deploy/trial/trial_up.sh").read_text()
    blocks = re.findall(r"python3 - <<'PY'\n(.*?)\nPY\n", t, re.S)
    clean = next(b for b in blocks if "password_note" in b)
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "lab_state").mkdir()
    (d / "lab_state/users.json").write_text(json.dumps({"owner": {"user": "lab.owner@test.example", "password": "OwnerLabPw-abc123XYZ"},
                                                        "cashier_br1": {"user": "c@test.example", "password": "CashPw-1234567"}}))
    (d / "DEMO_LOGIN.txt").write_text("PARIS lab\nOwner\n    user: lab.owner@test.example\n    password: OwnerLabPw-abc123XYZ\n\n"
                                      "Cashier BR1\n    user: c@test.example\n    password: CashPw-1234567\n\n"
                                      "Owner authenticator (for the passkey registration): add this setup key to the iPhone Passwords app\n"
                                      "(or any authenticator app), account lab.owner@test.example:\n    setup key: JBSWY3DPEHPK3PXPTOTPKEY\n"
                                      "    otpauth://totp/PARIS%20LAB:lab.owner%40test.example?secret=JBSWY3DPEHPK3PXPTOTPKEY&issuer=PARIS%20LAB\n\n"
                                      "Technical account (not for trying the program)\n    user: Administrator\n    password: AdminLabPw-zzz999\n")
    subprocess.run(["python3", "-c", clean], cwd=d, check=True, timeout=30)
    out = (d / "DEMO_LOGIN.txt").read_text() + (d / "lab_state/users.json").read_text()
    for secret in ("OwnerLabPw-abc123XYZ", "JBSWY3DPEHPK3PXPTOTPKEY", "AdminLabPw-zzz999"):
        assert secret not in out
    assert "CashPw-1234567" in out                                      # the other fake users keep their lab logins
