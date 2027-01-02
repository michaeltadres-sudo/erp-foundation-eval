"""WEB-1 (lab only): a returning shopper's second cart keeps his own Contact (paris_erp.web_store)."""
import importlib.util
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load(links, contacts):
    fr = types.ModuleType("frappe")
    fr.db = types.SimpleNamespace(exists=lambda dt, f: (f["parent"], f["link_doctype"], f["link_name"]) in links)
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
