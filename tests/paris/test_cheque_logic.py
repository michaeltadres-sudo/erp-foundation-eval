"""F10 POST-DATED CHEQUES (D-083, D-094). Pure-Python tests on paris_erp/cheque_logic.py (no Frappe):
  python3 -m pytest -v tests/paris/test_cheque_logic.py
plus static checks of the wiring (doctype permissions, hooks, settings, fixtures) read from the files.
Written first; they fail until cheque_logic.py and the wiring exist. The runtime proof is tests/paris/f10_runtime_attacks.py.
Design (Fable design check of 11 Dec): a cheque a branch manager registers waits for an accountant ("Pending Confirmation", no ledger);
confirming posts a Payment Entry into the owner's cheques-under-collection account (received) or out of the cheques-issued account (issued);
clearing moves the money to the real bank with a Journal Entry dated that day; a bounce, return or cancel is a NEW reversing Journal Entry
dated that day (history is never rewritten, a closed period is never touched)."""
import datetime as dt
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import cheque_logic as Q  # noqa: E402

D = dt.date


# ---- the life of a cheque
@pytest.mark.parametrize("old,new", [
    ("Pending Confirmation", "In Hand"), ("Pending Confirmation", "Cancelled"),
    ("In Hand", "Deposited"), ("In Hand", "Cleared"), ("In Hand", "Bounced"), ("In Hand", "Returned"), ("In Hand", "Cancelled"),
    ("Deposited", "Cleared"), ("Deposited", "Bounced"),
])
def test_allowed_moves_received(old, new):
    assert Q.can_move("Received", old, new)


@pytest.mark.parametrize("old,new", [
    ("Cleared", "Bounced"), ("Cleared", "In Hand"), ("Bounced", "In Hand"), ("Bounced", "Cleared"), ("Cancelled", "In Hand"),
    ("Returned", "In Hand"), ("Deposited", "In Hand"), ("Deposited", "Returned"), ("Deposited", "Cancelled"),
    ("Pending Confirmation", "Cleared"), ("Pending Confirmation", "Bounced"), ("Pending Confirmation", "Deposited"),
    ("In Hand", "Pending Confirmation"), ("In Hand", "In Hand"), ("In Hand", "Nonsense"),
])
def test_refused_moves(old, new):
    assert not Q.can_move("Received", old, new)


def test_issued_cheques_are_never_deposited():
    assert not Q.can_move("Issued", "In Hand", "Deposited")
    assert Q.can_move("Issued", "In Hand", "Cleared")
    assert Q.can_move("Issued", "In Hand", "Bounced")


def test_terminal_states():
    for s in ("Cleared", "Bounced", "Returned", "Cancelled"):
        assert Q.is_terminal(s)
        assert not any(Q.can_move("Received", s, n) for n in Q.STATUSES)
    for s in ("Pending Confirmation", "In Hand", "Deposited"):
        assert not Q.is_terminal(s)


# ---- what each move does to the ledger
def test_ledger_action_of_each_move():
    assert Q.ledger_action("Pending Confirmation", "In Hand") == "post_payment"
    assert Q.ledger_action("Pending Confirmation", "Cancelled") is None          # nothing was posted
    assert Q.ledger_action("In Hand", "Deposited") is None                       # the money is still under collection
    assert Q.ledger_action("In Hand", "Cleared") == "transfer_to_bank"
    assert Q.ledger_action("Deposited", "Cleared") == "transfer_to_bank"
    for old in ("In Hand", "Deposited"):
        assert Q.ledger_action(old, "Bounced") == "reverse"
    for new in ("Returned", "Cancelled"):
        assert Q.ledger_action("In Hand", new) == "reverse"


def test_only_a_received_bounce_flags_the_customer():
    assert Q.flags_customer("Received", "Bounced")
    assert not Q.flags_customer("Issued", "Bounced")
    assert not Q.flags_customer("Received", "Returned")
    assert not Q.flags_customer("Received", "Cancelled")


def test_reason_required_for_every_move_that_reverses_or_cancels():
    for new in ("Bounced", "Returned", "Cancelled"):
        assert Q.needs_reason(new)
    for new in ("In Hand", "Deposited", "Cleared"):
        assert not Q.needs_reason(new)


# ---- the journal lines of each ledger action (accounts as names; amounts always positive)
def test_journal_lines_received():
    clear = Q.journal_lines("Received", "transfer_to_bank", 1500, collection="COLL", issued="ISS", bank="BANK", party_account="DEBT",
                            party_type="Customer", party="C1")
    assert clear == [{"account": "BANK", "debit": 1500.0, "credit": 0.0}, {"account": "COLL", "debit": 0.0, "credit": 1500.0}]
    rev = Q.journal_lines("Received", "reverse", 1500, collection="COLL", issued="ISS", bank="BANK", party_account="DEBT",
                          party_type="Customer", party="C1")
    assert rev == [{"account": "DEBT", "debit": 1500.0, "credit": 0.0, "party_type": "Customer", "party": "C1"},
                   {"account": "COLL", "debit": 0.0, "credit": 1500.0}]


def test_journal_lines_issued():
    clear = Q.journal_lines("Issued", "transfer_to_bank", 800, collection="COLL", issued="ISS", bank="BANK", party_account="CRED",
                            party_type="Supplier", party="S1")
    assert clear == [{"account": "ISS", "debit": 800.0, "credit": 0.0}, {"account": "BANK", "debit": 0.0, "credit": 800.0}]
    rev = Q.journal_lines("Issued", "reverse", 800, collection="COLL", issued="ISS", bank="BANK", party_account="CRED",
                          party_type="Supplier", party="S1")
    assert rev == [{"account": "ISS", "debit": 800.0, "credit": 0.0},
                   {"account": "CRED", "debit": 0.0, "credit": 800.0, "party_type": "Supplier", "party": "S1"}]


def test_journal_lines_always_balance():
    for direction in ("Received", "Issued"):
        for action in ("transfer_to_bank", "reverse"):
            lines = Q.journal_lines(direction, action, 1234.56, collection="C", issued="I", bank="B", party_account="P", party_type="X", party="Y")
            assert round(sum(x["debit"] for x in lines) - sum(x["credit"] for x in lines), 6) == 0


def test_journal_lines_refuse_unknown_action():
    with pytest.raises(ValueError):
        Q.journal_lines("Received", "post_payment", 1, collection="C", issued="I", bank="B", party_account="P", party_type="X", party="Y")


# ---- what a cheque must carry
def test_check_cheque_accepts_a_good_one():
    assert Q.check_cheque({"direction": "Received", "cheque_no": "000123", "bank_name": "Bank Misr", "amount": 2500, "cheque_date": D(2027, 1, 30),
                           "received_on": D(2026, 12, 11)}) == []


@pytest.mark.parametrize("bad,code", [
    ({"amount": 0}, "amount"), ({"amount": -5}, "amount"), ({"amount": 10 ** 10}, "amount"),
    ({"cheque_no": ""}, "cheque_no"), ({"cheque_no": "12 34;--"}, "cheque_no"), ({"cheque_no": "1" * 31}, "cheque_no"),
    ({"bank_name": ""}, "bank_name"), ({"direction": "Sideways"}, "direction"),
    ({"cheque_date": None}, "cheque_date"),
    ({"cheque_date": D(2029, 12, 12)}, "cheque_date"),              # more than two years after it was received
    ({"cheque_date": D(2025, 12, 1)}, "cheque_date"),               # stale: more than six months before it was received (Egypt: a cheque goes stale)
])
def test_check_cheque_refuses(bad, code):
    good = {"direction": "Received", "cheque_no": "000123", "bank_name": "Bank Misr", "amount": 2500, "cheque_date": D(2027, 1, 30),
            "received_on": D(2026, 12, 11)}
    good.update(bad)
    assert code in Q.check_cheque(good)


def test_cheque_no_is_normalised():
    assert Q.norm_no(" 00-123 ") == "00-123"
    assert Q.norm_no("ab12") == "AB12"


# ---- the due list
def _c(name, date, status="In Hand", alerted=None, direction="Received", amount=100.0, branch="WH-A"):
    return {"name": name, "cheque_date": date, "status": status, "alerted_on": alerted, "direction": direction, "amount": amount, "branch": branch,
            "party": "P-" + name, "party_name": "Party " + name, "cheque_no": "N" + name, "bank_name": "B"}


def test_due_within_days_ahead_includes_late_ones_and_skips_closed():
    today = D(2026, 12, 11)
    rows = [_c("a", D(2026, 12, 11)), _c("b", D(2026, 12, 18)), _c("c", D(2026, 12, 19)), _c("d", D(2026, 12, 1)),
            _c("e", D(2026, 12, 12), status="Cleared"), _c("f", D(2026, 12, 12), status="Deposited"), _c("g", D(2026, 12, 12), status="Pending Confirmation"),
            _c("h", D(2026, 12, 12), status="Bounced")]
    assert [r["name"] for r in Q.due(rows, today, 7)] == ["d", "a", "f", "g", "b"]


def test_due_days_ahead_zero_means_today_and_late_only():
    today = D(2026, 12, 11)
    assert [r["name"] for r in Q.due([_c("a", today), _c("b", D(2026, 12, 12))], today, 0)] == ["a"]


def test_to_alert_once_per_cheque():
    today = D(2026, 12, 11)
    rows = [_c("a", today), _c("b", today, alerted=D(2026, 12, 10))]
    assert [r["name"] for r in Q.to_alert(rows, today, 7)] == ["a"]


def test_days_ahead_bounds():
    assert Q.days_ahead(None) == Q.DEFAULT_DAYS_AHEAD == 7
    assert Q.days_ahead(0) == 0
    assert Q.days_ahead(14) == 14
    with pytest.raises(ValueError):
        Q.days_ahead(61)
    with pytest.raises(ValueError):
        Q.days_ahead(-1)


def test_owner_message_counts_and_lists_without_sending():
    today = D(2026, 12, 11)
    rows = [_c(str(i), today, amount=100.0 * (i + 1)) for i in range(12)] + [_c("x", today, direction="Issued", amount=999.0)]
    text = Q.owner_message(rows, today)
    assert "PARIS" in text and "2026-12-11" in text
    assert "شيكات" in text
    assert "12" in text                          # received count
    assert "999.00" in text                      # issued total
    assert text.count("\n- ") == Q.MAX_LISTED
    assert len(text) <= 1000


# ---- wiring (static)
def _json(p):
    return json.loads((PKG / p).read_text(encoding="utf-8"))


def test_doctype_permissions():
    d = _json("paris_erp/doctype/paris_cheque/paris_cheque.json")
    perms = {p["role"]: p for p in d["permissions"]}
    assert set(perms) == {"Accounts Manager", "Accounts User", "PARIS Branch Manager", "System Manager"}
    for p in perms.values():
        assert not p.get("delete")
        assert not p.get("submit")
        assert not p.get("import")
    assert perms["PARIS Branch Manager"].get("create") and not perms["PARIS Branch Manager"].get("write")
    assert not perms["System Manager"].get("write") and not perms["System Manager"].get("create")
    fields = {f["fieldname"]: f for f in d["fields"]}
    for f in ("status", "payment_entry", "clear_journal", "reverse_journal", "confirmed_by", "alerted_on"):
        assert fields[f].get("read_only"), f
    assert set(fields["status"]["options"].split("\n")) == set(Q.STATUSES)


def test_hooks_wired():
    hooks = (PKG / "hooks.py").read_text(encoding="utf-8")
    assert "paris_erp.cheques.guard_ledger" in hooks
    assert '"PARIS Cheque"' in hooks and "paris_erp.cheques.q_cheque" in hooks and "paris_erp.cheques.cheque_permission" in hooks
    assert "paris_erp.cheques.scheduled" in hooks
    assert "paris_erp.cheques.validate_customer" in hooks


def test_money_doctype_for_the_blind_rules():
    blind = (PKG / "blind.py").read_text(encoding="utf-8")
    assert '"PARIS Cheque"' in blind


def test_settings_owner_only():
    s = _json("paris_erp/doctype/paris_settings/paris_settings.json")
    fields = {f["fieldname"]: f for f in s["fields"]}
    for f in ("cheque_alert_days_ahead", "cheque_collection_account", "cheque_issued_account"):
        assert fields[f]["permlevel"] == 1, f
    limits = (PKG / "limits.py").read_text(encoding="utf-8")
    assert "CHEQUE_OWNER_FIELDS" in limits


def test_customer_flag_fields_read_only():
    cf = {f["name"]: f for f in _json("fixtures/custom_field.json")}
    for n in ("Customer-paris_bounced_cheques", "Customer-paris_last_bounced_on"):
        assert cf[n]["read_only"] == 1 and cf[n]["module"] == "PARIS ERP"
