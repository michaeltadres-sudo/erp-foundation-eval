"""F6 / G11 / D-080: the pure part of the data import (Sahl or any other program). No Frappe and no third-party package, so it is tested by plain pytest
(tests/paris/test_f6_import.py) and also reads .xlsx natively (zip + XML from the standard library) and .csv.

  read_table / read_table_numbered   file bytes -> (headers, rows): .xlsx and .csv, size / row / XML-bomb limits, no formula is ever evaluated
  TARGETS, PRESETS, auto_map, check_mapping, apply_mapping    what can be imported, the 'Sahl' template preset (NOT confirmed against a real export), the column mapping
  validate                      the validation report: duplicates, negative stock, missing barcodes, unknown branch / item, over-limit balances
  plan_items, plan_opening_lots variants / templates, and the FIFO opening lots of the FIFO study D-F10 (newest invoices first, branch split pro rata)
  may_import, can_reverse, commit_blocker, file_hash    the safety rules (owner, setup mode D-032 (5), before go-live, a clean dry run of the same file first)
paris_erp/data_import.py is the Frappe layer that uses these."""
import csv
import datetime
import hashlib
import io
import json
import math
import re
import unicodedata
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

MAX_BYTES = 20 * 1024 * 1024
MAX_XML_BYTES = 30 * 1024 * 1024
MAX_ROWS = 50000
MAX_COLS = 200
MAX_REPORT_LINES = 200
MAX_TEXT = 140


class ImportFileError(ValueError):
    """The uploaded file cannot be read (wrong type, damaged, too big, unsafe)."""


# ------------------------------------------------------------------ reading files
def _col_index(ref):
    letters = re.match(r"[A-Za-z]+", ref or "")
    if not letters:
        return None
    n = 0
    for ch in letters.group(0).upper():
        n = n * 26 + ord(ch) - 64
    return n - 1


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _xml_part(z, name):
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES:
        raise ImportFileError("the spreadsheet is too big to read safely")
    with z.open(info) as f:
        data = f.read(MAX_XML_BYTES + 1)
    if len(data) > MAX_XML_BYTES:
        raise ImportFileError("the spreadsheet is too big to read safely")
    low = data[:4096].lower()
    if b"<!doctype" in low or b"<!entity" in data.lower():
        raise ImportFileError("the spreadsheet has a DOCTYPE / entity declaration, which is not accepted")
    try:
        return ET.fromstring(data)
    except ET.ParseError as e:
        raise ImportFileError("the spreadsheet XML is damaged") from e


def _text_of(el):
    return "".join(t.text or "" for t in el.iter() if _local(t.tag) == "t")


def _number_text(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return (v or "").strip()
    if not math.isfinite(f):
        return ""
    return str(int(f)) if f == int(f) and abs(f) < 1e15 else repr(f)


def _xlsx_rows(data):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ImportFileError("this is not a valid .xlsx file") from e
    with z:
        names = set(z.namelist())
        sheet = "xl/worksheets/sheet1.xml"
        wb = _xml_part(z, "xl/workbook.xml") if "xl/workbook.xml" in names else None
        if wb is not None:
            rid = None
            for el in wb.iter():
                if _local(el.tag) == "sheet":
                    rid = next((v for k, v in el.attrib.items() if _local(k) == "id"), None)
                    break
            rels = _xml_part(z, "xl/_rels/workbook.xml.rels") if "xl/_rels/workbook.xml.rels" in names else None
            if rid and rels is not None:
                for r in rels:
                    if r.attrib.get("Id") == rid:
                        t = r.attrib.get("Target", "")
                        sheet = t.lstrip("/") if t.startswith("/") else "xl/" + t
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in _xml_part(z, "xl/sharedStrings.xml"):
                if _local(si.tag) == "si":
                    shared.append(_text_of(si))
        root = _xml_part(z, sheet)
        if root is None:
            raise ImportFileError("the first sheet of the spreadsheet could not be found")
        out = []
        auto = 0
        for row in root.iter():
            if _local(row.tag) != "row":
                continue
            auto += 1
            number = int(row.attrib["r"]) if row.attrib.get("r", "").isdigit() else auto
            cells, nxt = {}, 0
            for c in row:
                if _local(c.tag) != "c":
                    continue
                idx = _col_index(c.attrib.get("r"))
                idx = nxt if idx is None else idx
                nxt = idx + 1
                if idx >= MAX_COLS:
                    continue
                kind = c.attrib.get("t", "n")
                v = next((x for x in c if _local(x.tag) == "v"), None)
                if kind == "inlineStr":
                    val = _text_of(c)
                elif kind == "s":
                    k = int(v.text) if v is not None and (v.text or "").strip().isdigit() else -1
                    val = shared[k] if 0 <= k < len(shared) else ""
                elif kind == "e":
                    val = ""
                elif kind == "b":
                    val = "1" if v is not None and (v.text or "").strip() == "1" else "0"
                elif kind == "str":
                    val = (v.text or "") if v is not None else ""
                else:
                    val = _number_text(v.text) if v is not None else ""
                cells[idx] = val.strip()
            width = (max(cells) + 1) if cells else 0
            out.append((number, [cells.get(i, "") for i in range(width)]))
            if len(out) > MAX_ROWS + 1:
                raise ImportFileError(f"more than {MAX_ROWS} rows: split the file")
        return out


def _csv_rows(data):
    for enc in ("utf-8-sig", "cp1256"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ImportFileError("the file is not UTF-8 or Windows-1256 text")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    delim = max((",", ";", "\t"), key=lambda d: first.count(d)) if first else ","
    out = []
    try:
        for n, r in enumerate(csv.reader(io.StringIO(text), delimiter=delim), start=1):
            out.append((n, [c.strip() for c in r[:MAX_COLS]]))
            if len(out) > MAX_ROWS + 1:
                raise ImportFileError(f"more than {MAX_ROWS} rows: split the file")
    except csv.Error as e:
        raise ImportFileError("the CSV file is damaged") from e
    return out


def read_table_numbered(data, filename):
    """(headers, rows, numbers): `numbers` are the row numbers of the file (the header is the first non-blank row). Blank rows are dropped."""
    name = (filename or "").lower()
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ImportFileError("the file is empty")
    if len(data) > MAX_BYTES:
        raise ImportFileError("the file is bigger than 20 MB: split it")
    if name.endswith(".xlsx"):
        raw = _xlsx_rows(bytes(data))
    elif name.endswith(".csv"):
        raw = _csv_rows(bytes(data))
    else:
        raise ImportFileError("only .xlsx and .csv files are accepted (save an .xls file as .xlsx first)")
    raw = [(n, r) for n, r in raw if any(c for c in r)]
    if not raw:
        raise ImportFileError("the file has no rows")
    _, headers = raw[0]
    named = [h for h in headers if h]
    if len(set(named)) != len(named):
        raise ImportFileError("two columns have the same heading: rename one")
    width = len(headers)
    rows = [(r + [""] * width)[:width] for _, r in raw[1:]]
    return headers, rows, [n for n, _ in raw[1:]]


def read_table(data, filename):
    headers, rows, _ = read_table_numbered(data, filename)
    return headers, rows


def _clean_xml(s):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(s))


def write_xlsx(rows):
    """A minimal .xlsx (inline strings, numbers as numbers) for sample files and tests; Excel and read_table open it."""
    body = []
    for i, r in enumerate(rows, start=1):
        cells = []
        for j, v in enumerate(r):
            ref = ""
            n = j + 1
            while n:
                n, rem = divmod(n - 1, 26)
                ref = chr(65 + rem) + ref
            ref += str(i)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cells.append(f'<c r="{ref}"><v>{v!r}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(_clean_xml(v))}</t></is></c>')
        body.append(f'<row r="{i}">{"".join(cells)}</row>')
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        f.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        f.writestr("xl/workbook.xml", f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{ns}" xmlns:r="{rel}"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        f.writestr("xl/_rels/workbook.xml.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        f.writestr("xl/worksheets/sheet1.xml", f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{ns}"><sheetData>{"".join(body)}</sheetData></worksheet>')
    return z.getvalue()


# ------------------------------------------------------------------ values
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")


def parse_number(text):
    """A number as people write it: Arabic-Indic digits, 1,234.50 / 1.234,50 / 12,5. ValueError for anything else (never nan / inf)."""
    s = unicodedata.normalize("NFKC", str(text if text is not None else "")).translate(_AR_DIGITS).strip().replace(" ", "")
    if not s:
        return None
    if not re.fullmatch(r"[+-]?(\d[\d.,]*|[.,]\d+)([eE][+-]?\d+)?", s):
        raise ValueError(f"not a number: {text!r}")
    mant, exp = (re.split(r"[eE]", s) + [""])[:2] if re.search(r"[eE]", s) else (s, "")
    if "," in mant and "." in mant:
        dec = "," if mant.rfind(",") > mant.rfind(".") else "."
        mant = mant.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in mant:
        mant = mant.replace(",", "") if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+", mant) else mant.replace(",", ".")
    if mant.count(".") > 1:
        raise ValueError(f"not a number: {text!r}")
    try:
        v = float(mant + ("e" + exp if exp else ""))
    except ValueError as e:
        raise ValueError(f"not a number: {text!r}") from e
    if not math.isfinite(v):
        raise ValueError(f"not a number: {text!r}")
    return v


def parse_date(text):
    """ISO, day/month/year (Egypt), year/month/day or an Excel serial number -> 'YYYY-MM-DD'. ValueError otherwise."""
    s = unicodedata.normalize("NFKC", str(text or "")).translate(_AR_DIGITS).strip()
    if not s:
        return None
    try:
        if re.fullmatch(r"\d{5}(\.\d+)?", s) and 20000 <= float(s) <= 80000:
            return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(s)))).isoformat()
        m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
        if m:
            return datetime.date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
        if m:
            return datetime.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
    except ValueError as e:
        raise ValueError(f"not a date: {text!r}") from e
    raise ValueError(f"not a date: {text!r}")


# ------------------------------------------------------------------ targets, presets, mapping
TARGETS = {
    "item": {"label": "Items (with variants, barcodes, prices, season)", "required": ["item_code", "item_name"],
             "fields": {"item_code": "text", "item_name": "text", "barcode": "barcodes", "variant_of": "text", "size": "text", "color": "text", "season": "text",
                        "item_group": "text", "uom": "text", "selling_price": "number"}},
    "customer": {"label": "Customers (opening balances, credit limits)", "required": ["customer_name"],
                 "fields": {"customer_name": "text", "mobile": "phone", "opening_balance": "number", "credit_limit": "number"}},
    "supplier": {"label": "Suppliers (opening balances)", "required": ["supplier_name"],
                 "fields": {"supplier_name": "text", "mobile": "phone", "opening_balance": "number"}},
    "opening_stock": {"label": "Opening stock per branch (FIFO opening lots, D-F10)", "required": ["item_code", "branch", "qty"],
                      "fields": {"item_code": "text", "branch": "text", "qty": "number", "cost": "number"}},
    "purchase_lines": {"label": "Supplier invoice lines (to build the FIFO opening lots, D-F10)", "required": ["item_code", "qty", "rate"],
                       "fields": {"item_code": "text", "supplier": "text", "invoice_no": "text", "invoice_date": "date", "qty": "number", "rate": "number", "season": "text"}},
}

_ITEM_CODE = ["كود الصنف", "رقم الصنف", "كود", "الكود", "item code", "itemcode", "code", "sku"]
PRESETS = {
    "Sahl": {
        "name": "Sahl", "confirmed": False,
        "note": "TEMPLATE based on typical Sahl column names (Arabic and English). It has NOT been confirmed against a real Sahl export: export one file from Sahl, "
                "run it through this wizard, correct the mapping, then save it as your own preset.",
        "aliases": {
            "item": {"item_code": _ITEM_CODE, "item_name": ["اسم الصنف", "الصنف", "البيان", "اسم المنتج", "item name", "name", "description"],
                     "barcode": ["الباركود", "باركود", "barcode", "barcodes"], "selling_price": ["سعر البيع", "سعر الجمهور", "سعر البيع للجمهور", "selling price", "sale price", "price"],
                     "season": ["الموسم", "season"], "size": ["المقاس", "مقاس", "size"], "color": ["اللون", "لون", "color", "colour"],
                     "variant_of": ["كود الموديل", "الموديل", "parent code", "model code", "model", "template"], "item_group": ["المجموعة", "الفئة", "القسم", "group", "category", "item group"],
                     "uom": ["الوحدة", "unit", "uom"]},
            "customer": {"customer_name": ["اسم العميل", "العميل", "customer name", "customer", "name"], "mobile": ["الموبايل", "المحمول", "التليفون", "الهاتف", "رقم الهاتف", "mobile", "phone", "tel"],
                         "opening_balance": ["الرصيد", "الرصيد الافتتاحي", "رصيد افتتاحي", "balance", "opening balance"],
                         "credit_limit": ["حد الائتمان", "الحد الائتماني", "حد الدين", "credit limit"]},
            "supplier": {"supplier_name": ["اسم المورد", "المورد", "supplier name", "supplier", "name"], "mobile": ["الموبايل", "المحمول", "التليفون", "الهاتف", "mobile", "phone", "tel"],
                         "opening_balance": ["الرصيد", "الرصيد الافتتاحي", "رصيد افتتاحي", "balance", "opening balance"]},
            "opening_stock": {"item_code": _ITEM_CODE, "branch": ["الفرع", "المخزن", "branch", "warehouse", "store"], "qty": ["الكمية", "الرصيد", "الرصيد الحالي", "qty", "quantity", "stock"],
                              "cost": ["التكلفة", "سعر التكلفة", "سعر الشراء", "cost", "cost price"]},
            "purchase_lines": {"item_code": _ITEM_CODE, "supplier": ["المورد", "اسم المورد", "supplier"], "invoice_no": ["رقم الفاتورة", "فاتورة", "invoice no", "invoice number", "invoice"],
                               "invoice_date": ["تاريخ الفاتورة", "التاريخ", "invoice date", "date"], "qty": ["الكمية", "qty", "quantity"],
                               "rate": ["سعر الشراء", "سعر التكلفة", "السعر", "rate", "price", "cost"], "season": ["الموسم", "season"]},
        },
    },
}


def _norm(s):
    s = unicodedata.normalize("NFKC", str(s or "")).casefold()
    s = re.sub(r"[ً-ٰٟـ]", "", s)                 # diacritics and tatweel
    s = s.translate(str.maketrans("أإآى", "اايي"))
    return re.sub(r"[\s_\-.:/]+", "", s)


def auto_map(target, headers, preset=None):
    """{field: header} guessed from the headings: the field's own name or one of the preset's aliases (spaces, case, underscores ignored); a heading is used once."""
    aliases = ((preset or {}).get("aliases") or {}).get(target, {})
    by_norm = {}
    for h in headers:
        if h:
            by_norm.setdefault(_norm(h), h)
    used, out = set(), {}
    for field in TARGETS[target]["fields"]:
        for cand in [field] + list(aliases.get(field, [])):
            h = by_norm.get(_norm(cand))
            if h and h not in used:
                out[field] = h
                used.add(h)
                break
    return out


def check_mapping(target, mapping, headers):
    """[(field, code)] problems of a mapping {field: header}: UNKNOWN_FIELD, HEADER_NOT_IN_FILE, HEADER_USED_TWICE, REQUIRED_NOT_MAPPED."""
    spec, out, seen = TARGETS[target], [], set()
    for field, header in mapping.items():
        if field not in spec["fields"]:
            out.append((field, "UNKNOWN_FIELD"))
        elif header not in headers:
            out.append((field, "HEADER_NOT_IN_FILE"))
        elif header in seen:
            out.append((field, "HEADER_USED_TWICE"))
        seen.add(header)
    for field in spec["required"]:
        if field not in mapping:
            out.append((field, "REQUIRED_NOT_MAPPED"))
    return out


def _err(row, field, code, message):
    return {"row": row, "field": field, "code": code, "message": message}


def split_barcodes(text):
    return [b for b in re.split(r"[;,،\s]+", str(text or "").strip()) if b]


def apply_mapping(target, headers, rows, mapping, numbers=None):
    """(records, errors): each record is a dict of the mapped fields (empty cells left out) with `_row`; `_bad` marks a record with an error."""
    spec = TARGETS[target]
    pos = {h: i for i, h in enumerate(headers)}
    recs, errs = [], []
    for k, r in enumerate(rows):
        rn = numbers[k] if numbers else k + 2
        rec, bad = {"_row": rn}, False
        for field, header in mapping.items():
            raw = r[pos[header]].strip() if header in pos and pos[header] < len(r) else ""
            kind = spec["fields"].get(field)
            if not raw or kind is None:
                continue
            try:
                if kind == "number":
                    rec[field] = parse_number(raw)
                elif kind == "date":
                    rec[field] = parse_date(raw)
                else:
                    if len(raw) > (1000 if kind == "barcodes" else MAX_TEXT):
                        raise ValueError("too long")
                    if kind == "phone":
                        raw = "0" + raw if re.fullmatch(r"1\d{9}", raw) else raw
                        if not re.fullmatch(r"\+?\d[\d ]{5,19}", raw):
                            errs.append(_err(rn, field, "BAD_PHONE", f"{field}: not a phone number"))
                            bad = True
                            continue
                    elif raw[0] in "=+-@":
                        errs.append(_err(rn, field, "FORMULA_TEXT", f"{field}: text that starts like a spreadsheet formula is refused"))
                        bad = True
                        continue
                    rec[field] = raw
            except ValueError as e:
                code = "BAD_DATE" if kind == "date" else ("BAD_NUMBER" if kind == "number" else "BAD_TEXT")
                errs.append(_err(rn, field, code, f"{field}: {e}"))
                bad = True
        for field in spec["required"]:
            if field in mapping and field not in rec and not any(e["row"] == rn and e["field"] == field for e in errs):
                errs.append(_err(rn, field, "MISSING_REQUIRED", f"{field} is empty"))
                bad = True
        if bad:
            rec["_bad"] = True
        recs.append(rec)
    return recs, errs


# ------------------------------------------------------------------ validation report
def _key(x):
    return str(x or "").strip().casefold()


class _Report:
    def __init__(self, pre):
        self.errors, self.warnings, self.ne, self.nw = [], [], 0, 0
        for e in pre or ():
            self.error(e["row"], e["field"], e["code"], e["message"])

    def error(self, row, field, code, message):
        self.ne += 1
        if len(self.errors) < MAX_REPORT_LINES:
            self.errors.append(_err(row, field, code, message))

    def warn(self, row, field, code, message):
        self.nw += 1
        if len(self.warnings) < MAX_REPORT_LINES:
            self.warnings.append(_err(row, field, code, message))


def validate(target, records, existing=None, also_importing=None, pre_errors=None):
    """The validation report {ok, errors, warnings, counts, truncated}. `existing`: sets already on the site ({item_code, barcode, customer_name, supplier_name, branch}).
    Errors stop the commit; warnings are shown. Mapping / value errors (apply_mapping) come in as `pre_errors`."""
    ex = {k: {_key(x) for x in v} for k, v in (existing or {}).items()}
    known_items = {_key(x) for x in (also_importing or ())}
    rep = _Report(pre_errors)
    seen, seen_bc = {}, {}
    templates = {_key(r.get("variant_of")) for r in records if r.get("variant_of")} if target == "item" else set()
    for r in records:
        row = r["_row"]
        if target == "item":
            code = _key(r.get("item_code"))
            if code:
                if code in seen:
                    rep.error(row, "item_code", "DUPLICATE_IN_FILE", f"item code appears again (first at row {seen[code]})")
                else:
                    seen[code] = row
                if code in ex.get("item_code", ()):
                    rep.error(row, "item_code", "DUPLICATE_EXISTING", "an item with this code already exists")
            bcs = split_barcodes(r.get("barcode"))
            for b in bcs:
                if not re.fullmatch(r"[A-Za-z0-9._/\-]{1,40}", b):
                    rep.error(row, "barcode", "BAD_BARCODE", f"barcode {b[:20]!r} has characters that are not allowed")
                elif _key(b) in seen_bc:
                    rep.error(row, "barcode", "DUPLICATE_BARCODE", f"barcode {b} is already used at row {seen_bc[_key(b)]}")
                else:
                    seen_bc[_key(b)] = row
                    if _key(b) in ex.get("barcode", ()):
                        rep.error(row, "barcode", "BARCODE_EXISTS", f"barcode {b} already belongs to an item on the site")
            if not bcs and code not in templates:
                rep.warn(row, "barcode", "MISSING_BARCODE", "no barcode: print one before this item is sold")
            if (r.get("selling_price") or 0) < 0:
                rep.error(row, "selling_price", "NEGATIVE_PRICE", "selling price is negative")
            if r.get("variant_of"):
                if _key(r["variant_of"]) == code:
                    rep.error(row, "variant_of", "SELF_VARIANT", "an item cannot be a variant of itself")
                if not (r.get("size") or r.get("color")):
                    rep.error(row, "variant_of", "VARIANT_NEEDS_ATTRIBUTE", "a variant needs a size or a colour")
        elif target in ("customer", "supplier"):
            field = target + "_name"
            name = _key(r.get(field))
            if name:
                if name in seen:
                    rep.error(row, field, "DUPLICATE_IN_FILE", f"name appears again (first at row {seen[name]})")
                else:
                    seen[name] = row
                if name in ex.get(field, ()):
                    rep.error(row, field, "DUPLICATE_EXISTING", "this name already exists on the site")
            bal, lim = r.get("opening_balance"), r.get("credit_limit")
            if lim is not None and lim < 0:
                rep.error(row, "credit_limit", "NEGATIVE_CREDIT_LIMIT", "credit limit is negative")
            if bal is not None and bal < 0:
                rep.warn(row, "opening_balance", "NEGATIVE_BALANCE", "negative balance (a credit in the party's favour): check the sign convention of the export")
            if bal is not None and lim and lim > 0 and bal > lim:
                rep.warn(row, "credit_limit", "OVER_CREDIT_LIMIT", "opening balance is above the credit limit")
        elif target == "opening_stock":
            qty = r.get("qty")
            item, br = _key(r.get("item_code")), _key(r.get("branch"))
            if qty is not None:
                if qty < 0:
                    rep.error(row, "qty", "NEGATIVE_STOCK", "negative stock cannot be loaded (D-F12: negative stock stays off)")
                elif qty != int(qty):
                    rep.error(row, "qty", "FRACTIONAL_QTY", "quantity must be whole pieces")
                elif qty == 0:
                    rep.warn(row, "qty", "ZERO_QTY", "zero quantity: no opening lot is made")
            if item and item not in ex.get("item_code", ()) and item not in known_items:
                rep.error(row, "item_code", "UNKNOWN_ITEM", "this item is not on the site and not in this import")
            if br and br not in ex.get("branch", ()):
                rep.error(row, "branch", "UNKNOWN_BRANCH", "this branch / warehouse does not exist on the site")
            if item and br:
                if (item, br) in seen:
                    rep.error(row, "item_code", "DUPLICATE_IN_FILE", f"item + branch appears again (first at row {seen[(item, br)]})")
                else:
                    seen[(item, br)] = row
        elif target == "purchase_lines":
            item = _key(r.get("item_code"))
            if r.get("qty") is not None and r["qty"] <= 0:
                rep.error(row, "qty", "BAD_QTY", "invoice quantity must be above zero")
            if r.get("rate") is not None and r["rate"] < 0:
                rep.error(row, "rate", "NEGATIVE_RATE", "rate is negative")
            if item and item not in ex.get("item_code", ()) and item not in known_items:
                rep.error(row, "item_code", "UNKNOWN_ITEM", "this item is not on the site and not in this import")
            if not r.get("invoice_date"):
                rep.warn(row, "invoice_date", "MISSING_INVOICE_DATE", "no invoice date: the line counts as the oldest")
    return {"ok": rep.ne == 0, "errors": rep.errors, "warnings": rep.warnings, "truncated": rep.ne > len(rep.errors) or rep.nw > len(rep.warnings),
            "counts": {"rows": len(records), "errors": rep.ne, "warnings": rep.nw}}


# ------------------------------------------------------------------ items and FIFO opening lots
def plan_items(records):
    """{templates, variants, simple, attribute_values}: items that point at a template through variant_of become variants; a template that is not a row of the file is made from its variants."""
    by_code = {_key(r["item_code"]): r for r in records}
    variants = [r for r in records if r.get("variant_of") and _key(r["variant_of"]) != _key(r["item_code"])]
    tcodes = []
    for v in variants:
        if _key(v["variant_of"]) not in [_key(t) for t in tcodes]:
            tcodes.append(v["variant_of"])
    templates, values = [], {"Size": [], "Color": []}
    for t in tcodes:
        mine = [v for v in variants if _key(v["variant_of"]) == _key(t)]
        attrs = [a for a, f in (("Size", "size"), ("Color", "color")) if any(v.get(f) for v in mine)]
        base = by_code.get(_key(t), mine[0])
        templates.append({"item_code": t, "item_name": base["item_name"] if _key(t) in by_code else mine[0]["item_name"], "attributes": attrs,
                          "season": base.get("season"), "item_group": base.get("item_group"), "uom": base.get("uom")})
        for v in mine:
            for a, f in (("Size", "size"), ("Color", "color")):
                if v.get(f) and v[f] not in values[a]:
                    values[a].append(v[f])
    tkeys = {_key(t) for t in tcodes}
    simple = [r for r in records if not r.get("variant_of") and _key(r["item_code"]) not in tkeys]
    return {"templates": templates, "variants": variants, "simple": simple, "attribute_values": {a: v for a, v in values.items() if v}}


def _split_pro_rata(q, rem):
    """q whole pieces split over branches in proportion to what each still has (`rem`), in whole pieces, never above what a branch has; largest remainder, ties by name."""
    total = sum(rem.values())
    if q >= total:
        return dict(rem)
    exact = {b: q * n / total for b, n in rem.items()}
    share = {b: int(math.floor(x)) for b, x in exact.items()}
    left = q - sum(share.values())
    for b in sorted(rem, key=lambda b: (-(exact[b] - share[b]), b)):
        if left <= 0:
            break
        if share[b] < rem[b]:
            share[b] += 1
            left -= 1
    return share


def plan_opening_lots(stock_rows, purchase_lines=None):
    """The FIFO opening lots of study D-F10. Per item: the counted quantity of all branches is covered by the supplier invoice lines from the NEWEST backwards; each line used becomes a
    lot (supplier price, invoice, date, season); what no invoice covers is one lot with supplier 'UNKNOWN' (not claimable, listed for the owner). Each lot is split over the branches
    pro rata to their counts, in whole pieces, so every branch's total stays exactly its count. Zero / negative counts make no lot. Deterministic."""
    per_item = {}
    for s in stock_rows:
        q = s["qty"]
        if q <= 0:
            continue
        if q != int(q):
            raise ValueError("opening stock must be whole pieces")
        per_item.setdefault(s["item_code"], {"branches": {}, "costs": []})
        d = per_item[s["item_code"]]
        d["branches"][s["branch"]] = d["branches"].get(s["branch"], 0) + int(q)
        if s.get("cost") is not None:
            d["costs"].append((int(q), s["cost"]))
    lines = {}
    for p in purchase_lines or ():
        if p["qty"] > 0:
            lines.setdefault(p["item_code"], []).append(p)
    out = []
    for item in sorted(per_item):
        d = per_item[item]
        rem = dict(sorted(d["branches"].items()))
        need, lots = sum(rem.values()), []
        for p in sorted(lines.get(item, []), key=lambda p: (p.get("invoice_date") or "", p.get("invoice_no") or ""), reverse=True):
            if need <= 0:
                break
            take = min(need, int(p["qty"]))
            if take <= 0:
                continue
            lots.append({"qty": take, "rate": p["rate"], "supplier": p.get("supplier") or "UNKNOWN", "invoice_no": p.get("invoice_no"),
                         "invoice_date": p.get("invoice_date"), "season": p.get("season"), "unknown": False, "claimable": bool(p.get("supplier"))})
            need -= take
        if need > 0:
            w = sum(q for q, _ in d["costs"])
            rate = round(sum(q * c for q, c in d["costs"]) / w, 4) if w else 0.0
            lots.append({"qty": need, "rate": rate, "supplier": "UNKNOWN", "invoice_no": None, "invoice_date": None, "season": None, "unknown": True, "claimable": False})
        for lot in lots:
            for b, n in sorted(_split_pro_rata(lot["qty"], rem).items()):
                if n > 0:
                    out.append(dict(lot, item_code=item, branch=b, qty=float(n)))
                    rem[b] -= n
    return out


def lots_match_counts(stock_rows, lots):
    """[] when every (item, branch) total of the lots equals the counted quantity (zero / negative counts: no lots); else the differences."""
    want, got = {}, {}
    for s in stock_rows:
        if s["qty"] > 0:
            want[(s["item_code"], s["branch"])] = want.get((s["item_code"], s["branch"]), 0) + s["qty"]
    for lot in lots:
        got[(lot["item_code"], lot["branch"])] = got.get((lot["item_code"], lot["branch"]), 0) + lot["qty"]
    return [f"{k}: counted {want.get(k, 0)}, lots {got.get(k, 0)}" for k in sorted(set(want) | set(got)) if want.get(k, 0) != got.get(k, 0)]


# ------------------------------------------------------------------ safety rules
def may_import(is_owner, setup_mode, capability, go_live):
    """(True, None) or (False, code). Only the designated owner, only in the setup load mode (D-032 (5)), never after go-live, and only with the IMP-RUN permission (D-097)."""
    if not is_owner:
        return False, "NOT_OWNER"
    if go_live:
        return False, "AFTER_GO_LIVE"
    if not setup_mode:
        return False, "NOT_SETUP_MODE"
    if not capability:
        return False, "NO_CAPABILITY"
    return True, None


def can_reverse(run, go_live):
    if (run or {}).get("status") != "Committed":
        return False, "NOT_COMMITTED"
    if go_live:
        return False, "AFTER_GO_LIVE"
    return True, None


def file_hash(data, mapping, target=""):
    h = hashlib.sha256()
    h.update(bytes(data))
    h.update(json.dumps([target, mapping], sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()


def commit_blocker(dry_run, current_hash):
    """None when a commit may go ahead: a clean dry run of exactly this file and mapping exists. Else the reason code."""
    if not dry_run:
        return "NO_DRY_RUN"
    if dry_run.get("status") != "Dry run":
        return "NOT_DRY_RUN"
    if dry_run.get("file_hash") != current_hash:
        return "FILE_CHANGED"
    if int(dry_run.get("errors") or 0) > 0:
        return "ERRORS_IN_REPORT"
    return None
