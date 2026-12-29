"""D-146 automatic promotions at the till, the pure part: which promotion applies to an item, its price, and the rules of a change."""
import datetime as _dt

MIN_PERCENT, MAX_PERCENT = 1, 90
MAX_DAYS = 92
LOCKED = ("percent", "items", "groups", "all_items", "branch", "valid_from", "enabled")


def _day(v):
    if v in (None, ""):
        return None
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    return _dt.date.fromisoformat(str(v)[:10])


def started(p, today):
    return _day(p.get("valid_from")) is not None and _day(p.get("valid_from")) <= _day(today)


def active(p, day, branch):
    d = _day(day)
    return bool(int(p.get("enabled") or 0)) and _day(p["valid_from"]) <= d <= _day(p["valid_until"]) and (not p.get("branch") or p["branch"] == branch)


def matches(p, code, template, groups):
    """groups: the item's group and every group above it."""
    if int(p.get("all_items") or 0):
        return True
    items = set(p.get("items") or [])
    return code in items or (template is not None and template in items) or bool(set(p.get("groups") or []) & set(groups or ()))


def best(promos, code, template, groups, day, branch):
    """The one promotion of an item: the biggest of those that apply (never added together); a tie goes to the older one (made first)."""
    hits = [p for p in promos or [] if active(p, day, branch) and matches(p, code, template, groups)]
    return min(hits, key=lambda p: (-float(p["percent"]), str(p.get("creation") or ""), str(p["name"])), default=None)


def price(regular, percent):
    """The promotion price per piece: money(regular x (1 - %)), as a cashier percentage is priced."""
    return round(float(regular) * (1 - float(percent) / 100.0) + 1e-9, 2)


def _norm(p):
    return {"percent": round(float(p.get("percent") or 0), 4), "items": sorted(set(p.get("items") or [])), "groups": sorted(set(p.get("groups") or [])),
            "all_items": int(p.get("all_items") or 0), "branch": p.get("branch") or None, "valid_from": _day(p.get("valid_from")),
            "enabled": int(p.get("enabled") or 0)}


def problems(new, before, today):
    """The codes that refuse a change (an empty list = allowed). before: the promotion as saved, None for a new one."""
    today = _day(today)
    out = []
    if before is not None and started(before, today):
        a, b = _norm(new), _norm(before)
        if any(a[k] != b[k] for k in LOCKED):
            return ["PROMO_LOCKED"]
        if _day(new.get("valid_until")) < today:
            return ["PROMO_PAST"]
        if (_day(new.get("valid_until")) - _day(before.get("valid_from"))).days + 1 > MAX_DAYS:
            return ["PROMO_TOO_LONG"]
        return []
    pct = float(new.get("percent") or 0)
    if not (MIN_PERCENT <= pct <= MAX_PERCENT):
        out.append("PROMO_PERCENT")
    if not (int(new.get("all_items") or 0) or new.get("items") or new.get("groups")):
        out.append("PROMO_NOTHING")
    vf, vu = _day(new.get("valid_from")), _day(new.get("valid_until"))
    if vf is None or vu is None or vu < vf:
        out.append("PROMO_DAYS")
    elif vf < today:
        out.append("PROMO_PAST")
    elif (vu - vf).days + 1 > MAX_DAYS:
        out.append("PROMO_TOO_LONG")
    return out
