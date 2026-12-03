"""D-057 RA-15: purchase cost is not shown to anybody who does not hold PUR-VIEW (docs/PARIS_PERMISSION_MATRIX.md; today: the owner and the purchase / accounts / stock manager
roles of the back office). The PoC (docs/PARIS_POC_RA14_RA15.md, run 46792291163) proved four side channels for PARIS Cashier, PARIS Branch Manager and ERPNext's Stock User:

  (1) Item.last_purchase_rate / valuation_rate, (4) Sales Invoice Item.incoming_rate (the cost of each sold line)
        -> permission level 2 (Property Setters of module PARIS ERP, the pattern of install.ensure_company_figures), level-2 read for COST_READERS only: Frappe then leaves the
           fields out of REST v1 / v2, getdoc, frappe.client.get / get_value / get_list, report view and exports for everybody else.
  (2) buying Item Price rows / the buying price list
        -> permission_query_conditions + has_permission on Item Price: without PUR-VIEW only rows of a SELLING-only price list (selling = 1 and buying = 0) are visible.
  (4) erpnext.stock.get_item_details.get_valuation_rate (reads Bin by SQL for any warehouse) and get_item_details with a buying context
        -> refused at before_request by the function Frappe will run (every route form and alias), and the cost keys stripped from a selling get_item_details answer.
  (F) Stock User, Purchase User, Purchase Manager are never combined with a PARIS staff role (roles.py).
The PARIS cashier API reads prices with get_all (no permission check), so the cashier screen is not affected; the cost ERPNext stores on a sale is computed by ERPNext itself."""
import json

import frappe
from frappe import _

COST_LEVEL = 2
COST_READERS = ("System Manager", "Accounts Manager", "Accounts User", "Purchase Manager", "Purchase User", "Stock Manager")
COST_FIELDS = {"Item": ("last_purchase_rate", "valuation_rate"), "Sales Invoice Item": ("incoming_rate",), "POS Invoice Item": ("incoming_rate",),
               "Delivery Note Item": ("incoming_rate",), "Packed Item": ("incoming_rate",)}
COST_PARENTS = ("Item", "Sales Invoice", "POS Invoice", "Delivery Note")         # the doctypes whose level-2 read decides who sees the fields above
VALUATION_METHODS = frozenset({"erpnext.stock.get_item_details.get_valuation_rate"})
ITEM_DETAILS = "erpnext.stock.get_item_details.get_item_details"
BUYING_DOCTYPES = frozenset({"Purchase Order", "Purchase Receipt", "Purchase Invoice", "Supplier Quotation", "Request for Quotation", "Material Request", "Blanket Order"})
COST_KEYS = ("last_purchase_rate", "valuation_rate", "incoming_rate", "buying_price_list_rate")
STAFF_ROLES = ("PARIS Cashier", "PARIS Branch Manager")
NOT_WITH_STAFF = ("Stock User", "Purchase User", "Purchase Manager")


def sees_cost(user=None):
    """PUR-VIEW today: the designated owner, or a back-office role of COST_READERS. Never a PARIS staff member (a cashier or branch manager), whatever else he holds."""
    from paris_erp.owner import is_owner

    user = user or frappe.session.user
    if user == "Administrator" or is_owner(user):
        return True
    roles = set(frappe.get_roles(user))
    if roles & set(STAFF_ROLES):
        return False
    return bool(roles & set(COST_READERS))


# ---------------------------------------------------------------------------------------------------------------- install
def cost_rules():
    """(doctype, role, level) -> ptypes, merged into install._rules (so uninstall removes them like the other PARIS permissions)."""
    return {(dt, role, COST_LEVEL): ("read",) for dt in COST_PARENTS for role in COST_READERS}


def ensure_cost_fields():
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter

    for dt, fields in COST_FIELDS.items():
        if not frappe.db.exists("DocType", dt):
            continue
        for field in fields:
            if not frappe.get_meta(dt).has_field(field):
                continue
            filters = {"doc_type": dt, "field_name": field, "property": "permlevel"}
            name = frappe.db.get_value("Property Setter", filters, "name")
            if not name:
                name = make_property_setter(dt, field, "permlevel", str(COST_LEVEL), "Int", validate_fields_for_doctype=False).name
            elif frappe.db.get_value("Property Setter", name, "value") != str(COST_LEVEL):
                frappe.db.set_value("Property Setter", name, "value", str(COST_LEVEL))
            frappe.db.set_value("Property Setter", name, "module", "PARIS ERP")
        frappe.clear_cache(doctype=dt)


def remove_cost_fields():
    """Uninstall / the documented reverse step of a rollback (bench): the cost fields go back to level 0."""
    out = []
    for dt, fields in COST_FIELDS.items():
        for field in fields:
            for name in frappe.get_all("Property Setter", filters={"doc_type": dt, "field_name": field, "property": "permlevel", "value": str(COST_LEVEL)}, pluck="name"):
                frappe.delete_doc("Property Setter", name, ignore_permissions=True, force=True)
                out.append(name)
        frappe.clear_cache(doctype=dt)
    return out


# ---------------------------------------------------------------------------------------------------------------- Item Price scope
def _selling_only_lists():
    return "select pl.name from `tabPrice List` pl where pl.selling = 1 and ifnull(pl.buying, 0) = 0"


def q_item_price(user=None, doctype=None):
    user = user or frappe.session.user
    if sees_cost(user):
        return ""
    return f"(ifnull(`tabItem Price`.buying, 0) = 0 and `tabItem Price`.price_list in ({_selling_only_lists()}))"


def item_price_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if sees_cost(user):
        return True
    if frappe.utils.cint(doc.get("buying")):
        return False
    pl = frappe.db.get_value("Price List", doc.get("price_list"), ["selling", "buying"], as_dict=True) if doc.get("price_list") else None
    return bool(pl) and bool(frappe.utils.cint(pl.selling)) and not frappe.utils.cint(pl.buying)


# ---------------------------------------------------------------------------------------------------------------- the cost methods
def _ctx(fd):
    for k in ("ctx", "args"):
        v = fd.get(k)
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                v = None
        if isinstance(v, dict):
            return v
    return {}


def _buying_context(ctx):
    if ctx.get("doctype") in BUYING_DOCTYPES or ctx.get("buying_price_list"):
        return True
    pl = ctx.get("price_list")
    if pl:
        row = frappe.db.get_value("Price List", pl, ["buying", "selling"], as_dict=True)
        return bool(row and frappe.utils.cint(row.buying))
    return False


def _refuse(what):
    frappe.local.message_log = []
    frappe.throw(_("[PURCHASE_COST] {0}: purchase cost and stock valuation are shown only to holders of PUR-VIEW (D-057 RA-15).").format(what), frappe.PermissionError)


def request_rule(user, method, fd):
    """Called from blind.before_request with the function Frappe will run (blind.method_of)."""
    if not method or not user or user == "Guest" or sees_cost(user):
        return
    if method in VALUATION_METHODS:
        _refuse(method)
    if method == ITEM_DETAILS and _buying_context(_ctx(fd or {})):
        _refuse(method + " with a buying context")


@frappe.whitelist(methods=["GET", "POST"])
def get_item_details(**kwargs):
    """override_whitelisted_methods of erpnext.stock.get_item_details.get_item_details: the selling answer without the cost keys for a user without PUR-VIEW."""
    from paris_erp.overrides import _guarded_original

    request_rule(frappe.session.user, ITEM_DETAILS, dict(frappe.local.form_dict or {}, **kwargs))
    out = _guarded_original(ITEM_DETAILS, kwargs)
    if not sees_cost() and isinstance(out, dict):
        for k in COST_KEYS:
            if k in out:
                out[k] = 0
    return out


# ---------------------------------------------------------------------------------------------------------------- roles (F)
def validate_roles(user, roles):
    """A PARIS staff member never also holds Stock User / Purchase User / Purchase Manager (and the reverse)."""
    roles = set(roles)
    if roles & set(STAFF_ROLES) and roles & set(NOT_WITH_STAFF):
        frappe.throw(_("[ROLE_COMBINATION] {0}: a PARIS cashier or branch manager does not hold {1} (D-057 RA-15: purchase cost and stock valuation).").format(
            user, ", ".join(sorted(roles & set(NOT_WITH_STAFF)))), frappe.ValidationError)
