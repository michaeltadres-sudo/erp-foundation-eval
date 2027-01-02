"""WEB-1 (lab only): a returning shopper's second cart keeps his own Contact (paris_erp.web_store)."""
import importlib.util
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[2]
AR = {}
APPS = ["frappe", "erpnext", "paris_erp", "webshop"]


def _load(links, contacts):
    fr = types.ModuleType("frappe")
    fr.db = types.SimpleNamespace(exists=lambda dt, f: f == "ar" if dt == "Language" else (f["parent"], f["link_doctype"], f["link_name"]) in links,
                                  get_default=lambda k: "en" if k == "lang" else None)
    fr.get_all = lambda dt, filters=None, pluck=None, order_by=None: [c for c, e in contacts if e == filters["email_id"]]
    fr.local = types.SimpleNamespace(lang="ar")
    fr.get_installed_apps = lambda: list(APPS)
    fr.get_app_path = lambda app: str(ROOT / "apps/paris_erp/paris_erp")
    fr._ = lambda k: AR.get(k, k)
    utils = types.ModuleType("frappe.utils")
    utils.cstr = lambda v: "" if v is None else str(v)
    saved = {k: sys.modules.get(k) for k in ("frappe", "frappe.utils")}
    sys.modules["frappe"], sys.modules["frappe.utils"] = fr, utils
    try:
        spec = importlib.util.spec_from_file_location("web_store", ROOT / "apps/paris_erp/paris_erp/web_store.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return m


class Doc(dict):
    docstatus = 0

    def __getattr__(self, k):
        return self.get(k)

    def __setattr__(self, k, v):
        self[k] = v


def test_unlinked_contact_replaced_by_the_one_linked_to_the_customer():
    m = _load({("C2", "Customer", "CUST")}, [("C1", "a@x"), ("C2", "a@x")])
    d = Doc(order_type="Shopping Cart", quotation_to="Customer", party_name="CUST", contact_email="a@x", contact_person="C1")
    m.fix_cart_contact(d)
    assert d["contact_person"] == "C2"


def test_other_quotations_and_linked_contacts_untouched():
    m = _load({("C2", "Customer", "CUST")}, [("C1", "a@x"), ("C2", "a@x")])
    d = Doc(order_type="Sales", quotation_to="Customer", party_name="CUST", contact_email="a@x", contact_person="C1")
    m.fix_cart_contact(d)
    assert d["contact_person"] == "C1"
    d = Doc(order_type="Shopping Cart", quotation_to="Customer", party_name="CUST", contact_email="a@x", contact_person="C2")
    m.fix_cart_contact(d)
    assert d["contact_person"] == "C2"


def test_no_linked_contact_leaves_the_cart_as_it_is():
    m = _load(set(), [("C1", "a@x")])
    d = Doc(order_type="Shopping Cart", quotation_to="Customer", party_name="CUST", contact_email="a@x", contact_person="C1")
    m.fix_cart_contact(d)
    assert d["contact_person"] == "C1"


def test_hooked_before_validate():
    hooks = (ROOT / "apps/paris_erp/paris_erp/hooks.py").read_text(encoding="utf-8")
    assert '"paris_erp.web_store.fix_cart_contact"' in hooks and 'doc_events["Quotation"]["before_validate"]' in hooks


def test_store_look_is_served_and_included():
    hooks = (ROOT / "apps/paris_erp/paris_erp/hooks.py").read_text(encoding="utf-8")
    assert 'page_renderer.append("paris_erp.web_store.StoreCssPage")' in hooks and '"/paris-store.css"' in hooks
    m = _load(set(), [])
    assert m.STORE_CSS_PATH == "paris-store.css" and "#13294B" in m.STORE_CSS and "<" not in m.STORE_CSS


class UserDoc(Doc):
    meta = types.SimpleNamespace(has_field=lambda f: f == "language")


def test_a_store_sign_up_speaks_arabic():
    m = _load(set(), [])
    d = UserDoc(user_type="Website User", language=None)
    m.arabic_for_new_shopper(d)
    assert d["language"] == "ar"


def test_desk_users_and_chosen_languages_are_left_as_they_are():
    m = _load(set(), [])
    d = UserDoc(user_type="System User", language=None)
    m.arabic_for_new_shopper(d)
    assert d["language"] is None
    d = UserDoc(user_type="Website User", language="fr")
    m.arabic_for_new_shopper(d)
    assert d["language"] == "fr"
    d = UserDoc(user_type="System User", language="en")
    m.arabic_for_new_shopper(d)
    assert d["language"] == "en"


def test_a_sign_up_with_only_the_site_language_gets_arabic():
    m = _load(set(), [])
    d = UserDoc(user_type="Website User", language="en")      # Frappe put the site's language there before our hook runs
    m.arabic_for_new_shopper(d)
    assert d["language"] == "ar"


def test_hooked_before_a_user_is_made():
    hooks = (ROOT / "apps/paris_erp/paris_erp/hooks.py").read_text(encoding="utf-8")
    assert 'doc_events["User"]["before_insert"]' in hooks and '"paris_erp.web_store.arabic_for_new_shopper"' in hooks


def test_store_hides_the_item_code_and_the_builder_line():
    m = _load(set(), [])
    assert ".product-code" in m.STORE_CSS and ".footer-powered" in m.STORE_CSS


def test_store_words_in_arabic_without_replacing_frappe_or_erpnext_words():
    import csv
    rows = list(csv.reader((ROOT / "apps/paris_erp/paris_erp/translations/ar.csv").open(encoding="utf-8")))
    t = {r[0]: r[1] for r in rows}
    for en in ("All Products", "Select Variant", "Add to Quote", "Request for Quote", "Continue Shopping", "Past Quotes", "Add a new address",
               "Billing Address is same as Shipping Address", "Add notes"):
        assert t.get(en) and all("\u0600" <= ch <= "\u06ff" for ch in t[en] if ch.isalpha()), en
    for kept in ("Home", "Item", "Shopping Cart", "Quantity", "Shipping Address"):     # ERPNext already has these in Arabic: ours must not override them
        assert kept not in t, kept
    for en, ar in t.items():                                                           # the same {0} places in both
        assert sorted(__import__("re").findall(r"\{\d?\}", en)) == sorted(__import__("re").findall(r"\{\d?\}", ar)), en


def test_store_scripts_get_the_arabic_store_words_on_an_arabic_page_only():
    import csv
    import json

    AR.clear()
    AR.update({r[0]: r[1] for r in csv.reader((ROOT / "apps/paris_erp/paris_erp/translations/ar.csv").open(encoding="utf-8")) if r})
    m = _load(set(), [])
    words = m._store_words()
    assert words["Select Variant for {0}"] == AR["Select Variant for {0}"] and set(AR) <= set(words)
    assert "Next" in words and set(words) == set(AR) | set(m.STORE_JS_KNOWN_WORDS)       # "Next" keeps ERPNext's own Arabic (fourth pictures)
    m.frappe.local.lang = "en"
    assert m._store_words() == {}
    m.frappe.local.lang = "ar"
    p = m.StoreJsPage("/paris-store.js")
    assert p.can_render() and not m.StoreJsPage("paris-store.css").can_render()
    class Resp:                                    # a stand-in for werkzeug's Response (not installed where the unit tests run)
        def __init__(self, body, status=200, mimetype=None):
            self.body, self.status, self.mimetype, self.headers = body, status, mimetype, {}

        def get_data(self, as_text=False):
            return self.body

    wz, wzw = types.ModuleType("werkzeug"), types.ModuleType("werkzeug.wrappers")
    wzw.Response = Resp
    saved = {k: sys.modules.get(k) for k in ("werkzeug", "werkzeug.wrappers")}
    sys.modules["werkzeug"], sys.modules["werkzeug.wrappers"] = wz, wzw
    try:
        r = p.render()
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    assert r.mimetype == "application/javascript" and r.headers["X-Content-Type-Options"] == "nosniff" and "Accept-Language" in r.headers["Vary"]
    body = r.get_data(as_text=True)
    start = body.index("frappe._messages||{},") + len("frappe._messages||{},")
    assert json.loads(body[start:-2].replace("<\\/", "</")) == words and "</" not in body


def test_store_script_hooked_on_every_store_page():
    hooks = (ROOT / "apps/paris_erp/paris_erp/hooks.py").read_text(encoding="utf-8")
    assert 'page_renderer.append("paris_erp.web_store.StoreJsPage")' in hooks and '["/paris-store.js"]' in hooks


def test_no_store_no_change_to_a_new_account():
    m = _load(set(), [])
    m.frappe.get_installed_apps = lambda: ["frappe", "erpnext", "paris_erp"]
    d = UserDoc(user_type="Website User", language="en")
    m.arabic_for_new_shopper(d)
    assert d["language"] == "en"


def test_store_visitor_made_after_every_migrate_and_only_with_the_store():
    src = (ROOT / "apps/paris_erp/paris_erp/web_store.py").read_text(encoding="utf-8")
    body = src[src.index("def ensure_store_visitor"):]
    assert body.index('"webshop" not in frappe.get_installed_apps()') < body.index("frappe.new_doc(\"Customer\")")
    assert 'frappe.log_error(title="PARIS store visitor"' in body            # never stops a migrate
    install = (ROOT / "apps/paris_erp/paris_erp/install.py").read_text(encoding="utf-8")
    after = install[install.index("def after_migrate"):install.index("def before_uninstall")]
    assert "web_store.ensure_store_visitor()" in after


def test_list_rows_fit_a_phone():
    m = _load(set(), [])
    assert ".list-row>.col-10>div:first-child{flex-wrap:wrap !important" in m.STORE_CSS
    assert ".list-row .col-8,.list-row .cart-action-container{flex:0 0 100% !important" in m.STORE_CSS


def test_unit_and_cart_code_lines_hidden():
    m = _load(set(), [])
    assert "small.formatted-price.ml-2" in m.STORE_CSS and ".item-subtitle" in m.STORE_CSS
