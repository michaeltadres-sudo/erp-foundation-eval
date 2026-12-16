"""B6 part ALERT (R5-03 + RB4 F5) unit tests (pure Python, no Frappe, no database; local sockets only):  python3 -m pytest -q tests/paris/test_b6a_alert.py

What is tested (paris_erp/alert_logic.py, scripts/paris_alert_monitor.py, replica_logic.evaluate):
- the owner's alert e-mail settings: checked values, off by default, STARTTLS required by default, a login without STARTTLS refused (the password would cross
  the network in clear), enabling needs a recipient, a server and a sender
- the message: the alert text, the site and the time are in it; NO secret (password, keys) even when the alert text contains one; no header injection
- de-duplication and rate limit (no alert storm, RB2 m6): the same alert once per window, a global cap per hour, the held-back count told in the next message
- sending through a FAKE SMTP server (tests/paris/smtp_sink.py): STARTTLS + login + delivery; a server without STARTTLS or with an untrusted certificate gets
  NOTHING, not even the login; a plain local relay without login when STARTTLS is off
- the outside monitor's decisions: one mail per new problem, nothing while it lasts, one mail on recovery, a failed send is retried, `confirm_runs`
- the outside monitor end to end (the real script, a fake database client, a fake site, a fake witness port, the fake SMTP server): dead site + read-only
  database + silent witness = one mail each, a second run sends nothing, recovery one mail each; heartbeat too old; a config readable by others is refused;
  the database password never goes on a command line; no secret in any mail or output
- RB4 F5: a self-fenced (read-only) primary with a healthy standby is NOT "protected"
"""
import email
import email.policy
import http.server
import json
import os
import pathlib
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from paris_erp import alert_logic as AL  # noqa: E402
from paris_erp import replica_logic as R  # noqa: E402
import smtp_sink  # noqa: E402

PW = "Smtp-Fake-" + "x9Q2" * 4           # fake SMTP password, these tests only
USER = "paris.alerts@example.com"
TO = "owner@example.com"


def _cfg(port, **kw):
    c = {"host": "localhost", "port": port, "user": USER, "starttls": 1, "sender": USER, "to": [TO]}
    c.update(kw)
    return c


def _parse(raw):
    return email.message_from_bytes(raw, policy=email.policy.default)


def _text(raw):
    m = _parse(raw)
    body = m.get_body(("plain",))
    return (m["Subject"] or "") + "\n" + (body.get_content() if body else "")


@pytest.fixture(scope="module")
def tls(tmp_path_factory):
    return smtp_sink.make_tls(str(tmp_path_factory.mktemp("tls")))


@pytest.fixture()
def sink(tls):
    s = smtp_sink.FakeSMTP(tls[0], USER, PW)
    yield s
    s.stop()


# ------------------------------------------------------------------------------------------------------------------------------ settings
def test_defaults_off_starttls_on_port_587():
    d = AL.MAIL_DEFAULTS
    assert d["alert_email_enabled"] == 0 and d["alert_smtp_starttls"] == 1 and d["alert_smtp_port"] == 587


def test_good_settings_are_cleaned():
    c = AL.clean_mail_settings({"alert_email_enabled": "1", "alert_email_to": " Owner@Example.com , second@example.org ", "alert_smtp_host": "smtp.example.com",
                                "alert_smtp_port": "587", "alert_smtp_user": USER, "alert_smtp_starttls": 1, "alert_email_from": USER})
    assert c["alert_email_enabled"] == 1 and c["alert_smtp_port"] == 587 and c["alert_email_to"] == "Owner@Example.com, second@example.org"
    cfg = AL.mail_config(dict(AL.MAIL_DEFAULTS, **c))
    assert cfg["to"] == ["Owner@Example.com", "second@example.org"] and cfg["sender"] == USER and AL.ready(cfg)


@pytest.mark.parametrize("key,value", [
    ("alert_email_to", "not-an-address"), ("alert_email_to", "a@example.com\r\nBcc: evil@example.com"), ("alert_email_to", "a@b.com, c@d.com, e@f.com, g@h.com"),
    ("alert_email_from", "x y@example.com"), ("alert_smtp_host", "smtp example.com"), ("alert_smtp_host", "smtp.example.com\nRCPT"), ("alert_smtp_host", "-bad"),
    ("alert_smtp_port", "0"), ("alert_smtp_port", "70000"), ("alert_smtp_port", "abc"), ("alert_smtp_user", "a\r\nb"), ("alert_smtp_user", "x" * 300),
])
def test_bad_values_refused(key, value):
    with pytest.raises(ValueError):
        AL.clean_mail_settings({key: value})


def test_login_without_starttls_is_refused_the_password_would_go_in_clear():
    with pytest.raises(ValueError):
        AL.clean_mail_settings({"alert_smtp_starttls": 0}, dict(AL.MAIL_DEFAULTS, alert_smtp_user=USER))
    with pytest.raises(ValueError):
        AL.clean_mail_settings({"alert_smtp_starttls": 0, "alert_smtp_user": USER})
    # positive control: a local relay without a login may run without STARTTLS
    assert AL.clean_mail_settings({"alert_smtp_starttls": 0, "alert_smtp_user": ""})["alert_smtp_starttls"] == 0


def test_enabling_needs_a_recipient_a_server_and_a_sender():
    with pytest.raises(ValueError):
        AL.clean_mail_settings({"alert_email_enabled": 1}, dict(AL.MAIL_DEFAULTS))
    with pytest.raises(ValueError):
        AL.clean_mail_settings({"alert_email_enabled": 1, "alert_email_to": TO, "alert_smtp_host": "smtp.example.com", "alert_smtp_user": "plainname"})
    ok = AL.clean_mail_settings({"alert_email_enabled": 1, "alert_email_to": TO, "alert_smtp_host": "smtp.example.com", "alert_smtp_user": USER})
    assert ok["alert_email_enabled"] == 1


def test_unknown_keys_are_ignored_never_a_password_or_a_ca_file():
    c = AL.clean_mail_settings({"alert_smtp_password": "x", "paris_alert_smtp_ca_file": "/tmp/x", "cmd": "y", "alert_email_to": TO})
    assert set(c) == {"alert_email_to"}


# ------------------------------------------------------------------------------------------------------------------------------ message
def test_message_holds_the_alert_site_and_time_and_no_secret():
    m = AL.build_message(f"Backup X FAILED: login {PW} refused", f"key=AKIAFAKE12345 pw={PW}", _cfg(25), site="frontend", source="the application",
                         now=1765000000, secrets=[PW, "AKIAFAKE12345"])
    raw = m.as_bytes()
    txt = _text(raw)
    assert "Backup X FAILED" in txt and "frontend" in txt and "2025-12-06 05:46:40 UTC" in txt and "the application" in txt
    assert PW not in txt and PW.encode() not in raw and "AKIAFAKE12345" not in txt and "[redacted]" in txt
    assert m["To"] == TO and m["From"] == USER and m["Subject"].startswith("[PARIS alert] frontend:")
    assert m["Auto-Submitted"] == "auto-generated"


def test_header_injection_is_flattened():
    m = AL.build_message("disk full\r\nBcc: evil@example.com\r\n\r\nbody", "", _cfg(25), site="s\r\nX-Evil: 1")
    p = _parse(m.as_bytes())
    assert p["Bcc"] is None and p["X-Evil"] is None and "\n" not in p["Subject"]


def test_held_back_count_is_told():
    txt = _text(AL.build_message("x", "", _cfg(25), held=7).as_bytes())
    assert "7 more alert" in txt


def test_arabic_line_and_utf8():
    txt = _text(AL.build_message("x", "", _cfg(25)).as_bytes())
    assert "تنبيه" in txt


# ------------------------------------------------------------------------------------------------------------------------------ de-duplication, rate limit
def test_same_alert_once_per_window_then_again():
    st, k = {}, AL.alert_key("Standby server: the standby server does not answer")
    ok1, st, _h = AL.limit_decide(st, k, 1000)
    ok2, st, _h = AL.limit_decide(st, k, 1000 + 60)
    ok3, st, held = AL.limit_decide(st, k, 1000 + AL.REPEAT_S + 1)
    assert ok1 and not ok2 and ok3 and held == 1


def test_different_alerts_both_go():
    st = {}
    a, st, _ = AL.limit_decide(st, AL.alert_key("Backup A FAILED"), 1000)
    b, st, _ = AL.limit_decide(st, AL.alert_key("Standby server: lag"), 1001)
    assert a and b


def test_global_cap_per_hour_and_the_count_of_held_back_alerts():
    st, sent = {}, 0
    for i in range(AL.MAX_PER_HOUR + 10):
        ok, st, _h = AL.limit_decide(st, f"key-{i}", 2000 + i)
        sent += ok
    assert sent == AL.MAX_PER_HOUR
    ok, st, held = AL.limit_decide(st, "key-late", 2000 + 3601 + AL.MAX_PER_HOUR)
    assert ok and held == 10


def test_alert_key_ignores_times_and_counts_not_words():
    a = AL.alert_key("Sales are NOT protected since 2026-12-16 10:01:02: x")
    b = AL.alert_key("Sales are NOT protected since 2026-12-16 11:41:59: x")
    c = AL.alert_key("Sales are protected again since 2026-12-16 11:41:59: x")
    assert a == b != c and AL.alert_key("anything", "explicit") == AL.alert_key("other", "explicit")


def test_limit_state_survives_json():
    ok, st, _ = AL.limit_decide({}, "k", 5)
    st2 = json.loads(json.dumps(st))
    assert AL.limit_decide(st2, "k", 6)[0] is False


# ------------------------------------------------------------------------------------------------------------------------------ sending (fake SMTP)
def test_starttls_login_and_delivery(sink, tls):
    AL.send_mail(_cfg(sink.port), AL.build_message("Backup FAILED", "", _cfg(sink.port), site="frontend"), PW, ca_file=tls[1])
    assert sink.count() == 1
    m = sink.messages[0]
    assert m["tls"] and m["auth"] == USER and m["to"] == [TO] and m["from"] == USER
    assert "Backup FAILED" in _text(m["data"]) and PW.encode() not in m["data"]
    assert sink.auth_attempts == [{"ok": True, "tls": True}]


def test_no_starttls_offered_nothing_sent_not_even_the_login(tls):
    s = smtp_sink.FakeSMTP(tls[0], USER, PW, offer_starttls=False)
    try:
        with pytest.raises(AL.MailError):
            AL.send_mail(_cfg(s.port), AL.build_message("x", "", _cfg(s.port)), PW, ca_file=tls[1])
        assert s.count() == 0 and s.auth_attempts == [] and s.sessions == 1          # positive control: the client did connect
    finally:
        s.stop()


def test_untrusted_certificate_nothing_sent_not_even_the_login(sink):
    with pytest.raises(AL.MailError):
        AL.send_mail(_cfg(sink.port), AL.build_message("x", "", _cfg(sink.port)), PW, ca_file=None)          # the system trust store does not know the fake CA
    assert sink.count() == 0 and sink.auth_attempts == []


def test_wrong_password_is_an_error_and_nothing_is_delivered(sink, tls):
    with pytest.raises(AL.MailError) as e:
        AL.send_mail(_cfg(sink.port), AL.build_message("x", "", _cfg(sink.port)), "wrong-" + PW, ca_file=tls[1])
    assert sink.count() == 0 and PW not in str(e.value)


def test_plain_local_relay_without_login(tls):
    s = smtp_sink.FakeSMTP(None, None, None)
    try:
        cfg = _cfg(s.port, user="", starttls=0)
        AL.send_mail(cfg, AL.build_message("relay", "", cfg), "")
        assert s.count() == 1 and not s.messages[0]["tls"] and s.auth_attempts == []
    finally:
        s.stop()


def test_login_without_starttls_refused_at_send_time_too():
    s = smtp_sink.FakeSMTP(None, USER, PW)
    try:
        with pytest.raises(AL.MailError):
            AL.send_mail(_cfg(s.port, starttls=0), AL.build_message("x", "", _cfg(s.port)), PW)
        assert s.auth_attempts == [] and s.count() == 0
    finally:
        s.stop()


def test_closed_port_is_a_mail_error_quickly():
    port = _free_port()
    t0 = time.time()
    with pytest.raises(AL.MailError):
        AL.send_mail(_cfg(port), AL.build_message("x", "", _cfg(port)), PW, timeout=3)
    assert time.time() - t0 < 5


# ------------------------------------------------------------------------------------------------------------------------------ outside monitor: decisions
def test_monitor_one_mail_per_new_problem_none_while_it_lasts_one_on_recovery():
    st = {}
    ev, st = AL.monitor_step(st, {"site_down": "refused"}, 100, 1)
    assert ev == [("raise", "site_down", "refused")]
    st = AL.monitor_mark(st, ev[0], 100)
    ev, st = AL.monitor_step(st, {"site_down": "refused"}, 160, 1)
    assert ev == []
    ev, st = AL.monitor_step(st, {}, 220, 1)
    assert ev == [("clear", "site_down", "refused")]
    st = AL.monitor_mark(st, ev[0], 220)
    assert AL.monitor_step(st, {}, 280, 1)[0] == []


def test_monitor_failed_send_is_retried_next_run():
    st = {}
    ev, st = AL.monitor_step(st, {"witness_down": "x"}, 100, 1)          # the mail failed: not marked
    ev2, st = AL.monitor_step(st, {"witness_down": "x"}, 160, 1)
    assert ev2 == [("raise", "witness_down", "x")]


def test_monitor_confirm_runs_two_needs_two_failed_runs():
    st = {}
    ev, st = AL.monitor_step(st, {"site_down": "x"}, 100, 2)
    assert ev == []
    ev, st = AL.monitor_step(st, {}, 160, 2)
    assert ev == []                                                         # a single blip: no mail at all
    ev, st = AL.monitor_step(st, {"site_down": "x"}, 220, 2)
    ev, st = AL.monitor_step(st, {"site_down": "x"}, 280, 2)
    assert ev == [("raise", "site_down", "x")]


def test_monitor_problem_texts_exist():
    assert set(AL.MONITOR_TEXT) == {"site_down", "db_unreachable", "db_read_only", "witness_down", "app_heartbeat_old"}


# ------------------------------------------------------------------------------------------------------------------------------ outside monitor: end to end
def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class _Ping(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = b'{"message":"pong"}' if self.path.startswith("/api/method/ping") else b"{}"
        self.send_response(200 if self.path.startswith("/api/method/ping") else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Env:
    """A fake world for the monitor: a site (http), a witness port, a database client (a script whose answers come from files), the fake SMTP server."""

    def __init__(self, tmp, tls, sink):
        self.tmp, self.sink = tmp, sink
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Ping)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.wit = socket.socket()
        self.wit.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.wit.bind(("127.0.0.1", 0))
        self.wit.listen(8)
        self.wit_port = self.wit.getsockname()[1]
        self.dead_port = _free_port()
        self.mode = os.path.join(tmp, "db_mode")
        self.age = os.path.join(tmp, "db_age")
        self.argv_log = os.path.join(tmp, "argv.log")
        self.set_db("0", "5")
        self.client = os.path.join(tmp, "fake-mariadb")
        with open(self.client, "w") as fh:
            fh.write(f"""#!{sys.executable}
import sys
open({self.argv_log!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')
mode = open({self.mode!r}).read().strip()
if mode == 'down':
    sys.stderr.write("ERROR 2002 (HY000): Can't connect to server on 'db1' (115)\\n"); sys.exit(1)
if 'beat_ts' in ' '.join(sys.argv):
    age = open({self.age!r}).read().strip()
    if age: print(age)
    sys.exit(0)
print(mode)
""")
        os.chmod(self.client, 0o755)
        self.dbcnf = os.path.join(tmp, "db.cnf")
        fd = os.open(self.dbcnf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write("[client]\nuser=paris_alert_mon\npassword=Db-Fake-Pw-123456\n")
        self.state = os.path.join(tmp, "state.json")
        self.cfg = os.path.join(tmp, "monitor.ini")
        self.ca = tls[1]

    def set_db(self, mode, age):
        open(self.mode, "w").write(mode)
        open(self.age, "w").write(age)

    def write(self, site_ok=True, witness_ok=True, confirm=1, heartbeat_minutes=5, mode=0o600):
        site = f"http://127.0.0.1:{self.http.server_address[1]}" if site_ok else f"http://127.0.0.1:{self.dead_port}"
        wp = self.wit_port if witness_ok else self.dead_port
        txt = f"""[monitor]
name = test-standby
site_url = {site}
site_host = frontend
db_host = db1.invalid
db_port = 3306
db_name = _fakedb
db_defaults_file = {self.dbcnf}
db_client = {self.client}
witness_host = 127.0.0.1
witness_port = {wp}
heartbeat_max_minutes = {heartbeat_minutes}
confirm_runs = {confirm}
state_file = {self.state}
timeout = 3

[smtp]
host = localhost
port = {self.sink.port}
user = {USER}
password = {PW}
starttls = 1
sender = {USER}
to = {TO}
ca_file = {self.ca}
"""
        if os.path.exists(self.cfg):
            os.chmod(self.cfg, 0o600)
        with open(self.cfg, "w") as fh:
            fh.write(txt)
        os.chmod(self.cfg, mode)

    def run(self):
        r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "paris_alert_monitor.py"), self.cfg], capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr

    def close(self):
        self.http.shutdown()
        self.wit.close()


@pytest.fixture()
def env(tmp_path, tls, sink):
    e = Env(str(tmp_path), tls, sink)
    yield e
    e.close()


def _subjects(sink, start=0):
    return [_parse(m["data"])["Subject"] for m in sink.messages[start:]]


def test_monitor_healthy_world_sends_nothing(env):
    env.write()
    rc, out = env.run()
    assert rc == 0 and env.sink.count() == 0, out


def test_monitor_dead_site_read_only_db_silent_witness_one_mail_each_then_nothing_then_recovery(env):
    env.write(site_ok=False, witness_ok=False)
    env.set_db("1", "5")
    rc, out = env.run()
    subj = _subjects(env.sink)
    assert rc == 0 and len(subj) == 3, (out, subj)
    assert sum("web site" in s for s in subj) == 1 and sum("READ-ONLY" in s for s in subj) == 1 and sum("witness" in s for s in subj) == 1
    assert all(m["tls"] and m["auth"] == USER for m in env.sink.messages)
    rc, out = env.run()
    assert rc == 0 and env.sink.count() == 3, out                       # the same problems: no second mail
    env.write()
    env.set_db("0", "5")
    rc, out = env.run()
    rec = _subjects(env.sink, 3)
    assert rc == 0 and len(rec) == 3 and all("BACK TO NORMAL" in s for s in rec), (out, rec)
    rc, out = env.run()
    assert env.sink.count() == 6, out
    blob = b"".join(m["data"] for m in env.sink.messages).decode("utf-8", "replace") + "".join(_text(m["data"]) for m in env.sink.messages) + out
    assert PW not in blob and "Db-Fake-Pw-123456" not in blob


def test_monitor_unreachable_db_one_mail_and_no_heartbeat_mail(env):
    env.write()
    env.set_db("down", "")
    rc, out = env.run()
    subj = _subjects(env.sink)
    assert len(subj) == 1 and "cannot be reached" in subj[0], (out, subj)


def test_monitor_old_heartbeat_one_mail_then_recovery(env):
    env.write(heartbeat_minutes=5)
    env.set_db("0", "3600")
    env.run()
    subj = _subjects(env.sink)
    assert len(subj) == 1 and "heartbeat" in subj[0], subj
    env.set_db("0", "")                                                  # no heartbeat row at all is old too
    env.run()
    assert env.sink.count() == 1
    env.set_db("0", "12")
    env.run()
    assert env.sink.count() == 2 and "BACK TO NORMAL" in _subjects(env.sink, 1)[0]


def test_monitor_the_db_password_is_never_on_a_command_line(env):
    env.write()
    env.run()
    argv = open(env.argv_log).read()
    assert argv and all(line.startswith("--defaults-extra-file=") for line in argv.strip().splitlines()) and "Db-Fake-Pw" not in argv


def test_monitor_refuses_a_config_others_can_read(env):
    env.write(site_ok=False, mode=0o644)
    rc, out = env.run()
    assert rc != 0 and env.sink.count() == 0 and "0600" in out and PW not in out


def test_monitor_mail_failure_is_retried(env, tls):
    env.write(witness_ok=False)
    env.sink.stop()
    rc, out = env.run()
    assert rc != 0 and PW not in out
    s2 = smtp_sink.FakeSMTP(tls[0], USER, PW)
    try:
        env.sink = s2
        env.write(witness_ok=False)
        rc, out = env.run()
        assert rc == 0 and s2.count() == 1 and "witness" in _subjects(s2)[0], out
    finally:
        s2.stop()


def test_monitor_test_mail_option(env):
    env.write()
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "paris_alert_monitor.py"), "--test-mail", env.cfg], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and env.sink.count() == 1 and "test" in _subjects(env.sink)[0].lower()


def test_monitor_state_file_is_private(env):
    env.write(witness_ok=False)
    env.run()
    assert stat.S_IMODE(os.stat(env.state).st_mode) == 0o600


# ------------------------------------------------------------------------------------------------------------------------------ RB4 F5
def _p(**kw):
    p = {"reachable": True, "semi_enabled": True, "semi_status": True, "semi_clients": 1, "wait_point": "AFTER_SYNC", "timeout_ms": 2000, "read_only": False}
    p.update(kw)
    return p


def _s(**kw):
    s = {"reachable": True, "io_running": True, "sql_running": True, "lag": 0, "ssl": True, "read_only": True, "semi_slave": True, "last_error": ""}
    s.update(kw)
    return s


def test_self_fenced_primary_with_a_healthy_standby_is_not_protected():
    ev = R.evaluate(_p(read_only=True), _s(), dict(R.DEFAULTS))
    assert "primary_read_only" in ev["problems"] and not ev["protected"] and ev["state"] == "read_only"
    assert R.PROBLEM_TEXT["primary_read_only"] and "primary_read_only" in R.PROTECTION_PROBLEMS
    ok = R.evaluate(_p(), _s(), dict(R.DEFAULTS))                            # positive control
    assert ok["protected"] and ok["problems"] == []


# ------------------------------------------------------------------------------------------------------------------------------ wiring (static)
def _block(text):
    a, b = text.index("# ---- SMTP SINK BEGIN"), text.index("# ---- SMTP SINK END")
    return text[a:b]


def test_the_runtime_script_embeds_the_same_fake_smtp_server():
    here = pathlib.Path(__file__).resolve().parent
    assert _block((here / "smtp_sink.py").read_text()) == _block((here / "b6a_runtime_attacks.py").read_text())


def test_settings_fields_off_by_default_and_no_password_field_in_the_doctype():
    d = json.loads((ROOT / "apps/paris_erp/paris_erp/paris_erp/doctype/paris_backup_settings/paris_backup_settings.json").read_text())
    f = {x["fieldname"]: x for x in d["fields"]}
    for k in ("alert_email_enabled", "alert_email_to", "alert_email_from", "alert_smtp_host", "alert_smtp_port", "alert_smtp_user", "alert_smtp_starttls"):
        assert k in f and k in d["field_order"], k
    assert str(f["alert_email_enabled"].get("default")) == "0" and str(f["alert_smtp_starttls"].get("default")) == "1"
    assert "alert_smtp_password" not in f                                     # the password lives in the encrypted password store only


def test_heartbeat_doctype_is_owner_only_and_the_minute_job_is_registered():
    hooks = (ROOT / "apps/paris_erp/paris_erp/hooks.py").read_text()
    assert "paris_erp.alert_mail.every_minute" in hooks and '"PARIS Alert Heartbeat"' in hooks
    d = json.loads((ROOT / "apps/paris_erp/paris_erp/paris_erp/doctype/paris_alert_heartbeat/paris_alert_heartbeat.json").read_text())
    assert d["permissions"] == [] and any(x["fieldname"] == "beat_ts" for x in d["fields"])


def test_monitor_launcher_is_stdlib_only():
    src = (ROOT / "scripts" / "paris_alert_monitor.py").read_text() + (ROOT / "apps/paris_erp/paris_erp/alert_logic.py").read_text()
    assert "import frappe" not in src and "pymysql" not in src and "requests" not in src.replace("urllib.request", "")
