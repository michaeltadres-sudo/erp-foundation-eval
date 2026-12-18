"""F34 (D-086) fixed obligations reminders, on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only,
TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line).
Checks: the owner registers obligations (rent, licence, electricity, tax via the accountant); a client cannot write the controlled fields; owner-only
by default (accountant, non-owner System Manager, branch manager, cashier: nothing); D-097 rules (Grant per branch, branch isolation kept, Ask, Block);
mark paid only links an existing SUBMITTED Payment Entry / Journal Entry of the same company that pays money out and is linked to no other
obligation (draft, cancelled, money in, other document kinds refused; amount mismatch flagged, not refused); nothing is posted by this feature;
recurrence creates the next due date only (once); a renewal without payment; edits and deletion after done refused; the payment's cancellation
reopens the obligation and alerts the owner; unlink by the owner; reminders N days before (owner setting or per obligation), desk alert + WhatsApp
queued Pending to the owner, once per obligation per due date; the reminder messages hidden from everyone else; the owner-only setting; private
attached documents (public refused, read by the owner / OBL-FILES only, delete refused and the bytes kept); DocShare, Version; the F26 merge point;
the phone page; D-036 (Administrator and a non-owner System Manager once an owner is designated).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, add_months, flt, getdate

SYS = "paris_f34"
DT = "PARIS Obligation"
PWA = "PARIS WhatsApp Message"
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
    email = f"f34.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F34 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F34 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F34 obligations profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_account(name, parent, account_type=""):
    a = frappe.get_doc({"doctype": "Account", "account_name": f"TEST F34 {name} {TAG}", "parent_account": parent, "company": COMPANY,
                        "account_type": account_type, "is_group": 0})
    a.insert(ignore_permissions=True)
    return a.name


def make_pe(direction, party_type, party, amount, account):
    from erpnext.accounts.party import get_party_account
    pe = frappe.new_doc("Payment Entry")
    pe.payment_type = "Receive" if direction == "in" else "Pay"
    pe.company = COMPANY
    pe.posting_date = TODAY
    pe.party_type, pe.party = party_type, party
    party_acc = get_party_account(party_type, party, COMPANY)
    if direction == "in":
        pe.paid_from, pe.paid_to = party_acc, account
    else:
        pe.paid_from, pe.paid_to = account, party_acc
    pe.paid_amount = pe.received_amount = amount
    pe.source_exchange_rate = pe.target_exchange_rate = 1
    pe.reference_no, pe.reference_date = f"TEST F34 {TAG} {secrets.token_hex(2)}", TODAY
    pe.setup_party_account_field()
    pe.set_missing_values()
    pe.paid_amount = pe.received_amount = amount
    pe.base_paid_amount = pe.base_received_amount = amount
    pe.insert(ignore_permissions=True)
    pe.submit()
    return pe.name


def make_je(debit_acc, credit_acc, amount, submit=True, company=COMPANY):
    cc = frappe.get_cached_value("Company", company, "cost_center")
    je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": company, "posting_date": TODAY,
                         "user_remark": f"TEST F34 payment {TAG}",
                         "accounts": [{"account": debit_acc, "debit_in_account_currency": amount, "credit_in_account_currency": 0, "cost_center": cc},
                                      {"account": credit_acc, "debit_in_account_currency": 0, "credit_in_account_currency": amount, "cost_center": cc}]})
    je.insert(ignore_permissions=True)
    if submit:
        je.submit()
    return je.name


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F34 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def get(name, f):
    return frappe.db.get_value(DT, name, f)


def run():
    global TODAY
    from paris_erp import clock
    from paris_erp import obligations as OB
    from paris_erp import owner as OW
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    cust = frappe.get_all("Customer", pluck="name", limit=1)[0]
    supp = frappe.get_all("Supplier", pluck="name", limit=1)
    if not supp:
        grp = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1)
        s = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F34 landlord {TAG}", "supplier_group": grp[0] if grp else None})
        s.insert(ignore_permissions=True)
        supp = [s.name]
    supp = supp[0]
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    CASH = get_bank_cash_account("Cash", COMPANY).get("account")
    exp_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)
    EXP = make_account("Rent Expense", exp_parent[0])
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"]),
         "accu": make_user("accu", ["Accounts User"])}
    make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust)
    make_profile("B", wb, [U["mgr_b"]], cust)
    had_days = frappe.db.get_single_value("PARIS Settings", "obligation_reminder_days")
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} owner={'designated' if OW.owner_account() else 'Administrator'} reminder_days={had_days}")
    check("install_default_reminder_days_is_set", lambda: (frappe.db.get_single_value("PARIS Settings", "obligation_reminder_days") == 7, str(had_days)))

    def reg(user, **kw):
        d = {"doctype": DT, "title": f"TEST F34 {kw.get('kind', 'Rent')} {TAG} {secrets.token_hex(2)}", "kind": "Rent", "company": COMPANY,
             "due_date": add_days(TODAY, 5), "amount": 5000, "recurrence": "Monthly"}
        d.update(kw)
        def mk():
            doc = frappe.get_doc(d)
            doc.insert()
            return doc.name
        return as_user(user, mk)

    # ---------------------------------------------------------------- the owner registers
    O_RENT = reg(OWNER, branch=wa, counterparty="TEST landlord", reference_no="LEASE-1")
    O_LIC = reg(OWNER, kind="Licence", amount=0, recurrence="None", due_date=add_days(TODAY, 3), reminder_days=10, reference_no="LIC-9")
    O_B = reg(OWNER, kind="Electricity", branch=wb, amount=800, due_date=add_days(TODAY, 20))
    O_TAX = reg(OWNER, kind="Tax (via accountant)", amount=0, recurrence="Quarterly", due_date=add_days(TODAY, 40))
    check("owner_registers_obligations_open", lambda: (all(get(n, "status") == "Open" for n in (O_RENT, O_LIC, O_B, O_TAX)), f"{O_RENT} {O_LIC} {O_B} {O_TAX}"))
    O_FORGE = reg(OWNER, due_date=add_days(TODAY, 25), status="Done", done_as="Paid", payment_key="x::y", reminded_for=str(TODAY),
                  next_obligation=O_RENT, done_by=U["acc"])
    check("client_cannot_write_controlled_fields_on_insert", lambda: (lambda r: (r.status == "Open" and not r.payment_document and not r.payment_key
                                                                                 and not r.reminded_for and not r.next_obligation and not r.done_by, str(r)))(
        frappe.db.get_value(DT, O_FORGE, ["status", "payment_document", "payment_key", "reminded_for", "next_obligation", "done_by"], as_dict=True)))
    check("bad_obligation_refused", lambda: raises(lambda: reg(OWNER, kind="Holiday"), "BAD_PAYLOAD"))
    check("branch_of_another_company_or_unknown_refused", lambda: raises(lambda: reg(OWNER, branch=f"TEST NO WH {TAG}")))
    check("no_version_rows_kept", lambda: (not frappe.get_all("Version", filters={"ref_doctype": DT}, limit=1), ""))

    # ---------------------------------------------------------------- owner-only by default
    def lst(user):
        def go():
            try:
                return frappe.get_list(DT, filters={"title": ["like", f"%{TAG}%"]}, pluck="name")
            except frappe.PermissionError:
                return "refused"
        return as_user(user, go)

    def read(user, name):
        return as_user(user, lambda: frappe.client.get(DT, name))
    check("owner_reads_positive_control", lambda: read(OWNER, O_RENT)["name"] == O_RENT)
    for who in ("acc", "sysmgr", "mgr_a", "cashier", "accu"):
        check(f"{who}_cannot_read_by_default", lambda w=who: refused(lambda: read(U[w], O_RENT)))
        check(f"{who}_lists_nothing_by_default", lambda w=who: (lambda r: (r in ([], "refused"), str(r)[:120]))(lst(U[w])))
    check("accountant_cannot_register_by_default", lambda: refused(lambda: reg(U["acc"], branch=wa), "NOT_ALLOWED"))
    check("cashier_cannot_register", lambda: refused(lambda: reg(U["cashier"], branch=wa)))
    check("branch_manager_cannot_register_by_default", lambda: refused(lambda: reg(U["mgr_a"], branch=wa)))
    check("accountant_cannot_mark_by_default", lambda: refused(lambda: as_user(U["acc"], lambda: OB.mark_done(O_TAX, note="TEST paid by the accountant")),
                                                               "NOT_ALLOWED"))
    check("cashier_upcoming_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: OB.upcoming())))

    # ---------------------------------------------------------------- D-097 per-person rules
    rules = []
    rules.append(owner_rule(OWNER, U["mgr_a"], "OBL-VIEW", "Grant", branch=wa))
    rules.append(owner_rule(OWNER, U["mgr_b"], "OBL-VIEW", "Grant"))
    rules.append(owner_rule(OWNER, U["acc"], "OBL-VIEW", "Grant"))
    rules.append(owner_rule(OWNER, U["acc"], "OBL-MARK", "Grant"))
    rules.append(owner_rule(OWNER, U["sysmgr"], "OBL-VIEW", "Ask"))
    rules.append(owner_rule(OWNER, U["accu"], "OBL-VIEW", "Block"))
    frappe.db.commit()
    check("non_owner_cannot_write_a_rule", lambda: refused(lambda: owner_rule(U["sysmgr"], U["acc"], "OBL-FILES", "Grant")))
    check("granted_manager_reads_his_branch", lambda: read(U["mgr_a"], O_RENT)["name"] == O_RENT)
    check("granted_manager_refused_other_branch", lambda: refused(lambda: read(U["mgr_a"], O_B)))
    check("granted_manager_refused_company_wide", lambda: refused(lambda: read(U["mgr_a"], O_LIC)))
    check("granted_manager_list_is_his_branch_only", lambda: (lambda r: (set(r) == {O_RENT}, str(r)))(
        as_user(U["mgr_a"], lambda: frappe.get_list(DT, filters={"title": ["like", f"%{TAG}%"]}, pluck="name"))))
    check("general_grant_keeps_branch_isolation", lambda: (lambda r: (O_B in r and O_RENT not in r and O_LIC not in r, str(r)))(
        as_user(U["mgr_b"], lambda: frappe.get_list(DT, filters={"title": ["like", f"%{TAG}%"]}, pluck="name"))))
    check("granted_accountant_reads_company_wide", lambda: read(U["acc"], O_LIC)["name"] == O_LIC)
    check("view_grant_is_not_edit", lambda: refused(lambda: as_user(U["mgr_a"], lambda: frappe.client.set_value(DT, O_RENT, "amount", 1))))
    check("ask_rule_refuses_and_says_so", lambda: refused(lambda: as_user(U["sysmgr"], lambda: OB.upcoming()), "ASK_OWNER"))
    check("block_rule_refuses", lambda: refused(lambda: as_user(U["accu"], lambda: OB.upcoming()), "NOT_ALLOWED"))
    check("cashier_stays_out_whatever_a_rule_says", lambda: refused(lambda: read(U["cashier"], O_RENT)))
    check("manager_upcoming_is_his_branch_only", lambda: (lambda r: ({i["name"] for i in r["items"]} >= {O_RENT}
                                                                     and not {i["name"] for i in r["items"]} & {O_B, O_LIC}, str([i["name"] for i in r["items"]])[:200]))(
        as_user(U["mgr_a"], lambda: OB.upcoming(days=60))))
    check("view_grant_cannot_mark", lambda: refused(lambda: as_user(U["mgr_a"], lambda: OB.mark_done(O_RENT, note="TEST manager tries")), "NOT_ALLOWED"))

    # ---------------------------------------------------------------- mark paid: only an existing submitted payment of the company
    JE_DRAFT = make_je(EXP, CASH, 5000, submit=False)
    JE_CANC = make_je(EXP, CASH, 5000)
    frappe.get_doc("Journal Entry", JE_CANC).cancel()
    PE_IN = make_pe("in", "Customer", cust, 5000, CASH)
    PE_OUT = make_pe("out", "Supplier", supp, 5000, CASH)
    JE_750 = make_je(EXP, CASH, 750)
    frappe.db.commit()
    gl0 = frappe.db.count("GL Entry")
    # a forged link to a REAL submitted payment on insert is wiped too (a non-existent one is refused earlier by Frappe's link check)
    O_FORGE2 = reg(OWNER, due_date=add_days(TODAY, 26), payment_doctype="Journal Entry", payment_document=JE_750, payment_amount=750)
    check("client_cannot_forge_a_payment_link_on_insert", lambda: (lambda r: (not r.payment_document and not r.payment_key and not r.payment_amount, str(r)))(
        frappe.db.get_value(DT, O_FORGE2, ["payment_document", "payment_key", "payment_amount"], as_dict=True)))
    frappe.db.set_value(DT, O_FORGE2, {"status": "Cancelled", "cancel_reason": "TEST forge check"}, update_modified=False)

    def mark(user, name, **kw):
        return as_user(user, lambda: OB.mark_done(name, **kw))
    check("mark_without_payment_refused_when_amount_due", lambda: raises(lambda: mark(OWNER, O_RENT, note="TEST no payment"), "PAYMENT_REQUIRED"))
    check("draft_payment_refused", lambda: raises(lambda: mark(OWNER, O_RENT, payment_doctype="Journal Entry", payment_document=JE_DRAFT), "PAYMENT_NOT_SUBMITTED"))
    check("cancelled_payment_refused", lambda: raises(lambda: mark(OWNER, O_RENT, payment_doctype="Journal Entry", payment_document=JE_CANC), "PAYMENT_NOT_SUBMITTED"))
    check("money_in_refused", lambda: raises(lambda: mark(OWNER, O_RENT, payment_doctype="Payment Entry", payment_document=PE_IN), "PAYMENT_NOT_OUT"))
    check("other_document_kind_refused", lambda: raises(lambda: mark(OWNER, O_RENT, payment_doctype="Sales Invoice", payment_document="x"), "PAYMENT_KIND"))
    check("unknown_payment_refused", lambda: raises(lambda: mark(OWNER, O_RENT, payment_doctype="Journal Entry", payment_document=f"NO-JE-{TAG}"), "PAYMENT_"))
    other = frappe.get_all("Company", filters={"name": ["!=", COMPANY]}, pluck="name", limit=1)
    je_other = None
    if other:
        try:
            oc = other[0]
            oexp = frappe.get_all("Account", filters={"company": oc, "is_group": 0, "root_type": "Expense"}, pluck="name", limit=1)
            ocash = frappe.get_all("Account", filters={"company": oc, "is_group": 0, "account_type": "Cash"}, pluck="name", limit=1)
            if oexp and ocash:
                je_other = make_je(oexp[0], ocash[0], 5000, company=oc)
                frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"other-company entry not made: {_err(e)}")
    if je_other:
        check("other_company_payment_refused", lambda: raises(lambda: mark(OWNER, O_RENT, payment_doctype="Journal Entry", payment_document=je_other),
                                                              "PAYMENT_OTHER_COMPANY"))
    else:
        _info("no second company with ledgers on this site: the other-company rule is covered by the pure test only")
    check("refused_marks_left_it_open", lambda: get(O_RENT, "status") == "Open")
    # paris-lab merge (D-072 reason): on the merged site another company exists (made by another suite), so the test above posts its own
    # other-company Journal Entry (2 GL rows) after gl0 was read. The baseline is re-read here, after the test's own postings and before the
    # marking; the check itself is unchanged.
    gl0 = frappe.db.count("GL Entry")
    r1 = mark(OWNER, O_RENT, payment_doctype="Payment Entry", payment_document=PE_OUT)
    NEXT = get(O_RENT, "next_obligation")
    check("owner_marks_paid_with_a_real_payment", lambda: (get(O_RENT, "status") == "Done" and get(O_RENT, "done_as") == "Paid"
                                                           and get(O_RENT, "payment_document") == PE_OUT and not get(O_RENT, "amount_mismatch"), str(r1)))
    check("nothing_is_posted_by_marking", lambda: (frappe.db.count("GL Entry") == gl0, f"{gl0} -> {frappe.db.count('GL Entry')}"))
    check("recurrence_creates_the_next_due_date_only", lambda: (bool(NEXT) and get(NEXT, "status") == "Open"
                                                                and getdate(get(NEXT, "due_date")) == getdate(add_months(add_days(TODAY, 5), 1))
                                                                and get(NEXT, "previous_obligation") == O_RENT and not get(NEXT, "payment_document")
                                                                and get(NEXT, "branch") == wa, f"{NEXT} {get(NEXT, 'due_date')}"))
    check("same_payment_on_another_obligation_refused", lambda: raises(lambda: mark(OWNER, O_B, payment_doctype="Payment Entry", payment_document=PE_OUT),
                                                                       "PAYMENT_ALREADY_LINKED"))
    check("marking_a_done_obligation_again_refused", lambda: raises(lambda: mark(OWNER, O_RENT, payment_doctype="Journal Entry", payment_document=JE_750),
                                                                    "OBLIGATION_NOT_OPEN"))
    r2 = mark(OWNER, O_B, payment_doctype="Journal Entry", payment_document=JE_750)
    check("amount_mismatch_flagged_not_refused", lambda: (get(O_B, "status") == "Done" and get(O_B, "amount_mismatch") == 1
                                                          and abs(flt(get(O_B, "payment_amount")) - 750) < 0.01, str(r2)))
    check("edit_after_done_refused_owner_included", lambda: refused(lambda: as_user(OWNER, lambda: frappe.client.set_value(DT, O_RENT, "amount", 1)),
                                                                    "OBLIGATION_LOCKED"))
    def forge_status():
        d = frappe.get_doc(DT, NEXT)
        d.status = "Done"
        d.save(ignore_permissions=True)
    check("status_typed_by_hand_refused", lambda: refused(forge_status, "OBLIGATION_LOCKED"))
    check("delete_refused_administrator_included", lambda: refused(lambda: frappe.delete_doc(DT, O_RENT, ignore_permissions=True), "OBLIGATION_LOCKED"))
    check("delete_left_it", lambda: bool(frappe.db.exists(DT, O_RENT)))
    check("renewal_date_before_the_old_one_refused", lambda: raises(lambda: mark(OWNER, O_LIC, new_due_date=str(add_days(TODAY, -1)), note="TEST renewed early"),
                                                                    "BAD_PAYLOAD"))
    r3 = mark(OWNER, O_LIC, new_due_date=str(add_days(TODAY, 368)), note="TEST licence renewed for a year")
    NEXT_LIC = get(O_LIC, "next_obligation")
    check("document_renewed_without_payment", lambda: (get(O_LIC, "done_as") == "Renewed" and bool(NEXT_LIC)
                                                       and getdate(get(NEXT_LIC, "due_date")) == getdate(add_days(TODAY, 368))
                                                       and get(NEXT_LIC, "reference_no") == "LIC-9", str(r3)))
    r4 = mark(U["acc"], O_TAX, note="TEST the accountant paid the quarter outside the system")
    check("granted_accountant_marks_tax_done", lambda: (get(O_TAX, "status") == "Done" and get(O_TAX, "done_as") == "Done"
                                                        and get(O_TAX, "done_by") == U["acc"] and bool(get(O_TAX, "next_obligation")), str(r4)))
    check("mark_is_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_doctype": DT, "reference_name": O_RENT}, limit=1)))
    frappe.db.commit()

    # ---------------------------------------------------------------- the payment cancelled: the obligation opens again, the owner is told
    def cancel_je():
        frappe.get_doc("Journal Entry", JE_750).cancel()
        frappe.db.commit()
    cancel_je()
    check("payment_cancel_reopens_the_obligation", lambda: (get(O_B, "status") == "Open" and not get(O_B, "payment_document") and not get(O_B, "payment_key"),
                                                            str(frappe.db.get_value(DT, O_B, ["status", "payment_document"]))))
    check("payment_cancel_alerts_the_owner", lambda: bool(frappe.get_all("Notification Log", filters={"for_user": OWNER, "document_type": DT,
                                                                                                         "document_name": O_B}, limit=1)))
    # ---------------------------------------------------------------- unlink by the owner, re-mark: the next due date is not made twice
    check("accountant_cannot_unlink", lambda: refused(lambda: as_user(U["acc"], lambda: OB.unlink_payment(O_RENT, "TEST wrong payment chosen")), "NOT_ALLOWED"))
    as_user(OWNER, lambda: OB.unlink_payment(O_RENT, "TEST wrong payment chosen by mistake"))
    check("owner_unlinks", lambda: (get(O_RENT, "status") == "Open" and not get(O_RENT, "payment_key"), ""))
    mark(OWNER, O_RENT, payment_doctype="Payment Entry", payment_document=PE_OUT)
    check("next_due_date_not_made_twice", lambda: (frappe.db.count(DT, {"previous_obligation": O_RENT}) == 1 and get(O_RENT, "next_obligation") == NEXT,
                                                   str(frappe.db.count(DT, {"previous_obligation": O_RENT}))))
    frappe.db.commit()

    # ---------------------------------------------------------------- reminders: N days before, once per due date, to the owner only
    O_SOON = reg(OWNER, kind="Water", branch=wa, amount=120, recurrence="None", due_date=add_days(TODAY, 6))
    O_FAR = reg(OWNER, kind="Subscription", amount=50, recurrence="None", due_date=add_days(TODAY, 9))
    O_OWN = reg(OWNER, kind="Insurance Policy", amount=0, recurrence="None", due_date=add_days(TODAY, 9), reminder_days=10)
    O_LATE = reg(OWNER, kind="Social Insurance", amount=900, recurrence="None", due_date=add_days(TODAY, -2))
    frappe.db.commit()
    n0 = frappe.db.count(PWA)
    OB.send_reminders(TODAY)
    OB.send_reminders(TODAY)
    frappe.db.commit()

    def msgs(name):
        return frappe.get_all(PWA, filters={"message": ["like", f"%{name}%"]}, fields=["status", "customer_name", "message"])
    check("reminded_within_the_owner_default", lambda: (len(msgs(O_SOON)) == 1 and get(O_SOON, "reminded_for") is not None, str(msgs(O_SOON))[:200]))
    check("not_reminded_outside_the_window_positive_control", lambda: (len(msgs(O_FAR)) == 0 and not get(O_FAR, "reminded_for"), ""))
    check("per_obligation_days_win", lambda: len(msgs(O_OWN)) == 1)
    check("overdue_reminded_once", lambda: (len(msgs(O_LATE)) == 1 and "متأخر" in msgs(O_LATE)[0]["message"], str(msgs(O_LATE))[:200]))
    check("whatsapp_only_queued_pending_to_the_owner", lambda: (all(m["status"] == "Pending" and m["customer_name"] == OWNER
                                                                    for n in (O_SOON, O_OWN, O_LATE) for m in msgs(n)), ""))
    check("desk_alert_once_per_due_date", lambda: (frappe.db.count("Notification Log", {"for_user": OWNER, "document_type": DT, "document_name": O_SOON}) == 1, ""))
    check("done_obligations_not_reminded", lambda: len(msgs(O_RENT)) == 0)
    # paris-lab merge (D-072 reason): on the merged site another feature's job may queue its own owner message during this run; the count is
    # of THIS suite's obligation reminders (each obligation's own count is checked exactly above, so a duplicate still fails).
    def _ours():
        return [m for m in frappe.get_all(PWA, fields=["name", "message"], order_by="creation desc", limit=frappe.db.count(PWA) - n0 + 5)
                if any(o in (m.message or "") for o in (O_SOON, O_OWN, O_LATE, O_FAR, O_RENT))]
    check("reminders_queued_count", lambda: (len(_ours()) == 3 and frappe.db.count(PWA) - n0 >= 3, f"{len(_ours())} of {frappe.db.count(PWA) - n0}"))
    M_SOON = frappe.get_all(PWA, filters={"message": ["like", f"%{O_SOON}%"]}, pluck="name")[0]
    plain = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": "000", "customer_name": "TEST", "message": f"TEST F34 ordinary {TAG}"})
    plain.flags.ignore_mandatory = True     # no sales invoice: the doctype's link is for receipts
    plain.insert(ignore_permissions=True)
    frappe.db.commit()
    check("accountant_cannot_read_the_owner_reminder", lambda: refused(lambda: as_user(U["acc"], lambda: frappe.client.get(PWA, M_SOON))))
    check("accountant_reads_ordinary_message_positive_control", lambda: as_user(U["acc"], lambda: frappe.client.get(PWA, plain.name)["name"] == plain.name))
    check("accountant_does_not_list_the_reminders", lambda: (lambda r: (M_SOON not in r and plain.name in r, str(len(r))))(
        as_user(U["acc"], lambda: frappe.get_list(PWA, filters={"modified": [">=", str(TODAY)]}, pluck="name", limit_page_length=0))))
    check("whatsapp_hook_answers_true_for_ordinary", lambda: (lambda r: (r is True, repr(r)))(OB.whatsapp_permission(plain, "read", U["acc"])))
    check("owner_reads_the_reminder_positive_control", lambda: as_user(OWNER, lambda: frappe.client.get(PWA, M_SOON)["name"] == M_SOON))
    check("reminder_message_cannot_be_forged", lambda: refused(lambda: as_user(U["acc"], lambda: frappe.get_doc(
        {"doctype": PWA, "status": "Pending", "phone": "1", "customer_name": "x", "message": OB.L.MESSAGE_PREFIX + " fake"}).insert(ignore_permissions=True)),
        "OBLIGATION_LOCKED"))
    def retext():
        m = frappe.get_doc(PWA, M_SOON)
        m.message = "TEST changed"
        m.save(ignore_permissions=True)
    check("reminder_text_cannot_be_changed", lambda: refused(retext, "OBLIGATION_LOCKED"))
    def mark_sent():
        m = frappe.get_doc(PWA, M_SOON)
        m.status = "Failed"
        m.error = "TEST no sender yet"
        m.flags.ignore_mandatory = True     # the reminder has no sales invoice (the doctype's field is for receipts); a sender saves it the same way
        m.save(ignore_permissions=True)
        return frappe.db.get_value(PWA, M_SOON, "status") == "Failed"
    check("reminder_status_may_change_positive_control", mark_sent)
    frappe.db.set_value(PWA, M_SOON, {"status": "Pending", "error": None}, update_modified=False)
    check("no_version_row_for_the_reminder_change", lambda: (not frappe.get_all("Version", filters={"ref_doctype": PWA, "docname": M_SOON}), ""))

    # ---------------------------------------------------------------- the owner's setting
    def set_days(v, reason=True):
        s = frappe.get_doc("PARIS Settings")
        s.obligation_reminder_days = v
        if reason:
            s.limit_change_reason = f"TEST F34 run {TAG} reminder days {v} {secrets.token_hex(2)}"
        s.save(ignore_permissions=True)
    check("non_owner_system_manager_cannot_change_reminder_days", lambda: as_user(U["sysmgr"], lambda: refused(lambda: set_days(30), "OWNER_ONLY")))
    check("bad_reminder_days_refused", lambda: as_user(OWNER, lambda: raises(lambda: set_days(400), "BAD_PAYLOAD")))
    check("owner_changes_reminder_days_with_a_reason", lambda: (as_user(OWNER, lambda: set_days(10)) is None
                                                                and frappe.db.get_single_value("PARIS Settings", "obligation_reminder_days") == 10, ""))
    check("reminder_days_change_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_doctype": "PARIS Settings",
                                                                                                 "details": ["like", "%obligation_reminder_days%"]}, limit=1)))
    check("owner_change_without_a_new_reason_refused", lambda: as_user(OWNER, lambda: raises(lambda: set_days(12, reason=False), "REASON")))
    OB.send_reminders(TODAY)
    frappe.db.commit()
    check("new_default_reaches_further", lambda: (len(msgs(O_FAR)) == 1, str(len(msgs(O_FAR)))))
    frappe.db.set_single_value("PARIS Settings", "obligation_reminder_days", 7, update_modified=False)
    frappe.db.commit()

    # ---------------------------------------------------------------- private attached documents
    def attach(user, private=1, name=O_RENT):
        def mk():
            f = frappe.get_doc({"doctype": "File", "file_name": f"f34-lease-{TAG}-{secrets.token_hex(2)}.txt", "content": f"TEST F34 lease {TAG}",
                                "is_private": private, "attached_to_doctype": DT, "attached_to_name": name})
            f.insert()
            return f.name
        return as_user(user, mk)
    check("public_attachment_refused", lambda: raises(lambda: attach(OWNER, private=0), "OBLIGATION_FILE_PRIVATE"))
    check("accountant_cannot_attach", lambda: refused(lambda: attach(U["acc"])))
    F1 = attach(OWNER)
    frappe.db.commit()
    URL = frappe.db.get_value("File", F1, "file_url")
    check("attachment_private_with_a_keeper_row", lambda: (frappe.db.get_value("File", F1, "is_private") == 1 and frappe.db.count("File", {"file_url": URL}) == 2,
                                                           f"{URL} rows={frappe.db.count('File', {'file_url': URL})}"))
    check("owner_reads_the_document_positive_control", lambda: as_user(OWNER, lambda: "lease" in str(frappe.client.get("File", F1) and frappe.get_doc("File", F1).get_content())))
    check("view_grant_does_not_open_the_documents", lambda: (not frappe.has_permission("File", "read", doc=frappe.get_doc("File", F1), user=U["acc"]), ""))
    check("accountant_get_file_refused", lambda: refused(lambda: as_user(U["acc"], lambda: frappe.client.get("File", F1))))
    check("manager_does_not_list_the_documents", lambda: (lambda r: (F1 not in r, str(r)))(
        as_user(U["mgr_a"], lambda: frappe.get_list("File", filters={"attached_to_doctype": DT}, pluck="name"))))
    rules.append(owner_rule(OWNER, U["acc"], "OBL-FILES", "Grant"))
    frappe.db.commit()
    check("files_grant_opens_the_documents", lambda: (frappe.has_permission("File", "read", doc=frappe.get_doc("File", F1), user=U["acc"]), ""))
    check("file_delete_refused_administrator_included", lambda: refused(lambda: frappe.delete_doc("File", F1, ignore_permissions=True), "OBLIGATION_LOCKED"))
    frappe.db.rollback()
    frappe.db.commit()
    check("file_bytes_kept_after_a_refused_delete", lambda: (bool(frappe.db.exists("File", F1)) and "lease" in str(frappe.get_doc("File", F1).get_content()), ""))
    def move_file():
        f = frappe.get_doc("File", F1)
        f.attached_to_doctype, f.attached_to_name = "ToDo", None
        f.save(ignore_permissions=True)
    check("file_moved_away_refused", lambda: refused(move_file, "OBLIGATION_LOCKED"))

    # ---------------------------------------------------------------- DocShare
    def share(dt, name):
        sh = frappe.get_doc({"doctype": "DocShare", "share_doctype": dt, "share_name": name, "user": U["mgr_b"], "read": 1})
        return refused(lambda: sh.insert(ignore_permissions=True), "OBLIGATION_LOCKED")
    check("docshare_of_an_obligation_refused", lambda: share(DT, O_RENT))
    check("docshare_of_its_document_refused", lambda: share("File", F1))
    check("docshare_of_a_reminder_refused", lambda: share(PWA, M_SOON))
    check("no_version_rows_after_the_run", lambda: (not frappe.get_all("Version", filters={"ref_doctype": DT}, limit=1), ""))

    # ---------------------------------------------------------------- the F26 merge point
    def f26():
        items = OB.cashflow_items(COMPANY, TODAY, 30)
        amounts = [flt(i["amount"]) for i in items]
        ok = all(i["kind"] == "obligations" for i in items) and 800.0 in amounts and 120.0 in amounts and 900.0 in amounts
        ok = ok and all(getdate(i["date"]) >= getdate(TODAY) for i in items)
        return ok, str(items)[:200]
    check("f26_cashflow_items_lists_open_obligations", f26)
    check("f26_doctype_name_matches_the_forecast", lambda: (DT == "PARIS Obligation" and bool(frappe.db.exists("DocType", DT)), ""))
    check("f26_items_of_another_company_empty", lambda: (OB.cashflow_items(f"TEST NO CO {TAG}", TODAY, 30) == [], ""))

    # ---------------------------------------------------------------- the phone page
    def page(user):
        return as_user(user, lambda: OB.ObligationsPage("paris-obligations").render().status_code)
    check("page_refused_to_the_cashier", lambda: (page(U["cashier"]) == 403, str(page(U["cashier"]))))
    check("page_opens_for_the_owner", lambda: (page(OWNER) == 200, str(page(OWNER))))
    check("owner_upcoming_lists_everything", lambda: (lambda r: ({O_RENT, O_LIC, O_B} <= {i["name"] for i in r["items"]} | {i["name"] for i in r["done"]}, ""))(
        as_user(OWNER, lambda: OB.upcoming(days=60))))

    # ---------------------------------------------------------------- D-036 once an owner is designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        OWN = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(OWN))
        check("d036_administrator_refused_at_the_route", lambda: refused(lambda: OB.refuse_request("Administrator", f"/api/resource/{DT}/{O_RENT}", {}),
                                                                         "COMPANY_FIGURES"))
        check("d036_administrator_refused_the_file_path", lambda: refused(lambda: OB.refuse_request("Administrator", URL, {}), "COMPANY_FIGURES"))
        check("d036_administrator_refused_file_by_name", lambda: refused(lambda: OB.refuse_request("Administrator", f"/api/resource/File/{F1}", {}),
                                                                         "COMPANY_FIGURES"))
        check("d036_administrator_refused_the_reminder", lambda: refused(lambda: OB.refuse_request("Administrator", f"/api/resource/{PWA}/{M_SOON}", {}),
                                                                         "COMPANY_FIGURES"))
        check("d036_administrator_ordinary_message_passes", lambda: (OB.refuse_request("Administrator", f"/api/resource/{PWA}/{plain.name}", {}) is None, ""))
        check("d036_system_manager_refused_upcoming", lambda: as_user(U["sysmgr"], lambda: refused(lambda: OB.upcoming(), "COMPANY_FIGURES")))
        check("d036_system_manager_query_closed", lambda: (OB.q_obligation(U["sysmgr"]) == "1=0", OB.q_obligation(U["sysmgr"])))
        check("d036_route_guard_lets_the_owner_through", lambda: (OB.refuse_request(OWN, f"/api/resource/{DT}/{O_RENT}", {}) is None, ""))
        check("d036_owner_reads_positive_control", lambda: as_user(OWN, lambda: isinstance(OB.upcoming()["items"], list)))
        check("d036_granted_accountant_still_reads", lambda: as_user(U["acc"], lambda: isinstance(OB.upcoming()["items"], list)))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        if had_days not in (None, ""):
            frappe.db.set_single_value("PARIS Settings", "obligation_reminder_days", had_days, update_modified=False)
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
exec(compile(SRC, "paris_f34_runtime", "exec"), {"__name__": "__paris_f34__"})

print("INFO paris_f34 end of script", flush=True)
