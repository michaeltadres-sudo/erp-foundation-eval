"""D-146 pricing by profit percentage, the pure part: the price from the cost, the choices, the plan of one receipt."""
import math

ROUNDINGS = (1, 5, 10)
MAX_PERCENT = 500


def check(percent, round_to):
    """(percent as float 0..500, rounding 1 / 5 / 10) or ValueError."""
    try:
        p = float(percent)
        r = int(round_to)
    except (TypeError, ValueError):
        raise ValueError("the percentage and the rounding are numbers") from None
    if not (0 <= p <= MAX_PERCENT) or math.isnan(p):
        raise ValueError(f"the percentage is from 0 to {MAX_PERCENT}")
    if r not in ROUNDINGS:
        raise ValueError("the rounding is 1, 5 or 10")
    return p, r


def price_for(cost, percent, round_to):
    """cost x (1 + percent), rounded UP to the rounding; None when the cost is not known (0 or less)."""
    cost = float(cost or 0)
    if cost <= 0:
        return None
    raw = round(cost * (1 + float(percent) / 100.0), 6)
    step = int(round_to)
    return float(math.ceil(raw / step - 1e-9) * step)


def plan(lines, current, percent, round_to):
    """lines: {item_code, qty, cost per piece}; current: {item_code: today's price}. One row per item: its weighted average cost on the
    receipt, today's price, the new price, and whether it changes."""
    tot = {}
    for ln in lines or []:
        q, c = float(ln.get("qty") or 0), float(ln.get("cost") or 0)
        t = tot.setdefault(ln["item_code"], [0.0, 0.0])
        if q > 0 and c > 0:
            t[0] += q
            t[1] += q * c
    rows = []
    for code, (q, v) in tot.items():
        cost = round(v / q, 4) if q > 0 else 0.0
        new = price_for(cost, percent, round_to)
        cur = current.get(code)
        rows.append({"item_code": code, "cost": round(cost, 2), "current_price": cur, "new_price": new,
                     "changes": new is not None and (cur is None or abs(float(cur) - new) > 0.005)})
    return rows
