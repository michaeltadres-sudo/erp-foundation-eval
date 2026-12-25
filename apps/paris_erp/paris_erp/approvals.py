"""F29 OWNER APPROVALS INBOX (owner decision D-086). The rules are in approvals_logic.py; this is the Frappe side.

- inbox(): one list of everything waiting for the owner across the app, from the registry of sources (approvals_logic.SOURCES): amount,
  branch, who asked, age in hours and the evidence link of each item, oldest first. A source whose module, doctype or field is missing on this
  site is skipped cleanly (feature detection; shown as "not installed"); a source that fails is shown as an error and the others still load.
- decide(source, name, decision, reason): approve / reject in one tap. The inbox never writes a source document: it calls the document's OWN
  approve / reject method (the registry names it) as the person who tapped, so every rule of the document applies unchanged (who decides,
  branch, four eyes, states, reasons, step-up) and the refusal comes back with the document's own code. Approval through the inbox is never
  weaker than on the document itself. Before the call the inbox also runs the source's own request guard (refuse_request) for a person who is
  not the owner, and decides only what it lists (the item must still match the source's waiting filter). A rejection always needs a reason.
  Every decision is a PARIS Audit Log row (approval_inbox_decision).
- Who: the owner, by default only (D-097 actions APR-VIEW / APR-DECIDE, default roles none). A person the owner grants sees only what the
  source's own list rules show him (frappe.get_list as that person, fields above permission level 0 left out) and never the owner-only
  sources (permission requests, month close, emergency). Fixed, never configurable: Guest, a PARIS Cashier, and (D-036, once an owner is
  designated) Administrator and a System Manager who is no accountant see nothing.
- Permission requests (D-097 "Ask"): the owner approves one with a Grant for the asked branch valid TODAY only, beside his general Ask rule
  (approvals_logic.grant_plan: his Ask rule is never lost); when that is not possible he changes the rule on its own screen. A rejection is
  recorded and the person is told.
- badge(): the count only. scheduled(): every morning one desk alert and one WhatsApp message to the owner (QUEUED as PARIS WhatsApp Message,
  Pending; nothing is sent here) when items wait longer than the owner's hours (PARIS Settings approvals_reminder_hours, owner only), counts
  per source only, at most once a day (the day's approval_inbox_reminder audit row). Nothing posts or changes a price by itself."""
import importlib
import importlib.util
import json

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, flt, get_datetime, getdate, now_datetime

from paris_erp import approvals_logic as L
from paris_erp import branch as B
from paris_erp import clock
from paris_erp import permission_rules as PR

ACTIONS = {"APR-VIEW": (), "APR-DECIDE": ()}          # D-097: the owner only, unless he grants a person (PARIS Permission Rule)
WHAT = {"APR-VIEW": "Viewing the owner approvals inbox", "APR-DECIDE": "Deciding from the owner approvals inbox"}
CASHIER_ROLE = "PARIS Cashier"
SETTING = "approvals_reminder_hours"
OWNER_ONLY_KINDS = ("grant", "month_close", "emergency")
LIMIT = 200
ASK_EVENT, ANSWERED_EVENT = "permission_ask", "approval_ask_answered"
REMINDER_EVENT = "approval_inbox_reminder"           # the once-a-day guard of the owner's reminder (R29 claim 5)
ASK_DAYS = 7
TEST_SOURCES = []           # runtime tests only (read while frappe.flags.paris_f29_test_sources is set by Python code): fake sources


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


def _refuse(code, msg, exc=frappe.PermissionError):
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS approvals"))


def has_permission(action, user=None):
    """The inbox's own gate (D-097): "owner" for the owner, "granted" for a person he granted; everybody else is refused."""
    from paris_erp import audit_log, blind

    user = user or frappe.session.user
    if _is_owner(user):
        return "owner"
    if not user or user == "Guest":
        _refuse("NOT_ALLOWED", _("Sign in first."))
    if blind.owner_only_figures(user):          # D-036: fixed, whatever the owner's rule
        audit_log.defer("permission_refused", None, None, reason=WHAT[action], details={"action": action, "user": user, "fixed": "D-036"})
        _refuse("COMPANY_FIGURES", _("The owner approvals inbox is the designated owner's (D-036)."))
    if CASHIER_ROLE in frappe.get_roles(user):     # fixed: a till account never reaches the owner's inbox
        audit_log.defer("permission_refused", None, None, reason=WHAT[action], details={"action": action, "user": user, "fixed": "cashier"})
        _refuse("NOT_ALLOWED", _("The owner approvals inbox is not open to a cashier account."))
    PR.require(action, ACTIONS[action], WHAT[action], code="NOT_ALLOWED")
    return "granted"


def may_open(user=None):
    """STAFF SCREENS (24 Dec): would the inbox open for this person? The same rules as has_permission("APR-VIEW") (its fixed rules, then the
    owner's rule APR-VIEW: not Block), asked without a refusal or an audit row: for the desk's links and the menu only (paris_erp.role_screens
    PAGE_GATES). Opening the inbox still runs has_permission itself."""
    from paris_erp import blind

    user = user or frappe.session.user
    guest = not user or user == "Guest"
    owner = not guest and _is_owner(user)
    closed = L.inbox_closed_by_rule(owner, [] if guest else frappe.get_roles(user), (not guest and not owner and blind.owner_only_figures(user)),
                                    guest=guest)
    if closed:
        return False
    return owner or PR.decide(user, "APR-VIEW", ACTIONS["APR-VIEW"]) != "Block"


# ================================================================ the registry
def sources():
    out = list(L.SOURCES)
    if frappe.flags.get("paris_f29_test_sources"):
        out += list(TEST_SOURCES)
    return out


def _source(key):
    if not isinstance(key, str):
        _refuse("BAD_PAYLOAD", _("Unknown source."), frappe.ValidationError)
    for s in sources():
        if s.key == key:
            return s
    _refuse("BAD_PAYLOAD", _("Unknown source."), frappe.ValidationError)


def _method(path):
    try:
        return frappe.get_attr(path)
    except Exception:  # noqa: BLE001
        return None


def _offered(c):
    if c is None:
        return False
    if c.method in ("submit", "grant"):
        return True
    return _method(c.method) is not None


def present(src):
    """Feature detection: the source's module imports, its doctype has a table, its marker field exists."""
    try:
        if importlib.util.find_spec(src.module) is None:
            return False
        importlib.import_module(src.module)
    except Exception:  # noqa: BLE001
        return False
    if src.doctype:
        if not frappe.db.table_exists(src.doctype):
            return False
        if src.requires_field and not frappe.get_meta(src.doctype).has_field(src.requires_field):
            return False
    return True


def _guard(src, user, name=None):
    """The source's own request guard (D-036 / scope on every route) for a person who is not the owner: never weaker than the source."""
    try:
        mod = importlib.import_module(src.module)
    except Exception:  # noqa: BLE001
        return
    fn = getattr(mod, "refuse_request", None)
    if callable(fn) and src.doctype:
        fd = {"doctype": src.doctype}
        if name:
            fd["name"] = name
        fn(user, "/api/method/paris_erp.approvals.decide", frappe._dict(fd))


# ================================================================ the items
def _slug(doctype):
    return frappe.scrub(doctype).replace("_", "-")


def _who(user):
    if not user:
        return None
    try:
        return frappe.utils.get_fullname(user)
    except Exception:  # noqa: BLE001
        return user


def _item(src, name, amount=None, branch=None, by=None, on=None, link=None, evidence=None, title=None, now=None, actions=True):
    age = L.age_hours(get_datetime(on) if on else None, now)
    return {"source": src.key, "label": src.label, "name": name, "title": title, "amount": None if amount is None else flt(amount, 2),
            "branch": branch, "by": by, "by_name": _who(by), "on": str(on) if on else None, "age_hours": age,
            "age_text": L.wait_text(age) if on else "", "link": link, "evidence": evidence,
            "can_approve": bool(actions and _offered(src.approve)), "can_reject": bool(actions and _offered(src.reject))}


def _doc_rows(src, user, owner_mode, now):
    meta = frappe.get_meta(src.doctype)
    wanted = [f for f in ("name", src.amount, src.branch, src.branch_from_profile, src.by, src.on, src.evidence) if f]
    if not owner_mode:          # a granted person: no field above permission level 0 (cost, values)
        wanted = [f for f in wanted if not (meta.get_field(f) and cint(meta.get_field(f).permlevel) > 0)]
    fields = list(dict.fromkeys(wanted))
    filters = dict(src.pending)
    if src.today_only and src.on:
        filters[src.on] = [">=", str(clock.today())]
    getter = frappe.get_all if owner_mode else frappe.get_list
    rows = getter(src.doctype, filters=filters, fields=fields, order_by="creation asc", limit_page_length=LIMIT)
    out = []
    for r in rows:
        branch = r.get(src.branch) if src.branch else (B.branch_of_profile(r.get(src.branch_from_profile)) if src.branch_from_profile and r.get(src.branch_from_profile) else None)
        out.append(_item(src, r.name, amount=r.get(src.amount) if src.amount else None, branch=branch, by=r.get(src.by), on=r.get(src.on),
                         link=f"/app/{_slug(src.doctype)}/{r.name}", evidence=r.get(src.evidence) if src.evidence else None, now=now))
    return out


def _asks(open_only=True):
    since = add_to_date(now_datetime(), days=-ASK_DAYS)
    rows = frappe.get_all("PARIS Audit Log", filters={"event": ASK_EVENT, "logged_at": [">=", since]},
                          fields=["name", "user", "reason", "details", "logged_at", "reference_doctype", "reference_name"], order_by="logged_at desc",
                          limit_page_length=1000)
    if not rows or not open_only:
        return rows
    answered = set(frappe.get_all("PARIS Audit Log", filters={"event": ANSWERED_EVENT, "reference_doctype": "PARIS Audit Log",
                                                              "reference_name": ["in", [r.name for r in rows]]}, pluck="reference_name",
                                  limit_page_length=0))
    return [r for r in rows if r.name not in answered]


def _ask_key(r):
    d = _details(r)
    return (cstr(d.get("user") or r.user), cstr(d.get("action")), cstr(d.get("branch") or ""))


def _details(r):
    try:
        d = json.loads(r.details or "{}")
    except (TypeError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


def _grant_rows(src, now):
    out, seen = [], set()
    for r in _asks():
        k = _ask_key(r)
        if k in seen or not k[1]:
            continue            # the newest request of the same person, action and branch stands for the others
        seen.add(k)
        out.append(_item(src, r.name, branch=k[2] or None, by=k[0], on=r.logged_at, title=f"{cstr(r.reason)[:200]} ({k[1]})",
                         link=f"{src.route}?user={k[0]}", now=now))
    return out


def _emergency_rows(src, now):
    rows = frappe.get_all(src.doctype, filters={"status": "Waiting"}, fields=["name", "switch", "reason", "requested_at"], order_by="requested_at asc",
                          limit_page_length=LIMIT)
    return [_item(src, r.name, on=r.requested_at, title=f"{r.switch}: {cstr(r.reason)[:200]}", link=f"{src.route}/{r.name}", now=now, actions=False)
            for r in rows]


def _month_rows(src, now):
    from paris_erp import month_close_logic as M

    first = getdate(clock.today()).replace(day=1)
    start = add_to_date(first, months=-1)
    out = []
    for c in frappe.get_all("Company", fields=["name", "abbr"], limit_page_length=0):
        pname = M.period_name(c.abbr, getdate(start))
        if frappe.db.exists("Accounting Period", {"period_name": pname, "disabled": 0}):
            continue
        out.append(_item(src, f"{c.name}|{getdate(start):%Y-%m}", title=f"{c.name}: {getdate(start):%Y-%m}", on=get_datetime(first), link=src.route,
                         now=now, actions=False))
    return out


def _rows(src, user, owner_mode, now):
    if src.kind == "doc":
        return _doc_rows(src, user, owner_mode, now)
    if not owner_mode:
        return []
    if src.kind == "grant":
        return _grant_rows(src, now)
    if src.kind == "emergency":
        return _emergency_rows(src, now)
    if src.kind == "month_close":
        return _month_rows(src, now)
    return []


def collect(user=None, owner_mode=True):
    """Every waiting item this viewer may see, and the state of each source (ok / not installed / no access / error / owner only)."""
    now = now_datetime()
    items, states = [], []
    for src in sources():
        st = {"key": src.key, "label": src.label, "state": "ok", "count": 0}
        states.append(st)
        if not owner_mode and src.kind in OWNER_ONLY_KINDS:
            st["state"] = "owner_only"
            continue
        if not present(src):
            st["state"] = "not_installed"
            continue
        try:
            frappe.db.savepoint("paris_approvals_source")
            if not owner_mode:
                _guard(src, user)
            got = _rows(src, user, owner_mode, now)
        except frappe.PermissionError:
            frappe.db.rollback(save_point="paris_approvals_source")
            frappe.local.message_log = []
            st["state"] = "no_access"
            continue
        except Exception as exc:  # noqa: BLE001  (one broken source never hides the others)
            frappe.db.rollback(save_point="paris_approvals_source")
            frappe.local.message_log = []
            frappe.log_error(title="paris_erp approvals inbox source", message=f"{src.key}: {str(exc)[:300]}")
            st["state"] = "error"
            continue
        st["count"] = len(got)
        items += got
    return L.sort_items(items), states


@frappe.whitelist(methods=["GET", "POST"])
def inbox():
    """صندوق الموافقات: what waits for the owner (or what a person he granted may see)."""
    user = frappe.session.user
    mode = has_permission("APR-VIEW")
    items, states = collect(user, owner_mode=(mode == "owner"))
    if not _decides(user):
        for x in items:
            x["can_approve"] = x["can_reject"] = False
    return {"items": items, "sources": states, "count": len(items), "viewer": mode, "reminder_hours": _hours()}


def _decides(user):
    return _is_owner(user) or PR.decide(user, "APR-DECIDE", ACTIONS["APR-DECIDE"]) == "Grant"


@frappe.whitelist(methods=["GET", "POST"])
def badge():
    """The number on the owner's badge (the count only)."""
    user = frappe.session.user
    mode = has_permission("APR-VIEW")
    items, _states = collect(user, owner_mode=(mode == "owner"))
    return {"count": len(items)}


# ================================================================ the decision
def _visible(src, name, user):
    rows = frappe.get_list(src.doctype, filters=dict(src.pending, name=name), pluck="name", limit_page_length=1)
    return bool(rows) and frappe.has_permission(src.doctype, "read", doc=name, user=user)


@frappe.whitelist(methods=["POST"])
def decide(source: str, name: str, decision: str, reason: str | None = None):
    """موافقة / رفض: the document's OWN approve / reject method, called as the person who tapped (never weaker than the document)."""
    from paris_erp import audit_log

    user = frappe.session.user
    mode = has_permission("APR-DECIDE")
    if mode != "owner":
        has_permission("APR-VIEW")          # a person who may decide but not see the inbox decides nothing through it
    src = _source(source)
    try:
        decision = L.check_decision(decision)
        text = L.check_text(decision, reason)
    except ValueError as e:
        _refuse("REASON_REQUIRED" if "reason" in str(e) else "BAD_PAYLOAD", str(e), frappe.ValidationError)
    if not isinstance(name, str) or not name.strip() or len(name) > 200 or name != name.strip():
        # V29 claim 4: MariaDB compares 'X ' (and 'x') equal to 'X': only the exact stored name is decided and logged
        _refuse("BAD_PAYLOAD", _("Unknown item."), frappe.ValidationError)
    if not present(src):
        _refuse("SOURCE_MISSING", _("This kind of request is not installed on this site."), frappe.ValidationError)
    c = src.approve if decision == "approve" else src.reject
    if not _offered(c):
        _refuse("DECIDE_ON_ITS_SCREEN", _("This request is decided on its own screen (open it from the link)."), frappe.ValidationError)
    if mode != "owner":
        if src.kind != "doc":
            _refuse("NOT_ALLOWED", _("This kind of request is the owner's alone."))
        _guard(src, user, name)
        if not _visible(src, name, user):
            _refuse("NOT_FOUND", _("This request is not in your inbox."))
    if src.kind == "doc":
        # V29 claim 3: a locking read (latest committed row, locked until the end of the request): two taps at the same instant are
        # serialised and the second finds the item no longer waiting. Claim 4: the stored name must be exactly the name asked for.
        stored = frappe.db.get_value(src.doctype, dict(src.pending, name=name), "name", for_update=True)
        if not stored:
            _refuse("NOT_WAITING", _("This request is no longer waiting (decided, changed or unknown)."), frappe.ValidationError)
        if stored != name:
            _refuse("BAD_PAYLOAD", _("Unknown item."), frappe.ValidationError)
    branch = None
    if src.kind == "doc":
        # R29 claim 6: the branch is resolved as the listing does (a source whose branch is its POS Profile's warehouse, e.g. cash moves)
        if src.branch:
            branch = frappe.db.get_value(src.doctype, name, src.branch)
        elif src.branch_from_profile:
            profile = frappe.db.get_value(src.doctype, name, src.branch_from_profile)
            branch = B.branch_of_profile(profile) if profile else None
    result = _run(src, c, name, decision, text)
    audit_log.log("approval_inbox_decision", src.doctype if src.kind == "doc" else "PARIS Audit Log", name, reason=text, branch=branch,
                  details={"source": src.key, "decision": decision, "method": c.method, "viewer": mode})
    return {"source": src.key, "name": name, "decision": decision, "result": _plain(result)}


def _plain(v):
    try:
        return json.loads(frappe.as_json(v))
    except Exception:  # noqa: BLE001
        return cstr(v)[:500]


def _run(src, c, name, decision, text):
    if c.method == "grant":
        return _decide_ask(name, decision, text)
    if c.method == "submit":
        doc = frappe.get_doc(src.doctype, name)
        doc.check_permission("submit")          # ERPNext's own rule, then the feature's own submit hooks (F22: APO-APPROVE)
        doc.submit()
        return {"name": doc.name, "docstatus": doc.docstatus}
    fn = _method(c.method)
    return fn(**L.call_kwargs(c, name, text))


# ================================================================ permission requests (D-097 "Ask")
def _decide_ask(name, decision, text):
    from paris_erp import audit_log
    from paris_erp.owner import is_owner

    if not is_owner(frappe.session.user):
        _refuse("OWNER_ONLY", _("Only the owner answers a permission request."))
    row = frappe.get_all("PARIS Audit Log", filters={"name": name, "event": ASK_EVENT}, fields=["name", "user", "reason", "details", "logged_at"])
    if not row or row[0].name != name:
        _refuse("NOT_FOUND", _("Unknown permission request."), frappe.ValidationError)
    row = row[0]
    key = _ask_key(row)
    same = [r.name for r in _asks() if _ask_key(r) == key]
    if name not in same:
        _refuse("ALREADY_ANSWERED", _("This permission request was already answered."), frappe.ValidationError)
    # V29 claim 3 (double tap): the request rows are locked (in key order) and their answers read again with a locking read (the latest
    # committed rows, not this request's snapshot): of two taps at the same instant the second waits, then finds the request answered.
    frappe.db.sql("select name from `tabPARIS Audit Log` where name in %s order by name for update", (tuple(same),))
    done = {d[0] for d in frappe.db.sql("select reference_name from `tabPARIS Audit Log` where event = %s and reference_doctype = 'PARIS Audit Log' "
                                        "and reference_name in %s for update", (ANSWERED_EVENT, tuple(same)))}
    if name in done:
        _refuse("ALREADY_ANSWERED", _("This permission request was already answered."), frappe.ValidationError)
    same = [n for n in same if n not in done]
    who, action, branch = key[0], key[1], key[2] or None
    if not who or not action or not frappe.db.exists("User", who):
        _refuse("BAD_PAYLOAD", _("This permission request names no person or action."), frappe.ValidationError)
    rule = None
    if decision == "approve":
        if not PR.works_in_branch(who, branch):     # the one definition, shared with the rule itself (D-118)
            # V29 claim 2: branch isolation is fixed (D-097): a branch-restricted person is never given a Grant for a branch he does not work in
            _refuse("NOT_HIS_BRANCH", _("{0} does not work in {1}: a permission for another branch is not given from the inbox (reject the "
                                        "request, or change the person's branches first).").format(who, branch), frappe.ValidationError)
        rules = frappe.get_all(PR.DT, filters={"user": who, "action": action},
                               fields=["name", "decision", "branch", "valid_until", "user_creation"])
        live = [r for r in rules if PR._live(r, who)]
        if L.grant_plan(branch, [dict(r) for r in live]) != "branch_grant_today":
            _refuse("ASK_RULE_EDIT", _("This request cannot be approved for today alone without changing your rule: open the person's rule and "
                                       "change it there."), frappe.ValidationError)
        note = f"F29 inbox: approved for today only ({clock.today()}). {text or ''}".strip()
        old = [r for r in rules if (r.branch or None) == branch]
        if old and not PR._live(frappe._dict(old[0], valid_until=None), who):
            # R29 claim 4.2: a rule made for an EARLIER User record with the same id never applies to this person (R9-3) and keeps that
            # binding when it is saved again: renewing it would report a Grant that does not apply. The owner deletes it on its own screen.
            _refuse("ASK_RULE_EDIT", _("An old rule of this branch belongs to an earlier account with the same id: delete it on the rule screen, "
                                       "then approve again."), frappe.ValidationError)
        if old:         # an expired rule of that branch (a live one would have stopped above): renewed for today, through the rule's own checks
            doc = frappe.get_doc(PR.DT, old[0].name)
            doc.decision, doc.valid_until, doc.reason = "Grant", clock.today(), note[:500]
            doc.save()
        else:
            doc = frappe.get_doc({"doctype": PR.DT, "user": who, "action": action, "decision": "Grant", "branch": branch,
                                  "valid_until": clock.today(), "reason": note[:500]})
            doc.insert()           # the rule's own validate: the owner only, never for himself, one rule per person / action / branch
        rule = doc.name
    for n in same:
        audit_log.log(ANSWERED_EVENT, "PARIS Audit Log", n, reason=text or decision, target_user=who,
                      details={"decision": decision, "action": action, "branch": branch, "rule": rule})
    _notify(who, f"PARIS: your request ({action}) was {'approved for today' if decision == 'approve' else 'refused'}"
            + (f": {text}" if text and decision == "reject" else ""))
    return {"request": name, "decision": decision, "rule": rule}


def _notify(user, subject):
    try:
        frappe.db.savepoint("paris_approvals_notify")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "subject": frappe.utils.escape_html(subject)[:140],
                            "email_content": frappe.utils.escape_html(subject)})
        n.flags.ignore_permissions = True
        n.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_approvals_notify")
        frappe.log_error(title="paris_erp approvals notify", message=str(exc)[:300])


# ================================================================ settings and the daily reminder
def _hours():
    from paris_erp import settings_read

    try:
        return L.reminder_hours(settings_read.raw(SETTING))
    except ValueError:
        return L.REMINDER_DEFAULT_HOURS


def validate_settings(doc, method=None):
    if _skip():
        return
    try:
        L.reminder_hours(doc.get(SETTING))
    except ValueError as e:
        _refuse("BAD_PAYLOAD", str(e), frappe.ValidationError)


def scheduled(since=None):
    """Every morning: one reminder to the owner of the items waiting longer than his hours (desk alert, WhatsApp QUEUED Pending; once a day).
    The scheduler calls it without `since`: the guard looks at the whole PARIS day. `since` (a datetime, only from Python: the runtime test, so a
    reminder the site's own job made earlier today does not hide the claim under test) may only start the guard's window later within today."""
    from paris_erp import audit_log
    from paris_erp.owner import owner_account

    hours = _hours()
    items, _states = collect(None, owner_mode=True)
    text = L.reminder_text(items, hours, {s.key: s.label for s in sources()})
    if not text:
        return None
    today = getdate(clock.today())
    start = L.reminder_window_start(today, now_datetime(), get_datetime(since) if since else None)
    if frappe.db.exists("PARIS Audit Log", {"event": REMINDER_EVENT, "logged_at": [">=", str(start)]}):
        return None          # already reminded today (R29 claim 5: the inbox's own audit row, never the text of a message of another source)
    owner = owner_account() or "Administrator"
    _notify(owner, text)
    try:
        frappe.db.savepoint("paris_approvals_whatsapp")
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": text[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        audit_log.log(REMINDER_EVENT, "PARIS WhatsApp Message", m.name, reason=f"{len(L.stale(items, hours))} waiting longer than {hours} hours",
                      target_user=owner, details={"hours": hours, "before": {"reminded today": "no"},
                                                  "after": {"reminded today": "yes", "waiting": len(L.stale(items, hours))}})
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_approvals_whatsapp")
        frappe.log_error(title="paris_erp approvals reminder", message=str(exc)[:300])
        return None
    frappe.db.commit()  # nosemgrep: the reminder of a scheduled job
    return m.name
