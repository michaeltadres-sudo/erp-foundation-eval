"""F16 (D-083) employee advances deducted from pay, on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only,
TEST users with random passwords, TEST employees and ledger accounts; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line).
Checks: HRMS absent (evidence) so the PARIS doctype is used; a request; the owner's limit (owner alone approves above it, his alert and WhatsApp
queued Pending); four eyes; edits after approval refused; payment from a treasury account (Journal Entry) and from a branch drawer (a PARIS Cash Move,
counted in the shift's expected cash; above the drawer caps it waits for the branch manager; rejected, the advance waits again); the advance's cash
reason refused to a cashier; monthly deductions (Journal Entry, one per month, never more than what is left, a missed month caught up), reversal,
repaid; no delete or cancel of an advance with deductions (Administrator included); the payroll sheet and its CSV; the open advances report;
scope (cashier nothing, a branch manager nothing unless the owner grants, then his branches only); D-097 rules; the owner-only settings;
DocShare, Version, D-036 (Administrator and a non-owner System Manager once an owner is designated), the F26 / F29 merge points.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_f16"
DT = "PARIS Employee Advance"
DED = "PARIS Advance Deduction"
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


def make_user(key, roles):
    email = f"f16.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F16 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F16 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F16 advances profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def open_shift(user, profile):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": nowdate(), "company": COMPANY,
                         "pos_profile": profile, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    return op.name


def make_account(name, parent, account_type="", root=None):
    a = frappe.get_doc({"doctype": "Account", "account_name": f"TEST F16 {name} {TAG}", "parent_account": parent, "company": COMPANY,
                        "account_type": account_type, "is_group": 0})
    a.insert(ignore_permissions=True)
    return a.name


def make_employee(key, user=None):
    gender = frappe.get_all("Gender", pluck="name", limit=1)
    e = frappe.get_doc({"doctype": "Employee", "first_name": f"TEST F16 {key} {TAG}", "gender": gender[0] if gender else "Male",
                        "date_of_birth": "1990-01-01", "date_of_joining": "2020-01-01", "company": COMPANY, "status": "Active", "user_id": user})
    e.insert(ignore_permissions=True)
    return e.name


def acc_balance(account):
    from erpnext.accounts.utils import get_balance_on
    return flt(get_balance_on(account=account, company=COMPANY, date=add_days(TODAY, 1)))


def req(user, **kw):
    from paris_erp import advances
    args = {"amount": 900, "plan": "Monthly", "instalments": 3, "advance_date": str(TODAY), "reason": f"TEST F16 advance for run {TAG}"}
    args.update(kw)
    return as_user(user, lambda: advances.request(**args))


def get(name, f, dt=DT):
    return frappe.db.get_value(dt, name, f)


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F16 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def run():
    global TODAY
    from paris_erp import advances
    from paris_erp import clock
    from paris_erp import drawer
    from paris_erp import owner as OW
    from paris_erp.api import pos as POS
    TODAY = clock.today()
    THIS = getdate(str(TODAY)[:8] + "01")
    NEXT = getdate(add_days(THIS, 40).strftime("%Y-%m-01"))
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- HRMS: present or not (evidence for docs/AGENT_STATUS.md)
    apps = frappe.get_installed_apps()
    has_ea, has_ss = bool(frappe.db.exists("DocType", "Employee Advance")), bool(frappe.db.exists("DocType", "Salary Slip"))
    _info(f"installed apps: {' '.join(apps)}")
    check("hrms_absent_so_the_paris_doctype_is_used", lambda: ("hrms" not in apps and not has_ea and not has_ss and bool(frappe.db.exists("DocType", DT)),
                                                               f"hrms_app={'hrms' in apps} employee_advance_doctype={has_ea} salary_slip_doctype={has_ss}"))
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    cust = frappe.get_all("Customer", pluck="name", limit=1)[0]
    asset_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset", "account_type": ""}, pluck="name",
                                  order_by="lft desc", limit=1)
    exp_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)
    cash_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Cash"}, pluck="name", limit=1) or asset_parent
    rec_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1)
    ADVACC = make_account("Employee Advances", asset_parent[0])
    DEDACC = make_account("Salaries", exp_parent[0])
    TREAS = make_account("Treasury", cash_parent[0], "Cash")
    RECV = make_account("Receivable Trap", rec_parent[0], "Receivable")
    U = {"acc": make_user("acc", ["Accounts Manager"]), "acc2": make_user("acc2", ["Accounts Manager"]), "accu": make_user("accu", ["Accounts User"]),
         "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust)
    PB = make_profile("B", wb, [U["mgr_b"]], cust)
    SHIFT_A = open_shift(U["cashier"], PA)
    E1, E2, EACC2 = make_employee("E1"), make_employee("E2"), make_employee("EACC2", U["acc2"])
    had = {f: frappe.db.get_single_value("PARIS Settings", f) for f in ("advance_owner_limit", "advance_account", "advance_deduction_account")}
    frappe.db.set_single_value("PARIS Settings", "advance_owner_limit", 2000, update_modified=False)     # the owner's setup, for this run
    frappe.db.set_single_value("PARIS Settings", "advance_account", ADVACC, update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "advance_deduction_account", DEDACC, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} shift={SHIFT_A} owner={'designated' if OW.owner_account() else 'Administrator'} default_limit={had['advance_owner_limit']}")
    check("install_default_owner_limit_is_set", lambda: (flt(had["advance_owner_limit"]) > 0, str(had["advance_owner_limit"])))
    # ---------------------------------------------------------------- the request
    r1 = req(U["acc"], employee=E1, branch=wa, amount=900, instalments=3, first_month=str(THIS))
    A1 = r1["name"]
    check("accountant_request_waits_for_approval", lambda: (get(A1, "status") == "Pending" and not get(A1, "needs_owner") and not get(A1, "journal_entry"), str(r1)))
    check("request_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": A1, "event": "advance_requested"}, limit=1)))
    check("cashier_refused_request", lambda: refused(lambda: req(U["cashier"], employee=E1, branch=wa)))
    check("cashier_refused_read", lambda: as_user(U["cashier"], lambda: refused(lambda: frappe.client.get(DT, A1))))
    def cashier_list():
        try:
            rows = frappe.get_list(DT, filters={"name": A1})
        except frappe.PermissionError as e:      # the cashier has no role on the doctype at all: the list itself is refused
            return True, "refused: " + _err(e)
        return not rows, str(rows)
    check("cashier_list_empty_or_refused", lambda: as_user(U["cashier"], cashier_list))
    check("cashier_refused_payroll_sheet", lambda: as_user(U["cashier"], lambda: refused(lambda: advances.payroll_sheet(str(THIS)[:7]))))
    check("manager_without_grant_refused_request", lambda: refused(lambda: req(U["mgr_a"], employee=E1, branch=wa), "NOT_ALLOWED"))
    check("manager_without_grant_reads_nothing_of_his_branch", lambda: as_user(U["mgr_a"], lambda: (not frappe.get_list(DT, filters={"name": A1}), "")))
    check("bad_plan_refused", lambda: raises(lambda: req(U["acc"], employee=E1, branch=wa, instalments=0), "BAD_PAYLOAD"))
    check("old_date_refused", lambda: raises(lambda: req(U["acc"], employee=E1, branch=wa, advance_date=str(add_days(TODAY, -200))), "BAD_PAYLOAD"))
    def client_insert():
        d = as_user(U["acc"], lambda: frappe.client.insert({"doctype": DT, "employee": E2, "branch": wb, "amount": 50, "advance_date": str(TODAY), "plan": "One-time",
                                                            "reason": f"TEST F16 client insert {TAG}", "status": "Paid", "deducted": 50, "remaining": 0,
                                                            "approved_by": U["acc"]}))      # (no fake journal_entry: Frappe refuses a broken link before any hook runs)
        return (d["status"] == "Pending" and not d.get("approved_by") and not d.get("journal_entry") and flt(d.get("remaining")) == 50,
                str({k: d.get(k) for k in ("status", "approved_by", "remaining")}))
    check("client_insert_with_a_status_lands_pending", client_insert)
    # pending: the amount may still be corrected (positive control of the lock below)
    def edit_pending():
        as_user(U["acc"], lambda: frappe.client.set_value(DT, A1, "amount", 960))
        ok = flt(get(A1, "amount")) == 960 and flt(get(A1, "remaining")) == 960
        as_user(U["acc"], lambda: frappe.client.set_value(DT, A1, "amount", 900))
        return ok and flt(get(A1, "amount")) == 900, str(get(A1, "remaining"))
    check("pending_request_may_be_corrected", edit_pending)
    # ---------------------------------------------------------------- approval: four eyes and the owner's limit
    check("requester_cannot_approve_own_request", lambda: refused(lambda: as_user(U["acc"], lambda: advances.approve(A1, "TEST ok")), "FOUR_EYES"))
    check("accounts_user_cannot_approve_by_default", lambda: refused(lambda: as_user(U["accu"], lambda: advances.approve(A1, "TEST ok")), "NOT_ALLOWED"))
    check("second_accountant_approves", lambda: (as_user(U["acc2"], lambda: advances.approve(A1, "TEST approved within limit"))["status"] == "Approved",
                                                 get(A1, "status")))
    A_SELF = req(U["acc"], employee=EACC2, branch=wa, amount=300, plan="One-time")["name"]
    check("employee_cannot_approve_his_own_advance", lambda: refused(lambda: as_user(U["acc2"], lambda: advances.approve(A_SELF, "TEST self")), "FOUR_EYES"))
    check("edit_after_approval_refused", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, A1, "amount", 5), "ADVANCE_LOCKED")))
    check("employee_change_after_approval_refused_for_administrator", lambda: refused(lambda: frappe.client.set_value(DT, A1, "employee", E2), "ADVANCE_LOCKED"))
    check("status_direct_write_refused", lambda: refused(lambda: frappe.client.set_value(DT, A1, "status", "Repaid"), "ADVANCE_LOCKED"))
    n_wa = frappe.db.count("PARIS WhatsApp Message", {"message": ["like", "%سلفة فوق حدك%"]})
    r_big = req(U["acc"], employee=E2, branch=wb, amount=5000, plan="Monthly", instalments=5)
    A_BIG = r_big["name"]
    check("above_limit_marked_for_the_owner", lambda: (r_big["needs_owner"] and get(A_BIG, "status") == "Pending", str(r_big)))
    check("above_limit_owner_whatsapp_queued_pending", lambda: (frappe.db.count("PARIS WhatsApp Message", {"message": ["like", "%سلفة فوق حدك%"],
                                                                                                           "status": "Pending"}) > n_wa, ""))
    check("above_limit_accountant_cannot_approve", lambda: refused(lambda: as_user(U["acc2"], lambda: advances.approve(A_BIG, "TEST big")), "OWNER_LIMIT"))
    check("above_limit_owner_approves", lambda: (as_user(OWNER, lambda: advances.approve(A_BIG, "TEST owner approves the big one"))["status"] == "Approved",
                                                 get(A_BIG, "status")))
    A_REJ = req(U["acc"], employee=E1, branch=wa, amount=100, plan="One-time")["name"]
    check("reject_needs_a_reason", lambda: raises(lambda: as_user(U["acc2"], lambda: advances.reject(A_REJ, "no")), "REASON"))
    check("reject_with_reason", lambda: (as_user(U["acc2"], lambda: advances.reject(A_REJ, "TEST not this month, already has one"))["status"] == "Rejected", ""))
    # ---------------------------------------------------------------- payment: treasury
    adv0, tr0 = acc_balance(ADVACC), acc_balance(TREAS)
    check("pay_before_approval_refused", lambda: raises(lambda: as_user(U["acc"], lambda: advances.pay(A_SELF, "Treasury", account=TREAS)), "BAD_MOVE"))
    check("pay_from_a_receivable_account_refused", lambda: raises(lambda: as_user(U["acc"], lambda: advances.pay(A1, "Treasury", account=RECV)), "BAD_PAYLOAD"))
    p1 = as_user(U["acc"], lambda: advances.pay(A1, "Treasury", account=TREAS))
    def treasury_entry():
        je = frappe.get_doc("Journal Entry", p1["journal_entry"])
        lines = {(a.account, round(flt(a.debit), 2), round(flt(a.credit), 2)) for a in je.accounts}
        ok = je.docstatus == 1 and (ADVACC, 900.0, 0.0) in lines and (TREAS, 0.0, 900.0) in lines and get(A1, "status") == "Paid"
        return ok, f"{je.name} {sorted(lines)} {get(A1, 'status')}"
    check("treasury_payment_posts_a_journal_entry", treasury_entry)
    check("treasury_payment_moves_the_balances", lambda: (abs(acc_balance(ADVACC) - adv0 - 900) < 0.01 and abs(tr0 - acc_balance(TREAS) - 900) < 0.01,
                                                          f"{adv0}->{acc_balance(ADVACC)} {tr0}->{acc_balance(TREAS)}"))
    check("pay_twice_refused", lambda: raises(lambda: as_user(U["acc"], lambda: advances.pay(A1, "Treasury", account=TREAS)), "BAD_MOVE"))
    # ---------------------------------------------------------------- payment: a branch drawer (counted in the shift's expected cash)
    A_DR = req(U["acc"], employee=E1, branch=wa, amount=400, plan="One-time")["name"]
    as_user(U["acc2"], lambda: advances.approve(A_DR, "TEST drawer advance"))
    ex0 = flt(drawer.drawer_extras(SHIFT_A).get("Cash"))
    check("drawer_of_another_branch_refused", lambda: raises(lambda: as_user(U["acc"], lambda: advances.pay(A_BIG, "Drawer", pos_opening_entry=SHIFT_A)),
                                                             "NOT_YOUR_BRANCH"))
    pd = as_user(U["acc"], lambda: advances.pay(A_DR, "Drawer", pos_opening_entry=SHIFT_A))
    check("drawer_payment_is_a_posted_cash_move", lambda: (bool(pd.get("cash_move")) and get(pd["cash_move"], "docstatus", "PARIS Cash Move") == 1
                                                           and get(A_DR, "status") == "Paid", str(pd)))
    check("drawer_payment_lowers_the_shift_expected_cash", lambda: (abs(ex0 - flt(drawer.drawer_extras(SHIFT_A).get("Cash")) - 400) < 0.01,
                                                                    f"{ex0} -> {drawer.drawer_extras(SHIFT_A).get('Cash')}"))
    check("drawer_payment_debits_the_advances_account", lambda: (frappe.db.get_value("PARIS Cash Move", pd["cash_move"], "account") == ADVACC, ""))
    reason = frappe.db.get_value("PARIS Cash Move", pd["cash_move"], "reason")
    check("cashier_cannot_use_the_advance_cash_reason", lambda: as_user(U["cashier"], lambda: raises(lambda: POS.cash_move(PA, "out", 50, reason=reason),
                                                                                                         "ADVANCE_ONLY")))
    check("advance_cash_move_cannot_be_cancelled_alone", lambda: raises(lambda: POS.cancel_cash_move(pd["cash_move"], reason="TEST cancel the advance cash alone"),
                                                                        "ADVANCE"))
    A_DR2 = req(U["acc"], employee=E1, branch=wa, amount=800, plan="Monthly", instalments=2)["name"]
    as_user(U["acc2"], lambda: advances.approve(A_DR2, "TEST drawer advance above the cap"))
    pd2 = as_user(U["acc"], lambda: advances.pay(A_DR2, "Drawer", pos_opening_entry=SHIFT_A))
    check("drawer_payment_above_cap_waits_for_branch_manager", lambda: (get(A_DR2, "status") == "Payment Pending" and
                                                                       get(pd2["cash_move"], "docstatus", "PARIS Cash Move") == 0, str(pd2)))
    check("deduction_refused_while_payment_pending", lambda: raises(lambda: as_user(U["acc"], lambda: advances.record_deduction(A_DR2, str(THIS)[:7], 100)),
                                                                    "NOT_PAID"))
    as_user(U["mgr_a"], lambda: POS.approve_cash_move(pd2["cash_move"], 1))
    check("branch_manager_approval_pays_the_advance", lambda: (get(A_DR2, "status") == "Paid" and bool(get(A_DR2, "paid_on")), get(A_DR2, "status")))
    A_DR3 = req(U["acc"], employee=E1, branch=wa, amount=700, plan="One-time")["name"]
    as_user(U["acc2"], lambda: advances.approve(A_DR3, "TEST drawer advance to be rejected"))
    pd3 = as_user(U["acc"], lambda: advances.pay(A_DR3, "Drawer", pos_opening_entry=SHIFT_A))
    as_user(U["mgr_a"], lambda: POS.approve_cash_move(pd3["cash_move"], 0))
    check("rejected_drawer_payment_returns_the_advance_to_approved", lambda: (get(A_DR3, "status") == "Approved" and not get(A_DR3, "cash_move"),
                                                                             f"{get(A_DR3, 'status')} {get(A_DR3, 'cash_move')}"))
    # ---------------------------------------------------------------- deductions
    m0 = str(THIS)[:7]
    s0 = as_user(U["acc"], lambda: advances.payroll_sheet(m0))
    row0 = [r for r in s0["rows"] if r["employee"] == E1]
    check("payroll_sheet_shows_the_instalment_due", lambda: (bool(row0) and A1 in row0[0]["advances"] and flt(row0[0]["due"]) >= 300, str(row0)[:300]))
    ded0, adv1 = acc_balance(DEDACC), acc_balance(ADVACC)
    d1 = as_user(U["acc"], lambda: advances.record_deduction(A1, m0, 300, note="TEST December pay"))
    check("deduction_posts_a_journal_entry", lambda: (abs(acc_balance(DEDACC) - ded0 - 300) < 0.01 and abs(adv1 - acc_balance(ADVACC) - 300) < 0.01
                                                     and flt(get(A1, "remaining")) == 600, f"{d1} {get(A1, 'remaining')}"))
    check("second_deduction_same_month_refused", lambda: raises(lambda: as_user(U["acc"], lambda: advances.record_deduction(A1, m0, 100)), "DUPLICATE"))
    check("deduction_above_remaining_refused", lambda: raises(lambda: as_user(U["acc"], lambda: advances.record_deduction(A1, str(NEXT)[:7], 700)),
                                                              "MORE_THAN_REMAINING"))
    check("deduction_for_a_future_month_refused", lambda: raises(lambda: as_user(U["acc"], lambda: advances.record_deduction(A1, str(NEXT)[:7], 10)),
                                                                 "FUTURE_MONTH"))
    check("deduction_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": A1, "event": "advance_deducted"}, limit=1)))
    s1 = as_user(U["acc"], lambda: advances.payroll_sheet(m0))
    row1 = [r for r in s1["rows"] if r["employee"] == E1][0]
    check("payroll_sheet_shows_deducted_and_remaining", lambda: (flt(row1["deducted"]) >= 300 and A1 in row1["advances"], str(row1)[:300]))
    def csv_export():
        as_user(U["acc"], lambda: advances.payroll_sheet_csv(m0))
        body = frappe.response.get("filecontent") or ""
        body = body.decode("utf-8") if isinstance(body, bytes) else body
        ok = "المخصوم" in body and frappe.db.get_value("Employee", E1, "employee_name") in body and frappe.response.get("type") == "download"
        frappe.response.pop("filecontent", None)
        frappe.response.pop("type", None)
        return ok, body[:120].replace("\n", " | ")
    check("payroll_sheet_csv_for_excel", csv_export)
    check("advance_with_deductions_cannot_be_deleted_by_administrator", lambda: refused(lambda: frappe.delete_doc(DT, A1), "ADVANCE_LOCKED"))
    check("advance_with_deductions_cannot_be_cancelled", lambda: raises(lambda: advances.cancel(A1, "TEST cancel with deductions", return_account=TREAS),
                                                                        "HAS_DEDUCTIONS"))
    D1 = d1["deduction"]
    check("deduction_amount_locked", lambda: refused(lambda: frappe.client.set_value(DED, D1, "amount", 1), "ADVANCE_LOCKED"))
    check("deduction_cannot_be_deleted", lambda: refused(lambda: frappe.delete_doc(DED, D1), "ADVANCE_LOCKED"))
    check("deduction_direct_insert_refused", lambda: refused(lambda: frappe.get_doc({"doctype": DED, "advance": A1, "amount": 600, "month": str(THIS)}).insert(
        ignore_permissions=True), "ADVANCE_LOCKED"))
    def cancel_ledger_alone():
        je = frappe.get_doc("Journal Entry", get(D1, "journal_entry", DED))
        return refused(lambda: je.cancel(), "ADVANCE_LEDGER")
    check("deduction_entry_cannot_be_cancelled_alone", cancel_ledger_alone)
    check("payment_entry_cannot_be_cancelled_alone", lambda: refused(lambda: frappe.get_doc("Journal Entry", p1["journal_entry"]).cancel(), "ADVANCE_LEDGER"))
    check("reverse_needs_a_reason", lambda: raises(lambda: as_user(U["acc"], lambda: advances.reverse_deduction(D1, "x")), "REASON"))
    def reverse():
        adv_b = acc_balance(ADVACC)
        r = as_user(U["acc"], lambda: advances.reverse_deduction(D1, "TEST deducted twice in the Excel sheet by mistake"))
        return (get(D1, "status", DED) == "Reversed" and flt(get(A1, "remaining")) == 900 and abs(acc_balance(ADVACC) - adv_b - 300) < 0.01
                and bool(get(D1, "reverse_journal", DED)), str(r))
    check("reversal_posts_a_new_entry_and_restores_remaining", reverse)
    def repay_all():
        as_user(U["acc"], lambda: advances.record_deduction(A_DR, m0, 400))
        return get(A_DR, "status") == "Repaid" and flt(get(A_DR, "remaining")) == 0, get(A_DR, "status")
    check("full_deduction_marks_repaid", repay_all)
    check("repaid_advance_still_cannot_be_cancelled", lambda: raises(lambda: advances.cancel(A_DR, "TEST cancel a repaid advance", return_account=TREAS)))
    # ---------------------------------------------------------------- cancel
    check("cancel_approved_unpaid", lambda: (as_user(U["acc"], lambda: advances.cancel(A_DR3, "TEST employee no longer needs it"))["status"] == "Cancelled", ""))
    A_C = req(U["acc"], employee=E1, branch=wa, amount=250, plan="One-time")["name"]
    as_user(U["acc2"], lambda: advances.approve(A_C, "TEST to be returned"))
    as_user(U["acc"], lambda: advances.pay(A_C, "Treasury", account=TREAS))
    def cancel_paid():
        tr_b = acc_balance(TREAS)
        r = as_user(U["acc"], lambda: advances.cancel(A_C, "TEST employee returned the cash the same day", return_account=TREAS))
        return r["status"] == "Cancelled" and abs(acc_balance(TREAS) - tr_b - 250) < 0.01 and bool(get(A_C, "return_journal")), str(r)
    check("cancel_paid_without_deductions_returns_the_money", cancel_paid)
    # ---------------------------------------------------------------- the open advances report
    def report():
        r = as_user(U["acc"], lambda: advances.open_advances())
        e = [x for x in r["employees"] if x["employee"] == E1]
        b = [x for x in r["branches"] if x["branch"] == wa]
        return bool(e) and bool(b) and A1 in e[0]["advances"] and A_DR not in e[0]["advances"], str(e)[:300]
    check("open_advances_per_employee_and_branch", report)
    # ---------------------------------------------------------------- D-097: the owner's per-person rules
    check("non_owner_cannot_write_a_rule", lambda: refused(lambda: owner_rule(U["sysmgr"], U["mgr_a"], "ADV-VIEW", "Grant")))
    rules = []
    try:
        rules.append(owner_rule(OWNER, U["mgr_a"], "ADV-VIEW", "Grant", branch=wa))
        rules.append(owner_rule(OWNER, U["mgr_a"], "ADV-REQUEST", "Grant", branch=wa))
        rules.append(owner_rule(OWNER, U["accu"], "ADV-DEDUCT", "Block"))
        rules.append(owner_rule(OWNER, U["acc"], "ADV-CANCEL", "Ask"))
        frappe.db.commit()
        check("granted_manager_reads_his_branch", lambda: as_user(U["mgr_a"], lambda: (bool(frappe.get_list(DT, filters={"name": A1})), "")))
        check("granted_manager_list_has_no_other_branch", lambda: as_user(U["mgr_a"], lambda: (not frappe.get_list(DT, filters={"name": A_BIG}), "")))
        check("granted_manager_cannot_open_other_branch", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.get(DT, A_BIG))))
        check("granted_manager_deductions_list_has_no_other_branch", lambda: as_user(U["mgr_a"], lambda: (
            not frappe.get_list(DED, filters={"advance": A_BIG}) and bool(frappe.get_list(DED, filters={"advance": A1})), "")))
        check("granted_manager_requests_in_his_branch", lambda: (req(U["mgr_a"], employee=E1, branch=wa, amount=150, plan="One-time")["status"] == "Pending", ""))
        check("rule_never_opens_another_branch", lambda: refused(lambda: req(U["mgr_a"], employee=E2, branch=wb, amount=150, plan="One-time")))
        check("granted_manager_sheet_has_only_his_branch", lambda: as_user(U["mgr_a"], lambda: (
            all(r["branch"] == wa for r in advances.payroll_sheet(m0)["rows"]), "")))
        check("other_branch_manager_reads_nothing", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(DT, A_BIG))))
        check("rule_block_stops_a_default_role", lambda: refused(lambda: as_user(U["accu"], lambda: advances.record_deduction(A1, m0, 100)), "NOT_ALLOWED"))
        check("rule_ask_refuses_and_says_so", lambda: refused(lambda: as_user(U["acc"], lambda: advances.cancel(A_SELF, "TEST ask the owner first please")),
                                                              "ASK_OWNER"))
    finally:
        for rn in rules:
            as_user(OWNER, lambda: frappe.delete_doc("PARIS Permission Rule", rn))
        frappe.db.commit()
    # ---------------------------------------------------------------- the owner's settings
    def sys_changes():
        s = frappe.get_single("PARIS Settings")
        s.advance_owner_limit = 999999
        s.limit_change_reason = f"TEST F16 run {TAG} attack on the advance limit {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("non_owner_system_manager_cannot_change_advance_limit", lambda: as_user(U["sysmgr"], lambda: refused(sys_changes, "OWNER_ONLY")))
    def acc_changes():
        s = frappe.get_single("PARIS Settings")
        s.advance_account = TREAS
        s.limit_change_reason = f"TEST F16 run {TAG} attack on the advance account {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("accountant_cannot_change_advance_account", lambda: as_user(U["acc"], lambda: refused(acc_changes, "OWNER_ONLY")))
    def owner_receivable():
        s = frappe.get_single("PARIS Settings")
        s.advance_account = RECV
        s.limit_change_reason = f"TEST F16 run {TAG} owner picks a receivable {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("owner_receivable_advance_account_refused", lambda: as_user(OWNER, lambda: raises(owner_receivable, "BAD_PAYLOAD")))
    def owner_changes():
        s = frappe.get_single("PARIS Settings")
        s.advance_owner_limit = 3000
        s.limit_change_reason = f"TEST F16 run {TAG} owner raises the advance limit {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
        return flt(advances.settings().limit) == 3000, str(advances.settings().limit)
    check("owner_changes_the_limit_with_a_reason", lambda: as_user(OWNER, owner_changes))
    check("owner_limit_change_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_doctype": "PARIS Settings",
                                                                                                "details": ["like", "%advance_owner_limit%"]}, limit=1)))
    def owner_no_reason():
        s = frappe.get_single("PARIS Settings")
        s.advance_owner_limit = 3500
        s.save(ignore_permissions=True)
    check("owner_change_without_a_new_reason_refused", lambda: as_user(OWNER, lambda: raises(owner_no_reason, "REASON")))
    frappe.db.set_single_value("PARIS Settings", "advance_owner_limit", 2000, update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "advance_account", ADVACC, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    # ---------------------------------------------------------------- DocShare, Version
    def share():
        sh = frappe.get_doc({"doctype": "DocShare", "share_doctype": DT, "share_name": A1, "user": U["mgr_b"], "read": 1})
        return refused(lambda: sh.insert(ignore_permissions=True), "ADVANCE_LOCKED")
    check("docshare_of_an_advance_refused", share)
    check("no_version_rows_kept", lambda: (not frappe.get_all("Version", filters={"ref_doctype": ["in", [DT, DED]]}, limit=1), ""))
    # ---------------------------------------------------------------- F26 / F29 merge points
    def f26_items():
        items = advances.cashflow_items(COMPANY, TODAY)
        ok = any(abs(flt(i["amount"]) - 5000) < 0.01 and i["kind"] == "advances" for i in items)       # A_BIG: approved, not paid yet
        ok = ok and not any(abs(flt(i["amount"]) - 900) < 0.01 for i in items)                          # A1 is paid: no longer a future payment
        return ok, str(items)[:200]
    check("f26_cashflow_items_lists_waiting_payments", f26_items)
    def f29_names():
        import inspect
        a = inspect.signature(advances.approve).parameters
        r = inspect.signature(advances.reject).parameters
        return ("name" in a and "note" in a and "name" in r and "reason" in r and "requested_by" in frappe.get_meta(DT).get_valid_columns()
                and "Pending" in frappe.get_meta(DT).get_field("status").options.split("\n")), f"{list(a)} {list(r)}"
    check("f29_inbox_names_match", f29_names)
    # ---------------------------------------------------------------- D-036 once an owner is designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused_report", lambda: as_user(U["sysmgr"], lambda: refused(lambda: advances.open_advances(), "COMPANY_FIGURES")))
        check("d036_administrator_refused_report", lambda: refused(lambda: advances.open_advances(), "COMPANY_FIGURES"))
        check("d036_administrator_refused_at_the_route", lambda: refused(lambda: advances.refuse_request("Administrator", f"/api/resource/{DT}/{A1}", {}),
                                                                         "COMPANY_FIGURES"))
        check("d036_route_guard_lets_the_owner_through", lambda: (advances.refuse_request(OW.owner_account(), f"/api/resource/{DT}/{A1}", {}) is None, ""))
        check("d036_owner_reads_the_report_positive_control", lambda: as_user(OW.owner_account(), lambda: isinstance(advances.open_advances()["employees"], list)))
        check("d036_accountant_still_reads", lambda: as_user(U["acc"], lambda: isinstance(advances.open_advances()["employees"], list)))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        for f, v in had.items():
            if v not in (None, ""):
                frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)
        frappe.db.commit()


TODAY = None
try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f16_runtime", "exec"), {"__name__": "__paris_f16__"})

print("INFO paris_f16 end of script", flush=True)
