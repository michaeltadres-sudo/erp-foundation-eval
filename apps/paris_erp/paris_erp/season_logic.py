"""F1 SEASONS (D-076; owner decision D-079): the pure rules, no Frappe. Season names are 'Summer YYYY' / 'Winter YYYY' (Arabic labels صيفي / شتوي + year).
The season of stock comes from the purchase line (docs/PARIS_FIFO_SUPPLIER_CLAIM_STUDY.md 6.2, P-09 rule 4); it is mandatory on every purchase invoice /
receipt line (D-079), defaulted from the item, and the buyer may change it. The owner can switch the rule off in PARIS Settings (season_required)."""
import re

TYPES = ("Summer", "Winter")
ARABIC = {"Summer": "صيفي", "Winter": "شتوي"}
NO_SEASON = "(no season)"
_NAME = re.compile(r"^(Summer|Winter) (20\d\d)$")


def parse_name(name):
    m = _NAME.match(name) if isinstance(name, str) else None
    if not m:
        raise ValueError("A season is named 'Summer YYYY' or 'Winter YYYY' (year 2000-2099)")
    return m.group(1), int(m.group(2))


def make_name(season_type, year):
    if season_type not in TYPES:
        raise ValueError("Season type must be Summer or Winter")
    return f"{season_type} {int(year)}"


def arabic_label(name):
    t, y = parse_name(name)
    return f"{ARABIC[t]} {y}"


def check_master(name, season_type, year, start, end):
    t, y = parse_name(name)
    if season_type != t or int(year or 0) != y:
        raise ValueError("Type and year must match the season name")
    if not start or not end:
        raise ValueError("Start and end dates are required")
    if str(end) < str(start):
        raise ValueError("End date is before the start date")


def _blank(v):
    return v is None or not str(v).strip()


def apply_defaults(rows, item_seasons):
    """Fill an empty season from the item's season; a typed season is kept. Returns the number of lines filled."""
    n = 0
    for r in rows:
        if _blank(r.get("paris_season")) and not _blank(item_seasons.get(r.get("item_code"))):
            r["paris_season"] = item_seasons[r["item_code"]]
            n += 1
    return n


def missing_rows(rows):
    return [r.get("idx") for r in rows if r.get("item_code") and _blank(r.get("paris_season"))]


def is_required(setting):
    """No stored value means the owner decision D-079 applies: mandatory."""
    return True if setting is None or setting == "" else bool(int(setting))


def required_from_singles(rows):
    """B2 (RF1): `rows` is the result of `select value from tabSingles ...`. No row, NULL or empty = never stored = mandatory (D-079); Frappe's cast would read it as 0."""
    if not rows or rows[0][0] in (None, ""):
        return True
    return bool(int(rows[0][0]))


def check_lines(rows, required, disabled=()):
    miss = missing_rows(rows) if required else []
    if miss:
        raise ValueError("Season is required on every purchase line; missing on row(s) " + ", ".join(str(i) for i in miss))
    bad = [str(r.get("idx")) for r in rows if not _blank(r.get("paris_season")) and r.get("paris_season") in set(disabled)]
    if bad:
        raise ValueError("The season of row(s) " + ", ".join(bad) + " is disabled")


def item_season_updates(lines, item_seasons):
    """M3 (RF1): the season typed on a purchase line becomes the item's season when the item has none (the first line of an item wins).
    Returns ({item: season}, [(item, season_now_on_item, other_line_season)]); a different season is a conflict to report, never an overwrite."""
    upd, conflicts = {}, []
    for r in lines:
        it, se = r.get("item_code"), r.get("paris_season")
        if not it or _blank(se):
            continue
        cur = item_seasons.get(it) if not _blank(item_seasons.get(it)) else upd.get(it)
        if _blank(cur):
            upd[it] = se
        elif cur != se:
            conflicts.append((it, cur, se))
    return upd, conflicts


def sell_through(sold, stock):
    total = (sold or 0) + (stock or 0)
    return round(100.0 * sold / total, 2) if total > 0 else 0.0


def build_report(sales, stock):
    agg = {}
    for s in sales:
        r = agg.setdefault((s.get("season") or NO_SEASON, s.get("item_group")), {"sold_qty": 0, "sales_amount": 0.0, "stock_qty": 0, "stock_value": 0.0})
        r["sold_qty"] += s.get("qty") or 0
        r["sales_amount"] = round(r["sales_amount"] + (s.get("amount") or 0), 2)
    for s in stock:
        r = agg.setdefault((s.get("season") or NO_SEASON, s.get("item_group")), {"sold_qty": 0, "sales_amount": 0.0, "stock_qty": 0, "stock_value": 0.0})
        r["stock_qty"] += s.get("qty") or 0
        r["stock_value"] = round(r["stock_value"] + (s.get("value") or 0), 2)
    return [{"season": k[0], "item_group": k[1], **v, "sell_through_pct": sell_through(v["sold_qty"], v["stock_qty"])} for k, v in sorted(agg.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1])))]


def columns(with_cost):
    c = [{"fieldname": "season", "label": "Season", "fieldtype": "Link", "options": "PARIS Season", "width": 140},
         {"fieldname": "item_group", "label": "Item Group", "fieldtype": "Link", "options": "Item Group", "width": 160},
         {"fieldname": "sold_qty", "label": "Sold Qty", "fieldtype": "Float", "width": 100},
         {"fieldname": "sales_amount", "label": "Sales Amount", "fieldtype": "Currency", "width": 120},
         {"fieldname": "stock_qty", "label": "Stock Qty", "fieldtype": "Float", "width": 100},
         {"fieldname": "sell_through_pct", "label": "Sell-through %", "fieldtype": "Percent", "width": 110}]
    if with_cost:
        c.append({"fieldname": "stock_value", "label": "Stock Value", "fieldtype": "Currency", "width": 120})
    return c
