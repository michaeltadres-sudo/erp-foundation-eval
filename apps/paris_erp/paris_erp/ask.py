"""PAI-1 (D-123) "اسأل باريس" STAGE 1: a fixed list of questions, answered by tested code from the existing reports. No AI model, no free text.

- /ask: one Arabic, right-to-left phone page (public/html/ask.html) built to docs/JULES_TASK_01.md. The page holds no figure; it calls three
  GET-only methods and writes their answers as text only:
    paris_erp.ask.questions          -> [{"id", "title", "needs_branch"}]
    paris_erp.ask.branches           -> [{"name", "label"}]       ("" = every branch the viewer may see)
    paris_erp.ask.answer(question_id, branch=None) -> {"title", "as_of", "text", "figures": [{"label", "value"}], "link"}
- Every answer is built from the feature's own read function, CALLED AS THE SIGNED-IN PERSON (no elevation): the feature's own permission,
  branch and cost rules apply unchanged (F7 overdue, F15 anomalies, F19 dead stock, F22 purchase suggestions, F24 margin, F26 cash forecast,
  F29 approvals, F33 branch ranking, F18 transfer suggestions, F12 expenses, the daily report, the owner's branch targets). This module only adds its own gate in front and narrows the rows to the branches
  this person may ask about. The Arabic sentences are templates (ask_logic.py); every number in a sentence is one of the answer's figures.
- Read only: nothing is created or changed (the methods are GET only; a GET request is not committed). Nothing leaves the server.

Who may ask (D-097 action ASK-VIEW, default nobody): the owner always; another person only by the owner's rule (PARIS Permission Rule,
ASK-VIEW, Grant), per branch for a branch-restricted person (his own branches only, D-118). Fixed out whatever the rule: Guest; Administrator
and a non-owner System Manager once an owner is designated (D-036, [COMPANY_FIGURES]); a blind user (a cashier, a manager selling in his own
open shift); a cashier. A refusal is a 403 with no figure in its message, recorded in the PARIS Audit Log (access_refused, rule ASK-VIEW);
an Ask rule refuses with [ASK_OWNER] and alerts the owner (permission_rules.require). A question whose feature is not installed on this
branch is not offered and answers 417. See docs/features/PAI1.md."""
import importlib.util
import secrets

import frappe
from frappe import _
from frappe.utils import cstr, now_datetime
from werkzeug.wrappers import Response

from paris_erp import ask_logic as L
from paris_erp import branch as B
from paris_erp import permission_rules as PR

PATH = "ask"
ACTION = "ASK-VIEW"
DEFAULT_ROLES = ()
CASHIER_ROLE = "PARIS Cashier"
WHAT = "Ask PARIS"
# question -> the feature module it reads (offered only when the module is installed on this branch)
SOURCES = {"sales_today": "paris_erp.daily_report", "reorder": "paris_erp.auto_po", "overdue": "paris_erp.overdue",
           "branch_rank": "paris_erp.branch_rank", "dead_stock": "paris_erp.dead_stock", "cashflow": "paris_erp.cashflow",
           "anomalies": "paris_erp.anomaly", "approvals": "paris_erp.approvals", "margin": "paris_erp.margin",
           "sales_compare": "paris_erp.daily_report", "where_now": "paris_erp.daily_report",
           "avg_invoice": "paris_erp.daily_report", "cash_today": "paris_erp.expenses",            # PAI-3: Michael, 18-19 Dec 2026
           "supplier_dues": "paris_erp.cashflow", "transfer_suggest": "paris_erp.transfer_suggest",
           "top_sellers": "paris_erp.daily_report",                                                  # PAI-4: Michael, 18-19 Dec 2026
           "branch_target": "paris_erp.branch_target",                                               # PBT: Michael, 18-19 Dec 2026
           "customer_statement": "paris_erp.statements", "supplier_statement": "paris_erp.statements",  # PAI-3b: D-136, Michael 21 Dec 2026
           "no_sales": "paris_erp.daily_report", "salesperson_target": "paris_erp.sales_team"}
REFUSED_PAGE = ("<!doctype html><html lang=\"ar\" dir=\"rtl\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
                "<title>PARIS</title></head><body><p>مش مسموح لك تشوف الصفحة دي.</p></body></html>")


# ---------------------------------------------------------------- who may ask
def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(user and user != "Guest" and is_owner(user))


def all_branches():
    """The branches: the warehouses of the enabled POS Profiles (branch.py's definition), stock warehouses only."""
    whs = sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})
    if not whs:
        return []
    return sorted(frappe.get_all("Warehouse", filters={"name": ["in", whs], "is_group": 0}, pluck="name"))


def _fixed_out(user):
    from paris_erp import blind

    if not user or user == "Guest":
        return "NOT_ALLOWED"
    if blind.owner_only_figures(user):
        return "COMPANY_FIGURES"
    if user == "Administrator":
        return "NOT_ALLOWED"
    if blind.is_blind(user):
        return "BLIND_COUNT"
    roles = set(frappe.get_roles(user))
    if CASHIER_ROLE in roles and B.MANAGER_ROLE not in roles:
        return "NOT_ALLOWED"
    return None


def viewer(user=None):
    """{"user", "owner", "chain", "branches", "decision", "fixed", "per_branch"}. Writes nothing."""
    user = user or frappe.session.user
    if _is_owner(user):
        return {"user": user, "owner": True, "chain": True, "branches": set(), "decision": "Grant", "fixed": None, "per_branch": {}}
    fixed = _fixed_out(user)
    if fixed:
        return {"user": user, "owner": False, "chain": False, "branches": set(), "decision": "Block", "fixed": fixed, "per_branch": {}}
    if not B.is_restricted(user):
        d = PR.decide(user, ACTION, DEFAULT_ROLES)
        return {"user": user, "owner": False, "chain": d == "Grant", "branches": set(), "decision": d, "fixed": None, "per_branch": {}}
    per = {b: PR.decide(user, ACTION, DEFAULT_ROLES, branch=b) for b in sorted(set(B.user_branches(user)))}
    allowed = {b for b, d in per.items() if d == "Grant"}
    d = "Grant" if allowed else ("Ask" if "Ask" in per.values() else "Block")
    return {"user": user, "owner": False, "chain": False, "branches": allowed, "decision": d, "fixed": None, "per_branch": per}


def _refuse(code, what, branch=None):
    """Recorded (its own commit: the record of a refused attempt must survive) and refused with a 403 that carries no figure."""
    from paris_erp import audit_log

    user = frappe.session.user
    try:
        audit_log.log("access_refused", "(ask paris)", what[:140], reason=f"{ACTION}: {what} refused ({code})", branch=cstr(branch or "")[:140] or None,
                      details={"control": "ask paris", "rule": ACTION, "code": code, "attempt": what, "user": user, "request": audit_log.route(),
                               "before": {"ask_paris": "the owner, or a person he granted ASK-VIEW"}, "after": {"attempted": what}},
                      sensitivity="sensitive", rule=ACTION, route=audit_log.route(), outcome="refused")
        frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}: not allowed.").format(code, WHAT), frappe.PermissionError, title=_("PARIS"))


def refusal(user=None):
    """None when the person may open the page, else the code. Writes nothing (the page's own check)."""
    v = viewer(user)
    if v["fixed"]:
        return v["fixed"]
    if v["chain"] or v["branches"]:
        return None
    return "ASK_OWNER" if v["decision"] == "Ask" else "NOT_ALLOWED"


def _require_reader(what=WHAT):
    """The gate of every method here: the viewer, or a refusal (logged, frappe.PermissionError). Named so paris-audit's static check
    (GATES) sees it; gate is the same function."""
    v = viewer(frappe.session.user)
    if v["fixed"]:
        _refuse(v["fixed"], what)
    if v["chain"] or v["branches"]:
        return v
    if v["decision"] == "Ask":
        at = next((b for b, d in sorted(v["per_branch"].items()) if d == "Ask"), None)
        PR.require(ACTION, DEFAULT_ROLES, what, branch=at)            # [ASK_OWNER]: logged, the owner alerted
    _refuse("NOT_ALLOWED", what)


gate = _require_reader


def _branch(v, branch):
    """None (every branch the viewer may see) or one branch, checked against the server's own list (exact match)."""
    if branch is None or branch == "":
        return None
    if not isinstance(branch, str) or len(branch) > 140:
        _refuse("NOT_YOUR_BRANCH", f"{WHAT}: this branch is not yours")
    allowed = set(all_branches()) if v["chain"] else set(v["branches"])
    if branch not in allowed:
        _refuse("NOT_YOUR_BRANCH", f"{WHAT}: this branch is not yours", branch)
    return branch


def _installed(qid):
    try:
        return importlib.util.find_spec(SOURCES[qid]) is not None
    except (ImportError, ValueError, KeyError):
        return False


def _labels(names):
    names = [n for n in names if n]
    if not names:
        return {}
    rows = frappe.get_all("Warehouse", filters={"name": ["in", names]}, fields=["name", "warehouse_name"])
    return {r.name: r.warehouse_name or r.name for r in rows}


# ---------------------------------------------------------------- the methods of the page
@frappe.whitelist(methods=["GET"])
def questions():
    """The fixed questions offered on this branch."""
    _require_reader()
    return [{"id": q["id"], "title": q["title"], "needs_branch": q["needs_branch"]} for q in map(L.question, L.IDS) if _installed(q["id"])]


@frappe.whitelist(methods=["GET"])
def branches():
    """The branches this person may ask about. "" first when he may see more than one: every branch of his."""
    v = _require_reader()
    names = all_branches() if v["chain"] else sorted(v["branches"])
    labels = _labels(names)
    out = [{"name": b, "label": labels.get(b, b)} for b in names]
    if v["chain"]:
        return [{"name": "", "label": "كل الفروع"}] + out
    return ([{"name": "", "label": "كل فروعي"}] if len(out) > 1 else []) + out


@frappe.whitelist(methods=["GET"])
def answer(question_id=None, branch=None, party=None, period=None):
    """One fixed question, answered from the feature's own read function as this person. 403 refused, 417 anything else.
    PAI-3b: party (the customer / supplier typed for a statement) and period (ask_logic.PERIOD_CHOICES) only for the questions that take them."""
    if not isinstance(question_id, str) or question_id not in L.IDS:
        frappe.throw(_("[BAD_QUESTION] {0}: unknown question.").format(WHAT), frappe.ValidationError, title=_("PARIS"))
    q = L.question(question_id)
    try:
        per = L.check_period(question_id, period)
    except ValueError:
        frappe.throw(_("[BAD_PERIOD] {0}: this period is not offered for this question.").format(WHAT), frappe.ValidationError, title=_("PARIS"))
    try:
        who = L.check_party(question_id, party)
    except ValueError:
        frappe.throw(_("[BAD_PARTY] {0}: a customer or supplier is typed for a statement only.").format(WHAT), frappe.ValidationError, title=_("PARIS"))
    v = _require_reader(f"{WHAT}: {question_id}")
    b = _branch(v, branch if q["needs_branch"] else None)
    if not _installed(question_id):
        frappe.throw(_("[NOT_AVAILABLE] {0}: this question is not available yet.").format(WHAT), frappe.ValidationError, title=_("PARIS"))
    scope = [b] if b else (None if v["chain"] else sorted(v["branches"]))
    extra = {}
    if question_id in L.PERIOD_CHOICES:
        extra["period"] = per
    if question_id in L.PARTY:
        extra["party"] = who
    try:
        ans = BUILDERS[question_id](scope, v, **extra)
    except frappe.PermissionError:
        frappe.local.message_log = []     # the feature refused (and recorded it): the page shows its own words, never the feature's message
        frappe.throw(_("[NOT_ALLOWED] {0}: not allowed.").format(WHAT), frappe.PermissionError, title=_("PARIS"))
    except Exception as exc:  # noqa: BLE001
        frappe.local.message_log = []
        frappe.log_error(title="paris_erp ask", message=f"{question_id}: {cstr(exc)[:300]}")
        frappe.throw(_("[ASK_FAILED] {0}: the answer could not be built.").format(WHAT), frappe.ValidationError, title=_("PARIS"))
    return {"title": q["title"], "as_of": now_datetime().strftime("%Y-%m-%d %H:%M"), "text": ans["text"], "figures": ans["figures"],
            "link": q["link"]}


# ---------------------------------------------------------------- one reader per question (called as the signed-in person)
def _in(rows, scope, key="branch"):
    if scope is None:
        return list(rows or [])
    s = set(scope)
    return [r for r in (rows or []) if r.get(key) in s]


def _per_branch(fn, scope):
    """Call fn(branch) for each branch of the scope; a branch the feature refuses is left out; all refused -> the refusal."""
    out, refused = [], None
    for b in scope:
        try:
            out.append((b, fn(b)))
        except frappe.PermissionError as exc:
            refused = exc
    if not out and refused is not None:
        raise refused
    return out


def _sales(scope, v):
    from paris_erp import daily_report as M

    if scope is None:
        reports = M.get_daily_report()["branches"]
    else:
        reports = [r for _b, rep in _per_branch(lambda b: M.get_daily_report(branch=b), scope) for r in rep["branches"]]
    return L.sales_today(reports, _labels([r.get("branch") for r in reports]))


def _reorder(scope, v):
    from paris_erp import auto_po as M

    if scope is None:
        rep = M.get_suggestions()
        if "suppliers" in rep:
            return L.reorder_chain(rep["suppliers"])
        rows = rep.get("branch_rows") or []
    else:
        rows = [r for _b, rep in _per_branch(lambda b: M.get_suggestions(branch=b), scope) for r in _in(rep.get("branch_rows"), [_b])]
    return L.reorder_branches(rows, _labels({r.get("branch") for r in rows}))


def _overdue(scope, v):
    from paris_erp import overdue as M

    rows = _in(M.overdue_list().get("rows"), scope)
    return L.overdue(rows)


def _branch_rank(scope, v):
    from paris_erp import branch_rank as M

    rep = M.get_ranking()
    rows = _in(rep.get("rows"), scope)
    if scope is not None and not rows:
        raise frappe.PermissionError("no branch of the scope in the ranking")
    return L.branch_rank(rows, _labels([r.get("branch") for r in rows]), chain=rep.get("scope") == "chain" and scope is None)


def _dead_stock(scope, v):
    from paris_erp import dead_stock as M

    if scope is None:
        rows = M.get_alerts().get("rows") or []
    else:
        rows = [r for _b, rep in _per_branch(lambda b: M.get_alerts(branch=b), scope) for r in _in(rep.get("rows"), [_b])]
    return L.dead_stock(rows, _labels({r.get("branch") for r in rows}))


def _cashflow(scope, v):
    from paris_erp import cashflow as M

    if not v["chain"]:
        raise frappe.PermissionError("the cash forecast is company-wide")
    return L.cashflow(M.get_forecast().get("companies") or [])


def _anomalies(scope, v):
    from paris_erp import anomaly as M

    rows = _in(M.anomaly_list(days=7), scope)
    return L.anomalies([{"rule_label": r.get("rule_label"), "rule": r.get("rule"), "branch": r.get("branch")} for r in rows],
                       _labels({r.get("branch") for r in rows}))


def _approvals(scope, v):
    from paris_erp import approvals as M

    items = _in(M.inbox().get("items"), scope)
    return L.approvals(items)


def _margin(scope, v):
    from paris_erp import margin as M

    if scope is None:
        return L.margin(M.get_margin(period="week", dimension="branch"))
    reps = [rep for _b, rep in _per_branch(lambda b: M.get_margin(period="week", dimension="branch", branch=b), scope)]
    return L.margin(_sum_margin(reps))


def _sum_margin(reps):
    def tot(key):
        t = {k: sum(float((r.get(key) or {}).get(k) or 0) for r in reps) for k in ("sales", "costed_sales", "cost")}
        m = t["costed_sales"] - t["cost"]
        t.update(margin=round(m, 2), margin_pct=round(m / t["costed_sales"] * 100, 2) if t["costed_sales"] else 0)
        return t
    return {"totals": tot("totals"), "prev_totals": tot("prev_totals"), "flagged": [f for r in reps for f in (r.get("flagged") or [])]}


def _sales_compare(scope, v):
    """Michael, 18 Dec 2026: net sales (the daily report's own rule: the drawer amount, returns off) so far today / this week (from Saturday) /
    this month / this year, against the same number of days before. The daily report's own gate decides the branches (as this person)."""
    from paris_erp import clock
    from paris_erp import daily_report as M

    if scope is None:
        shown = M.has_permission()[0]
    else:
        shown = [b for b, _r in _per_branch(lambda b: M.has_permission(branch=b), scope)]
    shown = sorted(set(shown))
    periods = L.compare_periods(clock.today())
    totals, per = _period_sales(shown, periods)
    return L.sales_compare(totals, per, _labels(shown))


def _period_sales(shown, periods):
    """({key: (now, before)} for all of shown, {branch: {key: (now, before)}}): net sales by the daily report's rule (drawer amount, returns off)."""
    from frappe.query_builder.functions import Sum
    from pypika.terms import Case

    start = min(p["prev"][0] for p in periods)
    end = max(p["cur"][1] for p in periods)
    of = {r.name: r.warehouse for r in frappe.get_all("POS Profile", filters={"warehouse": ["in", shown]}, fields=["name", "warehouse"])} if shown else {}
    daily = {}
    if of:
        SI = frappe.qb.DocType("Sales Invoice")
        amount = Case().when(SI.rounded_total != 0, SI.rounded_total).else_(SI.grand_total)
        rows = (frappe.qb.from_(SI).select(SI.pos_profile, SI.posting_date, Sum(amount).as_("amount"))
                .where((SI.docstatus == 1) & SI.pos_profile.isin(list(of)) & (SI.posting_date >= start) & (SI.posting_date <= end))
                .groupby(SI.pos_profile, SI.posting_date)).run(as_dict=True)
        for r in rows:
            key = (of[r.pos_profile], r.posting_date)
            daily[key] = daily.get(key, 0.0) + float(r.amount or 0)

    def total(branches, span):
        return round(sum(a for (b, d), a in daily.items() if b in branches and span[0] <= d <= span[1]), 2)
    totals = {p["key"]: (total(shown, p["cur"]), total(shown, p["prev"])) for p in periods}
    per = {b: {p["key"]: (total([b], p["cur"]), total([b], p["prev"])) for p in periods} for b in shown}
    return totals, per


def _quiet(fn, default=None):
    """A feature's read as this person: its refusal (or any failure) leaves that part out, never the whole answer."""
    try:
        return fn()
    except frappe.PermissionError:
        frappe.local.message_log = []
        return default
    except Exception as exc:  # noqa: BLE001
        frappe.local.message_log = []
        frappe.log_error(title="paris_erp ask where_now", message=cstr(exc)[:300])
        return default


def _count_by_branch(rows, branches, key="branch"):
    out = {b: 0 for b in branches}
    for r in rows or []:
        if r.get(key) in out:
            out[r.get(key)] += 1
    return out


def _money_picture(today):
    """The owner's money picture, company-wide (every company), from the ledger: this month's sales and purchases, profit or loss (income
    minus expenses), cash and bank balances, owed to us (receivable), we owe (payable), stock at its valuation (FIFO) now. Read only."""
    from frappe.query_builder.functions import Coalesce, Sum

    m1 = today.replace(day=1)
    GE, AC = frappe.qb.DocType("GL Entry"), frappe.qb.DocType("Account")

    def ledger(cond, sign, since=None):
        q = (frappe.qb.from_(GE).join(AC).on(GE.account == AC.name)
             .select(Coalesce(Sum(GE.debit - GE.credit), 0).as_("v")).where((GE.is_cancelled == 0) & (GE.posting_date <= today) & cond))
        if since:
            q = q.where(GE.posting_date >= since)
        return round(sign * float(q.run(as_dict=True)[0].v or 0), 2)
    PI = frappe.qb.DocType("Purchase Invoice")
    purchases = (frappe.qb.from_(PI).select(Coalesce(Sum(PI.base_grand_total), 0).as_("v"))
                 .where((PI.docstatus == 1) & (PI.posting_date >= m1) & (PI.posting_date <= today))).run(as_dict=True)[0].v
    BIN = frappe.qb.DocType("Bin")
    stock = frappe.qb.from_(BIN).select(Coalesce(Sum(BIN.stock_value), 0).as_("v")).run(as_dict=True)[0].v
    sales = sum(v[0] for k, v in _period_sales(all_branches(), [{"key": "m", "cur": (m1, today), "prev": (m1, today)}])[0].items())
    return {"sales": round(sales, 2), "purchases": round(float(purchases or 0), 2),
            "profit": ledger(AC.root_type.isin(["Income", "Expense"]), -1, m1), "cash": ledger(AC.account_type.isin(["Cash", "Bank"]), 1),
            "receivable": ledger(AC.account_type == "Receivable", 1), "payable": ledger(AC.account_type == "Payable", -1), "stock": round(float(stock or 0), 2)}


def _where_now(scope, v):
    """Michael, 19 Dec 2026: "إحنا فين دلوقتي؟" - each branch in one word (good / needs watching / a problem) and why, from the features' own reads
    as this person; for the owner alone, the money picture of the whole company. Read only."""
    from paris_erp import anomaly, approvals, auto_po, clock, dead_stock, overdue
    from paris_erp import daily_report as M
    from paris_erp.owner import is_owner

    if scope is None:
        shown = M.has_permission()[0]
    else:
        shown = [b for b, _r in _per_branch(lambda b: M.has_permission(branch=b), scope)]
    shown = sorted(set(shown))
    today = clock.today()
    week = [p for p in L.compare_periods(today) if p["key"] == "week"]
    _t, per = _period_sales(shown, week)
    parts = {b: {"week": per[b]["week"]} for b in shown}
    for b in shown:
        sug = _quiet(lambda b=b: auto_po.get_suggestions(branch=b))
        if sug is not None:
            parts[b]["shortages"] = len([r for r in (sug.get("branch_rows") or []) if r.get("branch") == b and float(r.get("need") or 0) > 0])
        dead = _quiet(lambda b=b: dead_stock.get_alerts(branch=b))
        if dead is not None:
            parts[b]["dead"] = len([r for r in (dead.get("rows") or []) if r.get("branch") == b])
    for key, fn in (("anomalies", lambda: anomaly.anomaly_list(days=7)), ("approvals", lambda: approvals.inbox().get("items")),
                    ("overdue", lambda: overdue.overdue_list().get("rows"))):
        rows = _quiet(fn)
        if rows is not None:
            for b, n in _count_by_branch(rows, shown).items():
                parts[b][key] = n
    money = _quiet(lambda: _money_picture(today)) if is_owner(frappe.session.user) else None
    if is_owner(frappe.session.user) and money is None:
        money = {k: None for k, _l in L.MONEY}
    return L.where_now(parts, money, _labels(shown))


# ---------------------------------------------------------------- PAI-3 (Michael, 18-19 Dec 2026)
def _avg_invoice(scope, v):
    """Today's average invoice and pieces per invoice, from the daily report read as this person (its own gate decides the branches)."""
    from paris_erp import daily_report as M

    if scope is None:
        reports = M.get_daily_report()["branches"]
    else:
        reports = [r for _b, rep in _per_branch(lambda b: M.get_daily_report(branch=b), scope) for r in rep["branches"]]
    return L.avg_invoice(reports, _labels([r.get("branch") for r in reports]))


def _cash_balance(accounts, today):
    """The GL balance (debit - credit, not cancelled, up to today) of these accounts. Read only."""
    from frappe.query_builder.functions import Coalesce, Sum

    if not accounts:
        return 0.0
    GE = frappe.qb.DocType("GL Entry")
    v = (frappe.qb.from_(GE).select(Coalesce(Sum(GE.debit - GE.credit), 0).as_("v"))
         .where((GE.is_cancelled == 0) & (GE.posting_date <= today) & GE.account.isin(list(accounts)))).run(as_dict=True)[0].v
    return round(float(v or 0), 2)


def _expenses_today(branch, today):
    """The branch's expenses dated today, as the expenses feature itself counts them: Posted (its monthly report counts only these) and the
    ones waiting (Pending Approval). Read only."""
    from frappe.query_builder.functions import Count, Sum

    from paris_erp import expenses as X

    E = frappe.qb.DocType(X.DT)
    rows = (frappe.qb.from_(E).select(E.status, Sum(E.amount).as_("amount"), Count(E.name).as_("n"))
            .where((E.branch == branch) & (E.expense_date == today) & E.status.isin(["Posted", "Pending Approval"]))
            .groupby(E.status)).run(as_dict=True)
    by = {r.status: r for r in rows}
    posted, waiting = by.get("Posted"), by.get("Pending Approval")
    return {"spent": round(float(posted.amount or 0), 2) if posted else 0.0, "spent_count": int(posted.n or 0) if posted else 0,
            "pending": int(waiting.n or 0) if waiting else 0}


def _cash_today(scope, v):
    """For each branch of the scope: today's expenses, for a branch where this person may view expenses (expenses.allowed EXP-VIEW, as him:
    branch isolation and D-036 included); the cash in the branch's own cash accounts now (expenses.branch_accounts, a GL balance) for the
    owner alone. Every branch refused -> the refusal (_per_branch). Read only."""
    from paris_erp import clock
    from paris_erp import expenses as X
    from paris_erp.owner import is_owner

    user = frappe.session.user
    owner = bool(v.get("owner")) and bool(is_owner(user))
    today = clock.today()
    branches = all_branches() if scope is None else list(scope)

    def one(b):
        if not X.allowed(user, "EXP-VIEW", b):
            raise frappe.PermissionError("the expenses of this branch are not open to this person")
        return _expenses_today(b, today)
    got = _per_branch(one, branches)
    rows, accounts = [], set()
    for b, e in got:
        row = dict(e, branch=b)
        if owner:
            accs = X.branch_accounts(b)
            accounts.update(accs)
            row["cash"] = _cash_balance(accs, today)
        rows.append(row)
    total = _cash_balance(sorted(accounts), today) if owner else None
    return L.cash_today(rows, _labels([r["branch"] for r in rows]), total)


# ---------------------------------------------------------------- PAI-4 (Michael, 18-19 Dec 2026)
DUE_DAYS = 7          # "this week" of the supplier dues: from today to 7 days ahead


def _supplier_dues(scope, v):
    """The owner alone (no feature exposes the dues by supplier; F26's cash forecast reads them company-wide for the owner by default but never
    names a supplier): every company's submitted purchase invoices still owed, each split by its payment schedule exactly as F26 does
    (cashflow._schedules + cashflow_logic.allocate: what is paid consumes the earliest instalments), into overdue (due before today) and due
    from today to DUE_DAYS ahead, per supplier. A payable, not an item cost. Read only."""
    import datetime

    from frappe.utils import flt, getdate

    from paris_erp import cashflow as CF
    from paris_erp import cashflow_logic as CL
    from paris_erp import clock
    from paris_erp.owner import is_owner

    if not (v.get("owner") and is_owner(frappe.session.user)):
        raise frappe.PermissionError("the supplier dues are the owner's")
    today = clock.today()
    end = today + datetime.timedelta(days=DUE_DAYS)
    invs = frappe.get_all("Purchase Invoice", filters={"docstatus": 1, "outstanding_amount": [">", CL.TOL]},
                          fields=["name", "supplier", "supplier_name", "posting_date", "due_date", "grand_total", "rounded_total", "outstanding_amount"],
                          limit_page_length=0)
    sched = CF._schedules("Purchase Invoice", [i.name for i in invs])
    rows = []
    for i in invs:
        total = flt(i.rounded_total) or flt(i.grand_total)
        over = week = 0.0
        for d, a in CL.allocate(total, i.outstanding_amount, sched.get(i.name, []), getdate(i.due_date or i.posting_date)):
            if d < today:
                over += a
            elif d <= end:
                week += a
        rows.append({"supplier": i.supplier_name or i.supplier, "overdue": over, "week": week})
    return L.supplier_dues(rows)


def _transfer_suggest(scope, v):
    """F18's own list (transfer_suggest.list_suggestions, Open lines) read as this person: its gate (TRS-VIEW, the fixed refusals, a
    branch-scoped person his own branches only, the other branch's figures dropped) decides; then narrowed to the lines touching the branches
    of the question. A viewer who is not chain-wide here reads the other side of a line as "another branch" (never its name). Read only."""
    from paris_erp import transfer_suggest as M

    rep = M.list_suggestions(status="Open", limit=2000)
    rows = rep.get("rows") or []
    if scope is not None:
        s = set(scope)
        if rep.get("scope") != "chain" and not s & set(rep.get("scope") or ()):
            raise frappe.PermissionError("no branch of the question is open to this person in the transfer suggestions")
        rows = [r for r in rows if r.get("from_branch") in s or r.get("to_branch") in s]
    visible = None if v.get("chain") else set(scope or ())
    names = {b for r in rows for b in (r.get("from_branch"), r.get("to_branch")) if b and (visible is None or b in visible)}
    lines = [{"item_code": r.get("item_code"), "item_name": r.get("item_name"), "from_branch": r.get("from_branch"), "to_branch": r.get("to_branch"),
              "qty": r.get("qty")} for r in rows]
    return L.transfer_suggest(lines, _labels(sorted(names)), visible)


def _size_colour_words():
    """The owner's size / colour attribute words of F23 (size_curve settings), else their defaults."""
    from paris_erp import size_curve_logic as SL

    try:
        from paris_erp import size_curve

        cfg = size_curve.settings()
        return cfg["szc_size_attributes"], cfg["szc_colour_attributes"]
    except Exception:  # noqa: BLE001
        frappe.local.message_log = []
        return SL.keywords(SL.TEXT_DEFAULTS["szc_size_attributes"]), SL.keywords(SL.TEXT_DEFAULTS["szc_colour_attributes"])


def _top_sellers(scope, v, period=None):
    """This week's (from Saturday) best and slowest sellers, pieces per item (variant) with its size and colour. The branches are the ones the
    daily report's own gate gives this person (has_permission, as him); the rows are counted by the daily report's own rule (submitted sales
    invoices of the branch's POS Profiles, returns off, item rows saved with their invoice: daily_report._trusted_children). Pieces only: no
    price, cost or value is read into the answer. Read only."""
    from paris_erp import clock
    from paris_erp import daily_report as M
    from paris_erp import size_curve_logic as SL

    if scope is None:
        shown = M.has_permission()[0]
    else:
        shown = [b for b, _r in _per_branch(lambda b: M.has_permission(branch=b), scope)]
    shown = sorted(set(shown))
    start, end = L.period_span(period or "week", clock.today())             # PAI-3b: the period asked (this week by default, unchanged)
    profiles = B.profiles_of_branches(shown)
    names = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "is_return": 0, "pos_profile": ["in", profiles],
                                                     "posting_date": ["between", [start, end]]}, pluck="name", limit_page_length=0) if profiles else []
    agg = {}
    for part in range(0, len(names), 500):
        for it in M._trusted_children("Sales Invoice Item", "Sales Invoice", names[part:part + 500], ["item_code", "item_name", "qty"]):
            if not it.item_code:
                continue
            a = agg.setdefault(it.item_code, {"item_code": it.item_code, "item_name": it.item_name or it.item_code, "qty": 0.0})
            a["qty"] += float(it.qty or 0)
    if agg:
        size_keys, colour_keys = _size_colour_words()
        attrs = {}
        codes = sorted(agg)
        for part in range(0, len(codes), 500):
            for a in frappe.get_all("Item Variant Attribute", filters={"parent": ["in", codes[part:part + 500]], "parenttype": "Item"},
                                    fields=["parent", "attribute", "attribute_value"], order_by="parent asc, idx asc", limit_page_length=0):
                attrs.setdefault(a.parent, []).append((a.attribute, a.attribute_value))
        for code, a in agg.items():
            a["size"], a["colour"] = SL.size_colour(attrs.get(code, []), size_keys, colour_keys)
    return L.top_sellers(list(agg.values()), shown, _labels(shown), None if period in (None, "week") else L.PERIOD_WORDS[period])


# ---------------------------------------------------------------- PBT (Michael, 18-19 Dec 2026)
def _pieces_sold(branch, start, end):
    """Pieces sold in the branch from start to end, as the daily report counts them: the item rows (saved with their invoice:
    daily_report._trusted_children) of submitted, non-return sales invoices of the branch's POS Profiles."""
    from paris_erp import daily_report as M

    profiles = B.profiles_of_branches([branch])
    if not profiles:
        return 0.0
    names = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "is_return": 0, "pos_profile": ["in", profiles],
                                                     "posting_date": ["between", [start, end]]}, pluck="name", limit_page_length=0)
    total = 0.0
    for part in range(0, len(names), 500):
        total += sum(float(it.qty or 0) for it in M._trusted_children("Sales Invoice Item", "Sales Invoice", names[part:part + 500], ["qty"]))
    return round(total, 2)


def _branch_target(scope, v):
    """The owner alone (the targets are his: paris_erp.branch_target): each target of the question's branches shown today (its period holds
    today, or ended in the last 7 days) against the net sales of the branch from its start to today (or its end), by the same rule as the
    sales comparison (_period_sales: the drawer amount of submitted invoices, returns off); pieces too when the target has them. Read only."""
    from paris_erp import branch_target as T
    from paris_erp import clock
    from paris_erp.owner import is_owner

    if not (v.get("owner") and is_owner(frappe.session.user)):
        raise frappe.PermissionError("the branch targets are the owner's")
    today = clock.today()
    branches = all_branches() if scope is None else list(scope)
    rows = []
    for t in T.current_targets(branches, today):
        upto = min(today, t.to_date)
        span = [{"key": "t", "cur": (t.from_date, upto), "prev": (t.from_date, upto)}]
        achieved = _period_sales([t.branch], span)[0]["t"][0]
        pieces = _pieces_sold(t.branch, t.from_date, upto) if int(t.target_pieces or 0) > 0 else None
        rows.append({"branch": t.branch, "occasion": t.occasion, "from_date": t.from_date, "to_date": t.to_date, "target_value": t.target_value,
                     "achieved": achieved, "target_pieces": int(t.target_pieces or 0), "pieces": pieces})
    return L.branch_target(rows, branches, _labels(branches), today)


# ---------------------------------------------------------------- PAI-3b (D-136, Michael 21 Dec 2026)
def _find_party(kind, text, visible):
    """The parties (code, name) of this kind whose code or name is the text (both: two parties of one name are both listed, to choose by code),
    else whose name holds it (at most 50 looked at), kept only when visible(code) (the reader's own scope). Never matched on a phone. Read only."""
    dt, field = ("Customer", "customer_name") if kind == "customer" else ("Supplier", "supplier_name")
    rows = {r.name: r for r in frappe.get_all(dt, filters={field: text}, fields=["name", field], order_by="name asc", limit=50)}
    code = frappe.get_all(dt, filters={"name": text}, fields=["name", field], limit=1)
    if code and code[0].get(field) != text and code[0].name not in rows:
        rows = {}                       # the exact code of one party whose name is another: that party alone
    for r in code:
        rows.setdefault(r.name, r)
    rows = sorted(rows.values(), key=lambda r: r.name)
    if not rows and len(text) >= 3:
        like = "%" + text.replace("\\", "").replace("%", "").replace("_", "") + "%"
        rows = frappe.get_all(dt, filters={field: ["like", like]}, fields=["name", field], order_by="name asc", limit=50)
    return [(r.name, r.get(field) or r.name) for r in rows if visible(r.name)]


def _customer_statement(scope, v, period=None, party=None):
    """F11's figures of one customer for the period, every company: statements._compute (GL Entry: opening, invoices, returns, payments,
    adjustments, closing; Payment Ledger Entry: the part past its due date). The statement feature's own reader gate first (STM-VIEW, D-036:
    statements._viewer, as this person); a branch-scoped reader (or a question limited to some branches) sees a customer only when every invoice
    of his was sold in one of those branches (statements._branch_of_customer, F11's rule) - any other customer reads "not found", as one that does
    not exist. No contact detail is read. Read only."""
    from paris_erp import clock
    from paris_erp import statements as S

    user = frappe.session.user
    if not S._viewer(user):
        raise frappe.PermissionError("the customer statements are not open to this person")
    if not party:
        return L.party_prompt("customer")
    companies = S._companies()
    limited = (scope is not None) or B.is_restricted(user)
    allowed = set(scope or ()) if scope is not None else set()
    if B.is_restricted(user):
        allowed = (allowed or set(B.user_branches(user))) & set(B.user_branches(user))

    def visible(code):
        if not limited:
            return True
        branches = {S._branch_of_customer(code, c) for c in companies} - {None}
        return len(branches) == 1 and next(iter(branches)) in allowed
    found = _find_party("customer", party, visible)
    if not found:
        return L.party_not_found("customer")
    if len(found) > 1:
        return L.party_choices("customer", found)
    code, name = found[0]
    start, end = L.period_span(period or "month", clock.today())
    total = dict.fromkeys(L.STATEMENT_FIGURES, 0.0)
    late = 0.0
    for c in companies:
        _rows, fig, od = S._compute(code, c, start, end)
        for k in L.STATEMENT_FIGURES:
            total[k] += float(fig.get(k) or 0)
        late += float(od or 0)
    return L.customer_statement(name, total, late, L.PERIOD_WORDS[period or "month"])


def _supplier_statement(scope, v, period=None, party=None):
    """One supplier's ledger for the period, every company (ask_logic.supplier_figures: F11's rule mirrored), and what is past its due date (his
    submitted purchase invoices still owed whose due date has passed). What the company buys is a purchase value: the owner, or a chain-wide
    person who may read purchase costs (cost_guard.sees_cost, PUR-VIEW; never a branch-scoped person, a cashier or D-036). No contact detail is
    read. Read only."""
    from frappe.query_builder.functions import Coalesce, Sum

    from paris_erp import clock
    from paris_erp import cost_guard

    user = frappe.session.user
    if not (v.get("chain") and not B.is_restricted(user) and cost_guard.sees_cost(user)):
        raise frappe.PermissionError("the supplier statements are for the owner and the purchase cost readers")
    if not party:
        return L.party_prompt("supplier")
    found = _find_party("supplier", party, lambda code: True)
    if not found:
        return L.party_not_found("supplier")
    if len(found) > 1:
        return L.party_choices("supplier", found)
    code, name = found[0]
    start, end = L.period_span(period or "month", clock.today())
    rows = frappe.get_all("GL Entry", filters={"party_type": "Supplier", "party": code, "is_cancelled": 0, "posting_date": ["<=", end]},
                          fields=["posting_date", "voucher_type", "voucher_no", "debit", "credit"], order_by="posting_date asc, creation asc",
                          limit_page_length=0)
    pis = sorted({r.voucher_no for r in rows if r.voucher_type == "Purchase Invoice"})
    rets = set(frappe.get_all("Purchase Invoice", filters={"name": ["in", pis], "is_return": 1}, pluck="name")) if pis else set()
    for r in rows:
        r["is_return"] = 1 if r.voucher_no in rets else 0
    fig = L.supplier_figures(rows, start, end)
    PI = frappe.qb.DocType("Purchase Invoice")
    late = (frappe.qb.from_(PI).select(Coalesce(Sum(PI.outstanding_amount), 0).as_("v"))
            .where((PI.docstatus == 1) & (PI.supplier == code) & (PI.is_return == 0) & (PI.outstanding_amount > 0) & (PI.due_date < end))).run(as_dict=True)[0].v
    return L.supplier_statement(name, fig, float(late or 0), L.PERIOD_WORDS[period or "month"])


def _no_sales(scope, v, period=None):
    """Items with stock in a branch (Bin.actual_qty > 0, pieces) and no piece sold there in the period, by the daily report's own counting
    (submitted, non-return sales invoices of the branch's POS Profiles, item rows saved with their invoice). The branches are the ones the daily
    report's gate gives this person (has_permission, as him). Pieces only: no price, cost or value is read. Read only."""
    from paris_erp import clock
    from paris_erp import daily_report as M
    from paris_erp import size_curve_logic as SL

    if scope is None:
        shown = M.has_permission()[0]
    else:
        shown = [b for b, _r in _per_branch(lambda b: M.has_permission(branch=b), scope)]
    shown = sorted(set(shown))
    start, end = L.period_span(period or "month", clock.today())
    rows = []
    for b in shown:
        profiles = B.profiles_of_branches([b])
        names = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "is_return": 0, "pos_profile": ["in", profiles],
                                                         "posting_date": ["between", [start, end]]}, pluck="name", limit_page_length=0) if profiles else []
        sold = set()
        for part in range(0, len(names), 500):
            sold.update(it.item_code for it in M._trusted_children("Sales Invoice Item", "Sales Invoice", names[part:part + 500], ["item_code"]))
        for bin_ in frappe.get_all("Bin", filters={"warehouse": b, "actual_qty": [">", 0]}, fields=["item_code", "actual_qty"], limit_page_length=0):
            if bin_.item_code not in sold:
                rows.append({"branch": b, "item_code": bin_.item_code, "stock": float(bin_.actual_qty or 0)})
    if rows:
        codes = sorted({r["item_code"] for r in rows})
        names_of, attrs = {}, {}
        for part in range(0, len(codes), 500):
            chunk = codes[part:part + 500]
            names_of.update(dict(frappe.get_all("Item", filters={"name": ["in", chunk]}, fields=["name", "item_name"], as_list=True)))
            for a in frappe.get_all("Item Variant Attribute", filters={"parent": ["in", chunk], "parenttype": "Item"},
                                    fields=["parent", "attribute", "attribute_value"], order_by="parent asc, idx asc", limit_page_length=0):
                attrs.setdefault(a.parent, []).append((a.attribute, a.attribute_value))
        size_keys, colour_keys = _size_colour_words()
        for r in rows:
            r["item_name"] = names_of.get(r["item_code"]) or r["item_code"]
            r["size"], r["colour"] = SL.size_colour(attrs.get(r["item_code"], []), size_keys, colour_keys)
    return L.no_sales(rows, shown, _labels(shown), L.PERIOD_WORDS[period or "month"])


def _salesperson_target(scope, v, period=None):
    """F5's own report (sales_team.sales_team_report, as this person: its gate, its branch scope, values hidden where it hides them) for this
    month or the month before, narrowed to the question's branches: pieces against the monthly target per salesperson, the value only when the
    report showed values. What a salesperson earns is not read into the answer. Read only."""
    from paris_erp import clock
    from paris_erp import sales_team as M

    month = L.month_key(period or "month", clock.today())
    if scope is None:
        reps = [M.sales_team_report(month=month)]
        shown = all_branches() if v.get("chain") else sorted(v.get("branches") or ())
    else:
        got = _per_branch(lambda b: M.sales_team_report(month=month, branch=b), scope)
        reps = [r for _b, r in got]
        shown = [b for b, _r in got]
    values = all(r.get("values_shown") for r in reps)
    rows = []
    for rep in reps:
        for r in rep.get("rows") or []:
            if r.get("branch") not in shown:
                continue
            row = {"name": r.get("name") or r.get("sales_person"), "branch": r.get("branch"), "net_pieces": r.get("net_pieces"),
                   "target_pieces": r.get("target_pieces")}
            if values:
                row.update(net_value=r.get("net_value"), target_value=r.get("target_value"))
            rows.append(row)
    return L.salesperson_target(rows, shown, _labels(shown), L.PERIOD_WORDS[period or "month"], values=values)


BUILDERS = {"sales_today": _sales, "reorder": _reorder, "overdue": _overdue, "branch_rank": _branch_rank, "dead_stock": _dead_stock,
            "cashflow": _cashflow, "anomalies": _anomalies, "approvals": _approvals, "margin": _margin, "sales_compare": _sales_compare, "where_now": _where_now,
            "avg_invoice": _avg_invoice, "cash_today": _cash_today, "supplier_dues": _supplier_dues, "transfer_suggest": _transfer_suggest,
            "top_sellers": _top_sellers, "branch_target": _branch_target,
            "customer_statement": _customer_statement, "supplier_statement": _supplier_statement, "no_sales": _no_sales,
            "salesperson_target": _salesperson_target}


# ---------------------------------------------------------------- the page
class AskPage:
    """hooks.page_renderer: /ask (the owner, or a person he granted ASK-VIEW). The page holds no figure."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == PATH

    @staticmethod
    def _headers(r, nonce=None):
        r.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        if nonce:
            r.headers["Content-Security-Policy"] = (f"default-src 'self'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self' data:; "
                                                    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return r

    def render(self):
        user = frappe.session.user
        if not user or user == "Guest":
            r = Response("", status=302)
            r.headers["Location"] = "/login?redirect-to=/" + PATH
            return self._headers(r)
        if refusal(user):
            return self._headers(Response(REFUSED_PAGE, status=403, mimetype="text/html"))
        nonce = secrets.token_urlsafe(16)
        with open(frappe.get_app_path("paris_erp", "public", "html", "ask.html"), encoding="utf-8") as fh:
            body = fh.read().replace("{{NONCE}}", nonce)
        return self._headers(Response(body, status=200, mimetype="text/html"), nonce)
