"""Prepare ERPNext for the hands-on cashier trial: one POS profile on branch 1 and one limited cashier account.
Usage: trial_erpnext.py native|posawesome|paris   (password comes from the CASHIER_PW environment variable)
Creates no sales and opens no shift, so the person testing starts from the same stock in every system."""
import os
import sys

import requests

from erp_api import COMPANY, URL, call, get_doc, get_list, insert, wh
from erp_setup import ensure_pos_masters

MODE, PW = sys.argv[1], os.environ["CASHIER_PW"]
CASHIER, CUST = "cashier@test.example", "TEST Walk-in Customer"

# ERPNext 16 lets only Sales Manager open/close a POS shift and only Accounts User create POS sales.
ROLES = ["Sales User", "Sales Manager", "Accounts User", "Stock User"]
PROFILE = "TEST POS BR1" if MODE == "native" else "TEST PA BR1"   # paris: TEST PARIS BR1 (paris_trial below)


def check(name, actual, want):
    print(f"CHECK trial {name}={'PASS' if actual == want else 'FAIL'} expected={want} actual={actual}", flush=True)


def paris_trial():
    """trial/TARGET = paris: the PARIS cashier screen (paris_erp app) on branch 1."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "paris"))
    from pos_ui_setup import ensure_paris_pos

    out = ensure_paris_pos("TEST PARIS BR1", "TEST-WH-BR1", CASHIER, PW)
    print(f"INFO trial paris setup: {out}", flush=True)
    c = requests.Session()
    r = c.post(URL + "/api/method/login", data={"usr": CASHIER, "pwd": PW}, timeout=60)
    check("cashier_can_log_in", r.status_code, 200)
    roles = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": CASHIER, "parenttype": "User"}, parent="User"))
    check("cashier_is_not_an_administrator", [x for x in roles if x in ("System Manager", "Administrator")], [])
    b = c.post(URL + "/api/method/paris_erp.api.pos.bootstrap", data={"pos_profile": "TEST PARIS BR1"}, timeout=300)
    items = len((b.json().get("message") or {}).get("items", [])) if b.ok else 0
    check("cashier_bootstrap_has_items", (b.status_code, items > 0), (200, True))
    sw = c.get(URL + "/paris-pos-sw.js", timeout=60)
    check("service_worker_served", (sw.status_code, "javascript" in sw.headers.get("content-type", "")), (200, True))
    check("cashier_page_paris-pos_opens", c.get(URL + "/desk/paris-pos", timeout=120).status_code, 200)
    stock = sum(b["actual_qty"] for b in get_list("Bin", ["actual_qty"], {"warehouse": wh("TEST-WH-BR1")}))
    check("branch_1_stock_untouched", int(stock), 1060)


if MODE == "paris":
    paris_trial()
    sys.exit(0)


ensure_pos_masters(CUST)
insert({"doctype": "User", "email": CASHIER, "first_name": "TEST", "last_name": "Cashier", "send_welcome_email": 0,
        "new_password": PW, "roles": [{"role": r} for r in ROLES]})
comp = get_doc("Company", COMPANY)
prof = {"doctype": "POS Profile", "__newname": PROFILE, "company": COMPANY, "customer": CUST, "warehouse": wh("TEST-WH-BR1"), "currency": "EGP",
        "selling_price_list": "TEST RETAIL", "write_off_account": comp["write_off_account"], "write_off_cost_center": comp["cost_center"],
        "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1,
        "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}],
        "applicable_for_users": [{"user": CASHIER, "default": 1}]}
if MODE == "posawesome":
    prof.update({"posa_allow_return": 1, "posa_cash_mode_of_payment": "Cash", "posa_allow_delete": 1,
                 "posa_allow_user_to_edit_item_discount": 1, "posa_max_discount_allowed": 100})
insert(prof)

c = requests.Session()
r = c.post(URL + "/api/method/login", data={"usr": CASHIER, "pwd": PW}, timeout=60)
check("cashier_can_log_in", r.status_code, 200)
roles = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": CASHIER, "parenttype": "User"}, parent="User"))
check("cashier_is_not_an_administrator", [x for x in roles if x in ("System Manager", "Administrator")], [])
print("INFO trial cashier roles: " + ", ".join(roles))


def as_cashier(method, **data):
    r = c.post(f"{URL}/api/method/{method}", data=data, timeout=300)
    if r.status_code >= 400:
        print(f"INFO trial cashier call {method.split('.')[-1]} -> {r.status_code}: " + " ".join(r.text.split())[:700], flush=True)
    return r.status_code, (r.json().get("message") if r.headers.get("content-type", "").startswith("application/json") else r.text[:200])


code, seen = as_cashier("frappe.client.get_list", doctype="POS Profile", fields='["name"]')
check("cashier_sees_only_the_trial_profile", (code, [p["name"] for p in (seen or [])]), (200, [PROFILE]))
if MODE == "native":
    code, items = as_cashier("erpnext.selling.page.point_of_sale.point_of_sale.get_items", start=0, page_length=40,
                             price_list="TEST RETAIL", item_group="All Item Groups", pos_profile=PROFILE, search_term="TEST-M01")
    n = len((items or {}).get("items", [])) if isinstance(items, dict) else -1
    check("cashier_item_search_returns_items", (code, n > 0), (200, True))
    code, hit = as_cashier("erpnext.selling.page.point_of_sale.point_of_sale.search_for_serial_or_batch_or_barcode_number", search_value="2901000000007")
    check("cashier_barcode_lookup_works", (code, bool((hit or {}).get("item_code")) if isinstance(hit, dict) else False), (200, True))
else:
    A = "posawesome.posawesome.api."
    code, res = as_cashier(A + "employees.save_cashier_pin", pos_profile=PROFILE, user=CASHIER, new_pin="4826")
    check("cashier_pin_saved_by_the_cashier", (code, bool((res or {}).get("has_pin")) if isinstance(res, dict) else str(res)[:120]), (200, True))
    man = requests.get(URL + "/assets/posawesome/dist/js/version.json", timeout=60)
    loader = (man.json().get("assets") or {}).get("loader", "") if man.status_code == 200 else ""
    lr = requests.get(URL + loader, timeout=60) if loader else None
    css = requests.get(URL + "/assets/posawesome/node_modules/vuetify/dist/vuetify.min.css", timeout=60)
    check("posawesome_stylesheet_served", (css.status_code, "text/css" in css.headers.get("content-type", "")), (200, True))
    check("posawesome_screen_files_served", (man.status_code, lr.status_code if lr is not None else 0, len(lr.content) > 1000 if lr is not None else False), (200, 200, True))
    code, hit = as_cashier(A + "items.get_items_from_barcode", selling_price_list="TEST RETAIL", currency="EGP", barcode="2901000000007")
    check("cashier_barcode_lookup_works", (code, bool((hit or {}).get("item_code")) if isinstance(hit, dict) else str(hit)[:120]), (200, True))
# Opened last: loading a desk page gives the session a CSRF token, after which plain API posts from this script are refused.
page = "posapp" if MODE == "posawesome" else "point-of-sale"
check(f"cashier_page_{page}_opens", c.get(f"{URL}/app/{page}", timeout=120).status_code, 200)
stock = sum(b["actual_qty"] for b in get_list("Bin", ["actual_qty"], {"warehouse": wh("TEST-WH-BR1")}))
check("branch_1_stock_untouched", int(stock), 1060)
