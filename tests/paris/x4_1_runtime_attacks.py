"""X4_1 (OFF-1 round 2, R4 F4): submit_invoice must not be an unlogged oracle for a customer the cashier never looked up.
Run in `bench --site frontend console` (D-092). Fake data only. Prints CHECK x41 <name>=PASS|FAIL. Never weakened (D-072).
Also covers the F1-F3 permission layer for the in-sale paths (new customer still works; the walk-in and a looked-up customer stay readable)."""
import json
import secrets

import frappe
from frappe.utils import add_days, nowdate, now_datetime

from paris_erp.api import pos

TAG = secrets.token_hex(3)
PW = "X41-" + secrets.token_urlsafe(18)


def check(name, ok, detail=""):
    print(f"CHECK x41 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


def code_of(fn, *a, **kw):
    """(code, message text, result): code is 'ok', the [CODE] of a refusal, or 'ERR:<type>' (an inconclusive probe never passes)."""
    try:
        return "ok", "", fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        msg = str(e)
        if "[" in msg and "]" in msg:
            return msg.split("[", 1)[1].split("]", 1)[0], msg, None
        return "ERR:" + type(e).__name__, msg, None


def mobile():
    return "0102" + "".join(str(secrets.randbelow(10)) for _ in range(7))


frappe.set_user("Administrator")
company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
abbr = frappe.db.get_value("Company", company, "abbr")
F = {}
try:
    def wh(n):
        name = f"X41 {n} {TAG} - {abbr}"
        if not frappe.db.exists("Warehouse", name):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"X41 {n} {TAG}", "company": company}).insert(ignore_permissions=True)
        return name

    BR1, BR2 = wh("BR1"), wh("BR2")
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    from frappe.utils.password import update_password
    email = f"x41.cashier.{TAG}@test.example"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "X41", "last_name": "Cashier", "send_welcome_email": 0, "enabled": 1})
    u.insert(ignore_permissions=True)
    for r in ("Desk User", "PARIS Cashier"):
        if frappe.db.exists("Role", r):
            u.add_roles(r)
    update_password(email, PW)
    walk = customer(f"X41 Walk-in {TAG}", mobile())
    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == company for a in cash.accounts):
        cash.append("accounts", {"company": company, "default_account": frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")})
        cash.save(ignore_permissions=True)
    P1 = f"X41 POS BR1 {TAG}"
    frappe.get_doc({"doctype": "POS Profile", "__newname": P1, "name": P1, "company": company, "customer": walk, "warehouse": BR1,
                    "currency": frappe.db.get_value("Company", company, "default_currency"),
                    "payments": [{"mode_of_payment": "Cash", "default": 1}], "applicable_for_users": [{"user": email, "default": 1}]}).insert(ignore_permissions=True, ignore_mandatory=True)

    # customer B belongs to the other branch's trade: a debt, loyalty points and a credit limit the BR1 cashier never looked up
    MB = mobile()
    CB = customer(f"X41 Bravo {TAG}", MB)
    item = frappe.get_doc({"doctype": "Item", "item_code": f"X41-SVC-{TAG}", "item_name": "X41 service", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                           "is_stock_item": 0, "stock_uom": "Nos"}).insert(ignore_permissions=True)
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": CB, "company": company, "set_posting_time": 1, "posting_date": add_days(nowdate(), -5),
                         "due_date": add_days(nowdate(), 20), "items": [{"item_code": item.name, "qty": 1, "rate": 777}]})
    si.insert(ignore_permissions=True)
    si.submit()
    lp = frappe.get_doc({"doctype": "Loyalty Program", "loyalty_program_name": f"X41 LP {TAG}", "loyalty_program_type": "Single Tier Program", "company": company,
                         "conversion_factor": 0.5, "from_date": add_days(nowdate(), -100),
                         "collection_rules": [{"tier_name": "T", "collection_factor": 10, "min_spent": 0}]}).insert(ignore_permissions=True)
    frappe.db.set_value("Customer", CB, "loyalty_program", lp.name)
    frappe.get_doc({"doctype": "Loyalty Point Entry", "loyalty_program": lp.name, "customer": CB, "loyalty_points": 900, "purchase_amount": 9000,
                    "company": company, "posting_date": nowdate(), "expiry_date": add_days(nowdate(), 300),
                    "invoice_type": "Sales Invoice", "invoice": si.name}).insert(ignore_permissions=True)
    cb = frappe.get_doc("Customer", CB)
    cb.append("credit_limits", {"company": company, "credit_limit": 4321})
    cb.paris_credit_limit_reason = "X41 fixture: credit limit of a customer the cashier never looked up"
    cb.save(ignore_permissions=True)
    pl = frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name")
    frappe.db.set_value("POS Profile", P1, "selling_price_list", pl)
    frappe.get_doc({"doctype": "Item Price", "item_code": item.name, "price_list": pl, "price_list_rate": 100}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": add_days(now_datetime(), 0), "posting_date": nowdate(), "company": company, "pos_profile": P1,
                    "user": email, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]}).insert(ignore_permissions=True).submit()
    frappe.db.commit()
    F["ok"] = True
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    frappe.db.rollback()
    check("00_fixture", False, repr(e))

PRICE = 100


def sale(**extra):
    p = {"client_uuid": secrets.token_hex(8), "pos_profile": P1, "items": [{"item_code": item.name, "qty": 1, "discount_percentage": 0}],
         "payments": [{"mode_of_payment": "Cash", "amount": PRICE}]}
    p.update(extra)
    return json.dumps(p)


if F.get("ok"):
    check("00_fixture", True, f"{P1} {CB}")
    frappe.set_user(email)
    figures = ("900", "4321", "777")

    # F4: an existing customer the cashier never looked up, by id
    code, msg, _r = code_of(pos.submit_invoice, sale(customer=CB, redeem_loyalty_points=5000))
    check("X41_01_id_not_looked_up_is_refused_not_answered_with_points", code == "CUSTOMER_NOT_SELECTED" and not any(f in msg for f in figures), f"{code} {msg[:120]}")
    code, msg, _r = code_of(pos.submit_invoice, sale(customer=CB, payments=[{"mode_of_payment": "Cash", "amount": 1}]))
    check("X41_02_id_not_looked_up_credit_sale_is_refused_without_limit", code == "CUSTOMER_NOT_SELECTED" and not any(f in msg for f in figures), f"{code} {msg[:120]}")
    code, msg, _r = code_of(pos.submit_invoice, sale(customer_phone=MB, customer_name="x", payments=[{"mode_of_payment": "Cash", "amount": 1}]))
    check("X41_03_phone_match_not_looked_up_is_refused", code == "CUSTOMER_NOT_SELECTED" and not any(f in msg for f in figures), f"{code} {msg[:120]}")
    # no existence oracle: a missing id and an existing one answer alike
    c_missing, m_missing, _ = code_of(pos.submit_invoice, sale(customer="X41 nobody " + TAG))
    c_exist, m_exist, _ = code_of(pos.submit_invoice, sale(customer=CB))
    check("X41_04_missing_and_existing_unlooked_customer_answer_alike", c_missing == c_exist == "CUSTOMER_NOT_SELECTED", f"{c_missing} / {c_exist}")
    c1, _m1, _ = code_of(pos.loyalty_balance, "X41 nobody " + TAG)
    c2, _m2, _ = code_of(pos.loyalty_balance, CB)
    check("X41_05_loyalty_balance_no_existence_oracle", c1 == c2 == "CUSTOMER_NOT_SELECTED", f"{c1} / {c2}")
    c1, _m1, _ = code_of(pos.customer_balance, "X41 nobody " + TAG, P1)
    c2, _m2, _ = code_of(pos.customer_balance, CB, P1)
    check("X41_06_customer_balance_no_existence_oracle", c1 == c2 == "CUSTOMER_NOT_SELECTED", f"{c1} / {c2}")
    frappe.set_user("Administrator")
    sold = frappe.db.count("Sales Invoice", {"customer": CB, "docstatus": 1})
    check("X41_07_nothing_was_sold_to_the_customer_not_looked_up", sold == 1, f"invoices={sold} (the fixture's one)")

    # after an exact-mobile lookup the same cashier may sell to him and redeem (the screen's path stays alive)
    frappe.set_user(email)
    code, _m, look = code_of(pos.customer_lookup, P1, MB)
    check("X41_08_lookup_works", code == "ok" and look and look.get("loyalty_points") == 900, code)
    code, msg, _r = code_of(pos.submit_invoice, sale(customer=CB, redeem_loyalty_points=5000))
    check("X41_09_after_lookup_over_redemption_is_refused_by_the_balance_rule", code == "LOYALTY_BALANCE", f"{code} {msg[:120]}")
    code, msg, r = code_of(pos.submit_invoice, sale(customer=CB))
    check("X41_10_after_lookup_a_sale_goes_through", code == "ok" and r and r.get("status") == "created", f"{code} {msg[:120]}")

    # a customer created by the cashier inside a sale: the insert works under the Customer hook, he may read it, not the others
    NM = mobile()
    code, msg, r = code_of(pos.submit_invoice, sale(customer_phone=NM, customer_name="X41 New Customer"))
    new = frappe.db.get_value("Customer", {"paris_mobile": NM}, "name")
    check("X41_11_new_customer_created_in_a_sale", code == "ok" and bool(new), f"{code} {msg[:120]}")
    if new:
        code, _m, doc = code_of(frappe.get_doc, "Customer", new)
        ok_read = frappe.has_permission("Customer", "read", new)
        check("X41_12_cashier_reads_the_customer_he_created", ok_read, f"read={ok_read}")
    other_read = frappe.has_permission("Customer", "read", walk)
    check("X41_13_walk_in_stays_readable", other_read, f"read={other_read}")
    code, _m, rows = code_of(frappe.get_list, "Customer", fields=["name", "paris_mobile"], limit_page_length=0)
    check("X41_14_customer_list_is_empty_for_the_cashier", code == "ok" and not rows, f"{code} rows={len(rows or [])}")
    frappe.set_user("Administrator")
    admin_rows = frappe.get_list("Customer", limit_page_length=3)
    check("X41_15_administrator_still_lists_customers", len(admin_rows) > 0, f"rows={len(admin_rows)}")

    # over HTTP, a second cashier session that never looked CB up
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
            except Exception:  # noqa: BLE001
                pass
        if s:
            # a fresh lookup grant is per user, so use a second cashier for the HTTP probe
            email2 = f"x41.cashier2.{TAG}@test.example"
            u2 = frappe.get_doc({"doctype": "User", "email": email2, "first_name": "X41", "last_name": "Two", "send_welcome_email": 0, "enabled": 1}).insert(ignore_permissions=True)
            u2.add_roles("Desk User", "PARIS Cashier")
            from frappe.utils.password import update_password
            update_password(email2, PW)
            prof = frappe.get_doc("POS Profile", P1)
            prof.append("applicable_for_users", {"user": email2, "default": 0})
            prof.flags.ignore_mandatory = True     # X4_3 N4: Document.save has no ignore_mandatory argument (TypeError); the flag is the right way
            prof.save(ignore_permissions=True)
            # X4_3: ERPNext allows one open shift per profile and the open one is cashier 1's; hand it to cashier 2 (fixture only), else the refusal is NO_OPEN_SHIFT
            frappe.db.set_value("POS Opening Entry", {"pos_profile": P1, "status": "Open", "docstatus": 1}, "user", email2)
            frappe.db.commit()
            t2 = requests.Session()
            t2.headers["Host"] = "frontend"
            if t2.post(BASE + "/api/method/login", data={"usr": email2, "pwd": PW}, timeout=30).status_code == 200:
                r = t2.post(BASE + "/api/method/paris_erp.api.pos.submit_invoice", data={"payload": sale(customer=CB, redeem_loyalty_points=5000)}, timeout=120)
                check("X41_H1_http_submit_invoice_unlooked_customer_refused_no_figures", r.status_code < 500 and "CUSTOMER_NOT_SELECTED" in r.text
                      and not any(f in r.text for f in figures), f"HTTP {r.status_code} {' '.join(r.text.split())[:120]}")
                r = t2.get(BASE + "/api/resource/Customer", params={"fields": json.dumps(["name", "paris_mobile"]), "limit_page_length": 0}, timeout=60)
                check("X41_H2_http_customer_list_gives_no_mobile", r.status_code < 500 and MB not in r.text, f"HTTP {r.status_code}")
            else:
                check("X41_H0_second_cashier_login", False, "second cashier login failed; the HTTP checks did not run")
        else:
            check("X41_H0_http_session", False, "no HTTP session; the HTTP checks did not run")
    except Exception as e:  # noqa: BLE001
        check("X41_H0_http_section", False, f"did not run: {type(e).__name__} {str(e)[:150]}")
    frappe.set_user("Administrator")
