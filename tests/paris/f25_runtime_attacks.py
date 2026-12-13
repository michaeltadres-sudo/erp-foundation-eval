"""F25 (D-085) cash handover from branches on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST
users with random passwords, TEST ledger accounts; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: a handover is Pending and touches no ledger; only the NAMED receiver confirms (the sender, an accountant, the owner / Administrator are
refused); the confirmation posts one Journal Entry for the counted amount (branch cash down, receiving account up); a difference is flagged,
logged and the owner alerted (desk + WhatsApp queued Pending); a rejection and a cancel post nothing; double confirm, edit after confirmation,
cancel after posting, delete, rename, direct insert and the Journal Entry's own cancel are refused (Administrator included); handover from
another branch or from an account that is not the branch's cash is refused; scope (cashier nothing, a branch manager only his branches);
bank deposit (slip number) and courier (owner's per-person grant); the daily list of unconfirmed handovers with their age and the idempotent
morning alert; the owner-only settings; D-097 rules (Grant / Ask / Block); DocShare, Version rows, attachments; D-036.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import datetime
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, now_datetime

SYS = "paris_f25"
DT = "PARIS Cash Handover"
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
    email = f"f25.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F25 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F25 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F25 handover profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_account(name, parent, kind):
    a = frappe.get_doc({"doctype": "Account", "account_name": f"TEST F25 {name} {TAG}", "parent_account": parent, "company": COMPANY,
                        "account_type": kind, "is_group": 0})
    a.insert(ignore_permissions=True)
    return a.name


def bal(account):
    from erpnext.accounts.utils import get_balance_on
    return flt(get_balance_on(account=account, company=COMPANY, date=add_days(TODAY, 1)))


def send(user, **kw):
    from paris_erp import cash_handover as CH
    args = {"branch": WA, "amount": 1000, "to_kind": "Main Treasury"}
    args.update(kw)
    return as_user(user, lambda: CH.send(**args))


def confirm(user, name, amount, bank_ref=None, note=None):
    from paris_erp import cash_handover as CH
    return as_user(user, lambda: CH.confirm(name, amount, bank_ref=bank_ref, note=note))


def get(name, f):
    return frappe.db.get_value(DT, name, f)


def jes_of(name):
    return frappe.get_all("Journal Entry", filters={"user_remark": ["like", f"%{name}%"], "docstatus": ["<", 2]}, pluck="name")


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F25 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def wa_count(like):
    return len(frappe.get_all("PARIS WhatsApp Message", filters={"status": "Pending", "message": ["like", f"%{like}%"]}, pluck="name"))


def run():
    global TODAY, WA
    from paris_erp import audit_log
    from paris_erp import cash_handover as CH
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import permission_rules as PR
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    WA, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F25 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Bank"}, pluck="name", limit=1) \
        or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1)
    TREAS, OWNA, TRANS = make_account("Main Treasury", parent[0], "Cash"), make_account("Owner Cash", parent[0], "Cash"), make_account("Cash In Transit", parent[0], "Cash")
    BANK = make_account("Bank", parent[0], "Bank")
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    CASH = get_bank_cash_account("Cash", COMPANY).get("account")
    U = {"acc": make_user("acc", ["Accounts Manager"]), "accu": make_user("accu", ["Accounts User"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]),
         "mgr_a2": make_user("mgra2", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"]),
         "courier": make_user("cour", [])}
    make_profile("A", WA, [U["cashier"], U["mgr_a"], U["mgr_a2"]], cust)
    make_profile("B", wb, [U["mgr_b"]], cust)
    fields = ("handover_treasury_account", "handover_owner_account", "handover_transit_account", "handover_late_hours")
    had = {f: frappe.db.get_single_value("PARIS Settings", f) for f in fields}
    for f, v in zip(fields, (TREAS, OWNA, TRANS, 24)):
        frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)          # the owner's setup, for this run
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    # V25 (D-072): a send is now refused when it, with the pending handovers, exceeds the branch cash the books show (OVER_BRANCH_CASH);
    # the CI site's branch cash book is 0 (run 49158899482), so this run funds it with a TEST entry first. No check is changed.
    pend = flt(frappe.db.sql("select coalesce(sum(amount), 0) from `tabPARIS Cash Handover` where from_account = %s and status = 'Pending'", CASH)[0][0])
    if bal(CASH) - pend < 20000:
        eq = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Equity"}, pluck="name", limit=1) \
            or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Liability"}, pluck="name", limit=1)
        src, amt, cc = make_account("Funding", eq[0], ""), round(50000 - (bal(CASH) - pend), 2), frappe.get_cached_value("Company", COMPANY, "cost_center")
        je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": COMPANY, "posting_date": TODAY,
                             "user_remark": f"TEST F25 funding of the branch cash for run {TAG}",
                             "accounts": [{"account": CASH, "debit_in_account_currency": amt, "cost_center": cc},
                                          {"account": src, "credit_in_account_currency": amt, "cost_center": cc}]})
        je.insert(ignore_permissions=True)
        je.submit()
        frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={WA} B={wb} cash={CASH} accounts={TREAS},{OWNA},{TRANS},{BANK} owner={'designated' if OW.owner_account() else 'Administrator'}")
    try:
        _main(U, CH, audit_log, PR, OW, OWNER, wb, CASH, TREAS, OWNA, TRANS, BANK)
    finally:
        for f, v in had.items():
            frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


def _main(U, CH, audit_log, PR, OW, OWNER, wb, CASH, TREAS, OWNA, TRANS, BANK):
    # ---------------------------------------------------------------- sending: pending, nothing in the ledger
    cash0, treas0 = bal(CASH), bal(TREAS)
    r1 = send(U["mgr_a"], amount=1000, to_user=U["accu"], note=f"TEST F25 {TAG} day takings")
    H1 = r1["name"]
    check("send_is_pending", lambda: (get(H1, "status") == "Pending" and not get(H1, "journal_entry"), str(r1)))
    check("send_touches_no_ledger", lambda: (abs(bal(CASH) - cash0) < 0.01 and abs(bal(TREAS) - treas0) < 0.01 and not jes_of(H1),
                                             f"cash {cash0}->{bal(CASH)} treasury {treas0}->{bal(TREAS)}"))
    check("send_records_who_from_and_to", lambda: (get(H1, "from_user") == U["mgr_a"] and get(H1, "to_user") == U["accu"] and get(H1, "branch") == WA
                                                   and get(H1, "from_account") == CASH and get(H1, "to_account") == TREAS and bool(get(H1, "sent_on")), ""))
    check("send_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": H1, "event": "handover_sent"}, limit=1)))
    check("receiver_notified", lambda: bool(frappe.get_all("Notification Log", filters={"for_user": U["accu"], "document_name": H1}, limit=1)))
    # ---------------------------------------------------------------- sending attacks
    check("manager_refused_other_branch_cash", lambda: refused(lambda: send(U["mgr_a"], branch=wb, to_user=U["accu"]), "NOT_YOUR_BRANCH"))
    check("other_branch_manager_refused_branch_a_cash", lambda: refused(lambda: send(U["mgr_b"], branch=WA, to_user=U["accu"]), "NOT_YOUR_BRANCH"))
    check("other_branch_manager_sends_own_branch_positive_control", lambda: get(send(U["mgr_b"], branch=wb, amount=10, to_user=U["accu"])["name"], "status") == "Pending")
    check("send_from_an_account_that_is_not_the_branch_cash_refused", lambda: raises(lambda: send(U["mgr_a"], to_user=U["accu"], from_account=TREAS), "BAD_PAYLOAD"))
    check("send_to_oneself_refused", lambda: refused(lambda: send(U["mgr_a"], to_user=U["mgr_a"]), "FOUR_EYES"))
    check("send_to_a_cashier_refused", lambda: refused(lambda: send(U["mgr_a"], to_user=U["cashier"]), "BAD_RECEIVER"))
    check("send_to_owner_kind_with_another_person_refused", lambda: refused(lambda: send(U["mgr_a"], to_kind="Owner", to_user=U["accu"]), "BAD_RECEIVER"))
    check("cashier_refused_send", lambda: refused(lambda: send(U["cashier"], to_user=U["accu"]), "NOT_ALLOWED"))
    for bad in (0, -5, "12.345", "abc"):
        check(f"bad_amount_refused_{str(bad).replace('.', '_').replace('-', 'minus')}", lambda bad=bad: raises(lambda: send(U["mgr_a"], to_user=U["accu"], amount=bad), "BAD_PAYLOAD"))
    check("unknown_kind_refused", lambda: raises(lambda: send(U["mgr_a"], to_user=U["accu"], to_kind="Friend"), "BAD_PAYLOAD"))
    check("bank_deposit_to_a_cash_account_refused", lambda: raises(lambda: send(U["mgr_a"], to_kind="Bank Deposit", to_user=U["acc"], to_account=TREAS), "BAD_PAYLOAD"))
    def client_insert():
        return as_user(U["acc"], lambda: frappe.client.insert({"doctype": DT, "branch": WA, "amount": 5, "to_kind": "Main Treasury", "to_user": U["accu"],
                                                               "from_account": CASH, "to_account": TREAS, "status": "Confirmed"}))
    check("client_insert_refused", lambda: refused(client_insert))
    def admin_insert():
        frappe.get_doc({"doctype": DT, "branch": WA, "company": COMPANY, "amount": 5, "to_kind": "Main Treasury", "to_user": U["accu"], "from_user": U["mgr_a"],
                        "from_account": CASH, "to_account": TREAS, "status": "Pending"}).insert(ignore_permissions=True)
    check("administrator_direct_insert_refused", lambda: refused(admin_insert, "HANDOVER_LOCKED"))
    # ---------------------------------------------------------------- only the named receiver confirms
    check("sender_cannot_confirm_for_the_receiver", lambda: refused(lambda: confirm(U["mgr_a"], H1, 1000), "NOT_RECEIVER"))
    check("accountant_not_named_cannot_confirm", lambda: refused(lambda: confirm(U["acc"], H1, 1000), "NOT_RECEIVER"))
    check("owner_cannot_confirm_for_the_receiver", lambda: refused(lambda: confirm(OWNER, H1, 1000), "NOT_RECEIVER"))
    check("sender_confirm_attempt_left_it_pending", lambda: (get(H1, "status") == "Pending" and not jes_of(H1), get(H1, "status")))
    def refusal_logged():
        # in bench console there is no request: audit_log.defer hands the row to a worker unless in_test; here we flush by hand (as F10 does)
        frappe.flags.in_test = True
        try:
            refused(lambda: confirm(U["acc"], H1, 1000), "NOT_RECEIVER")
            audit_log.flush_deferred()
        finally:
            frappe.flags.in_test = False
        return bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": H1, "event": "handover_refused"}, limit=1))
    check("receiver_confirm_attempt_logged", refusal_logged)
    # ---------------------------------------------------------------- scope
    check("cashier_cannot_read", lambda: as_user(U["cashier"], lambda: refused(lambda: frappe.client.get(DT, H1))))
    check("cashier_list_empty", lambda: as_user(U["cashier"], lambda: (not frappe.get_list(DT, filters={"name": H1}), "")))
    check("other_branch_manager_cannot_read", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(DT, H1))))
    check("other_branch_manager_list_has_none", lambda: as_user(U["mgr_b"], lambda: (not frappe.get_list(DT, filters={"name": H1}), "")))
    check("same_branch_manager_reads_positive_control", lambda: as_user(U["mgr_a2"], lambda: bool(frappe.get_list(DT, filters={"name": H1}))))
    check("receiver_reads_positive_control", lambda: as_user(U["accu"], lambda: frappe.client.get(DT, H1)["name"] == H1))
    check("other_branch_manager_cannot_cancel", lambda: refused(lambda: as_user(U["mgr_b"], lambda: CH.cancel(H1, "TEST attack from the other branch"))))
    check("cashier_cannot_cancel", lambda: refused(lambda: as_user(U["cashier"], lambda: CH.cancel(H1, "TEST attack from the cashier now"))))
    # ---------------------------------------------------------------- confirmation: one entry, branch cash down
    def do_confirm():
        r = confirm(U["accu"], H1, 1000)
        je = frappe.get_doc("Journal Entry", r["journal_entry"])
        lines = {(a.account, round(flt(a.debit), 2), round(flt(a.credit), 2)) for a in je.accounts}
        ok = je.docstatus == 1 and lines == {(TREAS, 1000.0, 0.0), (CASH, 0.0, 1000.0)} and get(H1, "status") == "Confirmed"
        return ok, f"{je.name} {lines} {get(H1, 'status')}"
    check("receiver_confirms_posts_one_entry", do_confirm)
    check("branch_cash_down_only_after_confirmation", lambda: (abs((cash0 - bal(CASH)) - 1000) < 0.01 and abs((bal(TREAS) - treas0) - 1000) < 0.01,
                                                               f"cash {cash0}->{bal(CASH)} treasury {treas0}->{bal(TREAS)}"))
    check("confirmation_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": H1, "event": "handover_confirmed"}, limit=1)))
    check("double_confirm_refused", lambda: raises(lambda: confirm(U["accu"], H1, 1000), "BAD_MOVE"))
    check("double_confirm_posted_nothing_more", lambda: (len(jes_of(H1)) == 1 and abs((cash0 - bal(CASH)) - 1000) < 0.01, str(jes_of(H1))))
    frappe.db.commit()
    # ---------------------------------------------------------------- edit after confirmation, cancel after posting
    check("receiver_cannot_edit_amount", lambda: as_user(U["accu"], lambda: refused(lambda: frappe.client.set_value(DT, H1, "amount", 1))))
    check("administrator_cannot_edit_amount", lambda: refused(lambda: frappe.client.set_value(DT, H1, "amount", 1), "HANDOVER_LOCKED"))
    check("administrator_cannot_edit_counted_amount", lambda: refused(lambda: frappe.client.set_value(DT, H1, "amount_received", 1), "HANDOVER_LOCKED"))
    check("administrator_cannot_edit_status", lambda: refused(lambda: frappe.client.set_value(DT, H1, "status", "Pending"), "HANDOVER_LOCKED"))
    check("administrator_cannot_edit_receiver", lambda: refused(lambda: frappe.client.set_value(DT, H1, "to_user", U["acc"]), "HANDOVER_LOCKED"))
    check("cancel_after_posting_refused", lambda: raises(lambda: as_user(U["acc"], lambda: CH.cancel(H1, "TEST cancel a confirmed handover")), "BAD_MOVE"))
    check("owner_cancel_after_posting_refused", lambda: raises(lambda: as_user(OWNER, lambda: CH.cancel(H1, "TEST owner cancels a confirmed one")), "BAD_MOVE"))
    check("reject_after_posting_refused", lambda: raises(lambda: as_user(U["accu"], lambda: CH.reject(H1, "TEST reject a confirmed handover")), "BAD_MOVE"))
    JE1 = get(H1, "journal_entry")
    check("journal_entry_cancel_refused", lambda: refused(lambda: frappe.get_doc("Journal Entry", JE1).cancel(), "HANDOVER_LEDGER"))
    check("journal_entry_delete_refused", lambda: raises(lambda: frappe.delete_doc("Journal Entry", JE1)))
    check("journal_entry_still_posted", lambda: frappe.db.get_value("Journal Entry", JE1, "docstatus") == 1)
    check("delete_refused", lambda: refused(lambda: frappe.delete_doc(DT, H1), "HANDOVER_LOCKED"))
    check("rename_refused", lambda: raises(lambda: frappe.rename_doc(DT, H1, f"PCH-X{TAG}")))
    frappe.db.rollback()
    check("confirmed_handover_unchanged", lambda: (get(H1, "status") == "Confirmed" and abs(flt(get(H1, "amount")) - 1000) < 0.01, ""))
    # ---------------------------------------------------------------- differences: flagged, logged, the owner alerted
    cash1, treas1 = bal(CASH), bal(TREAS)
    H2 = send(U["mgr_a"], amount=1000, to_user=U["accu"])["name"]
    def short():
        r = confirm(U["accu"], H2, 900, note="TEST one hundred missing")
        ok = get(H2, "status") == "Confirmed with Difference" and abs(flt(get(H2, "difference")) - 100) < 0.01
        ok = ok and abs((cash1 - bal(CASH)) - 900) < 0.01 and abs((bal(TREAS) - treas1) - 900) < 0.01
        return ok, f"{r} cash {cash1}->{bal(CASH)}"
    check("short_count_posts_the_counted_amount_and_flags_the_difference", short)
    check("difference_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": H2, "event": "handover_difference"}, limit=1)))
    check("difference_owner_desk_alert", lambda: bool(frappe.get_all("Notification Log", filters={"for_user": OWNER, "document_name": H2}, limit=1)))
    check("difference_owner_whatsapp_queued_pending", lambda: wa_count(H2) >= 1)
    check("difference_sender_notified", lambda: bool(frappe.get_all("Notification Log", filters={"for_user": U["mgr_a"], "document_name": H2}, limit=1)))
    H3 = send(U["mgr_a"], amount=500, to_user=U["accu"])["name"]
    check("over_count_flagged", lambda: (lambda r: (get(H3, "status") == "Confirmed with Difference" and abs(flt(get(H3, "difference")) + 20) < 0.01, str(r)))(
        confirm(U["accu"], H3, 520)))
    # ---------------------------------------------------------------- reject and cancel post nothing
    cash2 = bal(CASH)
    H4 = send(U["mgr_a"], amount=300, to_user=U["accu"])["name"]
    check("reject_needs_a_reason", lambda: raises(lambda: as_user(U["accu"], lambda: CH.reject(H4, "no")), "REASON_REQUIRED"))
    check("sender_cannot_reject_for_the_receiver", lambda: refused(lambda: as_user(U["mgr_a"], lambda: CH.reject(H4, "TEST sender rejects for him")), "NOT_RECEIVER"))
    check("receiver_rejects", lambda: (lambda r: (get(H4, "status") == "Rejected" and not jes_of(H4) and abs(bal(CASH) - cash2) < 0.01, str(r)))(
        as_user(U["accu"], lambda: CH.reject(H4, "TEST the envelope never arrived"))))
    check("reject_owner_whatsapp_queued_pending", lambda: wa_count(H4) >= 1)
    check("confirm_after_reject_refused", lambda: raises(lambda: confirm(U["accu"], H4, 300), "BAD_MOVE"))
    H5 = send(U["mgr_a"], amount=200, to_user=U["accu"])["name"]
    check("cancel_needs_a_reason", lambda: raises(lambda: as_user(U["mgr_a"], lambda: CH.cancel(H5, "x")), "REASON_REQUIRED"))
    check("sender_cancels_own_pending", lambda: (lambda r: (get(H5, "status") == "Cancelled" and not jes_of(H5) and abs(bal(CASH) - cash2) < 0.01, str(r)))(
        as_user(U["mgr_a"], lambda: CH.cancel(H5, "TEST typed the wrong amount"))))
    check("confirm_after_cancel_refused", lambda: raises(lambda: confirm(U["accu"], H5, 200), "BAD_MOVE"))
    frappe.db.commit()
    # ---------------------------------------------------------------- bank deposit and courier
    H6 = send(U["mgr_a"], amount=750, to_kind="Bank Deposit", to_user=U["acc"], to_account=BANK)["name"]
    check("bank_deposit_needs_the_slip_number", lambda: raises(lambda: confirm(U["acc"], H6, 750), "BAD_PAYLOAD"))
    def deposit():
        b0 = bal(BANK)
        r = confirm(U["acc"], H6, 750, bank_ref=f"SLIP{TAG}")
        return (get(H6, "status") == "Confirmed" and abs(bal(BANK) - b0 - 750) < 0.01 and get(H6, "bank_ref") == f"SLIP{TAG}"), str(r)
    check("bank_deposit_confirmed_into_the_bank", deposit)
    check("courier_without_grant_refused", lambda: refused(lambda: send(U["mgr_a"], amount=50, to_kind="Courier", to_user=U["courier"]), "BAD_RECEIVER"))
    rules = []
    try:
        rules.append(owner_rule(OWNER, U["courier"], "HO-RECEIVE", "Grant"))
        frappe.db.commit()
        H7 = send(U["mgr_a"], amount=60, to_kind="Courier", to_user=U["courier"])["name"]
        def courier():
            t0 = bal(TRANS)
            confirm(U["courier"], H7, 60)
            return get(H7, "status") == "Confirmed" and abs(bal(TRANS) - t0 - 60) < 0.01, f"{t0}->{bal(TRANS)}"
        check("courier_granted_by_the_owner_confirms_into_transit", courier)
        check("courier_reads_only_his_handover", lambda: as_user(U["courier"], lambda: (set(frappe.get_list(DT, pluck="name")) == {H7},
                                                                                        str(frappe.get_list(DT, pluck="name")))))
        # ---------------------------------------------------------------- D-097 rules: Block / Ask
        rules.append(owner_rule(OWNER, U["mgr_a2"], "HO-SEND", "Block"))
        frappe.db.commit()
        check("rule_block_send_refused", lambda: refused(lambda: send(U["mgr_a2"], to_user=U["accu"]), "NOT_ALLOWED"))
        check("rule_block_send_other_manager_positive_control", lambda: get(send(U["mgr_a"], amount=11, to_user=U["accu"])["name"], "status") == "Pending")
        as_user(OWNER, lambda n=rules.pop(): frappe.delete_doc("PARIS Permission Rule", n))
        rules.append(owner_rule(OWNER, U["mgr_a2"], "HO-SEND", "Ask"))
        frappe.db.commit()
        frappe.flags.in_test = True
        try:
            check("rule_ask_send_refused_and_asks_owner", lambda: refused(lambda: send(U["mgr_a2"], to_user=U["accu"]), "ASK_OWNER"))
        finally:
            frappe.flags.in_test = False
        H8 = send(U["mgr_a"], amount=80, to_user=U["accu"])["name"]
        rules.append(owner_rule(OWNER, U["accu"], "HO-RECEIVE", "Block"))
        frappe.db.commit()
        check("rule_block_receive_refused_at_confirmation", lambda: refused(lambda: confirm(U["accu"], H8, 80), "NOT_ALLOWED"))
        check("rule_block_receive_left_it_pending", lambda: (get(H8, "status") == "Pending" and not jes_of(H8), get(H8, "status")))
        check("rule_block_receive_cannot_be_named_again", lambda: refused(lambda: send(U["mgr_a"], to_user=U["accu"]), "BAD_RECEIVER"))
        check("rule_nobody_sets_his_own_rule", lambda: raises(lambda: owner_rule(U["accu"], U["accu"], "HO-RECEIVE", "Grant")))
        check("rule_accountant_cannot_write_a_rule", lambda: refused(lambda: owner_rule(U["acc"], U["mgr_a2"], "HO-SEND", "Grant")))
        as_user(U["mgr_a"], lambda: CH.cancel(H8, "TEST cleanup of the blocked receiver case"))
    finally:
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()
    # ---------------------------------------------------------------- the daily list of unconfirmed handovers and the morning alert
    H9 = send(U["mgr_a"], amount=90, to_user=U["accu"])["name"]
    H10 = send(U["mgr_b"], branch=wb, amount=95, to_user=U["accu"])["name"]
    frappe.db.set_value(DT, H9, "sent_on", now_datetime() - datetime.timedelta(hours=30), update_modified=False)
    frappe.db.commit()
    def acc_list():
        rows = {r["name"]: r for r in as_user(U["acc"], lambda: CH.pending_list())["rows"]}
        return (H9 in rows and H10 in rows and rows[H9]["age_hours"] >= 29.9 and H1 not in rows), str({k: rows[k]["age_hours"] for k in rows if k in (H9, H10)})
    check("pending_list_accountant_sees_all_with_age", acc_list)
    def mgr_list():
        names = {r["name"] for r in as_user(U["mgr_a"], lambda: CH.pending_list())["rows"]}
        return H9 in names and H10 not in names, str(sorted(names))
    check("pending_list_manager_own_branch_only", mgr_list)
    check("pending_list_cashier_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: CH.pending_list())))
    def my_list():
        m = as_user(U["accu"], lambda: CH.my_list())
        return H9 in {r["name"] for r in m["to_confirm"]} and H1 not in {r["name"] for r in m["to_confirm"]}, str(len(m["to_confirm"]))
    check("my_list_shows_what_waits_for_me", my_list)
    def alerts():
        before = wa_count("تسليم")
        r = CH.run_alerts()
        frappe.db.commit()
        again = CH.run_alerts()
        return (r["handovers"] >= 1 and get(H9, "alerted_on") is not None and wa_count("تسليم") == before + 1 and again["handovers"] == 0
                and get(H10, "alerted_on") is None), f"{r} then {again}"
    check("morning_alert_once_a_day_late_ones_only", alerts)
    check("morning_alert_receiver_notified", lambda: len(frappe.get_all("Notification Log", filters={"for_user": U["accu"], "document_name": H9}, pluck="name")) >= 2)
    # ---------------------------------------------------------------- DocShare, Version rows, attachments
    check("share_refused", lambda: refused(lambda: frappe.share.add(DT, H1, U["mgr_b"], read=1), "HANDOVER_NO_SHARE"))
    check("no_version_rows_kept", lambda: (not frappe.get_all("Version", filters={"ref_doctype": DT, "docname": ["in", [H1, H2]]}, limit=1), ""))
    v = frappe.get_doc({"doctype": "Version", "ref_doctype": DT, "docname": H1, "data": "{}"}).insert(ignore_permissions=True).name
    vc = frappe.get_doc({"doctype": "Version", "ref_doctype": "Customer", "docname": cust_of(), "data": "{}"}).insert(ignore_permissions=True).name
    frappe.db.commit()
    check("version_list_hidden_from_system_manager", lambda: as_user(U["sysmgr"], lambda: (not frappe.get_list("Version", filters={"ref_doctype": DT}), "")))
    check("version_get_refused_to_system_manager", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get("Version", v))))
    check("version_of_another_doctype_listed_positive_control", lambda: as_user(U["sysmgr"], lambda: bool(frappe.get_list("Version", filters={"name": vc}))))
    check("version_share_refused", lambda: refused(lambda: frappe.share.add("Version", v, U["sysmgr"], read=1), "HANDOVER_NO_SHARE"))
    def attach():
        frappe.get_doc({"doctype": "File", "file_name": f"f25-{TAG}.txt", "attached_to_doctype": DT, "attached_to_name": H1, "content": "TEST",
                        "is_private": 1}).insert(ignore_permissions=True)
    check("attachment_refused", lambda: refused(attach, "HANDOVER_NO_FILE"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- the owner's settings
    def sys_changes():
        s = frappe.get_single("PARIS Settings")
        s.handover_treasury_account = BANK
        s.limit_change_reason = f"TEST F25 run {TAG} attack on the treasury account {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("non_owner_system_manager_cannot_change_handover_settings", lambda: as_user(U["sysmgr"], lambda: refused(sys_changes, "OWNER_ONLY")))
    check("accountant_cannot_change_handover_settings", lambda: as_user(U["acc"], lambda: refused(sys_changes, "OWNER_ONLY")))
    def owner_bad_hours():
        s = frappe.get_single("PARIS Settings")
        s.handover_late_hours = 999
        s.limit_change_reason = f"TEST F25 run {TAG} out of range {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("owner_late_hours_out_of_range_refused", lambda: as_user(OWNER, lambda: raises(owner_bad_hours, "BAD_PAYLOAD")))
    def owner_bad_account():
        s = frappe.get_single("PARIS Settings")
        s.handover_treasury_account = CASH
        s.limit_change_reason = f"TEST F25 run {TAG} branch cash as treasury {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("owner_cannot_set_a_branch_cash_account_as_treasury", lambda: as_user(OWNER, lambda: raises(owner_bad_account, "BAD_PAYLOAD")))
    def owner_changes():
        s = frappe.get_single("PARIS Settings")
        s.handover_late_hours = 36
        s.limit_change_reason = f"TEST F25 run {TAG} owner sets the late hours {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
        return int(frappe.db.get_single_value("PARIS Settings", "handover_late_hours") or 0) == 36
    check("owner_changes_late_hours_with_a_reason", lambda: as_user(OWNER, owner_changes))
    frappe.db.rollback()
    # ---------------------------------------------------------------- D-036: a non-owner System Manager / Administrator once an owner is designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_list_empty", lambda: as_user(U["sysmgr"], lambda: (not frappe.get_list(DT, filters={"name": H1}), "")))
        check("d036_system_manager_get_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get(DT, H1))))
        check("d036_system_manager_pending_list_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: CH.pending_list(), "COMPANY_FIGURES")))
        check("d036_administrator_route_refused", lambda: refused(lambda: CH.refuse_request("Administrator", f"/api/resource/{DT}/{H1}", {}), "COMPANY_FIGURES"))
        check("d036_administrator_method_refused", lambda: refused(lambda: CH.refuse_request("Administrator", "/api/method/paris_erp.cash_handover.pending_list",
                                                                                             {"cmd": "paris_erp.cash_handover.pending_list"}), "COMPANY_FIGURES"))
        check("d036_administrator_version_route_refused", lambda: refused(lambda: CH.refuse_request("Administrator", f"/api/resource/Version/{v}", {})))
        check("d036_administrator_pending_list_refused", lambda: refused(lambda: CH.pending_list(), "COMPANY_FIGURES"))
        check("d036_administrator_not_a_receiver", lambda: refused(lambda: send(U["mgr_a"], to_user="Administrator"), "BAD_RECEIVER"))
        check("d036_owner_route_positive_control", lambda: (CH.refuse_request(OW.owner_account(), f"/api/resource/{DT}/{H1}", {}) is None, ""))
        check("d036_owner_reads_the_pending_list_positive_control", lambda: as_user(OW.owner_account(), lambda: isinstance(CH.pending_list()["rows"], list)))
        check("d036_owner_reads_version_positive_control", lambda: as_user(OW.owner_account(), lambda: bool(frappe.get_list("Version", filters={"name": v}))))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


def cust_of():
    return frappe.get_all("Customer", filters={"customer_name": f"TEST F25 C {TAG}"}, pluck="name")[0]


TODAY = None
WA = None
try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f25_runtime", "exec"), {"__name__": "__paris_f25__"})

print("INFO paris_f25 end of script", flush=True)
