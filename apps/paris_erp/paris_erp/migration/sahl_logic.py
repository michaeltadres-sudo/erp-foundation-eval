"""MIG-1 (D-133 (1)): moving the data from Sahl (سهل) into PARIS ERP. The pure part: no Frappe, tested by tests/paris/test_mig1_sahl.py.

The documented layout (docs/MIG1_sahl_to_paris.md): one file per kind and per branch, named <kind>__<BRANCH>.csv (or .xlsx), kinds
  items          code, name, [model code, size, colour, season, group, unit, barcode, retail / wholesale / cost price]
  customers      code, name, [mobile], balance (signed) OR debit + credit columns, [credit limit]
  suppliers      code, name, [mobile], balance (signed) OR debit + credit columns
  stock          code, qty, [name, unit cost, value]           (the opening stock of that branch, from that branch's own Sahl)
  open_invoices  number, type, status, party code, [date], remaining amount      (optional: only to cross-check the balances)
The headings may be Arabic or English (aliases below); unknown columns are ignored and listed.

The rules of 2 Dec, as code:
  * never clean or change the original data: every cell is kept as read (`raw`), codes stay text (leading zeros), numbers are only parsed for the
    totals; nothing is trimmed, merged or corrected by guess;
  * keep returns and negative balances: credit balances load as credits; negative stock is kept in its own register (ERPNext cannot hold negative
    stock, D-F12) and shown in every total; returns reduce the open-invoice cross-check;
  * drafts and cancelled rows are put apart and never counted; an unknown status is held, not guessed;
  * infer nothing: variants only from an explicit model code, seasons only from 'صيفي/شتوي YYYY' / 'Summer/Winter YYYY' or the owner's season map,
    parties never merged by name (the same name in two branches stays two parties), a code that differs between branches is held, not chosen.
A row with any problem is HELD APART with its reason(s) and the raw cells; it is never half-loaded."""
import datetime
import copy
import hashlib
import json
import re

from paris_erp import import_logic as IL

KINDS = ("items", "customers", "suppliers", "stock", "open_invoices")
_FILE_RE = re.compile(r"^(items|customers|suppliers|stock|open_invoices)__([A-Z0-9]{1,12})\.(csv|xlsx)$")
MAX_TEXT = 140
TOL = 0.005

_CODE = ["كود الصنف", "رقم الصنف", "كود", "الكود", "item code", "itemcode", "code", "sku"]
FIELDS = {
    "items": {
        "code": ("code", True, _CODE),
        "name": ("text", True, ["اسم الصنف", "الصنف", "البيان", "اسم المنتج", "item name", "name", "description"]),
        "model": ("code", False, ["كود الموديل", "الموديل", "model code", "model", "parent code", "template"]),
        "size": ("text", False, ["المقاس", "مقاس", "size"]),
        "color": ("text", False, ["اللون", "لون", "color", "colour"]),
        "season": ("text", False, ["الموسم", "season"]),
        "group": ("text", False, ["المجموعة", "الفئة", "القسم", "group", "category", "item group"]),
        "uom": ("text", False, ["الوحدة", "unit", "uom"]),
        "barcode": ("text", False, ["الباركود", "باركود", "barcode", "barcodes"]),
        "retail_price": ("number", False, ["سعر البيع", "سعر الجمهور", "سعر البيع للجمهور", "سعر القطاعي", "retail price", "selling price", "price"]),
        "wholesale_price": ("number", False, ["سعر الجملة", "wholesale price"]),
        "cost_price": ("number", False, ["سعر التكلفة", "التكلفة", "سعر الشراء", "cost price", "cost"]),
    },
    "customers": {
        "code": ("code", True, ["كود العميل", "رقم العميل", "كود", "الكود", "customer code", "code"]),
        "name": ("text", True, ["اسم العميل", "العميل", "الاسم", "customer name", "customer", "name"]),
        "mobile": ("text", False, ["الموبايل", "المحمول", "التليفون", "الهاتف", "رقم الهاتف", "mobile", "phone", "tel"]),
        "balance": ("number", False, ["الرصيد", "الرصيد الحالي", "الرصيد الافتتاحي", "balance", "opening balance"]),
        "debit": ("number", False, ["مدين", "رصيد مدين", "debit"]),
        "credit": ("number", False, ["دائن", "رصيد دائن", "credit"]),
        "credit_limit": ("number", False, ["حد الائتمان", "الحد الائتماني", "حد الدين", "credit limit"]),
    },
    "suppliers": {
        "code": ("code", True, ["كود المورد", "رقم المورد", "كود", "الكود", "supplier code", "code"]),
        "name": ("text", True, ["اسم المورد", "المورد", "الاسم", "supplier name", "supplier", "name"]),
        "mobile": ("text", False, ["الموبايل", "المحمول", "التليفون", "الهاتف", "رقم الهاتف", "mobile", "phone", "tel"]),
        "balance": ("number", False, ["الرصيد", "الرصيد الحالي", "الرصيد الافتتاحي", "balance", "opening balance"]),
        "debit": ("number", False, ["مدين", "رصيد مدين", "debit"]),
        "credit": ("number", False, ["دائن", "رصيد دائن", "credit"]),
    },
    "stock": {
        "code": ("code", True, _CODE),
        "name": ("text", False, ["اسم الصنف", "الصنف", "البيان", "item name", "name"]),
        "qty": ("number", True, ["الكمية", "الرصيد", "الرصيد الحالي", "الكمية الحالية", "qty", "quantity", "stock"]),
        "cost": ("number", False, ["سعر التكلفة", "التكلفة", "متوسط التكلفة", "unit cost", "cost"]),
        "value": ("number", False, ["القيمة", "قيمة المخزون", "الإجمالي", "value", "stock value"]),
    },
    "open_invoices": {
        "number": ("code", True, ["رقم الفاتورة", "رقم المستند", "invoice no", "invoice number", "number"]),
        "type": ("text", True, ["النوع", "نوع الفاتورة", "نوع المستند", "type"]),
        "status": ("text", True, ["الحالة", "status"]),
        "party": ("code", True, ["كود الطرف", "كود العميل/المورد", "كود العميل", "كود المورد", "party code", "party"]),
        "date": ("date", False, ["التاريخ", "تاريخ الفاتورة", "date"]),
        "amount": ("number", True, ["الباقي", "المتبقي", "الرصيد المتبقي", "remaining", "outstanding", "amount"]),
    },
}

_STATUS = {"posted": ["مرحلة", "مرحل", "مرحله", "معتمدة", "معتمد", "posted"],
           "draft": ["مسودة", "مسوده", "غير مرحلة", "غير مرحل", "draft"],
           "cancelled": ["ملغاة", "ملغاه", "ملغي", "ملغى", "cancelled", "canceled"]}
_TYPES = {"sale": ["بيع", "فاتورة بيع", "مبيعات"], "sale_return": ["مرتجع بيع", "مرتجع مبيعات", "مردود مبيعات"],
          "purchase": ["شراء", "فاتورة شراء", "مشتريات"], "purchase_return": ["مرتجع شراء", "مرتجع مشتريات", "مردود مشتريات"]}
_SEASON_RE = re.compile(r"^(صيفي|شتوي|Summer|Winter) (20\d\d)$")
_SEASON_TYPE = {"صيفي": "Summer", "شتوي": "Winter", "Summer": "Summer", "Winter": "Winter"}
_MOBILE_RE = re.compile(r"^[0-9+\-\s()]{6,20}$")
_BARCODE_RE = re.compile(r"^[A-Za-z0-9._/\-]{1,40}$")


# ------------------------------------------------------------------ small helpers
def parse_filename(name):
    """('items', 'BR1') from 'items__BR1.csv'. ValueError for anything that is not the documented layout (no paths, branch in capitals/digits)."""
    m = _FILE_RE.match(name or "")
    if not m:
        raise ValueError(f"file name {name!r} is not <kind>__<BRANCH>.csv|.xlsx with kind one of {', '.join(KINDS)}")
    return m.group(1), m.group(2)


def party_name(kind, source, code):
    """The ERPNext name of a Sahl party: per branch and per Sahl code, so two branches' parties are never merged by guess."""
    return f"SAHL-{source}-{'C' if kind == 'customers' else 'S'}-{code}"


def marker(batch, what, key):
    """The text written on every opening entry / stock entry, used to find it again (a second run creates nothing)."""
    return f"MIG1 {batch} {what} {key}"


def season_of(text, season_map=None):
    """(PARIS season name, None) from an exact form or the owner's map; (None, 'SEASON_UNKNOWN') for anything else; (None, None) when empty."""
    t = (text or "").strip()
    if not t:
        return None, None
    if season_map and t in season_map:
        return season_map[t], None
    m = _SEASON_RE.match(t)
    if m:
        return f"{_SEASON_TYPE[m.group(1)]} {m.group(2)}", None
    return None, "SEASON_UNKNOWN"


def _norm_set(words):
    return {IL._norm(w) for w in words}


_STATUS_N = {k: _norm_set(v) for k, v in _STATUS.items()}
_TYPES_N = {k: _norm_set(v) for k, v in _TYPES.items()}


def _class_of(text, table):
    n = IL._norm(text)
    for k, words in table.items():
        if n in words:
            return k
    return None


def _p(code, field, message):
    return {"code": code, "field": field, "message": message}


def _round(x):
    return round(float(x or 0), 4)


# ------------------------------------------------------------------ reading one file
def map_headers(kind, headers):
    """({field: header}, [ignored headers]): a field's own name or one of its aliases (case, spaces, diacritics ignored); a heading is used once."""
    by_norm = {}
    for h in headers:
        if h:
            by_norm.setdefault(IL._norm(h), h)
    used, out = set(), {}
    for field, (_t, _r, aliases) in FIELDS[kind].items():
        for cand in [field] + aliases:
            h = by_norm.get(IL._norm(cand))
            if h and h not in used:
                out[field] = h
                used.add(h)
                break
    return out, [h for h in headers if h and h not in used]


def xlsx_numeric_rows(data, col):
    """Row numbers whose cell in column `col` (0-based) is stored as a NUMBER in the .xlsx: Excel may already have dropped a code's leading zeros there."""
    import io
    import zipfile

    out = set()
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return out
    with z:
        root = IL._xml_part(z, "xl/worksheets/sheet1.xml")
        if root is None:
            return out
        auto = 0
        for row in root.iter():
            if IL._local(row.tag) != "row":
                continue
            auto += 1
            number = int(row.attrib["r"]) if row.attrib.get("r", "").isdigit() else auto
            nxt = 0
            for c in row:
                if IL._local(c.tag) != "c":
                    continue
                idx = IL._col_index(c.attrib.get("r"))
                idx = nxt if idx is None else idx
                nxt = idx + 1
                if idx == col and c.attrib.get("t", "n") == "n" and any(IL._local(x.tag) == "v" for x in c):
                    out.add(number)
    return out


def read_file(name, data):
    """One Sahl export file -> {kind, source, file, headers, mapping, ignored_columns, problems, records}. Each record keeps the cells as read in `raw`
    and the parsed values in `val`; `problems` hold the row apart, `warnings` are shown. Nothing here talks to a site."""
    kind, source = parse_filename(name)
    res = {"kind": kind, "source": source, "file": name, "headers": [], "mapping": {}, "ignored_columns": [], "problems": [], "records": []}
    try:
        headers, rows, numbers = IL.read_table_numbered(data, name)
    except IL.ImportFileError as e:
        res["problems"].append(_p("FILE_UNREADABLE", "", str(e)))
        return res
    mapping, ignored = map_headers(kind, headers)
    res.update(headers=headers, mapping=mapping, ignored_columns=ignored)
    missing = [f for f, (_t, req, _a) in FIELDS[kind].items() if req and f not in mapping]
    if missing:
        res["problems"].append(_p("REQUIRED_COLUMN_MISSING", ",".join(missing), "the file has no column for: " + ", ".join(missing)))
        return res
    if kind in ("customers", "suppliers") and "balance" not in mapping and not ({"debit", "credit"} & set(mapping)):
        res["problems"].append(_p("BALANCE_COLUMN_MISSING", "balance", "the file has no balance column and no debit / credit columns"))
        return res
    numeric_codes = set()
    if name.endswith(".xlsx"):
        key = "number" if kind == "open_invoices" else "code"
        numeric_codes = xlsx_numeric_rows(data, headers.index(mapping[key]))
    pos = {h: i for i, h in enumerate(headers)}
    for k, r in enumerate(rows):
        rn = numbers[k]
        rec = {"row": rn, "source": source, "file": name, "kind": kind, "raw": {}, "val": {}, "problems": [], "warnings": []}
        for field, header in mapping.items():
            rec["raw"][field] = r[pos[header]] if pos[header] < len(r) else ""
        for field, (ftype, req, _a) in FIELDS[kind].items():
            raw = rec["raw"].get(field, "")
            if raw == "":
                if req:
                    rec["problems"].append(_p("MISSING_REQUIRED", field, f"{field} is empty"))
                continue
            if ftype == "number":
                try:
                    rec["val"][field] = IL.parse_number(raw)
                except ValueError:
                    rec["problems"].append(_p("BAD_NUMBER", field, f"{field}: {raw!r} is not a number"))
            elif ftype == "date":
                try:
                    rec["val"][field] = IL.parse_date(raw)
                except ValueError:
                    rec["problems"].append(_p("BAD_DATE", field, f"{field}: {raw!r} is not a date"))
            else:
                if raw[0] in "=+@\t\r":
                    rec["problems"].append(_p("FORMULA_TEXT", field, f"{field} starts like a spreadsheet formula"))
                elif len(raw) > MAX_TEXT and field != "barcode":
                    rec["problems"].append(_p("TEXT_TOO_LONG", field, f"{field} is longer than {MAX_TEXT} characters"))
                else:
                    rec["val"][field] = raw
        if rn in numeric_codes:
            rec["warnings"].append(_p("CODE_IS_NUMBER_IN_EXCEL", "code", "this code is a number in the Excel file: leading zeros may already be lost; export as CSV or as text"))
        if kind in ("customers", "suppliers") and not any(p["field"] in ("balance", "debit", "credit") for p in rec["problems"]):
            v = rec["val"]
            if "balance" in v:
                rec["val"]["balance"] = v["balance"]
            elif "debit" in v or "credit" in v:
                d, c = v.get("debit") or 0.0, v.get("credit") or 0.0
                rec["val"]["balance"] = (d - c) if kind == "customers" else (c - d)
        res["records"].append(rec)
    return res


# ------------------------------------------------------------------ the plan
class _Plan:
    def __init__(self):
        self.held, self.warnings = [], []

    def hold(self, rec, code, field, message):
        rec["problems"].append(_p(code, field, message))

    def warn(self, rec, code, field, message):
        rec["warnings"].append(_p(code, field, message))


def _dupes(records, key):
    seen = {}
    for r in records:
        k = key(r)
        if k is not None:
            seen.setdefault(k, []).append(r)
    return {k: v for k, v in seen.items() if len(v) > 1}


def _held_entry(rec):
    return {"kind": rec["kind"], "source": rec["source"], "file": rec["file"], "row": rec["row"], "raw": rec["raw"], "problems": list(rec["problems"])}


def _item_signature(rec):
    return tuple(sorted((k, v) for k, v in rec["raw"].items()))


def _plan_items(item_recs, config, P):
    uom_map, default_uom = config.get("uom_map") or {}, config.get("default_uom") or "Nos"
    known_uoms = set(config.get("known_uoms") or ())
    site_seasons = set(config["site_seasons"]) if config.get("site_seasons") is not None else None
    site_barcodes = config.get("site_barcodes") or {}
    by_file = {}
    for r in item_recs:
        by_file.setdefault(r["file"], []).append(r)
    for recs in by_file.values():
        for code, dup in _dupes(recs, lambda r: r["raw"].get("code") or None).items():
            for r in dup:
                P.hold(r, "DUPLICATE_CODE_IN_FILE", "code", f"code {code} appears {len(dup)} times in this file")
    for r in item_recs:
        if any((r["val"].get(f) or 0) < 0 for f in ("retail_price", "wholesale_price", "cost_price")):
            P.hold(r, "NEGATIVE_PRICE", "price", "a price is negative")
        raw_uom = r["raw"].get("uom", "")
        if raw_uom in uom_map:
            r["val"]["uom_erp"] = uom_map[raw_uom]
        elif raw_uom == "":
            r["val"]["uom_erp"] = default_uom
        elif raw_uom in known_uoms:
            r["val"]["uom_erp"] = raw_uom
        else:
            P.hold(r, "UOM_UNKNOWN", "uom", f"unit {raw_uom!r} is not in the unit map and not a unit of the site")
        season, scode = season_of(r["raw"].get("season"), config.get("season_map"))
        if scode:
            P.warn(r, scode, "season", f"season {r['raw'].get('season')!r} is not 'صيفي/شتوي YYYY': loaded without a season, add it to the season map")
        elif season and site_seasons is not None and season not in site_seasons:
            P.warn(r, "SEASON_NOT_IN_PARIS", "season", f"season {season} does not exist in PARIS yet: loaded without a season")
            season = None
        r["val"]["season_erp"] = season
        bcs = IL.split_barcodes(r["raw"].get("barcode"))
        for b in bcs:
            if not _BARCODE_RE.match(b):
                P.hold(r, "BAD_BARCODE", "barcode", f"barcode {b[:20]!r} has characters that are not allowed")
            elif site_barcodes.get(b) not in (None, r["raw"].get("code")):
                P.hold(r, "BARCODE_EXISTS_ON_SITE", "barcode", f"barcode {b} already belongs to item {site_barcodes[b]} on the site")
        r["val"]["barcodes"] = bcs
    # one code in several branches: identical rows are one item, different rows are held (never chosen)
    by_code = {}
    for r in item_recs:
        by_code.setdefault(r["raw"].get("code"), []).append(r)
    for code, recs in by_code.items():
        if not code:
            continue
        if any(r["problems"] for r in recs) and len(recs) > 1:
            for r in recs:
                if not r["problems"]:
                    P.hold(r, "CODE_HELD_IN_OTHER_ROW", "code", f"another row of code {code} is held apart")
        elif len({r["source"] for r in recs}) > 1 and len({_item_signature(r) for r in recs}) > 1:
            for r in recs:
                P.hold(r, "CODE_CONFLICT_BETWEEN_BRANCHES", "code", f"code {code} has different data in branches {', '.join(sorted({x['source'] for x in recs}))}")
    # one item per code (the first row of the identical ones carries the others' branches)
    items = {}
    for r in item_recs:
        if r["problems"]:
            continue
        code = r["raw"]["code"]
        if code in items:
            items[code]["sources"].append(r["source"])
            items[code]["rows"].append([r["source"], r["row"]])
            continue
        v = r["val"]
        items[code] = {"item_code": code, "item_name": r["raw"]["name"], "variant_of": r["raw"].get("model") or None, "size": r["raw"].get("size") or None,
                       "color": r["raw"].get("color") or None, "season": v.get("season_erp"), "season_raw": r["raw"].get("season", ""),
                       "group": r["raw"].get("group") or None, "uom": v["uom_erp"], "barcodes": v["barcodes"], "retail_price": v.get("retail_price"),
                       "wholesale_price": v.get("wholesale_price"), "cost_price": v.get("cost_price"), "sources": [r["source"]], "rows": [[r["source"], r["row"]]],
                       "_rec": [r]}
    for it in items.values():
        it["_rec"] = [x for x in item_recs if x["raw"].get("code") == it["item_code"] and not x["problems"]]
    # barcodes shared by two different codes
    bc_owner = {}
    for it in items.values():
        for b in it["barcodes"]:
            bc_owner.setdefault(b, set()).add(it["item_code"])
    for b, owners in bc_owner.items():
        if len(owners) > 1:
            for c in owners:
                for r in items[c]["_rec"]:
                    P.hold(r, "BARCODE_DUPLICATE", "barcode", f"barcode {b} is on {len(owners)} different codes")
    all_codes = {r["raw"].get("code") for r in item_recs if r["raw"].get("code")}
    # variants: only from an explicit model code
    for it in list(items.values()):
        if it["variant_of"]:
            if it["variant_of"] in all_codes:
                for r in it["_rec"]:
                    P.hold(r, "MODEL_CODE_IS_AN_ITEM", "model", f"model code {it['variant_of']} is also an item code")
            elif not (it["size"] or it["color"]):
                for r in it["_rec"]:
                    P.hold(r, "VARIANT_NEEDS_SIZE_OR_COLOUR", "model", "a row with a model code needs a size or a colour")
    models = {}
    for it in items.values():
        if it["variant_of"] and not any(r["problems"] for r in it["_rec"]):
            models.setdefault(it["variant_of"], []).append(it)
    for model, vs in models.items():
        if len({(bool(v["size"]), bool(v["color"])) for v in vs}) > 1:
            for v in vs:
                for r in v["_rec"]:
                    P.hold(r, "MIXED_ATTRIBUTES", "model", f"the variants of model {model} do not all have the same attributes (size / colour)")
            continue
        for _k, dup in _dupes(vs, lambda v: (v["size"], v["color"])).items():
            for v in dup:
                for r in v["_rec"]:
                    P.hold(r, "DUPLICATE_VARIANT", "model", f"two items of model {model} have the same size and colour")
    loadable = {c: it for c, it in items.items() if not any(r["problems"] for r in it["_rec"])}
    templates, variants, simple, values = [], [], [], {"Size": [], "Color": []}
    model_of = {}
    for it in loadable.values():
        if it["variant_of"]:
            model_of.setdefault(it["variant_of"], []).append(it)
    for model in sorted(model_of):
        vs = sorted(model_of[model], key=lambda v: v["item_code"])
        attrs = [a for a, f in (("Size", "size"), ("Color", "color")) if vs[0][f]]
        same = lambda f: vs[0][f] if len({v[f] for v in vs}) == 1 else None  # noqa: E731
        templates.append({"item_code": model, "item_name": model, "attributes": attrs, "season": same("season"), "group": same("group"), "uom": same("uom") or default_uom,
                          "variants": [v["item_code"] for v in vs]})
        for v in vs:
            variants.append(v)
            for a, f in (("Size", "size"), ("Color", "color")):
                if v[f] and v[f] not in values[a]:
                    values[a].append(v[f])
    for it in loadable.values():
        if not it["variant_of"]:
            simple.append(it)
    clean = lambda it: {k: v for k, v in it.items() if k != "_rec"}  # noqa: E731
    variants = sorted((clean(v) for v in variants), key=lambda v: v["item_code"])
    simple = sorted((clean(s) for s in simple), key=lambda s: s["item_code"])
    prices = []
    for it in variants + simple:
        for kind, f in (("retail", "retail_price"), ("wholesale", "wholesale_price")):
            if it.get(f) is not None:
                prices.append({"item_code": it["item_code"], "list": kind, "rate": it[f]})
    return {"templates": templates, "variants": variants, "simple": simple, "attribute_values": {a: v for a, v in values.items() if v}, "prices": prices}, \
        {c for c in all_codes if c not in loadable}, set(loadable), {t["item_code"] for t in templates}, {c: it for c, it in loadable.items()}


def _plan_parties(kind, recs, P):
    by_file = {}
    for r in recs:
        by_file.setdefault(r["file"], []).append(r)
    for frecs in by_file.values():
        for code, dup in _dupes(frecs, lambda r: r["raw"].get("code") or None).items():
            for r in dup:
                P.hold(r, "DUPLICATE_CODE_IN_FILE", "code", f"code {code} appears {len(dup)} times in this file")
    for r in recs:
        if (r["val"].get("credit_limit") or 0) < 0:
            P.hold(r, "NEGATIVE_CREDIT_LIMIT", "credit_limit", "credit limit is negative")
        mob = r["raw"].get("mobile", "")
        if mob and not _MOBILE_RE.match(mob):
            P.warn(r, "BAD_MOBILE", "mobile", f"mobile {mob!r} does not look like a phone number: kept in this report only, no contact made")
        if r["raw"].get("code") and "balance" not in r["val"] and not r["problems"]:
            P.warn(r, "NO_BALANCE", "balance", "no balance given: the party is loaded without an opening balance")
    names = {}
    for r in recs:
        if r["raw"].get("name"):
            names.setdefault(r["raw"]["name"], set()).add(r["source"])
    for r in recs:
        if len(names.get(r["raw"].get("name"), ())) > 1:
            P.warn(r, "SAME_NAME_OTHER_BRANCH", "name", "the same name is in another branch's Sahl: kept as two parties (not merged by guess)")
    out = []
    for r in recs:
        if r["problems"]:
            continue
        mob = r["raw"].get("mobile", "")
        out.append({"party": party_name(kind, r["source"], r["raw"]["code"]), "kind": kind, "source": r["source"], "code": r["raw"]["code"], "name": r["raw"]["name"],
                    "mobile": mob if mob and _MOBILE_RE.match(mob) else None, "balance": r["val"].get("balance"), "credit_limit": r["val"].get("credit_limit"),
                    "row": r["row"]})
    return sorted(out, key=lambda x: x["party"])


def _plan_stock(recs, item_info, held_codes, template_codes, P):
    for code, dup in _dupes(recs, lambda r: r["raw"].get("code") or None).items():
        for r in dup:
            P.hold(r, "DUPLICATE_CODE_IN_FILE", "code", f"code {code} appears {len(dup)} times in this stock file")
    rows, negative, zero = [], [], []
    for r in recs:
        code, qty = r["raw"].get("code"), r["val"].get("qty")
        if not r["problems"]:
            if qty is not None and qty != int(qty):
                P.hold(r, "FRACTIONAL_QTY", "qty", "quantity is not whole pieces")
            elif code in template_codes:
                P.hold(r, "MODEL_HAS_NO_STOCK", "code", "this is a model code; stock belongs to its sizes / colours")
            elif code in held_codes:
                P.hold(r, "ITEM_HELD_APART", "code", "the item of this row is held apart in the items file")
            elif code not in item_info:
                P.hold(r, "UNKNOWN_ITEM", "code", "this code is not in any items file")
        if r["problems"]:
            continue
        if qty < 0:
            negative.append({"kind": "stock", "source": r["source"], "file": r["file"], "row": r["row"], "raw": r["raw"], "val": {"qty": qty, "cost": r["val"].get("cost")}})
            continue
        if qty == 0:
            zero.append({"source": r["source"], "row": r["row"], "raw": r["raw"]})
            continue
        cost = r["val"].get("cost")
        if cost is None:
            cost = item_info[code].get("cost_price")
            if cost is not None:
                P.warn(r, "COST_FROM_ITEMS_FILE", "cost", "no cost in the stock file: the items file's cost price is used")
        if cost is None:
            cost = 0.0
            P.warn(r, "NO_COST", "cost", "Sahl gave no cost: loaded at zero cost")
        if cost < 0:
            P.hold(r, "NEGATIVE_COST", "cost", "cost is negative")
            continue
        val = r["val"].get("value")
        if val is not None and abs(qty * cost - val) > TOL:
            P.warn(r, "VALUE_MISMATCH", "value", f"Sahl's value {r['raw'].get('value')} is not qty x cost ({_round(qty * cost)}): loaded at qty x cost, both shown")
        rows.append({"item_code": code, "qty": float(qty), "rate": float(cost), "row": r["row"], "sahl_value": val})
    return rows, negative, zero


def _plan_open_invoices(recs, P):
    out = {"posted": [], "drafts": [], "cancelled": [], "posted_by_party": {}}
    for code, dup in _dupes(recs, lambda r: (r["raw"].get("type"), r["raw"].get("number")) if r["raw"].get("number") else None).items():
        for r in dup:
            P.hold(r, "DUPLICATE_CODE_IN_FILE", "number", f"invoice {code[1]} appears {len(dup)} times")
    for r in recs:
        st = _class_of(r["raw"].get("status", ""), _STATUS_N)
        ty = _class_of(r["raw"].get("type", ""), _TYPES_N)
        if st is None:
            P.hold(r, "STATUS_UNKNOWN", "status", f"status {r['raw'].get('status')!r} is not posted / draft / cancelled: not guessed")
        if ty is None:
            P.hold(r, "TYPE_UNKNOWN", "type", f"type {r['raw'].get('type')!r} is not sale / purchase / return: not guessed")
        if r["problems"]:
            continue
        entry = {"source": r["source"], "row": r["row"], "raw": r["raw"], "type": ty, "status": st}
        if st == "draft":
            out["drafts"].append(entry)
            continue
        if st == "cancelled":
            out["cancelled"].append(entry)
            continue
        amt = r["val"]["amount"]
        effect = -abs(amt) if ty.endswith("_return") else amt
        party = party_name("customers" if ty.startswith("sale") else "suppliers", r["source"], r["raw"]["party"])
        entry.update(party=party, effect=effect)
        out["posted"].append(entry)
        out["posted_by_party"][party] = _round(out["posted_by_party"].get(party, 0) + effect)
    return out


def build_plan(results, config):
    """What a run would do, from the read files: {items, customers, suppliers, stock {branch: rows}, negative_stock, zero_stock, open_invoices,
    held, warnings, file_problems, expected}. Pure and deterministic; never changes `results`' raw cells."""
    results = copy.deepcopy(results)          # the caller's records (and their raw cells) are never touched
    P = _Plan()
    by_kind = {k: [] for k in KINDS}
    file_problems = []
    sources_cfg = config.get("sources") or {}
    for res in results:
        for p in res["problems"]:
            file_problems.append(dict(p, file=res["file"], kind=res["kind"], source=res["source"]))
        if res["kind"] == "stock" and res["source"] not in sources_cfg and res["records"]:
            file_problems.append({"code": "SOURCE_NOT_CONFIGURED", "field": "", "message": f"branch {res['source']} has no warehouse in the configuration",
                                  "file": res["file"], "kind": "stock", "source": res["source"]})
            for r in res["records"]:
                P.hold(r, "SOURCE_NOT_CONFIGURED", "", f"branch {res['source']} has no warehouse in the configuration")
        by_kind[res["kind"]].extend(res["records"])
    items, held_codes, loadable_codes, template_codes, item_info = _plan_items(by_kind["items"], config, P)
    customers = _plan_parties("customers", by_kind["customers"], P)
    suppliers = _plan_parties("suppliers", by_kind["suppliers"], P)
    stock, negative, zero = {}, [], []
    stock_recs = {}
    for r in by_kind["stock"]:
        stock_recs.setdefault(r["source"], []).append(r)
    for src in sorted(stock_recs):
        rows, neg, z = _plan_stock(stock_recs[src], item_info, held_codes, template_codes, P)
        if src in sources_cfg:
            stock[src] = rows
        negative.extend(neg)
        zero.extend(z)
    oi = _plan_open_invoices(by_kind["open_invoices"], P)
    # expected totals
    exp_stock, sahl_total = {}, {}
    for src, rows in stock.items():
        its = {}
        for r in rows:
            q, v = its.get(r["item_code"], (0.0, 0.0))
            its[r["item_code"]] = (q + r["qty"], _round(v + r["qty"] * r["rate"]))
        exp_stock[src] = {"pieces": sum(q for q, _v in its.values()), "value": _round(sum(v for _q, v in its.values())), "items": its}
    for src, recs in stock_recs.items():
        qs = [r["val"]["qty"] for r in recs if "qty" in r["val"]]
        vals = [r["val"]["qty"] * r["val"]["cost"] for r in recs if "qty" in r["val"] and "cost" in r["val"]]
        sahl_total[src] = {"pieces": sum(qs), "value_qty_x_cost": _round(sum(vals)), "rows": len(recs),
                           "negative_pieces": sum(q for q in qs if q < 0), "rows_without_qty": sum(1 for r in recs if "qty" not in r["val"])}
    receivables = {c["party"]: _round(c["balance"] or 0) for c in customers}
    payables = {s["party"]: _round(s["balance"] or 0) for s in suppliers}
    # open invoices cross-check against the balance files of the same branches
    cross = []
    oi_sources = {r["source"] for r in by_kind["open_invoices"]}
    for area, parties, prefix in (("receivables", receivables, "customers"), ("payables", payables, "suppliers")):
        letter = "C" if prefix == "customers" else "S"
        keys = {p for p in parties if p.split("-", 3)[1] in oi_sources} | {p for p in oi["posted_by_party"] if p.split("-", 3)[2] == letter}
        for p in sorted(keys):
            bal, inv = parties.get(p), oi["posted_by_party"].get(p, 0.0)
            if bal is None or abs((bal or 0) - inv) > TOL:
                cross.append({"area": area, "key": p, "balance_file": bal, "open_invoices": inv, "diff": _round((bal or 0) - inv)})
    oi["cross_check"] = cross
    held, warnings = [], []
    for k in KINDS:
        for r in by_kind[k]:
            if r["problems"]:
                held.append(_held_entry(r))
            for w in r["warnings"]:
                warnings.append(dict(w, kind=k, source=r["source"], file=r["file"], row=r["row"], raw=r["raw"]))
    return {"items": items, "customers": customers, "suppliers": suppliers, "stock": stock, "negative_stock": negative, "zero_stock": zero,
            "open_invoices": oi, "held": held, "warnings": warnings, "file_problems": file_problems,
            "ignored_columns": {res["file"]: res["ignored_columns"] for res in results if res["ignored_columns"]},
            "expected": {"stock": exp_stock, "stock_sahl_total": sahl_total, "receivables": receivables, "payables": payables},
            "counts": {"rows": sum(len(v) for v in by_kind.values()), "held": len(held), "warnings": len(warnings),
                       "items": len(items["simple"]) + len(items["variants"]), "templates": len(items["templates"]),
                       "customers": len(customers), "suppliers": len(suppliers), "stock_rows": sum(len(v) for v in stock.values()),
                       "negative_stock_rows": len(negative)}}


# ------------------------------------------------------------------ reconciliation (after the run, from independent reads of the site)
def reconcile(plan, actual):
    """Compare what Sahl gave (the plan) with what the site holds (`actual`, read from the ledgers, not from what the run created):
    actual = {"stock": {branch: {item: (qty, value)}}, "receivables": {party: balance}, "payables": {party: balance}}.
    Every difference is a row; rows explained by a held / negative / draft record are listed apart from the unexplained ones."""
    unexplained, explained, totals = [], [], []
    for src in sorted(set(plan["expected"]["stock"]) | set(actual.get("stock", {}))):
        exp = plan["expected"]["stock"].get(src, {"items": {}, "pieces": 0, "value": 0})["items"]
        act = actual.get("stock", {}).get(src, {})
        pa = va = 0.0
        for code in sorted(set(exp) | set(act)):
            eq, ev = exp.get(code, (0.0, 0.0))
            aq, av = act.get(code, (0.0, 0.0))
            pa += aq
            va += av
            if abs(eq - aq) > TOL:
                unexplained.append({"area": "stock_pieces", "key": f"{src}/{code}", "sahl": eq, "paris": aq, "diff": _round(aq - eq)})
            if abs(ev - av) > 0.01:
                unexplained.append({"area": "stock_value", "key": f"{src}/{code}", "sahl": _round(ev), "paris": _round(av), "diff": _round(av - ev)})
        st = plan["expected"]["stock_sahl_total"].get(src, {})
        e = plan["expected"]["stock"].get(src, {"pieces": 0, "value": 0})
        totals.append({"area": "stock_pieces", "key": src, "sahl_loaded": e["pieces"], "paris": _round(pa), "sahl_file_total": st.get("pieces"),
                       "negative": st.get("negative_pieces")})
        totals.append({"area": "stock_value", "key": src, "sahl_loaded": e["value"], "paris": _round(va), "sahl_file_total": st.get("value_qty_x_cost")})
    for area in ("receivables", "payables"):
        exp, act = plan["expected"][area], actual.get(area, {})
        for p in sorted(set(exp) | set(act)):
            e, a = exp.get(p, 0.0), act.get(p, 0.0)
            if abs(e - a) > 0.01:
                unexplained.append({"area": area, "key": p, "sahl": e, "paris": a, "diff": _round(a - e)})
        totals.append({"area": area, "key": "all", "sahl_loaded": _round(sum(exp.values())), "paris": _round(sum(act.values()))})
    for n in plan["negative_stock"]:
        explained.append({"area": "stock_pieces", "key": f"{n['source']}/{n['raw'].get('code')}", "sahl": n["val"]["qty"], "paris": 0.0, "reason": "NEGATIVE_STOCK",
                          "row": n["row"]})
    for h in plan["held"]:
        reason = h["problems"][0]["code"] if h["problems"] else "HELD"
        area = {"stock": "stock_pieces", "customers": "receivables", "suppliers": "payables"}.get(h["kind"], h["kind"])
        explained.append({"area": area, "key": f"{h['source']}/{h['raw'].get('code') or h['raw'].get('number')}", "sahl": h["raw"].get("qty") or h["raw"].get("balance")
                          or h["raw"].get("amount"), "paris": None, "reason": reason, "row": h["row"], "file": h["file"]})
    return {"unexplained": len(unexplained), "unexplained_rows": unexplained, "explained": explained, "totals": totals}


# ------------------------------------------------------------------ the report
def _cell(v):
    s = "" if v is None else str(v)
    return s.replace("|", "\\|").replace("\n", " ")[:160]


def _table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for r in rows:
        out.append("| " + " | ".join(_cell(x) for x in r) + " |")
    return out


def render_markdown(report):
    """The difference report in Arabic for the owner (and the accountant), with every difference and every row held apart."""
    plan, rec = report["plan"], report["reconcile"]
    mode = {"dry_run": "تجربة على نسخة (لم يُحفظ شيء)", "commit": "تحميل فعلي على النسخة", "reconcile": "مطابقة فقط"}.get(report.get("mode"), report.get("mode"))
    L = [f"# تقرير نقل البيانات من سهل — {mode}", "", f"- الدفعة: {report.get('batch', '')}", f"- تاريخ القطع: {report.get('cutover_date', '')}",
         f"- بصمة الملفات: {report.get('files_hash', '')[:16]}", f"- الصفوف المقروءة: {plan['counts']['rows']} — المتروكة جانبا: {plan['counts']['held']} — التحذيرات: {plan['counts']['warnings']}",
         f"- فروق غير مفسرة: **{rec['unexplained']}**", ""]
    L += ["## الخطوات", ""] + _table(["الخطوة", "الحالة", "ملاحظة"], [[s["step"], s["status"], s.get("error", "")] for s in report.get("steps", [])]) + [""]
    L += ["## ما تم إنشاؤه (أو كان سيُنشأ)", ""] + _table(["النوع", "العدد"], sorted(report.get("created", {}).items())) + [""]
    if report.get("existing"):
        L += [f"موجود من قبل ومطابق: {report['existing'].get('same', 0)} — موجود ومختلف (لم يُغير): {report['existing'].get('different', 0)}", ""]
        if report["existing"].get("different_rows"):
            L += _table(["النوع", "الاسم", "الفرق"], [[d["doctype"], d["name"], d["what"]] for d in report["existing"]["different_rows"]]) + [""]
    L += ["## الإجماليات (سهل مقابل باريس)", ""] + _table(["البند", "الفرع/الكل", "سهل (المحمّل)", "باريس", "إجمالي ملف سهل", "السالب"],
                                                          [[t["area"], t["key"], t.get("sahl_loaded"), t.get("paris"), t.get("sahl_file_total", ""), t.get("negative", "")]
                                                           for t in rec["totals"]]) + [""]
    L += ["## فروق غير مفسرة (لازم تتراجع)", ""]
    L += _table(["البند", "المفتاح", "سهل", "باريس", "الفرق"], [[d["area"], d["key"], d["sahl"], d["paris"], d["diff"]] for d in rec["unexplained_rows"]]) if rec["unexplained_rows"] else ["لا يوجد."]
    L += ["", "## فروق مفسرة (صفوف متروكة جانبا أو مخزون سالب)", ""]
    L += _table(["البند", "المفتاح", "قيمة سهل", "السبب", "الصف", "الملف"], [[d["area"], d["key"], d["sahl"], d["reason"], d["row"], d.get("file", "")] for d in rec["explained"]])
    L += ["", "## الصفوف المتروكة جانبا (لم تُحمّل) وأسبابها", ""]
    L += _table(["الملف", "الصف", "الكود", "الأسباب", "البيانات كما هي في سهل"],
                [[h["file"], h["row"], h["raw"].get("code") or h["raw"].get("number"), "; ".join(f"{p['code']}: {p['message']}" for p in h["problems"]),
                  json.dumps(h["raw"], ensure_ascii=False)] for h in plan["held"]])
    L += ["", "## المخزون السالب (محفوظ كما هو، لم يُحمّل)", ""]
    L += _table(["الفرع", "الصف", "الكود", "الكمية", "التكلفة"], [[n["source"], n["row"], n["raw"].get("code"), n["val"]["qty"], n["val"].get("cost")] for n in plan["negative_stock"]])
    L += ["", "## أصناف رصيدها صفر في ملف المخزون", ""] + _table(["الفرع", "الصف", "الكود"], [[z["source"], z["row"], z["raw"].get("code")] for z in plan["zero_stock"]])
    oi = plan["open_invoices"]
    L += ["", "## الفواتير المسودة والملغاة (مفصولة، لم تُحسب)", ""]
    L += _table(["الحالة", "الفرع", "رقم الفاتورة", "النوع", "الطرف", "المبلغ"],
                [["مسودة", d["source"], d["raw"].get("number"), d["raw"].get("type"), d["raw"].get("party"), d["raw"].get("amount")] for d in oi["drafts"]]
                + [["ملغاة", d["source"], d["raw"].get("number"), d["raw"].get("type"), d["raw"].get("party"), d["raw"].get("amount")] for d in oi["cancelled"]])
    L += ["", "## مقارنة الفواتير المفتوحة مع ملف الأرصدة (للمراجعة فقط)", ""]
    L += _table(["البند", "الطرف", "رصيد الملف", "مجموع الفواتير المفتوحة", "الفرق"],
                [[c["area"], c["key"], c["balance_file"], c["open_invoices"], c["diff"]] for c in oi["cross_check"]]) if oi["cross_check"] else ["لا فروق."]
    L += ["", "## تحذيرات (حُمّلت مع ملاحظة)", ""]
    L += _table(["الملف", "الصف", "الكود", "التحذير", "الشرح"], [[w["file"], w["row"], w["raw"].get("code") or w["raw"].get("number"), w["code"], w["message"]] for w in plan["warnings"]])
    if plan["file_problems"]:
        L += ["", "## مشاكل في الملفات نفسها", ""] + _table(["الملف", "المشكلة", "الشرح"], [[p["file"], p["code"], p["message"]] for p in plan["file_problems"]])
    if plan.get("ignored_columns"):
        L += ["", "## أعمدة لم تُستخدم", ""] + _table(["الملف", "الأعمدة"], [[f, "، ".join(c)] for f, c in plan["ignored_columns"].items()])
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ safety
def files_hash(files, config):
    """One fingerprint of exactly these files (names and bytes) and this configuration; a commit needs a clean dry run of the same fingerprint."""
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode() + b"\0" + hashlib.sha256(bytes(files[name])).digest())
    h.update(json.dumps(config, sort_keys=True, ensure_ascii=False, default=str).encode())
    return h.hexdigest()


def may_commit(user, setup_mode, approved_by, dry_run_ok):
    """(True, None) or (False, code). Only Administrator in a bench console, only in the setup load mode (D-032 (5): before go-live), only with an
    approval text (for real data: Michael's written approval), only after a clean dry run of exactly these files and configuration."""
    if user != "Administrator":
        return False, "NOT_ADMINISTRATOR"
    if not setup_mode:
        return False, "NOT_SETUP_MODE"
    if not (approved_by or "").strip():
        return False, "NO_APPROVAL"
    if not dry_run_ok:
        return False, "NO_DRY_RUN"
    return True, None


def check_config(config):
    out = []
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,60}", str(config.get("batch") or "")):
        out.append("BATCH_MISSING")
    try:
        datetime.date.fromisoformat(str(config.get("cutover_date") or ""))
    except ValueError:
        out.append("CUTOVER_DATE_BAD")
    if not config.get("sources"):
        out.append("SOURCES_MISSING")
    pl = config.get("price_lists") or {}
    if not pl.get("retail") or not pl.get("wholesale"):
        out.append("PRICE_LISTS_MISSING")
    return out
