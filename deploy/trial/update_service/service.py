#!/usr/bin/env python3
"""TRIAL-HOST: the server half of the owner's «ركّب التحديث» button (contract 1). DRAFT for review: not installed anywhere.

Run as root by paris-update.timer once a minute; does at most one thing and ends. It asks the program (inside the backend container) for an
open request, checks the commit with GitHub, closes the site, dumps the database, runs the INSTALLED commit's bootstrap.sh for the new
commit, and goes back to the old commit by itself when that fails. Everything the program or GitHub returns is data: only a request id and a
40-character commit are used, and both must match their pattern. No password, key or token is used. Fake data only.

State (root only, /var/lib/paris-update):
  used/<request>   claimed: never started again, also after the database was put back
  current.json     an install is going on (phase); left behind = the run was cut (power, reboot): the next run goes back to the old commit
  last.json        the last result, and whether the program knows it
  stuck            going back failed: the site is kept closed and nothing else is tried; it clears by itself after a good bootstrap by hand
  failed           commits that failed and were taken back; the same one twice is not offered again (once can be a network fault)
  unpause          the scheduled jobs could not be switched on again: tried every minute until it works
  wheels/          the one build package the apps' set-up needs, exact version and checksum
  dumps/ logs/     the last 3 of each; dumps also hold the site's two config files (with its database password), so the folder is root only
"""
import contextlib, datetime, fcntl, gzip, hashlib, io, ipaddress, json, os, pathlib, re, shutil, signal, subprocess, sys, tarfile, threading, time, urllib.error, urllib.request

REPO = "michaeltadres-sudo/erp-foundation-eval"
API = f"https://api.github.com/repos/{REPO}"
BRANCH = "paris-trial-host"
WORKFLOWS = ("owner-lab.yml", "paris-features.yml")
CONTRACT = 1
MAX_AGE = 15 * 60          # a request older than this is not started
LOOK_EVERY = 15 * 60       # how often GitHub is asked for a newer version (60 calls an hour without a sign-in)
MIN_FREE = 5 * 1024**3
ID = re.compile(r"[A-Za-z0-9-]{1,40}")
SHA = re.compile(r"[0-9a-f]{40}")
LIB = pathlib.Path("/usr/local/lib/paris-update/service.py")
SITES = "/home/frappe/frappe-bench/sites"
CONF = ("frontend/site_config.json", "common_site_config.json")
# the apps' build-system (flit_core >=3.4,<4): one exact file of PyPI, by its checksum
WHEEL = ("https://files.pythonhosted.org/packages/f2/65/b6ba90634c984a4fcc02c7e3afe523fef500c4980fec67cc27536ee50acf/flit_core-3.12.0-py3-none-any.whl",
         "e7a0304069ea895172e3c7bb703292e992c5d1555dd1233ab7b5621b5b69e62c")
# what the INSTALLED version must know, or going back to it could not work: file -> word in it
NEEDS = {"deploy/trial/server_setup.sh": b"PARIS_GOING_BACK", "deploy/trial/trial_up.sh": b"PARIS_GOING_BACK", "scripts/app_runtime.sh": b"APP_COPY_ONLY"}
APT_TIMERS = ["apt-daily.timer", "apt-daily-upgrade.timer"]
WEB = "backend frontend websocket queue-short queue-long scheduler".split()

CALL = r"""
import json, sys
import frappe
name, arg = sys.argv[1], json.load(sys.stdin)
frappe.init(site="frontend", sites_path="."); frappe.connect()
from paris_erp import trial_update as t
if t.version().get("contract") != int(sys.argv[2]):
    out = {"error": "contract"}
else:
    out = getattr(t, name)(arg) if name in ("report", "set_available") else t.pending()
    frappe.db.commit()
print("PARIS_UPDATE " + json.dumps(out))
"""


class Stop(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code, self.detail = code, detail


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def ipv6(text):
    try:
        return ipaddress.ip_address(text).version == 6
    except ValueError:
        return False


def clean(text):
    """ASCII, one line, long tokens hidden, 200 characters: `detail` is for us, the page never shows it."""
    text = re.sub(r"[A-Za-z0-9.-]*\.sslip\.io|\b\d{1,3}(\.\d{1,3}){3}\b", "(server)", str(text)[:2000])
    text = re.sub(r"[0-9a-fA-F:]*:[0-9a-fA-F:]*:[0-9a-fA-F:]*", lambda m: "(server)" if ipv6(m[0]) else m[0], text)
    text = re.sub(r"[A-Za-z0-9+/=_-]{41,}", "(redacted)", str(text).encode("ascii", "replace").decode())
    return " ".join(text.split())[:200]


class Host:
    """Everything that touches the server, GitHub or the program. The tests replace it."""

    def __init__(self, root="/var/lib/paris-update", app="/home/ubuntu/paris", flag="/var/lib/paris-trial/open"):
        self.root, self.app, self.flag = pathlib.Path(root), pathlib.Path(app), pathlib.Path(flag)
        for d in ("", "used", "dumps", "logs"):
            (self.root / d).mkdir(mode=0o700, parents=True, exist_ok=True)
        self.compose = ["docker", "compose", "-f", str(self.app / "frappe_docker/pwd.yml")]

    # ---- small things
    def run(self, cmd, timeout, log=None, env=None, **kw):
        """Run without a shell; on a timeout ask politely first (sudo passes SIGTERM on, not SIGKILL)."""
        out = open(log, "ab") if log else subprocess.DEVNULL
        kw.setdefault("stdin", subprocess.DEVNULL)
        try:
            p = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, start_new_session=True, umask=0o022, cwd=self.app,
                                 env={"HOME": "/root", **{k: v for k, v in os.environ.items() if k not in ("APP_COPY_ONLY", "PARIS_GOING_BACK")}, **(env or {})}, **kw)      # umask as by hand: Caddy must read what server_setup.sh writes
            try:
                return p.wait(timeout)
            except subprocess.TimeoutExpired:
                for sig, wait in ((signal.SIGTERM, 30), (signal.SIGKILL, 10)):
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(p.pid, sig)
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        p.wait(wait)
                        break
                return 124
        finally:
            if log:
                out.close()

    def git(self, *args):
        p = subprocess.run(["sudo", "-u", "ubuntu", "-H", "git", "-C", str(self.app), *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=120, umask=0o022)
        return p.stdout if p.returncode == 0 else None

    def as_ubuntu(self, script, log, timeout, back=False):
        env = {"TRIAL_HOSTNAME": self.hostname(), "PARIS_GOING_BACK": "1" if back else ""}
        return self.run(["sudo", "--preserve-env=TRIAL_HOSTNAME,PARIS_GOING_BACK", "-u", "ubuntu", "-H", "sg", "docker", "-c", script], timeout, log, env)

    def ubuntu_file(self, script, path, text=""):
        """A file in a folder that ubuntu owns: written as ubuntu, so a link there leads root nowhere."""
        subprocess.run(["sudo", "-u", "ubuntu", "sh", "-c", script, "sh", str(path)], input=text.encode(), umask=0o022, timeout=30, check=True)

    def hostname(self):
        m = re.search(r"^TRIAL_HOSTNAME=([a-z0-9.-]+\.sslip\.io)$", pathlib.Path("/etc/paris-trial.env").read_text(), re.M)
        if not m:
            raise RuntimeError("no host name in /etc/paris-trial.env")
        return m.group(1)

    def installed(self):
        try:
            v = (self.app / ".trial_commit").read_text().strip()
        except OSError:
            return None
        return v if SHA.fullmatch(v) else None

    def half(self):
        return (self.app / "lab_state/update_incomplete").exists()

    def is_open(self):
        return self.flag.exists()

    def close(self):
        self.flag.unlink(missing_ok=True)

    def open(self):
        self.ubuntu_file(': > "$1" && chmod 644 "$1"', self.flag)

    @contextlib.contextmanager
    def bootstrap_lock(self, wait=0):
        """True when no bootstrap.sh runs (waiting for one to end when asked); held meanwhile."""
        end = time.time() + wait
        with open("/var/lock/paris-trial-bootstrap.lock", "a") as f:
            while True:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.time() >= end:
                        yield False
                        return
                    time.sleep(5)
            yield True

    # ---- the server's own automatic updates (they can restart Docker in the middle)
    def packages_busy(self):
        p = subprocess.run(["systemctl", "is-active", *[t.replace(".timer", ".service") for t in APT_TIMERS]], capture_output=True, text=True, timeout=30)
        if {"active", "activating", "reloading"} & set(p.stdout.split()):
            return True                       # also while it only downloads and holds no lock
        try:
            with open("/var/lib/dpkg/lock-frontend", "a") as f:
                fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        return False

    def apt_timers(self, what):
        """Stopped for the time of an update only; a reboot starts them again by itself."""
        self.run(["systemctl", what, *APT_TIMERS], 60)

    def quiet_apt(self, wait):
        """No automatic package update from here on; False when one is still running after the wait (stopping a timer stops no running service)."""
        self.apt_timers("stop")
        end = time.time() + wait
        while self.packages_busy():
            if time.time() >= end:
                return False
            time.sleep(5)
        return True

    # ---- the site's config files; docker cp also works while the containers are stopped
    def conf_read(self):
        out = {}
        for n in CONF:
            p = subprocess.run(["docker", "cp", f"frappe_docker-backend-1:{SITES}/{n}", "-"], capture_output=True, timeout=60)
            with tarfile.open(fileobj=io.BytesIO(p.stdout)) as t:
                m = t.getmembers()[0]
                text = t.extractfile(m).read().decode()
                if not isinstance(json.loads(text), dict):
                    raise RuntimeError("config file")
                out[n] = {"text": text, "uid": m.uid, "gid": m.gid, "mode": m.mode}
        return out

    def conf_write(self, conf):
        for n, c in conf.items():
            buf, data = io.BytesIO(), c["text"].encode()
            with tarfile.open(fileobj=buf, mode="w") as t:
                m = tarfile.TarInfo(n.split("/")[-1])
                m.size, m.uid, m.gid, m.mode, m.mtime = len(data), c["uid"], c["gid"], c["mode"], int(time.time())
                t.addfile(m, io.BytesIO(data))
            where = f"{SITES}/{n}".rsplit("/", 1)[0]
            if subprocess.run(["docker", "cp", "-", f"frappe_docker-backend-1:{where}"], input=buf.getvalue(), capture_output=True, timeout=60).returncode != 0:
                raise RuntimeError("the config file could not be written")
        there = self.conf_read()
        if any(there[n] != c for n, c in conf.items()):           # content, owner and mode as they were
            raise RuntimeError("the config file is not as it was written")

    def paused(self, conf, on):
        """The same files with the scheduled jobs switched off (or as they were)."""
        n, out = CONF[0], json.loads(json.dumps(conf))
        d = json.loads(out[n]["text"])
        d.pop("pause_scheduler", None)
        if on:
            d["pause_scheduler"] = 1
        out[n]["text"] = json.dumps(d, indent=1, sort_keys=True)
        return out

    def pause(self, on):
        self.conf_write(self.paused(self.conf_read(), on))

    def wheel(self):
        """The build package on this server's disk, checked by its checksum each time; fetched when it is not there."""
        d = self.root / "wheels"
        d.mkdir(mode=0o700, exist_ok=True)
        f = d / WHEEL[0].rsplit("/", 1)[1]
        if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != WHEEL[1]:
            with urllib.request.urlopen(WHEEL[0], timeout=60) as r:
                data = r.read(2_000_000)
            if hashlib.sha256(data).hexdigest() != WHEEL[1]:
                raise RuntimeError("the build package has another checksum")
            f.write_bytes(data)
        return f

    def build_package(self, tries=1):
        """Into every container that lacks it, from the file on disk: neither an update nor going back needs PyPI for it."""
        for svc in WEB:
            box, py = f"frappe_docker-{svc}-1", "/home/frappe/frappe-bench/env/bin/python"
            for n in range(tries):
                if n:
                    time.sleep(5)             # a container that is still starting
                if self.run(["docker", "exec", box, py, "-c", "import flit_core"], 60) == 0:
                    break
                try:
                    f = self.wheel()          # only when it is needed: a container that has the package needs no file and no internet
                except Exception:             # the container may only be starting: look again, as often as asked
                    continue
                if self.run(["docker", "cp", str(f), f"{box}:/tmp/{f.name}"], 60) == 0 \
                        and self.run(["docker", "exec", "-u", "root", box, "chmod", "644", f"/tmp/{f.name}"], 60) == 0 \
                        and self.run(["docker", "exec", box, py, "-m", "pip", "install", "-q", "--no-index", "--no-deps", f"/tmp/{f.name}"], 120) == 0:
                    break
            else:
                if svc != "websocket":        # as app_runtime.sh: that one only runs Node.js
                    raise RuntimeError("the build package could not be put into " + svc)

    def prepare(self):
        """Going back must not need the internet: what it needs is fetched now, while nothing has changed."""
        self.wheel()
        self.build_package()

    # ---- the program (untrusted answers)
    def program(self, name, arg=None):
        cmd = self.compose + ["exec", "-T", "-w", "/home/frappe/frappe-bench/sites", "backend", "../env/bin/python", "-W", "ignore", "-c", CALL, name, str(CONTRACT)]
        try:
            p = subprocess.run(cmd, input=json.dumps(arg or {}).encode(), capture_output=True, timeout=90, cwd=self.app)
        except subprocess.TimeoutExpired:
            return None
        for line in p.stdout[-20000:].decode("utf-8", "replace").splitlines():
            if line.startswith("PARIS_UPDATE "):
                with contextlib.suppress(ValueError):
                    out = json.loads(line[13:])
                    return out if isinstance(out, dict) and "error" not in out else None
        return None

    # ---- GitHub (public API, no sign-in)
    def github(self, path, raw=False):
        req = urllib.request.Request(API + path, headers={"User-Agent": "paris-trial-update", "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read(4_000_000)
            return body.decode("utf-8", "replace") if raw else json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code == 404 and raw:
                return ""
            raise Stop("GITHUB_NO_ANSWER", f"http {e.code}")
        except (OSError, ValueError) as e:
            raise Stop("GITHUB_NO_ANSWER", type(e).__name__)

    # ---- the heavy steps
    def db(self, tool, *args, **kw):
        pw = re.search(r"(?:MYSQL|MARIADB)_ROOT_PASSWORD: *(\S+)", (self.app / "frappe_docker/pwd.yml").read_text()).group(1)
        old = {"mariadb": "mysql", "mariadb-dump": "mysqldump"}[tool]
        script = f'command -v {tool} >/dev/null && exec {tool} -uroot "$@" || exec {old} -uroot "$@"'
        # -e NAME without a value: taken from the environment, so the password is on no command line
        return subprocess.Popen(self.compose + ["exec", "-T", "-e", "MYSQL_PWD", "db", "sh", "-c", script, "sh", *args], env={**os.environ, "MYSQL_PWD": pw}, cwd=self.app, stderr=subprocess.DEVNULL, **kw)

    @contextlib.contextmanager
    def limit(self, p, seconds):
        """Reading from or writing to a process has no time limit of its own: kill it when the time is over (the step then fails)."""
        t = threading.Timer(seconds, p.kill)
        t.start()
        try:
            yield p
        finally:
            t.cancel()

    def images(self):
        """Which image each of the program's containers runs. Going back puts the code and the data back, not another ERPNext underneath."""
        p = subprocess.run(self.compose + ["ps", "-aq", "--no-trunc"], capture_output=True, text=True, timeout=60, cwd=self.app)
        ids = p.stdout.split()
        if p.returncode or len(ids) < len(WEB) + 3:
            raise RuntimeError("the containers could not be listed")
        q = subprocess.run(["docker", "inspect", "-f", "{{.Name}} {{.Image}}", *ids], capture_output=True, text=True, timeout=60)
        out = dict(x.split() for x in q.stdout.splitlines())
        if q.returncode or len(out) != len(ids):
            raise RuntimeError("the containers could not be read")
        return out

    def dbname(self):
        p = subprocess.run(self.compose + ["exec", "-T", "backend", "cat", "sites/frontend/site_config.json"], capture_output=True, timeout=60, cwd=self.app)
        name = json.loads(p.stdout)["db_name"]
        if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", name):
            raise RuntimeError("database name")
        return name

    def dump(self, request):
        """The whole site database into a root-only file; its name goes back. Raises when it is not complete."""
        if shutil.disk_usage(self.root).free < MIN_FREE:
            raise RuntimeError("less than 5 GB free")
        name, images, path = self.dbname(), self.images(), self.root / "dumps" / f"{request}.sql.gz"
        conf = self.root / "dumps" / f"{request}.conf.json"
        conf.write_text(json.dumps(self.conf_read()))
        self.pause(True)                      # from here on no scheduled job writes what going back would lose
        p = self.db("mariadb-dump", "--single-transaction", "--quick", "--routines", "--triggers", name, stdout=subprocess.PIPE)
        last = b""
        with self.limit(p, 1800), gzip.open(path, "wb", 6) as f:
            while chunk := p.stdout.read(1 << 20):
                f.write(chunk)
                last = (last + chunk)[-300:]
        if p.wait(60) != 0 or b"-- Dump completed" not in last:
            path.unlink()
            raise RuntimeError("the dump did not complete")
        os.sync()
        self.check_dump({"db": name, "file": str(path)})     # a bad copy stops the update while nothing has changed yet
        return {"db": name, "file": str(path), "images": images, "conf": str(conf)}

    def check_dump(self, dump):
        """Read the whole file again BEFORE anything is dropped: a gzip that ends well, of this database, with tables, complete."""
        if not dump or not re.fullmatch(r"[A-Za-z0-9_]{1,64}", dump["db"]):
            raise RuntimeError("no dump, or the database name")
        first, last, tables = b"", b"", 0
        with gzip.open(dump["file"], "rb") as f:             # a cut or damaged file raises here
            while chunk := f.read(1 << 20):
                if len(first) < 4096:
                    first += chunk[:4096]
                tables += chunk.count(b"\nCREATE TABLE ")
                last = (last + chunk)[-300:]
        if not re.search(rb"-- Host: .*Database: " + dump["db"].encode() + rb"\s", first) or tables < 100 or b"-- Dump completed" not in last:
            raise RuntimeError(f"the dump is not a whole copy of the database ({tables} tables)")

    def bootstrap(self, commit, old, log):
        """Run the installed commit's own bootstrap.sh from git (never the file on disk, which is replaced during the run)."""
        text = self.git("show", f"{old}:deploy/trial/bootstrap.sh")
        if not text:
            raise RuntimeError("no bootstrap.sh in the installed commit")
        copy = self.root / "bootstrap.sh"
        copy.write_bytes(text)
        return self.run(["bash", str(copy)], 60 * 60, log, {"TRIAL_COMMIT": commit, "TRIAL_HOSTNAME": self.hostname()})

    def start(self, log, back=False):
        """The normal start after a reboot; it opens the site itself."""
        if self.as_ubuntu("bash deploy/trial/trial_up.sh --start", log, 1800, back) != 0:
            raise RuntimeError("the program did not start")

    def go_back(self, old, dump, log):
        """The old code, the old database, then the normal start, which opens the site itself. Needs no GitHub: the old commit is still on disk."""
        def must(ok, what):
            if not ok:
                raise RuntimeError(what)
        # Always the whole way, also when nothing seems changed: demo_up.sh can repair with the NEW code before trial_up.sh writes its mark, and
        # bootstrap.sh puts the old commit back on disk when it stops, so "no mark and the old commit" does not prove an untouched program
        half = self.app / "lab_state/update_incomplete"
        conf = json.loads(pathlib.Path(dump["conf"]).read_text())
        self.check_dump(dump)                 # first of all: when the dump is bad, nothing is stopped or dropped
        must(self.images() == dump["images"], "the containers run another image than before the update")
        must(self.git("-c", "advice.detachedHead=false", "checkout", "-q", "--force", old) is not None, "checkout")
        must(self.git("clean", "-q", "-ffd", "--", "apps", "scripts", "lab", "deploy", "tests", "trial", "data") is not None, "clean")
        must((self.git("rev-parse", "HEAD") or b"").decode().strip() == old, "head")
        c = self.compose
        must(self.run(c + ["stop", *WEB], 300, log) == 0, "stop")
        must(self.run(c + ["start", "db", "redis-cache", "redis-queue"], 300, log) == 0, "start db")
        for _ in range(60):                   # after a reboot the database needs a moment
            if self.db("mariadb", "-e", "SELECT 1", stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL).wait(60) == 0:
                break
            time.sleep(2)
        else:
            must(False, "the database does not answer")
        p = self.db("mariadb", "-e", f"DROP DATABASE IF EXISTS `{dump['db']}`; CREATE DATABASE `{dump['db']}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;", stdin=subprocess.DEVNULL)
        must(p.wait(300) == 0, "recreate the database")
        p = self.db("mariadb", dump["db"], stdin=subprocess.PIPE)
        with self.limit(p, 1800), gzip.open(dump["file"], "rb") as f:
            shutil.copyfileobj(f, p.stdin, 1 << 20)
            p.stdin.close()
            must(p.wait() == 0, "load the dump")
        for r in ("redis-cache", "redis-queue"):
            must(self.run(c + ["exec", "-T", r, "redis-cli", "FLUSHALL"], 60, log) == 0, "empty " + r)
        self.conf_write(self.paused(conf, True))      # the old config; no scheduled job runs the failed version's code on the old data
        must(self.run(c + ["start", *WEB], 300, log) == 0, "start")
        for _ in range(90):               # the configurator rewrites apps.txt on a start: let it end first (as lab/snapshot.sh does)
            q = subprocess.run(["docker", "inspect", "-f", "{{.State.Status}}", "frappe_docker-configurator-1"], capture_output=True, timeout=30)
            if q.stdout.strip() == b"exited":
                break
            time.sleep(2)
        else:
            must(False, "the configurator did not end")
        apps = ["paris_erp"] + [a for a in (re.sub(r"\s", "", x) for x in (self.app / "trial/EXTRA_APPS").read_text().splitlines() if not x.lstrip().startswith("#"))
                                if re.fullmatch(r"[a-z0-9_]+", a) and a != "paris_erp" and (self.app / "apps" / a / "pyproject.toml").is_file()]
        self.build_package(tries=12)
        # first every app's old code into every container, then the migrations: none may run beside an app that is still the failed version
        for how in ("APP_COPY_ONLY=1 ", ""):
            for a in apps:
                def step():
                    return self.as_ubuntu(f"{how}bash scripts/app_runtime.sh apps/{a} {a}", log, 1800, back=True) == 0
                must(step() or step(), f"old code of {a} {how}")      # once more: a passing fault must not leave the site closed
        self.conf_write(conf)
        # PARIS_GOING_BACK: apt and the https check may fail without stopping (no internet is a likely reason to be here)
        must(self.run(["bash", str(self.app / "deploy/trial/server_setup.sh")], 1800, log, {"TRIAL_HOSTNAME": self.hostname(), "PARIS_GOING_BACK": "1"}) == 0, "server set-up")
        self.ubuntu_file('cat > "$1"', self.app / ".trial_commit", old + "\n")
        self.ubuntu_file('rm -f "$1"', half)
        self.start(log, back=True)            # the last step opens the site: open + no mark = going back is complete


class Service:
    def __init__(self, host):
        self.h, self.root = host, host.root

    def read(self, name):
        try:
            return json.loads((self.root / name).read_text())
        except (OSError, ValueError):
            return None

    def write(self, name, data):
        tmp = self.root / (name + ".tmp")
        with open(tmp, "w") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.root / name)

    # ---- telling the program
    def result(self, req, commit, state, code, detail=""):
        """Kept on disk first; told to the program now, or by a later run when it does not answer."""
        self.write("last.json", {"told": False, "d": {"request": req, "commit": commit, "state": state, "code": code, "detail": clean(detail),
                                                      "at": now().isoformat(), "installed": self.h.installed() or ""}})
        self.tell()

    def tell(self):
        last = self.read("last.json")
        if last and not last["told"] and (self.h.program("report", last["d"]) or {}).get("ok") is True:
            self.write("last.json", {**last, "told": True})

    # ---- GitHub
    def head(self):
        d = self.h.github(f"/branches/{BRANCH}")
        sha = ((d or {}).get("commit") or {}).get("sha", "")
        if not SHA.fullmatch(sha):
            raise Stop("GITHUB_NO_ANSWER", "head")
        return sha

    def newer(self, old, new):
        return old != new and self.h.github(f"/compare/{old}...{new}?per_page=1").get("status") == "ahead"

    def green(self, sha):
        """The LATEST run of each workflow on exactly this commit is finished and good."""
        for w in WORKFLOWS:
            runs = [r for r in self.h.github(f"/actions/workflows/{w}/runs?head_sha={sha}&per_page=50").get("workflow_runs", [])
                    if r.get("head_sha") == sha and (r.get("head_repository") or {}).get("full_name") == REPO]
            last = max(runs, key=lambda r: r.get("run_number", 0), default=None)
            if not last or last.get("status") != "completed" or last.get("conclusion") != "success":
                return False
        return True

    def failures(self, commit):
        try:
            return (self.root / "failed").read_text().split().count(commit)
        except OSError:
            return 0

    def look(self):
        """Tell the program whether a newer version is waiting (at most every 15 minutes)."""
        f = self.root / "looked"
        if f.exists() and 0 <= time.time() - f.stat().st_mtime < LOOK_EVERY:
            return
        f.touch()
        os.utime(f)
        old = self.h.installed()
        if not old:
            return
        d = {"installed": old, "candidate": "", "state": "none", "code": "OK", "notes": "", "checked_at": now().isoformat()}
        try:
            new = self.head()
            if self.failures(new) >= 2:
                d["code"] = "INSTALL_FAILED_RETURNED"      # not offered a third time; a newer commit is
            elif self.newer(old, new):
                notes = self.h.github(f"/contents/deploy/trial/WHATS_NEW.txt?ref={new}", raw=True)[:2000]
                ok = self.green(new)
                d.update(candidate=new, notes=notes, state="ready" if ok else "waiting", code="OK" if ok else "CHECKS_NOT_GREEN")
        except Exception as e:
            d.update(candidate="", notes="", state="none", code=getattr(e, "code", "GITHUB_NO_ANSWER"))
        self.h.program("set_available", d)

    # ---- one install
    def check(self, commit, asked, old):
        try:
            t = datetime.datetime.fromisoformat(str(asked))
            age = (now() - t).total_seconds()         # a time without its zone raises TypeError: never guessed (the site runs on Cairo time)
        except (ValueError, TypeError):
            raise Stop("EXPIRED", "time not readable, or without its zone")
        if not -120 <= age <= MAX_AGE:
            raise Stop("EXPIRED", f"{int(age)} s old")
        if self.h.half():
            raise Stop("HALF_UPDATED")
        if self.failures(commit) >= 2:
            raise Stop("INSTALL_FAILED_RETURNED", "this version failed twice before")
        if not old or self.h.git("cat-file", "-e", old + "^{tree}") is None:
            raise Stop("HALF_UPDATED", "the installed commit is not known or not on disk")
        for path, word in NEEDS.items():
            if word not in (self.h.git("show", f"{old}:{path}") or b""):
                raise Stop("REBUILD_REFUSED", f"the installed version is too old for the button: {path}")
        if self.head() != commit:
            raise Stop("NOT_HEAD")
        if not self.newer(old, commit):
            raise Stop("NOT_NEWER")
        if not self.green(commit):
            raise Stop("CHECKS_NOT_GREEN")

    def good(self, commit):
        return self.h.installed() == commit and not self.h.half() and self.h.is_open()

    def install(self, req, commit, asked):
        try:                                          # claim first: a request is started once, whatever happens next
            fd = os.open(self.root / "used" / req, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.fsync(fd)
            os.close(fd)
        except FileExistsError:
            return
        old, log = self.h.installed(), str(self.root / "logs" / f"{req}.log")
        try:
            self.check(commit, asked, old)
        except Stop as e:
            return self.result(req, commit, "refused", e.code, e.detail)
        except Exception as e:                        # an answer of another shape: never go on, never stay silent
            return self.result(req, commit, "refused", "GITHUB_NO_ANSWER", f"{type(e).__name__} {e}")
        self.lib_next(False)                          # a stale one from an earlier run
        cur = {"request": req, "commit": commit, "old": old, "log": log, "phase": "dump", "dump": None}
        self.write("current.json", cur)
        self.result(req, commit, "running", "OK")
        try:
            if not self.h.quiet_apt(300):
                raise Stop("BUSY", "the server's own package updates are running")
            self.h.prepare()
        except Exception as e:                        # nothing was changed or closed yet
            return self.done(cur, "refused", getattr(e, "code", "GITHUB_NO_ANSWER"), getattr(e, "detail", "") or f"{type(e).__name__} {e}")
        self.h.close()                                # before the dump: nothing entered after it can be lost
        try:
            cur["dump"] = self.h.dump(req)
        except Exception as e:
            return self.untouched(cur, "BACKUP_FAILED", e)
        cur["phase"] = "install"
        self.write("current.json", cur)
        try:
            rc = self.h.bootstrap(commit, old, log)
            why = f"bootstrap ended with {rc}: {self.stop_line(log)}"
        except Exception as e:
            rc, why = 1, f"{type(e).__name__} {e}"
        if rc == 0 and self.good(commit):
            self.done(cur, "done", "OK")
        else:
            self.back(cur, why)

    def stop_line(self, log):
        try:
            lines = [x for x in pathlib.Path(log).read_text(errors="replace").splitlines() if "STOP" in x]
        except OSError:
            return ""
        return lines[0] if lines else ""

    def lib_next(self, take):
        """server_setup.sh leaves the new version's service.py beside this one during an update: taken after a good end, dropped otherwise."""
        new, tmp = LIB.with_name("service.py.next"), LIB.with_name("service.py.tmp")
        if not new.exists():
            return
        try:
            if take:
                data = new.read_bytes()                   # read once: what is checked is what is put in place
                compile(data, "service.py", "exec")       # a file that Python cannot even read is never taken
                with open(tmp, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fchmod(f.fileno(), 0o644)
                    os.fsync(f.fileno())
                os.replace(tmp, LIB)
        except (OSError, ValueError, SyntaxError):
            pass
        new.unlink(missing_ok=True)

    def done(self, cur, state, code, detail=""):
        self.lib_next(state == "done")
        if state != "stuck":
            try:
                self.h.pause(False)
            except Exception as e:                    # the site works; its scheduled jobs come back with a later run
                (self.root / "unpause").touch()
                detail = f"scheduled jobs still paused: {type(e).__name__} / {detail}"
        self.h.apt_timers("start")
        self.result(cur["request"], cur["commit"], state, code, detail)
        (self.root / "current.json").unlink(missing_ok=True)
        (self.root / "looked").unlink(missing_ok=True)
        for d, end in (("dumps", ".sql.gz"), ("dumps", ".conf.json"), ("logs", ".log")):
            for f in sorted((self.root / d).glob("*" + end), key=lambda p: p.stat().st_mtime)[:-3]:
                f.unlink()

    def untouched(self, cur, code, e):
        """The program was not changed: just open it again."""
        self.h.open()
        self.done(cur, "refused", code, f"{type(e).__name__} {e}")

    def back(self, cur, why):
        self.h.close()
        self.write("current.json", {**cur, "phase": "back"})
        try:
            with self.h.bootstrap_lock(600) as free:      # a bootstrap.sh that was killed may take a moment to end
                if not free:
                    raise RuntimeError("another bootstrap run is going")
                self.h.go_back(cur["old"], cur["dump"], cur["log"])
            if self.h.half() or not self.h.is_open():
                raise RuntimeError("the old version did not open")
        except Exception as e:
            return self.stuck(cur, f"{type(e).__name__} {e} / {why}")
        self.returned(cur, why)

    def returned(self, cur, why):
        with open(self.root / "failed", "a") as f:
            f.write(cur["commit"] + "\n")
        self.done(cur, "returned", "INSTALL_FAILED_RETURNED", why)

    def cut(self, cur):
        """A run was cut in the middle (power, reboot, time limit). While current.json or stuck exists paris-trial.service does not start the
        program after a reboot (ExecStartPre), so this does it."""
        self.h.quiet_apt(1800)                        # after a reboot the server's own updates may start; after the wait go on anyway
        finished = cur["phase"] == "install" and self.h.installed() == cur["commit"] and not self.h.half()
        back = cur["phase"] == "back" and self.h.is_open() and not self.h.half()       # going back was complete (it opens the site last)
        if cur["phase"] == "dump" or finished or back:
            try:
                self.h.start(cur["log"], back=True)   # the https check may not hold it up: the internet can be what was cut
            except Exception as e:
                return self.stuck(cur, f"{type(e).__name__} {e} / start after a cut in phase {cur['phase']}")
            if finished:
                self.done(cur, "done", "OK")          # it had finished; only the result was not written
            elif back:
                self.returned(cur, "the run was cut right after going back")
            else:
                self.done(cur, "refused", "BACKUP_FAILED", "the run was cut during the backup")
        elif cur["phase"] == "install":
            self.back(cur, "the run was cut during the install")
        else:                                         # cut while going back: not a second try by itself
            self.stuck(cur, "the run was cut while going back")

    def stuck(self, cur, why):
        self.h.close()
        (self.root / "stuck").touch()
        self.done(cur, "stuck", "INSTALL_FAILED_STUCK", why)

    def tick(self):
        stuck = self.root / "stuck"
        if stuck.exists():
            mark = self.h.app / ".trial_commit"       # bootstrap.sh writes it only at the end of a good run
            if mark.exists() and mark.stat().st_mtime > stuck.stat().st_mtime and not self.h.half():
                self.h.pause(False)               # repaired by hand: the scheduled jobs come back too
                stuck.unlink()
            else:
                with self.h.bootstrap_lock() as free:
                    if free:
                        self.h.close()                # a reboot opens the site again (paris-trial.service)
                return self.tell()
        with self.h.bootstrap_lock() as free:         # an update by hand is going on: not now
            if not free:
                return
        cur = self.read("current.json")
        if cur:
            return self.cut(cur)
        if not self.h.is_open():
            return                                    # being built, or closed on purpose
        if (self.root / "unpause").exists():
            with contextlib.suppress(Exception):
                self.h.pause(False)
                (self.root / "unpause").unlink()
        self.tell()
        p = self.h.program("pending")
        if p is None:
            return                                    # this version of the program has no update page, or another contract
        req, commit = p.get("request"), p.get("commit")
        if isinstance(req, str) and isinstance(commit, str) and ID.fullmatch(req) and SHA.fullmatch(commit):
            if not (self.root / "used" / req).exists() and not self.h.packages_busy():      # the server's own updates first; asked again in a minute
                return self.install(req, commit, p.get("requested_at"))
        self.look()


def main():
    if os.geteuid() != 0:
        sys.exit("run as root")
    os.umask(0o077)
    host = Host()
    with open(host.root / "lock", "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return
        Service(host).tick()


if __name__ == "__main__":
    main()
