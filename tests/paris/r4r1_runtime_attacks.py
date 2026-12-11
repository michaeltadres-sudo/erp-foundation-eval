"""R4r1 (independent re-review of OFF-1 round 2, D-072): after customer_guard, do OTHER routes still give a cashier a customer's mobile,
points, credit or existence without the exact-mobile lookup (D-090: no listing/browsing; lookups logged and rate-limited)?
Run in `bench --site frontend console` (D-092). Fake data only. Prints CHECK r4r1 <name>=PASS|FAIL.
PASS = the route does NOT give the data (the D-090 rule holds); FAIL = still open. An error in a probe never passes.
The reviewer changes no product code; these checks are the evidence of docs/reviews/R4_off1_r1.md."""
import json
import secrets
import time

import frappe
from frappe.utils import add_days, now_datetime, nowdate

TAG = secrets.token_hex(3)
PW = "R4r1-" + secrets.token_urlsafe(18)


def check(name, ok, detail=""):
    print(f"CHECK r4r1 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


def info(msg):
    print(f"INFO r4r1 {str(msg)[:300]}", flush=True)


REFUSALS = ("PermissionError", "ValidationError", "DoesNotExistError", "LinkValidationError", "PARISPOSError")


def call(fn, *a, **kw):
    """('ok', result) | ('refused:<type>', None) | ('error:<type>', None) (an error is inconclusive and never passes)."""
    try:
        return "ok", fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        kind = "refused:" if type(e).__name__ in REFUSALS else "error:"
        return kind + type(e).__name__, None


def closed(code, leaked):
    return not code.startswith("error:") and not (code == "ok" and leaked)


def hclosed(r, leaked):
    return r.status_code < 500 and not (r.status_code == 200 and leaked)


def mobile():
    return "0102" + "".join(str(secrets.randbelow(10)) for _ in range(7))


frappe.set_user("Administrator")
company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
abbr = frappe.db.get_value("Company", company, "abbr")
F = {}
try:
    def wh(n):
        name = f"R4r1 {n} {TAG} - {abbr}"
        if not frappe.db.exists("Warehouse", name):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"R4r1 {n} {TAG}", "company": company}).insert(ignore_permissions=True)
        return name

    BR1 = wh("BR1")
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    from frappe.utils.password import update_password
    email = f"r4r1.cashier.{TAG}@test.example"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "R4r1", "last_name": "Cashier", "send_welcome_email": 0, "enabled": 1})
    u.insert(ignore_permissions=True)
    for r in ("Desk User", "PARIS Cashier"):
        if frappe.db.exists("Role", r):
            u.add_roles(r)
    update_password(email, PW)
    walk = customer(f"R4r1 Walk-in {TAG}", mobile())
    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == company for a in cash.accounts):
        cash.append("accounts", {"company": company, "default_account": frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")})
        cash.save(ignore_permissions=True)
    P1 = f"R4r1 POS BR1 {TAG}"
    frappe.get_doc({"doctype": "POS Profile", "__newname": P1, "name": P1, "company": company, "customer": walk, "warehouse": BR1,
                    "currency": frappe.db.get_value("Company", company, "default_currency"), "allow_partial_payment": 1,
                    "payments": [{"mode_of_payment": "Cash", "default": 1}], "applicable_for_users": [{"user": email, "default": 1}]}).insert(ignore_permissions=True, ignore_mandatory=True)

    # customer B: a mobile, a debt, loyalty points and a credit limit; the BR1 cashier never looks him up
    MB = mobile()
    CB = customer(f"R4r1 Bravo {TAG}", MB)
    item = frappe.get_doc({"doctype": "Item", "item_code": f"R4R1-SVC-{TAG}", "item_name": "R4r1 service", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                           "is_stock_item": 0, "stock_uom": "Nos"}).insert(ignore_permissions=True)
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": CB, "company": company, "set_posting_time": 1, "posting_date": add_days(nowdate(), -5),
                         "due_date": add_days(nowdate(), 20), "items": [{"item_code": item.name, "qty": 1, "rate": 777}]})
    si.insert(ignore_permissions=True)
    si.submit()
    lp = frappe.get_doc({"doctype": "Loyalty Program", "loyalty_program_name": f"R4r1 LP {TAG}", "loyalty_program_type": "Single Tier Program", "company": company,
                         "conversion_factor": 0.5, "from_date": add_days(nowdate(), -100),
                         "collection_rules": [{"tier_name": "T", "collection_factor": 10, "min_spent": 0}]}).insert(ignore_permissions=True)
    frappe.db.set_value("Customer", CB, "loyalty_program", lp.name)
    frappe.get_doc({"doctype": "Loyalty Point Entry", "loyalty_program": lp.name, "customer": CB, "loyalty_points": 900, "purchase_amount": 9000,
                    "company": company, "posting_date": nowdate(), "expiry_date": add_days(nowdate(), 300),
                    "invoice_type": "Sales Invoice", "invoice": si.name}).insert(ignore_permissions=True)
    cb = frappe.get_doc("Customer", CB)
    cb.append("credit_limits", {"company": company, "credit_limit": 4321})
    cb.paris_credit_limit_reason = "R4r1 fixture: credit limit of a customer the cashier never looked up"
    cb.save(ignore_permissions=True)
    # ERPNext makes a primary Contact when a Customer is saved with mobile_no; if this version did not, make the same one (as the desk would)
    auto_contact = frappe.db.get_value("Dynamic Link", {"parenttype": "Contact", "link_doctype": "Customer", "link_name": CB}, "parent")
    if not auto_contact:
        frappe.get_doc({"doctype": "Contact", "first_name": f"R4r1 Bravo {TAG}", "mobile_no": MB,
                        "phone_nos": [{"phone": MB, "is_primary_mobile_no": 1}],
                        "links": [{"link_doctype": "Customer", "link_name": CB}]}).insert(ignore_permissions=True)
    info(f"ERPNext made the customer's Contact by itself: {bool(auto_contact)}")
    pl = frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name")
    frappe.db.set_value("POS Profile", P1, "selling_price_list", pl)
    frappe.get_doc({"doctype": "Item Price", "item_code": item.name, "price_list": pl, "price_list_rate": 100}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": now_datetime(), "posting_date": nowdate(), "company": company, "pos_profile": P1,
                    "user": email, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]}).insert(ignore_permissions=True).submit()
    frappe.db.commit()
    time.sleep(2)
    F["ok"] = True
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    frappe.db.rollback()
    check("00_fixture", False, repr(e))


def offline_sale(customer, paid=100):
    return {"client_uuid": secrets.token_hex(8), "pos_profile": P1, "offline": 1, "offline_created_at": str(now_datetime())[:19],
            "customer": customer, "items": [{"item_code": item.name, "qty": 1, "discount_percentage": 0}],
            "payments": [{"mode_of_payment": "Cash", "amount": paid}]}


if F.get("ok"):
    check("00_fixture", True, f"{P1} {CB}")
    from paris_erp.api import pos

    frappe.set_user(email)
    import frappe.client as FC
    import frappe.desk.search as SR

    # ---- Contact: the customer's mobile through the Contact doctype (PARIS Cashier holds Contact read; no Customer-scoped rule on Contact)
    code, rows = call(FC.get_list, "Contact", fields=["name", "mobile_no", "phone"], limit_page_length=0)
    blob = json.dumps(rows or [], default=str)
    check("K1_contact_list_gives_no_customer_mobile", closed(code, MB in blob), f"{code} rows={len(rows or [])} other_customer_mobile_listed={MB in blob}")
    code, rows = call(FC.get_list, "Contact", fields=["name", "mobile_no", "`tabDynamic Link`.link_name as customer"],
                      filters=[["Dynamic Link", "link_doctype", "=", "Customer"]], limit_page_length=0)
    blob = json.dumps(rows or [], default=str)
    check("K2_contact_list_gives_no_customer_to_mobile_map", closed(code, MB in blob and CB in blob), f"{code} rows={len(rows or [])} pair_listed={MB in blob and CB in blob}")
    code, sr = call(SR.search_link, "Contact", MB[:6], page_length=50)
    blob = json.dumps(sr or [], default=str)
    check("K3_partial_mobile_contact_search_finds_nobody", closed(code, MB in blob or CB in blob), f"{code} matched={MB in blob or CB in blob}")

    # ---- ERPNext whitelisted helpers that take a customer id
    try:
        from erpnext.accounts.party import get_party_details
        code, pd = call(get_party_details, party=CB, party_type="Customer", company=company, doctype="Sales Invoice")
        blob = json.dumps(pd or {}, default=str)
        check("K4_get_party_details_gives_no_mobile_of_a_customer_not_looked_up", closed(code, MB in blob), f"{code} mobile_in_answer={MB in blob}")
    except ImportError as e:
        info(f"K4 skipped: {e!r}")
    try:
        from erpnext.accounts.doctype.loyalty_program.loyalty_program import get_loyalty_details
        code, ld = call(get_loyalty_details, CB, lp.name, company=company)
        pts = (ld or {}).get("loyalty_points")
        check("K5_get_loyalty_details_gives_no_points_of_a_customer_not_looked_up", closed(code, pts == 900), f"{code} points={pts}")
    except ImportError as e:
        info(f"K5 skipped: {e!r}")
    code, gv = call(FC.get_value, "Customer", "name", {"paris_mobile": MB})
    check("K6_get_value_by_mobile_filter_finds_nobody", closed(code, CB in json.dumps(gv or {}, default=str)), f"{code} {gv}")

    # ---- the offline sync path (sync_offline lets a not-looked-up customer id through; X41 tested submit_invoice only)
    code, res = call(pos.sync_offline, json.dumps([offline_sale(CB)]))
    r0 = ((res or {}).get("results") or [{}])[0]
    check("S1_sync_offline_refuses_a_customer_not_looked_up", code == "ok" and r0.get("status") != "created",
          f"{code} status={r0.get('status')} code={r0.get('code')} invoice={r0.get('invoice')}")
    if r0.get("invoice"):
        c2, d = call(FC.get, "Sales Invoice", r0["invoice"])
        blob = json.dumps(d or {}, default=str)
        check("S2_invoice_of_that_sync_sale_shows_no_mobile", closed(c2, MB in blob), f"{c2} mobile_in_invoice={MB in blob}")
    code, res = call(pos.sync_offline, json.dumps([offline_sale(CB, paid=1)]))
    r1 = ((res or {}).get("results") or [{}])[0]
    check("S3_sync_offline_credit_sale_to_a_customer_not_looked_up_is_refused", code == "ok" and r1.get("status") != "created",
          f"{code} status={r1.get('status')} code={r1.get('code')}")
    if r1.get("invoice"):
        c2, d = call(FC.get, "Sales Invoice", r1["invoice"])
        blob = json.dumps(d or {}, default=str)
        check("S4_credit_invoice_of_that_sync_sale_shows_no_mobile", closed(c2, MB in blob), f"{c2} mobile_in_invoice={MB in blob}")
    code, res = call(pos.sync_offline, json.dumps([offline_sale("R4r1 nobody " + TAG)]))
    rm = ((res or {}).get("results") or [{}])[0]
    check("S5_sync_offline_no_existence_oracle", (rm.get("status"), rm.get("code")) == (r0.get("status"), r0.get("code")),
          f"missing=({rm.get('status')},{rm.get('code')}) existing=({r0.get('status')},{r0.get('code')})")
    frappe.set_user("Administrator")
    sold = frappe.db.count("Sales Invoice", {"customer": CB, "docstatus": 1})
    check("S6_nothing_was_sold_to_the_customer_not_looked_up", sold == 1, f"submitted invoices={sold} (the fixture's one)")
    frappe.db.commit()

    # ---- over HTTP (the real routes, every before_request guard active), best effort: a setup problem prints INFO
    try:
        import requests
        s, BASE = None, None
        for base in ("http://frontend:8080", "http://localhost:8000"):
            try:
                t = requests.Session()
                t.headers["Host"] = "frontend"
                r = t.post(base + "/api/method/login", data={"usr": email, "pwd": PW}, timeout=30)
                if r.status_code == 200:
                    s, BASE = t, base
                    break
                info(f"login via {base}: HTTP {r.status_code}")
            except Exception as e:  # noqa: BLE001
                info(f"login via {base}: {type(e).__name__}")
        if s:
            r = s.get(BASE + "/api/resource/Contact", params={"fields": json.dumps(["name", "mobile_no", "phone"]), "limit_page_length": 0}, timeout=60)
            check("K_H1_api_resource_contact_lists_no_customer_mobile", hclosed(r, MB in r.text), f"HTTP {r.status_code} other_customer_mobile_listed={MB in r.text}")
            r = s.post(BASE + "/api/method/frappe.desk.search.search_link", data={"doctype": "Contact", "txt": MB[:6], "page_length": 50}, timeout=60)
            check("K_H2_partial_mobile_contact_search_finds_nobody", hclosed(r, MB in r.text or CB in r.text), f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/erpnext.accounts.party.get_party_details",
                       data={"party": CB, "party_type": "Customer", "company": company, "doctype": "Sales Invoice"}, timeout=60)
            check("K_H3_get_party_details_gives_no_mobile", hclosed(r, MB in r.text), f"HTTP {r.status_code} mobile_in_answer={MB in r.text}")
            r = s.post(BASE + "/api/method/erpnext.accounts.doctype.loyalty_program.loyalty_program.get_loyalty_details",
                       data={"customer": CB, "loyalty_program": lp.name, "company": company}, timeout=60)
            pts = (r.json().get("message") or {}).get("loyalty_points") if r.status_code == 200 else None
            check("K_H4_get_loyalty_details_gives_no_points", hclosed(r, pts == 900), f"HTTP {r.status_code} points={pts}")
            r = s.post(BASE + "/api/method/paris_erp.api.pos.sync_offline", data={"batch": json.dumps([offline_sale(CB)])}, timeout=120)
            res = (r.json().get("message") or {}).get("results", [{}])[0] if r.status_code == 200 else {}
            check("S_H1_http_sync_offline_refuses_a_customer_not_looked_up", r.status_code < 500 and res.get("status") != "created",
                  f"HTTP {r.status_code} status={res.get('status')} code={res.get('code')}")
            if res.get("invoice"):
                r = s.get(BASE + f"/api/resource/Sales Invoice/{res['invoice']}", timeout=60)
                check("S_H2_http_invoice_of_that_sync_sale_shows_no_mobile", hclosed(r, MB in r.text), f"HTTP {r.status_code} mobile_in_invoice={MB in r.text}")
        else:
            info("no HTTP session; the in-process checks stand alone")
    except Exception as e:  # noqa: BLE001
        info(f"HTTP section not run: {type(e).__name__}")
    frappe.set_user("Administrator")
