"""F10 (D-083) post-dated cheques on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with
random passwords, TEST ledger accounts; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: a branch manager's cheque waits for an accountant and touches no ledger; confirmation posts a Payment Entry (reference no / date of the
cheque) and moves the party's balance; deposit and clearing (Journal Entry to the real bank, clearance date); bounce and return (a NEW reversing
entry, nothing cancelled; the customer flagged; the owner's WhatsApp queued Pending); the ledger entries of a cheque cannot be cancelled on their
own; locked fields, delete, rename and direct status writes refused (Administrator included); scope (cashier nothing, a branch manager only his
branches, never an issued cheque); the due list and the idempotent daily alerts; the owner-only settings; D-097 per-person rules (Grant / Ask /
Block, owner-only, never for oneself, never opening another branch, four-eyes kept); D-036.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, cint, flt, getdate

SYS = "paris_f10"
DT = "PARIS Cheque"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():          # a bare PermissionError keeps its reason in the message log: show it (diagnostics only, no check is loosened)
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
    email = f"f10.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F10 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F10 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F10 cheques profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_account(name, parent):
    a = frappe.get_doc({"doctype": "Account", "account_name": f"TEST F10 {name} {TAG}", "parent_account": parent, "company": COMPANY,
                        "account_type": "Bank", "is_group": 0})
    a.insert(ignore_permissions=True)
    return a.name


def balance(party_type, party):
    from erpnext.accounts.utils import get_balance_on
    return flt(get_balance_on(party_type=party_type, party=party, company=COMPANY, date=add_days(TODAY, 1)))


def acc_balance(account):
    from erpnext.accounts.utils import get_balance_on
    return flt(get_balance_on(account=account, company=COMPANY, date=add_days(TODAY, 1)))


def reg(user, **kw):
    from paris_erp import cheques
    args = {"direction": "Received", "amount": 1000, "bank_name": "TEST BANK", "cheque_date": str(add_days(TODAY, 20))}
    args.update(kw)
    args.setdefault("cheque_no", f"F10{secrets.token_hex(4).upper()}")
    return as_user(user, lambda: cheques.register(**args))


def move(user, name, status, reason=None, bank=None):
    from paris_erp import cheques
    return as_user(user, lambda: cheques.set_status(name, status, reason=reason, bank_account=bank))


def get(name, f):
    return frappe.db.get_value(DT, name, f)


def owner_rule(owner_user, user, action, decision, branch=None, valid_until=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "valid_until": valid_until, "reason": f"TEST F10 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def run():
    global TODAY
    from paris_erp import audit_log
    from paris_erp import cheques
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import permission_rules as PR
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F10 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    cust2 = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F10 D {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                            "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    supp = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F10 S {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Bank"}, pluck="name", limit=1) \
        or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1)
    COLL, ISS, BANK = make_account("Cheques Under Collection", parent[0]), make_account("Cheques Issued", parent[0]), make_account("Bank", parent[0])
    U = {"acc": make_user("acc", ["Accounts Manager"]), "accu": make_user("accu", ["Accounts User"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]),
         "mgr_a2": make_user("mgra2", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("A", wa, [U["cashier"], U["mgr_a"], U["mgr_a2"]], cust)
    make_profile("B", wb, [U["mgr_b"]], cust)
    had = {f: frappe.db.get_single_value("PARIS Settings", f) for f in ("cheque_collection_account", "cheque_issued_account", "cheque_alert_days_ahead")}
    frappe.db.set_single_value("PARIS Settings", "cheque_collection_account", COLL, update_modified=False)     # the owner's setup, for this run
    frappe.db.set_single_value("PARIS Settings", "cheque_issued_account", ISS, update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "cheque_alert_days_ahead", 7, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} accounts={COLL},{ISS},{BANK} owner={'designated' if OW.owner_account() else 'Administrator'}")
    # ---------------------------------------------------------------- a branch manager registers: nothing in the ledger yet
    bal0 = balance("Customer", cust)
    r1 = reg(U["mgr_a"], party=cust, branch=wa, amount=1500)
    C1 = r1["name"]
    check("manager_cheque_waits_for_an_accountant", lambda: (get(C1, "status") == "Pending Confirmation" and not get(C1, "payment_entry"), str(r1)))
    check("manager_cheque_touches_no_ledger", lambda: (abs(balance("Customer", cust) - bal0) < 0.01, f"{bal0} -> {balance('Customer', cust)}"))
    check("manager_refused_other_branch", lambda: refused(lambda: reg(U["mgr_a"], party=cust, branch=wb), "NOT_ALLOWED"))
    check("manager_refused_no_branch", lambda: refused(lambda: reg(U["mgr_a"], party=cust), "NOT_ALLOWED"))
    check("manager_refused_issued_cheque", lambda: refused(lambda: reg(U["mgr_a"], direction="Issued", party=supp, branch=wa), "NOT_ALLOWED"))
    # Fable review: a typed company never takes the cheque to another company's accounts
    other_co = frappe.get_all("Company", filters={"name": ["!=", COMPANY]}, pluck="name", limit=1)
    if not other_co:
        try:
            co = frappe.get_doc({"doctype": "Company", "company_name": f"TEST F10 OTHER {TAG}", "abbr": f"T{TAG[:4].upper()}",
                                 "default_currency": frappe.get_cached_value("Company", COMPANY, "default_currency"),
                                 "country": frappe.get_cached_value("Company", COMPANY, "country")})
            co.insert(ignore_permissions=True)
            frappe.db.commit()
            other_co = [co.name]
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"second company not made: {_err(e)}")
    if other_co:
        check("accountant_refused_branch_with_another_company", lambda: refused(lambda: reg(U["acc"], party=cust, branch=wa, company=other_co[0]),
                                                                                "NOT_YOUR_BRANCH"))
    else:
        check("accountant_refused_unknown_company", lambda: raises(lambda: reg(U["acc"], party=cust, branch=wa, company=f"TEST NO COMPANY {TAG}"),
                                                                   "Company"))
    check("cashier_refused_register", lambda: refused(lambda: reg(U["cashier"], party=cust, branch=wa)))
    check("cashier_refused_read", lambda: as_user(U["cashier"], lambda: refused(lambda: frappe.client.get(DT, C1))))
    check("cashier_refused_due_list", lambda: as_user(U["cashier"], lambda: refused(lambda: cheques.due_list())))
    check("manager_cannot_confirm", lambda: refused(lambda: move(U["mgr_a"], C1, "In Hand"), "NOT_ALLOWED"))
    check("other_branch_manager_cannot_read", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(DT, C1))))
    check("other_branch_manager_list_has_none", lambda: as_user(U["mgr_b"], lambda: (not frappe.get_list(DT, filters={"name": C1}), "")))
    check("other_branch_manager_cannot_move", lambda: refused(lambda: move(U["mgr_b"], C1, "Cancelled", reason="TEST attack from another branch")))
    check("own_branch_manager_reads", lambda: as_user(U["mgr_a"], lambda: bool(frappe.get_list(DT, filters={"name": C1}))))
    def client_insert():
        d = as_user(U["acc"], lambda: frappe.client.insert({"doctype": DT, "direction": "Received", "party": cust, "amount": 10, "bank_name": "TEST BANK",
                                                            "cheque_no": f"F10X{TAG.upper()}", "cheque_date": str(TODAY), "status": "Cleared",
                                                            "payment_entry": "ACC-PAY-FAKE", "confirmed_by": "Administrator"}))
        return d["status"] == "Pending Confirmation" and not d.get("payment_entry") and not d.get("confirmed_by"), str({k: d.get(k) for k in ("status", "payment_entry")})
    check("client_insert_with_a_status_lands_pending", client_insert)
    check("duplicate_cheque_refused", lambda: raises(lambda: reg(U["acc"], party=cust, branch=wa, cheque_no=get(C1, "cheque_no"), bank_name="TEST BANK"), "DUPLICATE"))
    check("stale_or_far_cheque_refused", lambda: raises(lambda: reg(U["acc"], party=cust, cheque_date=str(add_days(TODAY, 900))), "BAD_PAYLOAD"))
    # ---------------------------------------------------------------- confirmation: the Payment Entry
    def confirm():
        r = move(U["acc"], C1, "In Hand")
        pe = frappe.get_doc("Payment Entry", r["payment_entry"])
        ok = (pe.docstatus == 1 and pe.payment_type == "Receive" and pe.party == cust and pe.paid_to == COLL and pe.reference_no == get(C1, "cheque_no")
              and getdate(pe.reference_date) == getdate(get(C1, "cheque_date")) and abs(flt(pe.paid_amount) - 1500) < 0.01)
        return ok, f"{pe.name} {pe.paid_to} {pe.reference_no} {pe.reference_date}"
    check("accountant_confirms_with_payment_entry", confirm)
    check("confirmation_lowers_customer_balance", lambda: (abs((bal0 - balance("Customer", cust)) - 1500) < 0.01, f"{bal0} -> {balance('Customer', cust)}"))
    def client_insert_real_pe():
        d = as_user(U["acc"], lambda: frappe.client.insert({"doctype": DT, "direction": "Received", "party": cust, "amount": 11, "bank_name": "TEST BANK",
                                                            "cheque_no": f"F10Y{TAG.upper()}", "cheque_date": str(TODAY), "status": "In Hand",
                                                            "payment_entry": get(C1, "payment_entry"), "confirmed_by": U["acc"]}))
        return d["status"] == "Pending Confirmation" and not d.get("payment_entry") and not d.get("confirmed_by"), str({k: d.get(k) for k in ("status", "payment_entry")})
    check("client_insert_with_a_real_payment_entry_lands_without_it", client_insert_real_pe)
    check("confirmation_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": C1, "event": "cheque_in_hand"}, limit=1)))
    C2 = reg(U["acc"], party=cust, branch=wa, amount=700, cheque_date=str(add_days(TODAY, 3)))["name"]
    check("accountant_cheque_confirmed_at_once", lambda: (get(C2, "status") == "In Hand" and bool(get(C2, "payment_entry")), get(C2, "status")))
    check("illegal_move_refused", lambda: raises(lambda: move(U["acc"], C1, "Pending Confirmation"), "BAD_MOVE"))
    def junk_status():
        junk = f"Paid {TAG} call 0100 now"
        r = raises(lambda: move(U["mgr_a"], C1, junk), "BAD_PAYLOAD")
        audit_log.flush_deferred()
        leaked = frappe.get_all("PARIS Audit Log", filters={"reason": ["like", f"%{TAG} call%"]}, limit=1)
        return r[0] and not leaked, r[1]
    check("unknown_status_refused_before_any_log_or_alert", junk_status)
    # ---------------------------------------------------------------- locked fields, direct writes, delete
    check("amount_locked_for_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, C1, "amount", 1), "CHEQUE_LOCKED")))
    check("party_locked_for_administrator", lambda: refused(lambda: frappe.client.set_value(DT, C1, "party", cust2), "CHEQUE_LOCKED"))
    check("status_direct_write_refused", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, C1, "status", "Cleared"), "CHEQUE_LOCKED")))
    check("payment_entry_link_direct_write_refused", lambda: refused(lambda: frappe.client.set_value(DT, C1, "payment_entry", get(C2, "payment_entry")), "CHEQUE_LOCKED"))
    check("notes_still_editable_positive_control", lambda: as_user(U["acc"], lambda: (frappe.client.set_value(DT, C1, "notes", "TEST note")["notes"] == "TEST note", "")))
    check("delete_refused_even_administrator", lambda: refused(lambda: frappe.delete_doc(DT, C1), "CHEQUE_LOCKED"))
    check("rename_refused", lambda: (lambda r: (r[0] and frappe.db.exists(DT, C1) and not frappe.db.exists(DT, C1 + "-X"), r[1]))(raises(lambda: frappe.rename_doc(DT, C1, C1 + "-X"))))
    check("payment_entry_cancel_refused", lambda: refused(lambda: frappe.get_doc("Payment Entry", get(C1, "payment_entry")).cancel(), "CHEQUE_LEDGER"))
    check("payment_entry_still_submitted", lambda: frappe.db.get_value("Payment Entry", get(C1, "payment_entry"), "docstatus") == 1)
    def pe_money_change():
        pe = frappe.get_doc("Payment Entry", get(C1, "payment_entry"))
        pe.paid_amount = flt(pe.paid_amount) + 1
        return refused(lambda: cheques.guard_ledger(pe, "before_update_after_submit"), "CHEQUE_LEDGER")
    check("payment_entry_money_change_after_submit_refused", pe_money_change)
    def pe_party_account_change():
        pe = frappe.get_doc("Payment Entry", get(C1, "payment_entry"))
        pe.paid_to = BANK
        return refused(lambda: cheques.guard_ledger(pe, "before_update_after_submit"), "CHEQUE_LEDGER")
    check("payment_entry_account_change_after_submit_refused", pe_party_account_change)
    def pe_reconcile_allowed():
        # matching the entry to invoices (Payment Reconciliation) changes only the reference rows and totals, not the money
        pe = frappe.get_doc("Payment Entry", get(C1, "payment_entry"))
        pe.remarks = (pe.remarks or "") + " reconciled"
        pe.unallocated_amount = 0
        cheques.guard_ledger(pe, "before_update_after_submit")
        return True, ""
    check("payment_entry_reconciliation_shape_change_allowed", pe_reconcile_allowed)
    frappe.db.commit()
    # ---------------------------------------------------------------- deposit and clearing
    check("deposit", lambda: move(U["acc"], C1, "Deposited")["status"] == "Deposited")
    check("clearing_into_a_cheques_account_refused", lambda: raises(lambda: move(U["acc"], C1, "Cleared", bank=COLL), "BAD_PAYLOAD"))
    def clear():
        before_b, before_c = acc_balance(BANK), acc_balance(COLL)
        r = move(U["acc"], C1, "Cleared", bank=BANK)
        je = frappe.get_doc("Journal Entry", r["clear_journal"])
        ok = (je.docstatus == 1 and getdate(je.posting_date) == getdate(TODAY) and je.clearance_date and abs(acc_balance(BANK) - before_b - 1500) < 0.01
              and abs(before_c - acc_balance(COLL) - 1500) < 0.01)
        return ok, f"{je.name} clearance={je.clearance_date} bank {before_b}->{acc_balance(BANK)}"
    check("clearing_moves_to_the_bank_dated_today", clear)
    check("cleared_is_final", lambda: raises(lambda: move(U["acc"], C1, "Bounced", reason="TEST bounce after clearing"), "BAD_MOVE"))
    check("clearing_entry_cancel_refused", lambda: refused(lambda: frappe.get_doc("Journal Entry", get(C1, "clear_journal")).cancel(), "CHEQUE_LEDGER"))
    frappe.db.commit()
    # ---------------------------------------------------------------- bounce: a new reversing entry, the customer flagged
    check("bounce_needs_a_reason", lambda: raises(lambda: move(U["acc"], C2, "Bounced", reason="short"), "REASON_REQUIRED"))
    bal_before_bounce = balance("Customer", cust)
    wa_before = set(frappe.get_all("PARIS WhatsApp Message", pluck="name"))
    def bounce():
        r = move(U["acc"], C2, "Bounced", reason="TEST the bank returned it: no funds")
        je = frappe.get_doc("Journal Entry", r["reverse_journal"])
        pe_ok = frappe.db.get_value("Payment Entry", get(C2, "payment_entry"), "docstatus") == 1
        return je.docstatus == 1 and pe_ok and abs(balance("Customer", cust) - bal_before_bounce - 700) < 0.01, f"{je.name} {bal_before_bounce}->{balance('Customer', cust)}"
    check("bounce_reverses_with_a_new_entry_nothing_cancelled", bounce)
    check("bounce_flags_the_customer", lambda: (cint(frappe.db.get_value("Customer", cust, "paris_bounced_cheques")) == 1
                                                 and getdate(frappe.db.get_value("Customer", cust, "paris_last_bounced_on")) == getdate(TODAY), ""))
    def bounce_whatsapp():
        new = [m for m in frappe.get_all("PARIS WhatsApp Message", fields=["name", "status", "message", "sales_invoice"]) if m.name not in wa_before]
        hit = [m for m in new if "شيك مرتجع" in (m.message or "")]
        return bool(hit) and all(m.status == "Pending" and not m.sales_invoice for m in hit), str([(m.name, m.status) for m in new])
    check("bounce_owner_whatsapp_queued_pending", bounce_whatsapp)
    # Administrator (the strongest account; an accountant cannot write a Customer at all here)
    check("customer_flag_cannot_be_cleared_by_hand", lambda: raises(lambda: frappe.client.set_value("Customer", cust, "paris_bounced_cheques", 0), "CHEQUE_LOCKED"))
    check("bounced_is_final", lambda: raises(lambda: move(U["acc"], C2, "Deposited"), "BAD_MOVE"))
    check("reversing_entry_cancel_refused", lambda: refused(lambda: frappe.get_doc("Journal Entry", get(C2, "reverse_journal")).cancel(), "CHEQUE_LEDGER"))
    frappe.db.commit()
    # ---------------------------------------------------------------- an issued cheque to a supplier, then returned
    sbal0 = balance("Supplier", supp)
    C3 = reg(U["acc"], direction="Issued", party=supp, amount=400, cheque_date=str(add_days(TODAY, 2)))["name"]
    def issued():
        pe = frappe.get_doc("Payment Entry", get(C3, "payment_entry"))
        # paying the supplier debits his account: the balance (debit - credit) goes UP by 400 (the sign is checked, Fable review)
        return pe.payment_type == "Pay" and pe.paid_from == ISS and abs((balance("Supplier", supp) - sbal0) - 400) < 0.01, f"{pe.paid_from} {sbal0}->{balance('Supplier', supp)}"
    check("issued_cheque_pays_the_supplier_from_the_issued_account", issued)
    check("issued_cheque_cannot_be_deposited", lambda: raises(lambda: move(U["acc"], C3, "Deposited"), "BAD_MOVE"))
    # ---------------------------------------------------------------- the due list and the daily alerts
    C4 = reg(U["mgr_a"], party=cust2, branch=wa, amount=300, cheque_date=str(add_days(TODAY, 1)))["name"]
    def due_acc():
        d = as_user(U["acc"], lambda: cheques.due_list())
        names = {r["name"] for r in d["rows"]}
        return {C3, C4} <= names and C2 not in names and d["days_ahead"] == 7, f"{sorted(names & {C2, C3, C4})}"
    check("due_list_accountant_sees_due_open_cheques", due_acc)
    check("due_list_manager_own_branch_only", lambda: as_user(U["mgr_a"], lambda: (lambda n: (C4 in n and C3 not in n, str(n)))({r["name"] for r in cheques.due_list()["rows"]})))
    check("due_list_other_manager_sees_none_of_a", lambda: as_user(U["mgr_b"], lambda: C4 not in {r["name"] for r in cheques.due_list()["rows"]}))
    check("due_list_range_checked", lambda: as_user(U["acc"], lambda: raises(lambda: cheques.due_list(days=999), "BAD_PAYLOAD")))
    res = cheques.run_alerts(TODAY)
    check("alerts_mark_each_cheque_once", lambda: (bool(get(C3, "alerted_on")) and bool(get(C4, "alerted_on")) and res["cheques"] >= 2, str({k: res[k] for k in ("cheques", "owner_notified")})))
    check("alerts_owner_whatsapp_queued_pending", lambda: (lambda m: (bool(m) and m.status == "Pending" and "شيكات" in (m.message or ""), m and m.status))(
        frappe.db.get_value("PARIS WhatsApp Message", res["whatsapp"], ["status", "message"], as_dict=True) if res["whatsapp"] else None))
    check("alerts_branch_manager_notified", lambda: (U["mgr_a"] in res["managers_notified"] and U["mgr_b"] not in res["managers_notified"], str(res["managers_notified"])))
    check("alerts_idempotent", lambda: (lambda r: (r["cheques"] == 0 and not r["whatsapp"], str(r)))(cheques.run_alerts(TODAY)))
    check("cancel_pending_cheque_posts_nothing", lambda: (lambda r: (r["status"] == "Cancelled" and not r["reverse_journal"], str(r)))(
        move(U["acc"], C4, "Cancelled", reason="TEST registered by mistake")))
    check("return_issued_cheque_reverses", lambda: (lambda r: (bool(r["reverse_journal"]) and abs(balance("Supplier", supp) - sbal0) < 0.01, f"{balance('Supplier', supp)}"))(
        move(U["acc"], C3, "Returned", reason="TEST supplier handed the cheque back")))
    frappe.db.commit()
    # ---------------------------------------------------------------- the owner's settings
    def sys_changes():
        s = frappe.get_single("PARIS Settings")
        s.cheque_alert_days_ahead = 30
        s.limit_change_reason = f"TEST F10 run {TAG} attack on the cheque days {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("non_owner_system_manager_cannot_change_cheque_settings", lambda: as_user(U["sysmgr"], lambda: refused(sys_changes, "OWNER_ONLY")))
    def accountant_changes_account():
        s = frappe.get_single("PARIS Settings")
        s.cheque_collection_account = BANK
        s.limit_change_reason = f"TEST F10 run {TAG} attack on the cheque account {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("accountant_cannot_change_cheque_account", lambda: as_user(U["acc"], lambda: refused(accountant_changes_account, "OWNER_ONLY")))
    def owner_bad_days():
        s = frappe.get_single("PARIS Settings")
        s.cheque_alert_days_ahead = 99
        s.limit_change_reason = f"TEST F10 run {TAG} out of range {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("owner_days_out_of_range_refused", lambda: as_user(OWNER, lambda: raises(owner_bad_days, "BAD_PAYLOAD")))
    # the owner changes the cheques account while a cheque is open: the cheque's later entries stay on the account it was posted to
    C8 = reg(U["acc"], party=cust2, branch=wa, amount=640, cheque_date=str(add_days(TODAY, 5)))["name"]
    move(U["acc"], C8, "Deposited")
    COLL2 = make_account("Cheques Under Collection 2", parent[0])
    def owner_changes_account():
        s = frappe.get_single("PARIS Settings")
        s.cheque_collection_account = COLL2
        s.limit_change_reason = f"TEST F10 run {TAG} owner moves the cheques account {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
        return cheques.settings().collection == COLL2, cheques.settings().collection
    check("owner_changes_the_cheques_account_with_a_reason", lambda: as_user(OWNER, owner_changes_account))
    check("owner_settings_change_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_doctype": "PARIS Settings",
                                                                                                    "details": ["like", f"%{COLL2}%"]}, limit=1)))
    def owner_change_without_new_reason():
        s = frappe.get_single("PARIS Settings")
        s.cheque_alert_days_ahead = 9
        s.save(ignore_permissions=True)
    check("owner_change_without_a_new_reason_refused", lambda: as_user(OWNER, lambda: raises(owner_change_without_new_reason, "REASON")))
    frappe.db.commit()
    def bounce_after_account_change():
        c1_before, c2_before, cb = acc_balance(COLL), acc_balance(COLL2), balance("Customer", cust2)
        r = move(U["acc"], C8, "Bounced", reason="TEST deposited cheque came back unpaid")
        lines = frappe.get_all("Journal Entry Account", filters={"parent": r["reverse_journal"]}, fields=["account", "debit", "credit", "party"])
        ok = (abs(c1_before - acc_balance(COLL) - 640) < 0.01 and abs(acc_balance(COLL2) - c2_before) < 0.01 and abs(balance("Customer", cust2) - cb - 640) < 0.01
              and any(ln.account == COLL and abs(flt(ln.credit) - 640) < 0.01 for ln in lines) and any(ln.party == cust2 and abs(flt(ln.debit) - 640) < 0.01 for ln in lines))
        return ok, f"COLL {c1_before}->{acc_balance(COLL)} COLL2 {c2_before}->{acc_balance(COLL2)} {[(ln.account, ln.debit, ln.credit) for ln in lines]}"
    check("deposited_bounce_reverses_on_the_account_it_was_posted_to", bounce_after_account_change)
    frappe.db.set_single_value("PARIS Settings", "cheque_collection_account", COLL, update_modified=False)
    frappe.db.set_single_value("PARIS Settings", "cheque_alert_days_ahead", 7, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    # ---------------------------------------------------------------- D-097: the owner's per-person rules
    check("non_owner_cannot_write_a_rule", lambda: refused(lambda: owner_rule(U["sysmgr"], U["mgr_a"], "CHQ-CONFIRM", "Grant")))
    def sysmgr_rule_owner_only():
        # the role table may already refuse; this calls the rule's own check, so the owner-only code itself is exercised
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": U["mgr_a"], "action": "CHQ-CONFIRM", "decision": "Grant",
                            "reason": f"TEST F10 rule attack for run {TAG}"})
        r.flags.ignore_permissions = True
        return as_user(U["sysmgr"], lambda: refused(lambda: r.insert(ignore_permissions=True), "OWNER_ONLY"))
    check("rule_owner_only_even_past_the_role_table", sysmgr_rule_owner_only)
    check("manager_cannot_write_a_rule_for_himself", lambda: refused(lambda: owner_rule(U["mgr_a"], U["mgr_a"], "CHQ-CONFIRM", "Grant")))
    check("no_rule_for_the_owner", lambda: raises(lambda: owner_rule(OWNER, OWNER, "CHQ-CONFIRM", "Block"), "needs no rule"))
    rules = []
    try:
        rules.append(owner_rule(OWNER, U["mgr_a"], "CHQ-CONFIRM", "Grant", branch=wa))
        # paris-lab merge (D-072 reason): D-118 (Michael, 15 Dec) refuses a rule for a branch the person does not work in, so the old fixture
        # (a Grant of branch B to the manager of branch A) can no longer exist. Checked as an attack instead; the check below that branch B
        # stays closed to him is kept unchanged.
        check("d118_rule_for_a_branch_he_does_not_work_in_refused", lambda: raises(lambda: owner_rule(OWNER, U["mgr_a"], "CHQ-REGISTER", "Grant", branch=wb), "NOT_HIS_BRANCH"))
        rules.append(owner_rule(OWNER, U["accu"], "CHQ-REGISTER", "Block"))
        rules.append(owner_rule(OWNER, U["acc"], "CHQ-BOUNCE", "Ask"))
        rules.append(owner_rule(OWNER, U["accu"], "CHQ-VIEW", "Block", valid_until=str(add_days(TODAY, -1))))
        frappe.db.commit()
        C5 = reg(U["mgr_a2"], party=cust2, branch=wa, amount=250)["name"]
        C6 = reg(U["mgr_a"], party=cust2, branch=wa, amount=260)["name"]
        check("rule_grant_lets_manager_confirm", lambda: (lambda r: (r["status"] == "In Hand" and bool(r["payment_entry"]), str(r)))(move(U["mgr_a"], C5, "In Hand")))
        check("four_eyes_kept_whatever_the_rule", lambda: refused(lambda: move(U["mgr_a"], C6, "In Hand"), "FOUR_EYES"))
        # paris-lab merge (D-072 reason): with D-118 the branch-B Grant cannot exist; the same guard is now attacked with a CHAIN-WIDE Grant (no
        # branch, which D-118 allows): it must still not open branch B to the manager of branch A (NOT_YOUR_BRANCH, as before).
        def chain_grant_never_opens_another_branch():
            n = owner_rule(OWNER, U["mgr_a"], "CHQ-REGISTER", "Grant")
            frappe.db.commit()
            try:
                return refused(lambda: reg(U["mgr_a"], party=cust2, branch=wb), "NOT_YOUR_BRANCH")
            finally:
                as_user(OWNER, lambda: frappe.delete_doc("PARIS Permission Rule", n))
                frappe.db.commit()
        check("rule_never_opens_another_branch", chain_grant_never_opens_another_branch)
        check("rule_block_stops_a_default_role", lambda: refused(lambda: reg(U["accu"], party=cust2, amount=99), "NOT_ALLOWED"))
        frappe.flags.in_test = True          # the deferred record and the owner's alert are written at the end of a request; here we flush by hand
        try:
            C7 = reg(U["acc"], party=cust2, amount=120)["name"]
            check("rule_ask_refuses_and_says_so", lambda: refused(lambda: move(U["acc"], C7, "Bounced", reason="TEST ask the owner first please"), "ASK_OWNER"))
            PR.flush_asks()
            audit_log.flush_deferred()
            check("rule_ask_alerts_the_owner", lambda: bool(frappe.get_all("Notification Log", filters={"for_user": OWNER, "subject": ["like", f"%{U['acc']}%CHQ-BOUNCE%"]}, limit=1)))
            check("rule_ask_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "permission_ask", "reference_name": C7}, limit=1)))
            check("rule_ask_cheque_unchanged", lambda: get(C7, "status") == "In Hand")
            def ask_again_one_alert():
                refused(lambda: move(U["acc"], C7, "Bounced", reason="TEST asking the owner a second time"), "ASK_OWNER")
                refused(lambda: move(U["acc"], C7, "Bounced", reason="TEST and a third time, other words"), "ASK_OWNER")
                PR.flush_asks()
                n = frappe.get_all("Notification Log", filters={"for_user": OWNER, "subject": ["like", f"%{U['acc']} CHQ-BOUNCE {C7}%"]}, pluck="name")
                return len(n) == 1, f"{len(n)} alerts"
            check("rule_ask_repeated_raises_one_alert_an_hour", ask_again_one_alert)
            check("rule_ask_owner_whatsapp_queued_pending", lambda: bool(frappe.get_all("PARIS WhatsApp Message", filters={"status": "Pending",
                                                                          "message": ["like", f"%{U['acc']}%CHQ-BOUNCE%"]}, limit=1)))
        finally:
            frappe.flags.in_test = False
        check("expired_rule_counts_as_none", lambda: as_user(U["accu"], lambda: isinstance(cheques.due_list(), dict)))
        rules.append(owner_rule(OWNER, U["acc"], "CHQ-CONFIRM", "Ask"))
        frappe.db.commit()
        check("register_without_confirm_right_stays_pending", lambda: (lambda r: (r["status"] == "Pending Confirmation" and not r["payment_entry"], str(r)))(
            reg(U["acc"], party=cust2, amount=130)))
        check("rule_change_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "permission_rule", "reference_name": rules[0]}, limit=1)))
        check("rule_cannot_be_moved_to_another_person", lambda: raises(lambda: as_user(OWNER, lambda: frappe.client.set_value("PARIS Permission Rule", rules[0], "user", U["mgr_b"]))))
    finally:
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()
    # ---------------------------------------------------------------- D-036: a non-owner System Manager with an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused_chain_wide_due_list", lambda: as_user(U["sysmgr"], lambda: refused(lambda: cheques.due_list(), "COMPANY_FIGURES")))
        check("d036_owner_reads_the_due_list_positive_control", lambda: as_user(OW.owner_account(), lambda: isinstance(cheques.due_list()["rows"], list)))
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
exec(compile(SRC, "paris_f10_runtime", "exec"), {"__name__": "__paris_f10__"})

print("INFO paris_f10 end of script", flush=True)
