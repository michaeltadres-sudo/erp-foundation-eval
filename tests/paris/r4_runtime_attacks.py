"""R4 (independent review of OFF-1, D-072): do OTHER routes than pos.bootstrap still give a cashier the customer data OFF-1 / D-090 closed?
Run in `bench --site frontend console` (D-092). Fake data only. Prints CHECK r4 <name>=PASS|FAIL.
PASS = the route does NOT give the data (the D-090 rule holds); FAIL = the leak is still open on that route.
The reviewer changes no product code; these checks are the evidence of review R4 (docs/reviews/R4_off1.md)."""
import json
import secrets

import frappe
from frappe.utils import add_days, nowdate

TAG = secrets.token_hex(3)
PW = "R4-" + secrets.token_urlsafe(18)


def check(name, ok, detail=""):
    print(f"CHECK r4 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


def info(msg):
    print(f"INFO r4 {str(msg)[:300]}", flush=True)


REFUSALS = ("PermissionError", "ValidationError", "DoesNotExistError", "LinkValidationError")


def call(fn, *a, **kw):
    """('ok', result) | ('refused:<type>', None) for a Frappe refusal | ('error:<type>', None) for a probe error (counted as FAIL: inconclusive never passes)."""
    try:
        return "ok", fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        kind = "refused:" if type(e).__name__ in REFUSALS else "error:"
        return kind + type(e).__name__, None


def closed(code, leaked):
    return not code.startswith("error:") and not (code == "ok" and leaked)


def hclosed(r, leaked):
    """HTTP: a server error (5xx) is inconclusive and never passes."""
    return r.status_code < 500 and not (r.status_code == 200 and leaked)


def mobile():
    return "0102" + "".join(str(secrets.randbelow(10)) for _ in range(7))


frappe.set_user("Administrator")
company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
abbr = frappe.db.get_value("Company", company, "abbr")
F = {}
try:
    def wh(n):
        name = f"R4 {n} {TAG} - {abbr}"
        if not frappe.db.exists("Warehouse", name):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"R4 {n} {TAG}", "company": company}).insert(ignore_permissions=True)
        return name

    BR1, BR2 = wh("BR1"), wh("BR2")
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    from frappe.utils.password import update_password
    email = f"r4.cashier.{TAG}@test.example"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "R4", "last_name": "Cashier", "send_welcome_email": 0, "enabled": 1})
    u.insert(ignore_permissions=True)
    for r in ("Desk User", "PARIS Cashier"):
        if frappe.db.exists("Role", r):
            u.add_roles(r)
    update_password(email, PW)
    walk = customer(f"R4 Walk-in {TAG}", mobile())
    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == company for a in cash.accounts):
        cash.append("accounts", {"company": company, "default_account": frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")})
        cash.save(ignore_permissions=True)
    P1 = f"R4 POS BR1 {TAG}"
    frappe.get_doc({"doctype": "POS Profile", "__newname": P1, "name": P1, "company": company, "customer": walk, "warehouse": BR1,
                    "currency": frappe.db.get_value("Company", company, "default_currency"),
                    "payments": [{"mode_of_payment": "Cash", "default": 1}], "applicable_for_users": [{"user": email, "default": 1}]}).insert(ignore_permissions=True, ignore_mandatory=True)

    # customer B belongs to the other branch's trade: a debt, loyalty points and a credit limit the BR1 cashier never looked up
    MB = mobile()
    CB = customer(f"R4 Bravo {TAG}", MB)
    item = frappe.get_doc({"doctype": "Item", "item_code": f"R4-SVC-{TAG}", "item_name": "R4 service", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                           "is_stock_item": 0, "stock_uom": "Nos"}).insert(ignore_permissions=True)
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": CB, "company": company, "set_posting_time": 1, "posting_date": add_days(nowdate(), -5),
                         "due_date": add_days(nowdate(), 20), "items": [{"item_code": item.name, "qty": 1, "rate": 777}]})
    si.insert(ignore_permissions=True)
    si.submit()
    lp = frappe.get_doc({"doctype": "Loyalty Program", "loyalty_program_name": f"R4 LP {TAG}", "loyalty_program_type": "Single Tier Program", "company": company,
                         "conversion_factor": 0.5, "from_date": add_days(nowdate(), -100),
                         "collection_rules": [{"tier_name": "T", "collection_factor": 10, "min_spent": 0}]}).insert(ignore_permissions=True)
    frappe.db.set_value("Customer", CB, "loyalty_program", lp.name)
    frappe.get_doc({"doctype": "Loyalty Point Entry", "loyalty_program": lp.name, "customer": CB, "loyalty_points": 900, "purchase_amount": 9000,
                    "company": company, "posting_date": nowdate(), "expiry_date": add_days(nowdate(), 300),
                    "invoice_type": "Sales Invoice", "invoice": si.name}).insert(ignore_permissions=True)
    cb = frappe.get_doc("Customer", CB)
    cb.append("credit_limits", {"company": company, "credit_limit": 4321})
    cb.paris_credit_limit_reason = "R4 fixture: credit limit of a customer the cashier never looked up"
    cb.save(ignore_permissions=True)
    frappe.db.commit()
    F["ok"] = True
except Exception as e:  # noqa: BLE001
    frappe.db.rollback()
    check("00_fixture", False, repr(e))

if F.get("ok"):
    check("00_fixture", True, f"{P1} {CB}")

    # ---------------- in process, as the cashier (the whitelisted functions with the cashier's own permissions)
    frappe.set_user(email)
    import frappe.client as FC
    import frappe.desk.reportview as RV
    import frappe.desk.search as SR

    code, rows = call(FC.get_list, "Customer", fields=["name", "customer_name", "paris_mobile", "mobile_no"], limit_page_length=0)
    mobs = {r.get("paris_mobile") for r in rows or []}
    check("R4_01_client_get_list_gives_no_customer_list_with_mobiles", closed(code, MB in mobs),
          f"{code} rows={len(rows or [])} other_customer_mobile_listed={MB in mobs}")

    frappe.local.form_dict = frappe._dict(doctype="Customer", fields=json.dumps(["`tabCustomer`.`name`", "`tabCustomer`.`paris_mobile`"]), page_length=500)
    code, rv = call(RV.get)
    blob = json.dumps(rv, default=str) if rv else ""
    check("R4_02_reportview_gives_no_customer_list_with_mobiles", closed(code, MB in blob), f"{code} other_customer_mobile_listed={MB in blob}")

    code, sr = call(SR.search_link, "Customer", MB[:6], page_length=50)
    blob = json.dumps(sr, default=str) if sr else ""
    check("R4_03_partial_mobile_link_search_finds_nobody", closed(code, CB in blob), f"{code} prefix_matched_customer={CB in blob}")

    code, doc = call(FC.get, "Customer", CB)
    lim = [c.get("credit_limit") for c in (doc or {}).get("credit_limits", [])]
    check("R4_04_client_get_gives_no_credit_limit_of_a_customer_not_looked_up", closed(code, 4321 in lim), f"{code} credit_limits={lim}")

    try:
        from erpnext.accounts.doctype.loyalty_program.loyalty_program import get_loyalty_program_details_with_points as LPD
        code, lpd = call(LPD, CB, company=company, silent=True)
        pts = (lpd or {}).get("loyalty_points")
        check("R4_05_erpnext_loyalty_method_gives_no_points_of_a_customer_not_looked_up", closed(code, pts == 900), f"{code} points={pts}")
    except ImportError as e:
        info(f"R4_05 skipped: {e!r}")

    try:
        from erpnext.accounts.utils import get_balance_on
        code, bal = call(get_balance_on, party_type="Customer", party=CB, company=company)
        check("R4_06_get_balance_on_gives_no_balance_of_a_customer_not_looked_up", closed(code, float(bal or 0) == 777.0), f"{code} balance={bal}")
    except ImportError as e:
        info(f"R4_06 skipped: {e!r}")
    frappe.set_user("Administrator")

    # ---------------- over HTTP (the real route, with every before_request guard), best effort: a setup problem prints INFO, not a verdict
    try:
        import requests
        s = None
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
            r = s.get(BASE + "/api/resource/Customer", params={"fields": json.dumps(["name", "paris_mobile"]), "limit_page_length": 0}, timeout=60)
            check("R4_H1_api_resource_customer_lists_no_mobiles", hclosed(r, MB in r.text), f"HTTP {r.status_code} other_customer_mobile_listed={MB in r.text}")
            r = s.get(BASE + f"/api/resource/Customer/{CB}", timeout=60)
            check("R4_H2_api_resource_customer_doc_has_no_credit_limit", hclosed(r, "4321" in r.text), f"HTTP {r.status_code} credit_limit_in_body={'4321' in r.text}")
            r = s.post(BASE + "/api/method/frappe.desk.search.search_link", data={"doctype": "Customer", "txt": MB[:6], "page_length": 50}, timeout=60)
            check("R4_H3_partial_mobile_search_link_finds_nobody", hclosed(r, CB in r.text), f"HTTP {r.status_code} prefix_matched_customer={CB in r.text}")
            r = s.post(BASE + "/api/method/erpnext.accounts.doctype.loyalty_program.loyalty_program.get_loyalty_program_details_with_points",
                       data={"customer": CB, "company": company, "silent": 1}, timeout=60)
            pts = (r.json().get("message") or {}).get("loyalty_points") if r.status_code == 200 else None
            check("R4_H4_erpnext_loyalty_method_gives_no_points", hclosed(r, pts == 900), f"HTTP {r.status_code} points={pts}")
            r = s.post(BASE + "/api/method/erpnext.accounts.utils.get_balance_on", data={"party_type": "Customer", "party": CB, "company": company}, timeout=60)
            bal = r.json().get("message") if r.status_code == 200 else None
            check("R4_H5_get_balance_on_gives_no_balance", hclosed(r, float(bal or 0) == 777.0), f"HTTP {r.status_code} balance={bal}")
        else:
            info("no HTTP session; the in-process checks stand alone")
    except Exception as e:  # noqa: BLE001
        info(f"HTTP section not run: {type(e).__name__}")
    frappe.set_user("Administrator")
