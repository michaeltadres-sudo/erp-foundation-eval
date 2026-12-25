"""TRIAL-HOST (coordinator, 23 Dec): until the trial copy is built AND its owner and technical accounts are locked, the public https name shows
only a holding page (503): the site's default "admin" password of the first minutes of a build is never reachable from the internet.
Runs deploy/trial/trial_up.sh with fakes (docker, curl, the build) behind the REAL Caddy with the real Caddyfile.tmpl (http on a local port in
place of https). Skipped when no caddy binary is found (CADDY_BIN, PATH, /tmp/caddydl/caddy)."""
import http.server
import os
import pathlib
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CADDY = os.environ.get("CADDY_BIN") or shutil.which("caddy") or ("/tmp/caddydl/caddy" if os.path.exists("/tmp/caddydl/caddy") else None)
pytestmark = pytest.mark.skipif(not CADDY, reason="no caddy binary here")


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class _Program(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"THE PROGRAM login page")

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def world():
    t = pathlib.Path(tempfile.mkdtemp())
    flagdir = t / "var_lib_paris_trial"
    flagdir.mkdir()
    back = _port()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", back), _Program)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    front = _port()
    conf = (ROOT / "deploy/trial/Caddyfile.tmpl").read_text()
    conf = conf.replace("__TRIAL_HOSTNAME__ {", "{\n\tadmin off\n\tauto_https off\n}\nhttp://127.0.0.1:%d {" % front)
    conf = conf.replace("root /var/lib/paris-trial/fp", f"root {flagdir}/fp").replace("root /var/lib/paris-trial", f"root {flagdir}").replace("127.0.0.1:8080", f"127.0.0.1:{back}")
    (t / "Caddyfile").write_text(conf)
    caddy = subprocess.Popen([CADDY, "run", "--config", str(t / "Caddyfile"), "--adapter", "caddyfile"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", front), 0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    url = f"http://127.0.0.1:{front}/login"
    yield t, flagdir, url
    caddy.terminate()
    srv.shutdown()


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def _repo(t, outcome):
    """A copy of the files trial_up.sh uses, with a fake build (outcome: ok / fail) and fake docker / curl / snapshot."""
    r = t / f"repo-{outcome}-{time.monotonic_ns()}"
    (r / "deploy/trial").mkdir(parents=True)
    (r / "scripts").mkdir()
    (r / "lab").mkdir()
    (r / "trial").mkdir()
    (r / "bin").mkdir()
    shutil.copy(ROOT / "deploy/trial/trial_up.sh", r / "deploy/trial/trial_up.sh")
    (r / "trial/TARGET").write_text("lab\n")
    rev = next(ln for ln in (ROOT / "scripts/demo_up.sh").read_text().splitlines() if ln.startswith("SETUP_REV="))
    (r / "scripts/demo_up.sh").write_text(f'''#!/bin/bash
{rev}
code=$(curl -s -o /dev/null -w '%{{http_code}}' "$PARIS_TEST_FRONT")       # what the internet sees DURING the build
echo "$code" >> "$PARIS_TEST_LOG"
if [ "$PARIS_TEST_OUTCOME" = fail ]; then echo "STOP: fake build failed"; exit 1; fi
mkdir -p lab_state
echo '{{"owner": {{"user": "lab.owner@test.example", "password": "OwnerLab-pw-123456"}}}}' > lab_state/users.json
printf 'Owner\\n    user: lab.owner@test.example\\n    password: OwnerLab-pw-123456\\n' > DEMO_LOGIN.txt
echo "lab@${{SETUP_REV}}" > .demo_ready
echo "READY (lab)"
''')
    (r / "lab/snapshot.sh").write_text("#!/bin/bash\nexit 0\n")
    real_curl = shutil.which("curl")
    (r / "bin/curl").write_text(f'''#!/bin/bash
case "$*" in
  *api/method/ping*) echo pong;;
  *--data*) cat > /dev/null; printf 401;;
  *https://*) printf 200;;
  *) exec {real_curl} "$@";;
esac
''')
    (r / "bin/docker").write_text('''#!/bin/bash
case "$*" in
  *"owner password locked"*) echo "owner password locked";;
  *" ps "*|ps*) ;;
  *) ;;
esac
exit 0
''')
    for f in (r / "bin").iterdir():
        f.chmod(0o755)
    return r


def _trial_up(r, flagdir, url, outcome, mode="--deploy"):
    env = dict(os.environ, PATH=f"{r}/bin:" + os.environ["PATH"], TRIAL_HOSTNAME="1-2-3-4.sslip.io", PARIS_OPEN_FLAG=str(flagdir / "open"),
               PARIS_TEST_FRONT=url, PARIS_TEST_LOG=str(r / "during.log"), PARIS_TEST_OUTCOME=outcome)
    env["PARIS_TEST_OUTCOME"] = outcome
    return subprocess.run(["bash", str(r / "deploy/trial/trial_up.sh"), mode], cwd=r, env=env, capture_output=True, text=True, timeout=120)


def test_holding_page_before_any_build(world):
    t, flagdir, url = world
    code, body = _get(url)
    assert code == 503 and "بتتجهز" in body and "THE PROGRAM" not in body


def test_a_build_that_stops_part_way_stays_on_the_holding_page(world):
    t, flagdir, url = world
    (flagdir / "open").write_text("")                      # even a stale "open" from before is taken away when the copy is not locked
    r = _repo(t, "fail")
    p = _trial_up(r, flagdir, url, "fail")
    assert p.returncode == 1 and not (flagdir / "open").exists(), p.stdout
    assert (r / "during.log").read_text().split() == ["503"]
    assert _get(url)[0] == 503


def test_a_reboot_in_the_middle_of_a_build_stays_on_the_holding_page(world):
    t, flagdir, url = world
    r = _repo(t, "fail")
    p = _trial_up(r, flagdir, url, "fail", "--start")
    assert p.returncode == 0 and "nothing built yet" in p.stdout and not (flagdir / "open").exists()
    assert _get(url)[0] == 503


def test_a_good_build_opens_only_at_the_very_end_and_a_rebuild_closes_it(world):
    t, flagdir, url = world
    r = _repo(t, "ok")
    p = _trial_up(r, flagdir, url, "ok")
    assert p.returncode == 0 and "DONE" in p.stdout, p.stdout + p.stderr
    assert (r / "during.log").read_text().split() == ["503"]      # the internet saw the holding page during the build
    assert (r / "lab_state/owner_locked").exists() and (flagdir / "open").exists()
    code, body = _get(url)
    assert code == 200 and "THE PROGRAM" in body
    assert "OwnerLab-pw-123456" not in (r / "DEMO_LOGIN.txt").read_text() + (r / "lab_state/users.json").read_text()
    # a rebuild that stops part way: closed at its start, and stays closed
    p = _trial_up(r, flagdir, url, "fail", "--rebuild")
    assert p.returncode == 1 and not (flagdir / "open").exists(), p.stdout
    assert (r / "during.log").read_text().split()[-1] == "503"
    assert _get(url)[0] == 503


def test_an_old_lock_mark_does_not_open_a_new_build(world):
    t, flagdir, url = world
    r = _repo(t, "fail")
    (r / "lab_state").mkdir()
    (r / "lab_state/owner_locked").write_text("")           # left from an earlier copy; no .demo_ready: a brand-new site is built
    (flagdir / "open").write_text("")
    p = _trial_up(r, flagdir, url, "fail")
    assert p.returncode == 1 and not (flagdir / "open").exists() and not (r / "lab_state/owner_locked").exists(), p.stdout
    assert (r / "during.log").read_text().split() == ["503"]


def test_the_first_password_route_follows_its_own_file():
    """/first-password reaches the page service only while first-password-open exists; otherwise the program or the holding page answers."""
    t = pathlib.Path(tempfile.mkdtemp())
    flagdir = t / "flags"
    flagdir.mkdir()

    class _Page(_Program):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"THE PASSWORD PAGE")

    back, page_port, front = _port(), _port(), _port()
    for port, h in ((back, _Program), (page_port, _Page)):
        s = http.server.ThreadingHTTPServer(("127.0.0.1", port), h)
        threading.Thread(target=s.serve_forever, daemon=True).start()
    conf = (ROOT / "deploy/trial/Caddyfile.tmpl").read_text()
    conf = conf.replace("__TRIAL_HOSTNAME__ {", "{\n\tadmin off\n\tauto_https off\n}\nhttp://127.0.0.1:%d {" % front)
    conf = conf.replace("root /var/lib/paris-trial/fp", f"root {flagdir}").replace("root /var/lib/paris-trial", f"root {flagdir}")
    conf = conf.replace("127.0.0.1:8080", f"127.0.0.1:{back}").replace("127.0.0.1:8091", f"127.0.0.1:{page_port}")
    (t / "Caddyfile").write_text(conf)
    c = subprocess.Popen([CADDY, "run", "--config", str(t / "Caddyfile"), "--adapter", "caddyfile"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", front), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        u = f"http://127.0.0.1:{front}/first-password"
        assert _get(u)[0] == 503                                               # nothing open: the holding page
        (flagdir / "first-password-open").write_text("")
        assert "THE PASSWORD PAGE" in _get(u)[1]                               # the page, even before the program is open
        (flagdir / "open").write_text("")
        assert "THE PASSWORD PAGE" in _get(u)[1] and "THE PROGRAM" in _get(f"http://127.0.0.1:{front}/login")[1]
        (flagdir / "first-password-open").unlink()
        assert "THE PROGRAM" in _get(u)[1]                                     # closed: the program's own answer (its 404), never the page
    finally:
        c.terminate()
