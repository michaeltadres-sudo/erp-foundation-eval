"""F18 SMART BRANCH TRANSFER SUGGESTIONS (owner decision D-084): the pure rules, no Frappe (unit-tested in tests/paris/test_transfer_suggest_logic.py).

Per item (one item code = one model / size / colour) and branch the system knows: the stock on hand, what is reserved, what already sits in a DRAFT
transfer leaving the branch (in transit out) or coming to it (in transit in), and the quantity sold in the last N weeks. From that:

  velocity      sold / N (units per week; a return lowers it, never below 0)
  free stock    on hand - reserved - in transit out (never below 0): the most a branch can ever give
  short         the item SELLS there (velocity >= minimum velocity) and free + in transit in covers fewer than `min cover` weeks:
                it needs enough to reach `target cover` weeks
  surplus       the item is SLOW there (velocity < minimum velocity, any stock is surplus) or OVERSTOCKED (free stock covers more than
                `max cover` weeks): it can give what is above `target cover` weeks of its own sales
A short and a surplus branch of the same item make a line: from the surplus branch to the short one, the smaller of the two quantities, only
when it is at least the minimum quantity per transfer. Never to / from the same branch, never an excluded branch, never an item whose season is
not the current one (when the owner asks for that), never an item that already has an open D-075 transfer for the same pair of branches.
Ties are broken by branch name, so the same data always gives the same lines.

The expected benefit is in UNITS (sales the receiving branch would otherwise miss in `target cover` weeks) and weeks of cover before / after:
no price, cost or margin is ever computed here (D-095 (2))."""
import hashlib
import hmac
import math

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
STATUSES = ("Open", "Approved", "Dismissed", "Superseded", "Draft Deleted")     # Draft Deleted: approved, then its draft transfer was deleted

# the owner's settings (PARIS Settings, permission level 1) and their defaults; a missing row is the default
DEFAULTS = {
    "trs_enabled": 1,
    "trs_run_weekday": 5,             # Saturday (0 = Monday)
    "trs_weeks": 4,
    "trs_min_cover_weeks": 2.0,
    "trs_target_cover_weeks": 4.0,
    "trs_max_cover_weeks": 8.0,
    "trs_min_velocity": 0.5,
    "trs_min_qty": 3,
    "trs_season_only": 0,
}
TEXT_FIELDS = ("trs_excluded_branches", "trs_current_season")
NUMERIC_FIELDS = tuple(DEFAULTS)
MAX_WEEKS = 26
MAX_COVER = 52.0
MAX_LINES = 2000          # one run never writes more lines than this (the biggest shortages first)
# Fable review: the seal also covers the line's name (a SQL copy under another name), its status (a reset to Open) and the decision (the draft
# and who decided), so every status change is re-sealed by the server
SEAL_FIELDS = ("name", "status", "run_id", "item_code", "from_branch", "to_branch", "qty", "src_free", "src_velocity", "tgt_free", "tgt_velocity",
               "expected_extra_units", "reason_code", "stock_entry", "decided_by")


def _num(v, name):
    if isinstance(v, bool):
        v = int(v)
    if isinstance(v, str):
        v = v.strip()
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} is not a number")
    if math.isnan(x) or math.isinf(x):
        raise ValueError(f"{name} is not a number")
    return x


def norm_settings(raw):
    """raw: {field: stored value or None}. Returns the settings in force (a missing / blank value is the default). Raises ValueError for a value
    out of range, so the owner's settings screen refuses it and a damaged row never runs with nonsense."""
    raw = raw or {}
    out = {}
    for f, d in DEFAULTS.items():
        v = raw.get(f)
        out[f] = d if v in (None, "") else _num(v, f)
    for f in ("trs_enabled", "trs_season_only"):
        if out[f] not in (0, 1):
            raise ValueError(f"{f} is 0 or 1")
        out[f] = int(out[f])
    for f, lo, hi in (("trs_run_weekday", 0, 6), ("trs_weeks", 1, MAX_WEEKS), ("trs_min_qty", 1, 100000)):
        if out[f] != int(out[f]) or not lo <= out[f] <= hi:
            raise ValueError(f"{f} must be a whole number from {lo} to {hi}")
        out[f] = int(out[f])
    for f in ("trs_min_cover_weeks", "trs_target_cover_weeks", "trs_max_cover_weeks"):
        if not 0.5 <= out[f] <= MAX_COVER:
            raise ValueError(f"{f} must be from 0.5 to {MAX_COVER:g} weeks")
    if not out["trs_min_cover_weeks"] <= out["trs_target_cover_weeks"] <= out["trs_max_cover_weeks"]:
        raise ValueError("the weeks of cover must be minimum <= target <= maximum")
    if not 0 < out["trs_min_velocity"] <= 10000:
        raise ValueError("trs_min_velocity must be above 0 (units sold per week)")
    out["trs_excluded_branches"] = parse_branches(raw.get("trs_excluded_branches"))
    out["trs_current_season"] = str(raw.get("trs_current_season") or "").strip() or None
    if out["trs_season_only"] and not out["trs_current_season"]:
        raise ValueError("choose the current season (trs_current_season) to suggest only this season's items")
    return out


def parse_branches(text):
    """The excluded branches: one warehouse per line (or separated by commas), blanks dropped, each once, in the order given."""
    out = []
    for part in str(text or "").replace(",", "\n").splitlines():
        p = part.strip()
        if p and p not in out:
            out.append(p)
    return out


def velocity(sold, weeks):
    weeks = int(weeks)
    if weeks < 1:
        raise ValueError("weeks must be at least 1")
    return max(0.0, float(sold or 0)) / weeks


def free_stock(actual, reserved=0, draft_out=0):
    return max(0.0, float(actual or 0) - max(0.0, float(reserved or 0)) - max(0.0, float(draft_out or 0)))


def season_problem(cfg, has_season_field):
    """Fable review: "this season only" with no season on the items would silently suggest every item: a setup error instead."""
    if cfg.get("trs_season_only") and not has_season_field:
        return "TRS_SETUP"
    return None


def season_ok(item_season, current, season_only):
    """An item with no season (all-season) always passes; with `season_only` on, an item of another season is left where it is."""
    if not season_only or not current or not item_season:
        return True
    return str(item_season).strip() == str(current).strip()


def cover(qty, vel):
    """Weeks the quantity lasts at that velocity; None when nothing sells (no end)."""
    return round(float(qty) / vel, 1) if vel > 0 else None


def need_of(avail, vel, cfg):
    """Units a SHORT branch needs to reach the target cover (0 when it is not short)."""
    if vel < cfg["trs_min_velocity"] or vel <= 0:
        return 0
    if avail >= vel * cfg["trs_min_cover_weeks"]:
        return 0
    return max(0, int(math.ceil(vel * cfg["trs_target_cover_weeks"] - avail - 1e-9)))


def surplus_of(free, vel, cfg):
    """Units a SLOW or OVERSTOCKED branch can give: what is above its own target cover, never more than its free stock (0 otherwise)."""
    if free <= 0:
        return 0
    slow = vel < cfg["trs_min_velocity"]
    over = free > vel * cfg["trs_max_cover_weeks"]
    if not (slow or over):
        return 0
    keep = int(math.ceil(vel * cfg["trs_target_cover_weeks"] - 1e-9)) if vel > 0 else 0
    return max(0, min(int(math.floor(free + 1e-9)), int(math.floor(free - keep + 1e-9))))


def _reason(code, item, src, tgt, s, t, q):
    why_src = "بطيء البيع" if code == "slow" else "مخزون زائد"
    tgt_cover = cover(t["avail"], t["vel"])
    return (f"{item}: في {tgt} يُباع {t['vel']:.1f} في الأسبوع والمتاح {t['avail']:g} (يكفي {tgt_cover if tgt_cover is not None else '-'} أسبوع)؛ "
            f"في {src} {why_src}: يُباع {s['vel']:.1f} في الأسبوع والمتاح {s['free']:g}. نقل {q}.")


def suggest(rows, cfg, excluded=(), open_pairs=(), seasons=None):
    """rows: [{item_code, branch, actual, reserved, draft_out, draft_in, sold}] (one per item and branch; a missing branch has nothing).
    cfg: norm_settings(); excluded: branches never used; open_pairs: {(item_code, from, to)} with an open D-075 transfer; seasons: {item_code: season}.
    Returns the lines, sorted by item code then the order they were made (largest shortage first)."""
    excluded = set(excluded or ()) | set(cfg.get("trs_excluded_branches") or ())
    open_pairs = set(open_pairs or ())
    seasons = seasons or {}
    weeks = cfg["trs_weeks"]
    by_item = {}
    for r in rows or ():
        item, br = r.get("item_code"), r.get("branch")
        if not item or not br or br in excluded:
            continue
        cur = by_item.setdefault(item, {}).setdefault(br, {"actual": 0.0, "reserved": 0.0, "draft_out": 0.0, "draft_in": 0.0, "sold": 0.0})
        for k in cur:
            cur[k] += float(r.get(k) or 0)
    out = []
    for item in sorted(by_item):
        if not season_ok(seasons.get(item), cfg.get("trs_current_season"), cfg.get("trs_season_only")):
            continue
        state = {}
        for br, d in by_item[item].items():
            vel = velocity(d["sold"], weeks)
            free = free_stock(d["actual"], d["reserved"], d["draft_out"])
            state[br] = {"vel": vel, "free": free, "avail": free + max(0.0, d["draft_in"])}
        needs = sorted(((need_of(s["avail"], s["vel"], cfg), br) for br, s in state.items()), key=lambda x: (-x[0], x[1]))
        gives = {br: surplus_of(s["free"], s["vel"], cfg) for br, s in state.items()}
        for need, tgt in needs:
            if need <= 0:
                continue
            for src in sorted((b for b, g in gives.items() if g > 0), key=lambda b: (-gives[b], b)):
                if need < cfg["trs_min_qty"]:
                    break
                if src == tgt or (item, src, tgt) in open_pairs:
                    continue
                q = min(need, gives[src])
                if q < cfg["trs_min_qty"]:
                    continue
                s, t = state[src], state[tgt]
                code = "slow" if s["vel"] < cfg["trs_min_velocity"] else "overstock"
                missed = max(0.0, t["vel"] * cfg["trs_target_cover_weeks"] - t["avail"])
                out.append({"item_code": item, "from_branch": src, "to_branch": tgt, "qty": int(q), "reason_code": code,
                            "src_free": round(s["free"], 3), "src_velocity": round(s["vel"], 3), "tgt_free": round(t["avail"], 3),
                            "tgt_velocity": round(t["vel"], 3), "expected_extra_units": round(min(float(q), missed), 1),
                            "src_cover_before": cover(s["free"], s["vel"]), "src_cover_after": cover(s["free"] - q, s["vel"]),
                            "tgt_cover_before": cover(t["avail"], t["vel"]), "tgt_cover_after": cover(t["avail"] + q, t["vel"]),
                            "reason": _reason(code, item, src, tgt, s, t, int(q))})
                gives[src] -= q
                need -= q
    out.sort(key=lambda r: (-r["expected_extra_units"], r["item_code"], r["from_branch"], r["to_branch"]))
    return out[:MAX_LINES]


# ---------------------------------------------------------------- who sees / approves what
def may_see(line, viewer):
    """viewer: {"chain": bool, "branches": set}. A chain-wide viewer (the owner, a chain-wide stock grant holder) sees every line; a viewer
    the owner allowed with branch scope sees only the lines that touch one of his branches; anybody else nothing."""
    if not viewer:
        return False
    if viewer.get("chain"):
        return True
    br = set(viewer.get("branches") or ())
    return bool(br) and (line.get("from_branch") in br or line.get("to_branch") in br)


BRANCH_SIDE_FIELDS = {"from": ("src_free", "src_velocity", "src_cover_before", "src_cover_after"),
                      "to": ("tgt_free", "tgt_velocity", "tgt_cover_before", "tgt_cover_after")}


# what a viewer of ONE side only gets (a keep-list: a future column is never shown to him by default): the line itself, plus his own side
ONE_SIDED_KEEP = ("name", "run_id", "status", "item_code", "item_name", "from_branch", "to_branch", "qty", "stock_entry", "decided_on", "run_on")
OWN_SIDE_EXTRA = {"from": ("reason_code",), "to": ("expected_extra_units",)}     # slow / overstock describes the sender; the benefit the receiver


def view_of(line, viewer):
    """The line as this viewer sees it: a branch-scoped viewer of one side never sees the OTHER branch's stock, sales speed, cover, reason code
    or expected benefit, nor the reason text, who ran or decided, or the decision note. None when he may not see the line at all."""
    if not may_see(line, viewer):
        return None
    out = dict(line)
    out.pop("seal", None)
    if viewer.get("chain"):
        return out
    br = set(viewer.get("branches") or ())
    if line.get("from_branch") in br and line.get("to_branch") in br:
        return out
    keep = set(ONE_SIDED_KEEP)
    for side, fields in BRANCH_SIDE_FIELDS.items():
        if line.get(f"{side}_branch") in br:
            keep |= set(fields) | set(OWN_SIDE_EXTRA[side])
    return {k: v for k, v in out.items() if k in keep}


def may_approve(line, viewer):
    """A chain-wide approver approves any line; an approver with branch scope only a line whose BOTH branches are his (a rule never opens
    another branch: stock does not leave a branch that is not his)."""
    if not viewer:
        return False
    if viewer.get("chain"):
        return True
    br = set(viewer.get("branches") or ())
    return line.get("from_branch") in br and line.get("to_branch") in br


def branch_problem(line, branches, excluded):
    """Fable review: at approval both warehouses must still be branches and neither excluded by the owner (the settings in force NOW)."""
    branches, excluded = set(branches or ()), set(excluded or ())
    for side in ("from_branch", "to_branch"):
        if line.get(side) not in branches or line.get(side) in excluded:
            return "TRS_EXCLUDED"
    return None


def duplicate_lines(lines):
    """Fable review: the names of lines of one call that share item and pair (never summed into one draft). Sorted; [] when none."""
    seen = {}
    for ln in lines:
        seen.setdefault((ln.get("item_code"), ln.get("from_branch"), ln.get("to_branch")), []).append(ln.get("name"))
    return sorted(n for names in seen.values() if len(names) > 1 for n in names)


def approval_problem(line, seal_ok, open_transfer, free_now, excluded=False):
    """Why this line cannot be approved now (None: it can). Checked under a row lock, in this order."""
    if line.get("status") != "Open":
        return "TRS_NOT_OPEN"
    if line.get("stock_entry") or line.get("approved_by"):
        return "TRS_NOT_OPEN"
    if not seal_ok:
        return "TRS_TAMPERED"
    if line.get("from_branch") == line.get("to_branch") or not line.get("from_branch") or not line.get("to_branch"):
        return "TRS_TAMPERED"
    try:
        q = float(line.get("qty"))
    except (TypeError, ValueError):
        return "TRS_TAMPERED"
    if q <= 0 or q != int(q):
        return "TRS_TAMPERED"
    if excluded:
        return "TRS_EXCLUDED"
    if open_transfer:
        return "TRS_OPEN_TRANSFER"
    if float(free_now or 0) < q:
        return "TRS_STOCK_CHANGED"
    return None


def group_by_pair(lines):
    """Approved lines -> one draft transfer per (from, to): {(from, to): [{item_code, qty}]} (an item on two lines of a pair is summed)."""
    out = {}
    for ln in lines:
        rows = out.setdefault((ln["from_branch"], ln["to_branch"]), {})
        rows[ln["item_code"]] = rows.get(ln["item_code"], 0) + int(ln["qty"])
    return {k: [{"item_code": i, "qty": q} for i, q in sorted(v.items())] for k, v in sorted(out.items())}


# ---------------------------------------------------------------- the seal and the schedule
def _payload(line):
    parts = []
    for f in SEAL_FIELDS:
        v = line.get(f)
        if isinstance(v, float) or f in ("qty", "src_free", "src_velocity", "tgt_free", "tgt_velocity", "expected_extra_units"):
            try:
                v = f"{round(float(v or 0), 3):.3f}"
            except (TypeError, ValueError):
                v = str(v)
        parts.append(str(v if v is not None else ""))
    return "\x1f".join(parts)


def compute_seal(key, line):
    return hmac.new(str(key).encode(), _payload(line).encode(), hashlib.sha256).hexdigest()


def seal_ok(key, line):
    s = str(line.get("seal") or "")
    return bool(key) and bool(s) and hmac.compare_digest(s, compute_seal(key, line))


def due(cfg, weekday_today):
    """The weekly run: on the owner's weekday, when switched on."""
    return bool(cfg.get("trs_enabled")) and int(weekday_today) == int(cfg.get("trs_run_weekday"))
