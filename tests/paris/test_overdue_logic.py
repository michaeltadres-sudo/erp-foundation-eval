"""F7 OVERDUE RECEIVABLES ALERTS (D-082, D-088 phase 2). Pure-Python tests on paris_erp/overdue_logic.py (no Frappe):
  python3 -m pytest -v tests/paris/test_overdue_logic.py
plus static checks of the wiring (fixtures, doctype permissions, hooks, report, settings) read from the files.
Written first; they fail until overdue_logic.py and the wiring exist.
Scope rules tested here (the runtime proof is tests/paris/f7_runtime_attacks.py):
  chain-wide (owner, System Manager, Accounts Manager / User): every customer;
  PARIS Branch Manager: only invoices sold in the branches he manages (a wholesale invoice with no branch is never his);
  cashier or any other branch-restricted user: refused."""
import datetime as dt
import json
import pathlib
import sys

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import overdue_logic as O  # noqa: E402

D = dt.date


# ---- credit days: customer override, else the company setting, else 30
def test_credit_days_override_and_default():
    assert O.credit_days(45, 30) == 45
    assert O.credit_days(0, 30) == 30
    assert O.credit_days(None, 60) == 60
    assert O.credit_days(None, None) == O.DEFAULT_CREDIT_DAYS == 30
    assert O.credit_days(0, 0) == 30              # a setting that was never stored reads 0: the default applies, credit is never "due at once" by accident


@pytest.mark.parametrize("bad", [-1, -30])
def test_credit_days_negative_refused(bad):
    with pytest.raises(ValueError):
        O.check_credit_days(bad)


def test_credit_days_upper_bound():
    O.check_credit_days(365)
    with pytest.raises(ValueError):
        O.check_credit_days(366)


# ---- due date: native ERPNext payment terms win; otherwise posting date + credit days
def test_due_date_from_credit_days():
    assert O.due_date(D(2027, 1, 10), 30) == D(2027, 2, 9)
    assert O.due_date("2027-01-10", 0 or 30) == D(2027, 2, 9)


def test_due_date_native_terms_win():
    assert O.due_date(D(2027, 1, 10), 30, native_due=D(2027, 3, 1), has_terms=True) == D(2027, 3, 1)
    # without a payment terms template ERPNext's due date is the posting date (POS): it is NOT used
    assert O.due_date(D(2027, 1, 10), 30, native_due=D(2027, 1, 10), has_terms=False) == D(2027, 2, 9)


def test_stored_due_date_wins_over_recompute():
    """The due date fixed at submit is kept even if the customer's credit days change later."""
    inv = {"posting_date": D(2027, 1, 10), "paris_due_date": D(2027, 1, 25), "payment_terms_template": None, "due_date": D(2027, 1, 10)}
    assert O.invoice_due(inv, 60) == D(2027, 1, 25)
    inv["paris_due_date"] = None
    assert O.invoice_due(inv, 60) == D(2027, 3, 11)


# ---- aging
@pytest.mark.parametrize("days,bucket", [(0, None), (-5, None), (1, "1-30"), (30, "1-30"), (31, "31-60"), (60, "31-60"), (61, "61-90"), (90, "61-90"), (91, "90+"), (400, "90+")])
def test_buckets(days, bucket):
    assert O.bucket(days) == bucket


def test_days_overdue():
    assert O.days_overdue(D(2027, 2, 9), D(2027, 2, 9)) == 0          # due today: not overdue yet
    assert O.days_overdue(D(2027, 2, 9), D(2027, 2, 10)) == 1


def _inv(name, customer, branch, due, outstanding, posting=None):
    return {"name": name, "customer": customer, "customer_name": customer + " name", "branch": branch, "due": due, "outstanding": outstanding,
            "posting_date": posting or due}


def test_build_overdue_groups_by_customer_and_branch():
    today = D(2027, 6, 1)
    invs = [_inv("SI-1", "C1", "W-A", D(2027, 5, 20), 100.0),      # 12 days
            _inv("SI-2", "C1", "W-A", D(2027, 3, 1), 50.0),        # 92 days
            _inv("SI-3", "C1", "W-B", D(2027, 4, 20), 70.0),       # 42 days, other branch: a separate row
            _inv("SI-4", "C2", None, D(2027, 5, 31), 30.0),        # wholesale (no branch), 1 day
            _inv("SI-5", "C2", None, D(2027, 6, 1), 999.0),        # due today: not overdue
            _inv("SI-6", "C3", "W-A", D(2027, 1, 1), 0.004),       # paid (rounding left over): not overdue
            _inv("SI-7", "C3", "W-A", D(2027, 1, 1), -20.0)]       # credit balance: never overdue
    rows = O.build_overdue(invs, today, {"C1": D(2027, 5, 2)})
    by = {(r["customer"], r["branch"]): r for r in rows}
    assert set(by) == {("C1", "W-A"), ("C1", "W-B"), ("C2", None)}
    a = by[("C1", "W-A")]
    assert a["overdue_amount"] == 150.0 and a["invoice_count"] == 2 and a["max_days_overdue"] == 92
    assert a["b_1_30"] == 100.0 and a["b_90_plus"] == 50.0 and a["b_31_60"] == 0 and a["b_61_90"] == 0
    assert a["invoices"] == ["SI-2", "SI-1"]                            # oldest first
    assert a["last_payment_date"] == D(2027, 5, 2)
    assert by[("C1", "W-B")]["b_31_60"] == 70.0
    assert by[("C2", None)]["overdue_amount"] == 30.0 and by[("C2", None)]["last_payment_date"] is None
    assert rows[0]["customer"] == "C1" and rows[0]["branch"] == "W-A"   # largest / oldest first


def test_build_overdue_amounts_rounded():
    rows = O.build_overdue([_inv("A", "C", "W", D(2027, 1, 1), 0.1), _inv("B", "C", "W", D(2027, 1, 1), 0.2)], D(2027, 2, 1), {})
    assert rows[0]["overdue_amount"] == 0.3


def test_customer_totals_across_branches():
    rows = O.build_overdue([_inv("A", "C", "W1", D(2027, 1, 1), 10.0), _inv("B", "C", "W2", D(2027, 1, 1), 5.0), _inv("X", "D", None, D(2027, 1, 1), 7.0)], D(2027, 2, 1), {})
    assert O.customer_totals(rows) == {"C": 15.0, "D": 7.0}


# ---- scope
def test_scope_chain_wide_sees_all():
    rows = [{"branch": "W-A"}, {"branch": "W-B"}, {"branch": None}]
    assert O.scope_rows(rows, None) == rows


def test_scope_manager_sees_only_his_branches_and_never_wholesale():
    rows = [{"branch": "W-A"}, {"branch": "W-B"}, {"branch": None}]
    assert O.scope_rows(rows, ["W-A"]) == [{"branch": "W-A"}]
    assert O.scope_rows(rows, []) == []


def test_scope_mode():
    assert O.scope_mode(chain_wide=True, manager=False) == "all"
    assert O.scope_mode(chain_wide=False, manager=True) == "branches"
    assert O.scope_mode(chain_wide=False, manager=False) == "refused"      # a cashier sees nothing
    assert O.scope_mode(chain_wide=True, manager=True) == "all"


# ---- alert schedule (owner chooses weekly / monthly / every N days; per-customer override)
def test_schedule_normalised():
    assert O.normalize_schedule(None) == "Weekly"
    assert O.normalize_schedule("") == "Weekly"
    assert O.normalize_schedule("Monthly") == "Monthly"
    assert O.normalize_schedule("Every N days") == "Every N days"
    assert O.normalize_schedule("hourly") == "Weekly"


def test_is_due_first_time():
    assert O.is_due("Weekly", 0, None, D(2027, 6, 1)) is True


def test_is_due_weekly():
    assert O.is_due("Weekly", 0, D(2027, 6, 1), D(2027, 6, 7)) is False
    assert O.is_due("Weekly", 0, D(2027, 6, 1), D(2027, 6, 8)) is True


def test_is_due_monthly_is_calendar_month():
    assert O.is_due("Monthly", 0, D(2027, 6, 30), D(2027, 7, 1)) is True
    assert O.is_due("Monthly", 0, D(2027, 6, 1), D(2027, 6, 30)) is False


def test_is_due_every_n_days():
    assert O.is_due("Every N days", 3, D(2027, 6, 1), D(2027, 6, 3)) is False
    assert O.is_due("Every N days", 3, D(2027, 6, 1), D(2027, 6, 4)) is True
    assert O.is_due("Every N days", 0, D(2027, 6, 1), D(2027, 6, 7)) is False      # N missing / 0: falls back to weekly, never every day by accident
    assert O.is_due("Every N days", 0, D(2027, 6, 1), D(2027, 6, 8)) is True


def test_is_due_customer_override_wins():
    assert O.is_due("Monthly", 0, D(2027, 6, 1), D(2027, 6, 3), override_days=2) is True
    assert O.is_due("Weekly", 0, D(2027, 6, 1), D(2027, 6, 20), override_days=30) is False


def test_is_due_never_twice_a_day():
    assert O.is_due("Every N days", 1, D(2027, 6, 1), D(2027, 6, 1)) is False
    assert O.is_due("Weekly", 0, D(2027, 6, 1), D(2027, 6, 1), override_days=1) is False


# ---- optional block of new credit sales (owner setting, default OFF)
def test_block_off_by_default():
    assert O.block_decision(enabled=False, threshold=0, overdue_amount=10_000, credit_sale=True, offline_sync=False) == (False, None)


def test_block_when_on_and_above_threshold():
    blk, why = O.block_decision(enabled=True, threshold=500, overdue_amount=500.01, credit_sale=True, offline_sync=False)
    assert blk is True and "500" in why
    assert O.block_decision(enabled=True, threshold=500, overdue_amount=500, credit_sale=True, offline_sync=False)[0] is False


def test_block_threshold_zero_means_any_overdue():
    assert O.block_decision(enabled=True, threshold=0, overdue_amount=0.01, credit_sale=True, offline_sync=False)[0] is True
    assert O.block_decision(enabled=True, threshold=0, overdue_amount=0, credit_sale=True, offline_sync=False)[0] is False


def test_block_never_a_cash_sale():
    assert O.block_decision(enabled=True, threshold=0, overdue_amount=999, credit_sale=False, offline_sync=False)[0] is False


def test_block_offline_sync_is_posted_and_noted_D008():
    """D-008: a sale made offline is posted when it syncs; it is noted for the owner instead of refused."""
    blk, why = O.block_decision(enabled=True, threshold=0, overdue_amount=999, credit_sale=True, offline_sync=True)
    assert blk is False and why and "offline" in why


# ---- owner message (queued only)
def test_owner_message_arabic_summary():
    rows = O.build_overdue([_inv("A", "C1", "W-A", D(2027, 1, 1), 1000.0), _inv("B", "C2", None, D(2027, 5, 1), 250.5)], D(2027, 6, 1), {})
    msg = O.owner_message(rows, D(2027, 6, 1))
    assert "1,250.50" in msg and "2" in msg
    assert "C1 name" in msg
    assert len(msg) <= 1000


def test_owner_message_lists_at_most_ten_customers():
    invs = [_inv(f"S{i}", f"C{i:02d}", "W", D(2027, 1, 1), 10.0 + i) for i in range(15)]
    msg = O.owner_message(O.build_overdue(invs, D(2027, 6, 1), {}), D(2027, 6, 1))
    assert msg.count("\n- ") == 10


# ---- wiring read from the files
def _fields():
    return {(x["dt"], x["fieldname"]): x for x in json.loads((PKG / "fixtures" / "custom_field.json").read_text())}


def test_custom_fields():
    f = _fields()
    for key in (("Customer", "paris_credit_days"), ("Customer", "paris_overdue_alert_days"), ("Sales Invoice", "paris_due_date")):
        assert key in f and f[key]["module"] == "PARIS ERP"
    assert f[("Customer", "paris_credit_days")]["fieldtype"] == "Int"
    assert f[("Sales Invoice", "paris_due_date")]["fieldtype"] == "Date"
    assert f[("Sales Invoice", "paris_due_date")]["read_only"] == 1 and f[("Sales Invoice", "paris_due_date")].get("allow_on_submit", 0) == 0
    assert f[("Sales Invoice", "paris_due_date")]["no_copy"] == 1


def test_settings_fields_owner_level():
    s = json.loads((PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text())
    by = {x["fieldname"]: x for x in s["fields"]}
    for fn in ("overdue_default_credit_days", "overdue_alert_schedule", "overdue_alert_every_days", "overdue_block_credit_sales", "overdue_block_threshold"):
        assert fn in by, fn
        assert by[fn].get("permlevel") == 1, fn          # owner setting: written at permission level 1 (System Manager), read by Accounts Manager
    assert by["overdue_block_credit_sales"].get("default") in (None, "0", 0)       # default OFF
    assert "Weekly" in by["overdue_alert_schedule"]["options"] and "Monthly" in by["overdue_alert_schedule"]["options"]


def test_alert_doctype_permissions():
    dt_ = json.loads((PKG / "paris_erp" / "doctype" / "paris_overdue_alert" / "paris_overdue_alert.json").read_text())
    assert dt_["name"] == "PARIS Overdue Alert"
    perms = dt_["permissions"]
    readers = {p["role"] for p in perms if p.get("read")}
    assert {"System Manager", "Accounts Manager", "PARIS Branch Manager"} <= readers
    assert not readers & {"PARIS Cashier", "Sales User", "Sales Manager", "Stock User"}         # every cashier holds Sales User / Sales Manager
    writers = {p["role"] for p in perms if p.get("write") or p.get("create") or p.get("delete") or p.get("import") or p.get("export")}
    assert not writers, writers                    # written by the server job only; nobody edits, deletes or exports an alert
    names = {f["fieldname"] for f in dt_["fields"]}
    assert {"run_date", "customer", "branch", "overdue_amount", "b_1_30", "b_31_60", "b_61_90", "b_90_plus", "last_payment_date", "invoices"} <= names


def test_report_is_chain_wide_only():
    rep = PKG / "paris_erp" / "report" / "paris_overdue_receivables" / "paris_overdue_receivables.py"
    src = rep.read_text()
    assert "overdue" in src and "PermissionError" in src
    rj = json.loads(rep.with_suffix(".json").read_text())
    roles = {r["role"] for r in rj["roles"]}
    assert not roles & {"PARIS Cashier", "PARIS Branch Manager", "Sales User", "Sales Manager", "Stock User"}
    assert "System Manager" in roles


def test_report_not_opened_to_branch_staff():
    """Branch managers read their alerts (scoped doctype) and the scoped API, never the chain-wide report: REPORT_ALLOW stays closed."""
    # paris-lab merge (D-072 reason): F12 opens exactly one report of its own (PARIS Monthly Branch Expenses, scoped to the manager's branches),
    # so the text "REPORT_ALLOW = set()" is gone; what F7 needs is that no overdue / receivables report is in the allow-list. Checked on the
    # value itself, so a later feature cannot open the overdue report without failing here.
    import re
    src = (PKG / "blind.py").read_text()
    m = re.search(r"^REPORT_ALLOW = (.*)$", src, re.M)
    assert m, "REPORT_ALLOW defined"
    allowed = eval(m.group(1).split("#")[0], {})       # a literal set of report names
    assert all("overdue" not in r.lower() and "receivable" not in r.lower() for r in allowed), allowed
    assert allowed <= {"PARIS Monthly Branch Expenses"}, allowed


def test_hooks_wired():
    h = (PKG / "hooks.py").read_text()
    assert "paris_erp.overdue.before_submit_invoice" in h
    assert "paris_erp.overdue.validate_customer" in h
    assert "paris_erp.overdue.scheduled" in h
    assert '"PARIS Overdue Alert"' in h and "paris_erp.overdue.q_alert" in h and "paris_erp.overdue.alert_permission" in h


def test_whitelisted_api_gated():
    src = (PKG / "overdue.py").read_text()
    assert "@frappe.whitelist" in src
    assert "has_permission(" in src                # the static audit gate
    assert "allow_guest" not in src


def test_whatsapp_only_queued():
    src = (PKG / "overdue.py").read_text()
    assert '"Pending"' in src and "PARIS WhatsApp Message" in src
    for word in ("requests.", "urllib", "send_message", "sendmail", "make_post_request"):
        assert word not in src, word


def test_offline_sync_flag_set_by_cashier_api():
    src = (PKG / "api" / "pos.py").read_text()
    assert "paris_offline_sync" in src
