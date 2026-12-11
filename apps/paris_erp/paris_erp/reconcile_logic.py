"""F8 STATEMENT RECONCILIATION (D-082): the pure part (no Frappe, standard library only; tests/paris/test_reconcile_logic.py).

Reading the counterparty's statement: CSV (UTF-8 or Windows-1256, any of , ; tab |), Excel .xlsx (read with zipfile + ElementTree: DTDs and
entities refused, the unzipped size capped), PDF text (Tj / TJ operators of the content streams, Flate streams; no OCR: a scanned PDF has no text).
Sign convention of every line, on both sides: POSITIVE = it raises what the party owes us (customer) or what we owe the party (supplier):
an invoice is positive, a payment or a return negative. The counterparty's own books are mirrored (movement()).
Matching is deterministic: (1) document number (exact after normalising, or a trailing number that is unique among our lines), same sign;
(2) date + amount within the tolerances, one to one, closest first, ties broken by line number and voucher number.
The model of reconcile_ai only transcribes lines into a draft the owner corrects; it never takes part in the matching."""
import csv
import datetime as dt
import html
import io
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib

MAX_ROWS = 5000
MAX_COLS = 64          # a statement never has more columns; a cell beyond them is ignored (a crafted "ZZZZZZ1" would build millions of cells)
MAX_UNZIPPED = 30 * 1024 * 1024
MAX_PDF_STREAM = 20 * 1024 * 1024
MAX_REF = 140
MAX_DESC = 500
AI_HEADER = ["date", "ref", "description", "debit", "credit", "balance"]
KINDS = ("invoice", "payment", "return", "other")

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٬٫", "01234567890123456789,.")
_EXCEL_EPOCH = dt.date(1899, 12, 30)

# ================================================================ values


def _ascii_digits(s):
    return str(s).translate(_DIGITS)


def parse_amount(v):
    """A number as printed on a statement (thousands separators, decimal comma, Arabic digits, (1,000) or 1,000- for negatives, a currency word)."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return round(float(v), 2)
    s = _ascii_digits(v).strip()
    m = re.search(r"\d[\d.,]*", s)
    if not m:
        return None
    if re.search(r"\d", s[m.end():]):          # two numbers in one cell: not an amount
        return None
    num = m.group().rstrip(".,")
    before, after = s[:m.start()].strip(), s[m.end():].strip()
    neg = before.endswith("-") or after.startswith("-") or (before.endswith("(") and after.startswith(")"))
    if "," in num and "." in num:
        dec = "," if num.rfind(",") > num.rfind(".") else "."
        num = num.replace("." if dec == "," else ",", "").replace(",", ".")
    elif "," in num:
        parts = num.split(",")
        num = num.replace(",", "") if (len(parts) > 2 or len(parts[-1]) == 3) else num.replace(",", ".")
    elif num.count(".") > 1:
        num = num.replace(".", "")
    try:
        val = float(num)
    except ValueError:
        return None
    return round(-val if neg else val, 2)


def parse_date(v):
    """A date, day first (05/10/2026 is 5 October), ISO, or an Excel serial number. None when it is not a real date."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, (int, float)):
        if 20000 <= v <= 80000:
            return _EXCEL_EPOCH + dt.timedelta(days=int(v))
        return None
    s = _ascii_digits(v).strip().split(" ")[0].split("T")[0]
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
        if not m:
            return None
        d, mo, y = (int(x) for x in m.groups())
    try:
        return dt.date(y, mo, d)
    except ValueError:
        return None


def _iso(v):
    d = parse_date(v) if not isinstance(v, dt.date) else (v.date() if isinstance(v, dt.datetime) else v)
    return d.isoformat() if d else ""


def normalize_ref(v):
    if v is None:
        return ""
    return "".join(ch for ch in _ascii_digits(v).upper() if ch.isalnum())


def trailing_number(v):
    runs = re.findall(r"\d+", _ascii_digits(v or ""))
    if not runs:
        return None
    return runs[-1].lstrip("0") or "0"


def _text(v, cap):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()[:cap]


# ================================================================ formats


def detect_format(data):
    """By the content, never by the file name."""
    head = bytes(data[:16])
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff") or head[:6] in (b"GIF87a", b"GIF89a") \
            or (head.startswith(b"RIFF") and head[8:12] == b"WEBP"):
        return "image"
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "xl/workbook.xml" in z.namelist():
                    return "xlsx"
        except zipfile.BadZipFile:
            pass
        raise ValueError("This zip file is not an Excel workbook (.xlsx).")
    sample = bytes(data[:4096])
    if b"\x00" in sample or sum(b < 9 or 13 < b < 32 for b in sample) > len(sample) // 50:
        raise ValueError("Unknown file type: upload Excel (.xlsx), CSV, PDF or a photo.")
    return "csv"


def mime_of(data):
    head = bytes(data[:16])
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"%PDF"):
        return "application/pdf"
    return ""


def _clean_rows(rows):
    out = []
    for r in rows:
        if any((c if not isinstance(c, str) else c.strip()) not in ("", None) for c in r):
            out.append(r)
            if len(out) >= MAX_ROWS:
                break
    return out


def read_csv(data):
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp1256", errors="replace")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    delim = max((",", ";", "\t", "|"), key=first.count)
    rows = ([c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim))
    return _clean_rows(rows)


def _safe_xml(raw):
    head = raw[:4]
    if head[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in head:
        raise ValueError("The workbook is not UTF-8 XML: refused.")   # UTF-16 would hide a DTD from the byte check below
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("The workbook holds a DTD or an entity: refused.")
    return ET.fromstring(raw)


def _col(ref):
    n = 0
    for ch in re.match(r"[A-Z]*", ref or "").group()[:4]:
        n = n * 26 + ord(ch) - 64
    return max(n - 1, 0)


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def read_xlsx(data):
    """The first sheet of a workbook as rows of cells (strings and numbers; an empty cell keeps its column as "")."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValueError("Not an Excel workbook.") from e
    with z:
        infos = z.infolist()
        if len(infos) > 500 or sum(i.file_size for i in infos) > MAX_UNZIPPED:
            raise ValueError("The workbook is too large once unzipped: refused.")
        names = set(z.namelist())

        def xml(name):
            return _safe_xml(z.read(name))
        sheet = "xl/worksheets/sheet1.xml"
        if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
            wb, rels = xml("xl/workbook.xml"), xml("xl/_rels/workbook.xml.rels")
            first = next((e for e in wb.iter() if _local(e.tag) == "sheet"), None)
            rid = None if first is None else next((v for k, v in first.attrib.items() if k.endswith("}id")), None)
            target = next((r.get("Target") for r in rels.iter() if _local(r.tag) == "Relationship" and r.get("Id") == rid), None)
            if target:
                target = target.lstrip("/")
                sheet = target if target.startswith("xl/") else "xl/" + target
        if sheet not in names:
            raise ValueError("The workbook has no worksheet.")
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in xml("xl/sharedStrings.xml"):
                shared.append("".join(t.text or "" for t in si.iter() if _local(t.tag) == "t"))
        rows = []
        for row in xml(sheet).iter():
            if _local(row.tag) != "row":
                continue
            cells = {}
            for c in row:
                if _local(c.tag) != "c":
                    continue
                t = c.get("t")
                v = next((x.text for x in c if _local(x.tag) == "v"), None)
                if t == "s":
                    try:
                        val = shared[int(v)]
                    except (TypeError, ValueError, IndexError):
                        val = ""
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter() if _local(x.tag) == "t")
                elif t in ("str", "e"):
                    val = v or ""
                elif t == "b":
                    val = "TRUE" if v == "1" else "FALSE"
                elif v is None:
                    val = ""
                else:
                    try:
                        f = float(v)
                        val = int(f) if f.is_integer() else f
                    except ValueError:
                        val = v
                col = _col(c.get("r")) if c.get("r") else len(cells)
                if col < MAX_COLS:
                    cells[col] = val.strip() if isinstance(val, str) else val
            if cells:
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
                if len(rows) > MAX_ROWS + 50:
                    break
    return _clean_rows(rows)


# ---------------------------------------------------------------- PDF text (no OCR)
_TOKEN = re.compile(rb"\(|<<|>>|<[0-9A-Fa-f\s]*>|\[|\]|/[^\s/\[\]()<>{}%]*|[-+]?(?:\d+\.?\d*|\.\d+)|[A-Za-z'\"*]+|%[^\r\n]*")


def _literal(buf, i):
    """The PDF literal string starting after the '(' at buf[i-1]; returns (bytes, next index)."""
    out, depth = bytearray(), 1
    esc = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
    while i < len(buf):
        ch = buf[i]
        if ch == 0x5C:  # backslash
            i += 1
            if i >= len(buf):
                break
            nx = buf[i]
            if nx in esc:
                out.append(esc[nx])
            elif 0x30 <= nx <= 0x37:
                oct_ = bytes([nx])
                while len(oct_) < 3 and i + 1 < len(buf) and 0x30 <= buf[i + 1] <= 0x37:
                    i += 1
                    oct_ += bytes([buf[i]])
                out.append(int(oct_, 8) & 0xFF)
            elif nx in (10, 13):
                if nx == 13 and i + 1 < len(buf) and buf[i + 1] == 10:
                    i += 1
            else:
                out.append(nx)
        elif ch == 0x28:
            depth += 1
            out.append(ch)
        elif ch == 0x29:
            depth -= 1
            if depth == 0:
                return bytes(out), i + 1
            out.append(ch)
        else:
            out.append(ch)
        i += 1
    return bytes(out), i


def _content_text(stream):
    lines, cur, operands, arr = [], [], [], None
    i = 0
    while i < len(stream):
        m = _TOKEN.match(stream, i)
        if not m:
            i += 1
            continue
        tok = m.group()
        i = m.end()
        if tok == b"(":
            s, i = _literal(stream, i)
            val = s.decode("latin-1")
            (arr if arr is not None else operands).append(val)
            continue
        if tok.startswith(b"<") and tok not in (b"<<",):
            hx = re.sub(rb"\s", b"", tok[1:-1])
            hx += b"0" * (len(hx) % 2)
            val = bytes.fromhex(hx.decode()).decode("latin-1")
            (arr if arr is not None else operands).append(val)
            continue
        if tok == b"[":
            arr = []
            continue
        if tok == b"]":
            operands.append(arr or [])
            arr = None
            continue
        if re.fullmatch(rb"[-+]?(?:\d+\.?\d*|\.\d+)", tok):
            (arr if arr is not None else operands).append(float(tok))
            continue
        if tok.startswith((b"/", b"%", b"<<", b">>")):
            operands.append(tok)
            continue
        op = tok.decode("latin-1")
        if op in ("BT", "T*") or (op in ("Td", "TD") and len(operands) >= 2 and isinstance(operands[-1], float) and operands[-1] != 0) \
                or op == "Tm" or op in ("'", '"'):
            if cur:
                lines.append("".join(cur))
            cur = []
        if op in ("Tj", "'", '"') and operands and isinstance(operands[-1], str):
            cur.append(operands[-1])
        elif op == "TJ" and operands and isinstance(operands[-1], list):
            for part in operands[-1]:
                if isinstance(part, str):
                    cur.append(part)
                elif isinstance(part, float) and part < -200:
                    cur.append(" ")
        elif op == "ET" and cur:
            lines.append("".join(cur))
            cur = []
        operands = []
    if cur:
        lines.append("".join(cur))
    return lines


def pdf_text_lines(data, max_chars=200000):
    """The text lines of a PDF whose pages hold text (Tj / TJ). A scanned PDF gives no lines: the photo path (reconcile_ai) reads it."""
    if not bytes(data[:1024]).lstrip().startswith(b"%PDF"):
        raise ValueError("Not a PDF file.")
    out, total = [], 0
    for m in re.finditer(rb"<<(.*?)>>\s*stream\r?\n", data, re.S):
        start = m.end()
        end = data.find(b"endstream", start)
        if end < 0:
            break
        raw = data[start:end].rstrip(b"\r\n")
        head = m.group(1)
        if b"/FlateDecode" in head:
            try:
                d = zlib.decompressobj()
                raw = d.decompress(raw, MAX_PDF_STREAM)
            except zlib.error:
                continue
        elif b"/Filter" in head:
            continue                                   # images and other encodings carry no text we can read
        if b"BT" not in raw:
            continue
        for ln in _content_text(raw):
            ln = re.sub(r"[ \t]+", " ", ln).strip()
            if not ln:
                continue
            if total + len(ln) > max_chars:
                rest = max_chars - total
                if rest > 0:
                    out.append(ln[:rest])
                return out
            out.append(ln)
            total += len(ln)
    return out


# ================================================================ mapping and lines
_SYN = {
    "date": ["date", "posting date", "transaction date", "txn date", "value date", "doc date", "تاريخ", "التاريخ", "تاريخ المستند", "تاريخ الحركة"],
    "debit": ["debit", "dr", "debit amount", "مدين", "المدين", "منه"],
    "credit": ["credit", "cr", "credit amount", "دائن", "الدائن", "له"],
    "balance": ["balance", "running balance", "الرصيد", "رصيد"],
    "amount": ["amount", "value", "total", "net amount", "المبلغ", "مبلغ", "القيمة", "الصافي"],
    "ref": ["ref", "reference", "ref no", "document", "document no", "document number", "doc no", "voucher", "voucher no", "invoice", "invoice no",
            "invoice number", "bill", "bill no", "no", "number", "رقم", "رقم المستند", "المستند", "رقم الفاتورة", "الفاتورة", "مرجع", "المرجع", "رقم القيد",
            "رقم السند", "السند"],
    "description": ["description", "details", "detail", "narration", "particulars", "remarks", "memo", "البيان", "بيان", "الوصف", "التفاصيل", "ملاحظات"],
}
_KEYS = tuple(_SYN)


def _norm_head(h):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(h or "").lower())).strip()


def guess_mapping(header):
    heads = [_norm_head(h) for h in header]
    m, used = {}, set()
    for exact in (True, False):
        for key in _KEYS:
            if key in m:
                continue
            for i, h in enumerate(heads):
                if i in used or not h:
                    continue
                hit = h in _SYN[key] if exact else any(len(s) >= 4 and s in h for s in _SYN[key])
                if hit:
                    m[key] = i
                    used.add(i)
                    break
    return {k: m[k] for k in ("date", "ref", "description", "debit", "credit", "balance", "amount") if k in m}


def mapping_complete(m):
    return "date" in m and ("amount" in m or ("debit" in m and "credit" in m))


def find_header(rows, scan=30):
    for i, r in enumerate(rows[:scan]):
        if mapping_complete(guess_mapping(r)):
            return i
    return None


def movement(party_type, view, debit=None, credit=None, amount=None, flip=False):
    """The line's amount in our convention (positive raises what the customer owes us / what we owe the supplier)."""
    if amount is not None:
        val = amount
    else:
        dr, cr = debit or 0.0, credit or 0.0
        normal_debit = (party_type == "Customer") == (view == "our_books")
        val = dr - cr if normal_debit else cr - dr
    val = -val if flip else val
    return round(val + 0.0, 2)


_RETURN_WORDS = ("مرتجع", "مردود", "مرتجعات", "مردودات", "اشعار دائن", "إشعار دائن", "return", "credit note", "refund")
_PAYMENT_WORDS = ("payment", "paid", "cash", "transfer", "cheque", "receipt", "remittance", "سداد", "دفع", "دفعة", "نقدية", "نقدا", "تحويل", "شيك",
                  "مقبوضات", "تحصيل", "ايداع", "إيداع")
_OPENING_WORDS = ("opening", "brought forward", "b/f", "رصيد أول", "رصيد اول", "رصيد افتتاحي", "رصيد سابق", "ما قبله", "رصيد بداية")


def guess_kind(description, ref, amount):
    t = f"{description} {ref}".lower()
    if any(w in t for w in _RETURN_WORDS):
        return "return"
    if any(w in t for w in _PAYMENT_WORDS):
        return "payment"
    return "invoice" if (amount or 0) >= 0 else "payment"


def _cell(row, i):
    return row[i] if i is not None and i < len(row) else ""


def apply_mapping(rows, header_index, mapping, party_type, view, flip=False):
    """The statement's lines under the chosen columns. Rows without a date (titles, totals) are left out; an opening-balance row gives the opening."""
    if party_type not in ("Customer", "Supplier") or view not in ("their_books", "our_books"):
        raise ValueError("Party type must be Customer or Supplier, and view their_books or our_books.")
    width = max(len(rows[header_index]) if header_index is not None and header_index < len(rows) else 0, max((len(r) for r in rows), default=0))
    if any(k not in _KEYS or not isinstance(v, int) or isinstance(v, bool) or not 0 <= v < width for k, v in (mapping or {}).items()):
        raise ValueError("The column mapping points to a column that does not exist.")
    if not mapping_complete(mapping):
        raise ValueError("Choose the date column and either an amount column or both debit and credit columns.")
    g = mapping.get
    lines, opening = [], None
    for row in rows[(header_index or 0) + 1 if header_index is not None else 0:]:
        date = parse_date(_cell(row, g("date")))
        desc = _text(_cell(row, g("description")), MAX_DESC)
        ref = _text(_cell(row, g("ref")), MAX_REF)
        bal = parse_amount(_cell(row, g("balance")))
        if bal is not None and flip:
            bal = -bal                                     # the printed balance flips with the amounts
        if date is None:
            text = " ".join(str(c) for c in row).lower()
            if not lines and bal is not None and any(w in text for w in _OPENING_WORDS):
                opening = bal
            continue
        if "amount" in mapping:
            amt = parse_amount(_cell(row, g("amount")))
            if amt is None:
                continue
            val = movement(party_type, view, amount=amt, flip=flip)
        else:
            dr, cr = parse_amount(_cell(row, g("debit"))), parse_amount(_cell(row, g("credit")))
            if dr is None and cr is None:
                continue
            val = movement(party_type, view, debit=dr, credit=cr, flip=flip)
        lines.append({"line": len(lines) + 1, "date": date.isoformat(), "ref": ref, "description": desc, "amount": val, "balance": bal,
                      "kind": guess_kind(desc, ref, val), "check": False})
    stated = opening is not None
    if opening is None and lines and lines[0]["balance"] is not None:
        opening = round(lines[0]["balance"] - lines[0]["amount"], 2)
    closing = next((ln["balance"] for ln in reversed(lines) if ln["balance"] is not None), None)
    return {"lines": lines, "opening": opening, "closing": closing, "opening_stated": stated}


def flag_unproven(st):
    """Lines read by a model: each needs a person's check unless the printed running balance proves its amount
    (previous balance, or the opening, plus the amount equals the printed balance). A misread or injected amount cannot pass silently."""
    prev = st.get("opening")
    for ln in st.get("lines") or []:
        bal = ln.get("balance")
        ln["check"] = not (bal is not None and prev is not None and abs((prev + ln["amount"]) - bal) <= 0.01)
        if bal is not None:
            prev = bal
    if not st.get("opening_stated") and st.get("lines"):
        st["lines"][0]["check"] = True           # the opening was derived from this very line (or is unknown): nothing proves it
    return st


_NUM_TOKEN = re.compile(r"^\(?-?\d[\d,.]*\)?-?$")


def parse_text_lines(text_lines):
    """Statement lines from PDF text: a line that starts with a date; its last number is the balance when there are two or more numbers.
    The sign comes from the balance movement; when it cannot (no balance), the line is marked check=True for the owner."""
    lines, opening, prev = [], None, None
    for raw in text_lines:
        s = _ascii_digits(raw).strip()
        toks = s.split()
        if not toks:
            continue
        date = parse_date(toks[0])
        if date is None:
            low = s.lower()
            if not lines and any(w in low for w in _OPENING_WORDS):
                nums = [parse_amount(t) for t in toks if _NUM_TOKEN.match(t)]
                if nums and nums[-1] is not None:
                    opening = prev = nums[-1]
            continue
        rest = toks[1:]
        nums = []
        while rest and _NUM_TOKEN.match(rest[-1]) and len(nums) < 2:
            nums.insert(0, parse_amount(rest.pop()))
        if not nums or nums[0] is None:
            continue
        ref = ""
        if rest and re.search(r"\d", rest[0]):
            ref = rest.pop(0)
        desc = " ".join(rest)
        amount = nums[0] if len(nums) == 1 else nums[-2]
        bal = nums[-1] if len(nums) >= 2 else None
        check = True
        if bal is not None and prev is not None:
            if abs((bal - prev) - amount) <= 0.01:
                check = False
            elif abs((bal - prev) + amount) <= 0.01:
                amount, check = -amount, False
        # the first line with no opening line: its sign cannot be checked, so it waits for a person (check stays True)
        if bal is not None:
            prev = bal
        lines.append({"line": len(lines) + 1, "date": date.isoformat(), "ref": ref[:MAX_REF], "description": desc[:MAX_DESC], "amount": round(amount, 2),
                      "balance": bal, "kind": guess_kind(desc, ref, amount), "check": check})
    stated = opening is not None
    if opening is None and lines and lines[0]["balance"] is not None:
        opening = round(lines[0]["balance"] - lines[0]["amount"], 2)
    closing = next((ln["balance"] for ln in reversed(lines) if ln["balance"] is not None), None)
    return {"lines": lines, "opening": opening, "closing": closing, "opening_stated": stated}


# ================================================================ matching


def _d(v):
    return parse_date(v) or dt.date.min


def _sign(x):
    return (x > 0) - (x < 0)


def split_period(lines, from_date, to_date):
    f, t = parse_date(from_date), parse_date(to_date)
    inside, outside = [], []
    for ln in lines:
        d = parse_date(ln.get("date"))
        (inside if d and (f is None or d >= f) and (t is None or d <= t) else outside).append(ln)
    return inside, outside


def match(theirs, ours, date_tol=3, amount_tol=0.5):
    """theirs: statement lines; ours: {voucher_type, voucher_no, date, amount, refs, kind}. Deterministic (see the module note)."""
    date_tol, amount_tol = max(int(date_tol or 0), 0), max(float(amount_tol or 0), 0.0)
    theirs = sorted(theirs, key=lambda t: t["line"])
    ours = sorted(ours, key=lambda o: (_d(o["date"]), o["voucher_no"]))
    used_t, used_o = set(), set()
    matched, diffs = [], []
    exact, trail = {}, {}
    for j, o in enumerate(ours):
        for r in {normalize_ref(x) for x in (o.get("refs") or [o["voucher_no"]]) if normalize_ref(x)}:
            exact.setdefault(r, set()).add(j)
        tns = {trailing_number(x) for x in (o.get("refs") or [o["voucher_no"]])} - {None}
        for tn in tns:
            trail.setdefault(tn, set()).add(j)
    # pass 1: document number
    for i, t in enumerate(theirs):
        ref = normalize_ref(t.get("ref"))
        if not ref:
            continue
        cands = [j for j in sorted(exact.get(ref, ())) if _sign(ours[j]["amount"]) == _sign(t["amount"])]
        if not cands:
            tn = trailing_number(t.get("ref"))
            allc = sorted(trail.get(tn, ())) if tn else []
            # a bare trailing number (their own serial, a date) pairs only when the amount agrees too; otherwise pass 2 decides
            cands = allc if (len(allc) == 1 and _sign(ours[allc[0]]["amount"]) == _sign(t["amount"])
                             and abs(ours[allc[0]]["amount"] - t["amount"]) <= amount_tol) else []
        cands = [j for j in cands if j not in used_o]
        if len(cands) != 1:
            continue
        j = cands[0]
        o = ours[j]
        diff = round(o["amount"] - t["amount"], 2)
        used_t.add(i)
        used_o.add(j)
        if abs(diff) <= amount_tol:
            matched.append({"their": t, "ours": o, "by": "ref", "difference": diff})
        else:
            diffs.append({"their": t, "ours": o, "by": "ref", "difference": diff})
    # pass 2: date + amount, one to one, closest first
    pairs = []
    for i, t in enumerate(theirs):
        if i in used_t:
            continue
        td = _d(t["date"])
        for j, o in enumerate(ours):
            if j in used_o:
                continue
            da, dd = abs(o["amount"] - t["amount"]), abs((_d(o["date"]) - td).days)
            if da <= amount_tol + 1e-9 and dd <= date_tol and _sign(o["amount"]) == _sign(t["amount"]):
                pairs.append((dd, round(da, 2), t["line"], _d(o["date"]), o["voucher_no"], i, j))
    for dd, da, _, _, _, i, j in sorted(pairs):
        if i in used_t or j in used_o:
            continue
        used_t.add(i)
        used_o.add(j)
        matched.append({"their": theirs[i], "ours": ours[j], "by": "date_amount", "difference": round(ours[j]["amount"] - theirs[i]["amount"], 2)})
    matched.sort(key=lambda m: m["their"]["line"])
    diffs.sort(key=lambda m: m["their"]["line"])
    only_t = [t for i, t in enumerate(theirs) if i not in used_t]
    only_o = [o for j, o in enumerate(ours) if j not in used_o]
    return {"matched": matched, "amount_differences": diffs, "only_theirs": only_t, "only_ours": only_o,
            "returns_missing_ours": [t for t in only_t if t.get("kind") == "return"],
            "returns_missing_theirs": [o for o in only_o if o.get("kind") == "return"]}


def balances(result, their_opening, their_closing, our_opening):
    """Our closing against theirs, and the difference explained part by part (the parts add up to the difference; `unexplained` shows any rest)."""
    r2 = lambda x: round(x + 0.0, 2)  # noqa: E731
    t_all = [m["their"]["amount"] for m in result["matched"] + result["amount_differences"]] + [t["amount"] for t in result["only_theirs"]]
    o_all = [m["ours"]["amount"] for m in result["matched"] + result["amount_differences"]] + [o["amount"] for o in result["only_ours"]]
    sum_t = sum(t_all)
    stated = their_closing
    if their_opening is None:
        their_opening = r2(their_closing - sum_t) if their_closing is not None else 0.0
    computed = r2(their_opening + sum_t)
    their_closing = computed if their_closing is None else r2(their_closing)
    our_opening = r2(our_opening or 0)
    our_closing = r2(our_opening + sum(o_all))
    parts = {
        "opening": r2(our_opening - their_opening),
        "only_ours": r2(sum(o["amount"] for o in result["only_ours"])),
        "only_theirs": r2(-sum(t["amount"] for t in result["only_theirs"])),
        "amount_differences": r2(sum(m["difference"] for m in result["amount_differences"])),
        "matched_rounding": r2(sum(m["difference"] for m in result["matched"])),
        "statement_arithmetic": r2(computed - their_closing),
    }
    difference = r2(our_closing - their_closing)
    return {"their_opening": r2(their_opening), "their_closing": their_closing, "their_closing_stated": stated is not None,
            "their_closing_computed": computed, "our_opening": our_opening, "our_closing": our_closing, "difference": difference,
            "explained_by": parts, "unexplained": r2(difference - sum(parts.values()))}


# ================================================================ output
SECTIONS = (("matched", "مطابق"), ("amount_differences", "فرق في المبلغ"), ("only_theirs", "عندهم بس (مش عندنا)"),
            ("only_ours", "عندنا بس (مش عندهم)"), ("returns_missing_ours", "مرتجعات عندهم مش متسجلة عندنا"),
            ("returns_missing_theirs", "مرتجعات عندنا مش متسجلة عندهم"))
PART_LABELS = (("opening", "فرق الرصيد الافتتاحي"), ("only_ours", "حركات عندنا بس"), ("only_theirs", "حركات عندهم بس"),
               ("amount_differences", "فروق مبالغ"), ("matched_rounding", "فروق تقريب في المطابق"), ("statement_arithmetic", "خطأ حسابي في كشفهم"))


def safe_cell(v):
    """No spreadsheet formula can start a text cell (=, +, -, @, tab, CR are prefixed with an apostrophe)."""
    if isinstance(v, str) and v.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")) or isinstance(v, str) and v.startswith(("\t", "\r", "\n")):
        return "'" + v
    return v


def _row_of(section, item):
    if section in ("matched", "amount_differences"):
        t, o = item["their"], item["ours"]
        return [t["line"], t["date"], t["ref"], t["description"], t["amount"], o["voucher_type"], o["voucher_no"], _iso(o["date"]), o["amount"],
                item["difference"], item["by"]]
    if section in ("only_theirs", "returns_missing_ours"):
        return [item["line"], item["date"], item["ref"], item["description"], item["amount"], "", "", "", "", "", ""]
    return ["", "", "", "", "", item["voucher_type"], item["voucher_no"], _iso(item["date"]), item["amount"], "", ""]


COLUMNS = ["سطر كشفهم", "تاريخهم", "رقمهم", "البيان", "مبلغهم", "نوع مستندنا", "رقم مستندنا", "تاريخنا", "مبلغنا", "الفرق", "طريقة المطابقة"]


def export_rows(head, result, bal):
    rows = [["مطابقة كشف حساب"], [head.get("party_type"), head.get("party")], ["من", head.get("from_date"), "إلى", head.get("to_date")], [],
            ["رصيدنا الختامي", bal["our_closing"]], ["رصيدهم الختامي", bal["their_closing"]], ["الفرق", bal["difference"]]]
    rows += [[label, bal["explained_by"][key]] for key, label in PART_LABELS]
    rows += [["غير مفسر", bal["unexplained"]], []]
    for key, label in SECTIONS:
        items = result.get(key) or []
        rows.append([f"{label} ({len(items)})"])
        if items:
            rows.append(list(COLUMNS))
            rows += [_row_of(key, it) for it in items]
        rows.append([])
    return [[safe_cell(c if not isinstance(c, dt.date) else c.isoformat()) for c in r] for r in rows]


def export_html(head, result, bal):
    e = lambda v: html.escape("" if v is None else str(v))  # noqa: E731
    out = ['<div dir="rtl" style="font-family: sans-serif; font-size: 11px">', f"<h2>مطابقة كشف حساب: {e(head.get('party_type'))} {e(head.get('party'))}</h2>",
           f"<p>من {e(head.get('from_date'))} إلى {e(head.get('to_date'))}</p>", '<table border="1" cellspacing="0" cellpadding="3">']
    for label, v in (("رصيدنا الختامي", bal["our_closing"]), ("رصيدهم الختامي", bal["their_closing"]), ("الفرق", bal["difference"])):
        out.append(f"<tr><th>{e(label)}</th><td>{e(v)}</td></tr>")
    for key, label in PART_LABELS:
        out.append(f"<tr><td>{e(label)}</td><td>{e(bal['explained_by'][key])}</td></tr>")
    out.append(f"<tr><td>غير مفسر</td><td>{e(bal['unexplained'])}</td></tr></table>")
    for key, label in SECTIONS:
        items = result.get(key) or []
        out.append(f"<h3>{e(label)} ({len(items)})</h3>")
        if items:
            out.append('<table border="1" cellspacing="0" cellpadding="3"><tr>' + "".join(f"<th>{e(c)}</th>" for c in COLUMNS) + "</tr>")
            for it in items:
                out.append("<tr>" + "".join(f"<td>{e(c)}</td>" for c in _row_of(key, it)) + "</tr>")
            out.append("</table>")
    out.append("</div>")
    return "\n".join(out)
