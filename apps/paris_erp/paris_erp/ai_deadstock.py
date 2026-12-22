"""AI-3 (D-127 (3), D-126 rules, D-136): the dead-stock action plan. On top of the F19 dead / slow stock list (dead_stock.py), the free Gemini
API writes one short line of advice per item (at most 5) from facts the program computed itself. See docs/features/AI3.md.

- Who: exactly the people of the F19 list (dead_stock.has_permission "DSA-VIEW": the owner every branch; a branch manager his own branches,
  never the other branch a transfer would go to; D-097 Grant / Ask / Block per person; cashiers, plain users, D-036 people refused).
- Off by default: PARIS Settings "ai_deadstock_enabled" (permission level 1). Only the owner switches it on, signed in as himself (his step-up
  code when the access guard enforces); off is always allowed; both logged (ai_deadstock_switch). Off, or no key: the ready lines (F19's own
  suggestion in plain Arabic), no call.
- Facts (ai_deadstock_logic.build_facts): item, branch label, pieces, days without a sale, F19's suggestion; never a supplier, customer,
  person, phone, cost, value or margin. A markdown % is sent only when the price after it stays at or above the owner's floor (F37
  discounts.floors_at, computed here from the cost; the cost never leaves the server).
- The key and model are PAI-2's (site config, sent in a header only). The model has no tool; every number of its lines must be a number of
  the facts, else the ready lines. Every call is logged (PARIS Audit Log ai_deadstock, owner sensitivity): mode, reason, lines, invented numbers.
- Writes nothing but that log: no stock move, no price change, no mark (the owner marks his decision on the F19 list)."""
import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from paris_erp import ai_deadstock_logic as L
from paris_erp import clock
from paris_erp import ask_ai_logic as X

SETTINGS = "PARIS Settings"
SWITCH = "ai_deadstock_enabled"
EVENT = "ai_deadstock"
TIMEOUT = 25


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
            limits._refuse_owner(_("Switching on the AI dead-stock plan (facts go to Google's free Gemini API)"))
        if AC.mode() == "enforce":
            if not AC._owner_himself():
                limits._refuse_owner(_("Switching on the AI dead-stock plan with an API key or another kind of session"))
            if AC._stepup_needed():
                AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {SWITCH}", why="step-up required")
    doc.flags.paris_ai_deadstock_switch = {"before": old, "after": new}


def on_update_settings(doc, method=None):
    info = doc.flags.get("paris_ai_deadstock_switch")
    doc.flags.paris_ai_deadstock_switch = None
    if not info:
        return
    from paris_erp import audit_log

    audit_log.log("ai_deadstock_switch", SETTINGS, SETTINGS, reason=f"AI dead-stock plan switched {'on' if info['after'] else 'off'}",
                  branch="(ai dead stock)", details={"control": "ai dead-stock plan", "before": {SWITCH: info["before"]}, "after": {SWITCH: info["after"]}},
                  sensitivity="owner", outcome="allowed", rule="AI-DEADSTOCK", route=audit_log.route())


# ---------------------------------------------------------------- the model (replaced by a recorder in the tests: nothing leaves a test machine)
def _post(url, body, key, timeout):
    from paris_erp import ask_ai

    return ask_ai._post(url, body, key, timeout)


def _config():
    from paris_erp import ask_ai

    return ask_ai._config()


# ---------------------------------------------------------------- the facts
def _labels(branches):
    return {b: (frappe.db.get_value("Warehouse", b, "warehouse_name") or b) for b in branches if b}


def _price(item, branch):
    """The branch list's selling price valid today, for no single customer, in the stock unit or with no unit (Gemini R30 claim 1: not any one
    Item Price row); the newest valid one wins."""
    pl = frappe.db.get_value("POS Profile", {"warehouse": branch, "disabled": 0}, "selling_price_list")
    if not pl:
        return None
    uom = frappe.db.get_value("Item", item, "stock_uom")
    got = frappe.db.sql("""select `price_list_rate` from `tabItem Price`
                           where `item_code` = %(i)s and `price_list` = %(pl)s and `selling` = 1 and ifnull(`customer`, '') = ''
                           and (`valid_from` is null or `valid_from` <= %(d)s) and (`valid_upto` is null or `valid_upto` >= %(d)s)
                           and (ifnull(`uom`, '') = '' or `uom` = %(u)s)
                           order by `valid_from` desc, `modified` desc limit 1""", {"i": item, "pl": pl, "d": clock.today(), "u": uom or ""})
    return flt(got[0][0]) if got and got[0][0] else None


def _markdown_ok(rows):
    """{(item, branch): 'ok' / 'below' / 'unknown'} for the F19 markdown % against the owner's floor. The cost is read here and never returned."""
    from paris_erp import discounts as DSC

    out = {}
    for r in rows:
        if r.get("action") != "Markdown" or r.get("markdown_pct") is None:
            continue
        floor = DSC.floors_at(r["branch"], [r["item_code"]]).get(r["item_code"])
        out[(r["item_code"], r["branch"])] = L.markdown_check(_price(r["item_code"], r["branch"]), floor, r["markdown_pct"])
    return out


def _names():
    """Supplier and customer names: never in a fact (assert_safe)."""
    return frappe.get_all("Supplier", pluck="supplier_name", limit_page_length=0) + frappe.get_all("Customer", pluck="customer_name", limit_page_length=0)


def _log(mode, reason, scope, lines=None, invented=None, answer=None):
    from paris_erp import audit_log

    audit_log.log(EVENT, SETTINGS, SETTINGS, reason=f"AI dead-stock plan: {mode} ({reason})", branch="(ai dead stock)",
                  details={"mode": mode, "reason": reason, "branches": sorted(scope)[:50], "lines": lines or [], "invented_numbers": invented or [],
                           "answer": (answer or "")[:X.MAX_ANSWER]},
                  sensitivity="owner", outcome="allowed", rule="AI-DEADSTOCK", route=audit_log.route())


def build(user_view, scope):
    from paris_erp import dead_stock as DS

    rows, _notes = DS.compute(scope, DS.settings(), chain=False, want_value=False)
    seen = DS.L.view_rows(rows, user_view)
    picked = L.pick_rows(seen)
    labels = _labels({r["branch"] for r in picked} | {r.get("target") for r in picked if r.get("target")})
    return L.build_facts(picked, labels, _markdown_ok(picked))


def _run(facts, scope):
    ready = L.ready_lines(facts)

    def fallback(reason, invented=None, answer=None):
        _log("fallback", reason, scope, ready, invented, answer)
        return {"mode": "fallback", "reason": reason, "lines": ready}

    if not facts["الأصناف"]:
        return {"mode": "fallback", "reason": "nothing", "lines": []}
    if not enabled():
        return fallback("switched_off")
    key, model = _config()
    if not key:
        return fallback("no_key")
    try:
        L.assert_safe(facts, names=_names())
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
        return fallback("number" if invented else "empty", invented, X.clean_answer(text))
    _log("ai", "ok", scope, lines)
    return {"mode": "ai", "reason": "ok", "lines": lines}


@frappe.whitelist(methods=["POST"])
def plan(branch: str | None = None):
    """The dead-stock action plan of this week for the branches this person may see (or one of them): at most 5 lines, AI when the owner
    switched it on, else the ready lines. Suggestions only."""
    from paris_erp import dead_stock as DS

    branch = cstr(branch).strip() or None
    v = DS.has_permission("DSA-VIEW", _("The dead stock action plan"), branch=branch)
    whs = DS.branches()
    scope = whs if v["chain"] else sorted(set(whs) & set(v["branches"]))
    if branch:
        if branch not in scope:
            frappe.throw(_("[NOT_ALLOWED] The dead stock action plan: branch {0} is not one of yours.").format(branch), frappe.PermissionError, title=_("PARIS"))
        scope = [branch]
    facts = build(v, scope)
    out = _run(facts, scope)
    out["items"] = len(facts["الأصناف"])
    out["note"] = "اقتراحات بس: مفيش حاجة بتتنقل ولا سعر بيتغير. القرار بتاعك على قايمة البضاعة الراكدة."
    return out
