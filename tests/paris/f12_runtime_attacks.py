"""F12 (D-083) branch expenses with a receipt photo, on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only,
TEST users with random passwords, TEST ledger accounts; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: the owner's categories and limits (owner only, a fresh reason, logged; a branch manager does not read the limits); recording (receipt photo
mandatory, private, the recorder's own upload, never reused; the branch's own cash account only); auto-approval below the owner's limit and monthly
cap, posted as a Journal Entry from the branch cash account; above it the owner (or a person he grants, never the recorder himself) approves;
reject / withdraw / cancel (a NEW reversing entry); locked fields, delete and rename refused (Administrator included); the receipt file (scope,
delete on every route, public, moved, pointer rows, DocShare); Version rows; the monthly report per branch and category vs the previous month
(managers their branch only); D-097 per-person rules (Grant / Ask / Block); D-036.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import os
import secrets
import struct
import zlib

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, cint, flt, getdate

SYS = "paris_f12"
DT = "PARIS Branch Expense"
CAT = "PARIS Expense Category"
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
    email = f"f12.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F12 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_account(name, parent, account_type=None, root=None):
    d = {"doctype": "Account", "account_name": f"TEST F12 {name} {TAG}", "parent_account": parent, "company": COMPANY, "is_group": 0}
    if account_type:
        d["account_type"] = account_type
    a = frappe.get_doc(d)
    a.insert(ignore_permissions=True)
    return a.name


def make_profile(key, warehouse, users, customer, cash):
    comp = frappe.get_doc("Company", COMPANY)
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F12 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F12 expenses profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def png(extra):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    head = b"\x89PNG\r\n\x1a\n"
    return (head + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
            + chunk(b"tEXt", b"t\x00" + extra) + chunk(b"IEND", b""))


def upload(user, private=1, ext="png"):
    def go():
        f = frappe.get_doc({"doctype": "File", "file_name": f"f12-{TAG}-{secrets.token_hex(4)}.{ext}", "is_private": private,
                            "content": png(secrets.token_hex(12).encode())})
        f.insert(ignore_permissions=True)
        return f.file_url
    return as_user(user, go)


def acc_balance(account):
    from erpnext.accounts.utils import get_balance_on
    return flt(get_balance_on(account=account, company=COMPANY, date=add_days(TODAY, 1)))


def rec(user, **kw):
    from paris_erp import expenses
    args = {"amount": 100, "expense_date": str(TODAY), "note": f"TEST F12 {TAG}"}
    args.update(kw)
    if "receipt" not in args:
        args["receipt"] = upload(user)
    return as_user(user, lambda: expenses.record(**args))


def act(user, fn_name, name, **kw):
    from paris_erp import expenses
    return as_user(user, lambda: getattr(expenses, fn_name)(name, **kw))


def get(name, f):
    return frappe.db.get_value(DT, name, f)


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F12 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def make_category(owner_user, key, limit, cap, account):
    def mk():
        c = frappe.get_doc({"doctype": CAT, "category_name": f"TEST F12 {key} {TAG}", "enabled": 1, "expense_account": account,
                            "auto_approve_limit": limit, "monthly_auto_cap": cap, "change_reason": f"TEST F12 category {key} for the run {TAG}"})
        c.insert()
        return c.name
    return as_user(owner_user, mk)


def je_lines(je):
    return {(r.account, round(flt(r.debit_in_account_currency), 2), round(flt(r.credit_in_account_currency), 2))
            for r in frappe.get_doc("Journal Entry", je).accounts}


def run():
    global TODAY
    from paris_erp import clock
    from paris_erp import expenses as X
    from paris_erp import owner as OW
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    # paris-lab merge (D-072 reason): on the merged site the other suites (F10, F11, ...) run first and leave their own enabled POS Profiles on the
    # shared TEST-WH-BR warehouses, so "the branch's own cash account" of those warehouses is no longer only F12's. F12 makes two fresh branch
    # warehouses of its own (same parent, same company); every check runs unchanged on them.
    _parent = frappe.db.get_value("Warehouse", wa, "parent_warehouse")
    _new = []
    for _k in ("A", "B"):
        _w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F12 WH {_k} {TAG}", "company": COMPANY, "parent_warehouse": _parent,
                             "is_group": 0}).insert(ignore_permissions=True)
        _new.append(_w.name)
    wa, wb = _new
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F12 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    cash_parent = (frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Cash"}, pluck="name", limit=1)
                   or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Bank"}, pluck="name", limit=1)
                   or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1))
    exp_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)
    CASH_A, CASH_B = make_account("Cash A", cash_parent[0], "Cash"), make_account("Cash B", cash_parent[0], "Cash")
    EXP1, EXP2 = make_account("Electricity", exp_parent[0]), make_account("Cleaning", exp_parent[0])
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_a2": make_user("mgra2", ["PARIS Branch Manager"]),
         "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]), "plain": make_user("plain", []),
         "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("A", wa, [U["cashier"], U["mgr_a"], U["mgr_a2"]], cust, CASH_A)
    make_profile("B", wb, [U["mgr_b"]], cust, CASH_B)
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} cash={CASH_A},{CASH_B} owner={'designated' if OW.owner_account() else 'Administrator'}")
    check("branch_cash_accounts_are_the_profiles", lambda: (X.branch_accounts(wa) == [CASH_A] and X.branch_accounts(wb) == [CASH_B],
                                                            f"{X.branch_accounts(wa)} {X.branch_accounts(wb)}"))
    # ---------------------------------------------------------------- the owner's categories and limits
    def cat_by(user):
        return as_user(user, lambda: frappe.get_doc({"doctype": CAT, "category_name": f"TEST F12 X {secrets.token_hex(3)}", "expense_account": EXP1,
                                                     "auto_approve_limit": 99999, "change_reason": f"TEST F12 attack category {TAG}"}).insert())
    check("category_by_accountant_refused", lambda: refused(lambda: cat_by(U["acc"]), "OWNER_ONLY"))
    check("category_by_system_manager_refused", lambda: refused(lambda: cat_by(U["sysmgr"]), "OWNER_ONLY"))
    check("category_by_branch_manager_refused", lambda: refused(lambda: cat_by(U["mgr_a"])))
    LOW = make_category(OWNER, "LOW", 500, 0, EXP1)
    CAP = make_category(OWNER, "CAP", 300, 400, EXP2)
    NONE = make_category(OWNER, "NONE", 0, 0, EXP1)
    check("owner_makes_categories_positive_control", lambda: bool(LOW and CAP and NONE))
    check("category_creation_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "expense_category_change", "reference_name": LOW}, limit=1)))
    frappe.db.commit()          # the refusals below are rolled back; the owner's categories stay
    def raise_limit(user, reason=None):
        def go():
            c = frappe.get_doc(CAT, LOW)
            c.auto_approve_limit = 99999
            if reason:
                c.change_reason = reason
            c.save()
        return as_user(user, go)
    check("category_limit_raise_by_accountant_refused", lambda: refused(lambda: raise_limit(U["acc"], f"TEST F12 raising it myself {TAG}"), "OWNER_ONLY"))
    check("category_limit_change_needs_a_fresh_reason", lambda: raises(lambda: raise_limit(OWNER), "LIMIT_REASON_REQUIRED"))
    frappe.db.rollback()
    check("category_limit_unchanged", lambda: (flt(frappe.db.get_value(CAT, LOW, "auto_approve_limit")) == 500, str(frappe.db.get_value(CAT, LOW, "auto_approve_limit"))))
    check("category_negative_limit_refused", lambda: raises(lambda: as_user(OWNER, lambda: frappe.get_doc({
        "doctype": CAT, "category_name": f"TEST F12 NEG {TAG}", "expense_account": EXP1, "auto_approve_limit": -5,
        "change_reason": f"TEST F12 negative limit {TAG}"}).insert()), "BAD_PAYLOAD"))
    check("category_non_expense_account_refused", lambda: raises(lambda: as_user(OWNER, lambda: frappe.get_doc({
        "doctype": CAT, "category_name": f"TEST F12 BADACC {TAG}", "expense_account": CASH_A, "auto_approve_limit": 5,
        "change_reason": f"TEST F12 cash as expense {TAG}"}).insert()), "BAD_PAYLOAD"))
    check("category_delete_refused", lambda: refused(lambda: frappe.delete_doc(CAT, NONE), "EXPENSE_LOCKED"))
    check("manager_does_not_read_the_limits", lambda: as_user(U["mgr_a"], lambda: (lambda d: (
        d.get("auto_approve_limit") in (None, 0) and d.get("monthly_auto_cap") in (None, 0) and not d.get("expense_account"), str({k: d.get(k) for k in (
            "auto_approve_limit", "expense_account")})))(frappe.client.get(CAT, LOW))))
    check("accountant_reads_the_limits_positive_control", lambda: as_user(U["acc"], lambda: flt(frappe.client.get(CAT, LOW).get("auto_approve_limit")) == 500))
    frappe.db.commit()
    # ---------------------------------------------------------------- recording: the receipt photo
    check("receipt_required", lambda: raises(lambda: rec(U["mgr_a"], branch=wa, category=LOW, receipt=None), "RECEIPT_REQUIRED"))
    check("public_receipt_refused", lambda: raises(lambda: rec(U["mgr_a"], branch=wa, category=LOW, receipt=upload(U["mgr_a"], private=0)), "RECEIPT_PRIVATE"))
    check("receipt_of_another_person_refused", lambda: refused(lambda: rec(U["mgr_a"], branch=wa, category=LOW, receipt=upload(U["mgr_b"])), "RECEIPT_NOT_YOURS"))
    check("non_image_receipt_refused", lambda: raises(lambda: rec(U["mgr_a"], branch=wa, category=LOW, receipt=upload(U["mgr_a"], ext="txt")), "RECEIPT_TYPE"))
    check("unknown_receipt_refused", lambda: raises(lambda: rec(U["mgr_a"], branch=wa, category=LOW, receipt=f"/private/files/none-{TAG}.png"), "RECEIPT_REQUIRED"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- who records where
    check("manager_records_other_branch_refused", lambda: refused(lambda: rec(U["mgr_a"], branch=wb, category=LOW), "NOT_YOUR_BRANCH"))
    check("cashier_records_refused", lambda: refused(lambda: rec(U["cashier"], branch=wa, category=LOW), "NOT_ALLOWED"))
    check("ordinary_user_records_refused", lambda: refused(lambda: rec(U["plain"], branch=wa, category=LOW), "NOT_ALLOWED"))
    check("manager_posts_to_other_branch_cash_refused", lambda: refused(lambda: rec(U["mgr_a"], branch=wa, category=LOW, cash_account=CASH_B),
                                                                       "NOT_YOUR_BRANCH_CASH"))
    check("accountant_posts_to_other_branch_cash_refused", lambda: refused(lambda: rec(U["acc"], branch=wa, category=LOW, cash_account=CASH_B),
                                                                          "NOT_YOUR_BRANCH_CASH"))
    def client_insert_other_cash():
        r = upload(U["mgr_a"])
        return as_user(U["mgr_a"], lambda: frappe.client.insert({"doctype": DT, "branch": wa, "category": LOW, "amount": 10, "expense_date": str(TODAY),
                                                                  "cash_account": CASH_B, "receipt": r}))
    check("client_insert_with_other_branch_cash_refused", lambda: refused(client_insert_other_cash, "NOT_YOUR_BRANCH_CASH"))
    check("future_date_refused", lambda: raises(lambda: rec(U["mgr_a"], branch=wa, category=LOW, expense_date=str(add_days(TODAY, 2))), "BAD_PAYLOAD"))
    check("zero_amount_refused", lambda: raises(lambda: rec(U["mgr_a"], branch=wa, category=LOW, amount=0), "BAD_PAYLOAD"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- below the limit: posted at once from the branch cash
    a0, b0, e0 = acc_balance(CASH_A), acc_balance(CASH_B), acc_balance(EXP1)
    R1 = upload(U["mgr_a"])
    E1 = rec(U["mgr_a"], branch=wa, category=LOW, amount=200, receipt=R1)["name"]
    frappe.db.commit()
    check("small_expense_auto_posted", lambda: (get(E1, "status") == "Posted" and get(E1, "approval_kind") == "Auto" and bool(get(E1, "journal_entry")),
                                                f"{get(E1, 'status')} {get(E1, 'approval_kind')}"))
    check("posting_credits_own_branch_cash", lambda: (je_lines(get(E1, "journal_entry")) == {(EXP1, 200.0, 0.0), (CASH_A, 0.0, 200.0)},
                                                      str(je_lines(get(E1, "journal_entry")))))
    check("branch_a_cash_down", lambda: (abs((a0 - acc_balance(CASH_A)) - 200) < 0.01, f"{a0} -> {acc_balance(CASH_A)}"))
    check("branch_b_cash_untouched", lambda: (abs(acc_balance(CASH_B) - b0) < 0.01, f"{b0} -> {acc_balance(CASH_B)}"))
    check("expense_account_up", lambda: (abs((acc_balance(EXP1) - e0) - 200) < 0.01, ""))
    fname = frappe.db.get_value("File", {"file_url": R1, "attached_to_doctype": DT, "attached_to_name": E1}, "name")
    check("receipt_attached_private", lambda: (bool(fname) and cint(frappe.db.get_value("File", fname, "is_private")) == 1, str(fname)))
    check("recording_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": E1, "event": "expense_recorded"}, limit=1)))
    check("receipt_reused_refused", lambda: raises(lambda: rec(U["mgr_a"], branch=wa, category=LOW, amount=50, receipt=R1), "RECEIPT"))
    def client_insert_controlled():
        r = upload(U["mgr_a"])
        d = as_user(U["mgr_a"], lambda: frappe.client.insert({"doctype": DT, "branch": wa, "category": NONE, "amount": 20, "expense_date": str(TODAY), "receipt": r,
                                                              "status": "Posted", "journal_entry": get(E1, "journal_entry"), "approved_by": OWNER,
                                                              "approval_kind": "Owner"}))
        return d["status"] == "Pending Approval" and not d.get("journal_entry") and not d.get("approved_by"), str({k: d.get(k) for k in ("status", "journal_entry")})
    check("client_insert_with_a_status_lands_pending", client_insert_controlled)
    frappe.db.rollback()
    # ---------------------------------------------------------------- above the limit: the owner approves
    E2 = rec(U["mgr_a"], branch=wa, category=LOW, amount=900)["name"]
    frappe.db.commit()
    check("large_expense_waits_for_the_owner", lambda: (get(E2, "status") == "Pending Approval" and not get(E2, "journal_entry"), get(E2, "status")))
    check("owner_alert_queued_not_sent", lambda: bool(frappe.get_all("PARIS WhatsApp Message", filters={"status": "Pending", "message": ["like", f"%{E2}%"]}, limit=1)))
    check("manager_approves_own_above_limit_refused", lambda: refused(lambda: act(U["mgr_a"], "approve", E2), "NOT_ALLOWED"))
    check("other_manager_same_branch_without_grant_refused", lambda: refused(lambda: act(U["mgr_a2"], "approve", E2), "NOT_ALLOWED"))
    check("accountant_without_grant_refused", lambda: refused(lambda: act(U["acc"], "approve", E2), "NOT_ALLOWED"))
    check("cashier_approve_refused", lambda: refused(lambda: act(U["cashier"], "approve", E2)))
    check("pending_still_pending", lambda: (get(E2, "status") == "Pending Approval", get(E2, "status")))
    rules = []
    try:
        rules.append(owner_rule(OWNER, U["mgr_a"], "EXP-APPROVE", "Grant"))
        rules.append(owner_rule(OWNER, U["mgr_b"], "EXP-APPROVE", "Grant"))
        frappe.db.commit()
        check("granted_manager_still_never_approves_his_own", lambda: refused(lambda: act(U["mgr_a"], "approve", E2), "FOUR_EYES"))
        check("granted_manager_of_other_branch_refused", lambda: refused(lambda: act(U["mgr_b"], "approve", E2), "NOT_YOUR_BRANCH"))
        E3 = rec(U["mgr_a2"], branch=wa, category=LOW, amount=700)["name"]
        frappe.db.commit()
        check("granted_manager_approves_a_colleague_positive_control", lambda: (act(U["mgr_a"], "approve", E3)["status"] == "Posted"
                                                                                 and get(E3, "approval_kind") == "Granted", get(E3, "status")))
        rules.append(owner_rule(OWNER, U["mgr_a2"], "EXP-APPROVE", "Ask"))
        frappe.db.commit()
        check("ask_rule_sends_to_owner", lambda: refused(lambda: act(U["mgr_a2"], "approve", E2), "ASK_OWNER"))
        frappe.db.rollback()
    finally:
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()
    a1 = acc_balance(CASH_A)
    check("owner_approves_positive_control", lambda: (act(OWNER, "approve", E2)["status"] == "Posted" and get(E2, "approval_kind") == "Owner"
                                                      and get(E2, "approved_by") == OWNER, get(E2, "status")))
    frappe.db.commit()
    check("approval_posted_from_branch_cash", lambda: (abs((a1 - acc_balance(CASH_A)) - 900) < 0.01, f"{a1} -> {acc_balance(CASH_A)}"))
    check("approve_twice_refused", lambda: raises(lambda: act(OWNER, "approve", E2), "BAD_MOVE"))
    # ---------------------------------------------------------------- no edit after approval, no delete, no rename
    check("manager_edits_amount_after_approval_refused", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.set_value(DT, E2, "amount", 1))))
    check("accountant_edits_after_approval_refused", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, E2, "note", "x"))))
    check("administrator_edits_amount_refused", lambda: refused(lambda: frappe.client.set_value(DT, E2, "amount", 1), "EXPENSE_LOCKED"))
    check("administrator_edits_cash_account_refused", lambda: refused(lambda: frappe.client.set_value(DT, E2, "cash_account", CASH_B), "EXPENSE_LOCKED"))
    check("administrator_edits_receipt_refused", lambda: refused(lambda: frappe.client.set_value(DT, E2, "receipt", upload("Administrator")), "EXPENSE_LOCKED"))
    check("status_direct_write_refused", lambda: refused(lambda: frappe.client.set_value(DT, E2, "status", "Pending Approval"), "EXPENSE_LOCKED"))
    frappe.db.rollback()
    check("amount_unchanged", lambda: (flt(get(E2, "amount")) == 900, str(get(E2, "amount"))))
    check("expense_delete_refused", lambda: refused(lambda: frappe.delete_doc(DT, E2), "EXPENSE_LOCKED"))
    check("expense_rename_refused", lambda: (lambda r: (r[0] and frappe.db.exists(DT, E2), r[1]))(raises(lambda: frappe.rename_doc(DT, E2, f"PX-RENAMED-{TAG}"))))
    check("expense_journal_cancel_refused", lambda: refused(lambda: frappe.get_doc("Journal Entry", get(E2, "journal_entry")).cancel(), "EXPENSE_LEDGER"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- scope
    check("other_branch_manager_cannot_read", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(DT, E1))))
    check("other_branch_manager_list_has_none", lambda: as_user(U["mgr_b"], lambda: (not frappe.get_list(DT, filters={"name": ["in", [E1, E2]]}), "")))
    check("cashier_cannot_read", lambda: as_user(U["cashier"], lambda: refused(lambda: frappe.client.get(DT, E1))))
    check("ordinary_user_cannot_read", lambda: as_user(U["plain"], lambda: refused(lambda: frappe.client.get(DT, E1))))
    check("own_branch_manager_reads_positive_control", lambda: as_user(U["mgr_a"], lambda: len(frappe.get_list(DT, filters={"name": ["in", [E1, E2]]})) == 2))
    check("accountant_reads_positive_control", lambda: as_user(U["acc"], lambda: frappe.client.get(DT, E1)["branch"] == wa))
    # ---------------------------------------------------------------- the receipt file
    fdoc = frappe.get_doc("File", fname)
    for key in ("mgr_b", "cashier", "plain"):
        check(f"{key}_cannot_read_receipt", lambda key=key: (not frappe.has_permission("File", "read", doc=fdoc, user=U[key]), "readable"))
    check("own_manager_reads_receipt_positive_control", lambda: frappe.has_permission("File", "read", doc=fdoc, user=U["mgr_a"]))
    check("other_manager_lists_no_receipt", lambda: as_user(U["mgr_b"], lambda: not frappe.get_list("File", filters={"name": fname}, pluck="name")))
    check("recorder_cannot_delete_receipt", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.delete_doc("File", fname))))
    check("receipt_bytes_kept", lambda: (os.path.exists(fdoc.get_full_path()), fdoc.get_full_path()))
    for who, user in (("owner", OWNER), ("manager", U["mgr_a"])):
        for label, path, fd, method in (("client_delete", "/api/method/frappe.client.delete", {"doctype": "File", "name": fname}, "POST"),
                                        ("rest_delete", f"/api/resource/File/{fname}", {}, "DELETE"),
                                        ("remove_attach", "/api/method/frappe.desk.form.utils.remove_attach", {"fid": fname, "dt": DT, "dn": E1}, "POST"),
                                        ("delete_items", "/api/method/frappe.desk.reportview.delete_items", {"doctype": "File", "items": json.dumps([fname])}, "POST")):
            check(f"receipt_{label}_route_refused_{who}", lambda user=user, path=path, fd=fd, method=method: refused(
                lambda: X.refuse_request(user, path, fd, method=method), "EXPENSE_RECEIPT_LOCKED"))
    check("receipt_get_route_owner_passes_positive_control", lambda: X.refuse_request(OWNER, "/api/method/frappe.client.get", {"doctype": "File", "name": fname},
                                                                                       method="GET") is None)
    check("receipt_path_other_manager_refused", lambda: refused(lambda: X.refuse_request(U["mgr_b"], R1, {}, method="GET")))
    check("receipt_path_variant_other_manager_refused", lambda: refused(lambda: X.refuse_request(U["mgr_b"], R1.replace("/private/files/", "/private/files//").upper(),
                                                                                                 {}, method="GET")))
    check("receipt_path_own_manager_positive_control", lambda: X.refuse_request(U["mgr_a"], R1, {}, method="GET") is None)
    def make_public():
        f = frappe.get_doc("File", fname)
        f.is_private = 0
        f.save(ignore_permissions=True)
    check("receipt_made_public_refused", lambda: refused(make_public, "EXPENSE_RECEIPT_LOCKED"))
    def move_off():
        f = frappe.get_doc("File", fname)
        f.attached_to_doctype, f.attached_to_name = "Customer", cust
        f.save(ignore_permissions=True)
    check("receipt_moved_refused", lambda: refused(move_off, "EXPENSE_RECEIPT_LOCKED"))
    def pointer_row():
        return as_user(U["mgr_b"], lambda: frappe.get_doc({"doctype": "File", "file_url": R1, "file_name": f"p-{TAG}.png", "is_private": 1}).insert(
            ignore_permissions=True))
    check("pointer_file_row_to_a_receipt_refused", lambda: (lambda r: (r[0] and frappe.db.count("File", {"file_url": R1}) == 1, r[1]))(raises(pointer_row)))
    def extra_attachment():
        return as_user(U["mgr_a"], lambda: frappe.get_doc({"doctype": "File", "file_name": f"x-{TAG}.png", "attached_to_doctype": DT, "attached_to_name": E1,
                                                            "is_private": 1, "content": png(b"extra")}).insert(ignore_permissions=True))
    check("second_file_on_a_recorded_expense_refused", lambda: refused(extra_attachment, "EXPENSE_RECEIPT_LOCKED"))
    frappe.db.rollback()
    check("receipt_still_private_in_place", lambda: (lambda f: (cint(f.is_private) == 1 and f.attached_to_name == E1 and f.file_url == R1, str(f.attached_to_doctype)))(
        frappe.get_doc("File", fname)))
    from frappe.share import add as share_add
    shr = {"ignore_share_permission": True}
    check("docshare_of_expense_refused", lambda: refused(lambda: share_add(DT, E1, U["mgr_b"], read=1, flags=shr), "EXPENSE_NO_SHARE"))
    check("docshare_of_receipt_refused", lambda: refused(lambda: share_add("File", fname, U["mgr_b"], read=1, flags=shr), "EXPENSE_NO_SHARE"))
    check("docshare_to_everyone_refused", lambda: refused(lambda: share_add(DT, E1, None, read=1, everyone=1, flags=shr), "EXPENSE_NO_SHARE"))
    frappe.db.rollback()
    check("other_documents_still_shareable_positive_control", lambda: bool(share_add("Customer", cust, U["acc"], read=1, flags=shr)))
    frappe.db.rollback()
    # ---------------------------------------------------------------- Version rows
    def fake_version():
        v = frappe.get_doc({"doctype": "Version", "ref_doctype": DT, "docname": E1, "data": json.dumps({"changed": [["amount", 1, 200]]})})
        v.insert(ignore_permissions=True)
        return v.name
    V1 = fake_version()
    frappe.db.commit()
    check("sysmgr_lists_no_expense_versions", lambda: as_user(U["sysmgr"], lambda: not frappe.get_list("Version", filters={"ref_doctype": DT}, pluck="name")))
    check("sysmgr_cannot_read_expense_version", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get("Version", V1))))
    check("owner_reads_expense_version_positive_control", lambda: as_user(OWNER, lambda: V1 in frappe.get_list("Version", filters={"ref_doctype": DT}, pluck="name")))
    frappe.delete_doc("Version", V1, ignore_permissions=True, force=True)
    frappe.db.commit()
    # ---------------------------------------------------------------- reject, withdraw, cancel
    E4 = rec(U["mgr_a"], branch=wa, category=NONE, amount=60)["name"]
    E5 = rec(U["mgr_a"], branch=wa, category=NONE, amount=70)["name"]
    frappe.db.commit()
    check("no_limit_category_waits", lambda: (get(E4, "status") == "Pending Approval", get(E4, "status")))
    check("reject_needs_reason", lambda: raises(lambda: act(OWNER, "reject", E4, reason="no"), "REASON_REQUIRED"))
    check("owner_rejects", lambda: (act(OWNER, "reject", E4, reason=f"TEST F12 not a branch cost {TAG}")["status"] == "Rejected" and not get(E4, "journal_entry"), ""))
    check("rejected_cannot_be_approved", lambda: raises(lambda: act(OWNER, "approve", E4), "BAD_MOVE"))
    check("colleague_cannot_withdraw", lambda: refused(lambda: act(U["mgr_a2"], "withdraw", E5, reason=f"TEST F12 not mine to withdraw {TAG}"), "NOT_ALLOWED"))
    check("recorder_withdraws_own_pending", lambda: act(U["mgr_a"], "withdraw", E5, reason=f"TEST F12 typed the wrong amount {TAG}")["status"] == "Withdrawn")
    frappe.db.commit()
    c0 = acc_balance(CASH_A)
    check("manager_cancel_posted_refused", lambda: refused(lambda: act(U["mgr_a"], "cancel", E1, reason=f"TEST F12 undo my expense {TAG}"), "NOT_ALLOWED"))
    check("cancel_needs_reason", lambda: raises(lambda: act(OWNER, "cancel", E1, reason="x"), "REASON_REQUIRED"))
    def owner_cancel():
        r = act(OWNER, "cancel", E1, reason=f"TEST F12 paid twice by mistake {TAG}")
        ok = (r["status"] == "Cancelled" and bool(get(E1, "reverse_journal")) and frappe.db.get_value("Journal Entry", get(E1, "journal_entry"), "docstatus") == 1
              and je_lines(get(E1, "reverse_journal")) == {(EXP1, 0.0, 200.0), (CASH_A, 200.0, 0.0)})
        return ok, str(r)
    check("owner_cancel_reverses_with_a_new_entry", owner_cancel)
    frappe.db.commit()
    check("cancel_gives_the_cash_back", lambda: (abs((acc_balance(CASH_A) - c0) - 200) < 0.01, f"{c0} -> {acc_balance(CASH_A)}"))
    check("cancel_twice_refused", lambda: raises(lambda: act(OWNER, "cancel", E1, reason=f"TEST F12 again and again {TAG}"), "BAD_MOVE"))
    check("cancel_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": E1, "event": "expense_cancelled"}, limit=1)))
    # ---------------------------------------------------------------- the monthly cap of auto-approval
    E6 = rec(U["mgr_a"], branch=wa, category=CAP, amount=250)["name"]
    E7 = rec(U["mgr_a"], branch=wa, category=CAP, amount=200)["name"]
    frappe.db.commit()
    check("below_cap_auto_posted", lambda: (get(E6, "status") == "Posted" and get(E6, "approval_kind") == "Auto", get(E6, "status")))
    check("over_monthly_cap_waits_no_splitting", lambda: (get(E7, "status") == "Pending Approval", get(E7, "status")))
    # ---------------------------------------------------------------- the monthly report
    from paris_erp import expense_logic as XL
    y, m = XL.month_of(getdate(TODAY))
    py, pm = XL.previous_month(y, m)
    E8 = rec(U["mgr_a"], branch=wa, category=CAP, amount=50)["name"]
    if get(E8, "status") != "Posted":
        act(OWNER, "approve", E8)
    frappe.db.set_value(DT, E8, "expense_date", f"{py}-{pm:02d}-15", update_modified=False)      # test fixture: last month's expense
    EB = rec(U["mgr_b"], branch=wb, category=LOW, amount=40)["name"]
    frappe.db.commit()
    month = f"{y}-{m:02d}"
    def mgr_report():
        r = as_user(U["mgr_a"], lambda: X.monthly_report(month=month))
        rows = {(x["branch"], x["category"]): x for x in r["rows"]}
        ok = (all(b == wa for b, _c in rows) and abs(rows[(wa, CAP)]["this_month"] - 250) < 0.01 and abs(rows[(wa, CAP)]["previous_month"] - 50) < 0.01
              and abs(rows[(wa, LOW)]["this_month"] - 1600) < 0.01)
        return ok, str({k[1][-12:]: (v["this_month"], v["previous_month"]) for k, v in rows.items()})
    check("manager_report_own_branch_vs_previous_month", mgr_report)
    check("manager_report_other_branch_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: X.monthly_report(month=month, branch=wb)), "NOT_YOUR_BRANCH"))
    check("cashier_report_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: X.monthly_report(month=month))))
    check("ordinary_user_report_refused", lambda: refused(lambda: as_user(U["plain"], lambda: X.monthly_report(month=month))))
    def owner_report():
        r = as_user(OWNER, lambda: X.monthly_report(month=month))
        bs = {x["branch"] for x in r["rows"]}
        return {wa, wb} <= bs, str(sorted(bs)[-3:])
    check("owner_report_all_branches_positive_control", owner_report)
    check("bad_month_refused", lambda: raises(lambda: as_user(OWNER, lambda: X.monthly_report(month="2026-13")), "BAD_PAYLOAD"))
    def script_report():
        from frappe.desk.query_report import run as qr
        r = as_user(U["mgr_a"], lambda: qr("PARIS Monthly Branch Expenses", filters={"month": month}))
        return all(row.get("branch") == wa for row in r["result"] if isinstance(row, dict) and row.get("branch")) and bool(r["result"]), str(len(r["result"]))
    check("script_report_for_manager_own_branch", script_report)
    # ---------------------------------------------------------------- D-097 Block
    rules = []
    try:
        rules.append(owner_rule(OWNER, U["mgr_a2"], "EXP-RECORD", "Block"))
        frappe.db.commit()
        check("blocked_manager_cannot_record", lambda: refused(lambda: rec(U["mgr_a2"], branch=wa, category=LOW), "NOT_ALLOWED"))
        rules.append(owner_rule(OWNER, U["mgr_b"], "EXP-RECORD", "Block"))
        rules.append(owner_rule(OWNER, U["mgr_b"], "EXP-RECORD", "Grant", branch=wb))
        frappe.db.commit()
        check("branch_grant_beats_general_block", lambda: rec(U["mgr_b"], branch=wb, category=NONE, amount=15)["status"] == "Pending Approval")
        check("grant_never_opens_another_branch", lambda: refused(lambda: rec(U["mgr_b"], branch=wa, category=NONE, amount=15)))
        rules.append(owner_rule(OWNER, U["cashier"], "EXP-RECORD", "Grant", branch=wa))
        frappe.db.commit()
        # D-097 (V12 claim 3, D-072): the owner's grant works for a person without the expense roles; branch isolation stays fixed
        check("grant_to_role_less_cashier_records_own_branch_d097", lambda: rec(U["cashier"], branch=wa, category=NONE, amount=15)["status"] == "Pending Approval")
        check("grant_to_role_less_cashier_other_branch_still_refused", lambda: refused(lambda: rec(U["cashier"], branch=wb, category=NONE, amount=15)))
        frappe.db.rollback()
        check("rule_by_accountant_refused", lambda: refused(lambda: owner_rule(U["acc"], U["mgr_a"], "EXP-APPROVE", "Grant")))
        check("rule_by_non_owner_system_manager_refused", lambda: refused(lambda: owner_rule(U["sysmgr"], U["mgr_a"], "EXP-APPROVE", "Grant"), "OWNER_ONLY"))
    finally:
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()
    # ---------------------------------------------------------------- D-145 item 6 (group C): a small expense without a photo
    # under the owner's amount (PARIS Settings expense_no_receipt_below, empty = off) the photo may be left out; the expense is marked and always waits
    # for the owner, even under its category's auto-approve limit; at or above the amount, or with the setting off, the photo is still required
    NOREC = make_category(OWNER, "NOREC", 500, 0, EXP2)
    def set_no_receipt(v):
        frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field='expense_no_receipt_below'")
        if v is not None:
            frappe.db.sql("insert into `tabSingles` (doctype, field, value) values ('PARIS Settings', 'expense_no_receipt_below', %s)", (str(v),))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    norec_rules = []
    try:
        check("no_photo_still_refused_while_the_setting_is_off", lambda: raises(lambda: rec(U["mgr_b"], branch=wb, category=NOREC, receipt=None, amount=10), "RECEIPT_REQUIRED"))
        set_no_receipt(50)
        r = rec(U["mgr_b"], branch=wb, category=NOREC, receipt=None, amount=49)
        frappe.db.commit()
        check("small_expense_without_photo_is_recorded_marked_and_waits_for_the_owner", lambda: (
            r["status"] == "Pending Approval" and not r.get("journal_entry") and cint(get(r["name"], "no_receipt")) == 1, f"{r} no_receipt={get(r['name'], 'no_receipt')}"))
        check("at_the_amount_a_photo_is_required", lambda: raises(lambda: rec(U["mgr_b"], branch=wb, category=NOREC, receipt=None, amount=50), "RECEIPT_REQUIRED"))
        r2 = rec(U["mgr_b"], branch=wb, category=NOREC, amount=20)
        frappe.db.commit()
        check("with_a_photo_it_is_not_marked", lambda: (cint(get(r2["name"], "no_receipt")) == 0, str(r2)))
        photo = upload(U["mgr_b"])          # (run 52551692542: uploading inside as_user put the session back to Administrator)

        def client_marks():
            d = frappe.get_doc({"doctype": DT, "branch": wb, "category": NOREC, "amount": 22, "expense_date": str(TODAY), "receipt": photo,
                                "no_receipt": 1, "note": f"TEST F12 {TAG} client mark"})
            d.flags.ignore_permissions = True
            d.insert()
            return d.name
        n3 = as_user(U["mgr_b"], client_marks)
        frappe.db.commit()
        check("the_mark_is_the_servers_not_the_clients", lambda: (cint(get(n3, "no_receipt")) == 0, str(get(n3, "no_receipt"))))
        def sys_sets():
            st = frappe.get_single("PARIS Settings")
            st.expense_no_receipt_below = 999
            st.limit_change_reason = f"TEST F12 {TAG} attack on the no-photo amount {secrets.token_hex(2)}"
            st.save(ignore_permissions=True)
        check("non_owner_system_manager_cannot_set_the_no_photo_amount", lambda: as_user(U["sysmgr"], lambda: refused(sys_sets, "OWNER_ONLY")))
        frappe.db.rollback()
        # review 29 Dec (group C, findings 5, 12): a granted approver never approves a no-photo expense (it waits for the owner himself);
        # the owner's own change of the amount needs a fresh reason and is logged with before and after
        rA = rec(U["mgr_a2"], branch=wa, category=NOREC, receipt=None, amount=30)
        norec_rules.append(owner_rule(OWNER, U["mgr_a"], "EXP-APPROVE", "Grant"))
        frappe.db.commit()
        check("granted_manager_cannot_approve_a_no_photo_expense", lambda: refused(lambda: act(U["mgr_a"], "approve", rA["name"]), "OWNER_ONLY"))
        check("the_no_photo_expense_still_waits", lambda: (get(rA["name"], "status") == "Pending Approval", get(rA["name"], "status")))
        def owner_sets(reason):
            st = frappe.get_single("PARIS Settings")
            st.expense_no_receipt_below = 77
            st.limit_change_reason = reason
            st.save(ignore_permissions=True)
        check("owner_change_of_the_no_photo_amount_without_a_reason_refused", lambda: as_user(OWNER, lambda: raises(lambda: owner_sets(""), "LIMIT_REASON_REQUIRED")))      # a ValidationError (limits._fresh_reason), not a PermissionError
        frappe.db.rollback()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        why = f"TEST F12 {TAG} owner sets the no-photo amount {secrets.token_hex(2)}"
        as_user(OWNER, lambda: owner_sets(why))
        frappe.db.commit()
        logs = frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "reason": why}, fields=["details"], limit=1)
        check("owner_change_of_the_no_photo_amount_is_logged_with_before_and_after", lambda: (
            bool(logs) and "expense_no_receipt_below" in str(logs[0].details) and "77" in str(logs[0].details), str(logs)[:300]))
    finally:
        for n in norec_rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                print(f"INFO f12 cleanup rule {n}: {_err(e)}", flush=True)
        frappe.db.commit()
        set_no_receipt(None)
    # ---------------------------------------------------------------- D-146: the branch's monthly expense budget
    budget, bud_rules = None, []
    try:
        def set_budget(v, alert=80, reason=None):
            def go():
                name = frappe.db.get_value("PARIS Expense Budget", {"branch": wb})
                d = frappe.get_doc("PARIS Expense Budget", name) if name else frappe.new_doc("PARIS Expense Budget")
                d.update({"branch": wb, "monthly_budget": v, "alert_percent": alert, "reason": reason or f"TEST F12 {TAG} the monthly budget of this branch {secrets.token_hex(2)}"})
                d.save() if name else d.insert()
                return d.name
            return as_user(OWNER, go)
        check("non_owner_cannot_set_a_budget", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.get_doc(
            {"doctype": "PARIS Expense Budget", "branch": wb, "monthly_budget": 1, "reason": f"TEST F12 {TAG} attack budget"}).insert(), "OWNER_ONLY")))
        spent = flt(frappe.db.sql("""select ifnull(sum(amount), 0) from `tabPARIS Branch Expense` where branch = %s and status in ('Posted', 'Pending Approval')
                                     and expense_date between %s and %s""", (wb, str(TODAY)[:8] + "01", str(TODAY)))[0][0])
        u = max(100, int(spent / 5) + 1)          # the amounts scale with what the month already holds: e1 stays under the 80% share, e2 crosses it
        BUD = make_category(OWNER, "BUD", 10 * u, 0, EXP2)
        budget = set_budget(spent + 3 * u)
        frappe.db.commit()
        logged = frappe.get_all("PARIS Audit Log", filters={"event": "expense_budget", "reference_name": budget}, limit=1)
        check("the_budget_is_logged", lambda: (bool(logged), str(logged)))
        e1 = rec(U["mgr_b"], branch=wb, category=BUD, amount=u)
        frappe.db.commit()
        check("under_the_budget_it_goes_on_as_before", lambda: (e1["status"] == "Posted", str(e1)))
        e2 = rec(U["mgr_b"], branch=wb, category=BUD, amount=round(1.5 * u))
        frappe.db.commit()
        told = frappe.get_all("Notification Log", filters={"for_user": OWNER, "subject": ["like", "%budget%"], "document_name": e2["name"]}, limit=1)
        check("crossing_the_alert_share_tells_the_owner_and_goes_on", lambda: (e2["status"] == "Posted" and bool(told), f"{e2} {told}"))
        e3 = rec(U["mgr_b"], branch=wb, category=BUD, amount=u)
        frappe.db.commit()
        check("past_the_budget_it_waits_for_the_owner", lambda: (e3["status"] == "Pending Approval" and not e3.get("journal_entry"), str(e3)))
        e4 = rec(U["mgr_b"], branch=wb, category=BUD, amount=10)
        frappe.db.commit()
        check("a_waiting_one_counts_so_a_small_split_also_waits", lambda: (e4["status"] == "Pending Approval", str(e4)))
        check("the_expense_past_the_budget_is_marked", lambda: (cint(get(e3["name"], "over_budget")) == 1, str(get(e3["name"], "over_budget"))))
        bud_rules.append(owner_rule(OWNER, U["acc"], "EXP-APPROVE", "Grant"))          # a chain-wide accountant the owner lets approve
        frappe.db.commit()
        check("a_granted_approver_cannot_approve_past_the_budget", lambda: refused(lambda: act(U["acc"], "approve", e3["name"]), "OWNER_ONLY"))
        check("the_owner_approves_past_the_budget", lambda: (act(OWNER, "approve", e3["name"]) is not None and get(e3["name"], "status") == "Posted", get(e3["name"], "status")))
        frappe.db.commit()
        set_budget(0)
        frappe.db.commit()
        e5 = rec(U["mgr_b"], branch=wb, category=BUD, amount=10)
        frappe.db.commit()
        check("a_budget_of_zero_is_no_budget", lambda: (e5["status"] == "Posted", str(e5)))
        check("a_budget_is_never_deleted", lambda: raises(lambda: as_user(OWNER, lambda: frappe.delete_doc("PARIS Expense Budget", budget)), "EXPENSE_LOCKED"))
        frappe.db.rollback()
    finally:
        if budget and frappe.db.exists("PARIS Expense Budget", budget):
            set_budget(0)                      # no budget again (a budget row is never deleted: review 29 Dec, finding 12)
            frappe.db.commit()
        for n in bud_rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n, ignore_permissions=True))
                frappe.db.commit()
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
    # ---------------------------------------------------------------- D-036: a non-owner System Manager with an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        OWN = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(OWN))
        check("d036_system_manager_refused_expense", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get(DT, E2))))
        check("d036_system_manager_list_empty", lambda: as_user(U["sysmgr"], lambda: not frappe.get_list(DT, pluck="name")))
        check("d036_system_manager_refused_report", lambda: as_user(U["sysmgr"], lambda: refused(lambda: X.monthly_report(month=month), "COMPANY_FIGURES")))
        check("d036_system_manager_refused_receipt", lambda: (not frappe.has_permission("File", "read", doc=frappe.get_doc("File", fname), user=U["sysmgr"]), ""))
        check("d036_administrator_refused_expense_route", lambda: refused(lambda: X.refuse_request("Administrator", f"/api/resource/{DT}/{E2}", {}), "COMPANY_FIGURES"))
        check("d036_administrator_refused_expense_by_cmd", lambda: refused(lambda: X.refuse_request("Administrator", "/api/method/frappe.client.get",
                                                                                                    {"doctype": DT, "name": E2}), "COMPANY_FIGURES"))
        check("d036_administrator_refused_receipt_path", lambda: refused(lambda: X.refuse_request("Administrator", R1, {})))
        check("d036_administrator_refused_version_list", lambda: refused(lambda: X.refuse_request("Administrator", "/api/method/frappe.client.get_list",
                                                                                                  {"doctype": "Version", "filters": json.dumps({"ref_doctype": DT})})))
        check("d036_administrator_other_route_positive_control", lambda: (X.refuse_request("Administrator", "/api/resource/ToDo", {}) is None, ""))
        check("d036_owner_route_positive_control", lambda: (X.refuse_request(OWN, f"/api/resource/{DT}/{E2}", {}) is None, ""))
        check("d036_owner_reads_positive_control", lambda: as_user(OWN, lambda: frappe.client.get(DT, E2)["branch"] == wa))
        def api_key_approval():
            frappe.local.request = frappe._dict(method="POST", path="/api/method/paris_erp.expenses.approve", headers={"Authorization": "token f12:x"})
            try:
                return as_user(OWN, lambda: refused(lambda: X.approve(E7)))
            finally:
                frappe.local.request = None
        check("owner_approval_needs_his_own_session", lambda: (lambda r: (r[0] and get(E7, "status") == "Pending Approval", r[1]))(api_key_approval()))
        frappe.db.rollback()
        def cookie_cancel_without_code():
            frappe.local.request = frappe._dict(method="POST", path="/api/method/paris_erp.expenses.cancel", headers={})
            try:
                return as_user(OWN, lambda: refused(lambda: X.cancel(E2, reason=f"TEST F12 step-up needed {TAG}")))
            finally:
                frappe.local.request = None
        check("owner_cancel_in_his_session_needs_his_step_up_code", lambda: (lambda r: (r[0] and get(E2, "status") == "Posted", r[1]))(cookie_cancel_without_code()))
        frappe.db.rollback()
        def cookie_category_without_code():
            frappe.local.request = frappe._dict(method="POST", path="/api/method/frappe.client.save", headers={})
            try:
                return as_user(OWN, lambda: refused(lambda: raise_limit(OWN, f"TEST F12 raise with no code {TAG}")))
            finally:
                frappe.local.request = None
        check("owner_category_change_needs_his_step_up_code", lambda: (lambda r: (r[0] and flt(frappe.db.get_value(CAT, LOW, "auto_approve_limit")) == 500, r[1]))(
            cookie_category_without_code()))
        frappe.db.rollback()
        check("owner_approves_in_console_positive_control", lambda: as_user(OWN, lambda: X.approve(E7))["status"] == "Posted")
        frappe.db.commit()
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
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
exec(compile(SRC, "paris_f12_runtime", "exec"), {"__name__": "__paris_f12__"})

print("INFO paris_f12 end of script", flush=True)
