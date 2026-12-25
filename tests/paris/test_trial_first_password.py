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
    def __init__(self, open_age=0, second_line=None, owner_done=False, env_extra=None):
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
        env.update(env_extra(self) if callable(env_extra) else (env_extra or {}))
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
    for d in ("fp-turn", "fp-used"):                 # review of f2c11d2 M1: root's turn and the tools' used marks (stand-ins in the test folder)
        (t / d).mkdir()
        (t / d).chmod(0o755)
    (t / "bin" / "docker").write_text(f'#!/bin/bash\necho "ARGV docker $*" >> {t}/docker.log\ncat > /dev/null\necho "OK lab.x@test.example"\n')
    (t / "bin" / "docker").chmod(0o755)
    # review N2 (25 Dec): the copy was locked (lab_state/owner_locked, ubuntu's) two days before any opening these tests make
    (t / "lab_state").mkdir()
    (t / "lab_state" / "owner_locked").write_text("")
    old = time.time() - 2 * 86400
    os.utime(t / "lab_state" / "owner_locked", (old, old))
    return t


def _tool(t, name, sudo_user, pw=PW, turn_uid=None):
    env = dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"], FP_DIR=str(t / "fp"), FP_TURN_DIR=str(t / "fp-turn"), FP_USED_DIR=str(t / "fp-used"),
               FP_TURN_UID=str(os.getuid() if turn_uid is None else turn_uid), FP_LOCKED_MARK=str(t / "lab_state" / "owner_locked"))
    if sudo_user:
        env["SUDO_USER"] = sudo_user
    else:
        env.pop("SUDO_USER", None)
    return subprocess.run(["bash", str(ROOT / "deploy/trial" / name)], input=pw + "\n", capture_output=True, text=True, env=env, timeout=30)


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
    _turn(t, "cashier", "Tok_" + "a" * 24)                       # review of f2c11d2 M1: and root's turn names this opening (fp_open.sh)
    p = _tool(t, "set_cashier_password.sh", "paris-fp")
    assert p.returncode == 0 and "DONE" in p.stdout
    assert _tool(t, "set_cashier_password.sh", None).returncode == 0      # the server thread and the lab test still can


# ---------------------------------------------------------------- review of f2c11d2, M1: the page's turn and its "used" marks are kept where the page's
# user cannot write. fp_open.sh (root) writes fp-turn/turn: whose page (owner|cashier), the opening id (sha256 of the link's random part) and the opening
# time. The two tools (as ubuntu, through sudo) refuse the page's user unless that turn names them, is younger than 24 hours, names the opening the open
# file shows, and was not used yet; after DONE they write the used mark in fp-used (ubuntu's). The page's own folder (fp) is the page user's: every
# test below tampers with it, and the tools must still refuse.
import hashlib  # noqa: E402

GUARD = ROOT / "deploy/trial/fp_guard.sh"


def _oid(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def _turn(t, who, tok, age=0):
    f = t / "fp-turn" / "turn"
    f.write_text(f"{who}\n{_oid(tok)}\n{int(time.time()) - age}\n")
    f.chmod(0o644)


def _open_page(t, who, age=0):
    """What `sudo paris-first-password-open [--cashier]` leaves behind: the page's open file and root's turn for this opening."""
    tok = "Tok_" + os.urandom(12).hex()
    (t / "fp" / "first-password-open").write_text(tok + "\n" + ("cashier\n" if who == "cashier" else ""))
    _turn(t, who, tok, age)
    return tok


def _ran(t):          # how many times a tool reached the program (each run sends its program to the container once, then runs it)
    return (t / "docker.log").read_text().count("cat > /tmp/paris_set_") if (t / "docker.log").exists() else 0


def test_m1_the_page_user_needs_roots_turn_for_the_owner_tool_whatever_its_own_folder_says():
    t = _tool_world()
    # the page's user wrote a fresh open file for the owner and holds no done mark: no turn from root, so no
    (t / "fp" / "first-password-open").write_text("Tok_" + "b" * 24 + "\n")
    p = _tool(t, "set_owner_password.sh", "paris-fp")
    assert p.returncode == 2 and "REFUSED" in p.stdout and _ran(t) == 0
    assert _tool(t, "set_owner_password.sh", None).returncode == 0      # the server's own admin path (ubuntu over SSH: paris-password) needs no turn
    assert list((t / "fp-used").iterdir()) == []                        # and leaves no used mark


def test_m1_the_owner_tool_works_once_per_opening_even_if_the_page_removes_its_done_mark():
    t = _tool_world()
    tok = _open_page(t, "owner")
    p = _tool(t, "set_owner_password.sh", "paris-fp")
    assert p.returncode == 0 and "DONE" in p.stdout and _ran(t) == 1
    assert (t / "fp-used" / f"owner-{_oid(tok)}").exists() and (t / "fp-used" / "owner").exists()
    assert not (t / "fp" / "password-set").exists()                     # the page's own mark is the page's business (display only)
    (t / "fp" / "first-password-open").write_text(tok + "\n")           # the page user touches its open file again: the 24-hour clock is root's
    p = _tool(t, "set_owner_password.sh", "paris-fp")
    assert p.returncode == 2 and "REFUSED" in p.stdout and _ran(t) == 1
    (t / "fp-used" / "owner").unlink()                                  # (a lab reset removes this one) the opening itself stays used
    assert _tool(t, "set_owner_password.sh", "paris-fp").returncode == 2 and _ran(t) == 1


def test_m1_a_turn_for_the_other_page_opens_neither_tool_for_the_wrong_target():
    t = _tool_world()
    tok = _open_page(t, "cashier")
    (t / "fp" / "first-password-open").write_text(tok + "\n")           # the page user drops the "cashier" line: the open file now says owner
    assert _tool(t, "set_owner_password.sh", "paris-fp").returncode == 2
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2      # and it no longer agrees with the turn
    tok = _open_page(t, "owner")
    (t / "fp" / "first-password-open").write_text(tok + "\ncashier\n")  # the page user writes "cashier" under the owner's opening
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2
    assert _tool(t, "set_owner_password.sh", "paris-fp").returncode == 2
    assert _ran(t) == 0


def test_m1_an_old_turn_stays_closed_even_when_the_page_touches_its_open_file():
    t = _tool_world()
    tok = _open_page(t, "cashier", age=25 * 3600)
    (t / "fp" / "first-password-open").write_text(tok + "\ncashier\n")   # a fresh modification time on the page user's file
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2
    _open_page(t, "owner", age=25 * 3600)
    assert _tool(t, "set_owner_password.sh", "paris-fp").returncode == 2
    _open_page(t, "owner", age=-3600)                                    # a time in the future is not a turn either
    assert _tool(t, "set_owner_password.sh", "paris-fp").returncode == 2
    assert _ran(t) == 0


def test_m1_a_turn_not_written_by_root_or_in_a_folder_others_may_write_is_no_turn():
    t = _tool_world()
    _open_page(t, "cashier")
    assert _tool(t, "set_cashier_password.sh", "paris-fp", turn_uid=os.getuid() + 4242).returncode == 2   # the file is not root's
    (t / "fp-turn").chmod(0o777)
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2                                 # the folder is not root's alone
    (t / "fp-turn").chmod(0o755)
    (t / "fp-turn" / "turn").chmod(0o666)
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2
    (t / "fp-turn" / "turn").chmod(0o644)
    (t / "fp-turn" / "turn").rename(t / "elsewhere")
    (t / "fp-turn" / "turn").symlink_to(t / "elsewhere")
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2                                 # a link is not the turn
    assert _ran(t) == 0


def test_m1_the_turn_and_the_open_file_must_name_the_same_opening():
    t = _tool_world()
    _open_page(t, "cashier")
    (t / "fp" / "first-password-open").write_text("Tok_" + "c" * 24 + "\ncashier\n")   # another link in the page user's file
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2
    (t / "fp" / "first-password-open").unlink()
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2
    assert _ran(t) == 0


def test_m1_the_cashier_tool_works_once_per_opening_and_again_for_a_new_opening():
    t = _tool_world()
    tok = _open_page(t, "cashier")
    p = _tool(t, "set_cashier_password.sh", "paris-fp")
    assert p.returncode == 0 and "DONE" in p.stdout and (t / "fp-used" / f"cashier-{_oid(tok)}").exists()
    (t / "fp" / "cashier-password-set").unlink(missing_ok=True)          # whatever the page user removes or rewrites in its own folder
    (t / "fp" / "first-password-open").write_text(tok + "\ncashier\n")
    p = _tool(t, "set_cashier_password.sh", "paris-fp")
    assert p.returncode == 2 and "REFUSED" in p.stdout and _ran(t) == 1
    _open_page(t, "cashier")                                              # root opens it again on purpose: a new opening, one more use
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 0 and _ran(t) == 2
    assert _tool(t, "set_cashier_password.sh", None).returncode == 0     # the lab and the server thread (not the page's user) need no turn


def test_m1_a_used_folder_the_tool_does_not_own_alone_refuses():
    t = _tool_world()
    _open_page(t, "cashier")
    (t / "fp-used").chmod(0o777)
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2
    (t / "fp-used").rmdir()
    (t / "fp" / "used").mkdir()
    (t / "fp-used").symlink_to(t / "fp" / "used")                         # a link into the page user's own folder
    assert _tool(t, "set_cashier_password.sh", "paris-fp").returncode == 2
    assert _ran(t) == 0


def test_m1_the_owners_page_turn_is_refused_once_his_password_was_set_through_the_page():
    t = _tool_world()
    _open_page(t, "owner")
    (t / "fp-used" / "owner").write_text("")                              # set through the page before (or migrated from fp/password-set)
    assert _tool(t, "set_owner_password.sh", "paris-fp").returncode == 2 and _ran(t) == 0


def test_m1_the_test_folders_are_ignored_for_the_ubuntu_user_and_the_tools_refuse_without_their_guard():
    g = GUARD.read_text()
    assert '"$(id -un)" != ubuntu' in g                                   # on the server (ubuntu) the fixed folders only, whatever the environment says
    for d in ("/var/lib/paris-trial/fp-turn", "/var/lib/paris-trial/fp-used", "/var/lib/paris-trial/fp"):
        assert d in g
    for name, who in (("set_owner_password.sh", "owner"), ("set_cashier_password.sh", "cashier")):
        s = (ROOT / "deploy/trial" / name).read_text()
        assert ". deploy/trial/fp_guard.sh || {" in s and f"fp_guard {who}" in s and "fp_mark_used" in s, name
        assert s.index(f"fp_guard {who}") < s.index("IFS= read -r PW") < s.index("fp_mark_used"), name
    t = _tool_world()                                                     # a copy of the tool without its guard file next to it refuses
    (t / "deploy/trial").mkdir(parents=True)
    shutil.copy(ROOT / "deploy/trial/set_cashier_password.sh", t / "deploy/trial/set_cashier_password.sh")
    env = dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"])
    env.pop("SUDO_USER", None)
    p = subprocess.run(["bash", str(t / "deploy/trial/set_cashier_password.sh")], input=PW + "\n", capture_output=True, text=True, env=env, timeout=30)
    assert p.returncode != 0 and _ran(t) == 0


def test_m1_root_writes_the_turn_and_the_folders_belong_to_root_and_ubuntu():
    setup = (ROOT / "deploy/trial/server_setup.sh").read_text()
    assert "install -d -o root -g root -m 755 /var/lib/paris-trial/fp-turn" in setup
    assert "install -d -o ubuntu -g ubuntu -m 755 /var/lib/paris-trial/fp-used" in setup
    assert "/var/lib/paris-trial/fp-used/owner" in setup                   # an owner password already set through the page stays closed after the update
    o = (ROOT / "deploy/trial/first_password/fp_open.sh").read_text()
    assert "mktemp /var/lib/paris-trial/fp-turn/" in o and 'mv -fT "$ttmp" "$TURN"' in o and "sha256sum" in o and "date +%s" in o
    assert '[ ! -e /var/lib/paris-trial/fp-used/owner ]' in o              # the owner's page stays closed once it was used
    assert o.index("systemctl stop paris-first-password") < o.index('mv -fT "$ttmp" "$TURN"') < o.index("systemctl start paris-first-password")
    unit = (ROOT / "deploy/trial/first_password/paris-first-password.service").read_text()
    assert "RuntimeMaxSec=86400" in unit                                   # systemd (root) ends the page after 24 hours whatever its own user does


# ---------------------------------------------------------------- review of f2c11d2, L5: the tools and the page read the open file by the same rule
OPEN_FILES = ["Tok_" + "a" * 24 + "\n", "Tok_" + "a" * 24 + "\ncashier\n", "Tok_" + "a" * 24 + "\n\n  cashier \n\n", "Tok_" + "a" * 24 + "\ncashier\nx\n",
              "Tok_" + "a" * 24 + "\nCashier\n", "Tok_" + "a" * 24 + "\nowner\n", "Tok_" + "a" * 24 + "\nx\ncashier\n", "Tok_" + "a" * 24 + "\r\ncashier\r\n",
              "Tok_" + "a" * 24 + "\ncashier_br2\n", "Tok_" + "a" * 24 + "\n\n\n", ""]


def test_l5_the_tools_and_the_page_read_the_open_file_the_same_way():
    import importlib.util
    t = pathlib.Path(tempfile.mkdtemp())
    f = t / "first-password-open"
    os.environ["FP_OPEN_FLAG"] = str(f)
    try:
        spec = importlib.util.spec_from_file_location("fp_service_parity", SVC)
        svc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(svc)
    finally:
        os.environ.pop("FP_OPEN_FLAG", None)
    for content in OPEN_FILES + [None]:
        if content is None:
            f.unlink(missing_ok=True)
        else:
            f.write_text(content)
        want = svc.target()
        want = None if want is None else ("cashier" if want is svc.TARGETS["cashier"] else "owner")
        b = subprocess.run(["bash", "-c", f'FPD={t}; . {GUARD}; fp_open_target || echo NONE'], capture_output=True, text=True, timeout=10)
        got = b.stdout.strip()
        assert (None if got == "NONE" else got) == want, (content, got, want)


# ---------------------------------------------------------------- review of f2c11d2, L5: the page also follows root's turn, when there is one
def _turn_env(who, age=0, tok_of=None):
    def make(w):
        tok = tok_of or w.tok
        (w.t / "turn").write_text(f"{who}\n{_oid(tok)}\n{int(time.time()) - age}\n")
        return {"FP_TURN": str(w.t / "turn")}
    return make


def _closes(w):
    for _ in range(40):
        if w.p.poll() is not None:
            return True
        time.sleep(0.1)
    return False


def test_l5_the_page_opens_when_roots_turn_agrees():
    w = World(second_line="cashier", env_extra=_turn_env("cashier"))
    try:
        code, a, na, _r = w.new()
        assert code == 200 and na
    finally:
        w.stop()
        shutil.rmtree(w.t, ignore_errors=True)


def test_l5_the_page_stays_closed_when_roots_turn_disagrees():
    for kw, env in ((dict(second_line="cashier"), _turn_env("owner")), (dict(), _turn_env("cashier")),
                    (dict(second_line="cashier"), _turn_env("cashier", age=25 * 3600)),
                    (dict(second_line="cashier"), _turn_env("cashier", tok_of="Tok_" + "z" * 24))):
        w = World(env_extra=env, **kw)
        try:
            assert _closes(w), kw
        finally:
            w.stop()
            shutil.rmtree(w.t, ignore_errors=True)


# ---------------------------------------------------------------- review of f2c11d2, L6: control characters and the cashier's closing words
def test_l6_a_password_with_a_nul_or_another_control_character_is_refused_not_cut(w):
    code, a, na, _r = w.new()
    w.confirm(na)
    text = w.req("GET", a)[1]
    for bad in (PW + "\x00", PW[:6] + "\x00" + PW[6:], PW + "\t", PW + "\x7f", PW + "\x1b"):
        code, body, _c, _r = w.req("POST", a, {"csrf": w.csrf(text), "p1": bad, "p2": bad})
        assert code == 200 and "مش مسموح" in body, repr(bad)
    assert not w.got.exists() and not w.argv.exists()


def test_l6_the_tools_refuse_a_control_character_too():
    t = _tool_world()
    for name in ("set_owner_password.sh", "set_cashier_password.sh"):
        p = _tool(t, name, None, pw=PW + "\t")
        assert p.returncode == 2 and "REFUSED" in p.stdout, name
    assert _ran(t) == 0


def test_l6_the_cashier_success_page_does_not_say_it_never_opens_again():
    w = _cashier_world()
    try:
        code, a, na, _r = w.new()
        w.confirm(na)
        text = w.req("GET", a)[1]
        code, text, _c, _r = w.req("POST", a, {"csrf": w.csrf(text), "p1": PW, "p2": PW})
        assert code == 200 and "اتغيّر" in text and "مش هتفتح تاني" not in text and "لينك جديد" in text
    finally:
        w.stop()
        shutil.rmtree(w.t, ignore_errors=True)


def test_l6_the_owner_success_page_still_says_it_is_closed_for_good(w):
    code, a, na, _r = w.new()
    w.confirm(na)
    text = w.req("GET", a)[1]
    code, text, _c, _r = w.req("POST", a, {"csrf": w.csrf(text), "p1": PW, "p2": PW})
    assert code == 200 and "مش هتفتح تاني" in text


# ---------------------------------------------------------------- review of the trial first-password page (25 Dec), N1: the opening is claimed BEFORE the
# program is reached. A run killed after the program saved but before the used mark was written must not leave the opening usable a second time. The
# claim is taken back only when the run ends cleanly with a FAILED line from the program, or "the program is not running".
import signal  # noqa: E402


def _docker(t, body):
    (t / "bin" / "docker").write_text(f'#!/bin/bash\necho "ARGV docker $*" >> {t}/docker.log\n' + body)
    (t / "bin" / "docker").chmod(0o755)


RUN_STEP = 'if [[ "$*" == *env/bin/python* ]]; then cat > /dev/null; '
OK_DOCKER = 'cat > /dev/null\necho "OK lab.x@test.example"\n'


def _killed_mid_run(t, name):
    _docker(t, RUN_STEP + 'echo "OK lab.x@test.example"; sleep 60; exit 0; fi\ncat > /dev/null\n')     # the program saved, then the tool is killed
    env = dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"], FP_DIR=str(t / "fp"), FP_TURN_DIR=str(t / "fp-turn"), FP_USED_DIR=str(t / "fp-used"),
               FP_TURN_UID=str(os.getuid()), FP_LOCKED_MARK=str(t / "lab_state" / "owner_locked"), SUDO_USER="paris-fp")
    p = subprocess.Popen(["bash", str(ROOT / "deploy/trial" / name)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=env, start_new_session=True)
    p.stdin.write((PW + "\n").encode())
    p.stdin.close()
    for _ in range(200):
        if (t / "docker.log").exists() and "env/bin/python" in (t / "docker.log").read_text():
            break
        time.sleep(0.05)
    else:
        os.killpg(p.pid, signal.SIGKILL)
        raise AssertionError("the tool never reached the program")
    time.sleep(0.3)
    os.killpg(p.pid, signal.SIGKILL)               # the whole run (the tool and its docker step) dies: no line after the program's answer
    p.wait(timeout=10)
    out = p.stdout.read().decode()
    assert "DONE" not in out
    _docker(t, OK_DOCKER)


def test_n1_a_cashier_run_killed_after_the_program_saved_leaves_its_opening_used():
    t = _tool_world()
    tok = _open_page(t, "cashier")
    _killed_mid_run(t, "set_cashier_password.sh")
    assert (t / "fp-used" / f"cashier-{_oid(tok)}").exists()              # claimed before the program was reached
    p = _tool(t, "set_cashier_password.sh", "paris-fp")
    assert p.returncode == 2 and "REFUSED" in p.stdout and "already used" in p.stdout and _ran(t) == 1, p.stdout


def test_n1_an_owner_run_killed_after_the_program_saved_leaves_his_page_closed():
    t = _tool_world()
    tok = _open_page(t, "owner")
    _killed_mid_run(t, "set_owner_password.sh")
    assert (t / "fp-used" / f"owner-{_oid(tok)}").exists() and (t / "fp-used" / "owner").exists()
    p = _tool(t, "set_owner_password.sh", "paris-fp")
    assert p.returncode == 2 and "REFUSED" in p.stdout and _ran(t) == 1, p.stdout
    (t / "fp-used" / "owner").unlink()                                    # even without his done mark, this opening itself stays used
    p = _tool(t, "set_owner_password.sh", "paris-fp")
    assert p.returncode == 2 and "already used" in p.stdout and _ran(t) == 1, p.stdout


@pytest.mark.parametrize("name,who", [("set_owner_password.sh", "owner"), ("set_cashier_password.sh", "cashier")])
def test_n1_a_clean_failed_answer_from_the_program_gives_the_opening_back(name, who):
    t = _tool_world()
    tok = _open_page(t, who)
    _docker(t, RUN_STEP + 'echo "FAILED: fake refusal"; exit 1; fi\ncat > /dev/null\n')
    p = _tool(t, name, "paris-fp")
    assert p.returncode == 1 and "FAILED" in p.stdout and _ran(t) == 1
    assert list((t / "fp-used").glob(f"{who}*")) == []                     # nothing was changed: the same opening may be tried again
    _docker(t, OK_DOCKER)
    p = _tool(t, name, "paris-fp")
    assert p.returncode == 0 and "DONE" in p.stdout and (t / "fp-used" / f"{who}-{_oid(tok)}").exists()
    assert _tool(t, name, "paris-fp").returncode == 2                      # and then once only


@pytest.mark.parametrize("name,who", [("set_owner_password.sh", "owner"), ("set_cashier_password.sh", "cashier")])
def test_n1_the_program_not_running_gives_the_opening_back(name, who):
    t = _tool_world()
    _open_page(t, who)
    _docker(t, 'cat > /dev/null\nexit 1\n')                                # docker compose exec fails: the program is not running
    p = _tool(t, name, "paris-fp")
    assert p.returncode == 1 and "the program is not running" in p.stdout
    assert list((t / "fp-used").glob(f"{who}*")) == []
    _docker(t, OK_DOCKER)
    assert _tool(t, name, "paris-fp").returncode == 0


@pytest.mark.parametrize("name,who", [("set_owner_password.sh", "owner"), ("set_cashier_password.sh", "cashier")])
def test_n1_no_answer_from_the_program_keeps_the_opening_used(name, who):
    t = _tool_world()
    tok = _open_page(t, who)
    _docker(t, RUN_STEP + 'exit 137; fi\ncat > /dev/null\n')               # the program died without a line: it may have saved
    p = _tool(t, name, "paris-fp")
    assert p.returncode == 1 and "no answer from the program" in p.stdout
    assert (t / "fp-used" / f"{who}-{_oid(tok)}").exists()
    _docker(t, OK_DOCKER)
    assert _tool(t, name, "paris-fp").returncode == 2 and _ran(t) == 1


@pytest.mark.parametrize("name,who", [("set_owner_password.sh", "owner"), ("set_cashier_password.sh", "cashier")])
def test_n1_a_refused_password_before_the_program_does_not_use_the_opening(name, who):
    t = _tool_world()
    _open_page(t, who)
    p = _tool(t, name, "paris-fp", pw="short")
    assert p.returncode == 2 and "12 characters" in p.stdout and _ran(t) == 0
    assert list((t / "fp-used").glob(f"{who}*")) == []
    assert _tool(t, name, "paris-fp").returncode == 0


def test_n1_the_claim_comes_before_the_program_and_its_lock_waits_one_minute_at_most():
    g = GUARD.read_text()
    assert "flock -w 60 6" in g and "flock -w 900" not in g
    for name, who in (("set_owner_password.sh", "owner"), ("set_cashier_password.sh", "cashier")):
        s = (ROOT / "deploy/trial" / name).read_text()
        assert s.index("IFS= read -r PW") < s.index(f"fp_claim {who}") < s.index('C="docker compose'), name
        assert s.count("fp_release") == 2, name                           # the program not running, and its own FAILED line; nowhere else


# ---------------------------------------------------------------- review (25 Dec), N2: a turn made before the copy was (re)locked is no turn. A --rebuild
# makes a new copy and locks it again (lab_state/owner_locked is written anew); an unused owner page opened on the old copy must not set the new one.
@pytest.mark.parametrize("name,who", [("set_owner_password.sh", "owner"), ("set_cashier_password.sh", "cashier")])
def test_n2_a_turn_from_before_the_copy_was_locked_again_is_no_turn(name, who):
    t = _tool_world()
    _open_page(t, who, age=3600)                                           # opened an hour ago, on the old copy
    lock = t / "lab_state" / "owner_locked"
    os.utime(lock, None)                                                   # then a --rebuild locked the new copy just now
    p = _tool(t, name, "paris-fp")
    assert p.returncode == 2 and "REFUSED" in p.stdout and _ran(t) == 0
    assert list((t / "fp-used").iterdir()) == []
    before = time.time() - 30
    os.utime(lock, (before, before))
    _open_page(t, who)                                                     # root opens the page again on the new copy
    assert _tool(t, name, "paris-fp").returncode == 0 and _ran(t) == 1


@pytest.mark.parametrize("name,who", [("set_owner_password.sh", "owner"), ("set_cashier_password.sh", "cashier")])
def test_n2_no_lock_mark_means_no_turn(name, who):
    t = _tool_world()
    _open_page(t, who)
    (t / "lab_state" / "owner_locked").unlink()                            # a copy being built again, not locked yet
    assert _tool(t, name, "paris-fp").returncode == 2 and _ran(t) == 0
    (t / "lab_state" / "owner_locked").symlink_to(t / "fp" / "x")          # nor a link
    (t / "fp" / "x").write_text("")
    old = time.time() - 86400
    os.utime(t / "fp" / "x", (old, old))
    assert _tool(t, name, "paris-fp").returncode == 2 and _ran(t) == 0
    assert _tool(t, name, None).returncode == 0                            # the server's own admin path is not limited by it


def test_n2_the_guard_reads_the_fixed_lock_mark_on_the_server():
    g = GUARD.read_text()
    assert "/home/ubuntu/paris/lab_state/owner_locked" in g
    assert g.index('"$(id -un)" != ubuntu') < g.index("FP_LOCKED_MARK")


# ---------------------------------------------------------------- review of a89b62d (25 Dec), L1: when the program gives no answer, the owner's page stays
# closed (his done mark is written with the claim), so his message must say how to get back in, not "open the page again"; nothing changes for the cashier
def test_l1_owner_no_answer_says_how_to_reopen_his_page():
    t = _tool_world()
    _open_page(t, "owner")
    _docker(t, RUN_STEP + 'exit 137; fi\ncat > /dev/null\n')
    p = _tool(t, "set_owner_password.sh", "paris-fp")
    assert p.returncode == 1 and "no answer from the program" in p.stdout
    assert "open the page again if needed" not in p.stdout
    assert "fp-used/owner" in p.stdout and "paris-first-password-open" in p.stdout and "paris-password" in p.stdout
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "sudo rm /var/lib/paris-trial/fp-used/owner" in readme
