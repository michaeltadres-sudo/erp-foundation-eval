"""D-146 (owner, 26 Dec 2026, «حطهم»): A NEW LABEL WHEN A PRICE CHANGES («ملصقات السعر الجديد», /desk/paris-price-labels).

price_change_rows(branch, since) / print_price_change(branch, since, size): the items whose selling price in the branch's own price list (its
POS Profile's, as F3) was added or changed since the day asked (labels_logic.price_since), that the branch holds in stock (Bin actual_qty > 0):
one label per piece, at today's price, drawn as the F3 labels. Read only: it changes no price, no stock and no document.

Who: F3's own gate. STK-LABELS (the owner's Grant / Ask / Block per person, else F3's print roles and the chain-wide roles); then the fixed
branch isolation: a branch-scoped person prints his own branches only, and a branch that is not his and one that does not exist get the same
refusal (no existence oracle). Only the selling price list's price_list_rate is read (labels._prices), never what the goods were bought for."""
import frappe
from frappe import _
from frappe.utils import flt, getdate, today

from paris_erp import branch as B
from paris_erp import capabilities as C
from paris_erp import labels as LB
from paris_erp import labels_logic as L


def _refuse(msg):
    frappe.throw(msg, frappe.PermissionError)


def _gate(branch):
    if frappe.session.user == "Guest":
        _refuse(_("Sign in first"))
    roles = set(frappe.get_roles())
    if not L.access_allowed(C.decision(frappe.session.user, LB.CAPABILITY), bool(roles & (set(LB.PRINT_ROLES) | set(B.CHAIN_WIDE_ROLES)))):
        _refuse(_("No permission to print labels"))
    restricted = B.is_restricted()
    if not isinstance(branch, str) or not branch or (restricted and branch not in B.user_branches()):
        _refuse(_("Labels can be printed only for your own branch"))
    if not frappe.db.exists("Warehouse", {"name": branch, "is_group": 0}):
        if restricted:
            _refuse(_("Labels can be printed only for your own branch"))
        frappe.throw(_("No such branch"), frappe.DoesNotExistError)


def _since(text):
    try:
        return L.price_since(text, getdate(today()))
    except L.LabelError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(e), frappe.ValidationError)


def collect(branch, since=None):
    """-> {since, items: [{item_code, item_name, color, size, price, pieces}], labels: [one per piece], no_barcode, no_price} after the gate."""
    from paris_erp import stocktake

    _gate(branch)
    if stocktake.blind_warehouse(frappe.session.user, branch):       # one label per piece is the stock count (review 29 Dec, finding 5)
        _refuse(_("Labels by stock are not printed while you count this branch (blind count)"))
    day = _since(since)
    price_list = LB._price_list_of_warehouse(branch)
    rows = frappe.get_all("Item Price", filters={"price_list": price_list}, fields=["item_code", "creation", "modified", "valid_from", "customer", "batch_no"]) if price_list else []
    codes = L.price_changed_codes(rows, day, getdate(today()))
    stock = {}
    if codes:
        stock = {r[0]: flt(r[1]) for r in frappe.db.sql("""select item_code, actual_qty from `tabBin` where warehouse = %s and item_code in %s and actual_qty > 0""",
                                                         (branch, tuple(codes)))}
    held = sorted(stock)
    info = LB._item_info(set(held))
    price = LB._prices(price_list, set(held))
    items, lines, no_bar, no_price = [], [], [], []
    for code in held:
        i = info.get(code) or {}
        p = price.get(code)
        if p is None:
            no_price.append(code)
            continue
        if not i.get("barcode"):
            no_bar.append(code)
            continue
        pieces = stock[code]
        items.append({"item_code": code, "item_name": i.get("item_name"), "color": i.get("color"), "size": i.get("size"), "price": p, "pieces": pieces})
        lines.append({"item_name": i.get("item_name"), "color": i.get("color"), "size": i.get("size"), "season": i.get("season"), "barcode": i["barcode"],
                      "price": p, "qty": pieces})
    try:
        labels = L.expand(lines)
    except L.LabelError as e:
        frappe.throw(str(e))
    return {"branch": branch, "since": str(day), "items": items, "labels": labels, "no_barcode": no_bar, "no_price": no_price}


@frappe.whitelist(methods=["GET"])
def branches():
    """The branches the caller may print price labels for (the page's choice)."""
    roles = set(frappe.get_roles())
    if frappe.session.user == "Guest" or not L.access_allowed(C.decision(frappe.session.user, LB.CAPABILITY),
                                                               bool(roles & (set(LB.PRINT_ROLES) | set(B.CHAIN_WIDE_ROLES)))):
        _refuse(_("No permission to print labels"))
    if B.is_restricted():
        return B.user_branches()
    return [p.warehouse for p in frappe.get_all("POS Profile", filters={"disabled": 0}, fields=["warehouse"], distinct=True, order_by="warehouse asc") if p.warehouse]


@frappe.whitelist(methods=["GET"])
def price_change_rows(branch: str, since: str | None = None):
    res = collect(branch, since)
    return {"branch": res["branch"], "since": res["since"], "items": res["items"], "labels": len(res["labels"]), "no_barcode": res["no_barcode"],
            "no_price": res["no_price"]}


@frappe.whitelist(methods=["GET"])
def print_price_change(branch: str, since: str | None = None, size: str | None = None, width: str | None = None, height: str | None = None):
    """A printable page of the new-price labels (open in a browser, press Print)."""
    nm, w, h = LB._size(size, width, height)
    res = collect(branch, since)
    notes = []
    if res["no_barcode"]:
        notes.append(_("No barcode, not printed: {0}.").format(", ".join(res["no_barcode"])))
    html = L.page_html(res["labels"], w, h, title=f"{branch} {res['since']} {nm}", notes=" ".join(notes))
    frappe.respond_as_web_page(f"Labels {branch}", html, fullpage=True, http_status_code=200)
