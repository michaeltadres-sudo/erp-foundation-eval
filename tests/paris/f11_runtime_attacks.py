"""F11 (D-083) monthly statements for wholesale customers on a real site: piped into `bench --site frontend console` by paris-features.yml (fake
data only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: who may generate; the batch holds the chosen customers only; the figures of a statement match the ledger (opening, invoices, returns,
payments, closing, overdue) and ERPNext's own balance; one private PDF per statement, attached to that statement only; nothing queued before the
owner approves; a stale batch (the ledger moved) is not approved; a regeneration supersedes the old draft; approval queues one PARIS WhatsApp
Message per customer (Pending, never sent) with that customer's own phone and own PDF; after approval nothing in the batch, its statements, files
or messages changes (Administrator included); another customer's statement or file cannot be attached or pointed to a message; scope (cashier
nothing, a branch manager only the statements of customers sold only in his branches, never a batch); the owner-only settings and customer flag;
the scheduler (its day only, once, owner alerted, nothing sent); D-097 per-person rules (Grant / Ask / Block, four eyes, never another branch);
D-036 (a non-owner System Manager and Administrator see no statement); the owner's step-up.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import hashlib
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, getdate

SYS = "paris_f11"
STM = "PARIS Customer Statement"
BATCH = "PARIS Statement Batch"
PWA = "PARIS WhatsApp Message"
SI = "Sales Invoice"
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


def none_listed(fn):
    """An empty list, or the list refused outright: either way nothing is shown."""
    try:
        return not fn(), ""
    except frappe.PermissionError as e:
        return True, _err(e)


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
    email = f"f11.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F11 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F11 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F11 statements profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_customer(key, group, territory, phone=None):
    c = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F11 {key} {TAG}", "customer_type": "Company", "customer_group": group,
                        "territory": territory, "paris_mobile": phone})
    c.insert(ignore_permissions=True)
    return c.name


def make_invoice(customer, days_ago, qty, profile=None, due_in=0):
    from paris_erp import pos_guard
    posting = add_days(TODAY, -days_ago)
    d = frappe.get_doc({"doctype": SI, "company": COMPANY, "customer": customer, "set_posting_time": 1, "posting_date": posting,
                        "due_date": add_days(posting, due_in), "selling_price_list": "TEST RETAIL", "pos_profile": profile, "is_pos": 0, "update_stock": 0,
                        "items": [{"item_code": ITEM, "qty": qty, "rate": RATE, "price_list_rate": RATE}]})
    with pos_guard.cashier_api():
        d.insert(ignore_permissions=True)
        d.submit()
    return d.name


def make_return(invoice, days_ago, qty):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
    from paris_erp import pos_guard
    r = make_sales_return(invoice)
    r.set_posting_time = 1
    r.posting_date = add_days(TODAY, -days_ago)
    r.due_date = r.posting_date
    for it in r.items:
        it.qty = -qty
    with pos_guard.cashier_api():
        r.insert(ignore_permissions=True)
        r.submit()
    return r.name


def make_payment(invoice, days_ago, amount):
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    pe = get_payment_entry(SI, invoice)
    pe.posting_date = add_days(TODAY, -days_ago)
    pe.reference_no, pe.reference_date = f"F11-{TAG}-{secrets.token_hex(2)}", pe.posting_date
    pe.paid_amount = pe.received_amount = flt(amount)
    pe.base_paid_amount = pe.base_received_amount = flt(amount)
    for ref in pe.references:
        ref.allocated_amount = flt(amount)
    pe.flags.ignore_permissions = True
    pe.insert()
    pe.submit()
    return pe.name


def stm_of(batch, customer):
    return frappe.db.get_value(STM, {"batch": batch, "customer": customer}, "name")


def file_sha(file_name):
    return hashlib.sha256(frappe.get_doc("File", file_name).get_content()).hexdigest()


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F11 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def set_setting(field, value):
    frappe.db.set_single_value("PARIS Settings", field, value, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")


def save_settings(user, **values):
    def go():
        s = frappe.get_single("PARIS Settings")
        for k, v in values.items():
            s.set(k, v)
        s.limit_change_reason = values.get("limit_change_reason") or f"TEST F11 run {TAG} statement settings change {secrets.token_hex(3)}"
        s.save(ignore_permissions=True)
    return as_user(user, go)


def run():
    global TODAY, ITEM, RATE
    from erpnext.accounts.utils import get_balance_on
    from paris_erp import audit_log
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import permission_rules as PR
    from paris_erp import statements as S
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    root = frappe.db.get_value("Customer Group", {"is_group": 1}, "name", order_by="lft asc") or "All Customer Groups"
    G = frappe.get_doc({"doctype": "Customer Group", "customer_group_name": f"TEST F11 Wholesale {TAG}", "parent_customer_group": root,
                        "is_group": 0}).insert(ignore_permissions=True).name
    items = frappe.get_all("Item Price", filters={"price_list": "TEST RETAIL", "price_list_rate": [">", 0]}, pluck="item_code", order_by="item_code asc", limit=20)
    ITEM = [i for i in items if frappe.db.get_value("Item", i, "has_variants") == 0 and not frappe.db.get_value("Item", i, "disabled")][0]
    RATE = flt(frappe.db.get_value("Item Price", {"price_list": "TEST RETAIL", "item_code": ITEM}, "price_list_rate"))
    U = {"acc": make_user("acc", ["Accounts Manager"]), "accu": make_user("accu", ["Accounts User"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]),
         "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    X = make_customer("X", G, base.territory, phone="+20 100 111 2233")
    Y = make_customer("Y", G, base.territory, phone="01002223344")
    Z = make_customer("Z", base.customer_group, base.territory)
    W = make_customer("W", G, base.territory, phone="01003334455")
    V = make_customer("V", G, base.territory, phone="01004445566")
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"]], X)
    make_profile("B", wb, [U["mgr_b"]], X)
    had = {f: frappe.db.get_single_value("PARIS Settings", f) for f in ("statements_enabled", "statement_day", "statement_period", "statement_customer_group")}
    OWNER = OW.owner_account() or "Administrator"
    set_setting("statement_customer_group", G)            # the owner's choice, for this run (the guarded change is tested below)
    set_setting("statements_enabled", 1)
    # the owner flags Z (outside the group) and W (inside the group: never)
    def flag(c, v):
        d = frappe.get_doc("Customer", c)
        d.paris_monthly_statement = v
        d.save(ignore_permissions=True)
    as_user(OWNER, lambda: flag(Z, "Always"))
    as_user(OWNER, lambda: flag(W, "Never"))
    P_FROM, P_TO = add_days(TODAY, -20), add_days(TODAY, -1)
    INV0 = make_invoice(X, 25, 2, PA)
    INV1 = make_invoice(X, 15, 3, PA)
    make_return(INV1, 12, 1)
    make_payment(INV0, 10, RATE)
    make_invoice(X, 5, 1, PA, due_in=14)
    INVY = make_invoice(Y, 8, 1)
    make_invoice(Z, 3, 1)
    make_invoice(W, 6, 1)
    frappe.db.commit()
    _info(f"branches A={wa} B={wb} item={ITEM} rate={RATE} period={P_FROM}..{P_TO} owner={'designated' if OW.owner_account() else 'Administrator'}")
    # ---------------------------------------------------------------- who may generate
    gen = lambda u: as_user(u, lambda: S.generate_batch(period_from=str(P_FROM), period_to=str(P_TO)))
    check("cashier_refused_generate", lambda: refused(lambda: gen(U["cashier"]), "NOT_ALLOWED"))
    check("branch_manager_refused_generate", lambda: refused(lambda: gen(U["mgr_a"]), "NOT_ALLOWED"))
    check("generate_bad_period_refused", lambda: as_user(U["acc"], lambda: raises(lambda: S.generate_batch(period_from=str(P_TO), period_to=str(P_FROM)), "BAD_PAYLOAD")))
    r1 = gen(U["acc"])
    B1 = r1["batch"]
    _info(f"batch {B1}: {r1}")
    check("accountant_generates_a_draft_batch", lambda: (frappe.db.get_value(BATCH, B1, "status") == "Draft"
                                                          and frappe.db.get_value(BATCH, B1, "generated_by") == U["acc"], str(r1)))
    custs = set(frappe.get_all(STM, filters={"batch": B1}, pluck="customer"))
    check("batch_holds_the_chosen_customers_only", lambda: (custs == {X, Y, Z}, str(sorted(custs))))
    SX, SY, SZ = stm_of(B1, X), stm_of(B1, Y), stm_of(B1, Z)
    def fig_x():
        d = frappe.get_doc(STM, SX)
        want = {"opening_balance": 2 * RATE, "invoices": 4 * RATE, "returns": RATE, "payments": RATE, "adjustments": 0, "closing_balance": 4 * RATE,
                "overdue_amount": 3 * RATE}
        bad = {k: (flt(d.get(k)), v) for k, v in want.items() if abs(flt(d.get(k)) - v) > 0.01}
        return not bad, str(bad)
    check("statement_figures_match_the_ledger", fig_x)
    check("closing_equals_erpnext_balance", lambda: (lambda c, e: (abs(c - e) < 0.01, f"{c} vs {e}"))(
        flt(frappe.db.get_value(STM, SX, "closing_balance")), flt(get_balance_on(party_type="Customer", party=X, company=COMPANY, date=P_TO))))
    check("other_customer_figures", lambda: (lambda y, z: (abs(flt(y.closing_balance) - RATE) < 0.01 and abs(flt(y.overdue_amount) - RATE) < 0.01
                                                           and abs(flt(z.closing_balance) - RATE) < 0.01, f"{y} {z}"))(
        frappe.db.get_value(STM, SY, ["closing_balance", "overdue_amount"], as_dict=True), frappe.db.get_value(STM, SZ, ["closing_balance"], as_dict=True)))
    check("branch_of_statement", lambda: (frappe.db.get_value(STM, SX, "branch") == wa and not frappe.db.get_value(STM, SY, "branch"),
                                          f"{frappe.db.get_value(STM, SX, 'branch')} {frappe.db.get_value(STM, SY, 'branch')}"))
    FX, FY = frappe.db.get_value(STM, SX, "pdf_file"), frappe.db.get_value(STM, SY, "pdf_file")
    def pdf_ok():
        f = frappe.get_doc("File", FX)
        content = f.get_content()
        ok = (f.is_private and f.attached_to_doctype == STM and f.attached_to_name == SX and content[:4] == b"%PDF"
              and hashlib.sha256(content).hexdigest() == frappe.db.get_value(STM, SX, "pdf_sha256") and f.file_url == frappe.db.get_value(STM, SX, "pdf"))
        return ok, f"{f.file_url} private={f.is_private} {f.attached_to_doctype} {len(content)} bytes source={frappe.db.get_value(STM, SX, 'detail_source')}"
    check("pdf_private_and_attached_to_its_own_statement", pdf_ok)
    check("nothing_queued_before_approval", lambda: (not frappe.get_all(PWA, filters={"paris_statement": ["in", [SX, SY, SZ]]}), ""))
    check("owner_alerted_of_the_draft", lambda: bool(frappe.get_all("Notification Log", filters={"for_user": OWNER, "subject": ["like", f"%{B1}%"]}, limit=1)))
    # ---------------------------------------------------------------- who reads what
    get_doc = lambda dt, n: frappe.client.get(dt, n)
    check("accountant_reads_every_statement", lambda: as_user(U["acc"], lambda: len(frappe.get_list(STM, filters={"batch": B1})) == 3))
    check("manager_reads_own_branch_customer", lambda: as_user(U["mgr_a"], lambda: get_doc(STM, SX)["customer"] == X))
    check("manager_refused_customer_without_branch", lambda: as_user(U["mgr_a"], lambda: refused(lambda: get_doc(STM, SY))))
    check("manager_list_has_own_branch_only", lambda: as_user(U["mgr_a"], lambda: (lambda n: (n == [SX], str(n)))(frappe.get_list(STM, filters={"batch": B1}, pluck="name"))))
    check("other_branch_manager_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: get_doc(STM, SX))))
    check("other_branch_manager_list_empty", lambda: as_user(U["mgr_b"], lambda: not frappe.get_list(STM, filters={"batch": B1})))
    check("manager_never_reads_a_batch", lambda: as_user(U["mgr_a"], lambda: refused(lambda: get_doc(BATCH, B1))))
    check("cashier_refused_statement", lambda: as_user(U["cashier"], lambda: refused(lambda: get_doc(STM, SX))))
    check("cashier_list_empty", lambda: as_user(U["cashier"], lambda: none_listed(lambda: frappe.get_list(STM))))
    fread = lambda u, f: frappe.has_permission("File", "read", doc=frappe.get_doc("File", f), user=u)
    check("manager_reads_own_branch_pdf", lambda: fread(U["mgr_a"], FX))
    check("other_branch_manager_refused_pdf", lambda: not fread(U["mgr_b"], FX))
    check("manager_refused_pdf_of_customer_without_branch", lambda: not fread(U["mgr_a"], FY))
    check("cashier_refused_pdf", lambda: not fread(U["cashier"], FX))
    check("other_branch_manager_cannot_list_the_pdf", lambda: as_user(U["mgr_b"], lambda: none_listed(lambda: frappe.get_list("File", filters={"name": FX}))))
    check("cashier_cannot_list_the_pdf", lambda: as_user(U["cashier"], lambda: none_listed(lambda: frappe.get_list("File", filters={"attached_to_doctype": STM}))))
    # ---------------------------------------------------------------- nothing is edited, created or deleted by hand (draft too)
    check("statement_figure_edit_refused_administrator", lambda: refused(lambda: frappe.client.set_value(STM, SX, "closing_balance", 1), "STATEMENT_LOCKED"))
    check("statement_pdf_repoint_refused", lambda: refused(lambda: frappe.client.set_value(STM, SX, "pdf_file", FY), "STATEMENT_LOCKED"))
    check("statement_client_insert_refused", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.insert(
        {"doctype": STM, "batch": B1, "customer": Y, "closing_balance": 1}))))
    def admin_insert():
        d = frappe.get_doc({"doctype": STM, "batch": B1, "customer": Y, "closing_balance": 1, "period_from": P_FROM, "period_to": P_TO})
        return refused(lambda: d.insert(ignore_permissions=True), "STATEMENT_LOCKED")
    check("statement_insert_refused_even_administrator", admin_insert)
    check("statement_delete_refused", lambda: refused(lambda: frappe.delete_doc(STM, SX), "STATEMENT_LOCKED"))
    check("batch_delete_refused", lambda: refused(lambda: frappe.delete_doc(BATCH, B1), "STATEMENT_LOCKED"))
    check("batch_status_direct_write_refused", lambda: refused(lambda: frappe.client.set_value(BATCH, B1, "status", "Approved"), "STATEMENT_LOCKED"))
    check("statement_rename_refused", lambda: (lambda r: (r[0] and frappe.db.exists(STM, SX), r[1]))(raises(lambda: frappe.rename_doc(STM, SX, SX + "-X"))))
    check("pdf_file_delete_refused", lambda: refused(lambda: frappe.delete_doc("File", FX), "STATEMENT_LOCKED"))
    def file_repoint():
        f = frappe.get_doc("File", FY)
        f.attached_to_name = SX
        return refused(lambda: f.save(ignore_permissions=True), "STATEMENT_LOCKED")
    check("pdf_file_repoint_to_another_statement_refused", file_repoint)
    todo = frappe.get_doc({"doctype": "ToDo", "description": f"TEST F11 {TAG}"}).insert(ignore_permissions=True).name
    def url_copy():
        f = frappe.get_doc({"doctype": "File", "file_url": frappe.db.get_value("File", FX, "file_url"), "is_private": 1, "attached_to_doctype": "ToDo",
                            "attached_to_name": todo, "file_name": "copy.pdf"})
        return refused(lambda: f.insert(ignore_permissions=True), "STATEMENT_LOCKED")
    check("pdf_url_copied_to_another_document_refused", url_copy)
    def ordinary_file():
        f = frappe.get_doc({"doctype": "File", "file_name": f"f11-{TAG}.txt", "content": "TEST", "is_private": 1, "attached_to_doctype": "ToDo",
                            "attached_to_name": todo})
        f.insert(ignore_permissions=True)
        return bool(f.name), f.file_url
    check("ordinary_private_file_still_allowed_positive_control", ordinary_file)
    frappe.db.commit()
    # ---------------------------------------------------------------- approval
    appr = lambda u, b: as_user(u, lambda: S.approve_batch(b, note=f"TEST F11 approve {TAG}"))
    check("accountant_refused_approve", lambda: refused(lambda: appr(U["acc"], B1), "NOT_ALLOWED"))
    check("manager_refused_approve", lambda: refused(lambda: appr(U["mgr_a"], B1), "NOT_ALLOWED"))
    make_payment(INVY, 2, round(RATE / 2, 2))          # the ledger moves inside the period after the batch was made
    frappe.db.commit()
    check("stale_batch_not_approved", lambda: (lambda r: (r[0] and frappe.db.get_value(BATCH, B1, "status") == "Draft", r[1]))(
        raises(lambda: appr(OWNER, B1), "STALE")))
    frappe.db.rollback()
    r2 = gen(U["acc"])
    B2 = r2["batch"]
    check("regeneration_makes_a_new_batch_and_supersedes_the_draft", lambda: (B2 != B1 and frappe.db.get_value(BATCH, B1, "status") == "Superseded"
                                                                               and frappe.db.get_value(STM, SX, "status") == "Superseded", str(r2)))
    check("superseded_batch_not_approved", lambda: raises(lambda: appr(OWNER, B1), "NOT_DRAFT"))
    frappe.db.rollback()
    S2X, S2Y, S2Z = stm_of(B2, X), stm_of(B2, Y), stm_of(B2, Z)
    check("regenerated_figures_follow_the_ledger", lambda: (lambda c: (abs(c - (RATE - round(RATE / 2, 2))) < 0.01, str(c)))(flt(frappe.db.get_value(STM, S2Y, "closing_balance"))))
    res = appr(OWNER, B2)
    frappe.db.commit()
    _info(f"approved {B2}: {res}")
    check("owner_approves", lambda: (frappe.db.get_value(BATCH, B2, "status") == "Approved" and frappe.db.get_value(STM, S2X, "status") == "Approved"
                                     and frappe.db.get_value(BATCH, B2, "approved_by") == OWNER, str(res)))
    MX, MY = frappe.db.get_value(STM, S2X, "whatsapp_message"), frappe.db.get_value(STM, S2Y, "whatsapp_message")
    def msg_x():
        m = frappe.get_doc(PWA, MX)
        att = frappe.get_all("File", filters={"attached_to_doctype": PWA, "attached_to_name": MX}, pluck="name")
        ok = (m.status == "Pending" and m.paris_customer == X and m.paris_statement == S2X and m.phone == "+201001112233" and bool(att)
              and all(frappe.db.get_value("File", a, "file_url") == m.paris_attachment and frappe.db.get_value("File", a, "is_private") == 1 for a in att)
              and file_sha(att[0]) == frappe.db.get_value(STM, S2X, "pdf_sha256"))
        return ok, f"{m.status} {m.phone} {m.paris_customer} files={att}"
    check("message_carries_own_phone_and_own_pdf", msg_x)
    check("message_y_own_phone", lambda: frappe.db.get_value(PWA, MY, ["phone", "paris_customer"]) == ("01002223344", Y))
    check("no_message_without_a_phone", lambda: (not frappe.db.get_value(STM, S2Z, "whatsapp_message") and not frappe.get_all(PWA, filters={"paris_customer": Z}), ""))
    check("messages_pending_never_sent", lambda: {m.status for m in frappe.get_all(PWA, filters={"paris_statement": ["in", [S2X, S2Y]]}, fields=["status"])} == {"Pending"})
    def no_figures_in_text():
        t = frappe.db.get_value(PWA, MX, "message") or ""
        amounts = [f"{flt(frappe.db.get_value(STM, S2X, f)):,.2f}" for f in ("closing_balance", "overdue_amount")]
        return "كشف حساب" in t and not any(a in t for a in amounts), t[:120]
    check("message_text_has_no_figures", no_figures_in_text)
    check("approval_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_name": B2, "event": "statement_batch_approved"}, limit=1)))
    # ---------------------------------------------------------------- after approval: nothing changes
    check("approve_twice_refused", lambda: raises(lambda: appr(OWNER, B2), "NOT_DRAFT"))
    frappe.db.rollback()
    check("approved_figure_edit_refused_administrator", lambda: refused(lambda: frappe.client.set_value(STM, S2X, "overdue_amount", 0), "STATEMENT_LOCKED"))
    check("approved_batch_back_to_draft_refused", lambda: refused(lambda: frappe.client.set_value(BATCH, B2, "status", "Draft"), "STATEMENT_LOCKED"))
    check("approved_message_link_repoint_refused", lambda: refused(lambda: frappe.client.set_value(STM, S2X, "whatsapp_message", MY), "STATEMENT_LOCKED"))
    for who in ("acc", "Administrator"):
        u = U.get(who, who)
        check(f"message_x_pointed_to_y_statement_refused_{who}", lambda u=u: as_user(u, lambda: refused(lambda: frappe.client.set_value(PWA, MX, "paris_statement", S2Y), "STATEMENT_LOCKED")))
        check(f"message_x_given_y_pdf_refused_{who}", lambda u=u: as_user(u, lambda: refused(lambda: frappe.client.set_value(PWA, MX, "paris_attachment", frappe.db.get_value(PWA, MY, "paris_attachment")), "STATEMENT_LOCKED")))
        check(f"message_x_phone_change_refused_{who}", lambda u=u: as_user(u, lambda: refused(lambda: frappe.client.set_value(PWA, MX, "phone", "01009999999"), "STATEMENT_LOCKED")))
        check(f"message_x_marked_sent_refused_{who}", lambda u=u: as_user(u, lambda: refused(lambda: frappe.client.set_value(PWA, MX, "status", "Sent"), "STATEMENT_LOCKED")))
    def attach_to_x_message():
        # a real PDF (Y's own statement): Frappe parses a PDF before any hook, so a fake one is refused by Frappe and proves nothing about the guard
        f = frappe.get_doc({"doctype": "File", "file_name": f"f11-extra-{TAG}.pdf", "content": frappe.get_doc("File", frappe.db.get_value(STM, S2Y, "pdf_file")).get_content(),
                            "is_private": 1, "attached_to_doctype": PWA, "attached_to_name": MX})
        return refused(lambda: f.insert(ignore_permissions=True), "STATEMENT_LOCKED")
    check("new_file_on_x_message_refused", attach_to_x_message)
    def y_file_to_x_message():
        fy = frappe.get_all("File", filters={"attached_to_doctype": PWA, "attached_to_name": MY}, pluck="name")[0]
        f = frappe.get_doc("File", fy)
        f.attached_to_name = MX
        return refused(lambda: f.save(ignore_permissions=True), "STATEMENT_LOCKED")
    check("y_pdf_moved_to_x_message_refused", y_file_to_x_message)
    check("y_statement_pdf_moved_to_x_message_refused", lambda: (lambda f: refused(lambda: (f.update({"attached_to_doctype": PWA, "attached_to_name": MX}), f.save(ignore_permissions=True)), "STATEMENT_LOCKED"))(
        frappe.get_doc("File", frappe.db.get_value(STM, S2Y, "pdf_file"))))
    check("message_delete_refused", lambda: refused(lambda: frappe.delete_doc(PWA, MX), "STATEMENT_LOCKED"))
    def fake_statement_message():
        m = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": "01000000000", "paris_statement": S2X, "paris_customer": X, "message": "fake"})
        return refused(lambda: m.insert(ignore_permissions=True), "STATEMENT_LOCKED")
    check("forged_statement_message_refused", fake_statement_message)
    def ordinary_message():
        m = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": "01000000000", "customer_name": "TEST", "message": f"TEST F11 {TAG}"})
        m.flags.ignore_mandatory = True          # as the server's own non-invoice messages (owner alerts) are queued: sales_invoice is mandatory on the form
        m.insert(ignore_permissions=True)
        return bool(m.name)
    check("ordinary_message_still_allowed_positive_control", ordinary_message)
    check("message_hidden_from_other_branch_manager", lambda: as_user(U["mgr_b"], lambda: refused(lambda: get_doc(PWA, MX))))
    check("message_pdf_readable_by_accountant", lambda: fread(U["acc"], frappe.get_all("File", filters={"attached_to_doctype": PWA, "attached_to_name": MX}, pluck="name")[0]))
    check("message_pdf_refused_to_cashier", lambda: not fread(U["cashier"], frappe.get_all("File", filters={"attached_to_doctype": PWA, "attached_to_name": MX}, pluck="name")[0]))
    frappe.db.commit()
    # ---------------------------------------------------------------- the owner's settings and the customer flag
    check("system_manager_cannot_change_statement_settings", lambda: refused(lambda: save_settings(U["sysmgr"], statement_day=5), "OWNER_ONLY"))
    check("accountant_cannot_change_statement_group", lambda: refused(lambda: save_settings(U["acc"], statement_customer_group=base.customer_group), "OWNER_ONLY"))
    check("owner_day_out_of_range_refused", lambda: raises(lambda: save_settings(OWNER, statement_day=31), "BAD_PAYLOAD"))
    check("owner_changes_the_day_with_a_reason", lambda: (save_settings(OWNER, statement_day=3), S.settings().day == 3)[1])
    check("owner_settings_change_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"reference_doctype": "PARIS Settings", "event": "statement_settings_change"}, limit=1)))
    def no_new_reason():
        def go():
            s = frappe.get_single("PARIS Settings")
            s.statement_day = 4
            s.save(ignore_permissions=True)
        return raises(lambda: as_user(OWNER, go), "REASON")
    check("owner_change_without_a_new_reason_refused", no_new_reason)
    def acc_flags():
        d = frappe.get_doc("Customer", V)
        d.paris_monthly_statement = "Never"
        return as_user(U["acc"], lambda: refused(lambda: d.save(ignore_permissions=True), "OWNER_ONLY"))
    check("customer_flag_owner_only", acc_flags)
    check("customer_flag_set_by_owner_positive_control", lambda: frappe.db.get_value("Customer", Z, "paris_monthly_statement") == "Always")
    frappe.db.commit()
    # ---------------------------------------------------------------- the scheduler
    # the run date: today (or three days back at the month's end: the day is 1 to 28); "Last 30 days" so the period holds this run's invoices
    first = getdate(TODAY) if getdate(TODAY).day <= 28 else getdate(add_days(TODAY, -3))
    set_setting("statement_day", first.day)
    set_setting("statement_period", "Last 30 days")
    check("schedule_not_on_another_day", lambda: (lambda r: (not r.get("batch"), str(r)))(S.run_schedule(add_days(first, 1))))
    set_setting("statements_enabled", 0)
    check("schedule_off_does_nothing", lambda: (lambda r: (not r.get("batch"), str(r)))(S.run_schedule(first)))
    set_setting("statements_enabled", 1)
    rs = S.run_schedule(first)
    frappe.db.commit()
    BS = rs.get("batch")
    check("schedule_makes_a_draft_on_its_day", lambda: (bool(BS) and frappe.db.get_value(BATCH, BS, "status") == "Draft"
                                                        and frappe.db.get_value(BATCH, BS, "generated_via") == "Scheduler", str(rs)))
    check("schedule_queues_no_customer_message", lambda: not frappe.get_all(PWA, filters={"paris_statement": ["in", frappe.get_all(STM, filters={"batch": BS}, pluck="name") or ["-"]]}))
    check("schedule_once_per_period", lambda: (lambda r: (not r.get("batch"), str(r)))(S.run_schedule(first)))
    check("schedule_owner_whatsapp_pending_without_customer_data", lambda: (lambda m: (bool(m) and m.status == "Pending" and not m.paris_statement, str(m)))(
        frappe.db.get_value(PWA, rs.get("owner_message"), ["status", "paris_statement", "message"], as_dict=True) if rs.get("owner_message") else None))
    # ---------------------------------------------------------------- D-097: the owner's per-person rules
    rules = []
    try:
        rules.append(owner_rule(OWNER, U["accu"], "STM-VIEW", "Block"))
        rules.append(owner_rule(OWNER, U["acc"], "STM-APPROVE", "Grant"))
        rules.append(owner_rule(OWNER, U["mgr_a"], "STM-GENERATE", "Grant"))
        rules.append(owner_rule(OWNER, U["accu"], "STM-GENERATE", "Ask"))
        frappe.db.commit()
        check("rule_block_hides_statements_from_a_default_role", lambda: as_user(U["accu"], lambda: none_listed(lambda: frappe.get_list(STM))))
        check("rule_block_refuses_the_pdf", lambda: not fread(U["accu"], frappe.db.get_value(STM, S2X, "pdf_file")))
        check("rule_never_opens_other_branches", lambda: refused(lambda: gen(U["mgr_a"]), "NOT_YOUR_BRANCH"))
        frappe.flags.in_test = True
        try:
            check("rule_ask_refuses_and_says_so", lambda: refused(lambda: gen(U["accu"]), "ASK_OWNER"))
            PR.flush_asks()
            audit_log.flush_deferred()
            check("rule_ask_alerts_the_owner", lambda: bool(frappe.get_all("Notification Log", filters={"for_user": OWNER, "subject": ["like", f"%{U['accu']}%STM-GENERATE%"]}, limit=1)))
        finally:
            frappe.flags.in_test = False
        B4 = gen(U["acc"])["batch"]
        frappe.db.commit()
        check("four_eyes_granted_approver_not_his_own_batch", lambda: refused(lambda: appr(U["acc"], B4), "FOUR_EYES"))
        frappe.db.rollback()
        check("granted_approver_approves_the_scheduler_batch", lambda: (lambda r: (frappe.db.get_value(BATCH, BS, "status") == "Approved", str(r)))(appr(U["acc"], BS)))
        frappe.db.commit()
    finally:
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()
    # ---------------------------------------------------------------- D-036 and the owner's step-up
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            set_setting("owner_account", U["owner_t"])
        OWN = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(OWN))
        check("d036_system_manager_refused_statement", lambda: as_user(U["sysmgr"], lambda: refused(lambda: get_doc(STM, S2X))))
        check("d036_system_manager_list_empty", lambda: as_user(U["sysmgr"], lambda: none_listed(lambda: frappe.get_list(STM))))
        check("d036_system_manager_refused_pdf", lambda: not fread(U["sysmgr"], frappe.db.get_value(STM, S2X, "pdf_file")))
        check("d036_system_manager_refused_generate", lambda: refused(lambda: gen(U["sysmgr"])))
        url = frappe.db.get_value(STM, S2X, "pdf")
        check("d036_administrator_refused_statement_route", lambda: refused(lambda: S.refuse_request("Administrator", f"/api/resource/{STM}/{S2X}", {})))
        check("d036_administrator_refused_batch_by_cmd", lambda: refused(lambda: S.refuse_request("Administrator", "/api/method/frappe.client.get", {"doctype": BATCH, "name": B2})))
        check("d036_administrator_refused_pdf_route", lambda: refused(lambda: S.refuse_request("Administrator", url, {})))
        check("d036_administrator_other_route_positive_control", lambda: (S.refuse_request("Administrator", "/api/resource/ToDo", {}) is None, ""))
        check("d036_owner_route_positive_control", lambda: (S.refuse_request(OWN, f"/api/resource/{STM}/{S2X}", {}) is None, ""))
        check("d036_owner_reads_positive_control", lambda: as_user(OWN, lambda: get_doc(STM, S2X)["customer"] == X))
        def api_key_approval():
            frappe.local.request = frappe._dict(method="POST", path="/api/method/paris_erp.statements.approve_batch", headers={"Authorization": "token f11:x"})
            try:
                return as_user(OWN, lambda: refused(lambda: S.approve_batch(B4, note="TEST api key")))
            finally:
                frappe.local.request = None
        check("owner_approval_needs_his_own_session", lambda: (lambda r: (r[0] and frappe.db.get_value(BATCH, B4, "status") == "Draft", r[1]))(api_key_approval()))
        frappe.db.rollback()
        check("owner_approves_in_his_session_positive_control", lambda: (as_user(OWN, lambda: S.approve_batch(B4, note="TEST owner")), frappe.db.get_value(BATCH, B4, "status") == "Approved")[1])
        frappe.db.commit()
    finally:
        if not had_owner:
            set_setting("owner_account", None)
        for f, v in had.items():
            if v not in (None, ""):
                set_setting(f, v)
        frappe.db.commit()


TODAY = ITEM = RATE = None
try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f11_runtime", "exec"), {"__name__": "__paris_f11__"})

print("INFO paris_f11 end of script", flush=True)
