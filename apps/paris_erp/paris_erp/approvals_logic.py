"""F29 OWNER APPROVALS INBOX (D-086): the pure rules (no Frappe). The Frappe side is approvals.py.

The inbox is a REGISTRY of sources. Each source names the module and doctype it needs (feature detection: a source whose module or doctype is
missing on the site is skipped cleanly), how its waiting items are found, and the document's OWN approve / reject method. The inbox never
writes a source document itself: it calls that method as the person who tapped, so every rule of the document (who may decide, branch,
four eyes, step-up, reasons, states) applies unchanged and approval through the inbox is never weaker than on the document itself.

A source with no approve (or reject) method here is shown with its evidence link only: the decision is taken on its own screen."""
from collections import namedtuple
from datetime import datetime
from datetime import time as _time

MIN_REASON = 10
MAX_TEXT = 500
REMINDER_DEFAULT_HOURS = 24
REMINDER_MAX_HOURS = 720
DECISIONS = ("approve", "reject")
MARKER = "PARIS - موافقات"           # the first words of the owner's daily reminder (one per day)

# call: (method, name argument, text argument or None, fixed keyword arguments, the name is sent as a list)
Call = namedtuple("Call", "method name_arg text_arg fixed as_list")
Source = namedtuple("Source", "key label module doctype pending amount branch branch_from_profile by on evidence approve reject kind "
                              "requires_field today_only route")


def _src(key, label, module, doctype=None, pending=None, amount=None, branch=None, branch_from_profile=None, by="owner", on="creation",
         evidence=None, approve=None, reject=None, kind="doc", requires_field=None, today_only=False, route=None):
    return Source(key, label, module, doctype, pending or {}, amount, branch, branch_from_profile, by, on, evidence, approve, reject, kind,
                  requires_field, today_only, route)


def call(method, name_arg, text_arg=None, fixed=None, as_list=False):
    return Call(method, name_arg, text_arg, dict(fixed or {}), as_list)


# The order is the order on the owner's screen (money first). Each line: what the document's OWN screen uses; merge points in docs/features/F29.md.
SOURCES = (
    _src("expense", "مصروفات الفروع", "paris_erp.expenses", "PARIS Branch Expense", {"status": "Pending Approval"}, amount="amount",
         branch="branch", by="recorded_by", on="recorded_on", evidence="receipt",
         approve=call("paris_erp.expenses.approve", "name", "note"), reject=call("paris_erp.expenses.reject", "name", "reason")),
    _src("cheque", "شيكات في انتظار التأكيد", "paris_erp.cheques", "PARIS Cheque", {"status": "Pending Confirmation"}, amount="amount",
         branch="branch", by="registered_by", on="creation",
         approve=call("paris_erp.cheques.set_status", "name", "reason", {"status": "In Hand"}),
         reject=call("paris_erp.cheques.set_status", "name", "reason", {"status": "Cancelled"})),
    _src("discount", "خصم فوق الحد", "paris_erp.discounts", "PARIS Discount Approval", {"status": "Pending"}, amount="discount_total",
         branch="branch", by="requested_by", on="requested_on", today_only=True,
         approve=call("paris_erp.discounts.decide_discount_approval", "approval", "note", {"approve": 1}),
         reject=call("paris_erp.discounts.decide_discount_approval", "approval", "note", {"approve": 0})),
    _src("refund", "مرتجعات تحتاج موافقة", "paris_erp.api.pos", "PARIS Return Approval", {"status": "Pending"}, amount="amount",
         branch="receiving_branch", by="requested_by", on="requested_on",
         approve=call("paris_erp.api.pos.decide_return_approval", "approval", "note", {"approve": 1}),
         reject=call("paris_erp.api.pos.decide_return_approval", "approval", "note", {"approve": 0})),
    _src("cash_move", "صرف/إيداع نقدية فوق الحد", "paris_erp.api.pos", "PARIS Cash Move", {"approval_status": "Pending", "docstatus": 0},
         amount="amount", branch_from_profile="pos_profile", by="owner", on="creation",
         approve=call("paris_erp.api.pos.approve_cash_move", "cash_move", None, {"approve": 1}),
         reject=call("paris_erp.api.pos.approve_cash_move", "cash_move", None, {"approve": 0})),
    _src("stocktake", "فروق الجرد", "paris_erp.stocktake", "PARIS Stocktake", {"status": "Submitted"}, amount="short_value", branch="branch",
         by="submitted_by", on="submitted_on",
         approve=call("paris_erp.stocktake.approve", "name", "note"), reject=call("paris_erp.stocktake.reject", "name", "reason")),
    _src("transfer", "اقتراحات التحويل بين الفروع", "paris_erp.transfer_suggest", "PARIS Transfer Suggestion", {"status": "Open"}, amount=None,
         branch="to_branch", by="run_by", on="run_on",
         approve=call("paris_erp.transfer_suggest.approve", "names", "note", as_list=True),
         reject=call("paris_erp.transfer_suggest.dismiss", "names", "note", as_list=True)),
    _src("purchase_order", "اقتراحات أوامر الشراء", "paris_erp.auto_po", "Purchase Order", {"docstatus": 0, "paris_auto_po": ["is", "set"]},
         amount="grand_total", branch="set_warehouse", by="owner", on="creation", requires_field="paris_auto_po",
         approve=call("submit", "name"), reject=None),
    _src("advance", "سلف الموظفين", "paris_erp.advances", "PARIS Employee Advance", {"status": "Pending"}, amount="amount", branch="branch",
         by="requested_by", on="creation",
         approve=call("paris_erp.advances.approve", "name", "note"), reject=call("paris_erp.advances.reject", "name", "reason")),
    _src("month_close", "إقفال الشهر", "paris_erp.month_close", None, kind="month_close", route="/app/paris-month-close"),
    _src("grant", "طلبات صلاحية", "paris_erp.permission_rules", "PARIS Permission Rule", kind="grant", route="/app/paris-permission-rule",
         approve=call("grant", "name"), reject=call("grant", "name", "reason")),
    _src("emergency", "طلبات الطوارئ", "paris_erp.emergency", "PARIS Emergency Request", kind="emergency", route="/app/paris-emergency-request"),
)


def by_key(sources=None):
    return {s.key: s for s in (sources or SOURCES)}


def registry_problems(sources=None):
    """Problems of a registry (pure test): unique keys, every method inside paris_erp (or the generic submit / grant), list args."""
    out, seen = [], set()
    for s in sources or SOURCES:
        if s.key in seen:
            out.append(f"{s.key}: duplicate key")
        seen.add(s.key)
        if not s.module.startswith("paris_erp."):
            out.append(f"{s.key}: module outside paris_erp")
        if s.kind not in ("doc", "month_close", "grant", "emergency"):
            out.append(f"{s.key}: unknown kind {s.kind}")
        if s.kind == "doc" and (not s.doctype or not s.pending):
            out.append(f"{s.key}: a document source needs its doctype and its waiting filter")
        for c in (s.approve, s.reject):
            if c is None:
                continue
            if c.method not in ("submit", "grant") and not c.method.startswith("paris_erp."):
                out.append(f"{s.key}: method {c.method} outside paris_erp")
            if not c.name_arg:
                out.append(f"{s.key}: no name argument")
    return out


def check_decision(decision):
    d = (decision or "").strip().lower() if isinstance(decision, str) else ""
    if d not in DECISIONS:
        raise ValueError("decision must be approve or reject")
    return d


def check_text(decision, text):
    """A rejection needs its reason (at least MIN_REASON characters); an approval's note is optional. Both are cut at MAX_TEXT."""
    t = text.strip() if isinstance(text, str) else ""
    if decision == "reject" and len(t) < MIN_REASON:
        raise ValueError(f"write the reason of the rejection (at least {MIN_REASON} characters)")
    return t[:MAX_TEXT] or None


def call_kwargs(c, name, text):
    """The keyword arguments of the document's own method: its own name argument, its own text argument (when it takes one), its fixed ones."""
    kw = dict(c.fixed)
    kw[c.name_arg] = [name] if c.as_list else name
    if c.text_arg and text:
        kw[c.text_arg] = text
    return kw


def age_hours(on, now):
    if not on:
        return 0.0
    if isinstance(on, str):
        on = datetime.fromisoformat(on[:19])
    if not isinstance(on, datetime):
        on = datetime(on.year, on.month, on.day)
    return max(0.0, round((now - on).total_seconds() / 3600.0, 1))


def _count(n, one, two, few, many):
    """Arabic counting as people say it: 1 يوم, 2 يومين, 3 to 10 أيام, 11 and more يوم (the number written in digits)."""
    if n == 1:
        return one
    if n == 2:
        return two
    return f"{n} {few if 3 <= n <= 10 else many}"


def wait_text(hours):
    """How long a request has waited, the way the owner reads it (MENU, Michael 24 Dec: «23 يوم», not «565.9 ساعة»)."""
    if hours is None:
        return ""
    h = max(0.0, float(hours))
    if h < 1:
        return "أقل من ساعة"
    if h < 24:
        return _count(int(h), "ساعة", "ساعتين", "ساعات", "ساعة")
    return _count(int(h // 24), "يوم", "يومين", "أيام", "يوم")


def sort_items(items):
    """Oldest first (what waits longest is on top), then by source and name: the same order every time."""
    return sorted(items, key=lambda x: (-float(x.get("age_hours") or 0), x.get("source") or "", x.get("name") or ""))


def reminder_hours(v):
    """The owner's setting: an item older than this many hours is in the daily reminder (empty / 0 = the default)."""
    try:
        h = int(float(v)) if v not in (None, "") else 0
    except (TypeError, ValueError):
        raise ValueError("approvals_reminder_hours must be a whole number of hours") from None
    if h == 0:
        return REMINDER_DEFAULT_HOURS
    if h < 1 or h > REMINDER_MAX_HOURS:
        raise ValueError(f"approvals_reminder_hours must be between 1 and {REMINDER_MAX_HOURS}")
    return h


def stale(items, hours):
    return [x for x in items if float(x.get("age_hours") or 0) >= hours]


def reminder_window_start(today, now, since=None):
    """The start of the window the owner's once-a-day reminder guard looks at: the start of the PARIS day (the scheduler job passes no `since`).
    A caller in Python (the runtime test, 25 Dec) may only move it LATER within the same day, never earlier and never past now."""
    start = datetime.combine(today, _time.min)
    if since is None:
        return start
    return min(max(since, start), max(now, start))


def reminder_text(items, hours, labels):
    """The owner's daily reminder: counts per source only (no amount, no name, no customer); empty when nothing is old enough."""
    old = stale(items, hours)
    if not old:
        return ""
    counts = {}
    for x in old:
        counts[x["source"]] = counts.get(x["source"], 0) + 1
    parts = [f"{labels.get(k, k)}: {n}" for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return f"{MARKER}: {len(old)} طلب منتظر أكثر من {hours} ساعة - " + "، ".join(parts)


def grant_plan(ask_branch, rules):
    """How an [ASK_OWNER] request is approved from the inbox without losing the owner's Ask rule (D-097): a Grant for the asked branch, valid
    TODAY only, beside a general Ask rule (a branch rule beats a general one; the general rule comes back tomorrow). When the Ask rule is itself
    for that branch, or the request named no branch, the inbox cannot add a narrower rule: the owner changes the rule on its own screen.
    rules: the person's live rules for the action, as dicts {branch, decision}."""
    if not ask_branch:
        return "edit_rule"
    if any((r.get("branch") or None) == ask_branch for r in rules):
        return "edit_rule"
    return "branch_grant_today"


def inbox_closed_by_rule(is_owner, roles, owner_only_figures, guest=False):
    """STAFF SCREENS (24 Dec): the inbox's FIXED rules (approvals.has_permission), asked without a refusal, for the links that lead to it:
    None when they let the person through (the owner; anyone else then goes to the owner's rule APR-VIEW, as before), else the rule that
    closes it: "guest", "D-036" (a System Manager who is no accountant, once an owner is designated) or "cashier" (a till account, also a
    manager who is a cashier too). The inbox itself keeps refusing exactly as before."""
    if is_owner:
        return None
    if guest:
        return "guest"
    if owner_only_figures:
        return "D-036"
    if "PARIS Cashier" in set(roles or ()):
        return "cashier"
    return None
