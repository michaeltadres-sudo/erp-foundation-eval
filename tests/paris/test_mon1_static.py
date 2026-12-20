"""MON-1 static checks: the hooks register the jobs, the page and the guards; the morning summary carries the health line; nothing in MON-1 sends a
WhatsApp message (only queued rows); the update routine has no code path that applies an update."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp" / "paris_erp"
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))


def src(name):
    return (APP / name).read_text(encoding="utf-8")


def test_hooks_register_jobs_page_and_guards():
    h = src("hooks.py")
    assert "paris_erp.health.scheduled" in h and "paris_erp.update_check.scheduled" in h
    assert "paris_erp.health.HealthPage" in h
    for dt in ("PARIS Health Settings", "PARIS Health Event", "PARIS Update Report"):
        assert f'has_permission["{dt}"]' in h and f'permission_query_conditions["{dt}"]' in h
    assert 'before_request.append("paris_erp.health.before_request")' in h
    # the simple-screen guard stays LAST (F36)
    tail = h[h.rindex("paris_erp.health.before_request"):]
    assert 'before_request.append("paris_erp.role_screens.before_request")' in tail


def test_no_whatsapp_send_in_mon1():
    for f in ("health.py", "update_check.py", "health_logic.py", "update_check_logic.py"):
        s = src(f)
        assert not re.search(r"send_whatsapp|whatsapp\.send|\.send_message\(|requests\.post", s), f
    s = src("health.py")
    assert '"status": "Pending"' in s


def test_update_routine_never_runs_bench_update_or_git():
    for f in ("update_check.py", "update_check_logic.py"):
        s = src(f)
        assert not re.search(r"subprocess|os\.system|bench update|git pull|git checkout|migrate", s), f


def test_morning_summary_has_the_health_line():
    from paris_erp import morning_summary_logic as M

    text, used, skipped = M.build_message("2026-12-21", ["overdue"], {"overdue": {"customers": 0}}, health_line="• حالة البرنامج: سليم")
    assert text.splitlines()[-1] == "• حالة البرنامج: سليم"
    assert "health_line" in src("morning_summary.py")


def test_morning_summary_without_health_line_unchanged():
    from paris_erp import morning_summary_logic as M

    a = M.build_message("2026-12-21", ["overdue"], {"overdue": {"customers": 0}})
    b = M.build_message("2026-12-21", ["overdue"], {"overdue": {"customers": 0}}, health_line=None)
    assert a == b


def test_doctypes_have_no_role_permissions():
    import json

    for folder in ("paris_health_settings", "paris_health_event", "paris_update_report"):
        d = json.loads((APP / "paris_erp" / "doctype" / folder / f"{folder}.json").read_text())
        assert d["permissions"] == [], folder
