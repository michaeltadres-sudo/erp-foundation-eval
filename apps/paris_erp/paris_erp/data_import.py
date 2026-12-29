"""F6 / G11 / D-080: the data import wizard (Sahl or any other program), the Frappe side of paris_erp/import_logic.py.

Steps (every one is a whitelisted POST, owner only):  upload -> set_mapping (preset or by hand) -> preview -> dry_run -> commit -> (reverse before go-live).
  * Only the designated owner (owner.is_owner), only while the setup load mode is on (D-032 (5)), and only with the configurable permission IMP-RUN (D-097; IMP-REVERSE and
    IMP-PRESET for the other two actions). After the setup mode ends nothing can be imported or reversed (that is the go-live line).
  * The file is kept on the run (PARIS Import Run) so that the dry run and the commit read the very same bytes; a commit needs a clean dry run of exactly this file and mapping.
  * DRY RUN ON A COPY: the whole import is executed for real inside a database savepoint and rolled back, so it runs against an exact copy of the live data and leaves nothing.
  * COMMIT is all or nothing (a savepoint); every created document is listed on the run so that REVERSE can take it back: submitted entries are cancelled, other documents
    are deleted (or disabled when ERPNext keeps a link to them). Reversal is refused when a created document was used after the import.
  * Native ERPNext documents only (Item, Customer, Supplier, Contact, Item Price, Journal Entry 'Opening Entry', Stock Entry 'Material Receipt'); no ERPNext core change.
  * Opening stock becomes FIFO opening lots (study D-F10): one Stock Entry per branch with one row per lot, each at its supplier price, so ERPNext's FIFO layers are the lots.
  * Every action (also a refused one) is a PARIS Audit Log row, event data_import / data_import_refused."""
import base64
import json

import frappe
from frappe import _
from frappe.utils import flt, getdate, now_datetime, nowdate

from paris_erp import audit_log
from paris_erp import import_logic as L
from paris_erp.capabilities import has_capability
from paris_erp.owner import is_owner

RUN, PRESET = "PARIS Import Run", "PARIS Import Preset"
EVENT = "data_import"
MAX_PREVIEW = 20
ATTR = {"Size": "PARIS Size", "Color": "PARIS Color"}


# ------------------------------------------------------------------ who may
def _setup_mode():
    from paris_erp import limits

    return limits.setup_load_mode()


def _refuse(code, action, message, run=None):
    try:
        audit_log.defer(EVENT + "_refused", RUN, run, reason=f"[{code}] {action}", details={"action": action, "code": code})
    except Exception:  # noqa: BLE001  (the refusal itself must not depend on the log queue)
        frappe.log_error(title="PARIS data import: refusal could not be logged")
    frappe.throw(_("[IMPORT_{0}] {1}").format(code, message), frappe.PermissionError, title=_("PARIS data import"))


def _require(action, capability="IMP-RUN", run=None):
    user = frappe.session.user
    setup = _setup_mode()
    ok, code = L.may_import(is_owner(user), setup, has_capability(user, capability), go_live=not setup)
    if not ok:
        msg = {"NOT_OWNER": "only the owner may import data", "AFTER_GO_LIVE": "importing is closed: the setup load mode is off (go-live)",
               "NOT_SETUP_MODE": "importing is allowed only in the setup load mode", "NO_CAPABILITY": f"the owner has not given you the permission {capability}"}[code]
        _refuse(code, action, msg, run)
    return user


def has_permission(doc, ptype=None, user=None):
    return bool(is_owner(user or frappe.session.user))


def query_conditions(user=None):
    return "" if is_owner(user or frappe.session.user) else "1=0"


# ------------------------------------------------------------------ presets
def _builtin():
    return {n: {"preset_name": n, "builtin": 1, "confirmed": p["confirmed"], "note": p["note"]} for n, p in L.PRESETS.items()}


@frappe.whitelist(methods=["POST"])
def presets(target=None):
    """The built-in presets (Sahl: a template NOT yet confirmed against a real export) and the owner's saved ones."""
    frappe.only_for("System Manager")      # the permission gate; the owner test and the D-097 permission follow in _require
    _require("presets")
    out = list(_builtin().values())
    filters = {"target": target} if target else {}
    for r in frappe.get_all(PRESET, filters=filters, fields=["preset_name", "target", "mapping", "note"], limit_page_length=0):
        out.append({"preset_name": r.preset_name, "builtin": 0, "confirmed": 1, "target": r.target, "mapping": json.loads(r.mapping or "{}"), "note": r.note})
    return out


@frappe.whitelist(methods=["POST"])
def save_preset(preset_name, target, mapping, note=None):
    """Save a column mapping {field: heading} as a reusable preset (owner, IMP-PRESET). The built-in names cannot be overwritten."""
    frappe.only_for("System Manager")      # the permission gate; the owner test and the D-097 permission follow in _require
    _require("save_preset", "IMP-PRESET")
    mapping = _json(mapping)
    name = (preset_name or "").strip()
    if not name or len(name) > 100 or name in L.PRESETS or target not in L.TARGETS:
        frappe.throw(_("[IMPORT_PRESET] a preset needs its own name (not a built-in one) and a valid target"), frappe.ValidationError)
    bad = [p for p in L.check_mapping(target, mapping, list(mapping.values())) if p[1] in ("UNKNOWN_FIELD", "HEADER_USED_TWICE")]
    if bad:
        frappe.throw(_("[IMPORT_PRESET] the mapping has unknown or repeated columns: {0}").format(bad), frappe.ValidationError)
    doc = frappe.get_doc(PRESET, name) if frappe.db.exists(PRESET, name) else frappe.new_doc(PRESET)
    doc.update({"preset_name": name, "target": target, "mapping": json.dumps(mapping, ensure_ascii=False), "note": (note or "")[:500]})
    doc.flags.ignore_permissions = True
    doc.save() if not doc.is_new() else doc.insert()
    audit_log.log(EVENT, PRESET, doc.name, reason="preset saved", details={"action": "save_preset", "target": target, "columns": len(mapping)})
    return doc.name


# ------------------------------------------------------------------ the run record
def _json(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            frappe.throw(_("[IMPORT_BAD_REQUEST] the mapping is not valid JSON"), frappe.ValidationError)
    if not isinstance(v, dict) or not all(isinstance(k, str) and isinstance(x, str) for k, x in v.items()):
        frappe.throw(_("[IMPORT_BAD_REQUEST] the mapping must be {field: column heading}"), frappe.ValidationError)
    return v


def _run(name):
    if not name or not frappe.db.exists(RUN, name):
        frappe.throw(_("[IMPORT_NOT_FOUND] no such import run"), frappe.DoesNotExistError)
    return frappe.get_doc(RUN, name)


def _save(doc, **vals):
    doc.update(vals)
    doc.flags.ignore_permissions = True
    doc.save()


def _table(run):
    data = base64.b64decode(run.file_b64 or "")
    if not data:
        frappe.throw(_("[IMPORT_NO_FILE] the file of this run is no longer kept (it was committed or reversed): upload it again"), frappe.ValidationError)
    try:
        headers, rows, numbers = L.read_table_numbered(data, run.file_name)
    except L.ImportFileError as e:
        frappe.throw(_("[IMPORT_BAD_FILE] {0}").format(str(e)), frappe.ValidationError)
    return data, headers, rows, numbers


def _lines_hash(run):
    if run.lines_run and frappe.db.exists(RUN, run.lines_run):
        return frappe.db.get_value(RUN, run.lines_run, "file_hash")
    return None


def _hash(run, data):
    return L.file_hash(data, {"mapping": json.loads(run.mapping or "{}"), "lines": _lines_hash(run), "cutover": str(run.cutover_date or "")}, run.target)


@frappe.whitelist(methods=["POST"])
def upload(target, file_name, file_b64, preset=None):
    """Step 1: keep the file on a new Draft run, read it (.xlsx or .csv), guess the mapping (from the preset, or from the headings) and answer the headings and a few rows."""
    frappe.only_for("System Manager")      # the permission gate; the owner test and the D-097 permission follow in _require
    _require("upload")
    if target not in L.TARGETS:
        frappe.throw(_("[IMPORT_BAD_REQUEST] unknown target"), frappe.ValidationError)
    try:
        data = base64.b64decode(file_b64 or "", validate=False)
    except Exception:  # noqa: BLE001
        frappe.throw(_("[IMPORT_BAD_FILE] the file content is not valid base64"), frappe.ValidationError)
    try:
        headers, rows = L.read_table(data, file_name)
    except L.ImportFileError as e:
        frappe.throw(_("[IMPORT_BAD_FILE] {0}").format(str(e)), frappe.ValidationError)
    saved = frappe.db.get_value(PRESET, preset, ["target", "mapping"], as_dict=True) if preset and preset not in L.PRESETS and frappe.db.exists(PRESET, preset) else None
    if saved:
        mapping = {f: h for f, h in json.loads(saved.mapping or "{}").items() if h in headers}
    else:
        mapping = L.auto_map(target, headers, L.PRESETS.get(preset))
    doc = frappe.new_doc(RUN)
    doc.update({"target": target, "status": "Draft", "file_name": (file_name or "")[:140], "preset": (preset or "")[:140], "rows": len(rows), "run_by": frappe.session.user,
                "run_at": now_datetime(), "mapping": json.dumps(mapping, ensure_ascii=False), "file_b64": base64.b64encode(data).decode(), "cutover_date": nowdate()})
    doc.file_hash = _hash(doc, data)
    doc.flags.ignore_permissions = True
    doc.insert()
    audit_log.log(EVENT, RUN, doc.name, reason="file uploaded", details={"action": "upload", "target": target, "file": doc.file_name, "rows": len(rows), "preset": preset or None})
    return {"run": doc.name, "headers": headers, "mapping": mapping, "rows": len(rows), "sample": rows[:5], "problems": L.check_mapping(target, mapping, headers),
            "preset_confirmed": (L.PRESETS[preset]["confirmed"] if preset in L.PRESETS else None)}


@frappe.whitelist(methods=["POST"])
def set_mapping(run, mapping, cutover_date=None, lines_run=None):
    """Step 2: the mapping {field: heading} (and for opening stock / lots: the cut-over date and the supplier invoice lines run). A change throws away an earlier dry run."""
    frappe.only_for("System Manager")      # the permission gate; the owner test and the D-097 permission follow in _require
    _require("set_mapping", run=run)
    doc = _run(run)
    if doc.status not in ("Draft", "Dry run"):
        frappe.throw(_("[IMPORT_STATE] this run is {0}; start a new one").format(doc.status), frappe.ValidationError)
    mapping = _json(mapping)
    headers = _table(doc)[1]
    problems = L.check_mapping(doc.target, mapping, headers)
    vals = {"mapping": json.dumps(mapping, ensure_ascii=False), "status": "Draft", "report": None}
    if cutover_date:
        vals["cutover_date"] = getdate(cutover_date)
    if lines_run:
        lr = _run(lines_run)
        if lr.target != "purchase_lines" or lr.status not in ("Dry run", "Committed") or doc.target != "opening_stock":
            frappe.throw(_("[IMPORT_STATE] the invoice lines run must be a clean purchase_lines run, used by an opening_stock run"), frappe.ValidationError)
        vals["lines_run"] = lr.name
    _save(doc, **vals)
    data = base64.b64decode(doc.file_b64)
    _save(doc, file_hash=_hash(doc, data))
    audit_log.log(EVENT, RUN, doc.name, reason="mapping set", details={"action": "set_mapping", "problems": problems, "columns": len(mapping)})
    return {"run": doc.name, "problems": problems}


# ------------------------------------------------------------------ reading the site
def _warehouses():
    out = {}
    for w in frappe.get_all("Warehouse", filters={"is_group": 0, "disabled": 0}, fields=["name", "warehouse_name"], limit_page_length=0):
        out[L._key(w.name)] = w.name
        out.setdefault(L._key(w.warehouse_name), w.name)
    return out


def _existing(target):
    ex = {}
    if target in ("item", "opening_stock", "purchase_lines"):
        ex["item_code"] = set(frappe.get_all("Item", pluck="name", limit_page_length=0)) | set(frappe.get_all("Item", pluck="item_code", limit_page_length=0))
    if target == "item":
        ex["barcode"] = set(frappe.get_all("Item Barcode", pluck="barcode", limit_page_length=0))
    if target == "customer":
        ex["customer_name"] = set(frappe.get_all("Customer", pluck="customer_name", limit_page_length=0)) | set(frappe.get_all("Customer", pluck="name", limit_page_length=0))
    if target == "supplier":
        ex["supplier_name"] = set(frappe.get_all("Supplier", pluck="supplier_name", limit_page_length=0)) | set(frappe.get_all("Supplier", pluck="name", limit_page_length=0))
    if target == "opening_stock":
        ex["branch"] = set(_warehouses())
    return ex


def _season_field():
    return frappe.get_meta("Item").has_field("season")


def _build(doc):
    """(data, headers, rows, records, report) of a run: the validation report with everything the site adds (existing names, stock already on the books, the season field)."""
    data, headers, rows, numbers = _table(doc)
    mapping = json.loads(doc.mapping or "{}")
    pre = [{"row": 0, "field": f, "code": c, "message": f"mapping: {f}: {c}"} for f, c in L.check_mapping(doc.target, mapping, headers)]
    recs, errs = L.apply_mapping(doc.target, headers, rows, mapping, numbers)
    if doc.target == "opening_stock":
        wmap = _warehouses()
        for r in recs:
            if r.get("branch"):
                r["branch_input"] = r["branch"]
                r["branch"] = wmap.get(L._key(r["branch"]), r["branch"])
        codes = [r["item_code"] for r in recs if r.get("item_code")]
        if codes:
            busy = set(frappe.db.sql("select distinct item_code from `tabStock Ledger Entry` where is_cancelled = 0 and item_code in %(c)s", {"c": codes}, pluck=True))
            for r in recs:
                if r.get("item_code") in busy:
                    pre.append({"row": r["_row"], "field": "item_code", "code": "ITEM_HAS_STOCK", "message": "this item already has stock movements: opening stock would double it"})
    report = L.validate(doc.target, recs, _existing(doc.target), pre_errors=pre + errs)
    if doc.target == "item" and any(r.get("season") for r in recs) and not _season_field():
        report["warnings"].insert(0, {"row": 0, "field": "season", "code": "SEASON_FIELD_MISSING", "message": "the Item has no season field on this site yet (feature F1): the season column is not stored"})
        report["counts"]["warnings"] += 1
    if doc.target == "opening_stock":
        if not doc.lines_run:
            report["warnings"].insert(0, {"row": 0, "field": "lines_run", "code": "NO_INVOICE_LINES", "message": "no supplier invoice lines: every opening lot will be supplier UNKNOWN (not claimable)"})
            report["counts"]["warnings"] += 1
    return data, headers, recs, report


@frappe.whitelist(methods=["POST"])
def preview(run):
    """Step 3: the first rows as they would be imported, and the validation report (nothing is written)."""
    frappe.only_for("System Manager")      # the permission gate; the owner test and the D-097 permission follow in _require
    _require("preview", run=run)
    doc = _run(run)
    _, _, recs, report = _build(doc)
    out = {"run": doc.name, "records": [{k: v for k, v in r.items() if not k.startswith("_") or k == "_row"} for r in recs[:MAX_PREVIEW]], "report": report}
    audit_log.log(EVENT, RUN, doc.name, reason="preview", details={"action": "preview", "errors": report["counts"]["errors"], "warnings": report["counts"]["warnings"]})
    return out


# ------------------------------------------------------------------ creating documents
def _company():
    c = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name", order_by="creation")
    if not c:
        frappe.throw(_("[IMPORT_NO_COMPANY] no company is set up"), frappe.ValidationError)
    return c


def _first_leaf(doctype, setting_doctype, setting_field, root_hint):
    v = frappe.db.get_single_value(setting_doctype, setting_field)
    if v and frappe.db.exists(doctype, v):
        return v
    v = frappe.db.get_value(doctype, {"is_group": 0}, "name", order_by="creation")
    return v or root_hint


def _insert(doc, created, submit=False):
    doc.flags.ignore_permissions = True
    doc.insert()
    created.append([doc.doctype, doc.name])
    if submit:
        doc.submit()
    return doc


def _add_limit(customer, company, limit):
    """CI run 52569676256: the limit is added AFTER the opening entry (ERPNext's Journal Entry refuses a balance above the limit, and a
    customer who already owes more than his limit is normal in a move). The same row the Customer form makes, logged like any limit change
    (credit_guard._log_change, the setup-load reason); the customer itself was inserted by this import."""
    from paris_erp.credit_guard import _log_change
    from paris_erp.limits import SETUP_REASON

    doc = frappe.get_doc("Customer", customer)
    idx = len(doc.get("credit_limits") or []) + 1
    frappe.get_doc({"doctype": "Customer Credit Limit", "parent": customer, "parenttype": "Customer", "parentfield": "credit_limits", "idx": idx,
                    "company": company, "credit_limit": flt(limit)}).db_insert()
    _log_change(doc, {}, {company: (flt(limit), 0)}, SETUP_REASON)


def _opening_je(created, run, party_type, party, amount, company, date):
    acc = "default_receivable_account" if party_type == "Customer" else "default_payable_account"
    party_account = frappe.get_cached_value("Company", company, acc)
    temp = frappe.db.get_value("Account", {"company": company, "account_name": "Temporary Opening", "is_group": 0}, "name")
    if not party_account or not temp:
        frappe.throw(_("[IMPORT_NO_ACCOUNT] the company has no default {0} account or no 'Temporary Opening' account").format(party_type), frappe.ValidationError)
    # a customer's positive balance is owed TO us (debit); a supplier's positive balance is owed BY us (credit)
    party_debit = amount > 0 if party_type == "Customer" else amount < 0
    a = abs(amount)
    rows = [{"account": party_account, "party_type": party_type, "party": party, ("debit_in_account_currency" if party_debit else "credit_in_account_currency"): a},
            {"account": temp, ("credit_in_account_currency" if party_debit else "debit_in_account_currency"): a}]
    je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Opening Entry", "is_opening": "Yes", "company": company, "posting_date": date,
                         "user_remark": f"Opening balance imported by {run}", "accounts": rows})
    _insert(je, created, submit=True)


def _contact(created, party_type, party, mobile):
    c = frappe.get_doc({"doctype": "Contact", "first_name": party[:100], "links": [{"link_doctype": party_type, "link_name": party}],
                        "phone_nos": [{"phone": mobile, "is_primary_mobile_no": 1}]})
    _insert(c, created)


def _ensure_attribute(created, key, values):
    name = ATTR[key]
    if frappe.db.exists("Item Attribute", name):
        at = frappe.get_doc("Item Attribute", name)
        have = {v.attribute_value for v in at.item_attribute_values}
        add = [v for v in values if v not in have]
        if add:
            for v in add:
                at.append("item_attribute_values", {"attribute_value": v, "abbr": v[:140]})
            at.flags.ignore_permissions = True
            at.save()
        return
    at = frappe.get_doc({"doctype": "Item Attribute", "attribute_name": name, "item_attribute_values": [{"attribute_value": v, "abbr": v[:140]} for v in values]})
    _insert(at, created)


def _group(created, name):
    if not name:
        return frappe.db.get_single_value("Stock Settings", "item_group") or _first_leaf("Item Group", "Stock Settings", "item_group", "All Item Groups")
    if not frappe.db.exists("Item Group", name):
        _insert(frappe.get_doc({"doctype": "Item Group", "item_group_name": name, "parent_item_group": "All Item Groups", "is_group": 0}), created)
    return name


def _uom(name):
    name = name or "Nos"
    if not frappe.db.exists("UOM", name):
        frappe.throw(_("[IMPORT_UOM] the unit {0} does not exist in ERPNext: create it first or map to a known unit").format(name), frappe.ValidationError)
    return name


def _price_list():
    pl = frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"
    if not frappe.db.exists("Price List", pl):
        frappe.throw(_("[IMPORT_NO_PRICE_LIST] the selling price list {0} does not exist").format(pl), frappe.ValidationError)
    return pl


def _make_item(created, r, group, extra=None):
    d = {"doctype": "Item", "item_code": r["item_code"], "item_name": r["item_name"], "item_group": group, "stock_uom": _uom(r.get("uom")), "is_stock_item": 1,
         "valuation_method": "FIFO", "barcodes": [{"barcode": b} for b in L.split_barcodes(r.get("barcode"))]}
    d.update(extra or {})
    if r.get("season") and _season_field():
        d["season"] = r["season"]
    item = _insert(frappe.get_doc(d), created)
    if r.get("selling_price") is not None:
        pl = _price_list()
        _insert(frappe.get_doc({"doctype": "Item Price", "item_code": item.name, "price_list": pl, "price_list_rate": r["selling_price"], "selling": 1,
                                "currency": frappe.db.get_value("Price List", pl, "currency")}), created)


def _create_items(created, recs):
    plan = L.plan_items(recs)
    for a, vals in plan["attribute_values"].items():
        _ensure_attribute(created, a, vals)
    for t in plan["templates"]:
        if frappe.db.exists("Item", t["item_code"]):
            continue
        _make_item(created, {"item_code": t["item_code"], "item_name": t["item_name"], "season": t.get("season"), "uom": t.get("uom")}, _group(created, t.get("item_group")),
                   {"has_variants": 1, "attributes": [{"attribute": ATTR[a]} for a in t["attributes"]]})
    for v in plan["variants"]:
        attrs = [{"attribute": ATTR[a], "attribute_value": v[f]} for a, f in (("Size", "size"), ("Color", "color")) if v.get(f)]
        _make_item(created, v, _group(created, v.get("item_group")), {"variant_of": v["variant_of"], "attributes": attrs})
    for s in plan["simple"]:
        _make_item(created, s, _group(created, s.get("item_group")))


def _create_parties(created, run, recs, kind, company, date):
    if kind == "Customer":
        group = _first_leaf("Customer Group", "Selling Settings", "customer_group", "All Customer Groups")
        terr = _first_leaf("Territory", "Selling Settings", "territory", "All Territories")
    else:
        group = _first_leaf("Supplier Group", "Buying Settings", "supplier_group", "All Supplier Groups")
    for r in recs:
        if kind == "Customer":
            d = {"doctype": "Customer", "customer_name": r["customer_name"], "customer_type": "Individual", "customer_group": group, "territory": terr}
            name = _insert(frappe.get_doc(d), created).name
        else:
            name = _insert(frappe.get_doc({"doctype": "Supplier", "supplier_name": r["supplier_name"], "supplier_group": group, "supplier_type": "Company"}), created).name
        if r.get("mobile"):
            _contact(created, kind, name, r["mobile"])
        if r.get("opening_balance"):
            _opening_je(created, run, kind, name, r["opening_balance"], company, date)
        if kind == "Customer" and r.get("credit_limit"):
            _add_limit(name, company, r["credit_limit"])


def _lots(doc, recs):
    stock = [{"item_code": r["item_code"], "branch": r["branch"], "qty": r["qty"], "cost": r.get("cost")} for r in recs if r.get("qty") is not None]
    lines = []
    if doc.lines_run:
        lr = _run(doc.lines_run)
        h, rows, nums = _table(lr)[1:]
        lrecs, _e = L.apply_mapping("purchase_lines", h, rows, json.loads(lr.mapping or "{}"), nums)
        lines = [x for x in lrecs if not x.get("_bad")]
    lots = L.plan_opening_lots(stock, lines)
    bad = L.lots_match_counts(stock, lots)
    if bad:
        frappe.throw(_("[IMPORT_LOTS] the opening lots do not add up to the counted stock: {0}").format(bad[:3]), frappe.ValidationError)
    return lots


def _create_stock(created, doc, recs, company, date):
    lots = _lots(doc, recs)
    temp = frappe.db.get_value("Account", {"company": company, "account_name": "Temporary Opening", "is_group": 0}, "name")
    if not temp:
        frappe.throw(_("[IMPORT_NO_ACCOUNT] the company has no 'Temporary Opening' account"), frappe.ValidationError)
    by_branch = {}
    for lot in lots:
        by_branch.setdefault(lot["branch"], []).append(lot)
    for branch, ls in sorted(by_branch.items()):
        rows = []
        for lot in ls:
            row = {"item_code": lot["item_code"], "qty": lot["qty"], "basic_rate": lot["rate"], "t_warehouse": branch, "expense_account": temp}
            if not lot["rate"]:
                row["allow_zero_valuation_rate"] = 1
            rows.append(row)
        se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": company, "is_opening": "Yes",
                             "posting_date": date, "to_warehouse": branch, "remarks": f"Opening stock lots imported by {doc.name} (FIFO study D-F10)", "items": rows})
        _insert(se, created, submit=True)
    return lots


def _create_all(doc, recs):
    created, lots = [], None
    company, date = _company(), str(doc.cutover_date or nowdate())
    good = [r for r in recs if not r.get("_bad")]
    if doc.target == "item":
        _create_items(created, good)
    elif doc.target == "customer":
        _create_parties(created, doc.name, good, "Customer", company, date)
    elif doc.target == "supplier":
        _create_parties(created, doc.name, good, "Supplier", company, date)
    elif doc.target == "opening_stock":
        lots = _create_stock(created, doc, good, company, date)
    return created, lots


def _summary(created):
    out = {}
    for dt, _name in created:
        out[dt] = out.get(dt, 0) + 1
    return out


def _forget(created):
    for dt, name in created:
        try:
            frappe.clear_document_cache(dt, name)
        except Exception:  # noqa: BLE001
            pass


@frappe.whitelist(methods=["POST"])
def dry_run(run):
    """Step 4: the full import on a COPY: it runs for real inside a savepoint that is rolled back, so nothing stays. Answers what would be created, the FIFO lots and the report.
    The run becomes 'Dry run' (and may be committed) only when the report has no error."""
    frappe.only_for("System Manager")      # the permission gate; the owner test and the D-097 permission follow in _require
    _require("dry_run", run=run)
    doc = _run(run)
    if doc.status not in ("Draft", "Dry run"):
        frappe.throw(_("[IMPORT_STATE] this run is {0}").format(doc.status), frappe.ValidationError)
    data, _h, recs, report = _build(doc)
    would, lots, failure = {}, None, None
    if report["ok"]:
        sp = "paris_import_dry_run"
        frappe.db.savepoint(sp)
        created = []
        try:
            created, lots = _create_all(doc, recs)
            would = _summary(created)
        except Exception as e:  # noqa: BLE001
            import traceback

            failure = f"{type(e).__name__}: {str(e)[:300]} @ " + " <- ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_tb(e.__traceback__)[-6:]))
        finally:
            frappe.db.rollback(save_point=sp)
            _forget(created)
    ok = report["ok"] and failure is None
    if failure:
        report["errors"].insert(0, {"row": 0, "field": "", "code": "WOULD_FAIL", "message": failure})
        report["counts"]["errors"] += 1
        report["ok"] = False
    _save(doc, status="Dry run" if ok else "Draft", report=json.dumps(report, ensure_ascii=False, default=str), errors=report["counts"]["errors"], warnings=report["counts"]["warnings"],
          file_hash=_hash(doc, data), rows=len(recs), notes=json.dumps({"dry_run_at": str(now_datetime()), "would_create": would}))
    audit_log.log(EVENT, RUN, doc.name, reason="dry run (rolled back)", details={"action": "dry_run", "ok": ok, "would_create": would, "errors": report["counts"]["errors"],
                                                                                 "warnings": report["counts"]["warnings"], "target": doc.target})
    return {"run": doc.name, "ok": ok, "would_create": would, "lots": lots, "report": report}


@frappe.whitelist(methods=["POST"])
def commit(run):
    """Step 5: the import for real, all or nothing. Needs a clean dry run of exactly this file and mapping. The created documents are recorded on the run (for reversal)."""
    frappe.only_for("System Manager")      # the permission gate; the owner test and the D-097 permission follow in _require
    _require("commit", run=run)
    doc = _run(run)
    data = base64.b64decode(doc.file_b64 or "") if doc.file_b64 else b""
    blocker = L.commit_blocker({"status": doc.status, "file_hash": doc.file_hash, "errors": doc.errors}, _hash(doc, data)) if data else "FILE_CHANGED"
    if blocker:
        _refuse(blocker, "commit", f"commit refused ({blocker}): run a clean dry run of this exact file and mapping first", doc.name)
    data, _h, recs, report = _build(doc)
    if not report["ok"]:
        _refuse("ERRORS_IN_REPORT", "commit", "the report has errors now (the site changed since the dry run): run the dry run again", doc.name)
    sp = "paris_import_commit"
    frappe.db.savepoint(sp)
    try:
        created, lots = _create_all(doc, recs)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback(save_point=sp)
        _save(doc, status="Failed", notes=json.dumps({"failed": f"{type(e).__name__}: {str(e)[:500]}"}))
        audit_log.defer(EVENT + "_refused", RUN, doc.name, reason="[COMMIT_FAILED] nothing was imported", details={"action": "commit", "error": str(e)[:300]})
        frappe.db.commit()  # nosemgrep: the failure is recorded; the import itself was rolled back above
        frappe.throw(_("[IMPORT_COMMIT_FAILED] nothing was imported: {0}").format(str(e)[:300]), frappe.ValidationError)
    keep_file = doc.target == "purchase_lines"       # the invoice lines are read later by the opening stock run
    _save(doc, status="Committed", created_docs=json.dumps(created), lots=json.dumps(lots, default=str) if lots else None, run_by=frappe.session.user, run_at=now_datetime(),
          file_b64=doc.file_b64 if keep_file else None, rows=len(recs))
    audit_log.log(EVENT, RUN, doc.name, reason="committed", details={"action": "commit", "target": doc.target, "created": _summary(created), "rows": len(recs),
                                                                     "warnings": report["counts"]["warnings"], "setup_load": 1})
    return {"run": doc.name, "created": _summary(created), "lots": len(lots or [])}


# ------------------------------------------------------------------ reversal
def _used_after(created, doc):
    mine = {n for dt, n in created if dt in ("Journal Entry", "Stock Entry")}
    items = [n for dt, n in created if dt == "Item"]
    parties = [(dt, n) for dt, n in created if dt in ("Customer", "Supplier")]
    if items:
        for v in frappe.db.sql("select distinct voucher_no from `tabStock Ledger Entry` where is_cancelled = 0 and item_code in %(i)s", {"i": items}, pluck=True):
            if v not in mine:
                return f"item stock was used by {v}"
        if frappe.db.exists("Sales Invoice Item", {"item_code": ["in", items], "docstatus": 1}):
            return "an item was sold"
    for dt, n in parties:
        for v in frappe.db.sql("select distinct voucher_no from `tabGL Entry` where is_cancelled = 0 and party_type = %s and party = %s", (dt, n), pluck=True):
            if v not in mine:
                return f"{dt} {n} was used by {v}"
    return None


@frappe.whitelist(methods=["POST"])
def reverse(run, reason):
    """Take a committed import back, before go-live: cancels its Journal / Stock Entries, deletes (or disables) what it created. Refused when any of it was used since."""
    frappe.only_for("System Manager")      # the permission gate; the owner test and the D-097 permission follow in _require
    _require("reverse", "IMP-REVERSE", run=run)
    doc = _run(run)
    ok, code = L.can_reverse({"status": doc.status}, go_live=not _setup_mode())
    if not ok:
        _refuse(code, "reverse", f"reversal refused ({code})", doc.name)
    from paris_erp import reason as R

    R.check(reason, 10, "reason for reversing the import", RUN, doc.name)
    created = json.loads(doc.created_docs or "[]")
    used = _used_after(created, doc)
    if used:
        _refuse("USED_AFTER_IMPORT", "reverse", f"reversal refused: {used}", doc.name)
    sp = "paris_import_reverse"
    frappe.db.savepoint(sp)
    kept = []
    try:
        for dt, name in reversed(created):
            if not frappe.db.exists(dt, name):
                continue
            d = frappe.get_doc(dt, name)
            if dt in ("Journal Entry", "Stock Entry"):
                if d.docstatus == 1:
                    d.flags.ignore_permissions = True
                    d.cancel()
                continue
            inner = f"paris_import_rev_{len(kept)}_{abs(hash(name)) % 100000}"
            frappe.db.savepoint(inner)
            try:
                frappe.delete_doc(dt, name, ignore_permissions=True, force=True)
            except Exception:  # noqa: BLE001
                frappe.db.rollback(save_point=inner)
                if d.meta.has_field("disabled"):
                    frappe.db.set_value(dt, name, "disabled", 1)
                    kept.append([dt, name, "disabled"])
                else:
                    raise
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback(save_point=sp)
        frappe.throw(_("[IMPORT_REVERSE_FAILED] nothing was reversed: {0}").format(str(e)[:300]), frappe.ValidationError)
    _save(doc, status="Reversed", reversed_by=frappe.session.user, reversed_at=now_datetime(), reverse_reason=reason[:500], file_b64=None, notes=json.dumps({"kept_disabled": kept}))
    audit_log.log(EVENT, RUN, doc.name, reason=reason, details={"action": "reverse", "target": doc.target, "reversed": _summary(created), "kept_disabled": kept})
    return {"run": doc.name, "reversed": _summary(created), "kept_disabled": kept}


@frappe.whitelist(methods=["POST"])
def runs():
    """The import log, newest first (owner only): who, when, what, the status. File contents are never returned."""
    frappe.only_for("System Manager")      # the permission gate; the owner test and the D-097 permission follow in _require
    _require("runs")
    return frappe.get_all(RUN, fields=["name", "target", "status", "file_name", "rows", "errors", "warnings", "run_by", "run_at", "reversed_by", "reversed_at"], order_by="creation desc",
                          limit_page_length=200)


def sample_template(target):
    """A header-only sample .xlsx for a target (the field names), as bytes: what to put in an export of another program."""
    return L.write_xlsx([list(L.TARGETS[target]["fields"])])

