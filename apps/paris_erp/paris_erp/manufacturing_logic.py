"""MFG-TRIAL: pure helpers for one model's bill of materials with the owner's piece rates as its stage labour (no Frappe import)."""

import math

MAX_LINES = 100
MAX_QTY = 100000.0


def _r(x):
    return round(float(x or 0) + 0.0, 2)


def _rate(rates, operation, item, mon):
    def latest(cands):
        ok = [r for r in cands if str(r["from_month"]) <= mon]
        return float(max(ok, key=lambda r: str(r["from_month"]))["rate"]) if ok else None
    own = latest([r for r in rates or [] if r["operation"] == operation and item and r.get("item") == item])
    return own if own is not None else latest([r for r in rates or [] if r["operation"] == operation and not r.get("item")])


def piece_operations(rates, operations, item, mon):
    """(stages with their rate, stages with no rate). One row per stage, in order, a stage once; the rate is the month's: the model's own,
    else the stage's (as the pay sheet). Their sum is the BOM's labour per piece (ERPNext's operating cost per BOM quantity)."""
    rows, missing, seen = [], [], set()
    for op in operations or []:
        if op in seen:
            continue
        seen.add(op)
        rate = _rate(rates, op, item, mon)
        if rate is None:
            missing.append(op)
            continue
        rows.append({"operation": op, "cost_per_unit": rate})
    return rows, missing


def cost_per_piece(materials, operations):
    m = _r(sum(float(x.get("qty") or 0) * float(x.get("rate") or 0) for x in materials or []))
    lab = _r(sum(float(x.get("cost_per_unit") or 0) for x in operations or []))
    return {"materials": m, "labour": lab, "total": _r(m + lab)}


def materials_problem(lines):
    if not isinstance(lines, list) or not lines or len(lines) > MAX_LINES:
        return "BAD_PAYLOAD"
    for x in lines:
        if not isinstance(x, dict) or not isinstance(x.get("item_code"), str) or not x["item_code"].strip():
            return "BAD_PAYLOAD"
        try:
            q = float(x.get("qty"))
        except (TypeError, ValueError):
            return "BAD_PAYLOAD"
        if not math.isfinite(q) or not 0 < q <= MAX_QTY:
            return "BAD_PAYLOAD"
    return None
