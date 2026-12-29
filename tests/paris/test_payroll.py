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
    # review 1 (D-146) #4: the commission is the one the sales team screen (F5) already computes per salesperson from his own rule (per piece
    # or percent, returns taken back); the sheet only holds back the owner's share of it against returns until the season ends
    L = _logic()
    assert L.held_split(120, 15) == {"gross": 120.0, "held": 18.0, "paid": 102.0}
    assert L.held_split(0, 15)["paid"] == 0
    assert L.held_split(-12, 15) == {"gross": -12.0, "held": 0.0, "paid": -12.0}        # more returned than sold: taken back, nothing held
    assert not hasattr(L, "commission")                                                # no second commission rule (one flat rate)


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
    assert "commission_per_piece" not in f                                             # review 1 #4: F5's own rule per salesperson
    assert str(f["commission_held_percent"].get("default")) == "15" and f["commission_held_percent"].get("permlevel") == 1
    lim = (APP / "limits.py").read_text(encoding="utf-8")
    assert '"commission_held_percent"' in lim[lim.index("OWNER_SETTINGS_FIELDS += "):]
    ps = (APP / "permissions_screen_logic.py").read_text(encoding="utf-8")
    assert '"payroll"' in ps and '"PAY-VIEW"' in ps and '"PAY-ADJ-RECORD"' in ps
    menu = (APP / "menu_logic.py").read_text(encoding="utf-8")
    line = [x for x in menu.splitlines() if '"paris-payroll"' in x][0]
    assert "(O, A, M)" in line                    # review 1 #9: the branch manager records a bonus or a penalty for his branch there
    page = json.loads((APP / "paris_erp/page/paris_payroll/paris_payroll.json").read_text(encoding="utf-8"))
    assert {r["role"] for r in page["roles"]} == {"System Manager", "Accounts Manager", "PARIS Branch Manager"}


def test_salaries_are_read_by_the_owner_and_the_sheet_readers_only():
    # a non-owner System Manager reads no salary through the desk either (D-036, personal data)
    hooks = (APP / "hooks.py").read_text(encoding="utf-8")
    assert '"PARIS Pay Rate", "PARIS Pay Adjustment"' in hooks and "paris_erp.payroll.pay_permission" in hooks and "paris_erp.payroll.pay_query" in hooks
    p = PY[PY.index("def pay_permission("):]
    assert "_is_owner(user)" in p[:p.index("\n\n\n")] and "_can_view(user)" in p[:p.index("\n\n\n")]
    s = PY[PY.index("def monthly_sheet("):]
    assert "calendar.monthrange(" in s[:s.index("\n\n\n")]        # a real last day of the month (never the 31st of every month)


def test_review_1_fixes():
    # 1: D-036 at every route (Frappe lets Administrator past the has_permission hooks): refused at the request, like the advances
    hooks = (APP / "hooks.py").read_text(encoding="utf-8")
    assert 'before_request.append("paris_erp.payroll.before_request")' in hooks and 'auth_hooks.append("paris_erp.payroll.after_auth")' in hooks
    rr = PY[PY.index("def refuse_request("):]
    rr = rr[:rr.index("\n\n\n")]
    for k in ("blind.owner_only_figures(user)", "RATE", "ADJ", '"paris_erp.payroll."', "PATH", "COMPANY_FIGURES"):
        assert k in rr, k
    # 2: no amount in the audit log (any System Manager reads it)
    for ev in ("pay_rate_set", "pay_adjustment_recorded", "pay_adjustment_decided"):
        e = PY[PY.index(f'"{ev}"'):]
        e = e[:e.index("\n\n")]
        assert "amount" not in e and "monthly_salary" not in e, ev
    # 3: an existing site has no row for a new setting: never read as 0
    st = PY[PY.index("def _settings("):]
    assert "tabSingles" in st[:st.index("\n\n\n")]
    # 4: F5's commission
    sh = PY[PY.index("def monthly_sheet("):]
    sh = sh[:sh.index("\n\n\n")]
    assert "ST._month_data(" in sh and "SL.report(" in sh and "commission_due" in sh and "L.held_split(" in sh
    # 5: the permission hooks test quietly (no refusal, no audit row, no commit inside a list query)
    for fn in ("def pay_permission(", "def pay_query(", "def _can_view("):
        b = PY[PY.index(fn):]
        b = b[:b.index("\n\n\n")]
        assert "_view(" not in b.replace("_can_view(", "") and "PR.require(" not in b and "message_log" not in b, fn
    cv = PY[PY.index("def _can_view("):]
    cv = cv[:cv.index("\n\n\n")]
    assert "PR.decide(" in cv and "owner_only_figures(" in cv and "is_restricted(" in cv
    # 8: SELF also by the salesperson linked to his login
    r = PY[PY.index("def record_adjustment("):]
    r = r[:r.index("\n\n\n")]
    assert "paris_user" in r or "_emp_users(" in r
    # 10: approve is required and read strictly
    assert "def decide_adjustment(name: str, approve, " in PY and "_yes_no(" in PY
    # 11: who left before the month is not on the sheet
    assert "relieving_date" in sh
    # 12: one salary per employee and month, under a lock
    v = PY[PY.index("def validate_rate("):]
    assert "for update" in v[:v.index("\n\n\n")]
    # 9: the owner decides from the screen
    assert '@frappe.whitelist(methods=["GET"])\ndef pending_adjustments(' in PY
    js = (APP / "paris_erp/page/paris_payroll/paris_payroll.js").read_text(encoding="utf-8")
    assert "paris_erp.payroll.decide_adjustment" in js and "paris_erp.payroll.pending_adjustments" in js


def test_the_csv_guard():
    L = _logic()
    for bad in ("=1+1", "+1", "-1", "@x", "\t=1", "\r=1"):
        out = L.csv_text([{"employee_name": bad, "branch": "b"}])
        assert "'" + bad in out, repr(bad)


def test_review_2_fixes():
    # 1: one salary per employee and month, held by the database itself (a plain read under REPEATABLE READ misses a racing insert)
    rp = (DTS / "paris_pay_rate/paris_pay_rate.py").read_text(encoding="utf-8")
    assert "def on_doctype_update(" in rp and "add_unique" in rp and '"employee", "from_month"' in rp
    v = PY[PY.index("def validate_rate("):]
    v = v[:v.index("\n\n\n")]
    assert "`tabPARIS Pay Rate`" in v and v.count("for update") >= 2
    # 2: who left before the month gets no salary for it, whatever else is on his row
    sh = PY[PY.index("def monthly_sheet("):]
    sh = sh[:sh.index("\n\n\n")]
    assert "left = " in sh and "0.0 if e in left" in sh
    # 3: the screen asks quietly: an accountant or a manager gets no red window for the owner's list or the sheet
    js = (APP / "paris_erp/page/paris_payroll/paris_payroll.js").read_text(encoding="utf-8")
    assert js.count("{ silent: true }") >= 2
    # 5: a salesperson with no commission rule is shown, not silently 0
    assert "no_commission_rule" in js
