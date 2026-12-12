"""X4_4 (R4 final N9): a branch manager of ANOTHER branch must not read, print, list or search a Sales Invoice, POS Invoice or Payment Entry of
branch 1, while the D-098 cashier rules stay closed. Permanent runtime check. Fake data only. Prints CHECK x44 <name>=PASS|FAIL."""
import json
import secrets

import frappe
from frappe.utils import now_datetime, nowdate

TAG = secrets.token_hex(3)
PW = "X44-" + secrets.token_urlsafe(18)
LAST = {}
REFUSALS = ("PermissionError", "ValidationError", "DoesNotExistError", "PARISPOSError")


def check(name, ok, detail=""):
    print(f"CHECK x44 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


def info(msg):
    print(f"INFO x44 {str(msg)[:400]}", flush=True)


def call(fn, *a, **kw):
    try:
        return "ok", fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        LAST["err"] = str(e)[:160]
        return ("refused:" if type(e).__name__ in REFUSALS else "error:") + type(e).__name__, None


def closed(code, leaked):
    return not code.startswith("error:") and not (code == "ok" and leaked)


def mobile():
    return "0102" + "".join(str(secrets.randbelow(10)) for _ in range(7))


frappe.set_user("Administrator")
company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
abbr = frappe.db.get_value("Company", company, "abbr")
F = {}
try:
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def warehouse(label):
        wh = f"X44 {label} {TAG} - {abbr}"
        if not frappe.db.exists("Warehouse", wh):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"X44 {label} {TAG}", "company": company}).insert(ignore_permissions=True)
        return wh

    WH1, WH2 = warehouse("BR1"), warehouse("BR2")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    def contact_of(cust, mob):
        c = frappe.db.get_value("Dynamic Link", {"parenttype": "Contact", "link_doctype": "Customer", "link_name": cust}, "parent")
        if not c:
            c = frappe.get_doc({"doctype": "Contact", "first_name": f"X44 {cust}", "mobile_no": mob, "phone_nos": [{"phone": mob, "is_primary_mobile_no": 1}],
                                "links": [{"link_doctype": "Customer", "link_name": cust}]}).insert(ignore_permissions=True).name
        return c

    from frappe.utils.password import update_password

    def user(n, *roles):
        email = f"x44.{n}.{TAG}@test.example".lower()     # Frappe stores user ids in lower case (run 48913035199: NO_OPEN_SHIFT)
        u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "X44", "last_name": n, "send_welcome_email": 0, "enabled": 1})
        u.insert(ignore_permissions=True)
        u.add_roles("Desk User", *roles)
        update_password(email, PW)
        return email

    A = user("cashierA", "PARIS Cashier")                              # BR1 cashier, his own open shift on P1A; never looks Bravo/Charlie up
    B2 = user("cashierB", "PARIS Cashier")                             # BR1 cashier on P1, looks up Bravo and Charlie and sells to them
    M2 = user("managerBR2", "PARIS Cashier", "PARIS Branch Manager")   # branch manager of BR2 (audit_pos AM1 set-up)
    MW, MW2, MB, MC = mobile(), mobile(), mobile(), mobile()
    walk = customer(f"X44 Walk {TAG}", MW)
    walk2 = customer(f"X44 Walk2 {TAG}", MW2)
    NB, NC = f"X44 Bravo {TAG}", f"X44 Charlie {TAG}"
    CB, CC = customer(NB, MB), customer(NC, MC)
    contact_of(walk, MW), contact_of(CB, MB), contact_of(CC, MC)
    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == company for a in cash.accounts):
        cash.append("accounts", {"company": company, "default_account": frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")})
        cash.save(ignore_permissions=True)
    pl = frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name")
    cur = frappe.db.get_value("Company", company, "default_currency")

    def profile(name, wh, cust, users):
        frappe.get_doc({"doctype": "POS Profile", "__newname": name, "name": name, "company": company, "customer": cust, "warehouse": wh, "allow_partial_payment": 1,
                        "currency": cur, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1} for u in users]}).insert(ignore_permissions=True, ignore_mandatory=True)
        frappe.db.set_value("POS Profile", name, "selling_price_list", pl)
        return name

    P1, P2 = profile(f"X44 POS1 {TAG}", WH1, walk, [B2]), profile(f"X44 POS2 {TAG}", WH2, walk2, [M2])
    item = frappe.get_doc({"doctype": "Item", "item_code": f"X44-SVC-{TAG}", "item_name": "X44 service", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                           "is_stock_item": 0, "stock_uom": "Nos"}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": item.name, "price_list": pl, "price_list_rate": 100}).insert(ignore_permissions=True)
    for who, prof in ((B2, P1), (M2, P2)):
        frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": now_datetime(), "posting_date": nowdate(), "company": company, "pos_profile": prof,
                        "user": who, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]}).insert(ignore_permissions=True).submit()
    frappe.db.commit()
    F["ok"] = True
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    frappe.db.rollback()
    check("00_fixture", False, repr(e))

if F.get("ok"):
    import frappe.client as FC
    from paris_erp.api import pos

    frappe.set_user(B2)
    call(pos.customer_lookup, P1, MB)
    code, _ = call(pos.submit_invoice, json.dumps({"client_uuid": secrets.token_hex(8), "pos_profile": P1, "customer": CB,
                                                   "items": [{"item_code": item.name, "qty": 1, "discount_percentage": 0}],
                                                   "payments": [{"mode_of_payment": "Cash", "amount": 100}]}))
    frappe.db.commit()
    frappe.set_user("Administrator")
    SB = frappe.db.get_value("Sales Invoice", {"pos_profile": P1, "docstatus": 1}, "name")
    check("00_fixture", code == "ok" and bool(SB), f"sale={code} {LAST.get('err', '')} invoice={SB}")
    PE = None
    if SB:
        try:
            from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
            pe = get_payment_entry("Sales Invoice", SB)
            pe.reference_no, pe.reference_date = "X44", nowdate()
            pe.paid_amount = pe.received_amount = (pe.references[0].allocated_amount if pe.references else 100) or 100
            PE = pe.insert(ignore_permissions=True).name
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            info(f"payment entry fixture failed: {type(e).__name__} {str(e)[:120]}")
    check("00_payment_entry_fixture", bool(PE), PE)

    def leaks(d):
        return CB in json.dumps(d, default=str) or MB in json.dumps(d, default=str) or (SB or "~") in json.dumps(d, default=str)

    frappe.set_user(M2)
    if SB:
        doc = frappe.get_doc("Sales Invoice", SB)
        for pt in ("read", "print", "email"):
            code, ok_ = call(frappe.has_permission, "Sales Invoice", pt, doc=SB, user=M2)
            check(f"N9_{pt}_sales_invoice_of_another_branch_refused", closed(code, bool(ok_)), f"{code} {ok_}")
        code, d = call(FC.get, "Sales Invoice", SB)
        check("N9_client_get_sales_invoice_refused", closed(code, leaks(d)), code)
        code, rows = call(FC.get_list, "Sales Invoice", fields=["name", "customer"], limit_page_length=0)
        check("N9_list_sales_invoice_has_no_br1_sale", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
        code, rows = call(FC.get_list, "Sales Invoice", filters={"name": SB}, fields=["name"], limit_page_length=0)
        check("N9_list_by_name_has_no_br1_sale", closed(code, leaks(rows)), code)
        try:
            from frappe.www.printview import get_html_and_style
            code, h = call(get_html_and_style, "Sales Invoice", SB)
        except Exception as e:  # noqa: BLE001
            code, h = "error:" + type(e).__name__, None
        check("N9_print_html_refused", closed(code, leaks(h)), code)
        try:
            from frappe.desk.reportview import get as rv_get
            frappe.local.form_dict = frappe._dict(doctype="Sales Invoice", fields=json.dumps(["name", "customer"]), limit_page_length=0)
            code, rows = call(rv_get)
        except Exception as e:  # noqa: BLE001
            code, rows = "error:" + type(e).__name__, None
        check("N9_report_view_has_no_br1_sale", closed(code, leaks(rows)), code)
        code, ok_ = call(frappe.has_permission, "POS Invoice", "read", doc=frappe.new_doc("POS Invoice").update({"pos_profile": P1, "name": "X44-FAKE"}), user=M2)
        check("N9_pos_invoice_of_another_branch_refused", closed(code, bool(ok_)), f"{code} {ok_}")
    if PE:
        code, ok_ = call(frappe.has_permission, "Payment Entry", "read", doc=PE, user=M2)
        check("N9_payment_entry_of_another_branch_refused", closed(code, bool(ok_)), f"{code} {ok_}")
        code, rows = call(FC.get_list, "Payment Entry", fields=["name"], limit_page_length=0)
        check("N9_payment_entry_list_has_no_br1_entry", closed(code, leaks(rows)), code)
    frappe.set_user(B2)      # D-098 stays closed for the cashier: the invoice of his own shift is fine, a Payment Entry is not readable
    if PE:
        code, ok_ = call(frappe.has_permission, "Payment Entry", "read", doc=PE, user=B2)
        check("D98_cashier_cannot_read_payment_entry", closed(code, bool(ok_)), f"{code} {ok_}")
    code, ok_ = call(frappe.has_permission, "Sales Invoice", "read", doc=SB, user=B2) if SB else ("ok", True)
    check("D98_cashier_reads_sale_of_his_own_shift_outside_api_follows_d098", code == "ok", f"{code} {ok_}")
    frappe.set_user("Administrator")
    code, ok_ = call(frappe.has_permission, "Sales Invoice", "read", doc=SB, user="Administrator") if SB else ("ok", True)
    check("N9_administrator_still_reads", code == "ok" and bool(ok_), f"{code} {ok_}")
