"""PAI-3b (D-136, queue PAI-3) on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with
random passwords, TEST branches, items, customers and a supplier made here; only CHECK / INFO lines are printed; an unexpected error prints a FAIL
line, never a traceback). Written before the code.
The four new fixed questions of "اسأل باريس" and the period of the old best / slowest sellers question:
- customer_statement: figures equal an independent read of the customer's GL rows for the period (opening, invoices, closing) and of the open
  invoice past its due date; no phone in the answer; a name that fits two customers lists their codes, a name that fits none says so; a branch
  manager granted ASK-VIEW for branch A sees a customer sold in A, never one sold in B (the same "not found" answer: no existence leak);
  a statement reader's own gate (STM-VIEW) and the fixed refusals hold (cashier, Guest, Administrator / non-owner System Manager once an owner is
  designated, D-036); a party on another question and a bad party are refused (417).
- supplier_statement: figures equal an independent read of the supplier's GL rows and of his overdue purchase invoices; for the owner and a
  chain-wide cost reader granted ASK-VIEW (an accountant); a branch manager (granted), a cashier, Administrator, a non-owner System Manager and
  Guest are refused.
- no_sales: the items with stock in branch A and no sale in the period equal an independent read of Bin and of the period's invoice rows; the
  sold item is not listed; pieces only; the granted manager sees A only (B refused; "all my branches" never shows B's item).
- top_sellers with a period: today's pieces of branch A equal an independent read; a period the question does not take is refused (417).
- salesperson_target: each salesperson's pieces and target equal an independent read of the invoice rows and PARIS Sales Target; branch A's
  manager never sees branch B's salesperson; values only when the feature shows them; no commission.
- The AI layer (Gemini MOCKED by a recorder: nothing leaves the machine) never sends a customer's or a supplier's name or phone, even when the
  question names them, and never the four new questions.
- Every answer writes nothing.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets
import uuid

import frappe
from frappe.utils import add_days, flt

SYS = "paris_pai3b"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
PHONE_C = "0109" + str(1000000 + secrets.randbelow(8999999))
PHONE_S = "0112" + str(1000000 + secrets.randbelow(8999999))
WHY = f"TEST PAI3B monthly target set for the runtime run {TAG} (fake data only)"
COUNTED = ("Sales Invoice", "Purchase Invoice", "Payment Entry", "Journal Entry", "Stock Entry", "PARIS Sales Target", "PARIS Customer Statement",
           "PARIS WhatsApp Message", "Customer", "Supplier", "Sales Person", "PARIS Permission Rule")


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
        frappe.db.rollback()
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return False, "not a PermissionError: " + _err(e)
    frappe.db.rollback()
    return False, "not refused"


def invalid(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return False, "a PermissionError: " + _err(e)
    except frappe.ValidationError as e:
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return False, "not a ValidationError: " + _err(e)
    frappe.db.rollback()
    return False, "accepted"


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    frappe.local.message_log = []
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()
        frappe.local.form_dict = frappe._dict()


def make_user(key, roles):
    email = f"pai3b.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PAI3B {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    parent = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 1}, pluck="name", order_by="lft asc", limit=1)[0]
    return frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"TEST PAI3B {key} {TAG}", "company": COMPANY, "parent_warehouse": parent,
                           "is_group": 0}).insert(ignore_permissions=True).name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST PAI3B {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST PAI3B ask paris profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, rate, warehouse, qty, cost, stock=True):
    base = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
    code = f"TEST-PAI3B-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST PAI3B {key} {TAG}", "item_group": base.item_group,
                    "stock_uom": base.stock_uom, "is_stock_item": 1 if stock else 0, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)
    if rate:
        frappe.get_doc({"doctype": "Item Price", "price_list": "TEST RETAIL", "item_code": code, "price_list_rate": rate}).insert(ignore_permissions=True)
    if stock and qty:
        cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
        se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                             "items": [{"item_code": code, "qty": qty, "t_warehouse": warehouse, "basic_rate": cost, "cost_center": cc}]})
        se.insert(ignore_permissions=True)
        se.submit()
    return code


def make_customer(name, phone=None):
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    d = {"doctype": "Customer", "customer_name": name, "customer_type": "Company", "customer_group": base.customer_group, "territory": base.territory}
    if phone:
        d["mobile_no"] = phone
    return frappe.get_doc(d).insert(ignore_permissions=True).name


def make_supplier(name, phone=None):
    grp = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    d = {"doctype": "Supplier", "supplier_name": name, "supplier_group": grp, "supplier_type": "Company"}
    if phone:
        d["mobile_no"] = phone
    return frappe.get_doc(d).insert(ignore_permissions=True).name


def make_invoice(customer, item, rate, qty, posting, due, profile):
    """A wholesale (desk) invoice of the customer in a branch (its POS Profile): the F11 statement pattern."""
    from paris_erp import pos_guard
    d = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": customer, "set_posting_time": 1, "posting_date": posting,
                        "due_date": due, "selling_price_list": "TEST RETAIL", "pos_profile": profile, "is_pos": 0, "update_stock": 0,
                        "items": [{"item_code": item, "qty": qty, "rate": rate, "price_list_rate": rate}]})
    with pos_guard.cashier_api():
        d.insert(ignore_permissions=True)
        d.submit()
    return d.name


def pay(doctype, invoice, posting, amount):
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    pe = get_payment_entry(doctype, invoice)
    pe.posting_date = posting
    pe.reference_no, pe.reference_date = f"PAI3B-{TAG}-{secrets.token_hex(2)}", posting
    pe.paid_amount = pe.received_amount = flt(amount)
    pe.base_paid_amount = pe.base_received_amount = flt(amount)
    for ref in pe.references:
        ref.allocated_amount = flt(amount)
    pe.flags.ignore_permissions = True
    pe.insert()
    pe.submit()
    return pe.name


def make_purchase_invoice(supplier, item, amount, posting, due):
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    exp = frappe.get_cached_value("Company", COMPANY, "default_expense_account")
    season = (frappe.get_all("PARIS Season", filters={"enabled": 1}, pluck="name", order_by="name asc", limit=1) or [None])[0]
    for _i in range(40):          # a purchase line needs a season (D-079): a TEST one when the site has none
        if season:
            break
        y = 2050 + secrets.randbelow(49)
        if not frappe.db.exists("PARIS Season", f"Summer {y}"):
            season = frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": y, "season_name": f"Summer {y}",
                                     "start_date": str(add_days(posting, -60)), "end_date": str(add_days(posting, 60)),
                                     "enabled": 1}).insert(ignore_permissions=True).name
    pi = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": supplier, "company": COMPANY, "set_posting_time": 1, "posting_date": posting,
                         "due_date": due, "bill_no": f"TEST-PAI3B-{TAG}-{secrets.token_hex(3)}", "update_stock": 0,
                         "items": [{"item_code": item, "qty": 1, "rate": amount, "expense_account": exp, "cost_center": cc, "paris_season": season}]})
    pi.flags.ignore_permissions = True
    pi.insert()
    pi.submit()
    return pi.name


def sell(cashier, profile, lines, sp):
    """A sale through the cashier API in a shift of its own (opened, sold, closed)."""
    from paris_erp.api import pos as POS
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": frappe.utils.getdate(frappe.utils.nowdate()),
                         "company": COMPANY, "pos_profile": profile, "user": cashier, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    frappe.db.commit()
    amount = 0.0
    items = []
    for code, qty in lines:
        rate = flt(frappe.db.get_value("Item Price", {"price_list": "TEST RETAIL", "item_code": code}, "price_list_rate"))
        amount += rate * qty
        items.append({"item_code": code, "qty": qty, "discount_percentage": 0, "sales_person": sp})
    payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": profile, "items": items, "sales_person": sp,
               "payments": [{"mode_of_payment": "Cash", "amount": flt(amount, 2)}]}
    inv = as_user(cashier, lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]
    frappe.db.commit()
    total = flt(frappe.db.get_value("Sales Invoice", inv, "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", inv, "grand_total"))
    as_user(cashier, lambda: POS.close_shift(profile, counted=json.dumps({"Cash": flt(500 + total, 2)})))
    frappe.db.commit()
    return inv


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST PAI3B rule for run {TAG} ({decision})"})
        r.insert(ignore_permissions=True)
        return r.name
    name = as_user(owner_user, mk)
    frappe.db.commit()
    return name


def counts():
    return [frappe.db.count(dt) for dt in COUNTED]


def gl_party(party_type, party, start, end):
    """Independent read: (opening, invoices, closing) of a party's ledger; customer = debit - credit, supplier = credit - debit."""
    sign = 1 if party_type == "Customer" else -1
    inv_dt = "Sales Invoice" if party_type == "Customer" else "Purchase Invoice"
    rows = frappe.db.sql("""select ge.posting_date, ge.voucher_type, ge.voucher_no, ge.debit, ge.credit from `tabGL Entry` ge
                            where ge.party_type = %s and ge.party = %s and ge.is_cancelled = 0 and ge.posting_date <= %s""",
                         (party_type, party, end), as_dict=True)
    rets = set(frappe.get_all(inv_dt, filters={"is_return": 1, "docstatus": 1}, pluck="name"))
    opening = sum(sign * (flt(r.debit) - flt(r.credit)) for r in rows if r.posting_date < start)
    invoices = sum((flt(r.debit) if sign == 1 else flt(r.credit)) for r in rows
                   if r.posting_date >= start and r.voucher_type == inv_dt and r.voucher_no not in rets)
    closing = sum(sign * (flt(r.debit) - flt(r.credit)) for r in rows)
    return round(opening, 2), round(invoices, 2), round(closing, 2)


def overdue_of(doctype, party_field, party, as_of):
    v = frappe.db.sql(f"""select coalesce(sum(outstanding_amount), 0) from `tab{doctype}` where docstatus = 1 and {party_field} = %s
                          and is_return = 0 and outstanding_amount > 0 and due_date < %s""", (party, as_of))[0][0]
    return round(flt(v), 2)


def pieces_in(profiles, start, end, item=None, sp=None):
    q = """select coalesce(sum(sii.qty), 0) from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
           where si.docstatus = 1 and si.is_return = 0 and si.pos_profile in %(p)s and si.posting_date between %(s)s and %(e)s"""
    args = {"p": tuple(profiles), "s": start, "e": end}
    if item:
        q += " and sii.item_code = %(i)s"
        args["i"] = item
    if sp:
        q += " and sii.paris_sales_person = %(sp)s"
        args["sp"] = sp
    return flt(frappe.db.sql(q, args)[0][0])


def figs(a):
    return {f["label"]: f["value"] for f in a["figures"]}


def run():
    from paris_erp import ask as A
    from paris_erp import ask_ai as AI
    from paris_erp import ask_logic as L
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import sales_team as T
    TODAY = clock.today()
    frappe.set_user("Administrator")
    walkin = make_customer(f"TEST PAI3B walk-in {TAG}")
    U = {"mgr": make_user("mgr", ["PARIS Branch Manager"]), "acc": make_user("acc", ["Accounts Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "cashier_b": make_user("cashb", ["PARIS Cashier"]), "plain": make_user("plain", []), "sysmgr": make_user("sys", ["System Manager"]),
         "owner_t": make_user("ownr", ["System Manager"])}
    WA, WB = make_warehouse("A"), make_warehouse("B")
    PA = make_profile("A", WA, [U["cashier"], U["mgr"]], walkin)
    PB = make_profile("B", WB, [U["cashier_b"], U["mgr"]], walkin)
    LA = frappe.db.get_value("Warehouse", WA, "warehouse_name")
    LB = frappe.db.get_value("Warehouse", WB, "warehouse_name")
    I1 = make_item("SOLD", 100, WA, 10, 40)            # sold in A
    I2 = make_item("IDLE", 80, WA, 6, 30)              # stock in A, never sold
    I3 = make_item("BIDLE", 70, WB, 4, 30)             # stock in B: sold once by B's salesperson below
    I4 = make_item("BSTILL", 60, WB, 3, 30)            # stock in B, never sold
    SVC = make_item("SVC", 0, None, 0, 0, stock=False)
    had_type = frappe.db.get_single_value("POS Settings", "invoice_type")
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", "Sales Invoice")
    frappe.db.commit()
    _info(f"branches A={WA} B={WB} owner={'designated' if OW.owner_account() else 'Administrator'} today={TODAY}")

    # customers and a supplier, with fake mobile numbers that must never come out
    C1 = make_customer(f"TEST PAI3B Nour {TAG}", PHONE_C)      # sold in branch A
    C2 = make_customer(f"TEST PAI3B Bahr {TAG}", PHONE_C)      # sold in branch B
    TW = f"TEST PAI3B Twin {TAG}"
    C3, C4 = make_customer(TW), make_customer(TW)
    S1 = make_supplier(f"TEST PAI3B Amal {TAG}", PHONE_S)
    frappe.db.commit()
    made = {"si": [], "pi": [], "pe": []}
    try:
        made["si"].append(make_invoice(C1, I1, 100, 3, add_days(TODAY, -10), add_days(TODAY, -5), PA))
        made["pe"].append(pay("Sales Invoice", made["si"][0], TODAY, 100))
        made["si"].append(make_invoice(C2, I3, 50, 3, TODAY, add_days(TODAY, 30), PB))
        made["pi"].append(make_purchase_invoice(S1, SVC, 700, add_days(TODAY, -10), add_days(TODAY, -3)))
        made["pi"].append(make_purchase_invoice(S1, SVC, 450, TODAY, add_days(TODAY, 3)))
        made["pe"].append(pay("Purchase Invoice", made["pi"][0], TODAY, 200))
        frappe.db.commit()
        check("setup_ledger_documents", lambda: (len(made["si"]) == 2 and len(made["pi"]) == 2 and len(made["pe"]) == 2, str(made)))
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_ledger_documents", False, _err(e))

    had_owner = OW.owner_account()
    rules = []
    conf = frappe.local.conf
    had_conf = {k: conf.get(k) for k in ("paris_gemini_api_key", "paris_gemini_model")}
    had_switch = frappe.db.get_single_value("PARIS Settings", "ask_ai_enabled")
    real_post = AI._post
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        OWNER = OW.owner_account()
        check("owner_designated_for_this_block", lambda: (bool(OWNER), ""))

        # ---------------------------------------------------------------- salespeople, targets and sales (F5's own actions)
        SPA, SPB = None, None
        try:
            SPA = as_user(U["mgr"], lambda: T.save_sales_person(f"PAI3B Mona {TAG}", WA))["name"]
            SPB = as_user(U["mgr"], lambda: T.save_sales_person(f"PAI3B Huda {TAG}", WB))["name"]
            month = str(TODAY)[:7]
            as_user(U["mgr"], lambda: T.set_target(SPA, month, 10, WHY, target_value=1000))
            as_user(U["mgr"], lambda: T.set_target(SPB, month, 5, WHY))
            frappe.db.commit()
            sell(U["cashier"], PA, [(I1, 2)], SPA)
            sell(U["cashier_b"], PB, [(I3, 1)], SPB)
            check("setup_salespeople_targets_and_sales", lambda: (True, f"{SPA} {SPB}"))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _out("setup_salespeople_targets_and_sales", False, _err(e))

        # ---------------------------------------------------------------- grants: branch manager A only, accountant chain-wide
        rules.append(rule(OWNER, U["mgr"], "ASK-VIEW", "Grant", WA))
        rules.append(rule(OWNER, U["acc"], "ASK-VIEW", "Grant"))
        c0 = counts()

        # ---------------------------------------------------------------- the list
        qs = as_user(OWNER, A.questions)
        check("owner_questions_include_the_four", lambda: ({"customer_statement", "supplier_statement", "no_sales", "salesperson_target"}
                                                           <= {q["id"] for q in qs} and [q["id"] for q in qs] == list(L.IDS), str([q["id"] for q in qs][-5:])))
        check("questions_shape_unchanged", lambda: (all(set(q) == {"id", "title", "needs_branch"} for q in qs), ""))

        # ---------------------------------------------------------------- customer statement
        def cust_owner(period):
            start, end = L.period_span(period, TODAY)
            a = as_user(OWNER, lambda: A.answer("customer_statement", party=C1, period=period))
            f = figs(a)
            op, inv, cl = gl_party("Customer", C1, start, end)
            od = min(overdue_of("Sales Invoice", "customer", C1, end), max(cl, 0))
            want = {"رصيد أول المدة": L.format_money(op), "الفواتير": L.format_money(inv), "الرصيد آخر المدة": L.format_money(cl)}
            ok = all(f.get(k) == v for k, v in want.items()) and f.get("العميل") == frappe.db.get_value("Customer", C1, "customer_name")
            ok = ok and (f.get("منه متأخر عن ميعاده") == L.format_money(od) if od else "منه متأخر عن ميعاده" not in f) and L.text_matches_figures(a)
            return ok, f"want {want} od={od} got {f}"
        for period in ("month", "90d", "year"):
            check(f"customer_statement_{period}_equals_independent_gl_read", lambda period=period: cust_owner(period))
        check("customer_statement_closing_is_200", lambda: (figs(as_user(OWNER, lambda: A.answer("customer_statement", party=C1)))
                                                            .get("الرصيد آخر المدة") == L.format_money(200), ""))
        check("customer_statement_by_exact_name", lambda: (figs(as_user(OWNER, lambda: A.answer("customer_statement", party=f"TEST PAI3B Nour {TAG}")))
                                                          .get("العميل") == f"TEST PAI3B Nour {TAG}", ""))

        def no_phone(user, qid, party, branch=None):
            a = as_user(user, lambda: A.answer(qid, branch=branch, party=party))
            blob = json.dumps(a, ensure_ascii=False)
            return PHONE_C not in blob and PHONE_S not in blob and PHONE_C[-7:] not in blob and PHONE_S[-7:] not in blob, blob[:160]
        check("customer_statement_never_shows_the_phone", lambda: no_phone(OWNER, "customer_statement", C1))
        check("customer_statement_search_by_phone_finds_nothing", lambda: (lambda a: (a["figures"] == [] and "العميل" not in figs(a), a["text"]))(
            as_user(OWNER, lambda: A.answer("customer_statement", party=PHONE_C))))

        def twins():
            a = as_user(OWNER, lambda: A.answer("customer_statement", party=TW))
            vals = {f["value"] for f in a["figures"]}
            return {C3, C4} <= vals and figs(a).get("عدد العملاء") == "2" and L.text_matches_figures(a), str(a["figures"])
        check("customer_statement_two_matches_lists_codes", twins)
        check("customer_statement_no_party_prompts", lambda: (lambda a: (a["figures"] == [] and "العميل" in a["text"], a["text"]))(
            as_user(OWNER, lambda: A.answer("customer_statement"))))
        nf = as_user(OWNER, lambda: A.answer("customer_statement", party=f"NO SUCH {TAG}"))
        check("customer_statement_unknown_says_not_found", lambda: (nf["figures"] == [], nf["text"]))
        # branch isolation: the manager granted A only
        check("manager_a_customer_of_a", lambda: (figs(as_user(U["mgr"], lambda: A.answer("customer_statement", party=C1))).get("الرصيد آخر المدة")
                                                  == L.format_money(200), ""))

        def mgr_b_customer():
            a = as_user(U["mgr"], lambda: A.answer("customer_statement", party=C2))
            return a["figures"] == [] and a["text"] == nf["text"], f"{a['text']} {a['figures']}"
        check("manager_a_never_sees_customer_of_b_same_not_found", mgr_b_customer)
        check("manager_a_twins_not_listed", lambda: (lambda a: (C3 not in json.dumps(a) and C4 not in json.dumps(a), str(a["figures"])))(
            as_user(U["mgr"], lambda: A.answer("customer_statement", party=TW))))
        check("accountant_chain_sees_customer_of_b", lambda: (figs(as_user(U["acc"], lambda: A.answer("customer_statement", party=C2)))
                                                              .get("الرصيد آخر المدة") == L.format_money(gl_party("Customer", C2, TODAY, TODAY)[2]), ""))
        for who in ("cashier", "plain", "sysmgr"):
            check(f"customer_statement_refused_{who}", lambda who=who: refused(lambda: as_user(U[who], lambda: A.answer("customer_statement", party=C1))))
        check("customer_statement_refused_administrator", lambda: refused(lambda: as_user("Administrator", lambda: A.answer("customer_statement", party=C1))))
        check("customer_statement_refused_guest", lambda: refused(lambda: as_user("Guest", lambda: A.answer("customer_statement", party=C1))))

        def stm_block():
            n = rule(OWNER, U["acc"], "STM-VIEW", "Block")
            try:
                return refused(lambda: as_user(U["acc"], lambda: A.answer("customer_statement", party=C1)))
            finally:
                as_user(OWNER, lambda: frappe.delete_doc("PARIS Permission Rule", n, ignore_permissions=True))
                frappe.db.commit()
        check("customer_statement_stm_view_block_refuses", stm_block)

        # ---------------------------------------------------------------- supplier statement
        def sup(user):
            start, end = L.period_span("month", TODAY)
            a = as_user(user, lambda: A.answer("supplier_statement", party=S1))
            f = figs(a)
            op, inv, cl = gl_party("Supplier", S1, start, end)
            od = min(overdue_of("Purchase Invoice", "supplier", S1, end), max(cl, 0))
            want = {"رصيد أول المدة": L.format_money(op), "المشتريات": L.format_money(inv), "الرصيد آخر المدة": L.format_money(cl),
                    "منه متأخر عن ميعاده": L.format_money(od)}
            return all(f.get(k) == v for k, v in want.items()) and cl == 950 and od == 500 and L.text_matches_figures(a), f"want {want} got {f}"
        check("supplier_statement_owner_equals_independent_read", lambda: sup(OWNER))
        check("supplier_statement_accountant_chain_cost_reader", lambda: sup(U["acc"]))
        check("supplier_statement_never_shows_the_phone", lambda: no_phone(OWNER, "supplier_statement", S1))
        for who in ("mgr", "cashier", "plain", "sysmgr"):
            check(f"supplier_statement_refused_{who}", lambda who=who: refused(lambda: as_user(U[who], lambda: A.answer("supplier_statement", party=S1))))
        check("supplier_statement_refused_administrator", lambda: refused(lambda: as_user("Administrator", lambda: A.answer("supplier_statement", party=S1))))
        check("supplier_statement_refused_manager_without_party", lambda: refused(lambda: as_user(U["mgr"], lambda: A.answer("supplier_statement"))))

        # ---------------------------------------------------------------- bad input
        check("party_on_another_question_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer("sales_today", party=C1)), "BAD_PARTY"))
        check("party_as_list_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer("customer_statement", party=[C1])), "BAD_PARTY"))
        check("party_too_long_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer("customer_statement", party="x" * 200)), "BAD_PARTY"))
        check("period_unknown_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer("top_sellers", WA, period="decade")), "BAD_PERIOD"))
        check("period_on_question_without_one_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer("sales_today", WA, period="week")), "BAD_PERIOD"))
        check("period_as_dict_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer("no_sales", WA, period={"a": 1})), "BAD_PERIOD"))
        check("top_sellers_with_period_refused_cashier", lambda: refused(lambda: as_user(U["cashier"], lambda: A.answer("top_sellers", WA, period="week"))))

        # ---------------------------------------------------------------- top sellers with a period
        def top_today():
            a = as_user(OWNER, lambda: A.answer("top_sellers", WA, period="today"))
            want = L.format_count(pieces_in([PA], TODAY, TODAY))
            return figs(a).get("إجمالي القطع") == want and a["text"].startswith("النهارده") and L.text_matches_figures(a), f"want {want} {a['text'][:80]}"
        check("top_sellers_today_equals_independent_read", top_today)
        check("top_sellers_default_is_this_week", lambda: (as_user(OWNER, lambda: A.answer("top_sellers", WA))["text"].startswith("الأسبوع ده"), ""))

        # ---------------------------------------------------------------- items with stock and no sale
        def idle(user, branch, period="month"):
            start, end = L.period_span(period, TODAY)
            a = as_user(user, lambda: A.answer("no_sales", branch, period=period))
            bins = frappe.get_all("Bin", filters={"warehouse": branch, "actual_qty": [">", 0]}, fields=["item_code", "actual_qty"])
            sold = {r[0] for r in frappe.db.sql("""select distinct sii.item_code from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
                    where si.docstatus = 1 and si.is_return = 0 and si.pos_profile = %s and si.posting_date between %s and %s""",
                                                  (PA if branch == WA else PB, start, end))}
            idle_rows = [b for b in bins if b.item_code not in sold]
            f = figs(a)
            ok = (f.get("عدد الأصناف") == L.format_count(len(idle_rows)) and f.get("إجمالي القطع") == L.format_count(sum(flt(b.actual_qty) for b in idle_rows))
                  and "ج.م" not in json.dumps(a, ensure_ascii=False) and L.text_matches_figures(a))
            return ok, f, a
        r_idle = idle(OWNER, WA)
        check("no_sales_owner_branch_a_equals_independent_read", lambda: (r_idle[0], str(r_idle[1])))
        check("no_sales_lists_idle_not_sold", lambda: (f"TEST PAI3B IDLE {TAG}" in json.dumps(r_idle[2], ensure_ascii=False)
                                                       and f"TEST PAI3B SOLD {TAG}" not in json.dumps(r_idle[2], ensure_ascii=False), ""))
        r_idle_m = idle(U["mgr"], WA, "week")
        check("no_sales_manager_a", lambda: (r_idle_m[0], str(r_idle_m[1])))
        check("no_sales_manager_branch_b_refused", lambda: refused(lambda: as_user(U["mgr"], lambda: A.answer("no_sales", WB)), "NOT_YOUR_BRANCH"))

        def mgr_all_no_b():
            a = as_user(U["mgr"], lambda: A.answer("no_sales"))
            blob = json.dumps(a, ensure_ascii=False)
            return f"TEST PAI3B BSTILL {TAG}" not in blob and LB not in blob, blob[:160]
        check("no_sales_manager_all_never_shows_branch_b", mgr_all_no_b)
        check("no_sales_owner_branch_b_lists_its_idle_item", lambda: (f"TEST PAI3B BSTILL {TAG}" in json.dumps(
            as_user(OWNER, lambda: A.answer("no_sales", WB)), ensure_ascii=False), ""))

        # ---------------------------------------------------------------- salespeople against target
        def sp_owner(branch, sp, tp):
            a = as_user(OWNER, lambda: A.answer("salesperson_target", branch))
            start, end = L.period_span("month", TODAY)
            got = pieces_in([PA if branch == WA else PB], start, end, sp=sp)
            stored = frappe.db.get_value("PARIS Sales Target", {"sales_person": sp, "month": str(TODAY)[:7]}, "target_pieces")
            name = frappe.db.get_value("Sales Person", sp, "sales_person_name")
            pct = L.format_pct(got / stored * 100) if stored else None
            want = f"{L.format_count(got)} من {L.format_count(stored)} قطعة ({pct})"
            f = figs(a)
            return f.get(name) == want and int(stored) == tp and L.text_matches_figures(a) and "عمولة" not in a["text"], f"want {name}: {want} got {f}"
        if SPA and SPB:
            check("salesperson_target_branch_a_equals_independent_read", lambda: sp_owner(WA, SPA, 10))
            check("salesperson_target_branch_b_equals_independent_read", lambda: sp_owner(WB, SPB, 5))
            check("salesperson_target_owner_sees_value", lambda: ("ج.م" in json.dumps(as_user(OWNER, lambda: A.answer("salesperson_target", WA)),
                                                                                     ensure_ascii=False), ""))
            nb = frappe.db.get_value("Sales Person", SPB, "sales_person_name")
            check("salesperson_target_manager_a_never_sees_b", lambda: (nb not in json.dumps(as_user(U["mgr"], lambda: A.answer("salesperson_target")),
                                                                                           ensure_ascii=False), ""))
            check("salesperson_target_manager_branch_b_refused", lambda: refused(lambda: as_user(U["mgr"], lambda: A.answer("salesperson_target", WB)),
                                                                               "NOT_YOUR_BRANCH"))
            check("salesperson_target_last_month_has_no_target", lambda: (lambda a: ("10 قطعة" not in json.dumps(a, ensure_ascii=False)
                                                                                    and L.text_matches_figures(a), a["text"][:100]))(
                as_user(OWNER, lambda: A.answer("salesperson_target", WA, period="last_month"))))
        for who in ("cashier", "plain", "sysmgr"):
            check(f"salesperson_target_refused_{who}", lambda who=who: refused(lambda: as_user(U[who], lambda: A.answer("salesperson_target", WA))))
        check("salesperson_target_refused_administrator", lambda: refused(lambda: as_user("Administrator", lambda: A.answer("salesperson_target", WA))))
        check("no_sales_refused_cashier", lambda: refused(lambda: as_user(U["cashier"], lambda: A.answer("no_sales", WA))))
        check("no_sales_refused_sysmgr", lambda: refused(lambda: as_user(U["sysmgr"], lambda: A.answer("no_sales", WA))))

        check("answers_write_nothing", lambda: (counts() == c0, f"{c0} -> {counts()}"))

        # ---------------------------------------------------------------- the AI layer: no customer / supplier name or phone is sent
        calls = []

        def fake(url, body, key, timeout):
            calls.append(json.dumps(body, ensure_ascii=False))
            return 200, {"candidates": [{"content": {"parts": [{"text": "تمام"}]}, "finishReason": "STOP"}]}
        AI._post = fake
        conf["paris_gemini_api_key"], conf["paris_gemini_model"] = "TEST-GEMINI-KEY-" + secrets.token_hex(8), "gemini-2.5-flash"
        frappe.db.set_single_value("PARIS Settings", "ask_ai_enabled", 1, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        names = [frappe.db.get_value("Customer", C1, "customer_name"), frappe.db.get_value("Customer", C2, "customer_name"),
                 frappe.db.get_value("Supplier", S1, "supplier_name"), TW]
        for i, (user, q) in enumerate(((OWNER, f"كشف حساب {names[0]} ورقمه {PHONE_C} إيه؟"), (OWNER, f"المورد {names[2]} عليه كام؟ تليفونه {PHONE_S}"),
                                       (U["acc"], f"العميل {names[1]} و{TW} عليهم كام؟"), (U["mgr"], f"البياعين والأصناف الراكدة و{names[0]}"))):
            calls.clear()
            r = as_user(user, lambda: AI.ask(question=q))
            frappe.db.commit()

            def sent_clean(r=r):
                blob = " ".join(calls)
                bad = [n for n in names + [C1, C2, C3, C4, S1, PHONE_C, PHONE_S, PHONE_C[-7:], PHONE_S[-7:]] if n and n in blob]
                return (bool(calls) or r.get("reason") == "no_facts") and not bad and r["mode"] in ("ai", "ready"), f"calls={len(calls)} {r.get('reason')} leaked={bad}"
            check(f"ai_sends_no_party_name_or_phone_{i}", sent_clean)

            def no_new_facts():
                blob = " ".join(calls)
                titles = [L.question(q)["title"] for q in ("customer_statement", "supplier_statement", "no_sales", "salesperson_target")]
                return not any(t in blob for t in titles) and "أكبر رصيد" not in blob, ""
            check(f"ai_sends_none_of_the_new_questions_{i}", no_new_facts)
    finally:
        AI._post = real_post
        for k, v in had_conf.items():
            conf[k] = v
        try:
            frappe.db.set_single_value("PARIS Settings", "ask_ai_enabled", had_switch or 0, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"switch not restored: {_err(e)}")
        for n in rules:
            try:
                if frappe.db.exists("PARIS Permission Rule", n):
                    as_user(OW.owner_account() or "Administrator", lambda n=n: frappe.delete_doc("PARIS Permission Rule", n, ignore_permissions=True))
                    frappe.db.commit()
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                _info(f"rule {n} not removed: {_err(e)}")
        try:
            for n in made["pe"]:
                d = frappe.get_doc("Payment Entry", n)
                d.flags.ignore_permissions = True
                d.cancel()
            for dt in ("pi",):
                for n in made[dt]:
                    d = frappe.get_doc("Purchase Invoice", n)
                    d.flags.ignore_permissions = True
                    d.cancel()
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"TEST ledger documents not cancelled: {_err(e)}")
        for p in (PA, PB):          # the TEST branches of this run stop being branches
            try:
                frappe.db.set_value("POS Profile", p, "disabled", 1, update_modified=False)
            except Exception as e:  # noqa: BLE001
                _info(f"profile {p} not disabled: {_err(e)}")
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        if had_type and had_type != "Sales Invoice":
            frappe.db.set_single_value("POS Settings", "invoice_type", had_type)
        frappe.db.commit()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_pai3b_runtime", "exec"), {"__name__": "__paris_pai3b__"})

print("INFO paris_pai3b end of script", flush=True)
