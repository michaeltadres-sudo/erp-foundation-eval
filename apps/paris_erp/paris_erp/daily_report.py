"""T3: the daily branch report inside PARIS ERP (no WhatsApp: sending through the official WhatsApp API is a separate owner decision).
One report per branch (a branch is the warehouse of its POS Profiles, paris_erp.branch) and per day: sales total and count, returns,
discounts, payment methods, the cash drawer's expected vs counted amounts (the submitted POS Closing Entries of the day), top items,
items out of stock, alerts. Arithmetic in daily_report_logic.py (pure, unit-tested); this file only decides who may read and reads.

Desk page /app/paris-daily-report (Arabic, right to left, made for a phone); the same data through
GET /api/method/paris_erp.daily_report.get_daily_report?day=YYYY-MM-DD&branch=<warehouse>.

Who may read (has_permission, the only gate; every route goes through it):
- D-036 (fixed): Administrator and a non-accountant System Manager see no figures once an owner is designated ([COMPANY_FIGURES], logged).
- Blind count (fixed, D-032 / D-034): a cashier, any branch user without the manager role, and a branch manager while he has his own
  open shift (he could add up his drawer's expected cash) are refused ([BLIND_COUNT]); no per-person rule opens it to them.
- D-097: RPT-DAILY-VIEW is the owner's per-person choice (Grant / Ask / Block, paris_erp.permission_rules). Default: the owner (always) and
  PARIS Branch Manager. An accountant or a System Manager reads only with the owner's grant.
- Branch isolation (fixed): a branch-restricted user reads the branches of the POS Profiles he is listed on, never another, whatever rule;
  the owner and chain-wide users (with the grant) read every branch. A refused branch is [NOT_YOUR_BRANCH] and is logged.
Nothing here reads or returns a cost (valuation, incoming rate, margin): managers never see cost (daily_report_logic.assert_no_cost)."""
import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import add_days, flt

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import daily_report_logic as L

ACTION = "RPT-DAILY-VIEW"
DEFAULT_ROLES = ("PARIS Branch Manager",)
ACTIONS = {ACTION: DEFAULT_ROLES}          # D-097: the owner changes these per person in PARIS Permission Rule
OOS_LOOKBACK_DAYS = 30                     # "out of stock" = sold in the branch in the last 30 days and nothing left in its warehouse now
OOS_LIMIT = 30
WHAT = "Daily branch report"


def all_branches():
    """Every branch: the warehouses of the enabled POS Profiles."""
    return sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})


def _refuse(code, what, asked=None):
    from paris_erp import audit_log

    # the refusal rolls the request back: the record is written after it (audit_log.flush_deferred, after_request)
    audit_log.defer("permission_refused", None, None, reason=what,
                    details={"action": ACTION, "code": code, "branch_asked": str(asked)[:140] if asked is not None else None, "user": frappe.session.user})
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}").format(code, what), frappe.PermissionError, title=_("PARIS daily report"))


def has_permission(user=None, branch=None):
    """The gate of the report. Returns (branches to show, branches the user may pick); refuses otherwise (see the module docstring)."""
    from paris_erp import blind
    from paris_erp import owner
    from paris_erp import permission_rules as PR

    user = user or frappe.session.user
    if not user or user == "Guest":
        _refuse("NOT_ALLOWED", f"{WHAT}: sign in first", branch)
    if blind.owner_only_figures(user):
        blind._closed(WHAT)                    # D-036: [COMPANY_FIGURES], logged
    if blind.is_blind(user):
        _refuse("BLIND_COUNT", f"{WHAT}: not open to a cashier, nor to a manager while he sells in his own open shift (blind count)", branch)
    chain = owner.is_owner(user) or not B.is_restricted(user)
    candidates = all_branches() if chain else B.user_branches(user)
    granted = [b for b in candidates if PR.decide(user, ACTION, DEFAULT_ROLES, b) == "Grant"]
    if branch is not None:
        # exact match on the server's own list: the database compares ids without case or trailing spaces, Python does not
        if not isinstance(branch, str) or branch not in candidates:
            _refuse("NOT_YOUR_BRANCH", f"{WHAT}: this branch is not yours", branch)
        PR.require(ACTION, DEFAULT_ROLES, f"{WHAT} of {branch}", branch=branch, user=user)      # Ask / Block: refused, logged, owner alerted
        return [branch], granted
    if not granted:
        # refused for every branch he has (a Block or Ask rule), or he has no branch at all
        PR.require(ACTION, DEFAULT_ROLES, WHAT, branch=candidates[0] if candidates else None, user=user)
    return granted, granted


def _trusted_children(child, parent_dt, names, fields):
    """Child rows saved WITH their submitted parent (the row carries the parent's creation stamp; review 8 R8-1, see drawer.trusted_payments):
    a row inserted on its own into a submitted document is not counted."""
    if not names:
        return []
    c, p = DocType(child), DocType(parent_dt)
    return (frappe.qb.from_(c).join(p).on(p.name == c.parent)
            .select(c.parent, *[c[f] for f in fields])
            .where((c.parenttype == parent_dt) & c.parent.isin(names) & (p.docstatus == 1) & (c.creation == p.creation))
            .orderby(c.parent).orderby(c.idx).run(as_dict=True))


def _out_of_stock(branch, profiles, day):
    si, sii = DocType("Sales Invoice"), DocType("Sales Invoice Item")
    rows = (frappe.qb.from_(sii).join(si).on(si.name == sii.parent).select(sii.item_code, sii.item_name).distinct()
            .where((sii.parenttype == "Sales Invoice") & (si.docstatus == 1) & (si.is_return == 0) & si.pos_profile.isin(profiles)
                   & (si.posting_date >= add_days(day, -OOS_LOOKBACK_DAYS)) & (si.posting_date <= day)).run(as_dict=True))
    names = {r.item_code: r.item_name for r in rows if r.item_code}
    if not names:
        return []
    stock_items = set(frappe.get_all("Item", filters={"name": ["in", list(names)], "is_stock_item": 1}, pluck="name"))
    qty = {b.item_code: flt(b.actual_qty) for b in frappe.get_all("Bin", filters={"warehouse": branch, "item_code": ["in", list(stock_items) or [""]]},
                                                                    fields=["item_code", "actual_qty"])}
    out = [{"item_code": c, "item_name": names[c], "actual_qty": qty.get(c, 0.0)} for c in sorted(stock_items) if qty.get(c, 0.0) <= 0]
    return out[:OOS_LIMIT]


def _events(branch, day):
    from paris_erp.reason_rules import day_bounds

    start, end = day_bounds(day)
    rows = frappe.get_all("PARIS Audit Log", filters=[["branch", "=", branch], ["event", "in", list(L.EVENT_LABELS)], ["logged_at", ">=", start],
                                                      ["logged_at", "<", end]], pluck="event")
    out = {}
    for e in rows:
        out[e] = out.get(e, 0) + 1
    return out


def branch_report(branch, day):
    """The report of one branch and one day (the caller has passed has_permission for this branch)."""
    from paris_erp import shift_guard
    from paris_erp.drawer import trusted_payments

    profiles = B.profiles_of_branches([branch])
    company = frappe.db.get_value("Warehouse", branch, "company")
    invoices, items, payments, closings, opens, oos, events, pending = [], [], [], [], [], [], {}, 0
    if profiles:
        invoices = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                                  fields=["name", "is_return", "grand_total", "rounded_total", "discount_amount", "change_amount", "account_for_change_amount"],
                                  order_by="name asc")
        names = [i.name for i in invoices]
        items = _trusted_children("Sales Invoice Item", "Sales Invoice", names, ["item_code", "item_name", "qty", "rate", "price_list_rate", "amount"])
        payments = [{"mode_of_payment": p.mode_of_payment, "amount": p.amount}
                    for p in trusted_payments([frappe._dict(i, doctype="Sales Invoice") for i in invoices])] if invoices else []
        heads = [c for c in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                                           fields=["name", "user", "status"], order_by="creation asc") if (c.status or "") != "Failed"]
        rows = _trusted_children("POS Closing Entry Detail", "POS Closing Entry", [c.name for c in heads], ["mode_of_payment", "expected_amount", "closing_amount"])
        closings = [{"name": c.name, "user": c.user, "rows": [r for r in rows if r.parent == c.name]} for c in heads]
        for p in profiles:
            opens += shift_guard.open_shifts(pos_profile=p)
        oos = _out_of_stock(branch, profiles, day)
        pending = frappe.db.count("PARIS Cash Move", {"docstatus": 0, "approval_status": "Pending", "pos_profile": ["in", profiles]})
    events = _events(branch, day)
    return L.build(branch, day, invoices, items, payments, closings, opens, oos, events, pending, company=company)



def _last_sales_day(branches, day):
    """The last day before `day` with a submitted sale (not a return) in these branches only, or None (the owner's remark, 24 Dec)."""
    profiles = B.profiles_of_branches(list(branches or []))
    if not profiles:
        return None
    v = frappe.db.get_value("Sales Invoice", {"docstatus": 1, "is_return": 0, "pos_profile": ["in", profiles], "posting_date": ["<", day]},
                            "posting_date", order_by="posting_date desc")
    return str(v) if v else None


@frappe.whitelist(methods=["GET", "POST"])
def get_daily_report(day: str | None = None, branch: str | None = None):
    """{day, branches: [report per branch], allowed_branches, chain: totals over the branches shown (more than one), is_owner}."""
    from paris_erp import owner

    # 24 Dec (trial): an empty value is no choice (an older page sent branch="" for "all my branches"); any other text is checked as before
    branch = None if branch == "" else branch
    day = None if day == "" else day
    shown, allowed = has_permission(branch=branch)
    try:
        d = L.parse_day(day, clock.today())
    except ValueError as exc:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(exc), title=_("PARIS daily report"))
    reports = [branch_report(b, d) for b in shown]
    empty = bool(reports) and not any(r.get("sales", {}).get("count") for r in reports)
    return {"day": str(d), "branches": reports, "allowed_branches": allowed,
            "chain": L.chain_totals(reports) if len(reports) > 1 else None, "is_owner": bool(owner.is_owner(frappe.session.user)),
            "last_sales_day": _last_sales_day(shown, d) if empty else None}
