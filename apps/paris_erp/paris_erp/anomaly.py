"""F15 (D-083) 'الحاجات الغريبة': deterministic anomaly rules run daily (07:30, for the last 7 days) and on demand.

The rules are pure (paris_erp.anomaly_logic). This module reads the data, writes insert-only PARIS Anomaly rows (one per finding key, a rerun adds
nothing, a later change of the facts adds a new row and the first one stays), alerts the owner in the app and queues one WhatsApp summary (Pending,
never sent; a count only, because other staff can read pending messages).

Who sees a row (fixed guards first, D-097: these are not configurable):
- the owner: everything;
- nobody else sees an item about himself (made, changed, cancelled, approved or closed it): PARIS Anomaly Person, checked in SQL;
- cost items (below cost, stock adjustment values) only for a user who sees cost (cost_guard.sees_cost, never branch staff);
- a non-owner System Manager without an accounting role nothing (D-036); a cashier nothing;
- a branch manager only his branches' items; chain-wide accountants all branches;
then the per-person rule ANM-VIEW (Grant / Ask / Block) decides inside those limits.
The thresholds and on/off are PARIS Settings fields at permission level 1, changed by the owner only, with a fresh reason, logged (limits.py)."""
import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, get_datetime, getdate

from paris_erp import anomaly_logic as L
from paris_erp import branch as B
from paris_erp import clock
from paris_erp import permission_rules as PR

DT = "PARIS Anomaly"
PERSON = "PARIS Anomaly Person"
SI = "Sales Invoice"
VIEW_ROLES = ("System Manager", "PARIS Owner", "Accounts Manager", "Accounts User", B.MANAGER_ROLE)
RUN_ROLES = ("Accounts Manager",)
ACTIONS = {"ANM-VIEW": VIEW_ROLES, "ANM-RUN": RUN_ROLES}
CASHIER_ROLE = "PARIS Cashier"
SCAN_DAYS = 7


# ---------------------------------------------------------------- who sees what
def _owner_view(user):
    from paris_erp.owner import is_owner, owner_account

    return is_owner(user) or (user == "Administrator" and not owner_account())


def viewer(user=None):
    from paris_erp import blind, cost_guard

    user = user or frappe.session.user
    if _owner_view(user):
        return {"user": user, "owner": True, "may_view": True, "fixed_out": False, "chain": True, "branches": set(), "sees_cost": True}
    roles = set(frappe.get_roles(user))
    fixed_out = (user in ("Guest", "Administrator") or blind.owner_only_figures(user)
                 or (CASHIER_ROLE in roles and B.MANAGER_ROLE not in roles))
    may = not fixed_out and _view_decision(user)[0] == "Grant"
    chain = not B.is_restricted(user)
    branches = set(B.user_branches(user)) if (not chain and B.MANAGER_ROLE in roles) else set()
    return {"user": user, "owner": False, "may_view": may, "fixed_out": fixed_out, "chain": chain, "branches": branches,
            "sees_cost": cost_guard.sees_cost(user)}


def _view_decision(user, action="ANM-VIEW", roles=VIEW_ROLES):
    """The strictest of the owner's rules for this person: the general one and one per branch of his (a Block or Ask on any branch applies,
    because a row list is not read for one branch). Returns (decision, branch)."""
    order = ("Grant", "Ask", "Block")
    best = (PR.decide(user, action, roles), None)
    for b in sorted(B.user_branches(user) or []) if B.is_restricted(user) else []:
        d = PR.decide(user, action, roles, b)
        if order.index(d) > order.index(best[0]):
            best = (d, b)
    return best


def _conditions(v, table):
    if v["owner"]:
        return ""
    if not v["may_view"]:
        return "1=0"
    me = frappe.db.escape(v["user"])
    conds = [f"not exists (select 1 from `tabPARIS Anomaly Person` pp where pp.`parent` = {table}.`name` and pp.`parenttype` = 'PARIS Anomaly' "
             f"and lower(trim(pp.`user`)) = lower(trim({me})))"]
    if not v["sees_cost"]:
        conds.append(f"{table}.`cost_rule` = 0")
    if not v["chain"]:
        allowed = B._in_list(sorted(v["branches"]))
        if not allowed:
            return "1=0"
        conds.append(f"{table}.`branch` in ({allowed})")
    return " and ".join(conds)


def query_conditions(user=None, doctype=None):
    return _conditions(viewer(user), "`tabPARIS Anomaly`")


def person_query_conditions(user=None, doctype=None):
    v = viewer(user)
    if v["owner"]:
        return ""
    inner = _conditions(v, "`tabPARIS Anomaly`")
    if inner == "1=0":
        return "1=0"
    return f"`tabPARIS Anomaly Person`.`parent` in (select `tabPARIS Anomaly`.`name` from `tabPARIS Anomaly` where {inner})"


def _finding_of(doc):
    return {"branch": doc.get("branch"), "people": [p.user for p in doc.get("people") or []], "cost": cint(doc.get("cost_rule"))}


def has_permission(doc, ptype=None, user=None, **kwargs):
    if ptype not in (None, "read", "select", "report"):
        return False             # nobody writes, deletes, prints, e-mails, shares or exports a row
    user = user or frappe.session.user
    if isinstance(doc, str):
        doc = frappe.get_doc(DT, doc)
    if doc.doctype == PERSON:
        doc = frappe.get_doc(DT, doc.parent)
    return L.visible(_finding_of(doc), viewer(user))


# ---------------------------------------------------------------- the rows: insert only
def validate_row(doc, method=None):
    if not doc.is_new() or not frappe.flags.get("paris_anomaly_writer"):
        frappe.throw(_("[ANOMALY_LOCKED] Anomaly rows are written by the anomaly run only and never changed."), frappe.PermissionError)


def refuse_change(doc, *args, **kwargs):
    frappe.throw(_("[ANOMALY_LOCKED] Anomaly rows are never deleted or renamed."), frappe.PermissionError)


# ---------------------------------------------------------------- reading the data
def _window(day):
    start = add_days(getdate(day), -(SCAN_DAYS - 1))
    return get_datetime(f"{start} 00:00:00"), get_datetime(f"{getdate(day)} 23:59:59.999999")


def _posted(r):
    return get_datetime(f"{r.posting_date} {cstr(r.posting_time or '00:00:00')[:8]}")


def _invoices(start, end):
    rows = frappe.db.sql(
        """select `name`, `customer`, `pos_profile`, `grand_total`, `creation`, `modified`, `owner`, `modified_by`, `docstatus`, `is_return`,
                  `return_against`, `additional_discount_percentage`, `discount_amount`, `total`, `posting_date`, `posting_time`, `set_posting_time`
           from `tabSales Invoice`
           where `is_pos` = 1 and `docstatus` in (1, 2) and (`creation` between %(s)s and %(e)s or `modified` between %(s)s and %(e)s)""",
        {"s": start, "e": end}, as_dict=True)
    names = [r.name for r in rows]
    items = frappe.get_all("Sales Invoice Item", filters={"parent": ["in", names], "parenttype": SI},
                           fields=["parent", "item_code", "qty", "discount_percentage", "price_list_rate", "rate", "base_net_rate", "conversion_factor",
                                   "incoming_rate", "is_free_item"], limit_page_length=0) if names else []
    by = {}
    for it in items:
        by.setdefault(it.parent, []).append(it)
    walk_in = {p: c for p, c in frappe.get_all("POS Profile", fields=["name", "customer"], as_list=True)}
    for r in rows:
        r.branch = B.branch_of_profile(r.pos_profile)
        r.lines = by.get(r.name, [])
    return rows, walk_in


def _cash_modes():
    return set(frappe.get_all("Mode of Payment", filters={"type": "Cash"}, pluck="name"))


def _raw_settings():
    """The stored values, missing = None (read_settings then uses the default): get_single_value would read a missing row as 0 (rule off)."""
    rows = frappe.db.sql("select `field`, `value` from `tabSingles` where `doctype` = 'PARIS Settings' and `field` in %(f)s",
                         {"f": tuple(L.settings_fields())}, as_dict=True)
    stored = {r.field: r.value for r in rows}
    return {f: stored.get(f) for f in L.settings_fields()}


def collect(day):
    start, end = _window(day)
    s_values = _raw_settings()
    from paris_erp import limits

    setup_on = 1 if limits.setup_load_mode() else 0
    inv, walk_in = _invoices(start, end)
    created = [r for r in inv if start <= get_datetime(r.creation) <= end]
    data = {"invoices": [], "lines": [], "returns": [], "cancel_events": [], "change_events": [], "acts": []}
    for r in created:
        data["invoices"].append({"name": r.name, "customer": r.customer, "walk_in": r.customer == walk_in.get(r.pos_profile), "pos_profile": r.pos_profile,
                                 "branch": r.branch, "grand_total": flt(r.grand_total), "items": [(i.item_code, flt(i.qty)) for i in r.lines],
                                 "created": get_datetime(r.creation), "owner": r.owner, "modified_by": r.modified_by, "docstatus": r.docstatus,
                                 "is_return": r.is_return, "additional_discount_percentage": flt(r.additional_discount_percentage),
                                 "line_discounts": [flt(i.discount_percentage) for i in r.lines],
                                 "list_total": sum(flt(i.price_list_rate or i.rate) * flt(i.qty) for i in r.lines),
                                 "after_discount": flt(r.total) - flt(r.discount_amount)})      # both at the rates as sold (tax included or not, alike)
        for i in r.lines:
            data["lines"].append({"invoice": r.name, "branch": r.branch, "owner": r.owner, "modified_by": r.modified_by, "item_code": i.item_code,
                                  "net_rate": flt(i.base_net_rate) / (flt(i.conversion_factor) or 1), "incoming_rate": flt(i.incoming_rate),
                                  "is_return": r.is_return, "is_free": i.is_free_item, "price_list_rate": flt(i.price_list_rate), "rate": flt(i.rate),
                                  "discount_percentage": flt(i.discount_percentage)})
        if r.is_return and r.docstatus == 1:
            orig = frappe.db.get_value(SI, r.return_against, "pos_profile") if r.return_against else None
            used = bool(frappe.db.exists("PARIS Return Approval", {"return_invoice": r.name, "used_by": ["is", "set"]}))
            data["returns"].append({"name": r.name, "branch": r.branch, "owner": r.owner, "return_against": r.return_against,
                                    "original_branch": B.branch_of_profile(orig) if orig else None, "approval_used": used})
            data["cancel_events"].append({"kind": "return", "doctype": SI, "name": r.name, "user": r.owner, "branch": r.branch,
                                          "day": str(getdate(r.creation)), "shift": None})
        at = _posted(r) if cint(r.set_posting_time) else get_datetime(r.creation)       # a synced offline sale: the time it was made at the till
        data["acts"].append({"doctype": SI, "name": r.name, "user": r.owner, "branch": r.branch, "at": at})
    for r in inv:
        if r.docstatus == 2 and start <= get_datetime(r.modified) <= end:
            data["cancel_events"].append({"kind": "cancel", "doctype": SI, "name": r.name, "user": r.modified_by, "branch": r.branch,
                                          "day": str(getdate(r.modified)), "shift": None})
            data["change_events"].append({"doctype": SI, "name": r.name, "kind": "cancel", "user": r.modified_by, "pos_profile": r.pos_profile,
                                          "branch": r.branch, "posted": _posted(r), "at": get_datetime(r.modified)})
    # exceptions after the close: every pos_exception row (changes outside the cashier screen) of the window
    for a in frappe.get_all("PARIS Audit Log", filters={"event": "pos_exception", "logged_at": ["between", [start, end]], "reference_doctype": SI},
                            fields=["user", "reference_name", "logged_at"], limit_page_length=0):
        r = frappe.db.get_value(SI, a.reference_name, ["name", "pos_profile", "posting_date", "posting_time"], as_dict=True)
        if r:
            data["change_events"].append({"doctype": SI, "name": r.name, "kind": "change", "user": a.user, "pos_profile": r.pos_profile,
                                          "branch": B.branch_of_profile(r.pos_profile), "posted": _posted(r), "at": get_datetime(a.logged_at)})
    profiles = sorted({e["pos_profile"] for e in data["change_events"] if e.get("pos_profile")})
    data["closing_periods"] = [{"name": c.name, "pos_profile": c.pos_profile, "period_start": get_datetime(c.period_start_date),
                                "period_end": get_datetime(c.period_end_date), "closed_at": get_datetime(c.modified)}
                               for c in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "pos_profile": ["in", profiles]},
                                                       fields=["name", "pos_profile", "period_start_date", "period_end_date", "modified"],
                                                       limit_page_length=0)] if profiles else []
    # shift closings with a cash difference (the difference is on the detail rows, cash modes only)
    cash = _cash_modes()
    data["closings"] = []
    for c in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": ["between", [add_days(getdate(day), -(L.REPEAT_DAYS - 1)), getdate(day)]]},
                            fields=["name", "user", "pos_profile", "posting_date"], limit_page_length=0):
        diff = sum(flt(d.difference) for d in frappe.get_all("POS Closing Entry Detail", filters={"parent": c.name, "parenttype": "POS Closing Entry"},
                                                               fields=["mode_of_payment", "difference"]) if d.mode_of_payment in cash)
        data["closings"].append({"name": c.name, "user": c.user, "branch": B.branch_of_profile(c.pos_profile), "day": str(c.posting_date), "difference": diff})
    # stock adjustments outside a stocktake (none exists yet: every adjustment is listed)
    data["stock_docs"] = []
    for r in frappe.get_all("Stock Reconciliation", filters={"docstatus": 1, "creation": ["between", [start, end]]},
                            fields=["name", "owner", "modified_by", "purpose", "difference_amount", "creation"], limit_page_length=0):
        whs = set(frappe.get_all("Stock Reconciliation Item", filters={"parent": r.name, "parenttype": "Stock Reconciliation"}, pluck="warehouse"))
        data["stock_docs"].append({"doctype": "Stock Reconciliation", "name": r.name, "branch": whs.pop() if len(whs) == 1 else None, "owner": r.owner,
                                   "modified_by": r.modified_by, "value": flt(r.difference_amount), "is_opening": r.purpose == "Opening Stock" and setup_on,
                                   "during_setup": setup_on})
        data["acts"].append({"doctype": "Stock Reconciliation", "name": r.name, "user": r.owner, "branch": None, "at": get_datetime(r.creation)})
    for r in frappe.get_all("Stock Entry", filters={"docstatus": 1, "creation": ["between", [start, end]],
                                                    "purpose": ["in", ["Material Issue", "Material Receipt"]]},
                            fields=["name", "owner", "modified_by", "is_opening", "total_incoming_value", "total_outgoing_value", "creation"],
                            limit_page_length=0):
        whs = set()
        for it in frappe.get_all("Stock Entry Detail", filters={"parent": r.name, "parenttype": "Stock Entry"}, fields=["s_warehouse", "t_warehouse"]):
            whs |= {w for w in (it.s_warehouse, it.t_warehouse) if w}
        data["stock_docs"].append({"doctype": "Stock Entry", "name": r.name, "branch": whs.pop() if len(whs) == 1 else None, "owner": r.owner,
                                   "modified_by": r.modified_by, "value": max(flt(r.total_incoming_value), flt(r.total_outgoing_value)),
                                   "is_opening": r.is_opening == "Yes" and setup_on, "during_setup": setup_on})
        data["acts"].append({"doctype": "Stock Entry", "name": r.name, "user": r.owner, "branch": None, "at": get_datetime(r.creation)})
    for r in frappe.get_all("Payment Entry", filters={"docstatus": ["in", [0, 1]], "creation": ["between", [start, end]]},
                            fields=["name", "owner", "creation"], limit_page_length=0):
        data["acts"].append({"doctype": "Payment Entry", "name": r.name, "user": r.owner, "branch": None, "at": get_datetime(r.creation)})
    return data, L.read_settings(s_values)


def _extra_people(f):
    """Everyone tied to the documents: who made and last changed them, who closed the shift, who asked for, decided or used a return approval,
    and every user of the PARIS Audit Log rows about them (approvals and exceptions)."""
    people = set(f["people"])
    for dt, name in f["documents"]:
        row = frappe.db.get_value(dt, name, ["owner", "modified_by"], as_dict=True) or {}
        people |= {row.get("owner"), row.get("modified_by")}
        if dt == "POS Closing Entry":
            people.add(frappe.db.get_value(dt, name, "user"))
        if dt == SI:
            for a in frappe.get_all("PARIS Return Approval", filters={"return_invoice": name}, fields=["requested_by", "decided_by", "used_by"]) + \
                    frappe.get_all("PARIS Return Approval", filters={"original_invoice": name}, fields=["requested_by", "decided_by", "used_by"]):
                people |= {a.requested_by, a.decided_by, a.used_by}
        people |= set(frappe.get_all("PARIS Audit Log", filters={"reference_doctype": dt, "reference_name": name}, pluck="user"))
    return L._people(*people)


# ---------------------------------------------------------------- the run
def _store(f, day):
    if frappe.db.exists(DT, {"anomaly_key": f["key"]}):
        return None
    rule = L.RULE[f["rule"]]
    doc = frappe.get_doc({"doctype": DT, "rule": f["rule"], "rule_label": f"{rule['label_ar']} / {rule['label_en']}", "day": day, "branch": f["branch"],
                          "actor": f["actor"], "cost_rule": 1 if f["cost"] else 0, "evidence": f["evidence"][:500],
                          "documents": json.dumps(f["documents"], ensure_ascii=False), "figures": cstr(f.get("figures"))[:500],
                          "anomaly_key": f["key"], "people": [{"user": u} for u in _extra_people(f) if frappe.db.exists("User", u)]})
    doc.flags.ignore_permissions = doc.flags.ignore_links = True
    frappe.flags.paris_anomaly_writer = True
    try:
        frappe.db.savepoint("paris_anomaly_row")
        doc.insert()
        return doc.name
    except frappe.DuplicateEntryError:
        frappe.db.rollback(save_point="paris_anomaly_row")
        return None
    finally:
        frappe.flags.paris_anomaly_writer = False


def _alert_owner(count, day):
    from paris_erp.owner import owner_account

    msg = L.owner_message(count, day)
    if not msg:
        return None
    owner = owner_account() or "Administrator"
    try:
        frappe.db.savepoint("paris_anomaly_alert")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": frappe.utils.escape_html(msg)[:140],
                            "document_type": DT})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": msg[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        return m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_anomaly_alert")
        frappe.log_error(title="paris_erp anomaly owner alert", message=str(exc)[:300])
        return None


def run(day=None):
    """Runs every rule that is on over the last SCAN_DAYS days up to `day` (default today); returns the new rows."""
    from paris_erp import audit_log

    day = getdate(day or clock.today())
    data, s = collect(day)
    new = [n for n in (_store(f, day) for f in L.run_rules(data, s, day)) if n]
    wa = _alert_owner(len(new), day)
    audit_log.log("anomaly_run", DT, None, reason=f"{len(new)} new", details={"day": str(day), "new": len(new), "whatsapp": wa})
    return new


def scheduled():
    """Scheduler (07:30): yesterday and the days before it (a late edit or a late offline sync is still found)."""
    run(add_days(clock.today(), -1))
    frappe.db.commit()  # nosemgrep: a scheduled job commits its own work


# ---------------------------------------------------------------- the screens
@frappe.whitelist(methods=["GET"])
def anomaly_list(days: int = 7):
    frappe.only_for(VIEW_ROLES)
    v = viewer()
    if not v["owner"] and not v["may_view"]:
        if v["fixed_out"]:          # D-036, a cashier: fixed, no rule opens it
            frappe.throw(_("[PERMISSION] The anomalies list is not open to you."), frappe.PermissionError)
        PR.require("ANM-VIEW", VIEW_ROLES, _("Viewing the anomalies list"), branch=_view_decision(v["user"])[1], code="PERMISSION")  # Ask: [ASK_OWNER]
        frappe.throw(_("[PERMISSION] The anomalies list is not open to you."), frappe.PermissionError)
    try:
        days = min(max(int(days), 1), 90)
    except (TypeError, ValueError):
        frappe.throw(_("[BAD_PAYLOAD] days must be a number."), frappe.ValidationError)
    since = add_days(clock.today(), -days)
    rows = frappe.get_list(DT, filters={"day": [">=", since]}, fields=["name", "rule", "rule_label", "day", "branch", "actor", "evidence", "documents",
                                                                        "figures", "cost_rule"], order_by="creation desc", limit_page_length=500)
    show_figures = v["owner"] or v["chain"]
    for r in rows:
        r.documents = json.loads(r.documents or "[]")
        if not show_figures:
            r.pop("figures", None)
    return rows


@frappe.whitelist(methods=["POST"])
def run_now(day: str | None = None):
    frappe.only_for(("System Manager", "PARIS Owner") + RUN_ROLES)
    owner = _owner_view(frappe.session.user)
    if not owner:
        PR.require("ANM-RUN", RUN_ROLES, _("Running the anomaly check"), branch=_view_decision(frappe.session.user, "ANM-RUN", RUN_ROLES)[1],
                   code="PERMISSION")
    try:
        d = getdate(day) if day else clock.today()
    except Exception:  # noqa: BLE001
        frappe.throw(_("[BAD_PAYLOAD] Bad day."), frappe.ValidationError)
    if d > clock.today() or d < add_days(clock.today(), -90):
        frappe.throw(_("[BAD_PAYLOAD] The day must be within the last 90 days and not in the future."), frappe.ValidationError)
    new = len(run(d))
    return {"day": str(d), "new": new} if owner else {"day": str(d), "done": True}      # the count would tell a person whether his own act was found


def owner_counts(day):
    """For the owner's daily report (exceptions_report.daily_exceptions): counts per rule of the rows found that day, for the owner alone."""
    if not _owner_view(frappe.session.user):
        return None
    rows = frappe.get_all(DT, filters={"day": getdate(day)}, fields=["rule"], limit_page_length=0)
    out = {}
    for r in rows:
        out[r.rule] = out.get(r.rule, 0) + 1
    return {"count": len(rows), "by_rule": out}


# ---------------------------------------------------------------- every route (before_request)
NAME_ONLY_METHODS = ("frappe.client.get", "frappe.client.get_value", "frappe.client.get_single_value", "frappe.desk.form.load.getdoc")


def refuse_request(user, path, fd):
    """D-036 and the people guard on every route: Frappe skips has_permission hooks for Administrator, so once an owner is designated a
    request that names these doctypes is refused to him and to a non-owner System Manager (form, REST, print, export, frappe.client).
    For everybody but the owner, a single row is read by name only: a lookup by filters would answer 'hidden' or 'missing' and so tell
    whether a row about him exists."""
    from paris_erp import blind

    if not user or user == "Guest" or _owner_view(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in (DT, PERSON):
        named.add(fd.get("parent"))
    if not named & {DT, PERSON}:
        return
    if blind.owner_only_figures(user):
        frappe.throw(_("[PERMISSION] The anomalies are not open to you."), frappe.PermissionError)
    if blind.method_of(path, fd) in NAME_ONLY_METHODS and _by_filters(fd.get("filters")):
        frappe.throw(_("[PERMISSION] An anomaly row is read by its name only."), frappe.PermissionError)


def _by_filters(f):
    """A lookup by conditions (a dict or a list, as such or as JSON); a plain string is a name."""
    if isinstance(f, (dict, list, tuple)):
        return bool(f)
    return isinstance(f, str) and f.strip()[:1] in ("{", "[") and f.strip() not in ("{}", "[]")


def before_request():
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/printview", "/app/")) or fd.get("cmd"):
        refuse_request(user, path, fd)


# ---------------------------------------------------------------- the settings: the owner's alone
def _default(field):
    if field in ("anomaly_work_start", "anomaly_work_end"):
        return L.WORK_START if field == "anomaly_work_start" else L.WORK_END
    rid = field[len("anomaly_"):].rsplit("_", 1)[0]
    return 1 if field.endswith("_on") else L.RULE[rid]["threshold"]


def _stored(field, value):
    """What the save will store: a blank Check, Int or Float is stored as 0 (a blank is a change: it switches a rule off)."""
    return flt(value)


def validate_settings(doc, method=None):
    """The anomaly thresholds and on/off are the owner's (limits.py already asks a fresh reason and logs before and after for these fields)."""
    from paris_erp import limits
    from paris_erp.owner import owner_account

    if limits._skip():
        return
    raw = _raw_settings()                       # what is in force now: a missing row is the default
    now = {f: _default(f) if raw.get(f) in (None, "") else flt(raw.get(f)) for f in L.settings_fields()}
    changed = [f for f in L.settings_fields() if abs(now[f] - _stored(f, doc.get(f))) > 1e-9]
    if not changed:
        return
    if not _owner_view(frappe.session.user):          # the owner; Administrator only while no owner is designated (D-033)
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the anomaly rules ({0}).").format(", ".join(changed)), frappe.PermissionError)
    from paris_erp import access_control as AC

    if owner_account() and AC.mode() == "enforce" and not AC._owner_himself():
        AC._refuse_direct("AC-STEPUP", "change of the anomaly rules", why="owner session required")
    for f in ("anomaly_work_start", "anomaly_work_end"):
        if doc.get(f) not in (None, "") and not 0 <= cint(doc.get(f)) <= 1440:
            frappe.throw(_("[BAD_PAYLOAD] {0} is minutes of the day (0 to 1440).").format(f), frappe.ValidationError)
