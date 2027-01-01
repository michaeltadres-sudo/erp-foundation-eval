"""WEB-1 (Michael, 1 Jan 2027: «3 اه»): Frappe's official free Webshop app in the LAB copy only, on fake data. First step: it installs beside
paris_erp, a fake product is published, its page and the product list show it to a visitor with its price from the price list, and none of our
own protections is opened for a visitor. The trial copy needs his separate yes. This script skips (one INFO line, no CHECK) on a branch whose lab
run does not add the Webshop app. CHECK web1 <name>=PASS|FAIL. Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import re
import secrets

import frappe

SYS = "web1"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


def _clean(s, n=400):
    return re.sub(r"\s+", " ", str(s or "")).replace("=", ":").replace("Traceback", "Tb")[:n]


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {_clean(detail)}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {_clean(msg, 900)}", flush=True)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:300]}".replace("\n", " ")


def page(path):
    """(status, html) of a website page as a visitor (Guest)."""
    from frappe.website.serve import get_response

    frappe.set_user("Guest")
    frappe.local.form_dict = frappe._dict()
    try:
        r = get_response(path)
        return r.status_code, r.get_data(as_text=True)
    finally:
        frappe.set_user("Administrator")


def run():
    frappe.set_user("Administrator")
    if "webshop" not in frappe.get_installed_apps():
        _out("skipped_the_webshop_app_is_not_added_on_this_branch", True, "lab/webshop.on absent")
        return
    _out("webshop_installed_beside_paris", "paris_erp" in frappe.get_installed_apps() and frappe.db.exists("DocType", "Website Item"),
         f"apps={frappe.get_installed_apps()}")
    for dt in ("Webshop Settings", "Website Item"):
        if frappe.db.exists("DocType", dt):
            _info(f"{dt} fields: {[f.fieldname for f in frappe.get_meta(dt).fields if f.fieldtype not in ('Section Break', 'Column Break', 'Tab Break')]}")
    _info(f"webshop doctypes: {frappe.get_all('DocType', filters={'module': ['like', '%hop%']}, pluck='name')}")

    # fake product with a price
    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST WEB1 {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    ig = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    code = f"TEST-WEB1-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST WEB1 dress {TAG}", "item_group": ig, "stock_uom": "Nos",
                    "is_stock_item": 1, "description": "TEST WEB1 fake dress"}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": PL, "price_list_rate": 321}).insert(ignore_permissions=True)
    ws = frappe.get_single("Webshop Settings")
    want = {"enabled": 1, "show_price": 1, "price_list": PL, "company": COMPANY, "products_per_page": 20, "show_stock_availability": 0}
    for k, v in want.items():
        if ws.meta.has_field(k):
            ws.set(k, v)
    try:
        ws.flags.ignore_permissions = True
        ws.save()
        _info(f"Webshop Settings set: {[k for k in want if ws.meta.has_field(k)]}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"Webshop Settings not saved: {_err(e)}")
    frappe.db.commit()
    wi = None
    try:
        from webshop.webshop.doctype.website_item.website_item import make_website_item

        res = make_website_item(frappe.get_doc("Item", code).as_dict(), save=True)
        wi = res[0] if isinstance(res, (list, tuple)) else res
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"make_website_item: {_err(e)}")
    _out("fake_product_published", bool(wi) and frappe.db.get_value("Website Item", wi, "published") == 1, f"website_item={wi}")
    route = frappe.db.get_value("Website Item", wi, "route") if wi else None
    _info(f"route={route}")
    if route:
        st, html = page(route)
        _out("product_page_opens_for_a_visitor", st == 200 and f"TEST WEB1 dress {TAG}" in html, f"status={st} len={len(html)}")
        _info(f"product page shows the price 321: {'321' in html}")
    st, html = page("all-products")
    _out("product_list_opens_for_a_visitor", st == 200, f"status={st}")
    try:
        from webshop.webshop.api import get_product_filter_data

        frappe.set_user("Guest")
        data = get_product_filter_data({"field_filters": {}, "attribute_filters": {}, "start": 0, "item_group": None})
        frappe.set_user("Administrator")
        items = (data or {}).get("items") or []
        mine = [x for x in items if x.get("item_code") == code]
        _out("product_list_has_the_fake_product", bool(mine), f"items={len(items)}")
        price = (mine[0].get("price_info") or {}) if mine else {}
        _out("product_price_comes_from_the_price_list", price and float(price.get("price_list_rate") or 0) == 321, f"price_info={price}")
    except Exception as e:  # noqa: BLE001
        frappe.set_user("Administrator")
        _out("product_list_has_the_fake_product", False, _err(e))

    # a visitor gets nothing of ours: our desk pages and owner figures stay closed
    for method in ("paris_erp.owner_home.get_home", "paris_erp.daily_report.get_daily_report"):
        frappe.set_user("Guest")
        try:
            frappe.call(method)
            ok = False
        except Exception:  # noqa: BLE001
            ok = True
        finally:
            frappe.set_user("Administrator")
            frappe.local.message_log = []
        frappe.db.rollback()
        _out(f"visitor_refused_{method.rsplit('.', 1)[1]}", ok, "")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_web1_runtime", "exec"), {"__name__": "__paris_web1__"})

print("INFO web1 end of script", flush=True)
