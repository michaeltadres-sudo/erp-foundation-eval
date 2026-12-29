"""D-146 monthly payroll and bonuses / penalties on a real site (fake data only; only CHECK / INFO lines). What must hold (CHECK paris_payroll
<name>=PASS|FAIL): only the owner sets a salary (reason, logged, never deleted); the accountant and the employee's own branch manager record a
bonus or a penalty, never about himself, another branch's manager is refused; only the owner approves one; the sheet (owner, accountant) shows
salary, commission (pieces sold x the owner's rate, the held-back share), approved bonuses and penalties and the net, posts nothing, and is
refused to a branch manager and a cashier; the CSV has the same rows. Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import json
import secrets
import uuid

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, nowdate

SYS = "paris_payroll"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        import traceback
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        where = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]
        msg = f"{' '.join(log)} at {' < '.join(reversed(where))}"
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return (code is None or code in str(e)), _err(e)
    return False, "not refused"


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


PASSWORDS = {}      # the manager's password is kept for setting his approval PIN (fixture only; nothing printed)


def make_user(key, roles):
    email = f"pay.{key}.{TAG}@example.com"
    pwd = "T-" + secrets.token_hex(10) + "-Aa9!"
    PASSWORDS[email] = pwd
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PAY {key}", "send_welcome_email": 0, "new_password": pwd})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"PAY {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST PAY {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST PAY campaigns profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_group(key):
    parent = frappe.get_all("Item Group", filters={"is_group": 1}, pluck="name", order_by="lft asc", limit=1)[0]
    g = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"TEST PAY {key} {TAG}", "parent_item_group": parent, "is_group": 0})
    g.insert(ignore_permissions=True)
    return g.name


def make_item(key, group, price=100, cost=50):
    code = f"TEST-PAY-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": cost}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": price}).insert(ignore_permissions=True)
    return code


def receive(wh, lines, cost=50):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": cost} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()


def open_shift(user, profile):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": nowdate(), "company": COMPANY,
                         "pos_profile": profile, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()


def phone():
    return "010" + "".join(str(secrets.randbelow(10)) for _ in range(8))


def make_customer(key, base, mobile=None, opt_out=0, birthday=None):
    c = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST PAY {key} {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                        "territory": base.territory, "paris_mobile": mobile or phone(), "paris_marketing_opt_out": opt_out, "paris_birthday": birthday})
    c.insert(ignore_permissions=True)
    return c.name


def history(customer, item, wh, days_ago=5, qty=1, rate=100):
    day = add_days(nowdate(), -days_ago)
    si = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": customer, "set_posting_time": 1, "posting_date": day, "due_date": day,
                         "selling_price_list": "TEST RETAIL", "update_stock": 0, "set_warehouse": wh,
                         "items": [{"item_code": item, "qty": qty, "rate": rate, "price_list_rate": rate, "warehouse": wh}]})
    from paris_erp import pos_guard
    with pos_guard.cashier_api():
        si.insert(ignore_permissions=True)
        si.submit()
    return si.name


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST PAY rule for run {TAG} ({action} {decision})"})
        try:
            r.insert(ignore_permissions=True)
        except Exception as e:  # noqa: BLE001
            if not branch or "NOT_HIS_BRANCH" not in str(e):
                raise
            # paris-lab merge (D-072 reason): D-118 (Michael, 15 Dec) refuses a rule for a branch the person does not work in. The refusal is
            # recorded as a check; the row is then written directly, as one made before D-118 would exist, so every check below still proves
            # that such a rule opens nothing (defence in depth, unchanged).
            _out(f"d118_refused_{action}_{branch}".replace(" ", "_"), True, str(e)[:90])
            if not r.name:
                r.name = frappe.generate_hash(length=10)
            r.db_insert()
        return r.name
    n = as_user(owner_user, mk)
    frappe.db.commit()
    return n


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
    frappe.db.commit()


def make_employee(key, user=None):
    gender = frappe.get_all("Gender", pluck="name", limit=1)
    e = frappe.get_doc({"doctype": "Employee", "first_name": f"TEST PAY {key} {TAG}", "gender": gender[0] if gender else "Male",
                        "date_of_birth": "1990-01-01", "date_of_joining": "2020-01-01", "company": COMPANY, "status": "Active", "user_id": user})
    e.insert(ignore_permissions=True)
    return e.name


def run():
    from paris_erp import access_control as AC
    st0 = AC._stepup_needed
    try:
        _run()
    finally:
        frappe.db.rollback()
        frappe.set_user("Administrator")
        AC._stepup_needed = st0
        frappe.db.commit()


def _run():
    from paris_erp import access_control as AC
    from paris_erp import owner as OW
    from paris_erp import payroll as PY
    from paris_erp import sales_team as ST
    from paris_erp.api import pos as P
    frappe.set_user("Administrator")
    AC._stepup_needed = lambda: False          # the owner's step-up code is entered
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walk = make_customer("WALKIN", base)
    WA, WB = make_warehouse("WA"), make_warehouse("WB")
    U = {"cashier": make_user("cash", ["PARIS Cashier"]), "seller": make_user("sell", ["PARIS Cashier"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]),
         "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]), "acc": make_user("acc", ["Accounts Manager"]), "sysmgr": make_user("sys", ["System Manager"])}
    OWNER = OW.owner_account() or "Administrator"
    PA = as_user(OWNER, lambda: make_profile("PA", WA, [U["cashier"], U["mgr_a"], U["seller"]], walk))
    as_user(OWNER, lambda: make_profile("PB", WB, [U["mgr_b"]], walk))
    G = make_group("ALL")
    I1 = make_item("I1", G)
    receive(WA, [(I1, 50)])
    # D-072: a till user cannot be linked to an Employee by its login (ERPNext then gives the login the Employee role, which D-032 refuses on a till),
    # so the employees are linked through their salesperson (Sales Person.employee), as payroll._emp_users / _emp_branch read them
    E = {"seller": make_employee("SELLER"), "mgr_a": make_employee("MGRA"), "other": make_employee("OTHER")}
    sp = as_user(OWNER, lambda: ST.save_sales_person(f"TEST PAY seller {TAG}", WA, user=U["seller"]))["name"]
    sp_m = as_user(OWNER, lambda: ST.save_sales_person(f"TEST PAY manager {TAG}", WA, user=U["mgr_a"]))["name"]
    frappe.db.set_value("Sales Person", sp, "employee", E["seller"])
    frappe.db.set_value("Sales Person", sp_m, "employee", E["mgr_a"])
    # review 1 #4: the commission is F5's, from the salesperson's own rule (here 1 EGP a piece)
    as_user(OWNER, lambda: ST.set_commission_rule(sp, "Per Piece", 1, f"TEST PAY {TAG} one pound for every piece sold"))
    open_shift(U["cashier"], PA)
    frappe.db.commit()
    month = nowdate()[:7]

    def rate(user, emp, salary, from_month=month):
        return as_user(user, lambda: frappe.get_doc({"doctype": "PARIS Pay Rate", "employee": emp, "monthly_salary": salary, "from_month": from_month,
                                                    "reason": f"TEST PAY {TAG} the salary of this employee {secrets.token_hex(2)}"}).insert().name)

    check("only_the_owner_sets_a_salary", lambda: refused(lambda: rate(U["acc"], E["seller"], 9999)))      # create permission first (review 1 #7)
    R1 = rate(OWNER, E["seller"], 4000)
    frappe.db.commit()
    check("the_salary_is_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "pay_rate_set", "reference_name": R1}, limit=1)))
    check("the_log_carries_no_amount", lambda: ("4000" not in (frappe.db.get_value("PARIS Audit Log", {"event": "pay_rate_set", "reference_name": R1}, "details") or ""), ""))
    check("a_salary_is_never_deleted", lambda: raises(lambda: frappe.get_doc("PARIS Pay Rate", R1).run_method("on_trash"), "PAY_LOCKED"))
    check("a_salary_is_never_deleted_by_the_desk", lambda: raises(lambda: as_user(OWNER, lambda: frappe.delete_doc("PARIS Pay Rate", R1))))
    if OW.owner_account():
        check("d036_administrator_is_refused_at_the_route", lambda: refused(lambda: PY.refuse_request("Administrator", f"/api/resource/PARIS Pay Rate/{R1}", {}), "COMPANY_FIGURES"))
        check("d036_administrator_is_refused_by_a_method", lambda: refused(lambda: PY.refuse_request("Administrator", "/api/method/frappe.client.get",
                                                                                                    {"doctype": "PARIS Pay Rate", "filters": "{}"}), "COMPANY_FIGURES"))
    frappe.db.rollback()

    for _ in range(3):
        p = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": I1, "qty": 2, "discount_percentage": 0, "sales_person": sp}],
             "payments": [{"mode_of_payment": "Cash", "amount": 200}], "sales_person": sp}
        as_user(U["cashier"], lambda p=p: P.submit_invoice(json.dumps(p)))
    frappe.db.commit()

    why = lambda: f"TEST PAY {TAG} came early every day this month {secrets.token_hex(2)}"      # noqa: E731
    adj = lambda user, emp, kind, amount: as_user(user, lambda: PY.record_adjustment(emp, month, kind, amount, why()))      # noqa: E731
    B1 = adj(U["acc"], E["seller"], "Bonus", 300)
    B2 = adj(U["mgr_a"], E["seller"], "Penalty", 50)
    frappe.db.commit()
    check("the_accountant_and_the_own_branch_manager_record", lambda: (B1.get("status") == "Pending" and B2.get("status") == "Pending", f"{B1} {B2}"))
    check("another_branchs_manager_is_refused", lambda: refused(lambda: adj(U["mgr_b"], E["seller"], "Bonus", 10), "NOT_YOUR_BRANCH"))
    check("nobody_records_about_himself", lambda: refused(lambda: adj(U["mgr_a"], E["mgr_a"], "Bonus", 10), "SELF"))
    check("a_cashier_records_nothing", lambda: refused(lambda: adj(U["cashier"], E["seller"], "Bonus", 10)))
    check("a_direct_insert_is_refused", lambda: refused(lambda: as_user(U["acc"], lambda: frappe.get_doc({"doctype": "PARIS Pay Adjustment", "employee": E["seller"],
          "month": month, "kind": "Bonus", "amount": 5, "reason": why(), "status": "Approved"}).insert())))
    check("the_accountant_does_not_approve", lambda: refused(lambda: as_user(U["acc"], lambda: PY.decide_adjustment(B1["name"], 1)), "OWNER_ONLY"))
    as_user(OWNER, lambda: PY.decide_adjustment(B1["name"], 1))
    as_user(OWNER, lambda: PY.decide_adjustment(B2["name"], 1))
    B3 = adj(U["acc"], E["seller"], "Bonus", 1000)
    frappe.db.commit()          # review 1 #6: the rollback below must not undo the two approvals and B3
    check("a_rejection_needs_a_reason", lambda: raises(lambda: as_user(OWNER, lambda: PY.decide_adjustment(B3["name"], 0, ""))))
    frappe.db.rollback()
    as_user(OWNER, lambda: PY.decide_adjustment(B3["name"], 0, f"TEST PAY {TAG} not this month, maybe the next"))
    frappe.db.commit()
    check("a_decided_one_is_not_decided_again", lambda: raises(lambda: as_user(OWNER, lambda: PY.decide_adjustment(B1["name"], 0, why())), "PAY_LOCKED"))
    frappe.db.rollback()

    jes = frappe.db.count("Journal Entry")
    sheet = as_user(OWNER, lambda: PY.monthly_sheet(month))
    row = next((r for r in sheet["rows"] if r.get("employee") == E["seller"]), None)
    check("the_sheet_has_the_salary_the_commission_and_the_net", lambda: (row and row["salary"] == 4000 and row["pieces"] == 6 and row["commission_gross"] == 6
                                                                          and row["commission_held"] == 0.9 and row["bonuses"] == 300 and row["penalties"] == 50
                                                                          and round(row["net"], 2) == 4255.1, str(row)[:300]))
    check("the_sheet_posts_nothing", lambda: (frappe.db.count("Journal Entry") == jes, ""))
    check("the_accountant_reads_the_sheet", lambda: (bool(as_user(U["acc"], lambda: PY.monthly_sheet(month))["rows"]), ""))
    for who in ("mgr_a", "cashier", "sysmgr"):
        check(f"a_{who}_cannot_read_the_sheet", lambda who=who: refused(lambda: as_user(U[who], lambda: PY.monthly_sheet(month))))
    as_user(OWNER, lambda: PY.monthly_sheet_csv(month))
    body = (frappe.response.get("filecontent") or b"").decode("utf-8")
    check("a_system_manager_reads_no_salary_through_the_desk", lambda: (not as_user(U["sysmgr"], lambda: frappe.get_list("PARIS Pay Rate", pluck="name")), ""))
    check("the_owner_reads_the_salaries", lambda: (R1 in as_user(OWNER, lambda: frappe.get_list("PARIS Pay Rate", pluck="name")), ""))
    def no_salary(user):
        # D-072 (CI 52602485192): the desk may answer an empty list or refuse outright; both mean no salary is read
        try:
            return (not as_user(user, lambda: frappe.get_list("PARIS Pay Rate", pluck="name")), "empty list")
        except frappe.PermissionError as e:
            return True, "refused: " + _err(e)
    check("a_branch_manager_reads_no_salary_through_the_desk", lambda: no_salary(U["mgr_a"]))
    check("the_owner_sees_the_pending_list", lambda: (isinstance(as_user(OWNER, lambda: PY.pending_adjustments()), list), ""))
    check("the_accountant_does_not_see_the_pending_list", lambda: refused(lambda: as_user(U["acc"], lambda: PY.pending_adjustments()), "OWNER_ONLY"))
    B4 = adj(U["acc"], E["seller"], "Bonus", 7)
    frappe.db.commit()
    # D-072 (CI 52602485192): a bad value is a ValidationError ([BAD_PAYLOAD]), not a PermissionError
    check("a_bad_approve_value_is_refused", lambda: raises(lambda: as_user(OWNER, lambda: PY.decide_adjustment(B4["name"], "maybe", why())), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("a_bad_approve_value_leaves_it_pending", lambda: (frappe.db.get_value("PARIS Pay Adjustment", B4["name"], "status") == "Pending", ""))
    check("two_salaries_for_one_month_are_refused", lambda: raises(lambda: rate(OWNER, E["seller"], 4100)))
    frappe.db.rollback()
    # review 2 #4: SELF through the salesperson linked to his login, when his Employee record has no login
    E2 = make_employee("NOLOGIN")
    # D-072: his login already belongs to his salesperson (sp_m, a login has one salesperson); that salesperson now points at E2
    frappe.db.set_value("Sales Person", sp_m, "employee", E2, update_modified=False)
    frappe.db.commit()
    check("nobody_records_about_himself_through_his_salesperson", lambda: refused(lambda: adj(U["mgr_a"], E2, "Bonus", 10), "SELF"))
    check("the_csv_has_the_rows", lambda: (f"TEST PAY SELLER {TAG}" in body and "4000" in body, body[:120]))

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_payroll_runtime", "exec"), {"__name__": "__paris_payroll__"})

print("INFO paris_payroll end of script", flush=True)
