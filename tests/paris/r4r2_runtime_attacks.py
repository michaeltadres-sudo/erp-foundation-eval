"""R4r2 (independent re-review round 2 of OFF-1, D-072): after the Customer and Contact guards, do OTHER routes still give a cashier the mobile
of a customer he never looked up (D-090: no listing/browsing of customers; lookups logged and rate-limited)?
Probed: the Contact child tables (Contact Phone, Dynamic Link) queried with parent= (X4_3: was parent_doctype=, the probe's own TypeError; reason recorded), and the branch's Sales Invoices (list, REST,
find_invoice_for_return by date) holding the customer and phone of a sale another cashier made.
Run in `bench --site frontend console` (D-092). Fake data only. Prints CHECK r4r2 <name>=PASS|FAIL.
PASS = the route does NOT give the data; FAIL = still open. An error in a probe never passes. The reviewer changes no product code."""
import json
import secrets

import frappe
from frappe.utils import now_datetime, nowdate

TAG = secrets.token_hex(3)
PW = "R4r2-" + secrets.token_urlsafe(18)
REFUSALS = ("PermissionError", "ValidationError", "DoesNotExistError", "PARISPOSError")


def check(name, ok, detail=""):
    print(f"CHECK r4r2 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


def call(fn, *a, **kw):
    try:
        return "ok", fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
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
    wh = f"R4r2 BR1 {TAG} - {abbr}"
    if not frappe.db.exists("Warehouse", wh):
        frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"R4r2 BR1 {TAG}", "company": company}).insert(ignore_permissions=True)
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    def contact_of(cust, mob):
        c = frappe.db.get_value("Dynamic Link", {"parenttype": "Contact", "link_doctype": "Customer", "link_name": cust}, "parent")
        if not c:
            c = frappe.get_doc({"doctype": "Contact", "first_name": f"R4r2 {cust}", "mobile_no": mob, "phone_nos": [{"phone": mob, "is_primary_mobile_no": 1}],
                                "links": [{"link_doctype": "Customer", "link_name": cust}]}).insert(ignore_permissions=True).name
        return c

    from frappe.utils.password import update_password

    def cashier(n):
        email = f"r4r2.cashier{n}.{TAG}@test.example"
        u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "R4r2", "last_name": f"Cashier{n}", "send_welcome_email": 0, "enabled": 1})
        u.insert(ignore_permissions=True)
        u.add_roles("Desk User", "PARIS Cashier")
        update_password(email, PW)
        return email

    A, B2 = cashier(1), cashier(2)     # A probes; B2 (same till, other shift) sells to a customer he looked up
    MW, MB, MC = mobile(), mobile(), mobile()
    walk = customer(f"R4r2 Walk {TAG}", MW)
    CB = customer(f"R4r2 Bravo {TAG}", MB)
    CC = customer(f"R4r2 Charlie {TAG}", MC)
    contact_of(walk, MW), contact_of(CB, MB), contact_of(CC, MC)
    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == company for a in cash.accounts):
        cash.append("accounts", {"company": company, "default_account": frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")})
        cash.save(ignore_permissions=True)
    P1 = f"R4r2 POS {TAG}"
    frappe.get_doc({"doctype": "POS Profile", "__newname": P1, "name": P1, "company": company, "customer": walk, "warehouse": wh, "allow_partial_payment": 1,
                    "currency": frappe.db.get_value("Company", company, "default_currency"), "payments": [{"mode_of_payment": "Cash", "default": 1}],
                    "applicable_for_users": [{"user": A, "default": 1}, {"user": B2, "default": 1}]}).insert(ignore_permissions=True, ignore_mandatory=True)
    item = frappe.get_doc({"doctype": "Item", "item_code": f"R4R2-SVC-{TAG}", "item_name": "R4r2 service", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                           "is_stock_item": 0, "stock_uom": "Nos"}).insert(ignore_permissions=True)
    pl = frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name")
    frappe.db.set_value("POS Profile", P1, "selling_price_list", pl)
    frappe.get_doc({"doctype": "Item Price", "item_code": item.name, "price_list": pl, "price_list_rate": 100}).insert(ignore_permissions=True)
    for who in (B2,):      # ERPNext allows one open shift per POS Profile; A only reads (no sale)
        frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": now_datetime(), "posting_date": nowdate(), "company": company, "pos_profile": P1,
                        "user": who, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]}).insert(ignore_permissions=True).submit()
    frappe.db.commit()
    F["ok"] = True
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    frappe.db.rollback()
    check("00_fixture", False, repr(e))


def sale(**extra):
    p = {"client_uuid": secrets.token_hex(8), "pos_profile": P1, "items": [{"item_code": item.name, "qty": 1, "discount_percentage": 0}],
         "payments": [{"mode_of_payment": "Cash", "amount": 100}]}
    p.update(extra)
    return json.dumps(p)


if F.get("ok"):
    from paris_erp.api import pos
    import frappe.client as FC

    # B2 looks up Bravo and Charlie and sells to them (by phone, and by id) -- a normal day at the till
    frappe.set_user(B2)
    c1, _ = call(pos.customer_lookup, P1, MB)
    c2, s1 = call(pos.submit_invoice, sale(customer_phone=MB))
    c3, _ = call(pos.customer_lookup, P1, MC)
    c4, s2 = call(pos.submit_invoice, sale(customer=CC))
    frappe.db.commit()
    sold = c1 == c2 == c3 == c4 == "ok"
    check("00_fixture", sold, f"lookup/sale by B2: {c1} {c2} {c3} {c4}")
    frappe.set_user("Administrator")
    si_b = frappe.db.get_value("Sales Invoice", {"customer": CB, "docstatus": 1}, ["name", "paris_customer_phone", "contact_mobile"], as_dict=True) or {}
    si_c = frappe.db.get_value("Sales Invoice", {"customer": CC, "docstatus": 1}, ["name", "paris_customer_phone", "contact_mobile"], as_dict=True) or {}
    print(f"INFO r4r2 B2 invoices: bravo phone_field={bool(si_b.get('paris_customer_phone'))} contact_mobile={bool(si_b.get('contact_mobile'))}; "
          f"charlie phone_field={bool(si_c.get('paris_customer_phone'))} contact_mobile={bool(si_c.get('contact_mobile'))}", flush=True)

    # A never looked up Bravo or Charlie
    frappe.set_user(A)

    def leaks(obj):
        blob = json.dumps(obj or [], default=str)
        return MB in blob or MC in blob

    # ---- Contact child tables, queried directly with parent_doctype (the parent's query condition must still apply)
    code, rows = call(FC.get_list, "Contact Phone", fields=["parent", "phone"], parent="Contact", limit_page_length=0)
    check("T1_contact_phone_child_list_gives_no_mobile", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
    code, rows = call(FC.get_list, "Dynamic Link", fields=["parent", "link_name"], filters={"link_doctype": "Customer"}, parent="Contact", limit_page_length=0)
    blob = json.dumps(rows or [], default=str)
    check("T2_dynamic_link_child_list_gives_no_contact_of_a_customer_not_looked_up", closed(code, CB in blob or CC in blob), f"{code} rows={len(rows or [])}")

    # ---- the branch's Sales Invoices (B2's sales)
    code, rows = call(FC.get_list, "Sales Invoice", fields=["name", "customer", "customer_name", "paris_customer_phone", "contact_mobile", "contact_display"],
                      limit_page_length=0)
    check("I1_sales_invoice_list_gives_no_mobile_of_a_customer_not_looked_up", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
    code, res = call(pos.find_invoice_for_return, P1, date=nowdate())
    check("I2_find_invoice_for_return_by_date_gives_no_mobile_of_a_customer_not_looked_up", closed(code, leaks(res)),
          f"{code} invoices={len((res or {}).get('invoices') or [])}")
    if si_b.get("name"):
        code, d = call(FC.get, "Sales Invoice", si_b["name"])
        check("I3_sales_invoice_document_gives_no_mobile_of_a_customer_not_looked_up", closed(code, leaks(d)), code)
    code, rows = call(FC.get_list, "Sales Invoice", filters=[["paris_customer_phone", "like", "0102%"]], fields=["customer", "paris_customer_phone"], limit_page_length=0)
    check("I4_partial_phone_search_over_sales_invoices_finds_nobody", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
    frappe.set_user("Administrator")

    # ---- HTTP (the real route)
    try:
        import requests
        s, BASE = None, None
        for base in ("http://frontend:8080", "http://localhost:8000"):
            try:
                t = requests.Session()
                t.headers["Host"] = "frontend"
                if t.post(base + "/api/method/login", data={"usr": A, "pwd": PW}, timeout=30).status_code == 200:
                    s, BASE = t, base
                    break
            except Exception:  # noqa: BLE001
                pass
        if not s:
            check("H0_http_session", False, "no HTTP session: the HTTP checks did not run")
        else:
            r = s.get(BASE + "/api/resource/Sales Invoice", params={"fields": json.dumps(["name", "customer", "paris_customer_phone", "contact_mobile"]),
                                                                    "limit_page_length": 0}, timeout=60)
            check("I_H1_http_sales_invoice_list_gives_no_mobile", r.status_code < 500 and MB not in r.text and MC not in r.text, f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/paris_erp.api.pos.find_invoice_for_return", data={"pos_profile": P1, "date": nowdate()}, timeout=60)
            check("I_H2_http_find_invoice_for_return_by_date_gives_no_mobile", r.status_code < 500 and MB not in r.text and MC not in r.text, f"HTTP {r.status_code}")
            r = s.get(BASE + "/api/method/frappe.client.get_list", params={"doctype": "Contact Phone", "parent": "Contact", "fields": json.dumps(["parent", "phone"]),
                                                                          "limit_page_length": 0}, timeout=60)
            check("T_H1_http_contact_phone_child_list_gives_no_mobile", r.status_code < 500 and MB not in r.text and MC not in r.text, f"HTTP {r.status_code}")
    except Exception as e:  # noqa: BLE001
        check("H0_http_section", False, f"did not run: {type(e).__name__}")
    frappe.set_user("Administrator")
