"""F3 bulk barcode labels: pure logic (no Frappe), so it is unit-tested without a site (tests/paris/test_labels_logic.py).

Label sizes (mm): presets 40x25 and 40x30 (D-079, the owner's Xprinter), 38x25 and 50x30 (the original defaults), or a custom WxH within limits.
Barcode: EAN-13 when the stored value is 13 digits with a valid check digit, otherwise Code128 (set B, or set C for an even run of digits).
Everything that reaches the HTML is escaped; a size reaches the CSS only as two validated numbers. Nothing here knows a buying price."""
import re
from html import escape

PRESETS = {"40x25": (40.0, 25.0), "40x30": (40.0, 30.0), "38x25": (38.0, 25.0), "50x30": (50.0, 30.0)}
DEFAULT_SIZE = "40x25"
MIN_W, MAX_W, MIN_H, MAX_H = 20.0, 120.0, 15.0, 100.0
MAX_LABELS = 3000

CODE128 = ("212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 "
           "221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 "
           "231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 "
           "314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 "
           "111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 "
           "114131 311141 411131 211412 211214 211232").split()
C128_STOP = "2331112"
START_B, START_C = 104, 105

_L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"]
_R = ["".join("1" if c == "0" else "0" for c in x) for x in _L]
_G = [x[::-1] for x in _R]
_PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]


class LabelError(ValueError):
    pass


def parse_size(text=None, width=None, height=None):
    """-> (name, w_mm, h_mm). `text` is a preset name or 'WxH'; or width/height given separately (custom). Anything else is refused."""
    if width not in (None, "") or height not in (None, ""):
        try:
            w, h = float(width), float(height)
        except (TypeError, ValueError):
            raise LabelError("label size: width and height must be numbers (mm)")
    else:
        t = (str(text).strip().lower().replace(" ", "").replace("mm", "").replace("×", "x") if text not in (None, "") else DEFAULT_SIZE)
        if t in PRESETS:
            w, h = PRESETS[t]
        else:
            m = re.fullmatch(r"(\d{1,3}(?:\.\d)?)x(\d{1,3}(?:\.\d)?)", t)
            if not m:
                raise LabelError("label size: use a preset (%s) or WxH in mm" % ", ".join(PRESETS))
            w, h = float(m.group(1)), float(m.group(2))
    if not (w == w and h == h) or not (MIN_W <= w <= MAX_W and MIN_H <= h <= MAX_H):
        raise LabelError(f"label size must be {MIN_W:g}-{MAX_W:g} x {MIN_H:g}-{MAX_H:g} mm")
    return f"{w:g}x{h:g}", w, h


def ean13_ok(code):
    s = str(code or "")
    if not (len(s) == 13 and s.isascii() and s.isdigit()):
        return False
    return (10 - sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(s[:12])) % 10) % 10 == int(s[12])


def barcode_kind(code):
    return "EAN13" if ean13_ok(code) else "CODE128"


def code128_values(text):
    """Symbol values (start, data..., checksum) of `text`; set C for a run of an even number of digits, else set B (printable ASCII 32-126)."""
    s = str(text)
    if not s or any(not (32 <= ord(c) <= 126) for c in s):
        raise LabelError("Code128 barcode must be printable ASCII")
    if len(s) >= 4 and len(s) % 2 == 0 and s.isdigit():
        vals = [START_C] + [int(s[i:i + 2]) for i in range(0, len(s), 2)]
    else:
        vals = [START_B] + [ord(c) - 32 for c in s]
    vals.append((vals[0] + sum(v * i for i, v in enumerate(vals[1:], 1))) % 103)
    return vals


def code128_modules(text):
    """The barcode as a string of 0/1 modules."""
    out = ""
    for k, v in enumerate(code128_values(text) + [None]):
        pat = C128_STOP if v is None else CODE128[v]
        for i, w in enumerate(pat):
            out += ("1" if i % 2 == 0 else "0") * int(w)
    return out


def ean13_modules(code):
    if not ean13_ok(code):
        raise LabelError("not a valid EAN-13")
    d = [int(c) for c in code]
    par = _PARITY[d[0]]
    m = "101"
    for i in range(6):
        m += (_L if par[i] == "L" else _G)[d[1 + i]]
    m += "01010"
    for i in range(6):
        m += _R[d[7 + i]]
    return m + "101"


def modules(code):
    return ean13_modules(code) if ean13_ok(code) else code128_modules(code)


def barcode_svg(code, height_mm):
    """Inline SVG, one rect per run of bars, quiet zone included; scales to the width it is given by CSS."""
    m = modules(code)
    quiet = 10
    runs, i = [], 0
    while i < len(m):
        j = i
        while j < len(m) and m[j] == m[i]:
            j += 1
        if m[i] == "1":
            runs.append(f'<rect x="{i + quiet}" y="0" width="{j - i}" height="10"/>')
        i = j
    total = len(m) + 2 * quiet
    return (f'<svg class="bc" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} 10" preserveAspectRatio="none" shape-rendering="crispEdges" '
            f'style="height:{height_mm:.1f}mm"><g fill="#000">{"".join(runs)}</g></svg>')


def expand(rows):
    """[{label fields..., qty}] -> one dict per piece. qty is rounded up to whole pieces; <= 0 gives none. The total is capped (MAX_LABELS): over it is an error, never a silent cut."""
    out = []
    for r in rows:
        try:
            q = float(r.get("qty") or 0)
        except (TypeError, ValueError):
            q = 0
        n = int(q) + (1 if q > int(q) else 0) if q > 0 else 0
        if len(out) + n > MAX_LABELS:
            raise LabelError(f"more than {MAX_LABELS} labels in one print; print the document in parts")
        out.extend({k: v for k, v in r.items() if k != "qty"} for _ in range(n))
    return out


def money(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return ""
    s = f"{v:.2f}"
    return s[:-3] if s.endswith(".00") else s


def label_html(lab, w, h):
    """One label. Item name, colour / size, barcode + its digits, price, optional season. Every value is escaped."""
    e = lambda v: escape(str(v if v is not None else ""), quote=True)  # noqa: E731
    attrs = " / ".join(x for x in (lab.get("color"), lab.get("size")) if x)
    top = f'<div class="nm">{e(lab.get("item_name"))}</div>'
    if attrs:
        top += f'<div class="at">{e(attrs)}</div>'
    if lab.get("season"):
        top += f'<div class="se">{e(lab["season"])}</div>'
    bh = max(5.0, h * 0.38)
    price = f'<span class="pr">{e(money(lab.get("price")))}</span>' if lab.get("price") not in (None, "") else ""
    return f'<div class="lb">{top}{barcode_svg(lab["barcode"], bh)}<div class="ft"><span class="cd">{e(lab["barcode"])}</span>{price}</div></div>'


def scope_allows(restricted, user_branches, warehouses):
    """Branch scope: a branch-restricted user prints only labels whose warehouse is one of his branches (every one; a row without a warehouse refuses). Others: always."""
    if not restricted:
        return True
    whs = list(warehouses)
    return bool(whs) and all(w and w in set(user_branches) for w in whs)


def access_allowed(decision, has_default_role):
    """D-097: the owner's per-person decision on STK-LABELS ('grant' / 'ask' / 'block' / None = not set) wins; not set -> the role default.
    'ask' (needs the owner's approval) is a refusal until the approvals inbox exists. Branch isolation is NOT decided here (scope_allows, fixed)."""
    if decision == "grant":
        return True
    if decision in ("ask", "block"):
        return False
    return bool(has_default_role)


def label_qty(doctype, row):
    """Pieces of the stock UOM: Stock Entry Detail -> transfer_qty (it has no stock_qty); Purchase Receipt / Invoice -> stock_qty. Falls back to qty only when the stock field is absent (None)."""
    field = "transfer_qty" if doctype == "Stock Entry" else "stock_qty"
    v = row.get(field)
    return v if v is not None else row.get("qty")


def pick_price(rows, stock_uom, day):
    """The piece price the till would charge from Item Price rows of ONE item in ONE selling list: no customer, no batch, packing_unit <= 1, uom empty or the stock UOM,
    within dates. Several: latest valid_from, then latest modified. Returns a float or None. Currency is the price list's (one per list)."""
    best, best_key = None, None
    for p in rows:
        if p.get("customer") or p.get("batch_no") or float(p.get("packing_unit") or 0) > 1:
            continue
        if p.get("uom") not in (None, "", stock_uom):
            continue
        if not float(p.get("price_list_rate") or 0) > 0:
            continue        # empty / zero rate = no price (never printed as 0)
        vf, vu = p.get("valid_from"), p.get("valid_upto")
        if (vu and vu < day) or (vf and vf > day):
            continue
        key = (str(vf or ""), str(p.get("modified") or ""))
        if best_key is None or key > best_key:
            best, best_key = float(p.get("price_list_rate") or 0), key
    return best


def pick_barcode(rows, stock_uom):
    """rows [{barcode, uom}] in idx order: the first with empty uom or the stock UOM; else None (a pack barcode is not a piece barcode)."""
    for b in rows:
        if b.get("barcode") and b.get("uom") in (None, "", stock_uom):
            return b["barcode"]
    return None


def page_html(labels, w, h, title="Labels", fragment=False, notes=""):
    """The printable page: one label per page of w x h mm (@page), so the browser print dialog needs only the printer chosen and 'margins: none'."""
    css = (f"@page{{size:{w:g}mm {h:g}mm;margin:0}}*{{box-sizing:border-box}}html,body{{margin:0;padding:0;background:#fff;color:#000;font-family:Arial,Helvetica,sans-serif}}"
           f".lb{{width:{w:g}mm;height:{h:g}mm;padding:1mm 1.5mm;overflow:hidden;page-break-after:always;break-after:page;display:flex;flex-direction:column;justify-content:space-between}}"
           ".nm{font-size:8pt;font-weight:bold;line-height:1.1;max-height:2.3em;overflow:hidden}.at{font-size:7.5pt;line-height:1.1}.se{font-size:6.5pt}"
           ".bc{width:100%;display:block}.ft{display:flex;justify-content:space-between;align-items:baseline}.cd{font-size:6.5pt;letter-spacing:.3px}.pr{font-size:11pt;font-weight:bold}"
           "@media screen{body{background:#eee}.lb{background:#fff;margin:4px;border:1px solid #bbb;page-break-after:auto;display:inline-flex;vertical-align:top}"
           ".noprint{padding:8px;font:14px Arial}}@media print{.noprint{display:none}}")
    body = "".join(label_html(x, w, h) for x in labels)
    if fragment:        # for a native Print Format: inside the desk print view
        return f"<style>{css}</style>{body}"
    bar = f'<div class="noprint">{escape(title)}: {len(labels)} label(s), {w:g} x {h:g} mm. <button onclick="window.print()">Print</button> {escape(notes)}</div>'
    return f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title><style>{css}</style></head><body>{bar}{body}</body></html>'


# ---------------------------------------------------------------- D-146 a new label when a price changes
PRICE_DAYS_DEFAULT = 7
PRICE_DAYS_MAX = 90


def _day(v):
    import datetime as _dt
    if v in (None, ""):
        return None
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    return _dt.date.fromisoformat(str(v)[:10])


def price_since(text, today):
    """The first day of the price changes to label: 7 days back by default (today included); never after today, at most 90 days back."""
    import datetime as _dt
    today = _day(today)
    if text in (None, ""):
        return today - _dt.timedelta(days=PRICE_DAYS_DEFAULT)
    try:
        d = _day(text)
    except ValueError:
        raise LabelError("the day is YYYY-MM-DD") from None
    if d > today:
        raise LabelError("the day is after today")
    if (today - d).days > PRICE_DAYS_MAX:
        raise LabelError(f"at most {PRICE_DAYS_MAX} days back")
    return d


def price_changed_codes(rows, since, today):
    """Item Price rows of the branch's selling price list -> the item codes whose piece price was added or changed on or after since, or starts
    then (valid_from), and not after today. A customer's or a batch's own price is not a shelf price."""
    since, today = _day(since), _day(today)
    out = set()
    for r in rows or []:
        if r.get("customer") or r.get("batch_no"):
            continue
        vf = _day(r.get("valid_from"))
        if vf and vf > today:
            continue
        touched = [x for x in (_day(r.get("creation")), _day(r.get("modified")), vf) if x]
        if any(since <= x <= today for x in touched):
            out.add(r["item_code"])
    return out
