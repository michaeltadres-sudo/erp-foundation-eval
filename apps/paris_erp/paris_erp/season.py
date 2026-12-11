"""F1 SEASONS (D-076, D-079): PARIS Season master guard, season on purchase lines, season on Item. Rules live in season_logic.py.
No cost anywhere here: the season is a label; the report (paris_season_sell_through) shows stock value only to sees_cost() users (PUR-VIEW)."""
import frappe
from frappe import _

from paris_erp import season_logic as L
from paris_erp.cost_guard import STAFF_ROLES

SEASON = "PARIS Season"
SETTINGS = "PARIS Settings"
WRITE_PTYPES = ("write", "create", "delete", "submit", "cancel", "amend")


def _is_staff(user=None):
    return bool(set(frappe.get_roles(user or frappe.session.user)) & set(STAFF_ROLES))


def has_permission(doc, ptype=None, user=None, **kwargs):
    """PARIS Season: branch staff (cashier, branch manager) read only, whatever else they hold. Can only deny."""
    if ptype in WRITE_PTYPES and _is_staff(user):
        return False
    return True


def validate_season(doc, method=None):
    try:
        if not doc.season_name:
            doc.season_name = L.make_name(doc.season_type, doc.year)
        L.check_master(doc.season_name, doc.season_type, doc.year, doc.start_date, doc.end_date)
    except ValueError as e:
        frappe.throw(_(str(e)))
    doc.label_ar = L.arabic_label(doc.season_name)


def required():
    """B2 (RF1): read the stored row itself; Frappe's single-value getter casts a missing Check to 0, which would switch the owner's rule off."""
    return L.required_from_singles(frappe.db.sql("select value from `tabSingles` where doctype=%s and field='season_required'", (SETTINGS,)))


def _item_seasons(rows):
    codes = list({r.item_code for r in rows if r.item_code})
    if not codes:
        return {}
    return dict(frappe.get_all("Item", filters={"name": ["in", codes]}, fields=["name", "paris_season"], as_list=True))


def validate_purchase_lines(doc, method=None):
    """Default an empty line season from the item (a typed one is kept)."""
    seasons = _item_seasons(doc.items)
    rows = [{"item_code": r.item_code, "paris_season": r.get("paris_season")} for r in doc.items]
    L.apply_defaults(rows, seasons)                                  # m3: the tested helper is the one that runs
    for r, d in zip(doc.items, rows):
        if d["paris_season"] != r.get("paris_season"):
            r.paris_season = d["paris_season"]


def before_submit_purchase_lines(doc, method=None):
    """D-079: no purchase invoice / receipt is submitted with a line without a season."""
    try:
        disabled = set(frappe.get_all(SEASON, filters={"enabled": 0}, pluck="name"))      # m2
        L.check_lines([{"idx": r.idx, "item_code": r.item_code, "paris_season": r.get("paris_season")} for r in doc.items], required(), disabled)
    except ValueError as e:
        frappe.throw(_(str(e)))


def on_submit_purchase_lines(doc, method=None):
    """M3 (RF1): a season typed on a line reaches the item when the item has none; a different season is only logged as a comment on the document, never overwritten."""
    upd, conflicts = L.item_season_updates([{"item_code": r.item_code, "paris_season": r.get("paris_season")} for r in doc.items], _item_seasons(doc.items))
    for item, season in upd.items():
        frappe.db.set_value("Item", item, "paris_season", season, update_modified=False)
        frappe.get_doc("Item", item).add_comment("Info", f"Season set to {season} from {doc.doctype} {doc.name} by {frappe.session.user}")       # m8 (RF2): traceable, set_value leaves no Version
    if conflicts:
        doc.add_comment("Comment", "Season differs from the item's season (item kept): " + "; ".join(f"{i}: item {a}, line {b}" for i, a, b in conflicts))


def guard_item_season(doc, method=None):
    """Branch staff never change an item's season (they have no Item write; this holds if that ever changes)."""
    if doc.is_new() or not _is_staff():
        return
    if (doc.get("paris_season") or None) != (doc.get_doc_before_save().get("paris_season") if doc.get_doc_before_save() else None):
        frappe.throw(_("Branch staff cannot change the season of an item"), frappe.PermissionError)
