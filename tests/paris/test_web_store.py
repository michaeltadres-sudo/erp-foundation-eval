"""WEB-1 (lab only): a returning shopper's second cart keeps his own Contact (paris_erp.web_store)."""
import importlib.util
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load(links, contacts):
    fr = types.ModuleType("frappe")
    fr.db = types.SimpleNamespace(exists=lambda dt, f: f == "ar" if dt == "Language" else (f["parent"], f["link_doctype"], f["link_name"]) in links)
    fr.get_all = lambda dt, filters=None, pluck=None, order_by=None: [c for c, e in contacts if e == filters["email_id"]]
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
    d = UserDoc(user_type="Website User", language="en")
    m.arabic_for_new_shopper(d)
    assert d["language"] == "en"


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
