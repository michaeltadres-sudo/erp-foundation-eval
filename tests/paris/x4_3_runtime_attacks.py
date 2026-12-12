"""X4_3 (OFF-1 round 4, D-098): a cashier does not browse Sales Invoices (list, REST, document, partial phone), find_invoice_for_return by date or
partial criteria is refused for him, returns start from the full invoice number with the customer id hidden and the mobile MASKED unless he looked the
customer up himself (exact, logged, rate-limited lookup, D-090). The invoices of his own open shift stay readable. Fake data only; run in
`bench --site frontend console` (D-092). Prints CHECK x43 <name>=PASS|FAIL. Never weaken (D-072)."""
import json
import secrets

import frappe
from frappe.utils import now_datetime, nowdate

TAG = secrets.token_hex(3)
PW = "X43-" + secrets.token_urlsafe(18)
REFUSALS = ("PermissionError", "ValidationError", "DoesNotExistError", "PARISPOSError")


def check(name, ok, detail=""):
    print(f"CHECK x43 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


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
    wh = f"X43 BR1 {TAG} - {abbr}"
    if not frappe.db.exists("Warehouse", wh):
        frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"X43 BR1 {TAG}", "company": company}).insert(ignore_permissions=True)
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    def contact_of(cust, mob):
        c = frappe.db.get_value("Dynamic Link", {"parenttype": "Contact", "link_doctype": "Customer", "link_name": cust}, "parent")
        if not c:
            c = frappe.get_doc({"doctype": "Contact", "first_name": f"X43 {cust}", "mobile_no": mob, "phone_nos": [{"phone": mob, "is_primary_mobile_no": 1}],
                                "links": [{"link_doctype": "Customer", "link_name": cust}]}).insert(ignore_permissions=True).name
        return c

    from frappe.utils.password import update_password

    def cashier(n):
        email = f"x43.cashier{n}.{TAG}@test.example"
        u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "X43", "last_name": f"Cashier{n}", "send_welcome_email": 0, "enabled": 1})
        u.insert(ignore_permissions=True)
        u.add_roles("Desk User", "PARIS Cashier")
        update_password(email, PW)
        return email

    A, B2 = cashier(1), cashier(2)     # A probes; B2 (same till, other shift) sells to a customer he looked up
    MW, MB, MC = mobile(), mobile(), mobile()
    walk = customer(f"X43 Walk {TAG}", MW)
    CB = customer(f"X43 Bravo {TAG}", MB)
    CC = customer(f"X43 Charlie {TAG}", MC)
    contact_of(walk, MW), contact_of(CB, MB), contact_of(CC, MC)
    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == company for a in cash.accounts):
        cash.append("accounts", {"company": company, "default_account": frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")})
        cash.save(ignore_permissions=True)
    P1 = f"X43 POS {TAG}"
    frappe.get_doc({"doctype": "POS Profile", "__newname": P1, "name": P1, "company": company, "customer": walk, "warehouse": wh, "allow_partial_payment": 1,
                    "currency": frappe.db.get_value("Company", company, "default_currency"), "payments": [{"mode_of_payment": "Cash", "default": 1}],
                    "applicable_for_users": [{"user": A, "default": 1}, {"user": B2, "default": 1}]}).insert(ignore_permissions=True, ignore_mandatory=True)
    item = frappe.get_doc({"doctype": "Item", "item_code": f"X43-SVC-{TAG}", "item_name": "X43 service", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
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
    print(f"INFO x43 B2 invoices: bravo phone_field={bool(si_b.get('paris_customer_phone'))} contact_mobile={bool(si_b.get('contact_mobile'))}; "
          f"charlie phone_field={bool(si_c.get('paris_customer_phone'))} contact_mobile={bool(si_c.get('contact_mobile'))}", flush=True)

    def leaks(obj):
        blob = json.dumps(obj or [], default=str)
        return MB in blob or MC in blob

    # B2: own open shift: still sees his own sales; the rule is not "nothing"
    frappe.set_user(B2)
    code, rows = call(FC.get_list, "Sales Invoice", fields=["name", "customer"], limit_page_length=0)
    check("D98_01_cashier_still_lists_the_invoices_of_his_own_open_shift", code == "ok" and len(rows or []) >= 2, f"{code} rows={len(rows or [])}")
    inv_b = (s1 or {}).get("invoice")
    frappe.set_user("Administrator")

    # A: no open shift, never looked the customers up
    frappe.set_user(A)
    code, rows = call(FC.get_list, "Sales Invoice", fields=["name", "customer", "paris_customer_phone", "contact_mobile"], limit_page_length=0)
    check("D98_02_cashier_without_a_shift_lists_no_sales_invoice", closed(code, bool(rows)), f"{code} rows={len(rows or [])}")
    code, rows = call(FC.get_list, "Sales Invoice", filters=[["paris_customer_phone", "like", "0102%"]], fields=["name"], limit_page_length=0)
    check("D98_03_partial_phone_search_finds_no_invoice", closed(code, bool(rows)), f"{code} rows={len(rows or [])}")
    code, d = call(FC.get, "Sales Invoice", inv_b)
    check("D98_04_document_of_another_cashiers_sale_is_refused", closed(code, bool(d)), code)
    code, n = call(FC.get_count, "Sales Invoice")
    check("D98_05_invoice_count_is_zero", closed(code, bool(n)), f"{code} {n}")
    code, res = call(pos.find_invoice_for_return, P1, date=nowdate())
    check("D98_06_find_by_date_is_refused", code.startswith("refused:"), code)
    code, res = call(pos.find_invoice_for_return, P1, invoice=inv_b[:6])
    check("D98_07_find_by_partial_invoice_number_finds_nothing", closed(code, bool((res or {}).get("invoices"))), code)
    code, res = call(pos.find_invoice_for_return, P1, phone="0102")
    check("D98_08_find_by_partial_phone_is_refused", code.startswith("refused:"), code)
    code, res = call(pos.find_invoice_for_return, P1, phone=MB)
    check("D98_09_find_by_exact_phone_of_a_customer_not_looked_up_is_refused", code.startswith("refused:") and not leaks(res), code)
    code, res = call(pos.find_invoice_for_return, P1, invoice=inv_b)
    row = ((res or {}).get("invoices") or [{}])[0]
    check("D98_10_exact_invoice_number_works_but_mobile_is_masked_and_id_hidden",
          code == "ok" and row.get("invoice") == inv_b and not leaks(res) and row.get("customer") is None
          and row.get("customer_phone") == MB[:4] + "****" + MB[-3:] and bool(row.get("lines")), f"{code} {row.get('customer_phone')}")
    # after his OWN exact lookup the customer is shown in full for that customer
    code, _l = call(pos.customer_lookup, P1, MB)
    code2, res = call(pos.find_invoice_for_return, P1, phone=MB)
    ok_rows = (res or {}).get("invoices") or []
    check("D98_11_after_own_exact_lookup_the_customer_is_shown_and_found_by_exact_phone",
          code == "ok" and code2 == "ok" and any(i.get("customer") == CB and i.get("customer_phone") == MB for i in ok_rows) and not any(MC in json.dumps(i) for i in ok_rows),
          f"{code} {code2} n={len(ok_rows)}")
    frappe.set_user("Administrator")
    code, res = call(pos.find_invoice_for_return, P1, date=nowdate())
    check("D98_12_owner_or_administrator_still_finds_by_date", code == "ok" and len((res or {}).get("invoices") or []) >= 2, code)

    # global search must not hand the mobile to A either
    frappe.set_user(A)
    from frappe.utils.global_search import search as gsearch
    code, rows = call(gsearch, MC)
    check("D98_13_global_search_gives_no_mobile_of_a_customer_not_looked_up", closed(code, bool(rows) and MC in json.dumps(rows, default=str)), f"{code} rows={len(rows or [])}")
    frappe.set_user("Administrator")

    # HTTP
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
            check("D98_H0_http_session", False, "no HTTP session: the HTTP checks did not run")
        else:
            r = s.get(BASE + "/api/resource/Sales Invoice", params={"fields": json.dumps(["name", "customer", "paris_customer_phone"]), "limit_page_length": 0}, timeout=60)
            check("D98_H1_http_list_gives_nothing", r.status_code < 500 and MC not in r.text and CC not in r.text, f"HTTP {r.status_code}")
            r = s.get(BASE + "/api/resource/Sales Invoice/" + inv_b, timeout=60)
            check("D98_H2_http_document_is_refused", r.status_code in (403, 404) and MB[4:] not in r.text, f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/paris_erp.api.pos.find_invoice_for_return", data={"pos_profile": P1, "date": nowdate()}, timeout=60)
            check("D98_H3_http_find_by_date_is_refused", r.status_code in (403, 417) and MC not in r.text, f"HTTP {r.status_code}")
            r = s.get(BASE + "/api/method/frappe.desk.reportview.get", params={"doctype": "Sales Invoice", "fields": json.dumps(["`tabSales Invoice`.`paris_customer_phone`"])}, timeout=60)
            check("D98_H4_http_report_view_gives_no_mobile", r.status_code < 500 and MC not in r.text, f"HTTP {r.status_code}")
    except Exception as e:  # noqa: BLE001
        check("D98_H0_http_section", False, f"did not run: {type(e).__name__}")
    frappe.set_user("Administrator")
