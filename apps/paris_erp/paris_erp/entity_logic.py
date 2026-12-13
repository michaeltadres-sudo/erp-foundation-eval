"""H4 (D-112, D-069 / D-081): the rule that keeps an inter-entity pair of invoices equal on both books. Pure Python (no frappe), used by
paris_erp.entity and tested by tests/paris/test_h4_entity_logic.py.

ERPNext makes the counterpart (make_inter_company_purchase_invoice / make_inter_company_sales_invoice) but does not check on submit that it still
matches its origin: a purchase invoice in entity B made from entity A's sales invoice could be edited to another price, a larger quantity, extra
lines, or made twice, and A's receivable would then differ from B's payable."""
from datetime import datetime

PRICE_TOLERANCE = 0.01          # one cent: rounding of net_rate
QTY_TOLERANCE = 1e-6


def counterpart_line_problems(origin_rows, lines, already):
    """A purchase invoice made from a sales invoice (partial counterparts allowed).

    origin_rows: {sales invoice row name: {"item_code", "qty", "net_rate"}}
    lines: the counterpart's lines, each {"link": the sales invoice row it was made from (sales_invoice_item), "item_code", "qty", "net_rate"}
    already: {sales invoice row name: qty taken by the OTHER submitted counterparts}
    Returns the problems (empty = clean)."""
    problems = []
    taken = {k: float(v or 0) for k, v in (already or {}).items()}
    for i, ln in enumerate(lines, 1):
        link = ln.get("link")
        row = origin_rows.get(link) if link else None
        if row is None:
            problems.append(f"line {i} ({ln.get('item_code')}) is not a line of the origin invoice")
            continue
        if ln.get("item_code") != row.get("item_code"):
            problems.append(f"line {i}: item {ln.get('item_code')} is not the origin line's item {row.get('item_code')}")
        if abs(float(ln.get("net_rate") or 0) - float(row.get("net_rate") or 0)) > PRICE_TOLERANCE:
            problems.append(f"line {i} ({ln.get('item_code')}): price {float(ln.get('net_rate') or 0):.2f} differs from the origin's "
                            f"{float(row.get('net_rate') or 0):.2f}")
        qty = float(ln.get("qty") or 0)
        if qty <= 0:
            problems.append(f"line {i} ({ln.get('item_code')}): quantity {qty:g} is not positive")
            continue
        taken[link] = taken.get(link, 0.0) + qty
        if taken[link] > float(row.get("qty") or 0) + QTY_TOLERANCE:
            problems.append(f"line {i} ({ln.get('item_code')}): {taken[link]:g} taken in all of the origin line's {float(row.get('qty') or 0):g}")
    return problems


def _totals(lines):
    out = {}
    for ln in lines:
        q, a = out.get(ln.get("item_code"), (0.0, 0.0))
        out[ln.get("item_code")] = (q + float(ln.get("qty") or 0), a + float(ln.get("net_amount") or 0))
    return out


def one_to_one_problems(origin_lines, counterpart_lines):
    """A sales invoice made from a purchase invoice: the same items with the same quantities and net amounts (ERPNext maps it one to one)."""
    o, c = _totals(origin_lines), _totals(counterpart_lines)
    problems = []
    for item in sorted(set(o) | set(c), key=str):
        oq, oa = o.get(item, (0.0, 0.0))
        cq, ca = c.get(item, (0.0, 0.0))
        if abs(oq - cq) > QTY_TOLERANCE:
            problems.append(f"{item}: quantity {cq:g} against the origin's {oq:g}")
        if abs(oa - ca) > PRICE_TOLERANCE:
            problems.append(f"{item}: amount {ca:.2f} against the origin's {oa:.2f}")
    if not c:
        problems.append("no lines")
    return problems


def _when(v):
    if isinstance(v, datetime):
        return v
    s = str(v).strip()
    if "." in s:
        head, frac = s.split(".", 1)
        s = head + "." + (frac + "000000")[:6]
    return datetime.fromisoformat(s)


def made_from(counterpart_creation, origin_creation):
    """True when the counterpart is newer than the origin, i.e. it was made from it (ERPNext maps the counterpart from a submitted origin)."""
    return _when(counterpart_creation) > _when(origin_creation)


def _as_obj(v):
    if isinstance(v, str):
        s = v.strip()
        if s[:1] in "{[":
            import json
            try:
                return json.loads(s)
            except ValueError:
                return v
    return v


def companies_named(form):
    """The company names a whitelisted method's arguments carry: `company`, and `company` inside the JSON `args` / `filters`
    (dict, or a list of [field, op, value] / [doctype, field, op, value] filters with = or in)."""
    out = []

    def add(v):
        if isinstance(v, str) and v.strip():
            out.append(v.strip())
        elif isinstance(v, (list, tuple)):
            for x in v:
                add(x)

    form = form or {}
    add(form.get("company"))
    for key in ("args", "filters"):
        v = _as_obj(form.get(key))
        if isinstance(v, dict):
            add(_as_obj(v.get("company")))
        elif isinstance(v, list):
            for f in v:
                if isinstance(f, (list, tuple)) and len(f) >= 3:
                    field, op, val = (f[1], f[2], f[3]) if len(f) >= 4 else (f[0], f[1], f[2])
                    if field == "company" and str(op).lower() in ("=", "in"):
                        add(_as_obj(val))
    seen = []
    for c in out:
        if c not in seen:
            seen.append(c)
    return seen
