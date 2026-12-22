"""AI-2 (D-127 (2), D-126 rules, D-136): the cashier pattern watch for the owner. See docs/features/AI2.md.

- The owner alone (paris_erp.owner.is_owner: the designated owner; Administrator only while no owner is designated, D-036). Nobody else, by
  any rule: a lead about a person is never shown to his colleagues or his manager.
- Signals over the last `days` days (default 28), per cashier and branch, from what the program already records: submitted cashier
  invoices and returns, cancelled invoices, the discount given (list price x qty - sold price x qty, + invoice discount), days with a drawer
  difference at closing (POS Closing Entry, counted - expected), F15 unusual cases of which he is the actor (cost rules left out).
  ai_cashier_logic.leads compares each cashier with the other cashiers of the same branch and keeps at most 3 leads.
- Off by default: PARIS Settings "ai_cashier_watch_enabled" (permission level 1, the owner's alone, logged). Off or no key: the ready lines
  (the same leads in plain Arabic), no call. On: the facts (pseudonyms, branch labels, counts, averages; never a name, e-mail, phone, cost or
  invoice number) go to the free Gemini API through PAI-2's caller; every number of the answer must be in the facts and an accusing word
  refuses it (ready lines instead, logged). The names are put back only in the answer shown to the owner.
- Writes nothing but the log (PARIS Audit Log ai_cashier_watch, owner sensitivity): nobody is told, nothing is changed."""
import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate

from paris_erp import ai_cashier_logic as L
from paris_erp import ask_ai_logic as X

SETTINGS = "PARIS Settings"
SWITCH = "ai_cashier_watch_enabled"
EVENT = "ai_cashier_watch"
TIMEOUT = 25


def has_permission(what=None):
    """The gate: the owner alone (fixed, not configurable)."""
    from paris_erp.owner import is_owner

    if frappe.session.user == "Guest" or not is_owner(frappe.session.user):
        frappe.throw(_("[NOT_ALLOWED] {0}: the owner's alone.").format(what or _("The cashier pattern watch")), frappe.PermissionError,
                     title=_("PARIS"))
    from paris_erp import access_control as AC

    if AC.mode() == "enforce" and not AC._owner_himself():       # Gemini R30 claim 2: not an API key, a token or an impersonation
        frappe.throw(_("[NOT_ALLOWED] {0}: the owner signed in as himself only.").format(what or _("The cashier pattern watch")),
                     frappe.PermissionError, title=_("PARIS"))
    return True


# ---------------------------------------------------------------- the switch (owner only to switch on)
def enabled():
    return bool(cint(frappe.db.get_single_value(SETTINGS, SWITCH)))


def validate_settings(doc, method=None):
    from paris_erp import limits
    from paris_erp.owner import is_owner

    if limits._skip() or not frappe.get_meta(SETTINGS).has_field(SWITCH):
        return
    before = doc.get_doc_before_save()
    old = cint(before.get(SWITCH)) if before is not None else cint(frappe.db.get_single_value(SETTINGS, SWITCH))
    new = cint(doc.get(SWITCH))
    if old == new:
        return
    if new:
        from paris_erp import access_control as AC

        if not is_owner(frappe.session.user):
            limits._refuse_owner(_("Switching on the AI cashier pattern watch (facts go to Google's free Gemini API)"))
        if AC.mode() == "enforce":
            if not AC._owner_himself():
                limits._refuse_owner(_("Switching on the AI cashier pattern watch with an API key or another kind of session"))
            if AC._stepup_needed():
                AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {SWITCH}", why="step-up required")
    doc.flags.paris_ai_cashier_switch = {"before": old, "after": new}


def on_update_settings(doc, method=None):
    info = doc.flags.get("paris_ai_cashier_switch")
    doc.flags.paris_ai_cashier_switch = None
    if not info:
        return
    from paris_erp import audit_log

    audit_log.log("ai_cashier_watch_switch", SETTINGS, SETTINGS, reason=f"AI cashier pattern watch switched {'on' if info['after'] else 'off'}",
                  branch="(ai cashier watch)", details={"control": "ai cashier watch", "before": {SWITCH: info["before"]}, "after": {SWITCH: info["after"]}},
                  sensitivity="owner", outcome="allowed", rule="AI-CASHIER", route=audit_log.route())


# ---------------------------------------------------------------- the model (a recorder in the tests)
def _post(url, body, key, timeout):
    from paris_erp import ask_ai

    return ask_ai._post(url, body, key, timeout)


def _config():
    from paris_erp import ask_ai

    return ask_ai._config()


# ---------------------------------------------------------------- the signals
def collect(start, end):
    from paris_erp import daily_report as DR

    prof = {p.name: p.warehouse for p in frappe.get_all("POS Profile", fields=["name", "warehouse"], limit_page_length=0)}
    if not prof:
        return []
    inv = frappe.get_all("Sales Invoice", filters={"docstatus": ["in", [1, 2]], "posting_date": ["between", [start, end]], "pos_profile": ["in", list(prof)]},
                         fields=["name", "owner", "pos_profile", "is_return", "docstatus", "discount_amount"], limit_page_length=0)
    rows = {}

    def row(user, branch):
        return rows.setdefault((user, branch), {"user": user, "branch": branch, "invoices": 0, "returns": 0, "cancels": 0, "discount": 0.0,
                                                "gross": 0.0, "drawer_diffs": 0, "unusual": 0})
    sold = [i.name for i in inv if i.docstatus == 1 and not cint(i.is_return)]
    items = []
    for k in range(0, len(sold), 500):
        items += DR._trusted_children("Sales Invoice Item", "Sales Invoice", sold[k:k + 500], ["price_list_rate", "rate", "qty"])
    per_inv = {}
    for it in items:
        g = flt(it.price_list_rate or it.rate) * flt(it.qty)
        per_inv.setdefault(it.parent, [0.0, 0.0])
        per_inv[it.parent][0] += g
        per_inv[it.parent][1] += max(g - flt(it.rate) * flt(it.qty), 0.0)
    for i in inv:
        r = row(i.owner, prof.get(i.pos_profile))
        if i.docstatus == 2:
            r["cancels"] += 1
        elif cint(i.is_return):
            r["returns"] += 1
        else:
            r["invoices"] += 1
            g, d = per_inv.get(i.name, (0.0, 0.0))
            r["gross"] += g
            r["discount"] += d + flt(i.discount_amount)
    heads = [c for c in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": ["between", [start, end]], "pos_profile": ["in", list(prof)]},
                                       fields=["name", "status", "user", "pos_profile"], limit_page_length=0) if (c.status or "") != "Failed"]
    details = DR._trusted_children("POS Closing Entry Detail", "POS Closing Entry", [h.name for h in heads], ["expected_amount", "closing_amount"])
    diff = {}
    for d in details:
        diff[d.parent] = diff.get(d.parent, 0.0) + flt(d.closing_amount) - flt(d.expected_amount)
    for h in heads:
        if abs(diff.get(h.name, 0.0)) >= 1:
            row(h.user, prof.get(h.pos_profile))["drawer_diffs"] += 1
    if frappe.db.table_exists("PARIS Anomaly"):
        flt_ = {"day": ["between", [start, end]]}
        if frappe.get_meta("PARIS Anomaly").has_field("cost_rule"):      # Gemini R30 claim 1: F15 has it on every branch; read it only when present
            flt_["cost_rule"] = 0
        for a in frappe.get_all("PARIS Anomaly", filters=flt_, fields=["actor", "branch"], limit_page_length=0):
            if a.actor and (a.actor, a.branch) in rows:
                rows[(a.actor, a.branch)]["unusual"] += 1
    return [r for r in rows.values() if r["user"] and r["branch"] and r["user"] not in ("Administrator", "Guest")]


def _people_names(users):
    out, names = {}, []
    for u in users:
        d = frappe.db.get_value("User", u, ["full_name", "first_name", "last_name", "mobile_no", "phone"], as_dict=True) or {}
        out[u] = d.get("full_name") or u
        names += [d.get("full_name"), d.get("first_name"), d.get("last_name"), u, u.split("@")[0]]
    return out, [n for n in names if n]


def _log(mode, reason, lines=None, invented=None, answer=None):
    from paris_erp import audit_log

    audit_log.log(EVENT, SETTINGS, SETTINGS, reason=f"AI cashier pattern watch: {mode} ({reason})", branch="(ai cashier watch)",
                  details={"mode": mode, "reason": reason, "lines": lines or [], "invented_numbers": invented or [], "answer": (answer or "")[:X.MAX_ANSWER]},
                  sensitivity="owner", outcome="allowed", rule="AI-CASHIER", route=audit_log.route())


@frappe.whitelist(methods=["POST"])
def watch(days: int = L.DEFAULT_DAYS):
    """The owner's cashier pattern watch: at most 3 leads to check (never an accusation)."""
    has_permission()
    days = min(max(cint(days) or L.DEFAULT_DAYS, 7), 90)
    end = getdate()
    start = add_days(end, -(days - 1))
    found = L.leads(collect(start, end))
    pseud = L.pseudonyms([f["user"] for f in found])
    labels = {b: (frappe.db.get_value("Warehouse", b, "warehouse_name") or b) for b in {f["branch"] for f in found}}
    facts = L.build_facts(found, pseud, labels, days)
    real, names = _people_names(list(pseud))
    ready = [L.unmask(x, pseud, real) for x in L.ready_lines(facts)]
    note = "دي حاجات تتراجع، مش اتهام لحد. مفيش حد اتبلغ ولا حاجة اتغيرت."

    def fallback(reason, invented=None, answer=None):
        if found:
            _log("fallback", reason, ready, invented, answer)
        return {"mode": "fallback", "reason": reason, "lines": ready, "leads": len(found), "note": note}

    if not found:
        return fallback("nothing")
    if not enabled():
        return fallback("switched_off")
    key, model = _config()
    if not key:
        return fallback("no_key")
    try:
        L.assert_safe(facts, names=names)
    except ValueError:
        return fallback("unsafe_facts")
    try:
        code, data = _post(X.endpoint(model), L.request_body(facts), key, TIMEOUT)
    except Exception:  # noqa: BLE001
        return fallback("outage")
    if code != 200 or not data:
        return fallback("quota" if code == 429 else "outage")
    text = X.answer_text(data)
    lines = L.parse_lines(text)
    ok, invented = L.check(lines, facts)
    if not ok:
        return fallback("number" if invented and invented[0][:1].isdigit() else ("accusing" if invented else "empty"), invented, X.clean_answer(text))
    _log("ai", "ok", lines)
    return {"mode": "ai", "reason": "ok", "lines": [L.unmask(x, pseud, real) for x in lines], "leads": len(found), "note": note}
