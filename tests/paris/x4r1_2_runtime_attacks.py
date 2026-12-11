"""X4r1_2 (OFF-1 round 3, R4r1 N1/N2): a till user reads no Contact of a customer he did not look up (list, Dynamic Link join, /api/resource, document read),
keeps the contact of the walk-in, a looked-up and a self-created customer; offline sync answers a missing and an existing customer alike and
posts a valid offline sale only for a customer he looked up. Run in `bench --site frontend console` (D-092). Fake data only.
Prints CHECK x4r12 <name>=PASS|FAIL. Never weakened (D-072). A probe that cannot run prints FAIL, never a silent pass."""
import json
import secrets

import frappe
from frappe.utils import add_days, now_datetime, nowdate

TAG = secrets.token_hex(3)
PW = "X4r12-" + secrets.token_urlsafe(18)


def check(name, ok, detail=""):
    print(f"CHECK x4r12 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


def call(fn, *a, **kw):
    try:
        return "ok", fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return "err:" + type(e).__name__, None


def mobile():
    return "0102" + "".join(str(secrets.randbelow(10)) for _ in range(7))


frappe.set_user("Administrator")
company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
abbr = frappe.db.get_value("Company", company, "abbr")
F = {}
try:
    wh = f"X4r12 BR1 {TAG} - {abbr}"
    if not frappe.db.exists("Warehouse", wh):
        frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"X4r12 BR1 {TAG}", "company": company}).insert(ignore_permissions=True)
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    def contact_of(cust, mob):
        c = frappe.db.get_value("Dynamic Link", {"parenttype": "Contact", "link_doctype": "Customer", "link_name": cust}, "parent")
        if not c:
            c = frappe.get_doc({"doctype": "Contact", "first_name": f"X4r12 {cust}", "mobile_no": mob, "phone_nos": [{"phone": mob, "is_primary_mobile_no": 1}],
                                "links": [{"link_doctype": "Customer", "link_name": cust}]}).insert(ignore_permissions=True).name
        return c

    from frappe.utils.password import update_password
    email = f"x4r12.cashier.{TAG}@test.example"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "X4r12", "last_name": "Cashier", "send_welcome_email": 0, "enabled": 1})
    u.insert(ignore_permissions=True)
    u.add_roles("Desk User", "PARIS Cashier")
    update_password(email, PW)
    MW, MB, MC, MD = mobile(), mobile(), mobile(), mobile()
    walk = customer(f"X4r12 Walk {TAG}", MW)
    CB = customer(f"X4r12 Bravo {TAG}", MB)
    CC = customer(f"X4r12 Charlie {TAG}", MC)
    CD = customer(f"X4r12 Delta {TAG}", MD)      # never looked up by anybody (the HTTP checks)
    KW, KB, KC, KD = contact_of(walk, MW), contact_of(CB, MB), contact_of(CC, MC), contact_of(CD, MD)
    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == company for a in cash.accounts):
        cash.append("accounts", {"company": company, "default_account": frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")})
        cash.save(ignore_permissions=True)
    P1 = f"X4r12 POS {TAG}"
    frappe.get_doc({"doctype": "POS Profile", "__newname": P1, "name": P1, "company": company, "customer": walk, "warehouse": wh, "allow_partial_payment": 1,
                    "currency": frappe.db.get_value("Company", company, "default_currency"),
                    "payments": [{"mode_of_payment": "Cash", "default": 1}], "applicable_for_users": [{"user": email, "default": 1}]}).insert(ignore_permissions=True, ignore_mandatory=True)
    item = frappe.get_doc({"doctype": "Item", "item_code": f"X4R12-SVC-{TAG}", "item_name": "X4r12 service", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                           "is_stock_item": 0, "stock_uom": "Nos"}).insert(ignore_permissions=True)
    pl = frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name")
    frappe.db.set_value("POS Profile", P1, "selling_price_list", pl)
    frappe.get_doc({"doctype": "Item Price", "item_code": item.name, "price_list": pl, "price_list_rate": 100}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": now_datetime(), "posting_date": nowdate(), "company": company, "pos_profile": P1,
                    "user": email, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]}).insert(ignore_permissions=True).submit()
    frappe.db.commit()
    F["ok"] = True
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    frappe.db.rollback()
    check("00_fixture", False, repr(e))


def offline_sale(**extra):
    p = {"client_uuid": secrets.token_hex(8), "pos_profile": P1, "offline": 1, "offline_created_at": str(now_datetime())[:19],
         "items": [{"item_code": item.name, "qty": 1, "discount_percentage": 0}], "payments": [{"mode_of_payment": "Cash", "amount": 100}]}
    p.update(extra)
    return p


def sync(*sales):
    code, res = call(pos.sync_offline, json.dumps(list(sales)))
    return code, ((res or {}).get("results") or [{}])


if F.get("ok"):
    check("00_fixture", True, f"{P1} {CB}")
    from paris_erp.api import pos
    import frappe.client as FC

    frappe.set_user(email)
    # ---- N1: Contact
    code, rows = call(FC.get_list, "Contact", fields=["name", "mobile_no", "phone"], limit_page_length=0)
    blob = json.dumps(rows or [], default=str)
    check("C1_contact_list_gives_no_mobile_of_a_customer_not_looked_up", code == "ok" and MB not in blob and MC not in blob, f"{code} rows={len(rows or [])}")
    code, rows = call(FC.get_list, "Contact", fields=["`tabContact`.name", "`tabDynamic Link`.link_name", "mobile_no"],
                      filters=[["Dynamic Link", "link_doctype", "=", "Customer"]], limit_page_length=0)
    blob = json.dumps(rows or [], default=str)
    check("C2_no_customer_to_mobile_map_through_dynamic_link", code == "ok" and CB not in blob and CC not in blob and MB not in blob, f"{code} rows={len(rows or [])}")
    check("C3_contact_document_of_a_customer_not_looked_up_is_refused", not frappe.has_permission("Contact", "read", KB), "")
    code, _d = call(FC.get, "Contact", KB)
    check("C3b_frappe_client_get_contact_refused", code.startswith("err:"), code)
    code, rows = call(FC.get_list, "Contact", filters={"mobile_no": MB}, fields=["name"])
    check("C3c_filter_by_mobile_finds_no_contact", code == "ok" and not rows, f"{code} {rows}")
    check("C4_walk_in_contact_stays_readable", frappe.has_permission("Contact", "read", KW), "")
    # after the exact-mobile lookup the screen's path works
    code, look = call(pos.customer_lookup, P1, MB)
    check("C5_lookup_works", code == "ok", code)
    check("C6_contact_of_a_looked_up_customer_is_readable", frappe.has_permission("Contact", "read", KB), "")
    check("C6b_other_customer_contact_still_closed", not frappe.has_permission("Contact", "read", KC), "")
    NM = mobile()
    code, res = call(pos.submit_invoice, json.dumps({"client_uuid": secrets.token_hex(8), "pos_profile": P1, "customer_phone": NM, "customer_name": "X4r12 New",
                                                     "items": [{"item_code": item.name, "qty": 1, "discount_percentage": 0}],
                                                     "payments": [{"mode_of_payment": "Cash", "amount": 100}]}))
    new = frappe.db.get_value("Customer", {"paris_mobile": NM}, "name")
    check("C7_new_customer_still_created_in_a_sale", code == "ok" and bool(new), code)
    newc = frappe.db.get_value("Dynamic Link", {"parenttype": "Contact", "link_doctype": "Customer", "link_name": new}, "parent") if new else None
    check("C8_cashier_reads_the_contact_of_the_customer_he_created", bool(newc) and frappe.has_permission("Contact", "read", newc), f"contact={newc}")
    frappe.set_user("Administrator")
    check("C9_administrator_still_lists_contacts", len(frappe.get_list("Contact", limit_page_length=3)) > 0, "")

    # ---- N2: sync
    frappe.set_user(email)
    code, rm = sync(offline_sale(customer="X4r12 nobody " + TAG))
    code2, re_ = sync(offline_sale(customer=CC))
    a, b = rm[0], re_[0]
    check("S5_sync_missing_and_existing_not_looked_up_answer_alike", code == code2 == "ok" and (a.get("status"), a.get("code")) == (b.get("status"), b.get("code")) and a.get("status") != "created",
          f"missing=({a.get('status')},{a.get('code')}) existing=({b.get('status')},{b.get('code')})")
    code, rp = sync(offline_sale(customer_phone=MC))
    check("S7_sync_by_phone_of_a_customer_not_looked_up_is_not_sold", code == "ok" and rp[0].get("status") != "created", f"{rp[0].get('status')} {rp[0].get('code')}")
    code, rc = sync(offline_sale(customer=CC, payments=[{"mode_of_payment": "Cash", "amount": 1}]))
    check("S8_sync_credit_sale_not_looked_up_is_not_sold", code == "ok" and rc[0].get("status") != "created", f"{rc[0].get('status')} {rc[0].get('code')}")
    frappe.set_user("Administrator")
    check("S6_nothing_was_sold_to_the_customer_not_looked_up", frappe.db.count("Sales Invoice", {"customer": CC, "docstatus": 1}) == 0, "")
    frappe.set_user(email)
    code, _l = call(pos.customer_lookup, P1, MC)
    code, rl = sync(offline_sale(customer=CC))
    check("S9_sync_after_lookup_by_id_is_posted", code == "ok" and rl[0].get("status") == "created", f"{rl[0].get('status')} {rl[0].get('code')}")
    code, rl = sync(offline_sale(customer_phone=MC))
    check("S10_sync_after_lookup_by_phone_is_posted", code == "ok" and rl[0].get("status") == "created", f"{rl[0].get('status')} {rl[0].get('code')}")
    frappe.set_user("Administrator")

    # ---- HTTP
    try:
        import requests
        s, BASE = None, None
        for base in ("http://frontend:8080", "http://localhost:8000"):
            try:
                t = requests.Session()
                t.headers["Host"] = "frontend"
                if t.post(base + "/api/method/login", data={"usr": email, "pwd": PW}, timeout=30).status_code == 200:
                    s, BASE = t, base
                    break
            except Exception:  # noqa: BLE001
                pass
        if not s:
            check("H0_http_session", False, "no HTTP session could be opened: the HTTP checks did not run")
        else:
            r = s.get(BASE + "/api/resource/Contact", params={"fields": json.dumps(["name", "mobile_no", "phone"]), "limit_page_length": 0}, timeout=60)
            check("CH1_http_contact_list_gives_no_mobile_of_a_customer_not_looked_up", r.status_code < 500 and MD not in r.text, f"HTTP {r.status_code}")
            r = s.get(BASE + f"/api/resource/Contact/{KD}", timeout=60)
            check("CH2_http_contact_document_of_another_customer_refused", r.status_code in (403, 404) and MD not in r.text, f"HTTP {r.status_code}")
    except Exception as e:  # noqa: BLE001
        check("H0_http_section", False, f"did not run: {type(e).__name__}")
    frappe.set_user("Administrator")
