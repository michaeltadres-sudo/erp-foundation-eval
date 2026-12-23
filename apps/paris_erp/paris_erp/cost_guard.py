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
from frappe.utils import cstr

from paris_erp.stock_keeper_logic import COST_FIELDS_ADDED, KEEPER_ROLE      # D-075: the stock documents' cost fields too

COST_LEVEL = 2
COST_READERS = ("System Manager", "Accounts Manager", "Accounts User", "Purchase Manager", "Purchase User", "Stock Manager")
COST_FIELDS = {"Item": ("last_purchase_rate", "valuation_rate"), "Sales Invoice Item": ("incoming_rate",), "POS Invoice Item": ("incoming_rate",),
               "Delivery Note Item": ("incoming_rate",), "Packed Item": ("incoming_rate",),
               # UPG-1664 review: the valuation and gross profit ERPNext writes on a selling order / quotation line (a branch manager reads Sales Orders),
               # and the standard cost of ERPNext 16.64's new Item Standard Cost
               "Sales Order Item": ("valuation_rate", "gross_profit"), "Quotation Item": ("valuation_rate", "gross_profit"),
               "Item Standard Cost": ("standard_rate",)}
COST_FIELDS.update(COST_FIELDS_ADDED)
COST_PARENTS = ("Item", "Sales Invoice", "POS Invoice", "Delivery Note", "Stock Entry", "Material Request", "Bin", "Sales Order", "Quotation", "Item Standard Cost")         # the doctypes whose level-2 read decides who sees the fields above
# Review C RC-2: the census (cost_census below) of every whitelisted Frappe / ERPNext function whose code touches a purchase cost or a stock value. Each one is
# refused (VALUATION_METHODS), refused under a condition (CONDITIONAL), answered with the cost keys removed (STRIPPED), or reviewed with the reason it shows no cost
# (REVIEWED). A new function of an update that is in none of them fails the CI census (A2_I09).
VALUATION_METHODS = frozenset({
    "erpnext.stock.get_item_details.get_valuation_rate",
    "erpnext.stock.utils.get_incoming_rate",                                                         # the moving-average cost of an outgoing line
    "erpnext.buying.doctype.purchase_order.purchase_order.get_last_purchase_rate",
    "erpnext.controllers.stock_controller.show_stock_ledger_preview",                                # the stock ledger (valuation) of a draft
    "erpnext.stock.dashboard_chart_source.stock_value_by_item_group.stock_value_by_item_group.get",
    "erpnext.stock.dashboard_chart_source.warehouse_wise_stock_value.warehouse_wise_stock_value.get",
    "erpnext.stock.doctype.stock_reconciliation.stock_reconciliation.get_items",                    # qty AND valuation_rate of every item of a warehouse
    "erpnext.stock.doctype.stock_reconciliation.stock_reconciliation.get_stock_balance_for",
    "erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_lcv",                             # a landed cost voucher of a purchase
    "erpnext.stock.doctype.stock_entry.stock_entry.move_sample_to_retention_warehouse",              # returns a stock entry with its rates
    "erpnext.stock.report.stock_valuation_comparison.stock_valuation_comparison.get_repost_preview",
    # revaluation work: not for staff (they read nothing, but they would start revaluations of the books)
    "erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.bulk_restart_reposting",
    "erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.execute_repost_item_valuation",
    "erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.restart_reposting",
    "erpnext.stock.doctype.bin.bin.recalculate_values",
    "erpnext.stock.doctype.stock_reposting_settings.stock_reposting_settings.convert_to_item_wh_reposting",
    "erpnext.stock.report.stock_and_account_value_comparison.stock_and_account_value_comparison.create_gl_reposting_entries",
    "erpnext.stock.report.stock_and_account_value_comparison.stock_and_account_value_comparison.create_reposting_entries",
    "erpnext.stock.report.stock_ledger_invariant_check.stock_ledger_invariant_check.create_reposting_entries",
    "erpnext.stock.report.stock_valuation_comparison.stock_valuation_comparison.make_repost_entries",
    # found by the census in the CI container (run 47169898328): stock value / valuation / revaluation work outside the stock module
    "erpnext.accounts.doctype.period_closing_voucher.period_closing_voucher.get_stock_value_difference",
    "erpnext.assets.doctype.asset.asset.get_values_from_purchase_doc",
    "erpnext.assets.doctype.asset_capitalization.asset_capitalization.get_items_tagged_to_wip_composite_asset",
    "erpnext.assets.doctype.asset_capitalization.asset_capitalization.set_warehouse_details",
    "erpnext.manufacturing.doctype.job_card.job_card.make_stock_entry_for_semi_fg_item",
    "erpnext.accounts.doctype.exchange_rate_revaluation.exchange_rate_revaluation.get_account_details",
    "erpnext.accounts.doctype.exchange_rate_revaluation.exchange_rate_revaluation.check_journal_and_reversal",
    "erpnext.accounts.doctype.exchange_rate_revaluation.exchange_rate_revaluation.make_jv_entries",
    "erpnext.accounts.doctype.exchange_rate_revaluation.exchange_rate_revaluation.make_reverse_journal",
    # UPG-1664 (ERPNext 16.64.0, census of audit 51378066742 and the review of the new endpoints): a costed secondary item, the new valuation breakdown page
    # (each step of the moving average, the stock value parts, a repost from a ledger row) and the BOM browser (costs of every level)
    "erpnext.manufacturing.doctype.bom.bom.get_secondary_item_valuation_rate",
    "erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.get_valuation_steps",
    "erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.get_stock_breakdown",
    "erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.repost_from_entry",
    "erpnext.manufacturing.page.bom_browser.bom_browser.get_bom_tree",
})
# the ones above that are DOCUMENT methods (reached by run_doc_method or /api/v2/document/<doctype>/<name>/method/<method>): (doctype, method)
DOC_METHODS = frozenset({
    ("Period Closing Voucher", "get_stock_value_difference"), ("Asset Capitalization", "set_warehouse_details"), ("Job Card", "make_stock_entry_for_semi_fg_item"),
    ("Exchange Rate Revaluation", "check_journal_and_reversal"), ("Exchange Rate Revaluation", "make_jv_entries"), ("Exchange Rate Revaluation", "make_reverse_journal"),
})
# refused only with the argument that asks for the cost (the quantity stays readable)
CONDITIONAL = {"erpnext.stock.utils.get_stock_balance": ("with_valuation_rate",)}
# answered without the cost keys (the screens that call them keep working: quantities, warehouses)
STRIPPED = {
    "erpnext.stock.dashboard.item_dashboard.get_data": ("valuation_rate", "stock_value"),
    "erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details": ("value",),
    "erpnext.stock.doctype.stock_entry.stock_entry.get_warehouse_details": ("basic_rate", "valuation_rate", "incoming_rate"),
}
REVIEWED = {
    "erpnext.controllers.accounts_controller.update_child_qty_rate": "writes the selling / buying rate of an order the user may write; returns no cost",
    "erpnext.stock.doctype.item.item.make_opening_stock_entry": "needs Item write; returns only the name of the reconciliation it makes",
    "erpnext.stock.doctype.material_request.material_request.make_stock_entry": "maps a material request to a draft stock entry; sets a flag, no rate (rates come at submit)",
    "erpnext.stock.doctype.quality_inspection.quality_inspection.item_query": "an item search; the valuation word is a filter on valuation_type",
    "erpnext.stock.utils.get_latest_stock_qty": "quantity only",
    "erpnext.stock.utils.scan_barcode": "item code / barcode lookup; the word is in a comment",
    "frappe.desk.doctype_settings.settings_map.get_settings_map": "the list of settings doctypes (Stock Settings fields named valuation)",
    "erpnext.accounts.doctype.bank_statement_import_log.bank_statement_import_log.insert_transactions": "bank statement rows; the word is the bank-rule import",
    "erpnext.accounts.doctype.bank_transaction_rule.bank_transaction_rule.run_rule_evaluation": "queues bank transaction rules (needs Bank Transaction write); no cost",
    "erpnext.stock.doctype.item_standard_cost.item_standard_cost.get_standard_cost_items": "an item search for the Item Standard Cost form (needs its read: Stock / Accounts Manager); item codes and names, no rate",
}
COST_CHART_SOURCES = ("Warehouse wise Stock Value", "Stock Value by Item Group")
CHART_GET = "frappe.desk.doctype.dashboard_chart.dashboard_chart.get"
CENSUS_WORDS = r"valuation_rate|incoming_rate|last_purchase_rate|stock_value|valuation|purchase_rate|buying_rate|landed_cost|outgoing_rate|get_stock_balance|cost_of_goods|stock_queue|lot_ledger"
ITEM_DETAILS = "erpnext.stock.get_item_details.get_item_details"
BUYING_DOCTYPES = frozenset({"Purchase Order", "Purchase Receipt", "Purchase Invoice", "Supplier Quotation", "Request for Quotation", "Material Request", "Blanket Order"})
COST_KEYS = ("last_purchase_rate", "valuation_rate", "incoming_rate", "buying_price_list_rate")
STAFF_ROLES = ("PARIS Cashier", "PARIS Branch Manager", KEEPER_ROLE)      # D-075: a stock keeper is staff too: never a cost reader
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
    rules = {(dt, role, COST_LEVEL): ("read",) for dt in COST_PARENTS for role in COST_READERS}
    for role in ("Stock Manager", "Accounts Manager"):
        rules[("Item Standard Cost", role, COST_LEVEL)] = ("read", "write")      # UPG-1664 review: its users type the standard cost (a required field)
    return rules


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
    if not user or user == "Guest" or sees_cost(user):
        return
    if not method:          # UPG-1664: a document method on the v1 REST route (/api/resource/<doctype>/<name>/, run_method) names no RPC method
        docm, dt = _doc_method("", fd or {})
        if docm and (dt, docm) in DOC_METHODS:
            _refuse(f"{dt}.{docm}")
        return
    from paris_erp import blind

    if _figure_rule_refuses(blind, user, method):
        return          # the blind (R6-1) / D-036 figure rule refuses it to this user with its own tag; one refusal, one row
    if method in VALUATION_METHODS:
        _refuse(method)
    docm, dt = _doc_method(method, fd or {})
    if docm and (dt, docm) in DOC_METHODS:
        _refuse(f"{dt}.{docm}")
    if method in CONDITIONAL and any(frappe.utils.cint(fd.get(a)) for a in CONDITIONAL[method] if fd):
        _refuse(method + " with " + "/".join(CONDITIONAL[method]))
    if method == CHART_GET and _chart_source(fd or {}) in COST_CHART_SOURCES:
        _refuse(method + " of a stock value chart")
    if method == ITEM_DETAILS and _buying_context(_ctx(fd or {})):
        _refuse(method + " with a buying context")


def _figure_rule_refuses(blind, user, method):
    """True when blind.before_request will refuse this method to this user anyway (a blind cashier: the server aggregates; a non-owner System Manager: the
    company-wide figures, D-036). Only then does the cost rule step aside; otherwise it refuses itself."""
    try:
        if blind.is_blind(user) and (method in blind.BLOCKED_METHODS or method in blind.SERVER_AGGREGATE_METHODS) and not (
                method in blind.GRANT_OPEN_METHODS and blind.sees_branch_figures(user)):
            return True
        return blind.owner_only_figures(user) and (method in blind.OWNER_ONLY_METHODS or method in blind.COMPANY_BALANCE_METHODS)
    except Exception:  # noqa: BLE001  (fail closed: the cost rule refuses)
        return False


def _doc_method(method, fd):
    """(method, doctype) of a document method call: run_doc_method (form_dict method + docs / dt) or /api/v2/document/<doctype>/<name>/method/<method>."""
    from urllib.parse import unquote

    path = cstr(getattr(getattr(frappe.local, "request", None), "path", "") or "")
    if fd.get("cmd"):           # Frappe runs form_dict.cmd before any /api/ route (frappe/app.py), so the path says nothing then (review UPG-1664 M1)
        path = ""
    if path.startswith("/api/v2/document/") and "/method/" in path:
        head, m = path.rsplit("/method/", 1)
        parts = head[len("/api/v2/document/"):].split("/")
        return unquote(m).strip("/"), unquote(parts[0]) if parts else None
    for prefix in ("/api/resource/", "/api/v1/resource/"):            # UPG-1664: the v1 REST route runs fd.run_method (POST; QUERY on v16.68)
        if path.startswith(prefix):
            parts = [p for p in path[len(prefix):].split("/") if p]
            if len(parts) >= 2 and isinstance(fd.get("run_method"), str) and fd.get("run_method"):
                return cstr(fd.get("run_method")), unquote(parts[0])
            return None, None
    if method not in ("run_doc_method", "frappe.handler.run_doc_method", "runserverobj", "frappe.handler.runserverobj"):   # + the deprecated alias
        return None, None
    dt = fd.get("dt")
    docs = fd.get("docs")
    if not dt and docs:
        try:
            d = json.loads(docs) if isinstance(docs, str) else docs
            dt = d.get("doctype") if isinstance(d, dict) else None
        except ValueError:
            dt = None
    return cstr(fd.get("method")) or None, dt


def _chart_source(fd):
    chart = fd.get("chart")
    if isinstance(chart, str):
        try:
            chart = json.loads(chart)
        except ValueError:
            chart = None
    if isinstance(chart, dict) and chart.get("source"):
        return chart.get("source")
    name = fd.get("chart_name") or (chart.get("name") if isinstance(chart, dict) else None)
    return frappe.db.get_value("Dashboard Chart", name, "source") if name else None


def _strip(out, keys):
    if isinstance(out, dict):
        return {k: (0 if k in keys else _strip(v, keys)) for k, v in out.items()}
    if isinstance(out, list):
        return [_strip(x, keys) for x in out]
    return out


def _stripped(method, out):
    """The answer of `method` (already run through _guarded_original: the original's own permission checks and every PARIS rule) without the cost keys."""
    return out if sees_cost() else _strip(out, STRIPPED[method])


@frappe.whitelist(methods=["GET", "POST"])
def item_dashboard_get_data(**kwargs):
    from paris_erp.overrides import _guarded_original

    m = "erpnext.stock.dashboard.item_dashboard.get_data"
    return _stripped(m, _guarded_original(m, kwargs))


@frappe.whitelist(methods=["GET", "POST"])
def quick_stock_balance_details(**kwargs):
    from paris_erp.overrides import _guarded_original

    m = "erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details"
    return _stripped(m, _guarded_original(m, kwargs))


@frappe.whitelist(methods=["GET", "POST"])
def stock_entry_warehouse_details(**kwargs):
    from paris_erp.overrides import _guarded_original

    m = "erpnext.stock.doctype.stock_entry.stock_entry.get_warehouse_details"
    return _stripped(m, _guarded_original(m, kwargs))


STRIP_WRAPPERS = {"erpnext.stock.dashboard.item_dashboard.get_data": "paris_erp.cost_guard.item_dashboard_get_data",
                  "erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details": "paris_erp.cost_guard.quick_stock_balance_details",
                  "erpnext.stock.doctype.stock_entry.stock_entry.get_warehouse_details": "paris_erp.cost_guard.stock_entry_warehouse_details"}


def _whitelisted_functions(path, package):
    """(dotted name, source) of every @frappe.whitelist function of a package directory (tests and patches excluded)."""
    import ast
    import os

    out = []
    base = os.path.dirname(path.rstrip("/"))
    for dp, _dn, files in os.walk(path):
        if "/tests" in dp or "/patches" in dp or "node_modules" in dp:
            continue
        for f in files:
            if not f.endswith(".py") or f.startswith("test_"):
                continue
            p = os.path.join(dp, f)
            try:
                with open(p, encoding="utf-8", errors="ignore") as fh:
                    src = fh.read()
                tree = ast.parse(src)
            except (SyntaxError, ValueError, OSError):
                continue
            mod = os.path.relpath(p, base)[:-3].replace(os.sep, ".")
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any("whitelist" in ast.unparse(d) for d in node.decorator_list):
                    out.append((f"{mod}.{node.name}", ast.get_source_segment(src, node) or ""))
    return out


def cost_census():
    """Bench / CI (review C RC-2): every whitelisted function of Frappe and ERPNext whose code names a cost or a stock value, and how PARIS treats it. "unclassified" must be
    empty: a function an update adds there is a new way to the cost until it is classified here."""
    import re

    if getattr(frappe.local, "request", None):
        raise frappe.PermissionError("cost_census is for the bench console only")
    words = re.compile(CENSUS_WORDS, re.IGNORECASE)
    found = sorted({name for app in ("frappe", "erpnext") if app in frappe.get_installed_apps()
                    for name, src in _whitelisted_functions(frappe.get_app_path(app), app) if words.search(src)})
    known = set(VALUATION_METHODS) | set(CONDITIONAL) | set(STRIPPED) | set(REVIEWED)
    return {"found": len(found), "refused": sorted(x for x in found if x in VALUATION_METHODS), "conditional": sorted(x for x in found if x in CONDITIONAL),
            "stripped": sorted(x for x in found if x in STRIPPED), "reviewed": sorted(x for x in found if x in REVIEWED),
            "unclassified": [x for x in found if x not in known], "classified_but_gone": sorted(known - set(found))}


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
