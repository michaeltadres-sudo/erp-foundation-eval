"""TRIAL-HOST (23 Dec): the one-time first-password page (deploy/trial/first_password). Runs the real service with a fake password tool.
What must hold: the number shown opens nothing by itself; only the browser session that shows the confirmed number gets the form; the
password reaches the tool only on standard input and nowhere else (no log, file, argument list); one success closes it for good; limits."""
import http.client
import os
import pathlib
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.parse

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SVC = ROOT / "deploy/trial/first_password/service.py"
CONFIRM = ROOT / "deploy/trial/first_password/fp_confirm.sh"
PW = "Phone-Chosen-pw-2026x"


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class World:
    def __init__(self, open_age=0, second_line=None, owner_done=False):
        self.t = pathlib.Path(tempfile.mkdtemp())
        self.state = self.t / "lab_state"
        self.state.mkdir()
        self.flag = self.t / "first-password-open"
        self.tok = "Tok_" + os.urandom(12).hex()
        self.flag.write_text(self.tok + "\n" + (second_line + "\n" if second_line is not None else ""))
        self.path = "/first-password/" + self.tok
        if open_age:
            old = time.time() - open_age
            os.utime(self.flag, (old, old))
        self.got = self.t / "got_stdin"
        self.argv = self.t / "argv"
        fake = self.t / "fake_set.sh"
        fake.write_text(f'#!/bin/bash\necho "$0 $*" >> {self.argv}\nIFS= read -r p; printf "%s" "$p" > {self.got}\necho "DONE: the owner password was changed (lab.owner)"\n')
        fake.chmod(0o755)
        # 24 Dec: the one fake cashier's tool, separate from the owner's (each records what reached it)
        self.cgot, self.cargv = self.t / "cashier_got_stdin", self.t / "cashier_argv"
        cfake = self.t / "fake_cashier_set.sh"
        cfake.write_text(f'#!/bin/bash\necho "$0 $*" >> {self.cargv}\nIFS= read -r p; printf "%s" "$p" > {self.cgot}\necho "DONE: the cashier password was changed"\n')
        cfake.chmod(0o755)
        if owner_done:
            (self.state / "owner_password_set").write_text("")
        self.port = _port()
        env = dict(os.environ, FP_PORT=str(self.port), FP_STATE=str(self.state), FP_OPEN_FLAG=str(self.flag), FP_SET_CMD=f"/bin/bash {fake}",
                   FP_INSECURE_COOKIE="1", FP_REPO=str(self.t), FP_DONE_MARK=str(self.state / "owner_password_set"),
                   FP_CASHIER_SET_CMD=f"/bin/bash {cfake}", FP_CASHIER_DONE_MARK=str(self.state / "cashier_password_set"))
        self.log = open(self.t / "service.log", "w")
        self.p = subprocess.Popen(["python3", "-I", str(SVC)], env=env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                break
            except OSError:
                if self.p.poll() is not None:
                    break
                time.sleep(0.1)

    def req(self, method, cookie=None, body=None, path=None):
        path = path or self.path
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {}
        if cookie:
            h["Cookie"] = f"fp_sid={cookie}"
        if body is not None:
            body = urllib.parse.urlencode(body)
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        text = r.read().decode()
        sc = r.getheader("Set-Cookie") or ""
        m = re.search(r"fp_sid=([^;]+)", sc)
        return r.status, text, (m.group(1) if m else None), r

    def new(self):
        code, text, cookie, r = self.req("GET")
        num = re.search(r'class="num">(\d{3}) (\d{3})<', text)
        return code, cookie, (num.group(1) + num.group(2)) if num else None, r

    def confirm(self, number):
        return subprocess.run(["bash", str(CONFIRM), number], env=dict(os.environ, FP_STATE=str(self.state)), capture_output=True, text=True, timeout=40)

    def csrf(self, text):
        return re.search(r'name="csrf" value="([^"]+)"', text).group(1)

    def stop(self):
        if self.p.poll() is None:
            self.p.terminate()
            self.p.wait(5)
        self.log.close()
        return (self.t / "service.log").read_text()


@pytest.fixture
def w():
    x = World()
    yield x
    x.stop()
    shutil.rmtree(x.t, ignore_errors=True)


def test_the_number_alone_opens_nothing_and_only_the_confirmed_session_gets_the_form(w):
    code, a, na, r = w.new()
    assert code == 200 and a and na and "HttpOnly" in r.getheader("Set-Cookie") and "SameSite=Lax" in r.getheader("Set-Cookie")
    assert 'dir="rtl"' in w.req("GET", a)[1] and 'name="p1"' not in w.req("GET", a)[1]
    code, b, nb, _r = w.new()
    assert nb != na                                                    # numbers are unique among live sessions
    assert w.req("POST", a, {"csrf": "x", "p1": PW, "p2": PW})[0] == 403   # not confirmed yet
    assert "NOT CONFIRMED" in w.confirm("000000" if na != "000000" and nb != "000000" else "999999").stdout
    assert "CONFIRMED" in w.confirm(na).stdout.split(":")[0]
    code, text, _c, _r = w.req("GET", a)
    assert 'name="p1"' in text and 'autocomplete="new-password"' in text
    # the other browser (b) does not get the form (its session ended), and while one session is confirmed nobody gets a new one
    code, text, c2, _r = w.req("GET", b)
    assert 'name="p1"' not in text and code == 429 and c2 is None
    code, text, c3, _r = w.req("GET")
    assert 'name="p1"' not in text and code == 429 and na not in text.replace(" ", "")


def test_the_password_goes_on_stdin_only_and_one_success_closes_it(w):
    code, a, na, _r = w.new()
    w.confirm(na)
    text = w.req("GET", a)[1]
    assert w.req("POST", a, {"csrf": "wrong", "p1": PW, "p2": PW})[0] == 403
    assert "مش زي بعض" in w.req("POST", a, {"csrf": w.csrf(text), "p1": PW, "p2": PW + "x"})[1]
    assert "12" in w.req("POST", a, {"csrf": w.csrf(text), "p1": "short", "p2": "short"})[1]
    assert not w.got.exists()
    code, text, _c, _r = w.req("POST", a, {"csrf": w.csrf(text), "p1": PW, "p2": PW})
    assert code == 200 and "اتغيّر" in text
    assert w.got.read_text() == PW and PW not in w.argv.read_text()
    assert (w.state / "owner_password_set").exists()
    for _ in range(50):
        if w.p.poll() is not None:
            break
        time.sleep(0.1)
    assert w.p.poll() is not None and not w.flag.exists()              # the service stopped and the route is closed
    log = w.stop()
    assert PW not in log and na not in log and a not in log
    for f in w.t.rglob("*"):
        if f.is_file() and f != w.got:
            assert PW not in f.read_text(errors="ignore"), f


def test_limits_and_closed_states(w):
    got = [w.new() for _ in range(3)]
    assert all(c == 200 for c, *_ in got)
    assert w.new()[0] == 429                                           # three live sessions at most
    assert w.req("GET", path="/first-password/other")[0] == 404       # the secret path only (review M1)
    assert w.req("GET", path="/first-password")[0] == 404
    assert w.req("GET", path="/login")[0] == 404


def test_closed_after_24_hours():
    x = World(open_age=25 * 3600)
    try:
        for _ in range(30):
            if x.p.poll() is not None:
                break
            time.sleep(0.1)
        assert x.p.poll() is not None                                  # nothing listens: the page is closed
    finally:
        x.stop()


def test_already_set_stays_closed():
    t = pathlib.Path(tempfile.mkdtemp())
    (t / "lab_state").mkdir()
    (t / "lab_state/owner_password_set").write_text("")
    (t / "flag").write_text("Tok_" + "a" * 24)
    env = dict(os.environ, FP_PORT=str(_port()), FP_STATE=str(t / "lab_state"), FP_OPEN_FLAG=str(t / "flag"), FP_SET_CMD="/bin/false",
               FP_DONE_MARK=str(t / "lab_state/owner_password_set"))
    p = subprocess.run(["python3", "-I", str(SVC)], env=env, capture_output=True, text=True, timeout=20)
    assert p.returncode == 0 and "not open" in p.stdout


def test_open_command_refuses_before_the_copy_is_locked_and_after_it_was_set():
    s = (ROOT / "deploy/trial/first_password/fp_open.sh").read_text()
    assert "owner_locked" in s and "password-set" in s and "/var/lib/paris-trial/open" in s and "token_urlsafe" in s
    caddy = (ROOT / "deploy/trial/Caddyfile.tmpl").read_text()
    assert caddy.index("@first_password") < caddy.index("@open file") and "try_files first-password-open" in caddy


def test_no_new_session_once_one_is_confirmed_and_a_double_tap_saves_once(w):
    code, a, na, _r = w.new()
    w.confirm(na)
    assert w.new()[0] == 429                                           # a confirmed session: nobody else may start
    text = w.req("GET", a)[1]
    import threading
    res = []
    th = [threading.Thread(target=lambda: res.append(w.req("POST", a, {"csrf": w.csrf(text), "p1": PW, "p2": PW})[0])) for _ in range(2)]
    [t.start() for t in th]
    [t.join() for t in th]
    assert sorted(res)[0] == 200 and w.argv.read_text().count("\n") == 1   # the tool ran once


def test_the_cookie_is_lax_so_a_tap_from_the_claude_app_keeps_it(w):
    code, a, na, r = w.new()
    assert "SameSite=Lax" in r.getheader("Set-Cookie")


# ---------------------------------------------------------------- 24 Dec: the same page for ONE fake cashier (sudo paris-cashier-password-open)
def _cashier_world(**kw):
    return World(second_line="cashier", **kw)


def test_cashier_page_names_the_one_fake_cashier_and_goes_to_the_cashier_tool_only():
    w = _cashier_world(owner_done=True)              # the owner already set his own: the cashier page still opens, the owner's stays closed
    try:
        code, a, na, _r = w.new()
        assert code == 200 and na and "الكاشير" in w.req("GET", a)[1]
        assert "CONFIRMED" in w.confirm(na).stdout.split(":")[0]
        text = w.req("GET", a)[1]
        assert 'value="lab.cashier.br1@test.example"' in text and "lab.owner@test.example" not in text
        code, text, _c, _r = w.req("POST", a, {"csrf": w.csrf(text), "p1": PW, "p2": PW})
        assert code == 200 and "اتغيّر" in text
        assert w.cgot.read_text() == PW and PW not in w.cargv.read_text()
        assert not w.got.exists() and not w.argv.exists()                        # the owner's tool was never called
        assert (w.state / "cashier_password_set").exists()
        for _ in range(50):
            if w.p.poll() is not None:
                break
            time.sleep(0.1)
        assert w.p.poll() is not None and not w.flag.exists()
        log = w.stop()
        assert PW not in log and na not in log
    finally:
        w.stop() if w.p.poll() is None else None
        shutil.rmtree(w.t, ignore_errors=True)


def test_cashier_page_needs_the_same_confirmation():
    w = _cashier_world()
    try:
        code, a, na, _r = w.new()
        assert 'name="p1"' not in w.req("GET", a)[1]
        assert w.req("POST", a, {"csrf": "x", "p1": PW, "p2": PW})[0] == 403
        code, b, nb, _r = w.new()
        assert nb != na and 'name="p1"' not in w.req("GET", b)[1]
        assert not w.cgot.exists()
    finally:
        w.stop()
        shutil.rmtree(w.t, ignore_errors=True)


def test_an_unknown_second_line_opens_nothing():
    for line in ("Cashier", "cashier_br2", "owner", "lab.cashier.br2@test.example"):
        w = World(second_line=line)
        try:
            for _ in range(30):
                if w.p.poll() is not None:
                    break
                time.sleep(0.1)
            assert w.p.poll() is not None, line                                     # not open: the service does not even listen
        finally:
            w.stop()
            shutil.rmtree(w.t, ignore_errors=True)


def test_the_owner_page_still_uses_the_owner_tool():
    w = World()
    try:
        code, a, na, _r = w.new()
        w.confirm(na)
        text = w.req("GET", a)[1]
        assert 'value="lab.owner@test.example"' in text and "lab.cashier" not in text
        w.req("POST", a, {"csrf": w.csrf(text), "p1": PW, "p2": PW})
        assert w.got.read_text() == PW and not w.cgot.exists() and not (w.state / "cashier_password_set").exists()
    finally:
        w.stop()
        shutil.rmtree(w.t, ignore_errors=True)


def test_cashier_open_command_and_sudo_rule():
    s = (ROOT / "deploy/trial/first_password/fp_open.sh").read_text()
    assert "--cashier) WHO=cashier" in s and "'%s\\ncashier\\n'" in s and 'rm -f "$FP/cashier-password-set"' in s
    setup = (ROOT / "deploy/trial/server_setup.sh").read_text()
    assert "fp_open.sh --cashier" in setup and "paris-cashier-password-open" in setup
    # the page's user may run exactly the two password tools as ubuntu, nothing else
    rules = re.findall(r"'(paris-fp [^']*)'", setup)
    assert rules == ["paris-fp ALL=(ubuntu) NOPASSWD: /usr/bin/bash /home/ubuntu/paris/deploy/trial/set_owner_password.sh",
                     "paris-fp ALL=(ubuntu) NOPASSWD: /usr/bin/bash /home/ubuntu/paris/deploy/trial/set_cashier_password.sh"], rules


def test_the_cashier_tool_names_one_fixed_user_with_the_cashier_role_only():
    s = (ROOT / "deploy/trial/set_cashier_password.sh").read_text()
    assert s.count('CASHIER = "lab.cashier.br1@test.example"') == 1 and '"$1"' not in s and "${1" not in s
    assert 'roles != {"PARIS Cashier"}' in s and "same_user(CASHIER, owner)" in s and "u.enabled" in s
    assert "IFS= read -r PW" in s and "echo \"$PW\"" not in s


# ---------------------------------------------------------------- review of 987859e (Low): the page's user may reach each tool only while it is its turn
def _tool_world():
    t = pathlib.Path(tempfile.mkdtemp())
    (t / "bin").mkdir()
    (t / "fp").mkdir()
    (t / "bin" / "docker").write_text(f'#!/bin/bash\necho "ARGV docker $*" >> {t}/docker.log\ncat > /dev/null\necho "OK lab.x@test.example"\n')
    (t / "bin" / "docker").chmod(0o755)
    return t


def _tool(t, name, sudo_user):
    env = dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"], FP_DIR=str(t / "fp"))
    if sudo_user:
        env["SUDO_USER"] = sudo_user
    else:
        env.pop("SUDO_USER", None)
    return subprocess.run(["bash", str(ROOT / "deploy/trial" / name)], input=PW + "\n", capture_output=True, text=True, env=env, timeout=30)


def test_the_page_user_cannot_set_the_owner_password_once_it_was_set():
    t = _tool_world()
    (t / "fp" / "password-set").write_text("")
    p = _tool(t, "set_owner_password.sh", "paris-fp")
    assert p.returncode == 2 and "REFUSED" in p.stdout and not (t / "docker.log").exists()
    p = _tool(t, "set_owner_password.sh", None)                 # the server thread itself (ubuntu, over SSH) still can
    assert p.returncode == 0 and "DONE" in p.stdout


def test_the_page_user_reaches_the_cashier_tool_only_while_the_cashier_page_is_open():
    t = _tool_world()
    p = _tool(t, "set_cashier_password.sh", "paris-fp")         # no page open
    assert p.returncode == 2 and "REFUSED" in p.stdout and not (t / "docker.log").exists()
    (t / "fp" / "first-password-open").write_text("Tok_" + "a" * 24 + "\n")      # the owner's page is open, not the cashier's
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2
    (t / "fp" / "first-password-open").write_text("Tok_" + "a" * 24 + "\ncashier\n")
    p = _tool(t, "set_cashier_password.sh", "paris-fp")
    assert p.returncode == 0 and "DONE" in p.stdout
    assert _tool(t, "set_cashier_password.sh", None).returncode == 0      # the server thread and the lab test still can
