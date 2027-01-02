"""WEB-1 (lab only, Michael 1 Jan 2027 «3 اه»): what PARIS adds around Frappe's Webshop app while it is tried in the lab.

A returning shopper's second cart (2 Jan 2027, lab run 53223486682): a Website User gets one Contact when the account is made (no link) and
Webshop makes a second one linked to his Customer at his first cart. For every later cart Webshop picks "the Contact of this e-mail" without
asking which, finds the unlinked one, and ERPNext refuses the cart ("Contact Person does not belong to ..."). Before a shopping-cart Quotation
is validated, its contact is set to the shopper's own Contact linked to that Customer, when there is one. Nothing else in the cart changes, and
nothing happens for any other Quotation or when Webshop is not installed."""
import frappe
from frappe.utils import cstr

STORE_CSS_PATH = "paris-store.css"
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
    """A store sign-up (a Website User made with no language of its own) speaks Arabic: the first phone pictures showed the cart of such an
    account in English, left to right. Desk users, and any account given a language, are left as they are."""
    if cstr(doc.get("user_type")) == "Website User" and not cstr(doc.get("language")) and doc.meta.has_field("language") and frappe.db.exists("Language", "ar"):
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
