You are an independent senior reviewer (Frappe 16 / ERPNext 16 and application security). Review ONE feature of a custom Frappe app, "paris_erp", for a chain of clothing shops in Egypt. Only test data exists; nothing is live.

Feature: F24 "Weekly gross margin" (owner-only margin report). Everything you need is below: the feature description (acceptance criteria), then the full code of the feature. The app never changes ERPNext/Frappe core; Frappe has_permission hooks can only deny; Administrator skips hooks; "D-036" means: once an owner is designated, Administrator and a System Manager who is not an accountant must never see company figures.

What to check, and report ONLY real problems you can point to in the code:
1. Data leak: can anyone other than the owner (or a person the owner granted MARGIN-VIEW) get margin, cost or sales figures from this feature? Think of: cashier, branch manager (even with a Grant), plain user, accountant without a Grant, a one-branch Grant reading another branch or the chain total, Guest, Administrator / System Manager after D-036, error messages or alerts that carry figures, the WhatsApp queue text, the weekly alert.
2. Wrong figures: margin, cost (FIFO from the stock ledger), returns, invoice discounts, unknown cost, cancelled invoices, the period edges (Saturday–Friday week, month to date), the comparison with the previous period, the branch filter, the flags (loss, sold below cost, below the minimum).
3. The owner's minimum-margin setting: can anyone but the owner change it, or change it without a reason and a log?
4. Robustness: bad arguments, very large requests, anything that writes data while reading, the Saturday job running twice.
5. Anything in the "Known limits" section that is really a bug.

Output format (strict). For each finding:
- Claim N: one line title
- Severity: security / money-or-stock correctness / minor
- File and function (and line if you can)
- What goes wrong, concretely
- How to reproduce it: which user, which call (method name and arguments), what they get, what they should get
If you find nothing in a category, say "None found" for it. Do not suggest style changes. Do not invent code that is not shown. If something depends on code that is not shown, say "depends on <name>, not shown" instead of guessing.

=====================================================================

===== FILE: docs/features/F24.md =====
```
# F24 Weekly gross margin / هامش الربح الأسبوعي (D-085)

Built by Claude Duet on `paris-f-margin`, from `paris-audit` d51a473. Test site only, fake data only.
Code: `apps/paris_erp/paris_erp/margin.py` (Frappe side) and `margin_logic.py` (pure rules, no Frappe). D-097 helper `permission_rules.py`
+ doctype PARIS Permission Rule copied byte-identical from `paris-f-cheques`. Nothing here changes a price, a stock movement or any document.

## What it does
- **Gross margin** (مجمل الربح) = sales net of returns and discounts (the invoice lines' net amounts, tax excluded; an invoice discount is
  spread over its lines by ERPNext) minus their **FIFO cost**: the stock ledger value of each sold line (ERPNext's FIFO valuation; a return puts
  its cost back), else the line's incoming rate, else **unknown**. A line with unknown cost stays in the sales but out of the margin and its %;
  it is shown apart (`uncosted_sales`, note `UNCOSTED_SALES`) so it can never make a margin look better. Never `Item.valuation_rate`.
- **Grouped by** (`dimension`): الصنف item, الفئة category (item group), المورد supplier (the item's default supplier, else the supplier of its
  latest submitted purchase receipt / invoice), الموسم season, الفرع branch (the line's warehouse = the POS Profile's warehouse), البائع salesperson.
- **Periods** (`period`): هذا الأسبوع `week` (Saturday to today) against the same days of last week; الأسبوع الماضي `last_week` (last full
  Saturday–Friday week) against the week before; من أول الشهر `mtd` (1st to today) against the same days of last month (clipped to its last day).
  `ref_date` picks another day. Each row: sales, cost, margin, margin %, qty, last period's sales / margin / %, the change.
- **Flags**: بخسارة `LOSS` (margin below 0), قطع بيعت تحت التكلفة `LOSS_SALES` (at least one piece sold below its cost),
  تحت الحد الأدنى للهامش `BELOW_MIN` (margin % below the owner's minimum). `flagged` lists the flagged **items** whatever the grouping.
- **Sorting** (`sort`): `sales` (largest first), `margin` (largest first), `margin_pct` (weakest first), `change` (biggest drop first). There is
  no sort or filter by cost itself.
- **Weekly alert**: Saturday 07:00 (cron `0 7 * * 6`) the last full week is computed chain-wide; when items are flagged the owner gets one desk
  alert and one WhatsApp message queued **Pending** (never sent), once per week (`margin_weekly` audit row). Both carry **no figure and no item**
  (the WhatsApp queue table is readable by other roles; D-036).

## How Michael uses it from his phone
1. Saturday morning the alert says «هامش الربح الأسبوعي ... جاهز، وفيه أصناف بخسارة أو تحت الحد الأدنى للهامش».
2. He opens the screen (API `paris_erp.margin.get_margin`; the Arabic labels come in `labels`): picks الفترة (هذا الأسبوع / الأسبوع الماضي /
   من أول الشهر), يعرض حسب (الصنف / الفئة / المورد / الموسم / الفرع / البائع) and optionally one الفرع.
3. Each line: صافي المبيعات، التكلفة، مجمل الربح، نسبة الهامش ٪، ربح الفترة السابقة، الفرق; red marks بخسارة / قطع بيعت تحت التكلفة /
   تحت الحد الأدنى للهامش. «أصناف تحتاج مراجعة» lists the flagged items.
4. He sets his minimum margin once in PARIS Settings › «الحد الأدنى للهامش ٪».
(The phone screen itself is part of the mobile owner screens, not built here; the API returns everything it needs.)

## Settings (PARIS Settings, permission level 1, owner only)
| Field | Default | Range |
|---|---|---|
| `margin_min_percent` الحد الأدنى للهامش ٪ | 0 = off (only losses are flagged) | 0–100 |

A change needs a fresh reason and is logged before / after (`limit_change`, limits.py); only the owner; once an owner is designated and the
access guard enforces: his own session (no API key) and step-up. Refused attempts are logged (`control_change_refused`).

## Who may do what (D-097)
| Action | Default | Owner can change per person |
|---|---|---|
| `MARGIN-VIEW` see the margin | **owner only** | Grant / Ask / Block, for every branch or one branch |

Fixed (never configurable): the owner always sees everything. A PARIS cashier or branch manager **never**, even with a Grant (purchase cost is
not shown to branch staff: RA-15 / D-095 (2) / D-099). A person who reads no purchase cost (`cost_guard.sees_cost`: owner + back-office cost
roles) never, even with a Grant (a margin reveals the cost). Guest never. Administrator and a non-owner System Manager who is no accountant,
once an owner is designated: `[COMPANY_FIGURES]` (D-036), even with a Grant. A Grant for one branch shows that branch only and only its totals;
another branch is `[NOT_ALLOWED]`; a Block for a branch beats a general Ask. Ask: `[ASK_OWNER]`, logged and the owner alerted. Refusals carry
no figure. Per D-095 (2) the owner was to open cost and profit per manager; Michael decided not to make cost visibility per person now
("مش دلوقتي"), so branch managers stay closed and no per-person cost switch was added.

## Merge points
- Season: `Item.paris_season` (paris-f-seasons). Salesperson: `Sales Invoice Item.paris_sales_person` (F5, paris-f-salesteam). Read only when
  the field exists (feature detection); on this base both answer the note `DIMENSION_NOT_AVAILABLE` (all rows under «غير محدد»).
- `permission_rules.py` / PARIS Permission Rule: identical copies on many feature branches; keep one.
- hooks.py: `PARIS Settings` validate list and `after_request.insert(0, flush_asks)` are added by several features: keep one `flush_asks`.
- install.ensure_settings_default: merges `margin_logic.DEFAULTS` (other features add their own defaults on the same line).

## Tests
- Pure: `tests/paris/test_margin_logic.py` (30): periods, arguments, minimum margin range, cost of a line, returns and discounts, unknown cost,
  every dimension, flags, item flags whatever the grouping, comparison, sorting, limit, alert without figures, Arabic labels.
- Runtime: `tests/paris/f24_runtime_attacks.py` (paris-features): real purchase receipts / sales / invoice discount / return / sale below cost;
  per item, branch, supplier, category, month to date, last full week; nothing written by reading; arguments; the owner minimum (owner only,
  range, logged, applied); scope (cashier, managers, plain user, accountant refused by default with no figure in the message; a Grant does not
  open it to branch staff or to a plain user; accountant Grant chain / one-branch Grant; Ask; Block beats Ask); weekly alert; D-036.

## Known limits
- Week = Saturday–Friday (Egyptian retail week); a constant, not a setting.
- All companies together (no company filter); BELLA (D-081) separation would need a company filter.
- Supplier = item default supplier or latest purchase, not the supplier of the FIFO lot actually sold.
- Sales delivered by a separate Delivery Note (update_stock off) have their cost only if ERPNext set the line's incoming rate; else uncosted.
- POS Invoice (not used by PARIS; the cashier makes Sales Invoices) is not read.
- Lines are filtered by branch in Python after one date-range query (fine for a few shops; an index-backed filter if it grows).
```

===== FILE: apps/paris_erp/paris_erp/margin_logic.py =====
```
"""F24 WEEKLY GROSS MARGIN (owner decision D-085): the pure rules, no Frappe (margin.py is the Frappe side).

Gross margin = sales net of returns and discounts (the lines' net amounts, tax excluded) minus their cost (FIFO: the stock ledger value of the
line; else the line's incoming rate x quantity; else unknown). A line whose cost is unknown stays in the sales but out of the margin and its %
(shown apart as uncosted_sales), so it can never make a margin look better than it is.
Periods: the week runs Saturday to Friday; "week" = this week to the reference day against the same days of the week before; "last_week" =
the last full week against the one before; "mtd" = the month to the reference day against the same days of the month before (clipped to that
month's last day). Flags per row: LOSS (margin below 0), LOSS_SALES (at least one piece sold below its cost), BELOW_MIN (margin % below the
owner's minimum; 0 = off). The item flags (flagged) are listed whatever dimension the screen groups by."""
import calendar
import datetime as dt

WEEK_START = 5                 # Saturday (Python: Monday = 0)
DIMENSIONS = ("item", "item_group", "supplier", "season", "branch", "sales_person")
DIM_FIELD = {"item": "item_code", "item_group": "item_group", "supplier": "supplier", "season": "season", "branch": "branch",
             "sales_person": "sales_person"}
PERIODS = ("week", "last_week", "mtd")
SORTS = ("sales", "margin", "margin_pct", "change")
THRESHOLD_FIELD = "margin_min_percent"
DEFAULTS = {THRESHOLD_FIELD: 0}
EPS = 0.005

LABELS_AR = {
    "title": "هامش الربح الأسبوعي", "week": "هذا الأسبوع", "last_week": "الأسبوع الماضي", "mtd": "من أول الشهر",
    "item": "الصنف", "item_group": "الفئة", "supplier": "المورد", "season": "الموسم", "branch": "الفرع", "sales_person": "البائع",
    "sales": "صافي المبيعات", "cost": "التكلفة", "margin": "مجمل الربح", "margin_pct": "نسبة الهامش ٪", "qty": "الكمية",
    "prev_margin": "ربح الفترة السابقة", "margin_change": "الفرق", "pct_change": "فرق النسبة",
    "uncosted_sales": "مبيعات بدون تكلفة معروفة", "LOSS": "بخسارة", "LOSS_SALES": "قطع بيعت تحت التكلفة",
    "BELOW_MIN": "تحت الحد الأدنى للهامش", "threshold": "الحد الأدنى للهامش ٪", "flagged": "أصناف تحتاج مراجعة",
    "none": "(غير محدد)",
}


def scalar_arg(v):
    if v is None:
        return None
    if isinstance(v, (list, tuple, dict, set)):
        raise ValueError("not plain text")
    s = str(v).strip()
    return s or None


def check_dimension(v):
    v = scalar_arg(v) or "item"
    if v not in DIMENSIONS:
        raise ValueError(f"dimension must be one of {', '.join(DIMENSIONS)}")
    return v


def check_sort(v):
    v = scalar_arg(v) or "sales"
    if v not in SORTS:
        raise ValueError(f"sort must be one of {', '.join(SORTS)}")
    return v


def norm_threshold(v):
    if v in (None, ""):
        return 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError("the minimum margin is a number from 0 to 100") from None
    if f < 0 or f > 100:
        raise ValueError("the minimum margin is a number from 0 to 100")
    return f


# ---------------------------------------------------------------- periods
def week_start(d):
    return d - dt.timedelta(days=(d.weekday() - WEEK_START) % 7)


def _same_day_prev_month(d):
    y, m = (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)
    first = dt.date(y, m, 1)
    return first, dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def periods(kind, ref):
    if kind == "week":
        ws = week_start(ref)
        return {"current": (ws, ref), "previous": (ws - dt.timedelta(days=7), ref - dt.timedelta(days=7))}
    if kind == "last_week":
        ws = week_start(ref) - dt.timedelta(days=7)
        return {"current": (ws, ws + dt.timedelta(days=6)), "previous": (ws - dt.timedelta(days=7), ws - dt.timedelta(days=1))}
    if kind == "mtd":
        return {"current": (ref.replace(day=1), ref), "previous": _same_day_prev_month(ref)}
    raise ValueError(f"period must be one of {', '.join(PERIODS)}")


# ---------------------------------------------------------------- lines
def line_cost(row):
    """The FIFO cost of one invoice line: minus its stock ledger value (a sale takes value out, a return puts it back); else the line's
    incoming rate x quantity; else None (unknown)."""
    if row.get("sle_value") is not None:
        return -float(row["sle_value"])
    rate = float(row.get("incoming_rate") or 0)
    if rate > 0:
        return rate * float(row.get("qty") or 0)
    return None


def _r(v):
    return None if v is None else round(v, 2)


def _aggregate(lines, field):
    out = {}
    for ln in lines:
        key = ln.get(field) or ""
        a = out.setdefault(key, {"key": key, "sales": 0.0, "costed_sales": 0.0, "cost": 0.0, "qty": 0.0, "loss_lines": 0, "lines": 0})
        net = float(ln.get("net") or 0)
        a["sales"] += net
        a["qty"] += float(ln.get("qty") or 0)
        a["lines"] += 1
        cost = ln.get("cost")
        if cost is None:
            continue
        a["costed_sales"] += net
        a["cost"] += float(cost)
        if not ln.get("is_return") and net < float(cost) - EPS:
            a["loss_lines"] += 1
    return out


def _finish(a, threshold):
    margin = a["costed_sales"] - a["cost"]
    pct = (margin / a["costed_sales"] * 100) if a["costed_sales"] > EPS else None
    flags = []
    if a["lines"] and margin < -EPS:
        flags.append("LOSS")
    if a["loss_lines"]:
        flags.append("LOSS_SALES")
    if threshold > 0 and pct is not None and pct < threshold - 1e-9:
        flags.append("BELOW_MIN")
    return {"key": a["key"], "sales": _r(a["sales"]), "costed_sales": _r(a["costed_sales"]), "uncosted_sales": _r(a["sales"] - a["costed_sales"]),
            "cost": _r(a["cost"]), "margin": _r(margin), "margin_pct": _r(pct), "qty": _r(a["qty"]), "loss_lines": a["loss_lines"], "flags": flags}


def _totals(aggs, threshold):
    t = {"key": None, "sales": 0.0, "costed_sales": 0.0, "cost": 0.0, "qty": 0.0, "loss_lines": 0, "lines": 0}
    for a in aggs.values():
        for k in ("sales", "costed_sales", "cost", "qty", "loss_lines", "lines"):
            t[k] += a[k]
    out = _finish(t, threshold)
    out.pop("key")
    return out


def _sort_key(sort):
    if sort == "margin":
        return lambda r: (-(r["margin"] or 0), str(r["key"]))
    if sort == "margin_pct":
        return lambda r: (r["margin_pct"] is None, r["margin_pct"] if r["margin_pct"] is not None else 0, str(r["key"]))
    if sort == "change":
        return lambda r: (r["margin_change"] is None, r["margin_change"] if r["margin_change"] is not None else 0, str(r["key"]))
    return lambda r: (-(r["sales"] or 0), str(r["key"]))


def report(cur_lines, prev_lines, dimension, threshold, sort="sales", limit=200):
    field = DIM_FIELD[check_dimension(dimension)]
    threshold = norm_threshold(threshold)
    cur, prev = _aggregate(cur_lines, field), _aggregate(prev_lines, field)
    rows = []
    for key in sorted(set(cur) | set(prev), key=str):
        r = _finish(cur.get(key) or {"key": key, "sales": 0.0, "costed_sales": 0.0, "cost": 0.0, "qty": 0.0, "loss_lines": 0, "lines": 0}, threshold)
        p = _finish(prev[key], threshold) if key in prev else None
        r["prev_sales"] = p["sales"] if p else None
        r["prev_margin"] = p["margin"] if p else None
        r["prev_margin_pct"] = p["margin_pct"] if p else None
        r["margin_change"] = _r(r["margin"] - p["margin"]) if p else None
        r["pct_change"] = _r(r["margin_pct"] - p["margin_pct"]) if p and r["margin_pct"] is not None and p["margin_pct"] is not None else None
        rows.append(r)
    rows.sort(key=_sort_key(check_sort(sort)))
    items = _aggregate(cur_lines, "item_code")
    flagged = []
    for key in sorted(items, key=str):
        f = _finish(items[key], threshold)
        if f["flags"]:
            flagged.append({"item_code": key, "sales": f["sales"], "margin": f["margin"], "margin_pct": f["margin_pct"], "flags": f["flags"]})
    flagged.sort(key=lambda r: (r["margin"] or 0, r["item_code"]))
    return {"rows": rows[:max(int(limit or 0), 0)] if limit else rows, "row_count": len(rows), "totals": _totals(cur, threshold),
            "prev_totals": _totals(prev, threshold), "flagged": flagged}


def owner_message(week_label):
    """The owner's weekly alert: no figure at all (the WhatsApp queue is readable by other roles, D-036)."""
    return f"PARIS - هامش الربح الأسبوعي للأسبوع الذي بدأ {week_label} جاهز، وفيه أصناف بخسارة أو تحت الحد الأدنى للهامش. افتح شاشة هامش الربح."
```

===== FILE: apps/paris_erp/paris_erp/margin.py =====
```
"""F24 WEEKLY GROSS MARGIN / هامش الربح الأسبوعي (owner decision D-085). The rules are in margin_logic.py; this is the Frappe side.

- get_margin (read only): gross margin = sales net of returns and discounts minus FIFO cost, grouped per item, category, supplier, season,
  branch or salesperson, for this week / the last full week / the month to date, each against the same days of the period before; with the
  rows flagged LOSS / LOSS_SALES / BELOW_MIN (the owner's minimum margin %) and the list of flagged items. Sales are submitted Sales Invoices
  (the PARIS cashier makes Sales Invoices with update_stock); the cost of a line is its stock ledger value (FIFO under ERPNext's FIFO valuation),
  else the line's incoming rate, else unknown (kept out of the margin, shown as uncosted_sales). Branch = the line's warehouse (the POS
  Profile's warehouse, branch.py). Supplier = the item's default supplier, else the supplier of its latest submitted purchase. Season and
  salesperson come from other features (Item.paris_season on paris-f-seasons, Sales Invoice Item.paris_sales_person on F5): read only when
  the field exists on the site, else the dimension answers with the note DIMENSION_NOT_AVAILABLE.
  Nothing here writes a document, a price or a stock movement.
- scheduled_weekly: Saturday 07:00, the last full week; when it has flagged items the owner gets one desk alert and one WhatsApp message queued
  Pending (never sent here), once per week; both carry no figure (the queue table is readable by other roles, D-036).

Who (D-097, permission_rules): action MARGIN-VIEW, DEFAULT = nobody: the owner only. The owner may Grant / Ask / Block it per person, for
every branch or one branch (a branch rule shows that branch only; never the chain totals). Fixed (not configurable, RA-15 / D-036 / D-099):
Guest; Administrator and a non-owner System Manager who is no accountant once an owner is designated ([COMPANY_FIGURES]); a PARIS cashier or
branch manager even with a Grant (purchase cost is never shown to branch staff); anybody who is not a purchase-cost reader (cost_guard.sees_cost)
even with a Grant. A refusal carries no figure. The minimum margin is the owner's setting (PARIS Settings, permission level 1, fresh reason,
logged before / after, his own session and step-up once designated)."""
import frappe
from frappe import _
from frappe.utils import cstr, flt, getdate, nowdate

from paris_erp import branch as B
from paris_erp import margin_logic as L
from paris_erp import permission_rules as PR
from paris_erp import settings_read

ACTION = "MARGIN-VIEW"
DEFAULT_ROLES = ()                      # owner only by default (D-085)
CASHIER_ROLE = "PARIS Cashier"
WEEKLY_EVENT = "margin_weekly"


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


# ---------------------------------------------------------------- who
def _fixed_out(user):
    from paris_erp import blind
    from paris_erp.cost_guard import STAFF_ROLES, sees_cost

    if not user or user == "Guest":
        return "NOT_ALLOWED"
    if blind.owner_only_figures(user):
        return "COMPANY_FIGURES"
    if user == "Administrator":
        return "NOT_ALLOWED"
    roles = set(frappe.get_roles(user))
    if roles & (set(STAFF_ROLES) | {CASHIER_ROLE}):
        return "NOT_ALLOWED"                 # RA-15 / D-099: branch staff never see purchase cost, whatever their rule
    if not sees_cost(user):
        return "NOT_ALLOWED"                 # RA-15: a margin shows the cost (sales - margin); only purchase-cost readers
    return None


def branches():
    """The branches: the warehouses of the enabled POS Profiles (branch.py's definition)."""
    return sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})


def viewer(user=None):
    """{"owner", "chain", "branches", "fixed", "per_branch", "decision"}."""
    user = user or frappe.session.user
    if _is_owner(user):
        return {"owner": True, "chain": True, "branches": set(), "fixed": None, "per_branch": {}, "decision": "Grant"}
    fixed = _fixed_out(user)
    if fixed:
        return {"owner": False, "chain": False, "branches": set(), "fixed": fixed, "per_branch": {}, "decision": "Block"}
    d = PR.decide(user, ACTION, DEFAULT_ROLES)
    if d == "Grant" and not B.is_restricted(user):
        return {"owner": False, "chain": True, "branches": set(), "fixed": None, "per_branch": {}, "decision": d}
    mine = set(B.user_branches(user)) if B.is_restricted(user) else None
    per = {b: PR.decide(user, ACTION, DEFAULT_ROLES, branch=b) for b in branches() if mine is None or b in mine}
    allowed = {b for b, x in per.items() if x == "Grant"}
    return {"owner": False, "chain": False, "branches": allowed, "fixed": None, "per_branch": per,
            "decision": "Grant" if allowed else ("Ask" if "Ask" in per.values() or d == "Ask" else "Block")}


def has_permission(what, branch=None):
    """The gate of every whitelisted call here. Refuses (PermissionError, no figure in the message) with [COMPANY_FIGURES] (D-036),
    [NOT_ALLOWED] (fixed rules, Block, a branch that is not his) or [ASK_OWNER] (Ask: logged, the owner alerted)."""
    v = viewer(frappe.session.user)
    if v["fixed"] == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: the company's margin figures are the owner's (D-036).").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["fixed"]:
        frappe.throw(_("[NOT_ALLOWED] {0}: you do not have this permission.").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["chain"]:
        return v
    if v["branches"] and (branch is None or branch in v["branches"]):
        return v
    if branch and branch not in v["per_branch"]:
        frappe.throw(_("[NOT_ALLOWED] {0}: this branch is not one of yours.").format(what), frappe.PermissionError, title=_("PARIS"))
    at = branch or None             # a branch asked for: that branch's own rule decides (a Block for it beats a general Ask)
    if at is None and v["decision"] == "Ask":
        at = next((b for b, x in sorted(v["per_branch"].items()) if x == "Ask"), None)
    PR.require(ACTION, DEFAULT_ROLES, what, branch=at)        # Ask: [ASK_OWNER], logged, the owner alerted; Block: [NOT_ALLOWED]
    frappe.throw(_("[NOT_ALLOWED] {0}: this branch is not one of yours.").format(what), frappe.PermissionError, title=_("PARIS"))


# ---------------------------------------------------------------- the owner's setting
def threshold():
    try:
        return L.norm_threshold(settings_read.raw(L.THRESHOLD_FIELD))
    except ValueError:
        return 0.0


def validate_settings(doc, method=None):
    """PARIS Settings validate: the minimum margin is the owner's alone (fresh reason, logged before and after through limits.py), with his own
    session and step-up once an owner is designated and the access guard enforces."""
    from paris_erp import limits

    if limits._skip():
        return
    f = L.THRESHOLD_FIELD
    if doc.get(f) in (None, ""):
        doc.set(f, L.DEFAULTS[f])
    stored = settings_read.raw(f)
    a = flt(L.DEFAULTS[f] if stored in (None, "") else stored)
    if abs(a - flt(doc.get(f))) <= 1e-9:
        return
    if not _is_owner(frappe.session.user):
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", "PARIS Settings", "PARIS Settings", reason="margin minimum",
                        details={"control": "minimum margin", "fields": f, "user": frappe.session.user})
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the minimum margin."), frappe.PermissionError, title=_("PARIS"))
    from paris_erp import access_control as AC
    from paris_erp import audit_log, stepup
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the minimum margin", why="owner session required")
        if audit_log.auth_method() != "bench" and stepup.needed():
            AC._refuse_direct("AC-STEPUP", "change of the minimum margin", why="step-up required")
    try:
        L.norm_threshold(doc.get(f))
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_("PARIS"))
    changed = {f: [a, flt(doc.get(f))]}
    info = doc.flags.get("paris_limit_change")
    if info:
        info["changes"].update(changed)
    else:
        before = doc.get_doc_before_save() or frappe._dict({limits.SETTINGS_REASON: settings_read.raw(limits.SETTINGS_REASON)})
        limits._require(doc, limits.SETTINGS_REASON, changed, before, False, "PARIS Settings")


# ---------------------------------------------------------------- the data (read only)
def _chunks(seq, n=500):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield tuple(seq[i:i + n])


def _has_field(doctype, field):
    try:
        return bool(frappe.get_meta(doctype).has_field(field))
    except Exception:  # noqa: BLE001
        return False


def _suppliers(codes):
    out = {}
    for part in _chunks(codes):
        for r in frappe.db.sql("""select parent, default_supplier from `tabItem Default`
                                  where parenttype = 'Item' and parent in %(c)s and ifnull(default_supplier, '') != ''
                                  order by idx""", {"c": part}, as_dict=True):
            out.setdefault(r.parent, r.default_supplier)
    left = [c for c in codes if c not in out]
    for part in _chunks(left):
        rows = frappe.db.sql("""select i.item_code, p.supplier, p.posting_date, p.posting_time from `tabPurchase Receipt Item` i
                                join `tabPurchase Receipt` p on p.name = i.parent where p.docstatus = 1 and i.item_code in %(c)s""", {"c": part}, as_dict=True)
        rows += frappe.db.sql("""select i.item_code, p.supplier, p.posting_date, p.posting_time from `tabPurchase Invoice Item` i
                                 join `tabPurchase Invoice` p on p.name = i.parent where p.docstatus = 1 and i.item_code in %(c)s""", {"c": part}, as_dict=True)
        latest = {}
        for r in rows:
            k = (cstr(r.posting_date), cstr(r.posting_time))
            if r.item_code not in latest or k > latest[r.item_code][0]:
                latest[r.item_code] = (k, r.supplier)
        out.update({c: v[1] for c, v in latest.items()})
    return out


def lines(start, end, scope=None):
    """The sold lines of [start, end] (submitted Sales Invoices, returns included) with their cost and dimensions. scope: a set of branches,
    or None for every line (the owner and chain-wide grantees only)."""
    rows = frappe.db.sql("""select sii.name, sii.parent, sii.item_code, sii.item_group, sii.warehouse, si.set_warehouse, pp.warehouse as profile_wh,
                                   sii.base_net_amount as net, sii.stock_qty as qty, sii.incoming_rate, si.is_return
                            from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
                            left join `tabPOS Profile` pp on pp.name = si.pos_profile
                            where si.docstatus = 1 and si.posting_date between %(a)s and %(b)s""", {"a": start, "b": end}, as_dict=True)
    for r in rows:
        r.branch = r.warehouse or r.set_warehouse or r.profile_wh or ""
    if scope is not None:
        rows = [r for r in rows if r.branch in scope]
    if not rows:
        return []
    sle = {}
    for part in _chunks(sorted({r.parent for r in rows})):
        for s in frappe.db.sql("""select voucher_detail_no, sum(stock_value_difference) as v from `tabStock Ledger Entry`
                                  where voucher_type = 'Sales Invoice' and voucher_no in %(n)s and is_cancelled = 0
                                  group by voucher_detail_no""", {"n": part}, as_dict=True):
            sle[s.voucher_detail_no] = flt(s.v)
    codes = sorted({r.item_code for r in rows if r.item_code})
    groups, seasons, people = {}, {}, {}
    for part in _chunks(codes):
        fields = ["name", "item_group"] + (["paris_season"] if _has_field("Item", "paris_season") else [])
        for it in frappe.get_all("Item", filters={"name": ["in", list(part)]}, fields=fields):
            groups[it.name] = it.item_group
            seasons[it.name] = it.get("paris_season")
    if _has_field("Sales Invoice Item", "paris_sales_person"):
        for part in _chunks([r.name for r in rows]):
            for x in frappe.get_all("Sales Invoice Item", filters={"name": ["in", list(part)]}, fields=["name", "paris_sales_person"]):
                people[x.name] = x.paris_sales_person
    sup = _suppliers(codes)
    out = []
    for r in rows:
        out.append({"item_code": r.item_code, "item_group": r.item_group or groups.get(r.item_code) or "", "supplier": sup.get(r.item_code) or "",
                    "season": seasons.get(r.item_code) or "", "branch": r.branch, "sales_person": people.get(r.name) or "",
                    "net": flt(r.net), "qty": flt(r.qty), "is_return": bool(r.is_return),
                    "cost": L.line_cost({"sle_value": sle.get(r.name), "incoming_rate": r.incoming_rate, "qty": r.qty})})
    return out


def _args(**kw):
    out = {}
    for k, v in kw.items():
        try:
            out[k] = L.scalar_arg(v)
        except ValueError:
            frappe.throw(_("[BAD_PAYLOAD] {0} must be plain text.").format(k), frappe.ValidationError, title=_("PARIS"))
    return out


def build(scope, period, ref, dimension, sort="sales", limit=200):
    p = L.periods(period, ref)
    rep = L.report(lines(*p["current"], scope=scope), lines(*p["previous"], scope=scope), dimension, threshold(), sort=sort, limit=limit)
    notes = []
    if dimension == "season" and not _has_field("Item", "paris_season"):
        notes.append("DIMENSION_NOT_AVAILABLE")
    if dimension == "sales_person" and not _has_field("Sales Invoice Item", "paris_sales_person"):
        notes.append("DIMENSION_NOT_AVAILABLE")
    if rep["totals"]["uncosted_sales"]:
        notes.append("UNCOSTED_SALES")
    rep.update({"period": period, "current": [str(x) for x in p["current"]], "previous": [str(x) for x in p["previous"]], "dimension": dimension,
                "threshold": threshold(), "notes": notes})
    return rep


# ---------------------------------------------------------------- the screen (API)
@frappe.whitelist(methods=["GET", "POST"])
def get_margin(period=None, ref_date=None, dimension=None, branch=None, sort=None, limit=None):
    """هامش الربح الأسبوعي: the gross margin of the period per dimension, against the period before, with the flagged items. Read only."""
    a = _args(period=period, ref_date=ref_date, dimension=dimension, branch=branch, sort=sort, limit=limit)
    v = has_permission(_("Seeing the gross margin"), branch=a["branch"])
    try:
        dim = L.check_dimension(a["dimension"])
        srt = L.check_sort(a["sort"])
        per = a["period"] or "week"
        if per not in L.PERIODS:
            raise ValueError(f"period must be one of {', '.join(L.PERIODS)}")
        ref = getdate(a["ref_date"]) if a["ref_date"] else getdate(nowdate())
        lim = int(a["limit"] or 200)
        if lim < 1 or lim > 2000:
            raise ValueError("limit is 1 to 2000")
    except Exception as e:  # noqa: BLE001
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)[:200]), frappe.ValidationError, title=_("PARIS"))
    scope = None if v["chain"] else set(v["branches"])
    if a["branch"]:
        scope = {a["branch"]}
    rep = build(scope, per, ref, dim, sort=srt, limit=lim)
    rep["scope"] = "chain" if v["chain"] and not a["branch"] else sorted(scope)
    rep["labels"] = L.LABELS_AR
    return rep


# ---------------------------------------------------------------- the weekly alert
def weekly_alert(day=None):
    """The last full week (chain); when it has flagged items, one desk alert and one WhatsApp message (Pending) to the owner, once per week."""
    from paris_erp import audit_log
    from paris_erp.owner import owner_account

    ref = getdate(day) if day else getdate(nowdate())
    week = str(L.periods("last_week", ref)["current"][0])
    if frappe.db.exists("PARIS Audit Log", {"event": WEEKLY_EVENT, "reason": week}):
        return None
    rep = build(None, "last_week", ref, "item")
    if not rep["flagged"]:
        return None
    owner = owner_account() or "Administrator"
    msg = L.owner_message(week)
    wa = None
    try:
        frappe.db.savepoint("paris_margin_alert")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": frappe.utils.escape_html(msg)[:140]})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": msg[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        wa = m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_margin_alert")
        frappe.log_error(title="paris_erp margin owner alert", message=cstr(exc)[:300])
    audit_log.log(WEEKLY_EVENT, None, None, reason=week, details={"week": week, "whatsapp": wa})
    return wa


def scheduled_weekly():
    try:
        weekly_alert()
        frappe.db.commit()  # nosemgrep: the scheduler's own transaction
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp margin weekly", message=cstr(exc)[:300])
```

===== FILE: apps/paris_erp/paris_erp/permission_rules.py =====
```
"""D-097 (Michael, 11 Dec): every permission a feature checks is the OWNER's per-person choice: Grant, Ask (needs his approval) or Block.

Each feature names its actions (ids such as "CHQ-CONFIRM") and their DEFAULT roles in its own module, and checks them here only:

    permission_rules.require(action, default_roles, what, branch=None)      refuses (PermissionError) unless the decision is Grant
    permission_rules.decide(user, action, default_roles, branch=None)       "Grant" / "Ask" / "Block"

The decision: the designated owner always Grant (D-033); else the owner's PARIS Permission Rule for this person and action (a rule for the
branch beats one for every branch; it is bound to the User record it was made for, like a figures grant, R9-3; an expired rule counts as
none); else the default: Grant when the person holds one of the default roles, else Block.
What is NEVER configurable here (D-097, the owner's own protection): only the owner writes a rule and nobody gives himself a rule; a rule
never opens another branch (each feature still checks branch isolation on its own); the D-036 company figures, logging and the owner /
Administrator exemptions are outside these rules. "Ask" refuses the act with [ASK_OWNER], logs the request and alerts the owner (desk, and
a WhatsApp message queued Pending); the owner answers by changing the rule (an approve-by-tap flow comes with the owner permissions screen)."""
import frappe
from frappe import _
from frappe.utils import getdate

from paris_erp import clock

DT = "PARIS Permission Rule"
DECISIONS = ("Grant", "Ask", "Block")


def _rules(user, action):
    try:
        return frappe.get_all(DT, filters={"user": user, "action": action}, fields=["name", "decision", "branch", "valid_until", "user_creation"])
    except Exception as exc:  # noqa: BLE001
        if frappe.db.is_table_missing(exc):     # install / migrate only; any other error must not drop a Block or Ask rule to the default
            return []
        raise


def _live(r, user):
    if r.valid_until and getdate(r.valid_until) < clock.today():
        return False
    created = frappe.db.get_value("User", user, "creation")
    return bool(created) and str(r.user_creation or "")[:19] == str(created)[:19]


def decide(user, action, default_roles, branch=None):
    from paris_erp.owner import is_owner

    if not user or user == "Guest":
        return "Block"
    if is_owner(user):
        return "Grant"
    live = [r for r in _rules(user, action) if _live(r, user) and r.decision in DECISIONS]
    specific = [r for r in live if r.branch and branch and r.branch == branch]
    general = [r for r in live if not r.branch]
    for group in (specific, general):
        if group:
            # the strictest decision of the same level wins (two rows can only come from a race)
            return max((r.decision for r in group), key=lambda d: ("Grant", "Ask", "Block").index(d))
    return "Grant" if set(frappe.get_roles(user)) & set(default_roles) else "Block"


def require(action, default_roles, what, branch=None, reference=None, user=None, code="NOT_ALLOWED"):
    user = user or frappe.session.user
    d = decide(user, action, default_roles, branch)
    if d == "Grant":
        return True
    from paris_erp import audit_log

    if d == "Ask":
        # the refusal rolls the request's transaction back: the record and the owner's alert are written after it (deferred), never lost
        audit_log.defer("permission_ask", reference[0] if reference else None, reference[1] if reference else None, reason=what,
                        details={"action": action, "branch": branch, "user": user}, extra={"outcome": "refused"})
        # one alert per (person, action, document) within the hour, whatever the wording (the wording cannot bypass the limit)
        _queue_ask(f"{user} asks to: {what} ({action})", key=f"{user} {action} {reference[1] if reference else (branch or '')}")
        frappe.throw(_("[ASK_OWNER] {0}: this needs the owner's approval; the request was sent to him.").format(what), frappe.PermissionError,
                     title=_("PARIS permissions"))
    audit_log.defer("permission_refused", reference[0] if reference else None, reference[1] if reference else None, reason=what,
                    details={"action": action, "branch": branch, "user": user})
    # code: a feature that refused with its own code before D-097 keeps it, so its old attack tests stay as they were (D-072)
    frappe.throw(_("[{0}] {1}: you do not have this permission (the owner can give it).").format(code, what), frappe.PermissionError,
                 title=_("PARIS permissions"))


def _queue_ask(text, key=None):
    if not getattr(frappe.local, "request", None) and not frappe.flags.in_test:
        frappe.enqueue("paris_erp.permission_rules.alert_owner", queue="short", enqueue_after_commit=False, text=text, key=key)
        return
    pend = getattr(frappe.local, "paris_permission_asks", None)
    if pend is None:
        pend = frappe.local.paris_permission_asks = []
    if (text, key) not in pend:
        pend.append((text, key))


def flush_asks(response=None, request=None):
    """after_request: the owner's alerts of the requests refused with [ASK_OWNER] in this request, each in its own commit."""
    pend = getattr(frappe.local, "paris_permission_asks", None)
    if not pend:
        return
    frappe.local.paris_permission_asks = []
    for item in pend[:20]:
        text, key = item if isinstance(item, tuple) else (item, None)
        alert_owner(text, key=key)
    try:
        frappe.db.commit()  # nosemgrep: the owner's alert of a refused request survives the refusal
    except Exception:  # noqa: BLE001
        frappe.db.rollback()


def alert_owner(text, key=None):
    from paris_erp.owner import owner_account

    owner = owner_account() or "Administrator"
    subject = frappe.utils.escape_html(f"PARIS permission request: {key}" if key else f"PARIS: {text}")[:140]
    if frappe.db.exists("Notification Log", {"for_user": owner, "subject": subject, "creation": [">", frappe.utils.add_to_date(None, hours=-1)]}):
        return          # the same request within the hour: one alert (repeated tries do not flood his phone)
    try:
        frappe.db.savepoint("paris_permission_ask")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": subject,
                            "email_content": frappe.utils.escape_html(text)})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": f"PARIS - طلب صلاحية: {text}"[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_permission_ask")
        frappe.log_error(title="paris_erp permission ask alert", message=str(exc)[:300])
```

===== FILE: apps/paris_erp/paris_erp/paris_erp/doctype/paris_permission_rule/paris_permission_rule.py =====
```
"""PARIS Permission Rule (D-097): the owner's per-person choice for one action (Grant / Ask / Block), read by paris_erp.permission_rules.

ONLY the designated owner account creates, changes or deletes a rule (the check sits on the document, so every route is covered); nobody makes a
rule for himself or for the owner; every change and every refused attempt is a PARIS Audit Log row. A rule is bound to the User record it was
made for (a renamed or re-created user id never inherits it)."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from paris_erp import audit_log
from paris_erp.owner import is_owner, same_user


def _only_owner(doc, what):
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall:
        return
    if is_owner(frappe.session.user):
        return
    audit_log.defer("control_change_refused", doc.doctype, doc.name, reason=what,
                    details={"control": "PARIS Permission Rule", "attempt": what, "user": doc.get("user"), "action": doc.get("action"),
                             "decision": doc.get("decision")})
    frappe.throw(_("[OWNER_ONLY] Only the designated owner account sets who may do what ({0}).").format(what), frappe.PermissionError)


class PARISPermissionRule(Document):
    def validate(self):
        before = None if self.is_new() else self.get_doc_before_save()
        _only_owner(self, "rule" if before is None else "change")
        if same_user(frappe.session.user, self.user) or is_owner(self.user):
            frappe.throw(_("[BAD_PAYLOAD] The owner needs no rule, and nobody sets a rule for himself."), frappe.PermissionError)
        if before is not None and (not same_user(before.user, self.user) or before.action != self.action or (before.branch or "") != (self.branch or "")):
            frappe.throw(_("[BAD_PAYLOAD] The person, action and branch of a rule cannot be changed: delete it and make a new one."))
        if len((self.reason or "").strip()) < 10:
            frappe.throw(_("[BAD_PAYLOAD] Give the reason for this rule (at least 10 characters)."))
        self.action = (self.action or "").strip().upper()
        if not self.action or len(self.action) > 40:
            frappe.throw(_("[BAD_PAYLOAD] The action id is missing or too long."))
        if before is None:
            self.user_creation = frappe.db.get_value("User", self.user, "creation")
            self.set_by, self.set_on = frappe.session.user, now_datetime()
        else:
            self.user_creation, self.set_by, self.set_on = before.user_creation, before.set_by, before.set_on
        dup = frappe.db.get_value(self.doctype, {"user": self.user, "action": self.action, "branch": self.branch or ["is", "not set"],
                                                 "name": ["!=", self.name or ""]}, "name")
        if dup:
            frappe.throw(_("[DUPLICATE] {0} already has a rule for this action and branch ({1}): change that one.").format(self.user, dup))

    def on_update(self):
        before = self.get_doc_before_save()
        audit_log.log("permission_rule", self.doctype, self.name, reason=self.reason, target_user=self.user,
                      details={"action": self.action, "branch": self.branch, "before": before.decision if before else None, "after": self.decision,
                               "valid_until": str(self.valid_until or "")})

    def on_trash(self):
        _only_owner(self, "removal")
        audit_log.log("permission_rule", self.doctype, self.name, reason="removed", target_user=self.user,
                      details={"action": self.action, "branch": self.branch, "before": self.decision, "after": None})

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[BAD_PAYLOAD] A permission rule is not renamed."), frappe.PermissionError)
```

===== hooks.py lines added by this feature =====
```diff
+# F24 (D-085): weekly gross margin (margin.py): a read-only whitelisted call, owner only by default (D-097 MARGIN-VIEW); its minimum margin is the
+# owner's setting (PARIS Settings permission level 1, fresh reason, logged before / after, his own session and step-up once designated);
+# Saturday 07:00 the owner's alert of the last week (no figure, WhatsApp queued Pending).
+_cur = doc_events.setdefault("PARIS Settings", {}).get("validate")
+doc_events["PARIS Settings"]["validate"] = ([_cur] if isinstance(_cur, str) else list(_cur or [])) + ["paris_erp.margin.validate_settings"]
+scheduler_events["cron"].setdefault("0 7 * * 6", []).append("paris_erp.margin.scheduled_weekly")
+after_request.insert(0, "paris_erp.permission_rules.flush_asks")      # D-097: the owner's alert of an [ASK_OWNER] refusal survives the refusal
```

END OF PACKET. Now write the review in the output format above.
