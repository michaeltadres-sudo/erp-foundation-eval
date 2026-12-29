"""D-146 (owner, 26 Dec 2026, «حطهم»): (1) MONTHLY PAYROLL and (2) BONUSES AND PENALTIES («كشف المرتبات», /desk/paris-payroll).
Frappe HR is not on this base (F16 proved it), so: the owner sets each employee's monthly salary (PARIS Pay Rate, from a month on, a reason,
logged, never deleted); a bonus or a penalty (PARIS Pay Adjustment) is recorded by the accountant or the employee's own branch manager, never
about himself, with a reason, and counts only once the OWNER approves it (nobody else: it is pay); the monthly sheet is READ ONLY (it posts
nothing; paying stays the owner's): per employee the salary, the sales commission (his stated rule: 1 EGP a piece sold, a share held back
against returns until the season ends, 15 % now; both are owner settings), the approved bonuses and penalties, the advance deducted that month
(F16), and the net; with a CSV for Excel. Who reads the sheet: the owner, the accountant by default (PAY-VIEW, D-097), never a branch manager
or a cashier, never a D-036 account. Runtime: tests/paris/payroll_runtime_attacks.py."""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
PY = (APP / "payroll.py").read_text(encoding="utf-8") if (APP / "payroll.py").exists() else ""
DTS = APP / "paris_erp/doctype"


def _logic():
    s = importlib.util.spec_from_file_location("pyl", APP / "payroll_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_the_month_and_the_salary_of_the_month():
    L = _logic()
    assert L.month("2026-12") == "2026-12"
    for bad in ("2026-13", "26-12", "x", None, "2026-12-01"):
        try:
            L.month(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    rates = [{"from_month": "2026-10", "monthly_salary": 4000}, {"from_month": "2027-01", "monthly_salary": 4500}, {"from_month": "2026-12", "monthly_salary": 4200}]
    assert L.salary_for(rates, "2026-12") == 4200 and L.salary_for(rates, "2026-11") == 4000 and L.salary_for(rates, "2026-09") == 0


def test_the_commission():
    L = _logic()
    c = L.commission(120, 1, 15)
    assert c == {"pieces": 120, "gross": 120.0, "held": 18.0, "paid": 102.0}
    assert L.commission(0, 1, 15)["paid"] == 0 and L.commission(-3, 1, 15)["gross"] == 0       # a month of returns pays no commission


def test_the_net():
    L = _logic()
    r = L.net_row(salary=4000, commission_paid=102, bonuses=200, penalties=50, advance=500)
    assert r == 3752.0


def test_an_adjustment_is_checked():
    L = _logic()
    assert L.adjustment_problem("Bonus", 100, "a clear reason here") is None
    assert L.adjustment_problem("Gift", 100, "a clear reason here") == "BAD_PAYLOAD"
    assert L.adjustment_problem("Penalty", 0, "a clear reason here") == "BAD_PAYLOAD"
    assert L.adjustment_problem("Penalty", -5, "a clear reason here") == "BAD_PAYLOAD"


def test_the_doctypes():
    rate = json.loads((DTS / "paris_pay_rate/paris_pay_rate.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in rate["fields"]}
    assert f["employee"]["options"] == "Employee" and f["monthly_salary"]["fieldtype"] == "Currency" and f["reason"].get("reqd") == 1
    assert {r["role"] for r in rate["permissions"]} <= {"System Manager", "Accounts Manager"}
    adj = json.loads((DTS / "paris_pay_adjustment/paris_pay_adjustment.json").read_text(encoding="utf-8"))
    g = {x["fieldname"]: x for x in adj["fields"]}
    assert g["kind"]["options"].split("\n") == ["Bonus", "Penalty"] and g["status"].get("read_only") == 1
    for k in ("status", "recorded_by", "approved_by", "branch"):
        assert g[k].get("read_only") == 1, k
    assert not any(r.get("create") or r.get("write") or r.get("delete") for r in adj["permissions"])       # only through payroll.py


def test_the_server():
    for m in ("monthly_sheet", "monthly_sheet_csv"):
        assert f'@frappe.whitelist(methods=["GET"])\ndef {m}(' in PY, m
    for m in ("record_adjustment", "decide_adjustment"):
        assert f'@frappe.whitelist(methods=["POST"])\ndef {m}(' in PY, m
    d = PY[PY.index("def decide_adjustment("):]
    d = d[:d.index("\n\n\n")]
    assert "_is_owner(" in d and "OWNER_ONLY" in d and "for update" in d
    r = PY[PY.index("def record_adjustment("):]
    r = r[:r.index("\n\n\n")]
    assert "SELF" in r and "RQ.check(" in r and "NOT_YOUR_BRANCH" in r
    s = PY[PY.index("def monthly_sheet("):]
    s = s[:s.index("\n\n\n")]
    assert "_view(" in s and '"Approved"' in s and "PARIS Advance Deduction" in PY
    for bad in ("make_gl_entries", "Journal Entry", "Payment Entry"):
        assert bad not in PY, bad                        # read only: it posts nothing
    assert "OWNER_ONLY" in PY[PY.index("def validate_rate("):]


def test_the_settings_and_the_permissions_screen():
    st = json.loads((DTS / "paris_settings/paris_settings.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in st["fields"]}
    assert str(f["commission_per_piece"].get("default")) == "1" and str(f["commission_held_percent"].get("default")) == "15"
    assert f["commission_per_piece"].get("permlevel") == 1 and f["commission_held_percent"].get("permlevel") == 1
    lim = (APP / "limits.py").read_text(encoding="utf-8")
    assert '"commission_per_piece"' in lim[lim.index("OWNER_SETTINGS_FIELDS += "):]
    ps = (APP / "permissions_screen_logic.py").read_text(encoding="utf-8")
    assert '"payroll"' in ps and '"PAY-VIEW"' in ps and '"PAY-ADJ-RECORD"' in ps
    menu = (APP / "menu_logic.py").read_text(encoding="utf-8")
    line = [x for x in menu.splitlines() if '"paris-payroll"' in x][0]
    assert "(O, A)" in line


def test_salaries_are_read_by_the_owner_and_the_sheet_readers_only():
    # a non-owner System Manager reads no salary through the desk either (D-036, personal data)
    hooks = (APP / "hooks.py").read_text(encoding="utf-8")
    assert '"PARIS Pay Rate", "PARIS Pay Adjustment"' in hooks and "paris_erp.payroll.pay_permission" in hooks and "paris_erp.payroll.pay_query" in hooks
    p = PY[PY.index("def pay_permission("):]
    assert "_is_owner(user)" in p[:p.index("\n\n\n")] and "_can_view(user)" in p[:p.index("\n\n\n")]
    s = PY[PY.index("def monthly_sheet("):]
    assert "calendar.monthrange(" in s[:s.index("\n\n\n")]        # a real last day of the month (never the 31st of every month)
