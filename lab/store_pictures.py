"""WEB-1 (lab only, fake data): phone pictures of the lab store for the owner to judge (home list, a model with sizes and colours, the cart,
the cash-on-delivery order). Runs on a lab that has Frappe's Webshop app (a branch holding lab/webshop.on). The fake store data is made in
the site by a small bench script; the pictures are taken at 390 x 844 (a phone) in Arabic and printed as JPEG base64 lines
"STOREPIC <name> <i>/<n> <chunk>" so they can be taken from the run's log. No password is printed: the fake shopper's one is made here.
The shopper account is made with no language of its own, as a sign-up from the store would be (PARIS gives such an account Arabic)."""
import base64
import json
import secrets
import subprocess
import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"
C = "docker compose -f frappe_docker/pwd.yml exec -T backend"

SETUP = r'''
import json
import sys
import frappe
frappe.init(site="frontend", sites_path=".")
frappe.connect()
try:
    frappe.set_user("Administrator")
    tag, shopper, pw = sys.argv[1], sys.argv[2], sys.stdin.read().strip()      # the fake shopper's password comes on stdin, never the command line
    co = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
    cur = frappe.db.get_value("Company", co, "default_currency") or "EGP"
    if "£" in (frappe.db.get_value("Currency", cur, "symbol") or ""):
        frappe.db.set_value("Currency", cur, "symbol", "ج.م", update_modified=False)
    pl = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST STORE {tag}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    ig = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    cg = frappe.get_all("Customer Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    ws = frappe.get_single("Webshop Settings")
    for k, v in {"enabled": 1, "show_price": 1, "price_list": pl, "company": co, "products_per_page": 20, "enable_variants": 1,
                 "default_customer_group": cg, "hide_price_for_guest": 0, "login_required_to_view_products": 0, "enable_checkout": 0,
                 "allow_items_not_in_stock": 1, "show_stock_availability": 0}.items():
        if ws.meta.has_field(k):
            ws.set(k, v)
    ws.flags.ignore_permissions = True
    ws.save()
    from erpnext.controllers.item_variant import create_variant
    from webshop.webshop.doctype.website_item.website_item import make_website_item
    made = {}
    for nm, price in (("فستان سهرة كحلي", 650), ("بلوزة قطن", 320), ("جيبة ميدي", 380)):
        code = f"TEST-STORE-{tag}-{len(made)}"
        frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": nm, "item_group": ig, "stock_uom": "Nos", "is_stock_item": 1,
                        "description": "قطعة تجريبية للمعمل"}).insert(ignore_permissions=True)
        frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": pl, "price_list_rate": price}).insert(ignore_permissions=True)
        made[code] = make_website_item(frappe.get_doc("Item", code).as_dict(), save=True)[0]
    attrs = {}
    for key, vals in (("المقاس", ("S", "M", "L")), ("اللون", ("أسود", "أحمر"))):
        an = key if not frappe.db.exists("Item Attribute", key) else f"{key} {tag}"   # a plain name, as a shop would have it, on a fresh lab
        frappe.get_doc({"doctype": "Item Attribute", "attribute_name": an,
                        "item_attribute_values": [{"attribute_value": v, "abbr": {"أسود": "BLK", "أحمر": "RED"}.get(v, v)} for v in vals]}).insert(ignore_permissions=True)
        attrs[key] = an
    t = f"TEST-STORE-{tag}-MODEL"
    frappe.get_doc({"doctype": "Item", "item_code": t, "item_name": "فستان بونشو (مقاسات وألوان)", "item_group": ig, "stock_uom": "Nos",
                    "is_stock_item": 1, "has_variants": 1, "variant_based_on": "Item Attribute",
                    "attributes": [{"attribute": attrs["المقاس"]}, {"attribute": attrs["اللون"]}]}).insert(ignore_permissions=True)
    var = None
    for sz in ("S", "M", "L"):
        for col in ("أسود", "أحمر"):
            v = create_variant(t, {attrs["المقاس"]: sz, attrs["اللون"]: col})
            v.insert(ignore_permissions=True)
            frappe.get_doc({"doctype": "Item Price", "item_code": v.name, "price_list": pl, "price_list_rate": 450}).insert(ignore_permissions=True)
            if sz == "M" and col == "أحمر":
                var = v.name
    twi = make_website_item(frappe.get_doc("Item", t).as_dict(), save=True)[0]
    u = frappe.get_doc({"doctype": "User", "email": shopper, "first_name": "زبونة تجريبية", "user_type": "Website User", "send_welcome_email": 0,
                        "new_password": pw})
    u.insert(ignore_permissions=True)
    frappe.db.commit()
    print("STORESETUP " + json.dumps({"model_route": frappe.db.get_value("Website Item", twi, "route"), "variant": var,
                                      "first_route": frappe.db.get_value("Website Item", list(made.values())[0], "route")}))
finally:
    frappe.destroy()
'''


def out(name, ok, detail=""):
    print(f"CHECK store_pictures {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip()[:500], flush=True)


def emit(name, png):
    b = base64.b64encode(png).decode()
    parts = [b[i:i + 60000] for i in range(0, len(b), 60000)]
    for i, p in enumerate(parts, 1):
        print(f"STOREPIC {name} {i}/{len(parts)} {p}", flush=True)


def main():
    tag = secrets.token_hex(3)
    shopper = f"store.shopper.{tag}@example.com"
    pw = "T-" + secrets.token_hex(12) + "-Aa9!"
    subprocess.run(f"{C} bash -c 'cat > /tmp/paris_store_lab.py'", shell=True, input=SETUP, text=True, timeout=120)
    p = subprocess.run(f"{C} bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/paris_store_lab.py {tag} {shopper}'",
                       shell=True, input=pw, capture_output=True, text=True, timeout=900)
    info = [ln[11:] for ln in p.stdout.splitlines() if ln.startswith("STORESETUP ")]
    out("fake_store_made", bool(info), "" if info else " ".join((p.stdout + p.stderr).replace(pw, "***").split())[-300:])
    if not info:
        return
    info = json.loads(info[-1])
    with sync_playwright() as pw_:
        br = pw_.chromium.launch()
        ctx = br.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="ar-EG", device_scale_factor=2,
                             extra_http_headers={"Accept-Language": "ar"})
        page = ctx.new_page()
        errors = []
        page.on("console", lambda m: m.type == "error" and errors.append(m.text[:160]))
        page.on("pageerror", lambda e: errors.append(str(e)[:160]))
        shots = {}

        def shot(name, path, full=False, wait_for=None):
            r = page.goto(URL + "/" + path.lstrip("/"), wait_until="networkidle", timeout=90000)
            if wait_for:                                  # the product list is drawn by the page's own script after it loads (the first pictures caught it empty)
                try:
                    page.wait_for_selector(wait_for, timeout=30000)
                    out(f"{name}_shows_its_products", True, wait_for)
                except Exception:
                    out(f"{name}_shows_its_products", False, f"{wait_for} not drawn; page errors: {' | '.join(errors[-3:]) or 'none'}")
            page.wait_for_timeout(1500)
            wide = page.evaluate("document.documentElement.scrollWidth")   # fifth pictures: the list was wider than the phone
            out(f"{name}_fits_the_phone_width", wide <= 392, f"page width {wide} on a 390 screen")
            shots[name] = page.screenshot(type="jpeg", quality=55, full_page=full)
            out(f"{name}_opens", bool(r and r.ok), f"{r.status if r else '-'} {path}")

        shot("1_list", "all-products", full=True, wait_for=".item-card, .list-row")
        shot("2_model", info["model_route"], full=True)
        try:                                              # the size and colour picker, as the shopper sees it after pressing the button
            page.locator(".btn-configure").first.click(timeout=15000)
            page.wait_for_selector(".modal.show, .modal-dialog", timeout=15000)
            page.wait_for_timeout(1500)
            shots["2b_picker"] = page.screenshot(type="jpeg", quality=55)
            out("2b_picker_opens", True)
        except Exception as e:
            out("2b_picker_opens", False, str(e).split("\n")[0][:200])
        shot("3_dress", info["first_route"], full=True)
        r = ctx.request.post(URL + "/api/method/login", form={"usr": shopper, "pwd": pw})
        out("shopper_signs_in", r.ok, str(r.status))
        r = ctx.request.post(URL + "/api/method/webshop.webshop.shopping_cart.cart.update_cart", form={"item_code": info["variant"], "qty": "1"})
        out("shopper_puts_m_red_in_the_cart", r.ok, str(r.status))
        shot("4_cart", "cart", full=True)
        for name, png in shots.items():
            emit(name, png)
        br.close()
    print("RESULT store_pictures done", flush=True)


if __name__ == "__main__":
    main()
