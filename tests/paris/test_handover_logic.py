"""F25 CASH HANDOVER FROM BRANCHES (D-085, D-108). Pure-Python tests on paris_erp/handover_logic.py (no Frappe):
  python3 -m pytest -v tests/paris/test_handover_logic.py
plus static checks of the wiring (doctype permissions, track_changes, hooks, settings, page) read from the files.
Written first; they fail until handover_logic.py and the wiring exist. The runtime proof is tests/paris/f25_runtime_attacks.py.
Design: a handover is Pending (nothing in the ledger) until the NAMED receiver confirms the amount he counted; the confirmation posts ONE
Journal Entry (receiving account debit, branch cash credit) for the counted amount; a difference (counted != sent) is flagged, logged and the
owner alerted; a rejection or a cancel posts nothing; a confirmed handover is never cancelled or edited."""
import datetime as dt
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import handover_logic as H  # noqa: E402

T = dt.datetime


# ---- the life of a handover
@pytest.mark.parametrize("new", ["Confirmed", "Confirmed with Difference", "Rejected", "Cancelled"])
def test_pending_moves(new):
    assert H.can_move("Pending", new)


@pytest.mark.parametrize("old", ["Confirmed", "Confirmed with Difference", "Rejected", "Cancelled"])
def test_terminal_states_move_nowhere(old):
    assert H.is_terminal(old)
    assert not any(H.can_move(old, n) for n in H.STATUSES)


@pytest.mark.parametrize("old,new", [("Pending", "Pending"), ("Pending", "Nonsense"), ("Nonsense", "Confirmed"), (None, "Confirmed")])
def test_refused_moves(old, new):
    assert not H.can_move(old, new)


def test_only_a_confirmation_posts():
    assert H.posts("Confirmed") and H.posts("Confirmed with Difference")
    for s in ("Pending", "Rejected", "Cancelled"):
        assert not H.posts(s)


# ---- amounts
@pytest.mark.parametrize("v,out", [(100, 100.0), ("250.5", 250.5), (0.01, 0.01), ("1,500", 1500.0), (99999999, 99999999.0)])
def test_good_amounts(v, out):
    assert H.amount(v) == out


@pytest.mark.parametrize("v", [0, -1, "-5", None, "", "abc", float("nan"), float("inf"), 10 ** 9, "1e3", 12.345, True])
def test_bad_amounts(v):
    with pytest.raises(ValueError):
        H.amount(v)


# ---- V25 claim 3: the pending handovers of a cash account never exceed its book balance
@pytest.mark.parametrize("book,pending,amount,over", [
    (1000, 0, 1000, False), (1000, 0, 1000.01, True), (1000, 600, 600, True), (1000, 400, 600, False), (1000, 400, 600.01, True),
    (0, 0, 1, True), (-50, 0, 1, True), (None, None, 1, True), ("1000", "0", "999.99", False), (float("nan"), 0, 1, True), (1000, "x", 1, True)])
def test_over_cash(book, pending, amount, over):
    assert H.over_cash(book, pending, amount) is over


def test_outcome_exact():
    assert H.outcome(1000, 1000) == ("Confirmed", 0.0)


def test_outcome_short_and_over():
    assert H.outcome(1000, 900) == ("Confirmed with Difference", 100.0)        # shortage: positive
    assert H.outcome(1000, 1000.5) == ("Confirmed with Difference", -0.5)      # more counted than sent: negative


def test_outcome_rounding_is_not_a_difference():
    assert H.outcome(0.1 + 0.2, 0.3) == ("Confirmed", 0.0)


# ---- the ledger: one entry, counted amount, receiving account debit, branch cash credit
def test_journal_lines_counted_amount():
    lines = H.journal_lines("Cash BR1", "Main Treasury", 900, cost_center="Main CC")
    assert lines == [
        {"account": "Main Treasury", "debit": 900.0, "credit": 0.0, "cost_center": "Main CC"},
        {"account": "Cash BR1", "debit": 0.0, "credit": 900.0, "cost_center": "Main CC"},
    ]


def test_journal_lines_refuse_same_account_or_nothing():
    with pytest.raises(ValueError):
        H.journal_lines("Cash BR1", "Cash BR1", 10)
    with pytest.raises(ValueError):
        H.journal_lines("Cash BR1", "Treasury", 0)
    with pytest.raises(ValueError):
        H.journal_lines("", "Treasury", 10)


# ---- destinations
def test_kinds():
    assert H.KINDS == ("Main Treasury", "Owner", "Bank Deposit", "Courier")
    assert H.setting_of("Main Treasury") == "handover_treasury_account"
    assert H.setting_of("Owner") == "handover_owner_account"
    assert H.setting_of("Courier") == "handover_transit_account"
    assert H.setting_of("Bank Deposit") is None          # a real bank account chosen when sending
    with pytest.raises(ValueError):
        H.setting_of("Friend")


def test_bank_deposit_needs_a_slip_number():
    assert H.needs_bank_ref("Bank Deposit")
    assert not H.needs_bank_ref("Main Treasury")


# ---- age and the daily list
def test_age_hours():
    assert H.age_hours(T(2026, 12, 1, 8, 0), T(2026, 12, 2, 10, 30)) == 26.5
    assert H.age_hours(T(2026, 12, 2, 11, 0), T(2026, 12, 2, 10, 0)) == 0.0          # a clock ahead never gives a negative age


def test_late_hours_setting():
    assert H.late_hours(None) == 24
    assert H.late_hours("") == 24
    assert H.late_hours(48) == 48
    for bad in (0, -1, 241, "x"):
        with pytest.raises(ValueError):
            H.late_hours(bad)


def _row(name, hours_ago, now, **kw):
    r = {"name": name, "branch": "BR1", "amount": 100.0, "to_kind": "Main Treasury", "to_user": "t@x", "from_user": "m@x",
         "sent_on": now - dt.timedelta(hours=hours_ago), "status": "Pending", "alerted_on": None}
    r.update(kw)
    return r


def test_pending_rows_sorted_oldest_first_with_age():
    now = T(2026, 12, 12, 9, 0)
    rows = H.pending([_row("B", 2, now), _row("A", 30, now), _row("C", 5, now, status="Confirmed")], now)
    assert [r["name"] for r in rows] == ["A", "B"]
    assert rows[0]["age_hours"] == 30.0 and rows[0]["late"] is False        # late is set by to_alert / the caller's hours
    assert rows[0]["sent_on"] == str(now - dt.timedelta(hours=30))


def test_to_alert_once_a_day_and_only_late():
    now = T(2026, 12, 12, 9, 0)
    rows = [_row("A", 30, now), _row("B", 2, now), _row("D", 50, now, alerted_on=now.date()), _row("E", 50, now, status="Cancelled")]
    assert [r["name"] for r in H.to_alert(rows, now, 24)] == ["A"]
    nxt = H.to_alert(rows, now + dt.timedelta(days=1), 24)          # the next morning: every late one again, B now late too
    assert [r["name"] for r in nxt] == ["D", "A", "B"]                # oldest first


def test_owner_message_is_arabic_and_bounded():
    now = T(2026, 12, 12, 9, 0)
    rows = [_row(f"PCH-{i:05d}", 30 + i, now, amount=1000 + i) for i in range(25)]
    text = H.owner_message(H.pending(rows, now), now)
    assert "تسليم" in text and "PCH-00024" in text
    assert len(text) <= 1000
    assert "و15 أخرى" in text                                          # 10 listed, the rest counted


def test_difference_message():
    t = H.difference_message("PCH-00001", "BR1", 1000, 900, "m@x", "t@x")
    assert "PCH-00001" in t and "1,000.00" in t and "900.00" in t and "100.00" in t
    r = H.difference_message("PCH-00002", "BR1", 1000, None, "m@x", "t@x")
    assert "رفض" in r


# ---- wiring (static): the doctype, the hooks, the settings, the page
DOC = PKG / "paris_erp" / "doctype" / "paris_cash_handover" / "paris_cash_handover.json"


def _doc():
    return json.loads(DOC.read_text(encoding="utf-8"))


def test_doctype_keeps_no_version_rows_and_is_never_written_through_the_role_table():
    d = _doc()
    assert d["name"] == "PARIS Cash Handover"
    assert not d.get("track_changes")              # Version rows would hold the whole document for any System Manager
    assert not d.get("is_submittable")
    for p in d["permissions"]:
        assert not any(p.get(k) for k in ("write", "create", "delete", "submit", "cancel", "amend", "share", "import", "export", "report")), p


def test_doctype_fields():
    names = {f["fieldname"]: f for f in _doc()["fields"]}
    for f in ("branch", "company", "from_account", "from_user", "to_kind", "to_user", "to_account", "amount", "sent_on", "status",
              "amount_received", "difference", "confirmed_on", "bank_ref", "journal_entry", "closed_by", "closed_reason", "alerted_on"):
        assert f in names, f
    assert names["status"]["options"].split("\n") == list(H.STATUSES)
    assert names["to_kind"]["options"].split("\n") == list(H.KINDS)


def test_hooks_wired():
    src = (PKG / "hooks.py").read_text(encoding="utf-8")
    for s in ('permission_query_conditions["PARIS Cash Handover"]', 'has_permission["PARIS Cash Handover"]', "paris_erp.cash_handover.guard_ledger",
              "paris_erp.cash_handover.guard_share", "paris_erp.cash_handover.q_version", "paris_erp.cash_handover.version_permission",
              "paris_erp.cash_handover.before_request", "paris_erp.cash_handover.after_auth", "paris_erp.cash_handover.scheduled",
              "paris_erp.cash_handover.guard_file", "paris_erp.cash_handover.validate_settings", "paris_erp.permission_rules.flush_asks"):
        assert s in src, s


def test_settings_fields_owner_only():
    d = json.loads((PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in d["fields"]}
    for n in ("handover_treasury_account", "handover_owner_account", "handover_transit_account", "handover_late_hours"):
        assert n in f and f[n].get("permlevel") == 1, n
        assert n in d["field_order"]
    lim = (PKG / "limits.py").read_text(encoding="utf-8")
    assert "HANDOVER_OWNER_FIELDS" in lim


def test_page_is_arabic_and_calls_the_server_only():
    p = PKG / "paris_erp" / "page" / "paris_cash_handover"
    meta = json.loads((p / "paris_cash_handover.json").read_text(encoding="utf-8"))
    assert meta["name"] == "paris-cash-handover" and "تسليم" in meta["title"]
    js = (p / "paris_cash_handover.js").read_text(encoding="utf-8")
    for m in ("cash_handover.send", "cash_handover.confirm", "cash_handover.reject", "cash_handover.cancel", "cash_handover.my_list"):
        assert m in js, m
    assert 'dir="rtl"' in js


def test_blind_counts_the_handover_as_money():
    assert '"PARIS Cash Handover"' in (PKG / "blind.py").read_text(encoding="utf-8")


def test_v25_send_checks_the_branch_cash_under_a_lock_and_pending_list_refuses_another_branch():
    src = (PKG / "cash_handover.py").read_text(encoding="utf-8")
    send = src.split("def send(", 1)[1].split("\ndef ", 1)[0]
    assert "_branch_cash_left(" in send
    guard = src.split("def _branch_cash_left(", 1)[1].split("\ndef ", 1)[0]
    assert "for update" in guard and "H.over_cash(" in guard and "lock in share mode" in guard
    pl = src.split("def pending_list(", 1)[1].split("\ndef ", 1)[0]
    assert "NOT_YOUR_BRANCH" in pl and pl.index("NOT_YOUR_BRANCH") < pl.index('has_permission("HO-VIEW"')


def test_d113_over_cash_send_is_kept_and_the_owner_alerted_not_refused():
    """D-113 (Michael, 13 Dec 2026): a send over the branch cash is kept and the owner is alerted. D-072: replaces the V25 refusal."""
    src = (PKG / "cash_handover.py").read_text(encoding="utf-8")
    guard = src.split("def _branch_cash_left(", 1)[1].split("\ndef ", 1)[0]
    assert "_deny(" not in guard and "OVER_BRANCH_CASH" not in guard
    send = src.split("def send(", 1)[1].split("\ndef ", 1)[0]
    assert "over_branch_cash" in send and "_alert_over_cash(" in send and '"handover_over_cash"' in send
    alert = src.split("def _alert_over_cash(", 1)[1].split("\ndef ", 1)[0]
    assert "_owner_user()" in alert and "_notify(" in alert and "_safe_whatsapp(" in alert
