"""WEB-1 (lab only, Michael 1 Jan 2027 «3 اه»): what PARIS adds around Frappe's Webshop app while it is tried in the lab.

A returning shopper's second cart (2 Jan 2027, lab run 53223486682): a Website User gets one Contact when the account is made (no link) and
Webshop makes a second one linked to his Customer at his first cart. For every later cart Webshop picks "the Contact of this e-mail" without
asking which, finds the unlinked one, and ERPNext refuses the cart ("Contact Person does not belong to ..."). Before a shopping-cart Quotation
is validated, its contact is set to the shopper's own Contact linked to that Customer, when there is one. Nothing else in the cart changes, and
nothing happens for any other Quotation or when Webshop is not installed."""
import frappe
from frappe.utils import cstr

STORE_CSS_PATH = "paris-store.css"
STORE_JS_PATH = "paris-store.js"
# Words Webshop's own scripts use that Frappe or ERPNext already have in Arabic: a plain website page gives its scripts none, so the fourth phone
# pictures still showed "Next" under the product list. Their Arabic stays Frappe's and ERPNext's own (taken with frappe._, not written here).
STORE_JS_KNOWN_WORDS = ('Actions', 'Clear', 'Contact Us', 'Discounts', 'Email', 'Full Name', 'In stock', 'Item Code', 'Loading...', 'Message', 'Next', 'Note', 'Organization Name', 'Out of stock', 'Phone Number', 'Published', 'Send', 'Subject', 'Submit')
# PARIS look for the store pages (the same navy and sand as the PARIS bar, paris_nav.js); colours only, Arabic right to left stays Frappe's own
STORE_CSS = (
    ":root{--primary:#13294B;--primary-color:#13294B;--btn-primary:#13294B;--primary-light:#F4F1EA;--paris-sand:#E4DED3;--paris-gold:#B08D57}"
    "body[frappe-session-status]{background:#FBF9F5}"
    ".navbar{background:#13294B !important;border-bottom:3px solid #B08D57}"
    ".navbar .navbar-brand,.navbar .nav-link,.navbar .navbar-brand *{color:#fff !important}"
    ".btn-primary,.btn-primary:hover,.btn-primary:focus{background:#13294B !important;border-color:#13294B !important;color:#fff !important}"
    ".item-card,.card{border:1px solid #E4DED3 !important;border-radius:12px !important;box-shadow:none !important}"
    ".item-card .item-title,.product-title{color:#13294B;font-weight:600}"
    ".item-card .item-price,.product-price{color:#B08D57;font-weight:700}"
    "footer,.web-footer{background:#F4F1EA;border-top:1px solid #E4DED3}"
    # the first phone pictures (2 Jan 2027, run 53285347450): the item code and group under the name, and the builder's line in the footer, are
    # not for a shopper
    ".product-code,.footer-powered{display:none !important}"
    # the product list as rows on a phone: the fourth pictures showed the add-to-cart button pushed off the screen; on a narrow screen the button
    # goes under the name instead of beside it
    # the unit of measure beside the price ("650 / Nos") and the item code lines in the cart (fourth pictures) are not for a shopper
    "small.formatted-price.ml-2,.cart-items .item-subtitle,.cart-table .item-subtitle{display:none !important}"
    # (fifth pictures, run 53316702561: the row's inline flex box does not wrap, so it is made to wrap here)
    "@media (max-width:576px){.list-row>.col-10>div:first-child{flex-wrap:wrap !important;margin:0 !important}"
    ".list-row .col-8,.list-row .cart-action-container{flex:0 0 100% !important;max-width:100% !important;margin:6px 0 0 0 !important;padding:0 !important}"
    ".list-row .cart-action-container .btn{width:100%}}"
)


def _linked(contact, doctype, name):
    return bool(frappe.db.exists("Dynamic Link", {"parenttype": "Contact", "parent": contact, "link_doctype": doctype, "link_name": name}))


def fix_cart_contact(doc, method=None):
    if cstr(doc.get("order_type")) != "Shopping Cart" or doc.docstatus != 0:
        return
    party_type, party = cstr(doc.get("quotation_to")), cstr(doc.get("party_name"))
    email = cstr(doc.get("contact_email"))
    if party_type != "Customer" or not party or not email:
        return
    if doc.get("contact_person") and _linked(doc.contact_person, party_type, party):
        return
    for name in frappe.get_all("Contact", filters={"email_id": email}, pluck="name", order_by="creation asc"):
        if _linked(name, party_type, party):
            doc.contact_person = name
            return


def arabic_for_new_shopper(doc, method=None):
    """A store sign-up (a Website User) speaks Arabic: the first phone pictures showed the cart of such an account in English, left to right.
    Frappe fills a new account's language with the site's own before this runs (the lab's is English, run 53298495785), so an account that has
    no language or only the site's is given Arabic. Desk users, and a shopper given another language on purpose, are left as they are."""
    if cstr(doc.get("user_type")) != "Website User" or not doc.meta.has_field("language") or not frappe.db.exists("Language", "ar"):
        return
    if "webshop" not in frappe.get_installed_apps():          # only a site with the store
        return
    site_lang = cstr(frappe.db.get_default("lang")) or "en"
    if cstr(doc.get("language")) in ("", site_lang):
        doc.language = "ar"


class StoreCssPage:
    """hooks.page_renderer: /paris-store.css, the PARIS colours of the store pages (public: it holds no data)."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == STORE_CSS_PATH

    def render(self):
        from werkzeug.wrappers import Response

        r = Response(STORE_CSS, status=200, mimetype="text/css")
        r.headers["Cache-Control"] = "no-cache, must-revalidate"
        r.headers["X-Content-Type-Options"] = "nosniff"
        return r


def _store_words():
    """The store words PARIS puts in Arabic (translations/ar.csv), as the current page's language gives them."""
    import csv
    import os

    if not cstr(getattr(frappe.local, "lang", "")).startswith("ar"):
        return {}
    path = os.path.join(frappe.get_app_path("paris_erp"), "translations", "ar.csv")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        keys = [row[0] for row in csv.reader(f) if row]
    return {k: frappe._(k) for k in list(keys) + [w for w in STORE_JS_KNOWN_WORDS if w not in keys]}


class StoreJsPage:
    """hooks.page_renderer: /paris-store.js. Frappe gives a plain website page no words for its own scripts, so the size and colour picker and the
    cart's buttons, which Webshop draws by script, stayed English on an Arabic page (the second phone pictures). This hands those scripts the
    same Arabic store words; a page in any other language gets none."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == STORE_JS_PATH

    def render(self):
        import json

        from werkzeug.wrappers import Response

        words = json.dumps(_store_words(), ensure_ascii=False).replace("</", "<\\/")
        body = "window.frappe=window.frappe||{};frappe._messages=Object.assign(frappe._messages||{}," + words + ");"
        r = Response(body, status=200, mimetype="application/javascript")
        r.headers["Cache-Control"] = "no-cache, must-revalidate"
        r.headers["Vary"] = "Accept-Language, Cookie"
        r.headers["X-Content-Type-Options"] = "nosniff"
        return r


VISITOR_EMAIL = "guest@example.com"      # Frappe's own Guest user carries this address
VISITOR_NAME = "زائر المتجر"


def ensure_store_visitor():
    """Webshop asks "which customer is this?" on every store page, a visitor's too, and for a visitor with no customer it makes one named after
    the Guest user, in the middle of showing the page. The third phone pictures (run 53305569291) caught that failing ("Customer Guest already
    exists") and the product list stayed empty. On a site with the store, a visitor gets one fixed customer of his own (no money, no orders: a
    visitor cannot order without signing in), with the Guest user's address on its contact, so Webshop finds it and makes nothing.
    Runs after every migrate; does nothing without Webshop. A customer already named after the Guest user is used rather than a second one."""
    if "webshop" not in frappe.get_installed_apps():
        return None
    try:
        cust = frappe.db.get_value("Portal User", {"user": "Guest", "parenttype": "Customer"}, "parent")
        if not cust or not frappe.db.exists("Customer", cust):
            cust = frappe.db.get_value("Customer", {"customer_name": ["in", [VISITOR_NAME, "Guest"]]}, "name")
        if not cust:
            from frappe.utils.nestedset import get_root_of

            c = frappe.new_doc("Customer")
            group = (frappe.db.get_single_value("Webshop Settings", "default_customer_group")
                     or (frappe.get_all("Customer Group", filters={"is_group": 0}, pluck="name", order_by="creation asc", limit=1) or [None])[0]
                     or get_root_of("Customer Group"))
            c.update({"customer_name": VISITOR_NAME, "customer_type": "Individual", "customer_group": group, "territory": get_root_of("Territory")})
            c.flags.ignore_mandatory = True
            c.insert(ignore_permissions=True)
            cust = c.name
        if not frappe.db.exists("Portal User", {"user": "Guest", "parent": cust, "parenttype": "Customer"}):
            c = frappe.get_doc("Customer", cust)
            c.append("portal_users", {"user": "Guest"})
            c.flags.ignore_mandatory = True
            c.flags.ignore_permissions = True
            c.save()
        contact = None
        for name in frappe.get_all("Contact Email", filters={"email_id": VISITOR_EMAIL, "parenttype": "Contact"}, pluck="parent"):
            if frappe.db.exists("Contact", name):
                contact = name
                break
        if contact and not _linked(contact, "Customer", cust):
            d = frappe.get_doc("Contact", contact)
            d.set("links", [{"link_doctype": "Customer", "link_name": cust}])     # the first link is the one Webshop reads
            d.flags.ignore_mandatory = True
            d.save(ignore_permissions=True)
        elif not contact:
            d = frappe.new_doc("Contact")
            d.update({"first_name": VISITOR_NAME, "email_ids": [{"email_id": VISITOR_EMAIL, "is_primary": 1}],
                      "links": [{"link_doctype": "Customer", "link_name": cust}]})
            d.flags.ignore_mandatory = True
            d.insert(ignore_permissions=True)
        return cust
    except Exception:  # noqa: BLE001 - the store's visitor must never stop a migrate
        frappe.log_error(title="PARIS store visitor", message=frappe.get_traceback())
        return None
