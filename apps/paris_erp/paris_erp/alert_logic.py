"""B6 part ALERT (R5-03 + RB4 F5): the pure part of the owner's alert e-mail and of the OUTSIDE monitor. Standard library only: no web framework, no database driver, no
third-party HTTP library. Unit-tested in tests/paris/test_b6a_alert.py; run inside the site by tests/paris/b6a_runtime_attacks.py.

Used by
- paris_erp/alert_mail.py (inside the application): settings checks, the message, sending through SMTP, de-duplication / rate limit;
- scripts/paris_alert_monitor.py (OUTSIDE the application, on the standby or witness host, every minute from cron): the dead-man monitor. It loads this file by
  path and calls main(). It can also run alone:  python3 -I alert_logic.py <config.ini>   (or --test-mail <config.ini>).

THE RULES
- Nothing is sent unless the owner switched it on (alert_email_enabled = 0 by default). No real account is configured anywhere in the repository.
- A login is only ever sent after STARTTLS with a VERIFIED certificate (STARTTLS required by default; a login without STARTTLS is refused when the settings
  are saved and again when sending). A server that does not offer STARTTLS, or whose certificate is not trusted, gets nothing, not even the login.
- The SMTP password is never in a message, an error text, an output line or a log: every text that leaves goes through scrub().
- The same alert is mailed once per REPEAT_S; at most MAX_PER_HOUR alert mails an hour; what is held back is counted and the count is told in the next mail
  (no alert storm, RB2 m6). Every alert is still recorded in the application (PARIS Backup Run, kind Alert).
- The outside monitor mails ONCE when a problem starts (after `confirm_runs` failed runs in a row) and ONCE when it is over; a mail that could not be sent is
  tried again next run. Its config file holds the SMTP password and must be mode 0600; the database login is in a separate MySQL defaults file (never on a
  command line) and needs SELECT on the heartbeat table only.
"""
import configparser
import copy
import email.message
import email.utils
import hashlib
import json
import os
import re
import smtplib
import socket
import ssl
import subprocess
import sys
import time
import urllib.request

MAIL_DEFAULTS = {"alert_email_enabled": 0, "alert_email_to": "", "alert_email_from": "", "alert_smtp_host": "", "alert_smtp_port": 587, "alert_smtp_user": "",
                 "alert_smtp_starttls": 1}
MAIL_KEYS = tuple(MAIL_DEFAULTS)
MAX_RECIPIENTS = 3
REPEAT_S = 1800                 # the same alert at most once per 30 minutes
MAX_PER_HOUR = 20               # all alerts together
SUBJECT_MAX = 180

_ADDR = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
_HOST = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
_DBNAME = re.compile(r"^[A-Za-z0-9_]{1,64}$")


class MailError(Exception):
    """Sending failed. The text never holds the password."""


# ------------------------------------------------------------------------------------------------------------------------------ helpers
def scrub(text, secrets=()):
    """Every secret value replaced by [redacted] (the same rule as backup_logic.scrub)."""
    out = str(text)
    for v in secrets or ():
        if v and len(str(v)) >= 4:
            out = out.replace(str(v), "[redacted]")
    return out


def flat(text, limit=None):
    """One line: CR, LF, TAB and other control characters become spaces (no header injection)."""
    out = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or "")).strip()
    out = re.sub(r" {2,}", " ", out)
    return out[:limit] if limit else out


def _addr_ok(a):
    return bool(a) and len(a) <= 254 and bool(_ADDR.match(a))


def _int(v, name):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None


# ------------------------------------------------------------------------------------------------------------------------------ settings
def clean_mail_settings(values, current=None):
    """The owner's alert e-mail values, checked. Only the known keys are kept (never a password, a CA file or anything else). ValueError if a value is not allowed.
    `current`: the saved values, for the checks that look at the whole (a login needs STARTTLS; switching on needs a recipient, a server and a sender)."""
    out = {}
    for k, v in (values or {}).items():
        if k not in MAIL_KEYS:
            continue
        if k in ("alert_email_enabled", "alert_smtp_starttls"):
            out[k] = 1 if _int(v if v not in (None, "") else 0, k) else 0
        elif k == "alert_smtp_port":
            p = _int(v, k)
            if not 1 <= p <= 65535:
                raise ValueError("the SMTP port is 1 to 65535")
            out[k] = p
        elif k == "alert_email_to":
            s = str(v or "")
            if re.search(r"[\r\n\x00]", s):
                raise ValueError("the recipient address is not valid")
            parts = [x.strip() for x in re.split(r"[,;]", s) if x.strip()]
            if len(parts) > MAX_RECIPIENTS:
                raise ValueError(f"at most {MAX_RECIPIENTS} recipients")
            if not all(_addr_ok(x) for x in parts):
                raise ValueError("the recipient address is not valid")
            out[k] = ", ".join(parts)
        elif k == "alert_email_from":
            s = str(v or "").strip()
            if s and not _addr_ok(s):
                raise ValueError("the sender address is not valid")
            out[k] = s
        elif k == "alert_smtp_host":
            s = str(v or "").strip()
            if s and not _HOST.match(s):
                raise ValueError("the SMTP server name is not valid")
            out[k] = s
        elif k == "alert_smtp_user":
            s = str(v or "")
            if re.search(r"[\r\n\x00]", s) or len(s) > 254:
                raise ValueError("the SMTP login is not valid")
            out[k] = s.strip()
    merged = dict(MAIL_DEFAULTS)
    merged.update(current or {})
    merged.update(out)
    if merged.get("alert_smtp_user") and not int(merged.get("alert_smtp_starttls") or 0):
        raise ValueError("a login needs STARTTLS (the password would cross the network in clear)")
    if int(merged.get("alert_email_enabled") or 0) and not ready(mail_config(merged)):
        raise ValueError("switching the alert e-mail on needs a recipient, an SMTP server and a sender address")
    return out


def mail_config(s):
    """{host, port, user, starttls, sender, to: [..]} from the settings (defaults filled in)."""
    m = dict(MAIL_DEFAULTS)
    m.update({k: v for k, v in (s or {}).items() if v is not None})
    user = str(m.get("alert_smtp_user") or "").strip()
    sender = str(m.get("alert_email_from") or "").strip() or (user if _addr_ok(user) else "")
    return {"host": str(m.get("alert_smtp_host") or "").strip(), "port": int(m.get("alert_smtp_port") or 587), "user": user,
            "starttls": 1 if int(m.get("alert_smtp_starttls") if m.get("alert_smtp_starttls") not in (None, "") else 1) else 0, "sender": sender,
            "to": [x.strip() for x in str(m.get("alert_email_to") or "").split(",") if x.strip()]}


def ready(cfg):
    return bool(cfg.get("host") and cfg.get("to") and cfg.get("sender"))


# ------------------------------------------------------------------------------------------------------------------------------ message
def build_message(subject, body, cfg, site="", source="", now=None, secrets=(), held=0):
    """The alert e-mail. Subject "[PARIS alert] <site>: <alert>"; the text, the site, the time (UTC) and who sent it; an Arabic line; never a secret."""
    now = time.time() if now is None else now
    when = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now))
    site_f = flat(scrub(site, secrets), 80) or "PARIS"
    subj = flat(scrub(subject, secrets))
    lines = ["PARIS ERP alert", "", subj]
    detail = scrub(str(body or ""), secrets).strip()
    if detail and detail != subj:
        lines += ["", detail[:2000]]
    lines += ["", f"Site: {site_f}", f"Time: {when}"]
    if source:
        lines.append(f"Sent by: {flat(scrub(source, secrets), 200)}")
    if held:
        lines += ["", f"{int(held)} more alert(s) were held back by the rate limit since the last message (no alert storm); every alert is in the backup log."]
    lines += ["", f"تنبيه من نظام باريس ({site_f}): {subj}", "", "This message was sent automatically. Do not reply to it."]
    msg = email.message.EmailMessage()
    msg["Subject"] = flat(f"[PARIS alert] {site_f}: {subj}", SUBJECT_MAX)
    msg["From"] = cfg.get("sender") or ""
    msg["To"] = ", ".join(cfg.get("to") or [])
    msg["Date"] = email.utils.formatdate(now, usegmt=True)
    msg["Message-ID"] = email.utils.make_msgid("paris-alert", domain="paris-erp.invalid")
    msg["Auto-Submitted"] = "auto-generated"
    msg["X-Auto-Response-Suppress"] = "All"
    msg.set_content("\n".join(lines) + "\n", charset="utf-8")
    return msg


def send_mail(cfg, msg, password="", ca_file=None, timeout=10):
    """Send through SMTP. STARTTLS (when on) with the certificate VERIFIED (system trust store, or `ca_file`) before anything else; the login only after it.
    Raises MailError (its text never holds the password)."""
    host, port, user, starttls = cfg.get("host"), int(cfg.get("port") or 587), cfg.get("user") or "", int(cfg.get("starttls") or 0)
    if not ready(cfg):
        raise MailError("the alert e-mail is not set up (recipient, SMTP server, sender)")
    if user and not starttls:
        raise MailError("refused: a login needs STARTTLS (the password would cross the network in clear)")
    if user and not password:
        raise MailError("no SMTP password is set")
    try:
        s = smtplib.SMTP(host, port, timeout=timeout, local_hostname="paris-erp.invalid")
        try:
            s.ehlo()
            if starttls:
                if not s.has_extn("starttls"):
                    raise MailError("the SMTP server does not offer STARTTLS: nothing was sent (not even the login)")
                ctx = ssl.create_default_context(cafile=ca_file) if ca_file else ssl.create_default_context()
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                s.starttls(context=ctx)
                s.ehlo()
            if user:
                s.login(user, password)
            s.send_message(msg, from_addr=cfg.get("sender"), to_addrs=list(cfg.get("to") or []))
        finally:
            try:
                s.quit()
            except Exception:  # noqa: BLE001
                s.close()
    except MailError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise MailError(flat(scrub(f"{type(exc).__name__}: {exc}", [password]), 300)) from None


# ------------------------------------------------------------------------------------------------------------------------------ de-duplication, rate limit
def alert_key(subject, key=None):
    """The same alert = the same key: numbers (times, counts) do not make a new alert; an explicit key wins."""
    if key:
        base = "k:" + str(key)
    else:
        base = "s:" + re.sub(r"\d+", "#", flat(subject).lower())[:300]
    return hashlib.sha256(base.encode()).hexdigest()[:24]


def limit_decide(state, key, now):
    """(send?, new state, held count to tell in this mail). state is JSON: {keys: {key: last sent}, sent: [times], held: n}."""
    st = copy.deepcopy(state) if isinstance(state, dict) else {}
    keys = {k: v for k, v in (st.get("keys") or {}).items() if now - float(v) < REPEAT_S}
    sent = [t for t in (st.get("sent") or []) if now - float(t) < 3600]
    held = int(st.get("held") or 0)
    if key in keys or len(sent) >= MAX_PER_HOUR:
        return False, {"keys": keys, "sent": sent, "held": held + 1}, 0
    keys[key] = now
    sent.append(now)
    return True, {"keys": keys, "sent": sent, "held": 0}, held


# ------------------------------------------------------------------------------------------------------------------------------ the OUTSIDE monitor: decisions
MONITOR_TEXT = {
    "site_down": "the PARIS web site does not answer (ping)",
    "db_unreachable": "the main database server cannot be reached",
    "db_read_only": "the main database is READ-ONLY (fenced): sales cannot be saved",
    "witness_down": "the witness does not answer (split-brain guard)",
    "app_heartbeat_old": "the application's heartbeat is too old (the scheduler or the site is stuck)",
}


def monitor_step(state, problems, now, confirm_runs=2):
    """(events, new state). problems = {code: detail} seen this run. A problem raises ONE event after `confirm_runs` runs in a row; it clears (one event) after
    `confirm_runs` good runs. An event counts as done only when monitor_mark() records it (the mail went), so a failed mail is tried again next run."""
    st = copy.deepcopy(state) if isinstance(state, dict) else {}
    bad, good, alerted = dict(st.get("bad") or {}), dict(st.get("good") or {}), dict(st.get("alerted") or {})
    confirm = max(1, int(confirm_runs or 1))
    for code in MONITOR_TEXT:
        if code in problems:
            bad[code] = int(bad.get(code) or 0) + 1
            good.pop(code, None)
        else:
            bad.pop(code, None)
            if code in alerted:
                good[code] = int(good.get(code) or 0) + 1
    events = []
    for code in MONITOR_TEXT:
        if code in problems and code not in alerted and bad.get(code, 0) >= confirm:
            events.append(("raise", code, str(problems[code])))
        elif code not in problems and code in alerted and good.get(code, 0) >= confirm:
            events.append(("clear", code, str((alerted[code] or {}).get("detail") or "")))
    st.update({"bad": bad, "good": good, "alerted": alerted, "last_run": now})
    return events, st


def monitor_mark(state, event, now):
    st = copy.deepcopy(state)
    kind, code, detail = event
    alerted, good = dict(st.get("alerted") or {}), dict(st.get("good") or {})
    if kind == "raise":
        alerted[code] = {"since": now, "detail": detail}
    else:
        alerted.pop(code, None)
        good.pop(code, None)
    st["alerted"], st["good"] = alerted, good
    return st


def monitor_subject(event):
    kind, code, _d = event
    return MONITOR_TEXT[code] if kind == "raise" else f"BACK TO NORMAL: {MONITOR_TEXT[code]} - fixed"


# ------------------------------------------------------------------------------------------------------------------------------ the OUTSIDE monitor: probes
def probe_site(url, host_header="", timeout=5):
    """'' when GET <url>/api/method/ping answers pong, else why not. Direct (no proxy), certificate verified for https."""
    try:
        req = urllib.request.Request(url.rstrip("/") + "/api/method/ping", headers={"Accept": "application/json", "User-Agent": "paris-alert-monitor"})
        if host_header:
            req.add_header("Host", host_header)
            req.add_header("X-Frappe-Site-Name", host_header)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        with opener.open(req, timeout=timeout) as r:
            body = r.read(4096).decode("utf-8", "replace")
            if r.status == 200 and "pong" in body:
                return ""
            return f"HTTP {r.status}"
    except Exception as exc:  # noqa: BLE001
        return flat(f"{type(exc).__name__}: {exc}", 200)


def probe_tcp(host, port, timeout=5):
    """'' when a TCP connection opens (the witness's protocol may change: this is a plain reachability probe)."""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return ""
    except Exception as exc:  # noqa: BLE001
        return flat(f"{type(exc).__name__}: {exc}", 200)


def db_query(m, sql):
    """(ok, first line of output or the error). The login is in the defaults file: never on the command line."""
    args = [m["db_client"], f"--defaults-extra-file={m['db_defaults_file']}", "-h", m["db_host"], "-P", str(int(m["db_port"])),
            f"--connect-timeout={int(m['timeout'])}", "-N", "-B"]
    if m.get("db_ssl_ca"):
        args += [f"--ssl-ca={m['db_ssl_ca']}", "--ssl-verify-server-cert"]
    args += ["-e", sql]
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=int(m["timeout"]) * 3 + 5, stdin=subprocess.DEVNULL)
    except Exception as exc:  # noqa: BLE001
        return False, flat(f"{type(exc).__name__}: {exc}", 200)
    if r.returncode != 0:
        return False, flat((r.stderr or r.stdout or f"exit {r.returncode}").strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else f"exit {r.returncode}", 200)
    lines = [x for x in (r.stdout or "").splitlines() if x.strip()]
    return True, (lines[0].strip() if lines else "")


def check_all(m):
    """{code: detail} of every problem seen now."""
    probs = {}
    if m.get("site_url"):
        why = probe_site(m["site_url"], m.get("site_host", ""), int(m["timeout"]))
        if why:
            probs["site_down"] = why
    if m.get("db_host"):
        ok, out = db_query(m, "SELECT @@global.read_only")
        if not ok:
            probs["db_unreachable"] = out
        else:
            if out.strip() not in ("0", "OFF"):
                probs["db_read_only"] = f"@@global.read_only = {flat(out, 20)}"
            hb = int(m.get("heartbeat_max_minutes") or 0)
            if hb > 0:
                ok2, age = db_query(m, f"SELECT UNIX_TIMESTAMP() - beat_ts FROM `{m['db_name']}`.`tabPARIS Alert Heartbeat` WHERE name = 'app'")
                if not ok2:
                    probs["app_heartbeat_old"] = f"the heartbeat cannot be read: {age}"
                elif not age.strip().lstrip("-").isdigit():
                    probs["app_heartbeat_old"] = "no heartbeat row (are the application's alert e-mails switched on?)"
                elif int(age) > hb * 60:
                    probs["app_heartbeat_old"] = f"last heartbeat {int(age) // 60} minute(s) ago (limit {hb})"
    if m.get("witness_host") and m.get("witness_port"):
        why = probe_tcp(m["witness_host"], m["witness_port"], int(m["timeout"]))
        if why:
            probs["witness_down"] = why
    return probs


# ------------------------------------------------------------------------------------------------------------------------------ the OUTSIDE monitor: main
def read_config(path):
    """(monitor dict, smtp cfg, password, ca_file). Refuses (ValueError) a file that others can read (it holds the SMTP password)."""
    st = os.stat(path)
    if st.st_mode & 0o077:
        raise ValueError(f"refused: {path} holds the SMTP password and must be mode 0600 (chmod 0600 {path})")
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise ValueError(f"refused: {path} must belong to the user that runs the monitor (mode 0600)")
    cp = configparser.ConfigParser(interpolation=None)
    with open(path, encoding="utf-8") as fh:
        cp.read_file(fh)
    mon = dict(cp["monitor"]) if cp.has_section("monitor") else {}
    sm = dict(cp["smtp"]) if cp.has_section("smtp") else {}
    m = {"name": flat(mon.get("name") or socket.gethostname(), 60), "site_url": mon.get("site_url", "").strip(), "site_host": mon.get("site_host", "").strip(),
         "db_host": mon.get("db_host", "").strip(), "db_port": int(mon.get("db_port") or 3306), "db_name": mon.get("db_name", "").strip(),
         "db_defaults_file": mon.get("db_defaults_file", "").strip(), "db_client": mon.get("db_client", "").strip() or "mariadb",
         "db_ssl_ca": mon.get("db_ssl_ca", "").strip(), "witness_host": mon.get("witness_host", "").strip(), "witness_port": int(mon.get("witness_port") or 0),
         "heartbeat_max_minutes": int(mon.get("heartbeat_max_minutes") or 0), "confirm_runs": int(mon.get("confirm_runs") or 2),
         "state_file": mon.get("state_file", "").strip() or os.path.join(os.path.dirname(os.path.abspath(path)), "paris_alert_monitor.state.json"),
         "timeout": max(1, int(mon.get("timeout") or 5))}
    if m["db_host"] and not (m["db_defaults_file"] and _DBNAME.match(m["db_name"] or "x")):
        raise ValueError("db_defaults_file is needed (the database login is never on a command line) and db_name must be a plain name")
    if m["db_host"] and m["heartbeat_max_minutes"] and not _DBNAME.match(m["db_name"]):
        raise ValueError("db_name must be a plain name")
    smtp_values = {"alert_email_enabled": 1, "alert_email_to": sm.get("to", ""), "alert_email_from": sm.get("sender", ""), "alert_smtp_host": sm.get("host", ""),
                   "alert_smtp_port": sm.get("port") or 587, "alert_smtp_user": sm.get("user", ""), "alert_smtp_starttls": sm.get("starttls", "1")}
    cfg = mail_config(clean_mail_settings(smtp_values))
    return m, cfg, sm.get("password", ""), (sm.get("ca_file", "").strip() or None)


def _load_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            s = json.load(fh)
        return s if isinstance(s, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _save_state(path, state):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(state, fh, sort_keys=True)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    test = bool(argv) and argv[0] == "--test-mail"
    if test:
        argv = argv[1:]
    if len(argv) != 1:
        print("usage: paris_alert_monitor.py [--test-mail] <config.ini>   (config mode 0600, see docs/PARIS_DATA_PROTECTION.md, B6)")
        return 2
    password = ""
    try:
        m, cfg, password, ca = read_config(argv[0])
    except Exception as exc:  # noqa: BLE001
        print(flat(scrub(f"ERROR {exc}", [password]), 300))
        return 2
    now = time.time()
    if test:
        try:
            send_mail(cfg, build_message(f"test message from the outside monitor on {m['name']}", "If you read this, the outside monitor can reach you.", cfg,
                                         site=m["name"], source=f"the outside monitor on {m['name']}", now=now, secrets=[password]),
                      password, ca_file=ca, timeout=m["timeout"] * 3)
        except MailError as exc:
            print(flat(scrub(f"ERROR the test mail was not sent: {exc}", [password]), 300))
            return 1
        print("OK the test mail was sent to " + ", ".join(cfg["to"]))
        return 0
    lockf = None
    try:
        import fcntl

        lockf = open(m["state_file"] + ".lock", "a")
        os.chmod(m["state_file"] + ".lock", 0o600)
        fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("INFO another run of the monitor is still busy: skipped")
        return 0
    except ImportError:
        pass
    try:
        state = _load_state(m["state_file"])
        probs = check_all(m)
        events, state = monitor_step(state, probs, now, m["confirm_runs"])
        rc = 0
        for ev in events:
            kind, code, detail = ev
            body = (f"Problem: {MONITOR_TEXT[code]}\nWhat the monitor saw: {detail}" if kind == "raise"
                    else f"Fixed: {MONITOR_TEXT[code]}\n(it was: {detail})")
            try:
                send_mail(cfg, build_message(monitor_subject(ev), body, cfg, site=m["name"], source=f"the outside monitor on {m['name']}", now=now,
                                             secrets=[password]), password, ca_file=ca, timeout=m["timeout"] * 3)
                state = monitor_mark(state, ev, now)
                print(f"SENT {kind} {code}")
            except MailError as exc:
                rc = 1
                print(flat(scrub(f"ERROR the mail for {kind} {code} was not sent (tried again next run): {exc}", [password]), 300))
        _save_state(m["state_file"], state)
        print("OK " + (("problems: " + ", ".join(sorted(probs))) if probs else "no problem"))
        return rc
    finally:
        if lockf is not None:
            lockf.close()


if __name__ == "__main__":
    sys.exit(main())
