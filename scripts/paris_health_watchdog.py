#!/usr/bin/env python3
"""MON-1 (D-133 (3)): the OUTSIDE watchdog of PARIS ERP. "The site is down" cannot be seen from inside the site, so this small script runs from cron
OUTSIDE the application, with the standard library only:
  - on the SERVER HOST itself (not inside Frappe): it still runs when the web site, the workers or the scheduler are stuck, and it reads the host's
    disk and memory and the heartbeat file that the in-app health job (paris_erp.health) rewrites every 5 minutes;
  - and/or on the STANDBY: it sees the main server disappear completely (with the B6 dead-man monitor, scripts/paris_alert_monitor.py, which
    watches the database, the witness and the alert heartbeat).

  python3 -I paris_health_watchdog.py /etc/paris/health_watchdog.ini        (cron:  */2 * * * *  paris  python3 -I ... >> /var/log/paris_health_watchdog.log 2>&1)

Checks: the site answers ping (site_up) and how fast (response_ms), free disk on the listed paths, free memory, the age of the in-app health job's
heartbeat (app_health_age_min: the scheduler or the whole application is stuck). Thresholds and the "one alert per problem, one recovery note"
rule are the SAME as inside the application (apps/paris_erp/paris_erp/health_logic.py, loaded by path; PARIS_HEALTH_LOGIC overrides the path).

DELIVERY. Every alert and recovery note is written to the OUTBOX file (JSON lines, mode 0600). It is MAILED to the owner only when the config says
dry_run = 0 AND an [smtp] section is set up (the same STARTTLS-verified sender as the B6 monitor: apps/paris_erp/paris_erp/alert_logic.py). The
default is dry_run = 1: nothing leaves the machine. A mail that fails is tried again on the next run. The watchdog also writes a STATUS file (0600;
the time, a summary and the problem codes, no secret) which the in-app health job reads, so the owner's status page shows the watchdog itself and
alerts when it stops (the watcher is watched). The config file must be mode 0600 (it may hold the SMTP password); no secret is ever written out.
"""
import importlib.util
import json
import os
import socket
import ssl
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
_MODS = {}


class SendError(Exception):
    """The alert mail did not go (the text never holds the password)."""


def _load(name, env, rel):
    if name not in _MODS:
        path = os.environ.get(env) or os.path.join(HERE, "..", "apps", "paris_erp", "paris_erp", rel)
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MODS[name] = mod
    return _MODS[name]


def HL():
    return _load("paris_health_logic", "PARIS_HEALTH_LOGIC", "health_logic.py")


def AL():
    return _load("paris_alert_logic", "PARIS_ALERT_LOGIC", "alert_logic.py")


CODES = ("site_up", "response_ms", "disk_free_pct", "ram_free_pct", "app_health_age_min")
# INI key -> (check code, "warn" | "bad")
TH_KEYS = {"response_warn_ms": ("response_ms", "warn"), "response_bad_ms": ("response_ms", "bad"), "disk_warn_pct": ("disk_free_pct", "warn"),
           "disk_bad_pct": ("disk_free_pct", "bad"), "ram_warn_pct": ("ram_free_pct", "warn"), "ram_bad_pct": ("ram_free_pct", "bad"),
           "heartbeat_warn_min": ("app_health_age_min", "warn"), "heartbeat_bad_min": ("app_health_age_min", "bad")}


def defaults():
    return {"name": socket.gethostname()[:60], "site_url": "", "site_host": "", "disk_paths": ["/"], "heartbeat_file": "", "confirm_runs": 2,
            "dry_run": 1, "timeout": 5, "state_file": "", "outbox_file": "", "status_file": "", "smtp": None, "smtp_password": "", "ca_file": None,
            "thresholds": HL().defaults()}


# ------------------------------------------------------------------------------------------------------------------------------ config
def read_config(path):
    """The INI file, checked. Refused (ValueError) when others can read it: it may hold the SMTP password."""
    import configparser

    st = os.stat(path)
    if st.st_mode & 0o077:
        raise ValueError(f"refused: {path} must be mode 0600 (chmod 0600 {path})")
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise ValueError(f"refused: {path} must belong to the user that runs the watchdog")
    cp = configparser.ConfigParser(interpolation=None)
    with open(path, encoding="utf-8") as fh:
        cp.read_file(fh)
    w = dict(cp["watchdog"]) if cp.has_section("watchdog") else {}
    base = os.path.dirname(os.path.abspath(path))
    c = defaults()
    c.update({"name": (w.get("name") or c["name"]).strip()[:60], "site_url": w.get("site_url", "").strip(), "site_host": w.get("site_host", "").strip(),
              "disk_paths": [p.strip() for p in (w.get("disk_paths") or "/").split(",") if p.strip()], "heartbeat_file": w.get("heartbeat_file", "").strip(),
              "confirm_runs": int(w.get("confirm_runs") or 2), "dry_run": 0 if str(w.get("dry_run", "1")).strip() in ("0", "no", "false", "off") else 1,
              "timeout": max(1, int(w.get("timeout") or 5)),
              "state_file": w.get("state_file", "").strip() or os.path.join(base, "paris_health_watchdog.state.json"),
              "outbox_file": w.get("outbox_file", "").strip() or os.path.join(base, "paris_health_watchdog.outbox.jsonl"),
              "status_file": w.get("status_file", "").strip() or os.path.join(base, "paris_health_watchdog.status.json")})
    th = {}
    for k, (code, which) in TH_KEYS.items():
        if w.get(k, "").strip():
            th.setdefault(code, dict(c["thresholds"][code]))[which] = w[k].strip()
    th["confirm_runs"] = c["confirm_runs"]
    c["thresholds"] = HL().clean_thresholds(th)
    if cp.has_section("smtp"):
        sm = dict(cp["smtp"])
        a = AL()
        values = {"alert_email_enabled": 1, "alert_email_to": sm.get("to", ""), "alert_email_from": sm.get("sender", ""), "alert_smtp_host": sm.get("host", ""),
                  "alert_smtp_port": sm.get("port") or 587, "alert_smtp_user": sm.get("user", ""), "alert_smtp_starttls": sm.get("starttls", "1")}
        c["smtp"] = a.mail_config(a.clean_mail_settings(values))
        c["smtp_password"] = sm.get("password", "")
        c["ca_file"] = sm.get("ca_file", "").strip() or None
    return c


# ------------------------------------------------------------------------------------------------------------------------------ readers (all replaceable in tests)
def ping(cfg):
    """(ok, milliseconds, why) of GET <site_url>/api/method/ping, direct (no proxy), certificate verified for https."""
    url = (cfg.get("site_url") or "").rstrip("/")
    if not url:
        return None
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(url + "/api/method/ping", headers={"Accept": "application/json", "User-Agent": "paris-health-watchdog"})
        if cfg.get("site_host"):
            req.add_header("Host", cfg["site_host"])
            req.add_header("X-Frappe-Site-Name", cfg["site_host"])
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        with opener.open(req, timeout=int(cfg.get("timeout") or 5)) as r:
            body = r.read(4096).decode("utf-8", "replace")
            ms = int((time.monotonic() - t0) * 1000)
            return (True, ms, "") if r.status == 200 and "pong" in body else (False, ms, f"HTTP {r.status}")
    except Exception as exc:  # noqa: BLE001
        return False, None, f"{type(exc).__name__}: {exc}"[:200]


def disk(path):
    s = os.statvfs(path)
    return round(100.0 * s.f_bavail / s.f_blocks, 1) if s.f_blocks else 0.0


def ram():
    vals = {}
    with open("/proc/meminfo", encoding="ascii") as fh:
        for line in fh:
            k, _, rest = line.partition(":")
            vals[k.strip()] = int(rest.split()[0])
    return round(100.0 * vals["MemAvailable"] / vals["MemTotal"], 1)


def heartbeat_age_s(path, now):
    """Seconds since the in-app health job's last beat (the first word of the file is its UNIX time; the file time when that is unreadable)."""
    if not path:
        return None
    try:
        with open(path, encoding="ascii") as fh:
            first = (fh.read(64).split() or ["x"])[0]
        ts = int(first)
    except (OSError, ValueError):
        ts = int(os.stat(path).st_mtime)
    return max(0, int(now - ts))


def send(smtp, subject, body, password, ca_file=None, name="", now=None, timeout=15):
    a = AL()
    try:
        msg = a.build_message(subject, body, smtp, site=name, source=f"the outside health watchdog on {name}", now=now, secrets=[password])
        a.send_mail(smtp, msg, password, ca_file=ca_file, timeout=timeout)
    except a.MailError as exc:
        raise SendError(str(exc)) from None


READERS = {"ping": ping, "disk": disk, "ram": ram, "heartbeat_age_s": heartbeat_age_s, "send": send}


# ------------------------------------------------------------------------------------------------------------------------------ files
def _scrub(text, secrets):
    out = str(text)
    for s in secrets:
        if s and len(str(s)) >= 4:
            out = out.replace(str(s), "[redacted]")
    return out


def _write_private(path, text, append=False):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    if append:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(path, 0o600)
        return
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _load_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            s = json.load(fh)
        return s if isinstance(s, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


# ------------------------------------------------------------------------------------------------------------------------------ one run
def readings(cfg, now, rd):
    h = HL()
    out = {}
    try:
        p = rd["ping"](cfg)
    except Exception as exc:  # noqa: BLE001
        p = (False, None, f"{type(exc).__name__}")
    if p is None:
        out["site_up"], out["response_ms"] = None, None
    else:
        ok, ms, why = p
        out["site_up"] = (1, "") if ok else (0, why or "no answer")
        out["response_ms"] = ms if ok and ms is not None else h.UNKNOWN
    vals = []
    try:
        for path in cfg.get("disk_paths") or []:
            vals.append(float(rd["disk"](path)))
        out["disk_free_pct"] = min(vals) if vals else None
    except Exception:  # noqa: BLE001
        out["disk_free_pct"] = h.UNKNOWN
    try:
        out["ram_free_pct"] = float(rd["ram"]())
    except Exception:  # noqa: BLE001
        out["ram_free_pct"] = h.UNKNOWN
    try:
        age = rd["heartbeat_age_s"](cfg.get("heartbeat_file") or "", now) if cfg.get("heartbeat_file") else None
        out["app_health_age_min"] = None if age is None else int(age // 60)
    except Exception:  # noqa: BLE001
        out["app_health_age_min"] = h.UNKNOWN
    return out


def run(cfg, now=None, readers=None):
    """One watchdog run: read, judge, deliver each new alert / recovery note, write the state, the outbox and the status file."""
    import fcntl

    h = HL()
    now = int(time.time() if now is None else now)
    rd = dict(READERS)
    rd.update(readers or {})
    secrets = [cfg.get("smtp_password") or ""]
    lock_path = cfg["state_file"] + ".lock"
    os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
    lockf = open(lock_path, "a")
    try:
        os.chmod(lock_path, 0o600)
        try:
            fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"skipped": True, "events": []}
        th = cfg.get("thresholds") or h.defaults()
        results = h.evaluate(readings(cfg, now, rd), th)
        before = _load_state(cfg["state_file"])
        events, state = h.step(before, results, now, confirm_runs=cfg.get("confirm_runs") or th.get("confirm_runs") or 2, th=th)
        done = []
        for kind, code, text in events:
            text = _scrub(text, secrets)
            if cfg.get("dry_run", 1):
                how = "dry-run (not sent)"
            elif not (cfg.get("smtp") and AL().ready(cfg["smtp"])):
                how = "no mail set up (outbox only)"
            else:
                try:
                    rd["send"](cfg["smtp"], _scrub(f"{'BACK TO NORMAL: ' if kind == 'clear' else ''}{code} on {cfg.get('name')}", secrets), text,
                               cfg.get("smtp_password") or "", cfg.get("ca_file"), cfg.get("name"), now)
                    how = "sent"
                except Exception as exc:  # noqa: BLE001
                    how = "failed (tried again next run): " + _scrub(f"{type(exc).__name__}: {exc}", secrets)[:200]
                    # not delivered: undo the mark so that the next run raises (or clears) again
                    if kind == "raise":
                        state["alerted"].pop(code, None)
                    else:
                        state["alerted"][code] = (before.get("alerted") or {}).get(code) or {"since": now}
                        state["good"][code] = state["good"].get(code, 0) + 1
            rec = {"at": now, "name": cfg.get("name"), "kind": kind, "code": code, "text": text, "sent": how}
            _write_private(cfg["outbox_file"], json.dumps(rec, ensure_ascii=False) + "\n", append=True)
            done.append(rec)
        _write_private(cfg["state_file"], json.dumps(state, sort_keys=True))
        status = h.status_doc(cfg.get("name") or "", now, results)
        _write_private(cfg["status_file"], json.dumps(status, ensure_ascii=False))
        return {"events": done, "results": results, "summary": status["summary"], "state": state}
    finally:
        lockf.close()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print("usage: paris_health_watchdog.py <config.ini>   (mode 0600; see docs/MON1_watch_and_update.md)")
        return 2
    try:
        cfg = read_config(argv[0])
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR {type(exc).__name__}: {exc}"[:300])
        return 2
    r = run(cfg)
    if r.get("skipped"):
        print("INFO another run of the watchdog is still busy: skipped")
        return 0
    for e in r["events"]:
        print(f"{e['kind'].upper()} {e['code']} ({e['sent']})")
    print(f"OK {r['summary']} " + ",".join(f"{k}={v['level']}" for k, v in sorted(r["results"].items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
