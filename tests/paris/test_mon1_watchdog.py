"""MON-1 (D-133 (3)): the OUTSIDE watchdog (scripts/paris_health_watchdog.py), which runs from cron outside the site (on the server host or the standby),
so that "the site is down" can be seen at all. Standard library only. Every reader is injected here: no network, no real disk or memory reading, and
NOTHING is sent (dry run: events go to the outbox file only; the mail function is a recorder that must stay unused)."""
import importlib.util
import json
import os
import pathlib
import stat

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("paris_health_watchdog", ROOT / "scripts" / "paris_health_watchdog.py")
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)
T0 = 1_800_000_000


class Box:
    """The injected readers of one run."""

    def __init__(self, ping=(True, 120, ""), disk=60.0, ram=50.0, hb_age_s=60):
        self.ping, self.disk, self.ram, self.hb_age_s = ping, disk, ram, hb_age_s
        self.sent = []

    def readers(self):
        return {"ping": lambda cfg: self.ping, "disk": lambda path: self.disk, "ram": lambda: self.ram,
                "heartbeat_age_s": lambda path, now: self.hb_age_s, "send": lambda *a, **k: self.sent.append(a)}


def cfg(tmp, **kw):
    c = W.defaults()
    c.update({"name": "test-standby", "site_url": "http://site.invalid", "disk_paths": [str(tmp)], "heartbeat_file": str(tmp / "hb"),
              "state_file": str(tmp / "state.json"), "outbox_file": str(tmp / "outbox.jsonl"), "status_file": str(tmp / "status.json")})
    c.update(kw)
    return c


def outbox(tmp):
    p = tmp / "outbox.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_defaults_are_a_dry_run():
    assert W.defaults()["dry_run"] == 1


def test_healthy_run_writes_status_and_nothing_else(tmp_path):
    b = Box()
    r = W.run(cfg(tmp_path), now=T0, readers=b.readers())
    assert r["events"] == [] and r["summary"] == "ok"
    st = json.loads((tmp_path / "status.json").read_text())
    assert st["name"] == "test-standby" and st["at"] == T0 and st["summary"] == "ok" and st["problems"] == []
    assert outbox(tmp_path) == [] and b.sent == []


def test_site_down_alerts_once_and_recovers_once(tmp_path):
    b = Box(ping=(False, None, "ConnectionRefusedError"))
    c = cfg(tmp_path)
    kinds = []
    for i in range(5):
        kinds += [e["kind"] for e in W.run(c, now=T0 + 120 * i, readers=b.readers())["events"]]
    b.ping = (True, 100, "")
    for i in range(5, 9):
        kinds += [e["kind"] for e in W.run(c, now=T0 + 120 * i, readers=b.readers())["events"]]
    assert kinds == ["raise", "clear"]
    ob = outbox(tmp_path)
    assert [(o["kind"], o["code"]) for o in ob] == [("raise", "site_up"), ("clear", "site_up")]
    assert all(o["sent"] == "dry-run (not sent)" for o in ob)
    assert b.sent == []                                   # nothing sent in a dry run


def test_slow_site_alerts(tmp_path):
    b = Box(ping=(True, 6500, ""))
    c = cfg(tmp_path)
    W.run(c, now=T0, readers=b.readers())
    r = W.run(c, now=T0 + 120, readers=b.readers())
    assert [(e["kind"], e["code"]) for e in r["events"]] == [("raise", "response_ms")]
    assert "6.5 ثانية" in r["events"][0]["text"]


def test_low_disk_and_ram(tmp_path):
    b = Box(disk=4.0, ram=3.0)
    c = cfg(tmp_path, confirm_runs=1)
    r = W.run(c, now=T0, readers=b.readers())
    assert {e["code"] for e in r["events"]} == {"disk_free_pct", "ram_free_pct"}


def test_app_heartbeat_too_old_means_the_scheduler_or_site_is_stuck(tmp_path):
    b = Box(hb_age_s=50 * 60)
    c = cfg(tmp_path, confirm_runs=1)
    r = W.run(c, now=T0, readers=b.readers())
    assert [e["code"] for e in r["events"]] == ["app_health_age_min"]


def test_no_heartbeat_file_configured_is_off(tmp_path):
    b = Box(hb_age_s=None)
    r = W.run(cfg(tmp_path, heartbeat_file="", confirm_runs=1), now=T0, readers=b.readers())
    assert r["results"]["app_health_age_min"]["level"] == "off" and r["events"] == []


def test_a_reader_that_crashes_is_unknown_not_an_alert(tmp_path):
    def boom(*a):
        raise OSError("no such disk")

    b = Box()
    rd = b.readers()
    rd["disk"] = boom
    r = W.run(cfg(tmp_path, confirm_runs=1), now=T0, readers=rd)
    assert r["results"]["disk_free_pct"]["level"] == "unknown" and r["events"] == []


def test_real_send_only_when_not_dry_run_and_mail_set_up(tmp_path):
    b = Box(ping=(False, None, "down"))
    c = cfg(tmp_path, confirm_runs=1, dry_run=0)               # no [smtp] section: nothing can be sent, the outbox says so
    W.run(c, now=T0, readers=b.readers())
    assert b.sent == [] and outbox(tmp_path)[0]["sent"] == "no mail set up (outbox only)"
    c2 = cfg(tmp_path / "x", confirm_runs=1, dry_run=0, smtp={"host": "smtp.invalid", "to": ["o@example.com"], "sender": "p@example.com", "port": 587,
                                                               "user": "", "starttls": 1}, smtp_password="")
    (tmp_path / "x").mkdir()
    W.run(c2, now=T0, readers=b.readers())
    assert len(b.sent) == 1                                   # the injected recorder stands in for the SMTP call: still nothing real


def test_failed_mail_is_tried_again_next_run(tmp_path):
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise W.SendError("smtp down")

    b = Box(ping=(False, None, "down"))
    rd = b.readers()
    rd["send"] = flaky
    c = cfg(tmp_path, confirm_runs=1, dry_run=0, smtp={"host": "smtp.invalid", "to": ["o@example.com"], "sender": "p@example.com", "port": 587, "user": "",
                                                       "starttls": 1}, smtp_password="")
    r1 = W.run(c, now=T0, readers=rd)
    r2 = W.run(c, now=T0 + 120, readers=rd)
    assert [e["kind"] for e in r1["events"]] == ["raise"] and [e["kind"] for e in r2["events"]] == ["raise"] and len(calls) == 2
    r3 = W.run(c, now=T0 + 240, readers=rd)
    assert r3["events"] == []


def test_files_are_private(tmp_path):
    b = Box(ping=(False, None, "down"))
    W.run(cfg(tmp_path, confirm_runs=1), now=T0, readers=b.readers())
    for f in ("state.json", "outbox.jsonl", "status.json"):
        assert stat.S_IMODE(os.stat(tmp_path / f).st_mode) & 0o077 == 0, f


def test_status_file_holds_no_secret(tmp_path):
    b = Box(ping=(False, None, "HTTPError 500 password=hunter2-secret"))
    c = cfg(tmp_path, confirm_runs=1, smtp_password="hunter2-secret")
    W.run(c, now=T0, readers=b.readers())
    for f in ("state.json", "outbox.jsonl", "status.json"):
        assert "hunter2-secret" not in (tmp_path / f).read_text(), f


def test_config_file_must_be_private(tmp_path):
    p = tmp_path / "w.ini"
    p.write_text("[watchdog]\nsite_url = http://site.invalid\n")
    os.chmod(p, 0o644)
    with pytest.raises(ValueError):
        W.read_config(str(p))
    os.chmod(p, 0o600)
    c = W.read_config(str(p))
    assert c["site_url"] == "http://site.invalid" and c["dry_run"] == 1 and c["smtp"] is None


def test_config_reads_thresholds_and_smtp(tmp_path):
    p = tmp_path / "w.ini"
    p.write_text("[watchdog]\nsite_url = http://site.invalid\ndry_run = 0\nconfirm_runs = 3\nresponse_bad_ms = 3000\ndisk_paths = /a, /b\n"
                 "[smtp]\nhost = smtp.example.com\nto = o@example.com\nsender = p@example.com\nuser = p@example.com\npassword = pw-123456\n")
    os.chmod(p, 0o600)
    c = W.read_config(str(p))
    assert c["dry_run"] == 0 and c["confirm_runs"] == 3 and c["thresholds"]["response_ms"]["bad"] == 3000 and c["disk_paths"] == ["/a", "/b"]
    assert c["smtp"]["host"] == "smtp.example.com" and c["smtp_password"] == "pw-123456"


def test_lock_skips_a_second_run(tmp_path):
    import fcntl

    c = cfg(tmp_path)
    fh = open(c["state_file"] + ".lock", "a")
    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        assert W.run(c, now=T0, readers=Box().readers()).get("skipped")
    finally:
        fh.close()


def test_main_dry_run_end_to_end_with_a_local_server(tmp_path):
    """The real ping reader against a local HTTP server on 127.0.0.1 (no outside network): up -> ok, stopped -> one alert in the outbox."""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"message":"pong"}')

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    port = srv.server_address[1]
    p = tmp_path / "w.ini"
    p.write_text(f"[watchdog]\nname = t\nsite_url = http://127.0.0.1:{port}\nconfirm_runs = 1\ndisk_paths = {tmp_path}\ndisk_warn_pct = 2\ndisk_bad_pct = 1\nram_warn_pct = 2\nram_bad_pct = 1\nstate_file = {tmp_path}/s.json\n"
                 f"outbox_file = {tmp_path}/outbox.jsonl\nstatus_file = {tmp_path}/status.json\n")
    os.chmod(p, 0o600)
    assert W.main([str(p)]) == 0
    assert json.loads((tmp_path / "status.json").read_text())["problems"] == []
    srv.shutdown()
    srv.server_close()
    assert W.main([str(p)]) == 0
    assert [o["code"] for o in outbox(tmp_path)] == ["site_up"]


def test_script_is_standard_library_only():
    src = (ROOT / "scripts" / "paris_health_watchdog.py").read_text()
    for bad in ("import frappe", "import requests", "from frappe"):
        assert bad not in src
