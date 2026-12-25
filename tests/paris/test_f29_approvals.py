"""F29 owner approvals inbox (D-086): pure tests of paris_erp/approvals_logic.py (no Frappe).
Run: python3 -m pytest -q tests/paris/test_f29_approvals.py"""
import pathlib
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import approvals_logic as L  # noqa: E402

NOW = datetime(2026, 12, 12, 12, 0, 0)


def test_registry_is_sound():
    assert L.registry_problems() == []


def test_registry_lists_every_source_of_the_task():
    keys = set(L.by_key())
    for k in ("expense", "cheque", "discount", "transfer", "stocktake", "purchase_order", "advance", "refund", "month_close", "grant"):
        assert k in keys, k


def test_registry_catches_a_method_outside_the_app():
    bad = L.SOURCES[0]._replace(approve=L.call("frappe.client.set_value", "name"))
    assert any("outside paris_erp" in p for p in L.registry_problems((bad,)))


def test_registry_catches_a_duplicate_key():
    assert any("duplicate" in p for p in L.registry_problems((L.SOURCES[0], L.SOURCES[0])))


def test_registry_catches_a_doc_source_without_filter():
    bad = L.SOURCES[0]._replace(pending={})
    assert L.registry_problems((bad,))


def test_every_document_source_calls_its_own_module():
    """Never weaker: the approve / reject of a document source is the document feature's own method, in its own module."""
    for s in L.SOURCES:
        for c in (s.approve, s.reject):
            if c is not None and c.method not in ("submit", "grant"):
                assert c.method.rsplit(".", 1)[0] == s.module, (s.key, c.method)


def test_decision_values():
    assert L.check_decision("approve") == "approve"
    assert L.check_decision(" Reject ") == "reject"
    for bad in ("", None, "delete", 1, "approve;drop"):
        with pytest.raises(ValueError):
            L.check_decision(bad)


def test_reject_needs_a_reason_approve_does_not():
    with pytest.raises(ValueError):
        L.check_text("reject", "short")
    with pytest.raises(ValueError):
        L.check_text("reject", None)
    assert L.check_text("reject", "  the receipt is not readable  ") == "the receipt is not readable"
    assert L.check_text("approve", None) is None
    assert L.check_text("approve", "ok") == "ok"
    assert len(L.check_text("approve", "x" * 2000)) == L.MAX_TEXT


def test_call_kwargs_use_the_documents_own_arguments():
    c = L.by_key()["refund"].approve
    assert L.call_kwargs(c, "RA-1", "fine") == {"approval": "RA-1", "note": "fine", "approve": 1}
    c = L.by_key()["refund"].reject
    assert L.call_kwargs(c, "RA-1", "not the same item") == {"approval": "RA-1", "note": "not the same item", "approve": 0}
    c = L.by_key()["transfer"].approve
    assert L.call_kwargs(c, "TS-1", None) == {"names": ["TS-1"]}
    c = L.by_key()["cash_move"].reject
    assert L.call_kwargs(c, "CM-1", "too much cash taken") == {"cash_move": "CM-1", "approve": 0}      # no text argument: logged by the inbox
    c = L.by_key()["cheque"].reject
    assert L.call_kwargs(c, "CHQ-1", "registered twice by mistake")["status"] == "Cancelled"


def test_fixed_arguments_are_not_shared_between_calls():
    c = L.by_key()["refund"].approve
    kw = L.call_kwargs(c, "A", None)
    kw["approve"] = 0
    assert L.call_kwargs(c, "B", None)["approve"] == 1


def test_age_and_order():
    assert L.age_hours(NOW - timedelta(hours=5), NOW) == 5.0
    assert L.age_hours("2026-12-12 10:30:00.123", NOW) == 1.5
    assert L.age_hours(None, NOW) == 0.0
    assert L.age_hours(NOW + timedelta(hours=1), NOW) == 0.0          # a clock skew never gives a negative age
    items = [{"source": "b", "name": "2", "age_hours": 1}, {"source": "a", "name": "1", "age_hours": 30}, {"source": "a", "name": "0", "age_hours": 1}]
    assert [x["name"] for x in L.sort_items(items)] == ["1", "0", "2"]


def test_reminder_hours_setting():
    assert L.reminder_hours(None) == L.REMINDER_DEFAULT_HOURS
    assert L.reminder_hours(0) == L.REMINDER_DEFAULT_HOURS
    assert L.reminder_hours("6") == 6
    for bad in (-1, L.REMINDER_MAX_HOURS + 1, "abc"):
        with pytest.raises(ValueError):
            L.reminder_hours(bad)


def test_reminder_text_counts_only_old_items_and_no_amounts():
    items = [{"source": "expense", "name": "E1", "age_hours": 30, "amount": 98765},
             {"source": "expense", "name": "E2", "age_hours": 2, "amount": 11111},
             {"source": "refund", "name": "R1", "age_hours": 25, "amount": 22222}]
    t = L.reminder_text(items, 24, {"expense": "مصروفات", "refund": "مرتجعات"})
    assert t.startswith(L.MARKER)
    assert "2 طلب" in t and "مصروفات: 1" in t and "مرتجعات: 1" in t
    for figure in ("98765", "11111", "22222", "E1", "R1"):
        assert figure not in t
    assert L.reminder_text(items, 48, {}) == ""


def test_grant_plan_keeps_the_owners_ask_rule():
    general_ask = [{"branch": None, "decision": "Ask"}]
    assert L.grant_plan("BR-A", general_ask) == "branch_grant_today"
    assert L.grant_plan("BR-A", [{"branch": "BR-A", "decision": "Ask"}]) == "edit_rule"
    assert L.grant_plan(None, general_ask) == "edit_rule"
    assert L.grant_plan("BR-A", general_ask + [{"branch": "BR-B", "decision": "Ask"}]) == "branch_grant_today"


def test_r29_claim10_age_hours_naive_values_work():
    """R29 claim 10: what the inbox passes (Frappe 16 now_datetime() and stored datetimes are naive; checked on the real site by
    c10_now_datetime_is_naive / c10_stored_datetimes_are_read_back_naive in f29_runtime_attacks.py)."""
    assert L.age_hours(NOW - timedelta(hours=5), NOW) == 5.0
    assert L.age_hours("2026-12-12 09:00:00.123456", NOW) == 3.0
    assert L.age_hours("2026-12-12T09:00:00+02:00", NOW) == 3.0         # a string is cut to its first 19 characters: always naive


def test_r29_claim10_mixed_naive_and_aware_is_a_typeerror_no_path_gives_it():
    """R29 claim 10, the behaviour itself: mixing an aware and a naive datetime raises TypeError (both ways). No inbox path passes an aware
    datetime (see above), so this is documented, not fixed (no defensive change without a real path)."""
    from datetime import timezone
    aware = NOW.replace(tzinfo=timezone.utc)
    with pytest.raises(TypeError):
        L.age_hours(NOW - timedelta(hours=1), aware)
    with pytest.raises(TypeError):
        L.age_hours(aware - timedelta(hours=1), NOW)


# 25 Dec (paris-features run 51741154292 attempt 1): the once-a-day guard's window. The scheduler job (no argument) always starts it at the
# start of the PARIS day, exactly as before; a caller in Python (the runtime test) may only move it LATER within the same day, up to now: never
# earlier (no second reminder from an older window) and never past now.
def test_reminder_window_starts_at_the_start_of_the_day_for_the_job():
    today = NOW.date()
    assert L.reminder_window_start(today, NOW) == datetime(2026, 12, 12, 0, 0, 0)


def test_reminder_window_may_only_move_later_within_the_day():
    today = NOW.date()
    t0 = datetime(2026, 12, 12, 10, 15, 0)
    assert L.reminder_window_start(today, NOW, t0) == t0
    assert L.reminder_window_start(today, NOW, datetime(2026, 12, 11, 23, 0, 0)) == datetime(2026, 12, 12, 0, 0, 0)    # never earlier
    assert L.reminder_window_start(today, NOW, datetime(2026, 12, 13, 1, 0, 0)) == NOW                                 # never past now
    assert L.reminder_window_start(today, NOW, NOW + timedelta(minutes=1)) == NOW


def test_the_job_is_called_without_the_window_and_stays_not_whitelisted():
    root = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
    src = (root / "approvals.py").read_text()
    i = src.index("def scheduled(")
    head = src[i:src.index("\n", i)]
    assert head == "def scheduled(since=None):", head
    assert not src[:i].rstrip("\n").splitlines()[-1].startswith("@")          # no decorator: not whitelisted
    body = src[i:src.index("\nreturn m.name", i) if "\nreturn m.name" in src[i:] else src.index("    return m.name", i)]
    assert "L.reminder_window_start(" in body and '"logged_at": [">=", str(start)]' in body
    assert '"scheduler_events"' not in body
    hooks = (root / "hooks.py").read_text()
    assert 'scheduler_events["cron"].setdefault("0 9 * * *", []).append("paris_erp.approvals.scheduled")' in hooks
