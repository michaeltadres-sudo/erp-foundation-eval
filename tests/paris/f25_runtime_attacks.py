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
        _x25(U, CH, audit_log, OW, OWNER, wb, CASH, TREAS)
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


# ==================================================================================================================================== X25
# X25 (owner decision D-121, fix for RF25 Q1): a confirmed difference is BOOKED. Shortage: Journal Entry debit the employee receivable account
# (party type Employee = the sender) credit the branch cash, linked to the handover, read by F16 as an amount to deduct; excess: branch cash debit,
# cash-over credit; the owner alone (step-up, a reason, logged) waives a shortage to a cash-shortage expense, never twice; a difference that could
# not be booked stays 'Not Booked' and F17 month close lists it. The accounts are TEST accounts made here and set in the owner's settings for this
# run only (restored after): no real chart of accounts is assumed. "Branch cash equals counted cash": the branch cash in the books equals the cash
# physically left in the branch (what it had, less what the sender took out), and the receiving account equals what the receiver counted.
X25_SETTINGS = ("handover_shortage_account", "handover_cash_over_account", "handover_shortage_expense_account")


def party_bal(account, employee):
    return flt(frappe.db.sql("select coalesce(sum(debit), 0) - coalesce(sum(credit), 0) from `tabGL Entry` where account = %s and party_type = 'Employee' "
                             "and party = %s and is_cancelled = 0", (account, employee))[0][0])


def gl_balanced(*vouchers):
    out = []
    for v in vouchers:
        d, c, n = frappe.db.sql("select coalesce(sum(debit), 0), coalesce(sum(credit), 0), count(*) from `tabGL Entry` where voucher_type = 'Journal Entry' "
                                "and voucher_no = %s and is_cancelled = 0", v)[0]
        out.append(bool(v) and n >= 2 and abs(flt(d) - flt(c)) < 0.005)
    return all(out) and bool(out)


def company_books_balanced():
    d, c = frappe.db.sql("select coalesce(sum(debit), 0), coalesce(sum(credit), 0) from `tabGL Entry` where company = %s and is_cancelled = 0", COMPANY)[0]
    return abs(flt(d) - flt(c)) < 0.01, f"{flt(d):.2f} / {flt(c):.2f}"


def je_lines(je):
    doc = frappe.get_doc("Journal Entry", je)
    return doc.docstatus, doc.company, {(a.account, round(flt(a.debit), 2), round(flt(a.credit), 2), a.party_type or None, a.party or None) for a in doc.accounts}


def make_employee(key, user=None, email=None):
    """D-032 (found in run 49717929954): ERPNext gives the Employee role to a user linked by the User field, which the allow-list of a sales
    screen refuses; staff on a POS Profile are linked by the employee's company email instead (user= only for staff off the sales screens)."""
    gender = frappe.get_all("Gender", pluck="name", limit=1)
    e = frappe.get_doc({"doctype": "Employee", "first_name": f"TEST X25 {key} {TAG}", "gender": gender[0] if gender else "Male", "date_of_birth": "1990-01-01",
                        "date_of_joining": "2020-01-01", "company": COMPANY, "status": "Active", "user_id": user, "company_email": email})
    e.insert(ignore_permissions=True)
    return e.name


def x25_accounts():
    def group(root, prefer=None):
        if prefer:
            p = frappe.db.get_value("Account", prefer, "parent_account")
            if p:
                return p
        return frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": root}, pluck="name", order_by="lft desc", limit=1)[0]
    kind = frappe.db.get_value("Party Type", "Employee", "account_type") or "Receivable"
    _info(f"x25 party type Employee exists={bool(frappe.db.exists('Party Type', 'Employee'))} account_type={kind}")
    root = "Asset" if kind == "Receivable" else "Liability"
    default = "default_receivable_account" if kind == "Receivable" else "default_payable_account"
    short = make_account("Staff Cash Shortages", group(root, frappe.get_cached_value("Company", COMPANY, default)), kind)
    over = make_account("Cash Over", group("Income"), "")
    exp = make_account("Cash Shortage Expense", group("Expense"), "")
    return short, over, exp


def _x25(U, CH, audit_log, OW, OWNER, wb, CASH, TREAS):
    had = {}
    try:
        had = {f: frappe.db.get_single_value("PARIS Settings", f) for f in X25_SETTINGS}       # inside: a missing field fails this block only
        SHORT, OVER, EXP = x25_accounts()
        frappe.db.commit()
        check("x25_d032_employee_user_link_refused_for_a_sales_screen_user", lambda: refused(lambda: make_employee("mgr_a_user", user=U["mgr_a"]), "CASHIER_ROLES"))
        frappe.db.rollback()
        EMP_A = make_employee("mgr_a", email=U["mgr_a"])
        for f, v in zip(X25_SETTINGS, (SHORT, OVER, EXP)):
            frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)      # the owner's setup, for this run (restored below)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info(f"x25 accounts shortage={SHORT} over={OVER} expense={EXP} employee={EMP_A}")
        _x25_main(U, CH, audit_log, OW, OWNER, wb, CASH, TREAS, SHORT, OVER, EXP, EMP_A)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("x25_block_completed", False, _err(e))
    finally:
        for f, v in had.items():
            frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


def _x25_main(U, CH, audit_log, OW, OWNER, wb, CASH, TREAS, SHORT, OVER, EXP, EMP_A):
    def flush_logs():
        frappe.flags.in_test = True
        try:
            audit_log.flush_deferred()
        finally:
            frappe.flags.in_test = False

    def logged(name, event):
        return bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": name, "event": event}, limit=1))

    def waive(user, name, reason=None):
        return as_user(user, lambda: CH.waive_difference(name, reason or f"TEST X25 {TAG} the owner forgives this shortage"))

    # ---------------------------------------------------------------- shortage: booked to the sender as employee
    cash0, treas0, emp0 = bal(CASH), bal(TREAS), party_bal(SHORT, EMP_A)
    physical = cash0                                     # the books equal the drawer before (the run's fake cash)
    HS = send(U["mgr_a"], amount=1000, to_user=U["accu"], note=f"TEST X25 {TAG} shortage")["name"]
    physical -= 1000                                     # the sender took 1000 out of the branch
    rs = confirm(U["accu"], HS, 900, note="TEST X25 one hundred missing")
    frappe.db.commit()                                   # the refusal checks below roll back; the confirmed handover must stay
    check("x25_shortage_confirm_answer_says_booked", lambda: (rs.get("difference_status") == "Booked to Employee", str(rs)))
    check("x25_shortage_booked_to_the_sender_as_employee", lambda: (get(HS, "difference_status") == "Booked to Employee" and get(HS, "difference_employee") == EMP_A
                                                                    and bool(get(HS, "difference_entry")), f"{get(HS, 'difference_status')} {get(HS, 'difference_employee')}"))
    DS = get(HS, "difference_entry")
    check("x25_shortage_entry_debits_employee_receivable_credits_branch_cash",
          lambda: (lambda r: (r[0] == 1 and r[1] == COMPANY and r[2] == {(SHORT, 100.0, 0.0, "Employee", EMP_A), (CASH, 0.0, 100.0, None, None)}, str(r)))(je_lines(DS)))
    check("x25_shortage_entry_linked_to_the_handover", lambda: (HS in (frappe.db.get_value("Journal Entry", DS, "user_remark") or "")
                                                                 and DS != get(HS, "journal_entry"), DS))
    check("x25_gl_balanced_after_shortage", lambda: gl_balanced(get(HS, "journal_entry"), DS))
    check("x25_company_books_balanced_after_shortage", company_books_balanced)
    check("x25_branch_cash_equals_counted_cash_after_shortage", lambda: (abs(bal(CASH) - physical) < 0.01, f"book {bal(CASH)} physical {physical}"))
    check("x25_receiving_account_equals_counted_cash_after_shortage", lambda: (abs((bal(TREAS) - treas0) - 900) < 0.01, f"{treas0}->{bal(TREAS)}"))
    check("x25_employee_owes_the_shortage", lambda: (abs(party_bal(SHORT, EMP_A) - emp0 - 100) < 0.01, f"{emp0}->{party_bal(SHORT, EMP_A)}"))
    check("x25_shortage_booking_logged", lambda: logged(HS, "handover_difference_booked"))
    check("x25_shortage_owner_still_alerted", lambda: wa_count(HS) >= 1)
    # ---------------------------------------------------------------- F16 reads it as an amount to deduct
    def f16(user):
        return {r["employee"]: r for r in as_user(user, lambda: CH.payroll_deductions())["rows"]}
    check("x25_f16_sees_the_deduction", lambda: (lambda rows: (EMP_A in rows and rows[EMP_A]["to_deduct"] >= 100 - 0.001 and HS in rows[EMP_A]["handovers"],
                                                               str(rows.get(EMP_A))))(f16(U["acc"])))
    check("x25_f16_deduction_for_one_employee", lambda: (lambda r: (len(r) == 1 and r[0]["employee"] == EMP_A, str(r)))(
        as_user(U["acc"], lambda: CH.payroll_deductions(employee=EMP_A))["rows"]))
    check("x25_f16_deduction_same_branch_manager_positive_control", lambda: EMP_A in f16(U["mgr_a2"]))
    check("x25_f16_deduction_hidden_from_other_branch_manager", lambda: (EMP_A not in f16(U["mgr_b"]), str(list(f16(U["mgr_b"])))))
    check("x25_f16_deduction_other_branch_refused_to_manager", lambda: refused(lambda: as_user(U["mgr_b"], lambda: CH.payroll_deductions(branch=WA)),
                                                                               "NOT_YOUR_BRANCH"))
    check("x25_f16_deduction_cashier_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: CH.payroll_deductions())))
    # ---------------------------------------------------------------- the booking is as final as the handover
    check("x25_shortage_entry_cancel_refused", lambda: refused(lambda: frappe.get_doc("Journal Entry", DS).cancel(), "HANDOVER_LEDGER"))
    check("x25_shortage_entry_delete_refused", lambda: raises(lambda: frappe.delete_doc("Journal Entry", DS)))
    frappe.db.rollback()
    check("x25_shortage_entry_still_posted", lambda: frappe.db.get_value("Journal Entry", DS, "docstatus") == 1)
    for f, v in (("difference_status", "Waived"), ("difference_employee", None), ("difference_entry", None)):
        check(f"x25_administrator_cannot_edit_{f}", lambda f=f, v=v: refused(lambda: frappe.client.set_value(DT, HS, f, v), "HANDOVER_LOCKED"))
    frappe.db.rollback()
    check("x25_book_again_refused", lambda: raises(lambda: as_user(U["acc"], lambda: CH.book_difference(HS)), "ALREADY_BOOKED"))
    frappe.db.commit()
    # ---------------------------------------------------------------- excess: cash-over account
    cash1, treas1, over1 = bal(CASH), bal(TREAS), bal(OVER)
    HX = send(U["mgr_a"], amount=500, to_user=U["accu"], note=f"TEST X25 {TAG} excess")["name"]
    rx = confirm(U["accu"], HX, 520)
    frappe.db.commit()
    check("x25_excess_booked_to_cash_over", lambda: (get(HX, "difference_status") == "Booked to Cash Over" and not get(HX, "difference_employee"), str(rx)))
    DX = get(HX, "difference_entry")
    check("x25_excess_entry_debits_branch_cash_credits_cash_over",
          lambda: (lambda r: (r[0] == 1 and r[2] == {(CASH, 20.0, 0.0, None, None), (OVER, 0.0, 20.0, None, None)}, str(r)))(je_lines(DX)))
    check("x25_gl_balanced_after_excess", lambda: gl_balanced(get(HX, "journal_entry"), DX))
    check("x25_company_books_balanced_after_excess", company_books_balanced)
    check("x25_branch_cash_down_by_what_was_sent_after_excess", lambda: (abs((cash1 - bal(CASH)) - 500) < 0.01, f"{cash1}->{bal(CASH)}"))
    check("x25_receiving_account_equals_counted_cash_after_excess", lambda: (abs((bal(TREAS) - treas1) - 520) < 0.01, f"{treas1}->{bal(TREAS)}"))
    check("x25_cash_over_credited", lambda: (abs((bal(OVER) - over1) + 20) < 0.01, f"{over1}->{bal(OVER)}"))
    check("x25_excess_not_a_deduction", lambda: (lambda rows: (HX not in (rows.get(EMP_A) or {}).get("handovers", []), ""))(f16(U["acc"])))
    check("x25_owner_cannot_waive_an_excess", lambda: raises(lambda: waive(OWNER, HX), "NOT_A_SHORTAGE"))
    check("x25_excess_entry_cancel_refused", lambda: refused(lambda: frappe.get_doc("Journal Entry", DX).cancel(), "HANDOVER_LEDGER"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- the waiver: the owner only
    check("x25_sender_cannot_waive", lambda: refused(lambda: waive(U["mgr_a"], HS), "OWNER_STEPUP"))
    check("x25_receiver_cannot_waive", lambda: refused(lambda: waive(U["accu"], HS), "OWNER_STEPUP"))
    check("x25_accounts_manager_cannot_waive", lambda: refused(lambda: waive(U["acc"], HS), "OWNER_STEPUP"))
    check("x25_same_branch_manager_cannot_waive", lambda: refused(lambda: waive(U["mgr_a2"], HS), "OWNER_STEPUP"))
    check("x25_cashier_cannot_waive", lambda: refused(lambda: waive(U["cashier"], HS)))
    def refusal_logged():
        frappe.flags.in_test = True
        try:
            refused(lambda: waive(U["mgr_a"], HS), "OWNER_STEPUP")
            audit_log.flush_deferred()
        finally:
            frappe.flags.in_test = False
        return bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": HS, "event": "handover_refused"}, limit=1))
    check("x25_waive_attempt_by_the_sender_logged", refusal_logged)
    frappe.db.rollback()
    check("x25_refused_waivers_left_it_booked", lambda: (get(HS, "difference_status") == "Booked to Employee" and not get(HS, "waive_entry"), get(HS, "difference_status")))
    check("x25_owner_waive_needs_a_reason", lambda: raises(lambda: waive(OWNER, HS, "no"), "REASON_REQUIRED"))
    frappe.db.rollback()
    cash2, exp2, emp2 = bal(CASH), bal(EXP), party_bal(SHORT, EMP_A)
    rw = waive(OWNER, HS)
    frappe.db.commit()
    check("x25_owner_waives_the_shortage_positive_control", lambda: (get(HS, "difference_status") == "Waived" and bool(get(HS, "waive_entry"))
                                                                     and get(HS, "waived_by") == OWNER and len(get(HS, "waive_reason") or "") >= 10, str(rw)))
    WS = get(HS, "waive_entry")
    check("x25_waive_entry_moves_the_shortage_from_the_employee_to_the_expense",
          lambda: (lambda r: (r[0] == 1 and r[2] == {(EXP, 100.0, 0.0, None, None), (SHORT, 0.0, 100.0, "Employee", EMP_A)}, str(r)))(je_lines(WS)))
    check("x25_gl_balanced_after_waive", lambda: gl_balanced(get(HS, "journal_entry"), DS, WS))
    check("x25_company_books_balanced_after_waive", company_books_balanced)
    check("x25_employee_no_longer_owes_after_waive", lambda: (abs(party_bal(SHORT, EMP_A) - (emp2 - 100)) < 0.01, f"{emp2}->{party_bal(SHORT, EMP_A)}"))
    check("x25_expense_carries_the_waived_shortage", lambda: (abs(bal(EXP) - exp2 - 100) < 0.01, f"{exp2}->{bal(EXP)}"))
    check("x25_branch_cash_equals_counted_cash_after_waive", lambda: (abs(bal(CASH) - cash2) < 0.01 and abs(bal(CASH) - (physical - 500)) < 0.01,
                                                                      f"book {bal(CASH)} physical {physical - 500}"))
    check("x25_waive_logged", lambda: logged(HS, "handover_difference_waived"))
    check("x25_waive_sender_notified", lambda: len(frappe.get_all("Notification Log", filters={"for_user": U["mgr_a"], "document_name": HS}, pluck="name")) >= 2)
    check("x25_f16_no_longer_sees_the_waived_shortage", lambda: (lambda rows: (HS not in (rows.get(EMP_A) or {}).get("handovers", []), str(rows.get(EMP_A))))(f16(U["acc"])))
    check("x25_double_waive_refused", lambda: raises(lambda: waive(OWNER, HS), "ALREADY_WAIVED"))
    frappe.db.rollback()
    check("x25_double_waive_posted_nothing_more", lambda: (get(HS, "waive_entry") == WS and abs(bal(EXP) - exp2 - 100) < 0.01, ""))
    check("x25_waive_entry_cancel_refused", lambda: refused(lambda: frappe.get_doc("Journal Entry", WS).cancel(), "HANDOVER_LEDGER"))
    frappe.db.rollback()
    # ---------------------------------------------------------------- not booked: no employee record of the sender -> F17 lists it
    cash3 = bal(CASH)
    HN = send(U["mgr_a2"], amount=300, to_user=U["accu"], note=f"TEST X25 {TAG} unbooked")["name"]
    rn = confirm(U["accu"], HN, 250)
    frappe.db.commit()
    check("x25_no_employee_record_left_not_booked", lambda: (get(HN, "difference_status") == "Not Booked" and not get(HN, "difference_entry")
                                                              and "no_employee" in (get(HN, "difference_note") or ""), f"{rn} {get(HN, 'difference_note')}"))
    check("x25_not_booked_still_confirmed_counted_amount_posted", lambda: (get(HN, "status") == "Confirmed with Difference" and abs((cash3 - bal(CASH)) - 250) < 0.01, ""))
    check("x25_not_booked_logged", lambda: logged(HN, "handover_difference_not_booked"))
    def f17(user, **kw):
        return {r["name"]: r for r in as_user(user, lambda: CH.unbooked_differences(**kw))["rows"]}
    check("x25_f17_lists_the_difference_not_booked", lambda: (lambda rows: (HN in rows and abs(flt(rows[HN]["difference"]) - 50) < 0.01
                                                                            and HS not in rows and HX not in rows, str(sorted(rows))))(f17(U["acc"], company=COMPANY)))
    check("x25_f17_month_bounds", lambda: (HN in f17(U["acc"], start=str(TODAY), end=str(TODAY)) and HN not in f17(U["acc"], start=str(add_days(TODAY, -40)),
                                                                                                                  end=str(add_days(TODAY, -35))), ""))
    check("x25_f17_same_branch_manager_positive_control", lambda: HN in f17(U["mgr_a"]))
    check("x25_f17_hidden_from_other_branch_manager", lambda: HN not in f17(U["mgr_b"]))
    check("x25_f17_other_branch_refused_to_manager", lambda: refused(lambda: as_user(U["mgr_b"], lambda: CH.unbooked_differences(branch=WA)), "NOT_YOUR_BRANCH"))
    check("x25_f17_cashier_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: CH.unbooked_differences())))
    # booking it later, once the employee record exists (HO-BOOK: an accountant by default, his branches)
    check("x25_book_without_employee_still_not_booked", lambda: raises(lambda: as_user(U["acc"], lambda: CH.book_difference(HN)), "NOT_BOOKED"))
    frappe.db.rollback()
    EMP_A2 = make_employee("mgr_a2", email=U["mgr_a2"])
    frappe.db.commit()
    check("x25_other_branch_manager_cannot_book", lambda: refused(lambda: as_user(U["mgr_b"], lambda: CH.book_difference(HN))))
    check("x25_cashier_cannot_book", lambda: refused(lambda: as_user(U["cashier"], lambda: CH.book_difference(HN))))
    check("x25_sender_cannot_book_his_own_shortage", lambda: refused(lambda: as_user(U["mgr_a2"], lambda: CH.book_difference(HN))))
    frappe.db.rollback()
    rb = as_user(U["acc"], lambda: CH.book_difference(HN))
    frappe.db.commit()
    DN = get(HN, "difference_entry")
    check("x25_accountant_books_it_later_positive_control", lambda: (get(HN, "difference_status") == "Booked to Employee" and get(HN, "difference_employee") == EMP_A2
                                                                     and bool(DN), str(rb)))
    check("x25_later_booking_entry_lines", lambda: (lambda r: (r[2] == {(SHORT, 50.0, 0.0, "Employee", EMP_A2), (CASH, 0.0, 50.0, None, None)}, str(r)))(je_lines(DN)))
    check("x25_branch_cash_equals_counted_cash_after_later_booking", lambda: (abs((cash3 - bal(CASH)) - 300) < 0.01, f"{cash3}->{bal(CASH)}"))
    check("x25_f17_no_longer_lists_it", lambda: HN not in f17(U["acc"]))
    check("x25_f16_sees_the_later_booking", lambda: EMP_A2 in f16(U["acc"]))
    # a sender off the sales screens, linked by the employee's User field (an accountant)
    EMP_ACC = make_employee("acc", user=U["acc"])
    frappe.db.commit()
    HU = send(U["acc"], amount=100, to_user=U["accu"], note=f"TEST X25 {TAG} accountant sender")["name"]
    confirm(U["accu"], HU, 90)
    frappe.db.commit()
    check("x25_accountant_sender_linked_by_user_booked", lambda: (get(HU, "difference_status") == "Booked to Employee" and get(HU, "difference_employee") == EMP_ACC,
                                                                 f"{get(HU, 'difference_status')} {get(HU, 'difference_note')}"))
    # two employee records for one sender: never charged to a guessed person
    make_employee("mgr_b one", email=U["mgr_b"])
    make_employee("mgr_b two", email=U["mgr_b"])
    frappe.db.commit()
    # an unbooked shortage the owner waives straight from the branch cash
    HN2 = send(U["mgr_b"], branch=wb, amount=200, to_user=U["accu"], note=f"TEST X25 {TAG} unbooked 2")["name"]
    confirm(U["accu"], HN2, 150)
    frappe.db.commit()
    CASHB = get(HN2, "from_account")
    cash_b = bal(CASHB)
    check("x25_two_employee_records_left_not_booked", lambda: (get(HN2, "difference_status") == "Not Booked" and "no_employee" in (get(HN2, "difference_note") or ""),
                                                               get(HN2, "difference_note")))
    check("x25_second_unbooked_listed", lambda: get(HN2, "difference_status") == "Not Booked" and HN2 in f17(U["acc"]))
    exp3 = bal(EXP)
    waive(OWNER, HN2, f"TEST X25 {TAG} the owner books it as an expense")
    frappe.db.commit()
    W2 = get(HN2, "waive_entry")
    check("x25_waive_of_an_unbooked_shortage_comes_from_the_branch_cash",
          lambda: (lambda r: (get(HN2, "difference_status") == "Waived" and r[2] == {(EXP, 50.0, 0.0, None, None), (CASHB, 0.0, 50.0, None, None)}, str(r)))(je_lines(W2)))
    check("x25_gl_balanced_after_unbooked_waive", lambda: gl_balanced(get(HN2, "journal_entry"), W2))
    check("x25_branch_cash_down_by_what_was_sent_after_unbooked_waive", lambda: (abs((cash_b - bal(CASHB)) - 50) < 0.01 and abs(bal(EXP) - exp3 - 50) < 0.01,
                                                                                 f"{cash_b}->{bal(CASHB)}"))
    check("x25_f17_no_longer_lists_the_waived_one", lambda: HN2 not in f17(U["acc"]))
    # ---------------------------------------------------------------- an owner designated: D-036, his own session, his step-up
    from paris_erp import access_control as AC
    had_owner = OW.owner_account()
    st0, am0 = AC._stepup_needed, audit_log.auth_method
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        OWN = OW.owner_account()
        _info(f"x25 access mode={AC.mode()}")
        HD = send(U["mgr_a"], amount=400, to_user=U["accu"], note=f"TEST X25 {TAG} step-up")["name"]
        confirm(U["accu"], HD, 380)
        frappe.db.commit()
        check("x25_d036_administrator_cannot_waive", lambda: refused(lambda: CH.waive_difference(HD, f"TEST X25 {TAG} Administrator waives"), "COMPANY_FIGURES"))
        check("x25_d036_system_manager_cannot_waive", lambda: refused(lambda: waive(U["sysmgr"], HD), "COMPANY_FIGURES"))
        check("x25_d036_system_manager_f16_list_refused", lambda: refused(lambda: as_user(U["sysmgr"], lambda: CH.payroll_deductions()), "COMPANY_FIGURES"))
        check("x25_d036_system_manager_f17_list_refused", lambda: refused(lambda: as_user(U["sysmgr"], lambda: CH.unbooked_differences()), "COMPANY_FIGURES"))
        check("x25_d036_administrator_waive_route_refused", lambda: refused(lambda: CH.refuse_request("Administrator", "/api/method/paris_erp.cash_handover.waive_difference",
                                                                                                         {"cmd": "paris_erp.cash_handover.waive_difference"}), "COMPANY_FIGURES"))
        AC._stepup_needed = lambda: True
        check("x25_owner_waive_needs_stepup", lambda: refused(lambda: waive(OWN, HD), "STEP_UP_REQUIRED"))
        frappe.db.rollback()
        AC._stepup_needed = lambda: False
        audit_log.auth_method = lambda: "token"
        check("x25_owner_waive_with_api_key_refused", lambda: refused(lambda: waive(OWN, HD), "OWNER_ONLY"))
        frappe.db.rollback()
        audit_log.auth_method = am0
        check("x25_still_booked_after_refusals", lambda: (get(HD, "difference_status") == "Booked to Employee" and not get(HD, "waive_entry"), get(HD, "difference_status")))
        r = waive(OWN, HD)
        frappe.db.commit()
        check("x25_owner_with_stepup_waives_positive_control", lambda: (get(HD, "difference_status") == "Waived" and get(HD, "waived_by") == OWN, str(r)))
        check("x25_owner_double_waive_refused_designated", lambda: raises(lambda: waive(OWN, HD), "ALREADY_WAIVED"))
        frappe.db.rollback()
    finally:
        AC._stepup_needed, audit_log.auth_method = st0, am0
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    # ---------------------------------------------------------------- the owner's new settings
    def sys_changes():
        s = frappe.get_single("PARIS Settings")
        s.handover_shortage_expense_account = OVER
        s.limit_change_reason = f"TEST X25 run {TAG} attack on the shortage expense {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("x25_non_owner_system_manager_cannot_change_difference_settings", lambda: as_user(U["sysmgr"], lambda: refused(sys_changes, "OWNER_ONLY")))
    check("x25_accountant_cannot_change_difference_settings", lambda: as_user(U["acc"], lambda: refused(sys_changes, "OWNER_ONLY")))
    frappe.db.rollback()
    def owner_set(field, value):
        def go():
            s = frappe.get_single("PARIS Settings")
            setattr(s, field, value)
            s.limit_change_reason = f"TEST X25 run {TAG} owner sets {field} {secrets.token_hex(2)}"
            s.save(ignore_permissions=True)
        return go
    check("x25_shortage_account_must_be_the_employee_party_account", lambda: as_user(OWNER, lambda: raises(owner_set("handover_shortage_account", EXP), "BAD_PAYLOAD")))
    frappe.db.rollback()
    check("x25_cash_over_account_must_be_income", lambda: as_user(OWNER, lambda: raises(owner_set("handover_cash_over_account", EXP), "BAD_PAYLOAD")))
    frappe.db.rollback()
    check("x25_shortage_expense_must_be_an_expense", lambda: as_user(OWNER, lambda: raises(owner_set("handover_shortage_expense_account", CASH), "BAD_PAYLOAD")))
    frappe.db.rollback()
    over2 = make_account("Cash Over 2", frappe.db.get_value("Account", OVER, "parent_account"), "")
    def owner_sets():
        owner_set("handover_cash_over_account", over2)()
        return frappe.db.get_single_value("PARIS Settings", "handover_cash_over_account") == over2
    check("x25_owner_sets_the_cash_over_account_positive_control", lambda: as_user(OWNER, owner_sets))
    frappe.db.rollback()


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
