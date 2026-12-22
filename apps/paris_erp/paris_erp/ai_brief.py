"""AI-1 (D-127 (1), D-126 rules, D-136): the AI morning brief. On top of the F20 morning summary (morning_summary.py), the free Gemini API
writes at most 3 actions for today from facts the program computed itself. See docs/features/AI1.md.

- Off by default: PARIS Settings "ai_brief_enabled" (permission level 1). Only the owner switches it on, signed in as himself (with his
  step-up code when the access guard enforces); switching it off is always allowed (the safe direction); both are logged (ai_brief_switch).
  The key and model id are PAI-2's (site config paris_gemini_api_key / paris_gemini_model): never stored, never logged, sent in a header only.
- Facts (collect): yesterday's net sales per branch against the same weekday a week earlier (F20's own reading, morning_summary.f_sales),
  returns and discounts against their daily average of the 28 days before (the daily report's own rules), drawer differences per branch and
  per cashier (submitted POS Closing Entries), items about to run out (F22's own branch rows, auto_po.branch_data: no supplier, no cost) and
  yesterday's unusual cases (F15, cost rules left out). Aggregates only; a cashier goes by a pseudonym, his name is put back after the check.
  ai_brief_logic.assert_safe refuses facts that hold a customer, supplier or person's name, a phone, an e-mail or a cost word.
- Scope: the receiving person's own branches (the people of "اسأل باريس", ask.viewer: the owner every branch; a person the owner granted
  ASK-VIEW his granted branches only). The F20 message goes to the owner alone, so its section covers every branch.
- The model has no tool. Every number of its answer must be a number of the facts (ai_brief_logic.check); otherwise, and on an outage, a quota
  refusal, a blocked or empty answer, no key, or the switch off, the brief goes out without the AI part (the F20 message as before).
- Every call is logged (PARIS Audit Log, event ai_brief, owner sensitivity): mode, reason, the answer as the model wrote it (pseudonyms), the
  invented numbers; never the key.
- Writes nothing but that log; the F20 row stays only queued (PARIS WhatsApp Message, Pending, owner only): nothing is sent."""
import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate

from paris_erp import ai_brief_logic as BL
from paris_erp import ask_ai_logic as X

SETTINGS = "PARIS Settings"
SWITCH = "ai_brief_enabled"
WHAT = "AI morning brief"
EVENT = "ai_brief"
TIMEOUT = 25


# ---------------------------------------------------------------- the switch (owner only to switch on)
def enabled():
    return bool(cint(frappe.db.get_single_value(SETTINGS, SWITCH)))


def validate_settings(doc, method=None):
    """PARIS Settings validate: switching the brief on is the owner's alone (his own session; his step-up code when enforcing). Off always."""
    from paris_erp import limits
    from paris_erp.owner import is_owner

    if limits._skip():
        return
    before = doc.get_doc_before_save()
    old = cint(before.get(SWITCH)) if before is not None else cint(frappe.db.get_single_value(SETTINGS, SWITCH))
    new = cint(doc.get(SWITCH))
    if old == new:
        return
    if new:
        from paris_erp import access_control as AC

        if not is_owner(frappe.session.user):
            limits._refuse_owner(_("Switching on the AI morning brief (facts go to Google's free Gemini API)"))
        if AC.mode() == "enforce":
            if not AC._owner_himself():
                limits._refuse_owner(_("Switching on the AI morning brief with an API key or another kind of session"))
            if AC._stepup_needed():
                AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {SWITCH}", why="step-up required")
    doc.flags.paris_ai_brief_switch = {"before": old, "after": new}


def on_update_settings(doc, method=None):
    info = doc.flags.get("paris_ai_brief_switch")
    doc.flags.paris_ai_brief_switch = None
    if not info:
        return
    from paris_erp import audit_log

    audit_log.log("ai_brief_switch", SETTINGS, SETTINGS, reason=f"AI morning brief switched {'on' if info['after'] else 'off'}", branch="(ai brief)",
                  details={"control": "ai morning brief", "before": {SWITCH: info["before"]}, "after": {SWITCH: info["after"]}},
                  sensitivity="owner", outcome="allowed", rule="AI-BRIEF", route=audit_log.route())


# ---------------------------------------------------------------- the model (replaced by a recorder in the tests: nothing leaves a test machine)
def _post(url, body, key, timeout):
    from paris_erp import ask_ai

    return ask_ai._post(url, body, key, timeout)


def _config():
    from paris_erp import ask_ai

    return ask_ai._config()


# ---------------------------------------------------------------- the facts (deterministic reads)
def _profiles(branch):
    return frappe.get_all("POS Profile", filters={"warehouse": branch, "disabled": 0}, pluck="name")


def _money_block(branch, day):
    """Yesterday's returns and discounts of one branch and their daily average over the AVG_DAYS days before (the daily report's rules)."""
    from paris_erp import daily_report as DR
    from paris_erp import daily_report_logic as DL

    profiles = _profiles(branch)
    if not profiles:
        return {"returns_count": 0, "returns_total": 0.0, "returns_avg": 0.0, "discount_total": 0.0, "discount_avg": 0.0}
    start = add_days(day, -BL.AVG_DAYS)
    inv = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": ["between", [start, day]], "pos_profile": ["in", profiles]},
                         fields=["name", "posting_date", "is_return", "grand_total", "rounded_total", "discount_amount"], limit_page_length=0)
    items = []
    names = [i.name for i in inv]
    for k in range(0, len(names), 500):
        items += DR._trusted_children("Sales Invoice Item", "Sales Invoice", names[k:k + 500], ["price_list_rate", "rate", "qty"])
    by_day = {}
    for i in inv:
        by_day.setdefault(getdate(i.posting_date), []).append(i)
    day = getdate(day)
    y = by_day.get(day, [])
    y_names = {i.name for i in y}
    sb = DL.sales_block(y)
    disc = DL.discount_block(y, [r for r in items if r.parent in y_names])["total"]
    before = [i for d, rows in by_day.items() if d != day for i in rows]
    b_names = {i.name for i in before}
    r_avg = DL.sales_block(before)["returns_total"] / BL.AVG_DAYS
    d_avg = DL.discount_block(before, [r for r in items if r.parent in b_names])["total"] / BL.AVG_DAYS
    return {"returns_count": sb["returns_count"], "returns_total": sb["returns_total"], "returns_avg": round(r_avg, 2),
            "discount_total": disc, "discount_avg": round(d_avg, 2)}


def _drawers(scope, day):
    """{branch: difference} and [{user, branch, diff}] of the day's submitted POS Closing Entries (counted - expected, T3's reading)."""
    from paris_erp import daily_report as DR

    prof = {p.name: p.warehouse for p in frappe.get_all("POS Profile", filters={"warehouse": ["in", list(scope)]}, fields=["name", "warehouse"])}
    if not prof:
        return {}, []
    heads = [c for c in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", list(prof)]},
                                       fields=["name", "status", "user", "pos_profile"]) if (c.status or "") != "Failed"]
    rows = DR._trusted_children("POS Closing Entry Detail", "POS Closing Entry", [h.name for h in heads], ["expected_amount", "closing_amount"])
    per = {}
    for r in rows:
        per[r.parent] = per.get(r.parent, 0.0) + flt(r.closing_amount) - flt(r.expected_amount)
    branch, cashier = {}, {}
    for h in heads:
        d = per.get(h.name, 0.0)
        b = prof.get(h.pos_profile)
        branch[b] = branch.get(b, 0.0) + d
        cashier[(h.user, b)] = cashier.get((h.user, b), 0.0) + d
    return branch, [{"user": u, "branch": b, "diff": round(d, 2)} for (u, b), d in sorted(cashier.items(), key=lambda kv: str(kv[0]))]


def _runout(scope):
    """F22's own branch rows for the scope (no supplier, no cost); None when F22 is not installed or its reading failed (logged)."""
    from paris_erp import morning_summary as MS

    if not MS._has_module("paris_erp.auto_po"):
        return None
    try:
        from paris_erp import auto_po

        return auto_po.branch_data(list(scope), auto_po.settings())
    except Exception as exc:  # noqa: BLE001
        frappe.local.message_log = []
        frappe.log_error(title="paris_erp ai_brief", message=f"runout: {type(exc).__name__}")
        return None


def _anomalies(scope, day):
    from paris_erp import morning_summary as MS

    if not MS._has_doctype("PARIS Anomaly", "day", "rule_label", "branch"):
        return []
    fields = ["branch", "rule_label", "actor"] + (["cost_rule"] if frappe.get_meta("PARIS Anomaly").has_field("cost_rule") else [])
    return frappe.get_all("PARIS Anomaly", filters={"day": day, "branch": ["in", list(scope)]}, fields=fields, limit_page_length=0)


def collect(scope, today):
    """The raw facts for the branches of `scope`, as of the morning of `today` (yesterday = today - 1)."""
    from paris_erp import ask as A
    from paris_erp import morning_summary as MS

    scope = [b for b in (scope or []) if b]
    today = getdate(today)
    day = add_days(today, -1)
    if not scope:
        return {"branches": [], "runout": [], "cashiers": [], "anomalies": [], "labels": {}}
    sales = {r["branch"]: r for r in MS.f_sales(day)["branches"] if r["branch"] in scope}
    drawer, cashiers = _drawers(scope, day)
    branches = []
    for b in scope:
        s = sales.get(b) or {"total": 0.0, "last_week": 0.0}
        row = {"branch": b, "sales": flt(s.get("total")), "last_week": flt(s.get("last_week")), "drawer_diff": round(drawer.get(b, 0.0), 2)}
        row.update(_money_block(b, day))
        branches.append(row)
    return {"branches": branches, "runout": _runout(scope), "cashiers": cashiers, "anomalies": _anomalies(scope, day), "labels": A._labels(scope)}


def facts_for(scope, today):
    """(facts as sent, {user: pseudonym})."""
    raw = collect(scope, today)
    facts = BL.build_facts(raw["branches"], raw["runout"] or [], raw["cashiers"], raw["anomalies"], raw["labels"])
    return facts, BL.pseudonym_map(facts)


def _names():
    """Names that must never be in the facts: customers, suppliers, people (users, employees, sales people)."""
    out = []
    for dt, field in (("Customer", "customer_name"), ("Supplier", "supplier_name"), ("User", "full_name"), ("Employee", "employee_name"),
                      ("Sales Person", "sales_person_name")):
        try:
            out += [n for n in frappe.get_all(dt, pluck=field, limit_page_length=0) if n]
        except Exception:  # noqa: BLE001  (a doctype missing on this site: that list is skipped)
            frappe.local.message_log = []
    return out


def _real_names(pseud):
    rows = frappe.get_all("User", filters={"name": ["in", list(pseud) or [""]]}, fields=["name", "full_name"])
    return {r.name: (r.full_name or r.name) for r in rows}


# ---------------------------------------------------------------- the brief
def _log(mode, reason, scope, who, answer=None, actions=None, invented=None):
    from paris_erp import audit_log

    try:
        audit_log.log(EVENT, "(ai brief)", WHAT, reason=f"{WHAT}: {mode} ({reason})", branch=(scope[0] if scope and len(scope) == 1 else None),
                      details={"control": "ai morning brief", "for": who, "branches": len(scope or []), "mode": mode, "reason": reason,
                               "answer": (answer or "")[:X.MAX_ANSWER], "actions": actions or [], "invented_numbers": invented or []},
                      sensitivity="owner", outcome="allowed", rule="AI-BRIEF", route=audit_log.route())
    except Exception:  # noqa: BLE001
        frappe.log_error(title="paris_erp ai_brief", message="the brief could not be logged")


def _run(scope, today, who):
    """{"mode": "ai"|"fallback", "reason", "actions" (names put back), "section" (text for the message, "" in a fallback)}."""
    def fallback(reason, answer=None, invented=None):
        _log("fallback", reason, scope, who, answer, None, invented)
        return {"mode": "fallback", "reason": reason, "actions": [], "section": ""}

    if not enabled():
        return fallback("off")
    key, model = _config()
    if not key:
        return fallback("not_configured")
    facts, pseud = facts_for(scope, today)
    if not BL.has_figures(facts):
        return fallback("no_facts")
    try:
        BL.assert_safe(facts, names=_names(), allow=[r["الفرع"] for r in facts["الفروع"]])      # a branch label is the branch, not a person
    except ValueError as exc:
        return fallback(f"unsafe_facts: {cstr(exc)[:80]}")
    try:
        code, data = _post(X.endpoint(model), BL.request_body(facts), key, TIMEOUT)
    except Exception:  # noqa: BLE001  (outage, timeout: the exception text could name the request, so it is not kept)
        return fallback("unavailable")
    if code != 200:
        return fallback("unavailable")
    text = X.answer_text(data)
    if not text:
        return fallback("blocked")
    actions = BL.parse_actions(text)
    ok, invented = BL.check(actions, facts)
    if not ok:
        return fallback("number" if invented else "empty", X.clean_answer(text), invented)
    _log("ai", "ok", scope, who, X.clean_answer(text), actions)
    names = _real_names(pseud)
    shown = [BL.unmask(a, pseud, names) for a in actions]
    return {"mode": "ai", "reason": "ok", "actions": shown, "section": BL.section(shown)}


def _owner_scope(user):
    """Every branch for the owner (Administrator while no owner is designated, F20's rule); None for anybody else."""
    from paris_erp import ask as A
    from paris_erp.owner import is_owner, owner_account

    if (user and user != "Guest" and is_owner(user)) or (user == "Administrator" and not owner_account()):
        return A.all_branches()
    return None


def brief(user, today=None, branch=None):
    """The brief of `user` (the receiving person) for the morning of `today`: his own branches only. frappe.PermissionError when he may not
    read it. Used by the F20 message (the owner) and by my_brief."""
    from paris_erp import ask as A

    today = getdate(today or _today())
    scope = _owner_scope(user)
    if scope is None:
        v = A.viewer(user)
        if v["fixed"] or not (v["chain"] or v["branches"]):
            raise frappe.PermissionError(f"[NOT_ALLOWED] {WHAT}: not allowed.")
        scope = A.all_branches() if v["chain"] else sorted(v["branches"])
    if branch:
        try:
            scope = BL.scope_of({"chain": False, "branches": set(scope)}, scope, one=branch)
        except ValueError:
            raise frappe.PermissionError(f"[NOT_YOUR_BRANCH] {WHAT}: this branch is not yours.") from None
    return _run(scope, today, user)


def _today():
    from paris_erp import clock

    return clock.today()


def owner_brief(today):
    """The F20 message's section: the owner's brief (every branch)."""
    from paris_erp.owner import owner_account

    return brief(owner_account() or "Administrator", today)


@frappe.whitelist(methods=["POST"])
def my_brief(branch=None):
    """The signed-in person's own brief now (the people of "اسأل باريس"; a branch-restricted person his own branches only). 403 refused."""
    from paris_erp import ask as A

    v = A._require_reader(f"{WHAT}: my brief")
    b = A._branch(v, branch)
    scope = [b] if b else (A.all_branches() if v["chain"] else sorted(v["branches"]))
    return _run(scope, getdate(_today()), frappe.session.user)
