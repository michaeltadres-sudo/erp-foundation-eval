"""F3 bulk barcode labels: gathers the label rows of ONE submitted document and renders them (the drawing is labels_logic, pure Python).

Documents: Purchase Receipt, Purchase Invoice with update_stock = 1, Stock Entry of purpose Material Transfer. Submitted, not a return. One label per piece
(stock qty rounded up). Each label: item name, colour, size, the barcode stored on the Item (EAN-13 when valid, else Code128), the SELLING price of the price list of the
POS Profile of the label's warehouse (the branch), optional season (an Item attribute named like season, or Item.paris_season when that field exists).

Rules: a buying price is never read or printed (only Item Price rows of a selling-only price list, only price_list_rate); a branch-restricted user prints only documents all
of whose label warehouses (Purchase Receipt / Invoice row warehouse; Stock Entry t_warehouse, the receiving branch) are his own branches (branch.user_branches);
the document is read with ignore_permissions AFTER that check and only the item / barcode / selling price fields are used.
Ways in: the whitelisted print_labels (a printable page, for a phone or desktop browser), label_rows (JSON preview) and the native Print Formats 'PARIS Labels ...' (jenv
method paris_labels). Printing is the browser's print dialog; the page sets @page to the label size and holds no driver-specific code."""
import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, today

from paris_erp import branch as B
from paris_erp import capabilities as C
from paris_erp import labels_logic as L

DOCTYPES = ("Purchase Receipt", "Purchase Invoice", "Stock Entry")
PRINT_FORMATS = {"Purchase Receipt": "PARIS Labels PR", "Purchase Invoice": "PARIS Labels PI", "Stock Entry": "PARIS Labels ST"}
CAPABILITY = "STK-LABELS"      # D-097: PRINT_ROLES (+ chain-wide roles) is only the DEFAULT; the owner grants / asks / blocks per person
PRINT_ROLES = ("PARIS Branch Manager", "Stock Manager", "Stock User", "Purchase Manager", "Purchase User")


def _refuse(msg):
    frappe.throw(msg, frappe.PermissionError)


def _label_warehouse(doctype, row):
    return row.get("t_warehouse") if doctype == "Stock Entry" else row.get("warehouse")


def _load(doctype, name):
    if doctype not in DOCTYPES:
        frappe.throw(_("Labels can be printed for: {0}").format(", ".join(DOCTYPES)))
    if frappe.session.user == "Guest":
        _refuse(_("Sign in first"))
    # who (D-097): the owner's per-person decision on STK-LABELS, else the role default. Branch isolation below is fixed and applies to a granted user too.
    # Decided BEFORE the document is looked up and the same refusal answers "missing" and "not yours" to a restricted user (no existence oracle).
    if not L.access_allowed(C.decision(frappe.session.user, CAPABILITY), bool(set(frappe.get_roles()) & (set(PRINT_ROLES) | set(B.CHAIN_WIDE_ROLES)))):
        _refuse(_("No permission to print labels for {0}").format(doctype))
    if not frappe.db.exists(doctype, name):
        if B.is_restricted():
            _refuse(_("Labels can be printed only for documents of your own branch"))
        frappe.throw(_("{0} {1} not found").format(doctype, name), frappe.DoesNotExistError)
    doc = frappe.get_doc(doctype, name)
    whs = [_label_warehouse(doctype, r) for r in doc.get("items") or []]
    if not L.scope_allows(B.is_restricted(), B.user_branches(), whs):
        _refuse(_("Labels can be printed only for documents of your own branch"))
    if doc.docstatus != 1:
        frappe.throw(_("Only a submitted document can be printed as labels"))
    if cint(doc.get("is_return")):
        frappe.throw(_("A return has no labels"))
    if doctype == "Purchase Invoice" and not cint(doc.get("update_stock")):
        frappe.throw(_("This Purchase Invoice does not update stock"))
    if doctype == "Stock Entry" and doc.get("purpose") != "Material Transfer":
        frappe.throw(_("Only a stock transfer (Material Transfer) can be printed as labels"))
    return doc


def _season_attr(attrs):
    for a, v in attrs:
        if "season" in (a or "").lower():
            return v
    return None


def _item_info(codes):
    """{code: {item_name, color, size, season, barcode}} - names and barcodes only."""
    if not codes:
        return {}
    has_season = frappe.get_meta("Item").has_field("paris_season")
    items = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", list(codes)]}, fields=["name", "item_name", "stock_uom"] + (["paris_season"] if has_season else []))}
    attrs, bars = {}, {}
    for a in frappe.get_all("Item Variant Attribute", filters={"parent": ["in", list(codes)], "parenttype": "Item"}, fields=["parent", "attribute", "attribute_value"], order_by="idx asc"):
        attrs.setdefault(a.parent, []).append((a.attribute, a.attribute_value))
    for b in frappe.get_all("Item Barcode", filters={"parent": ["in", list(codes)], "parenttype": "Item"}, fields=["parent", "barcode", "uom"], order_by="idx asc"):
        bars.setdefault(b.parent, []).append(b)
    out = {}
    for c, i in items.items():
        a = attrs.get(c, [])
        kind = lambda k: next((v for n, v in a if k in (n or "").lower()), None)  # noqa: E731
        out[c] = {"item_name": i.item_name, "color": kind("colo"), "size": kind("size"), "barcode": L.pick_barcode(bars.get(c, []), i.stock_uom),
                  "season": (i.get("paris_season") if has_season else None) or _season_attr(a)}
    return out


def _price_list_of_warehouse(wh):
    for p in frappe.get_all("POS Profile", filters={"warehouse": wh, "disabled": 0}, fields=["name", "selling_price_list"], order_by="name asc"):
        if p.selling_price_list:
            pl = frappe.db.get_value("Price List", p.selling_price_list, ["selling", "buying", "enabled"], as_dict=True)
            if pl and cint(pl.selling) and not cint(pl.buying) and cint(pl.enabled):
                return p.selling_price_list
    return None


def _prices(price_list, codes):
    """{code: piece selling rate today} from the selling price list (labels_logic.pick_price: no customer / batch, packing_unit <= 1, stock UOM, in date, latest valid_from then modified); only price_list_rate is read."""
    if not price_list or not codes:
        return {}
    uoms = dict(frappe.get_all("Item", filters={"name": ["in", list(codes)]}, fields=["name", "stock_uom"], as_list=True))
    rows = {}
    for p in frappe.get_all("Item Price", filters={"price_list": price_list, "item_code": ["in", list(codes)]},
                            fields=["item_code", "price_list_rate", "customer", "batch_no", "uom", "packing_unit", "valid_from", "valid_upto", "modified"]):
        rows.setdefault(p.item_code, []).append(p)
    day, out = getdate(today()), {}
    for code, rs in rows.items():
        for r in rs:
            r["valid_from"] = getdate(r["valid_from"]) if r.get("valid_from") else None
            r["valid_upto"] = getdate(r["valid_upto"]) if r.get("valid_upto") else None
        v = L.pick_price(rs, uoms.get(code), day)
        if v is not None:
            out[code] = v
    return out


def collect(doctype, name):
    """-> {labels: [one dict per piece], skipped_no_barcode: [codes], no_price: [codes]} after every check."""
    doc = _load(doctype, name)
    rows = [r for r in doc.get("items") or [] if r.get("item_code")]
    info = _item_info({r.item_code for r in rows})
    by_wh = {}
    for r in rows:
        by_wh.setdefault(_label_warehouse(doctype, r), set()).add(r.item_code)
    price = {}
    for wh, codes in by_wh.items():
        price[wh] = _prices(_price_list_of_warehouse(wh), codes)
    lines, skipped, no_price = [], [], []
    for r in rows:
        i = info.get(r.item_code) or {}
        if not i.get("barcode"):
            skipped.append(r.item_code)
            continue
        p = price[_label_warehouse(doctype, r)].get(r.item_code)
        if p is None and r.item_code not in no_price:
            no_price.append(r.item_code)
        qty = L.label_qty(doctype, r)
        lines.append({"item_name": i["item_name"], "color": i["color"], "size": i["size"], "season": i["season"], "barcode": i["barcode"], "price": p, "qty": qty})
    try:
        labels = L.expand(lines)
    except L.LabelError as e:
        frappe.throw(str(e))
    return {"labels": labels, "skipped_no_barcode": sorted(set(skipped)), "no_price": no_price}


def _size(size, width, height):
    try:
        return L.parse_size(size, width, height)
    except L.LabelError as e:
        frappe.throw(str(e))


def _notes(res):
    n = []
    if res["skipped_no_barcode"]:
        n.append(_("No barcode, not printed: {0}.").format(", ".join(res["skipped_no_barcode"])))
    if res["no_price"]:
        n.append(_("No selling price in the branch price list: {0}.").format(", ".join(res["no_price"])))
    return " ".join(n)


@frappe.whitelist(methods=["GET", "POST"])
def label_rows(doctype: str, name: str, size: str | None = None, width: str | None = None, height: str | None = None):
    """JSON preview: size chosen and one row per label (never any cost field)."""
    frappe.has_permission("Item", "read", throw=True)       # base gate (labels are item data); the document and branch checks follow in collect
    nm, w, h = _size(size, width, height)
    res = collect(doctype, name)
    return {"size": nm, "width_mm": w, "height_mm": h, "count": len(res["labels"]), **res}


@frappe.whitelist(methods=["GET"])
def print_labels(doctype: str, name: str, size: str | None = None, width: str | None = None, height: str | None = None):
    """A printable page of labels (open in a browser, press Print; choose the printer and margins 'none' in the dialog)."""
    frappe.has_permission("Item", "read", throw=True)
    nm, w, h = _size(size, width, height)
    res = collect(doctype, name)
    html = L.page_html(res["labels"], w, h, title=f"{name} {nm}", notes=_notes(res))
    frappe.respond_as_web_page(f"Labels {name}", html, fullpage=True, http_status_code=200)


def paris_labels(doc, size=None):
    """jenv method for the native Print Formats: the labels of the document being printed (same checks as the endpoint)."""
    nm, w, h = _size(size, None, None)
    res = collect(doc.doctype, doc.name)
    return L.page_html(res["labels"], w, h, fragment=True)


@frappe.whitelist(methods=["GET", "POST"])
def labels_fragment(doctype: str, name: str, size: str | None = None):
    """The label HTML fragment of one document (what the native Print Formats embed; same checks as print_labels)."""
    frappe.has_permission("Item", "read", throw=True)
    nm, w, h = _size(size, None, None)
    return L.page_html(collect(doctype, name)["labels"], w, h, fragment=True)


def ensure_print_formats():
    """The three native Print Formats (idempotent). Choose the size in the print view with ?label_size=40x30 (or WxH)."""
    for dt, pf in PRINT_FORMATS.items():
        vals = {"doc_type": dt, "custom_format": 1, "print_format_type": "Jinja", "standard": "No", "disabled": 0, "default_print_language": "",
                "html": '{% if paris_labels is defined %}{{ paris_labels(doc, frappe.form_dict.get("label_size")) }}{% else %}{{ frappe.call("paris_erp.labels.labels_fragment", doctype=doc.doctype, name=doc.name, size=frappe.form_dict.get("label_size")) }}{% endif %}', "module": "PARIS ERP"}
        if frappe.db.exists("Print Format", pf):
            if frappe.db.get_value("Print Format", pf, "modified_by") not in (None, "", "Administrator"):
                continue        # the owner edited it: keep his edit
            frappe.db.set_value("Print Format", pf, {k: v for k, v in vals.items() if k != "module"})
        else:
            frappe.get_doc({"doctype": "Print Format", "name": pf, **vals}).insert(ignore_permissions=True)
