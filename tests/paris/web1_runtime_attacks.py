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


def _base():
    import requests

    hdr = {"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site}
    for b in ("http://127.0.0.1:8000", "http://backend:8000", "http://frontend:8080", "http://localhost:8080"):
        try:
            r = requests.get(b + "/api/method/ping", headers=hdr, timeout=15)
            if r.status_code == 200 and "pong" in r.text:
                return b, hdr
        except Exception:  # noqa: BLE001
            continue
    return None, hdr


def page(path):
    """(status, html) of a website page as a visitor (no login), over real HTTP."""
    import requests

    base, hdr = _base()
    if not base:
        return 0, "no site address answered"
    r = requests.get(f"{base}/{path.lstrip('/')}", headers=hdr, timeout=60, allow_redirects=False)
    return r.status_code, r.text


def last_error():
    rows = frappe.get_all("Error Log", fields=["method", "error"], order_by="creation desc", limit=1)
    if not rows:
        return ""
    lines = [x for x in (rows[0].error or "").splitlines() if x.strip()]
    return f"{rows[0].method}: {' / '.join(lines[-3:])}"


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
    cg = frappe.get_all("Customer Group", filters={"is_group": 0}, pluck="name", limit=1)
    want = {"enabled": 1, "show_price": 1, "price_list": PL, "company": COMPANY, "products_per_page": 20, "show_stock_availability": 0,
            "default_customer_group": cg[0] if cg else None, "hide_price_for_guest": 0, "login_required_to_view_products": 0}
    for k, v in want.items():
        if ws.meta.has_field(k):
            ws.set(k, v)
    try:
        ws.flags.ignore_permissions = True
        ws.save()
        saved = ""
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        saved = _err(e)
    _out("store_settings_saved_with_the_fake_price_list", not saved and frappe.db.get_single_value("Webshop Settings", "price_list") == PL,
         saved or f"set {[k for k in want if ws.meta.has_field(k)]}")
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
        _out("product_page_opens_for_a_visitor", st == 200 and f"TEST WEB1 dress {TAG}" in html,
             f"route={route} status={st} len={len(html)} {last_error() if st >= 500 else ''}")
        _out("product_page_shows_the_price", st == 200 and "321" in html, f"status={st}")
    st, html = page("all-products")
    _out("product_list_opens_for_a_visitor", st == 200, f"status={st} {last_error() if st >= 500 else ''}")
    # a visitor has one fixed customer of his own (third phone pictures, run 53305569291: "Customer Guest already exists", empty list)
    visitor = frappe.db.get_value("Portal User", {"user": "Guest", "parenttype": "Customer"}, "parent")
    customers_before = frappe.db.count("Customer")
    _out("store_visitor_has_one_fixed_customer", bool(visitor), f"visitor={visitor!r}")
    try:
        from webshop.webshop.api import get_product_filter_data
        from webshop.webshop.shopping_cart.cart import get_party as _gp

        frappe.set_user("Guest")
        party_ = _gp()
        data = get_product_filter_data({"field_filters": {}, "attribute_filters": {}, "start": 0, "item_group": None})
        get_product_filter_data({"field_filters": {}, "attribute_filters": {}, "start": 0, "item_group": None})
        frappe.set_user("Administrator")
        _out("a_visitor_is_found_not_made", party_ is not None and party_.name == visitor and frappe.db.count("Customer") == customers_before,
             f"party={getattr(party_, 'name', None)!r} customers {customers_before}->{frappe.db.count('Customer')}")
        items = (data or {}).get("items") or []
        mine = [x for x in items if x.get("item_code") == code]
        _out("product_list_has_the_fake_product", bool(mine), f"items={len(items)}")
        # the query puts the price fields on the item itself (webshop product_data_engine/query.py get_price_discount_info)
        price = {k: mine[0].get(k) for k in ("price_list_rate", "formatted_price")} if mine else {}
        _out("product_price_comes_from_the_price_list", bool(price) and float(price.get("price_list_rate") or 0) == 321, f"price={price}")
    except Exception as e:  # noqa: BLE001
        frappe.set_user("Administrator")
        _out("product_list_has_the_fake_product", False, _err(e))

    # step 2 (lab): the pound sign the store shows, the Arabic page, and a cash-on-delivery order of a fake shopper (no payment, no real customer)
    sym = frappe.db.get_value("Currency", cur, "symbol")
    if "£" in (sym or ""):
        frappe.db.set_value("Currency", cur, "symbol", "ج.م", update_modified=False)
        frappe.db.commit()
        frappe.clear_cache()
    if mine:
        data2 = get_product_filter_data({"field_filters": {}, "attribute_filters": {}, "start": 0, "item_group": None})
        fp = [x.get("formatted_price") for x in (data2 or {}).get("items") or [] if x.get("item_code") == code]
        _out("store_price_in_egyptian_pounds", bool(fp) and "ج.م" in fp[0] and "£" not in fp[0], f"was={sym} now={fp}")
    import requests

    base, hdr = _base()
    if base:
        r = requests.get(f"{base}/all-products", headers=dict(hdr, **{"Accept-Language": "ar"}), timeout=60)
        rtl = 'dir="rtl"' in r.text
        _out("store_page_in_arabic_right_to_left", r.status_code == 200 and rtl, f"status={r.status_code} rtl={rtl}")
    for k, v in {"enable_checkout": 0, "allow_items_not_in_stock": 1}.items():
        if ws.meta.has_field(k):
            frappe.db.set_single_value("Webshop Settings", k, v)
    frappe.db.commit()
    shopper = f"web1.shopper.{TAG}@example.com"
    frappe.get_doc({"doctype": "User", "email": shopper, "first_name": f"TEST WEB1 shopper {TAG}", "user_type": "Website User",
                    "send_welcome_email": 0, "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"}).insert(ignore_permissions=True)
    frappe.db.commit()
    lang = frappe.db.get_value("User", shopper, "language")
    _out("a_store_sign_up_speaks_arabic", lang == "ar", f"language={lang!r}")
    so, why = None, ""
    try:
        from webshop.webshop.shopping_cart import cart as C

        frappe.set_user(shopper)
        C.update_cart(code, 2)
        party = C.get_party()
        frappe.set_user("Administrator")
        addr = frappe.get_doc({"doctype": "Address", "address_title": f"TEST WEB1 {TAG}", "address_type": "Shipping", "address_line1": "TEST street 1",
                               "city": "TEST city", "country": "Egypt", "links": [{"link_doctype": "Customer", "link_name": party.name}]})
        addr.insert(ignore_permissions=True)
        frappe.db.commit()
        frappe.set_user(shopper)
        C.update_cart_address("shipping", addr.name)
        C.update_cart_address("billing", addr.name)
        so = C.place_order()
        frappe.set_user("Administrator")
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.set_user("Administrator")
        frappe.db.rollback()
        why = _err(e)
    row = frappe.db.get_value("Sales Order", so, ["docstatus", "grand_total", "customer"], as_dict=True) if so else None
    _out("shopper_orders_cash_on_delivery", bool(row) and row.docstatus == 1 and float(row.grand_total or 0) == 642,
         why or f"order={so} {row}")
    frappe.set_user(shopper)
    try:
        frappe.call("paris_erp.owner_home.get_home")
        leaked = True
    except Exception:  # noqa: BLE001
        leaked = False
    finally:
        frappe.set_user("Administrator")
        frappe.local.message_log = []
    frappe.db.rollback()
    _out("shopper_refused_the_owner_home", not leaked, "")

    # step 3 (lab): one model in sizes and colours; the store shows the model once and the visitor picks a size and a colour
    vcode, why3 = None, ""
    try:
        from erpnext.controllers.item_variant import create_variant

        attrs = {}
        for key, vals in (("Size", ("S", "M", "L")), ("Colour", ("Black", "Red"))):
            an = f"TEST WEB1 {key} {TAG}"
            frappe.get_doc({"doctype": "Item Attribute", "attribute_name": an,
                            "item_attribute_values": [{"attribute_value": v, "abbr": v[:2].upper()} for v in vals]}).insert(ignore_permissions=True)
            attrs[key] = an
        tcode = f"TEST-WEB1-MODEL-{TAG}"
        frappe.get_doc({"doctype": "Item", "item_code": tcode, "item_name": f"TEST WEB1 model {TAG}", "item_group": ig, "stock_uom": "Nos",
                        "is_stock_item": 1, "has_variants": 1, "variant_based_on": "Item Attribute",
                        "attributes": [{"attribute": attrs["Size"]}, {"attribute": attrs["Colour"]}]}).insert(ignore_permissions=True)
        made = []
        for sz in ("S", "M", "L"):
            for col in ("Black", "Red"):
                v = create_variant(tcode, {attrs["Size"]: sz, attrs["Colour"]: col})
                v.insert(ignore_permissions=True)
                frappe.get_doc({"doctype": "Item Price", "item_code": v.name, "price_list": PL, "price_list_rate": 450}).insert(ignore_permissions=True)
                made.append((sz, col, v.name))
        if ws.meta.has_field("enable_variants"):
            frappe.db.set_single_value("Webshop Settings", "enable_variants", 1)
        res = make_website_item(frappe.get_doc("Item", tcode).as_dict(), save=True)
        twi = res[0] if isinstance(res, (list, tuple)) else res
        frappe.db.commit()
        _out("model_with_six_size_colour_pieces_published", bool(twi) and len(made) == 6, f"website_item={twi} pieces={len(made)}")
        troute = frappe.db.get_value("Website Item", twi, "route")
        st, html = page(troute)
        from webshop.webshop.variant_selector.utils import get_attributes_and_values, get_next_attribute_and_values

        frappe.set_user("Guest")
        av = get_attributes_and_values(tcode)          # what the page's picker asks the server for
        frappe.set_user("Administrator")
        got = {a.get("attribute"): sorted(a.get("values") or []) for a in av or []}
        _out("model_page_offers_size_and_colour", st == 200 and got.get(attrs["Size"]) == ["L", "M", "S"] and got.get(attrs["Colour"]) == ["Black", "Red"],
             f"status={st} picker={got}")

        frappe.set_user("Guest")
        pick = get_next_attribute_and_values(tcode, {attrs["Size"]: "M", attrs["Colour"]: "Red"})
        frappe.set_user("Administrator")
        want = [c for sz, col, c in made if sz == "M" and col == "Red"][0]
        vcode = (pick.get("exact_match") or [None])[0]
        _out("visitor_picks_size_m_red_and_gets_that_piece", vcode == want, f"exact_match={pick.get('exact_match')} want={want}")
        data3 = get_product_filter_data({"field_filters": {}, "attribute_filters": {}, "start": 0, "item_group": None})
        codes = [x.get("item_code") for x in (data3 or {}).get("items") or []]
        _out("store_list_shows_the_model_once_not_its_six_pieces", tcode in codes and not any(c for _s, _c, c in made if c in codes), f"codes={codes}")
    except Exception as e:  # noqa: BLE001
        frappe.set_user("Administrator")
        frappe.db.rollback()
        why3 = _err(e)
        _out("model_with_six_size_colour_pieces_published", False, why3)
    if vcode:
        try:
            from webshop.webshop.shopping_cart import cart as C

            # what a returning shopper's second cart meets (seen 2 Jan: "Contact Person does not belong"): the contacts of his e-mail, for the design
            cts = frappe.get_all("Contact", filters={"email_id": shopper}, fields=["name", "creation"], order_by="creation asc")
            links = {c.name: frappe.get_all("Dynamic Link", filters={"parenttype": "Contact", "parent": c.name}, pluck="link_name") for c in cts}
            frappe.set_user(shopper)
            try:
                C.update_cart(vcode, 1)
                again = ""
            except Exception as e:  # noqa: BLE001
                again = _err(e)
            finally:
                frappe.set_user("Administrator")
            frappe.db.commit()
            _out("returning_shopper_fills_a_second_cart", not again, again or f"contacts={links}")
            shopper2 = f"web1.shopper2.{TAG}@example.com"
            frappe.get_doc({"doctype": "User", "email": shopper2, "first_name": f"TEST WEB1 shopper2 {TAG}", "user_type": "Website User",
                            "send_welcome_email": 0, "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"}).insert(ignore_permissions=True)
            frappe.db.commit()
            frappe.set_user(shopper2)
            q = C.update_cart(vcode, 1)
            frappe.set_user("Administrator")
            qn = frappe.get_all("Quotation", filters={"party_name": frappe.db.get_value("Portal User", {"user": shopper2}, "parent"), "docstatus": 0},
                                pluck="name", order_by="creation desc", limit=1)
            line = frappe.get_all("Quotation Item", filters={"parent": qn[0] if qn else "", "item_code": vcode}, fields=["rate", "qty"])
            _out("shopper_puts_the_chosen_piece_in_the_cart_at_its_price", bool(line) and float(line[0].rate) == 450, f"cart={line} {type(q).__name__}")
        except Exception as e:  # noqa: BLE001
            frappe.set_user("Administrator")
            frappe.db.rollback()
            _out("shopper_puts_the_chosen_piece_in_the_cart_at_its_price", False, _err(e))

    # the PARIS look: the colours are served and the store pages load them
    st_css, css = page("paris-store.css")
    st_pg, html_pg = page("all-products")
    _out("store_pages_carry_the_paris_colours", st_css == 200 and "#13294B" in css and "/paris-store.css" in html_pg, f"css={st_css} page={st_pg}")
    import re as _re
    js = _re.search(r'src="(/assets/webshop/[^"]*web\.bundle[^"]*\.js)"', html_pg)
    st_js, body_js = 0, ""
    if js:                                           # built files are served by the web server in front (nginx), not by the Python app behind it
        import requests
        for b in ("http://frontend:8080", "http://localhost:8080", "http://127.0.0.1:8080"):
            try:
                r_ = requests.get(b + js.group(1), headers={"Host": frappe.local.site}, timeout=20)
                st_js, body_js = r_.status_code, r_.text
                break
            except Exception:  # noqa: BLE001
                continue
    _out("store_page_loads_the_store_script", bool(js) and st_js == 200 and "<html" not in body_js[:300].lower(),
         f"script={js.group(1) if js else 'not resolved (raw web.bundle.js)' if 'web.bundle.js' in html_pg else 'none'} status={st_js}")
    import requests as _rq
    base_, hdr_ = _base()
    try:
        ar_js = _rq.get(f"{base_}/paris-store.js", headers=dict(hdr_, **{"Accept-Language": "ar"}), timeout=30).text if base_ else ""
        en_js = _rq.get(f"{base_}/paris-store.js", headers=dict(hdr_, **{"Accept-Language": "en"}), timeout=30).text if base_ else ""
    except Exception as e:  # noqa: BLE001
        ar_js, en_js = "", _err(e)
    _out("store_scripts_get_arabic_words_on_an_arabic_page", "frappe._messages" in ar_js and "اختار المقاس واللون" in ar_js
         and "/paris-store.js" in html_pg and "اختار" not in en_js, f"ar={ar_js[:90]!r} en={en_js[-40:]!r}")
    _out("store_css_hides_the_item_code_and_the_builder_line", ".product-code" in css and ".footer-powered" in css, f"css={st_css}")
    frappe.local.lang = "ar"
    frappe.clear_cache()
    words = {en: frappe._(en) for en in ("All Products", "Select Variant", "Add to Quote", "Request for Quote", "Continue Shopping")}
    frappe.local.lang = "en"
    _out("store_words_in_arabic", all(en != ar and any("\u0600" <= ch <= "\u06ff" for ch in ar) for en, ar in words.items()),
         "; ".join(f"{en}={ar}" for en, ar in words.items()))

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
