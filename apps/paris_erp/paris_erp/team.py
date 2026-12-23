"""TEAM-1 T1 (D-139, D-016 / R-23; design docs/design/TEAM1_DESIGN.md part 2): the owner's management team «فريقك» — cards, runs, life.

- PARIS Team Card / Card Person / Card Event / Run: written by the team only (a writer flag), never changed or deleted by a person; read by the
  owner alone (has_permission, query conditions and a refusal of every request that names them, Administrator included once an owner is
  designated). Staff views come with piece T6, through an allow-list endpoint, never the doctype.
- The morning round (*/15 job, once a day from the owner's time, a named DB lock and a unique day row) and the urgent sweep (*/5 job, ST1 and RI5
  in T1, bounded by the sources' time fields from a stored cursor minus 10 minutes). One failing check never hides the others; failed or
  incomplete never closes a card and never says «كله تمام». No hook on the sales path.
- Off by default (team_enabled, the owner's alone, PARIS Settings permission level 1, fresh reason, logged before and after through limits.py,
  his own session and step-up when the access guard enforces). Off = the program behaves exactly as today; nothing is ever SENT here (piece T4/T5).
- The owner's seven open choices (design part 1) are not recorded as his decisions: the cautious defaults are settings he changes."""
import datetime
import json
import time

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, get_datetime, now_datetime

from paris_erp import clock
from paris_erp import team_checks as C
from paris_erp import team_logic as L

DT = "PARIS Team Card"
PERSON = "PARIS Team Card Person"
EVENT = "PARIS Team Card Event"
RUN = "PARIS Team Run"
MESSAGE = "PARIS Team Message"
DOCTYPES = (DT, PERSON, EVENT, RUN, MESSAGE)
SETTINGS = "PARIS Settings"
SERVER_FIELDS = ("team_started_on", "team_sweep_cursor", "team_last_run_now")
LOCK = "paris_team_run"           # one lock for the round, the sweep and run_now: they never write the same new card at once (review M5)
RUN_KEEP_DAYS = 30
PIECE = 7                         # the pieces whose checks are being built (design 2.13); a check runs once its function exists (_built)
ROUND_DAYS = 7                    # the round reads the last 7 days of the urgent facts again
OVERLAP_MIN = 10
CHECK_BUDGET_S = 60
RUN_NOW_EVERY_S = 600
WHAT = "The management team «فريقك»"
ACTIONS = {"TEAM-VIEW": ("PARIS Branch Manager",), "TEAM-ASSIGN": ()}       # D-097 (design 2.7): the page for staff; the figures need each source


# ---------------------------------------------------------------- who reads: the owner alone
def _owner_view(user=None):
    from paris_erp.owner import is_owner, owner_account

    user = user or frappe.session.user
    return bool(user) and user != "Guest" and (is_owner(user) or (user == "Administrator" and not owner_account()))


def _refuse(code, msg, exc=frappe.PermissionError):
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS team"))


def _require_reader(what=WHAT, himself=False):
    """The owner (Administrator before one is designated). himself: a change (act, run_now) also needs the owner signed in as himself when
    the access guard enforces: not an API key, a token or an impersonation (review M4)."""
    user = frappe.session.user
    if not _owner_view(user):
        from paris_erp import audit_log

        audit_log.defer("permission_refused", None, None, reason=cstr(what)[:140], details={"user": user, "rule": "TEAM-OWNER"})
        _refuse("OWNER_ONLY", _("{0} is the owner's (D-139).").format(what))
    if himself:
        from paris_erp import access_control as AC

        if AC.mode() == "enforce" and user != "Administrator" and not AC._owner_himself():
            _refuse("OWNER_ONLY", _("{0}: a change needs the owner signed in as himself (not an API key, a token or another session).").format(what))
    return user


def has_permission(doc=None, ptype=None, user=None, **kwargs):
    if ptype not in (None, "read", "select", "report"):
        return False                 # nobody writes, deletes, prints, e-mails, shares or exports a team row
    return _owner_view(user)


def query_conditions(user=None, doctype=None):
    return "" if _owner_view(user) else "1=0"


def _writing():
    return cint(frappe.flags.get("paris_team_writer")) > 0


class _Writer:
    def __enter__(self):
        frappe.flags.paris_team_writer = cint(frappe.flags.get("paris_team_writer")) + 1

    def __exit__(self, *a):
        frappe.flags.paris_team_writer = max(0, cint(frappe.flags.get("paris_team_writer")) - 1)


def validate_row(doc, method=None):
    if not _writing():
        _refuse("TEAM_LOCKED", _("The team's cards, history and runs are written by the team only."))


def refuse_change(doc, *args, **kwargs):
    _refuse("TEAM_LOCKED", _("The team's cards, history and runs are never deleted or renamed."))


def refuse_request(user, path, fd):
    """Every route that names a team doctype (form, REST, print, export, report, frappe.client, DocShare, Version, File) for anybody but the owner,
    Administrator included once an owner is designated (Frappe skips has_permission for him)."""
    from paris_erp import blind

    if not user or user == "Guest" or _owner_view(user):
        return
    named = set(blind._doctypes_named(fd)) | {blind._doctype_of(path, fd)}
    for k in ("parent", "ref_doctype", "reference_doctype", "attached_to_doctype", "share_doctype", "doc_type"):
        if fd.get(k):
            named.add(fd.get(k))
    if named & set(DOCTYPES):
        _refuse("OWNER_ONLY", _("The management team is the owner's (D-139)."))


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
    if path.startswith(("/api/", "/printview", "/app/", "/desk/")) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    before_request()


def guard_linked(doc, method=None):
    """DocShare / Version / File / Comment / ToDo naming a team row: refused (a share or an attachment would open it to somebody else)."""
    for k in ("share_doctype", "ref_doctype", "attached_to_doctype", "reference_doctype", "reference_type"):
        if doc.get(k) in DOCTYPES and not _writing():
            _refuse("TEAM_LOCKED", _("A team row is not shared, attached or commented."))


# ---------------------------------------------------------------- the owner's settings
def _raw(fields):
    rows = frappe.db.sql("select `field`, `value` from `tabSingles` where `doctype` = 'PARIS Settings' and `field` in %(f)s", {"f": tuple(fields)},
                         as_dict=True)
    got = {r.field: r.value for r in rows}
    return {f: got.get(f) for f in fields}


def settings():
    raw = _raw(L.SETTINGS_FIELDS + SERVER_FIELDS)
    try:
        s = L.clean_settings(raw)
    except L.TeamError:
        frappe.log_error(title="paris_erp team settings", message="the stored team settings are not valid; the defaults are used (team off)")
        s = L.defaults()
    s["team_started_on"] = get_datetime(raw["team_started_on"]) if raw.get("team_started_on") else None
    s["team_sweep_cursor"] = raw.get("team_sweep_cursor")
    s["team_last_run_now"] = raw.get("team_last_run_now")
    return s


def enabled():
    return bool(settings()["team_enabled"]) and frappe.get_meta(SETTINGS).has_field("team_enabled")


def validate_settings(doc, method=None):
    """PARIS Settings validate: the team's fields are checked here (limits.py makes them the owner's: own session, fresh reason, logged before
    and after). The server fields (when the team was switched on, the sweep cursor) are never taken from a save."""
    from paris_erp import limits

    if limits._skip() or not frappe.get_meta(SETTINGS).has_field("team_enabled"):
        return
    before = doc.get_doc_before_save()
    old = {f: (before.get(f) if before is not None else frappe.db.get_single_value(SETTINGS, f)) for f in L.SETTINGS_FIELDS + SERVER_FIELDS}
    for f in SERVER_FIELDS:
        doc.set(f, old[f])
    new = {f: doc.get(f) for f in L.SETTINGS_FIELDS}
    if all(not limits._differs(old[f], new[f]) for f in L.SETTINGS_FIELDS):
        return
    try:
        L.clean_settings(new)
    except L.TeamError as e:
        frappe.throw(_("[BAD_PAYLOAD] The team settings: {0}.").format(cstr(e)), frappe.ValidationError, title=_("PARIS team"))
    from paris_erp import access_control as AC

    if AC.mode() == "enforce" and AC._stepup_needed():
        AC._refuse_direct("AC-STEPUP", "change of PARIS Settings: the management team", why="step-up required")
    if cint(new["team_enabled"]) and not cint(old["team_enabled"]):
        doc.team_started_on = now_datetime()          # one-off facts older than this make no card: switching on does not flood him
    doc.flags.paris_team_switch = {"before": cint(old["team_enabled"]), "after": cint(new["team_enabled"])}


def on_update_settings(doc, method=None):
    info = doc.flags.get("paris_team_switch")
    doc.flags.paris_team_switch = None
    if not info or info["before"] == info["after"]:
        return
    from paris_erp import audit_log

    audit_log.log("team_switch", SETTINGS, SETTINGS, reason=f"management team switched {'on' if info['after'] else 'off'}", branch="(management team)",
                  details={"control": "management team", "before": {"team_enabled": info["before"]}, "after": {"team_enabled": info["after"]}},
                  sensitivity="owner", outcome="allowed", rule="TEAM-SWITCH", route=audit_log.route())


def _set_server(**values):
    for k, v in values.items():
        frappe.db.set_single_value(SETTINGS, k, v, update_modified=False)


# ---------------------------------------------------------------- cards
def _j(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)


def _event(name, action, from_state, to_state, old_amount=None, new_amount=None, reason=None, by=None):
    with _Writer():
        e = frappe.get_doc({"doctype": EVENT, "card": name, "action": action, "from_state": from_state, "to_state": to_state, "by_user": by or frappe.session.user,
                            "at": now_datetime(), "old_amount": old_amount, "new_amount": new_amount, "reason": cstr(reason)[:300] or None})
        e.flags.ignore_permissions = e.flags.ignore_links = True
        e.flags.ignore_version = True
        e.insert()


def _set(name, values):
    with _Writer():
        frappe.db.set_value(DT, name, values, update_modified=False)


def _people(name, users):
    with _Writer():
        frappe.db.delete(PERSON, {"parent": name, "parenttype": DT})
        for i, u in enumerate(sorted(set(users or ())), 1):
            frappe.get_doc({"doctype": PERSON, "parent": name, "parenttype": DT, "parentfield": "people", "idx": i, "user": u}).db_insert()


def _locked_open(key):
    got = frappe.db.sql("select `name` from `tabPARIS Team Card` where `open_key` = %s for update", (key,))
    return got[0][0] if got else None


def _content(c, meta):
    cost = bool(meta.get("cost")) and any(f.get("cost") for f in c["figures"])
    # number columns are NOT NULL: a card with no plain amount / quantity stores 0, as its first insert did (CI 51209361346)
    return {"severity": c["severity"], "amount": flt(c["amount"]), "quantity": flt(c["quantity"]), "unit": c["unit"], "figures": _j(c["figures"]),
            "headline": c["headline"], "evidence": _j(c["evidence"]), "route": c["route"], "is_cost": 1 if (c["is_cost"] or (meta.get("owner_only") and cost)) else 0,
            "has_cost_figures": 1 if any(f.get("cost") for f in c["figures"]) else 0, "always_show": 1 if meta.get("always_show") else 0,
            "source_status": c.get("status"), "complete": 1 if c.get("complete", True) else 0}


def upsert(c, ctx):
    """One problem, one card: the same card key still true updates the card (figures, last seen, occurrences); a new one is inserted. A rise in
    severity ends a snooze or a mute. Returns (name, created)."""
    meta = L.CHECKS[c["check_id"]]
    key = L.card_key(c["check_id"], c["company"], c["branch"], c["identity"])
    now = now_datetime()
    name = _locked_open(key)
    if not name:
        last = frappe.db.sql("""select `name`, `closed_on` from `tabPARIS Team Card` where `card_key` = %s and `state` = 'closed'
                                order by `closed_on` desc limit 1""", (key,), as_dict=True) if meta["kind"] == "S" else []
        doc = {"doctype": DT, "check_id": c["check_id"], "manager": meta["manager"], "company": c["company"], "branch": c["branch"],
               "identity": c["identity"], "kind": meta["kind"], "card_key": key, "open_key": key, "state": "new", "first_seen": now, "last_seen": now,
               "last_change": now, "occurrences": 1, "as_of": ctx["as_of"], "fact_on": c.get("fact_on"),
               "back_again_of": last[0].name if last and L.back_again(get_datetime(last[0].closed_on), now) else None,
               "needs_notice": 0 if meta.get("learning") else 1}        # a learning card is never to be told (T7)
        doc.update(_content(c, meta))
        try:
            with _Writer():
                d = frappe.get_doc(doc)
                d.flags.ignore_permissions = d.flags.ignore_links = True
                d.flags.ignore_version = True
                frappe.db.savepoint("paris_team_card")
                d.insert()
            _people(d.name, c["people"])
            _event(d.name, "found", None, "new", new_amount=c["amount"], by="(team)")
            return d.name, True
        except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
            frappe.db.rollback(save_point="paris_team_card")     # another sweep wrote it first (K2): update that one
            name = _locked_open(key)
            if not name:
                raise
    cur = frappe.db.get_value(DT, name, ["state", "severity", "amount", "quantity", "source_status", "owner_seen_on", "sent_severity", "sent_amount",
                                         "sent_quantity", "occurrences"], as_dict=True)
    upd = _content(c, meta)
    upd.update({"last_seen": now, "occurrences": cint(cur.occurrences) + 1, "as_of": ctx["as_of"]})
    if c["check_id"] == "ST1" and cur.state != "closed" and cur.owner_seen_on and (
            cur.source_status != c.get("status") or flt(cur.quantity) != flt(c["quantity"])):
        upd["owner_seen_on"] = None           # he saw an earlier state: the decided one must be seen again before the card closes (review M2)
        if cur.state == "seen":
            upd["state"] = "new"
    woke = L.rise_wakes(cur, c["severity"])
    changed = (cur.severity != c["severity"]) or (flt(cur.amount) != flt(c["amount"])) or woke
    if changed:
        upd["last_change"] = now
    if L.worth_telling_again(cur.sent_severity, cur.sent_amount, cur.sent_quantity, c["severity"], c["amount"], c["quantity"]) and cur.sent_severity \
            and not meta.get("learning"):
        upd["needs_notice"] = 1
    if woke:
        upd["state"] = woke
        upd["snooze_until"] = None
    _set(name, upd)
    _people(name, c["people"])
    if woke or cur.severity != c["severity"]:
        _event(name, "severity" if not woke else "woke", cur.state, woke or cur.state, old_amount=cur.amount, new_amount=c["amount"], by="(team)")
    return name, False


def _close(name, reason, by="(team)", state_from=None):
    got = frappe.db.sql("select `state`, `kind` from `tabPARIS Team Card` where `name` = %s for update", (name,), as_dict=True)
    if not got or got[0].state not in L.OPEN_STATES:
        return False                       # closed meanwhile (by him or another run): his own close reason stays (review L1)
    st, kind = got[0].state, got[0].kind
    now = now_datetime()
    _set(name, {"state": "closed", "closed_on": now, "closed_by": by, "close_reason": reason, "last_change": now,
                "open_key": L.open_key(kind, frappe.db.get_value(DT, name, "card_key"), False), "snooze_until": None})
    _event(name, reason, st, "closed", by=by)
    return True


def _open_cards(check_id):
    return frappe.get_all(DT, filters={"check_id": check_id, "state": ["in", list(L.OPEN_STATES)]},
                          fields=["name", "identity", "card_key", "kind", "state", "owner_seen_on", "source_status", "snooze_until", "severity"],
                          limit_page_length=0)


def apply(check_id, res, ctx):
    """Write a check's result: upsert its cards; a complete ok closes its standing cards that are gone ('solved'); a one-off fact read again that
    no longer meets the condition closes ('corrected'). failed / incomplete / not installed never closes anything."""
    meta = L.CHECKS[check_id]
    if res["outcome"] in ("failed", "not_installed"):
        return []
    started = ctx.get("started_on")
    seen_keys, out = set(), []
    for c in res["cards"]:
        c["complete"] = bool(res.get("complete", True))
        if meta["kind"] == "O" and started and c.get("fact_on") and get_datetime(c["fact_on"]) < started:
            continue                       # switched on over old data: an old one-off fact makes no card (C-O2)
        name, created = upsert(c, ctx)
        seen_keys.add(L.card_key(c["check_id"], c["company"], c["branch"], c["identity"]))
        out.append((name, created))
    if not res.get("complete", True) or res["outcome"] == "incomplete":
        return out
    if meta["kind"] == "S" and ctx.get("full", True):
        for r in _open_cards(check_id):
            if r.card_key not in seen_keys:
                _close(r.name, "solved", state_from=r.state)
    if meta["kind"] == "O" and res.get("checked") is not None and check_id != "ST1":
        for r in _open_cards(check_id):
            if r.identity in res["checked"] and r.card_key not in seen_keys:
                _close(r.name, "corrected", state_from=r.state)
    return out


def housekeeping():
    """Snoozes and mutes that ended; a one-off card leaves the open list 14 days after the owner saw it (ST1 excepted); a stocktake card closes
    once the stocktake is decided AND the owner saw it."""
    now = now_datetime()
    for r in frappe.get_all(DT, filters={"state": ["in", ["snoozed", "dismissed"]], "snooze_until": ["<=", now]}, fields=["name", "state", "snooze_until"],
                            limit_page_length=0):
        to = L.wake(r, now)
        if to:
            _set(r.name, {"state": to, "snooze_until": None, "last_change": now})
            _event(r.name, "woke", r.state, to, by="(team)")
    for r in frappe.get_all(DT, filters={"kind": "O", "state": ["in", list(L.OPEN_STATES)], "check_id": ["!=", "ST1"], "owner_seen_on": ["is", "set"]},
                            fields=["name", "state", "owner_seen_on"], limit_page_length=0):
        if L.one_off_expired(get_datetime(r.owner_seen_on), now):
            _close(r.name, "expired", state_from=r.state)
    for r in frappe.get_all(DT, filters={"check_id": "ST1", "state": ["in", list(L.OPEN_STATES)]},
                            fields=["name", "identity", "state", "owner_seen_on", "source_status"], limit_page_length=0):
        status = frappe.db.get_value(C.STOCKTAKE, r.identity, "status")
        if L.stocktake_may_close(status, r.owner_seen_on, r.source_status):
            _close(r.name, "decided_and_seen", state_from=r.state)


# ---------------------------------------------------------------- runs
def _ctx(mode, since=None, full=True, touched=None):
    s = settings()
    return {"mode": mode, "now": now_datetime(), "as_of": clock.now(), "day": clock.today(), "sysday": now_datetime().date(),
            "since": since or add_days(now_datetime(), -ROUND_DAYS),
            "started_on": s["team_started_on"], "full": full, "touched_stocktakes": set(touched or ())}


def _run_row(kind, check_id, started, ended, res=None, run_key=None, error=None, manager=None, day=None):
    with _Writer():
        d = frappe.get_doc({"doctype": RUN, "run_key": run_key, "round": kind, "manager": manager or (L.CHECKS[check_id]["manager"] if check_id in L.CHECKS else None),
                            "check_id": check_id, "started": started, "ended": ended, "outcome": (res or {}).get("outcome") or ("failed" if error else None),
                            "cards": len((res or {}).get("cards") or ()), "complete": 1 if (res or {}).get("complete", False) else 0,
                            "as_of": clock.now(), "error_class": error, "day": day or clock.today(),
                            "notes": _j([L.clean_text(n, 80) for n in (res or {}).get("notes") or ()])})
        d.flags.ignore_permissions = d.flags.ignore_links = True
        d.flags.ignore_version = True
        d.insert()
        return d.name


HOLD_DAYS = 8                     # RI1 reads 7 days back: a one-off owner card of that window holds its documents even once closed (review M3)


def _claimed():
    """({document: (card, severity)}, {(check, identity): (card, severity)}) held by the owner checks' cards (ST1, FI1, FI2, RI3, SA2): the open
    ones, and the one-off ones of RI1's window whatever their state («one problem, one card»; a closed fact never comes back as another card)."""
    docs, keys = {}, {}
    owners = [c for c in L.OWNERSHIP if c not in ("RI1", "EX1")]
    since = add_days(now_datetime(), -HOLD_DAYS)
    rows = frappe.db.sql("""select `name`, `check_id`, `identity`, `evidence`, `severity`, `is_cost` from `tabPARIS Team Card`
                            where `check_id` in %(o)s and (`state` in %(s)s or (`kind` = 'O' and `first_seen` >= %(since)s))""",
                         {"o": tuple(owners), "s": tuple(L.OPEN_STATES), "since": since}, as_dict=True)
    for r in rows:
        keys[(r.check_id, r.identity)] = (r.name, r.severity, r.is_cost)
        try:
            for e in json.loads(r.evidence or "[]"):
                if isinstance(e, dict):
                    d = (e.get("doctype"), e.get("name"))
                    if d not in docs or L.rank(r.severity) > L.rank(docs[d][1]):
                        docs[d] = (r.name, r.severity, r.is_cost)
        except ValueError:
            pass
    return docs, keys


def _absorb(holder, c):
    """A held finding is added to its holding card as a line: its evidence and its people (design 2.4), within the card's limit of 20."""
    cur = frappe.db.get_value(DT, holder, "evidence") or "[]"
    try:
        ev = json.loads(cur)
    except ValueError:
        ev = []
    for e in c["evidence"]:
        if e not in ev and len(ev) < 20:
            ev.append(e)
    with _Writer():
        frappe.db.set_value(DT, holder, "evidence", _j(ev), update_modified=False)
    _people(holder, sorted(set(c.get("people") or ()) | set(frappe.get_all(PERSON, filters={"parent": holder, "parenttype": DT}, pluck="user"))))


def _drop_covered(cid, res, claimed):
    """RI1's findings another card already holds make no card of their own: they are added to that card (design 2.4 order); their identities
    are returned so an RI1 card made for them earlier closes as held."""
    if cid != "RI1" or res.get("outcome") not in ("cards",):
        return res
    docs, keys = claimed
    kept, held = [], []
    for c in res["cards"]:
        h = L.holder_of(c.get("rule"), c.get("branch"), c.get("day"), c.get("docs"), c.get("severity"), docs, keys, is_cost=c.get("is_cost"))
        if h:
            _absorb(h, c)
            held.append(c["identity"])
        else:
            kept.append(c)
    if not held:
        return res
    out = dict(res, cards=kept, held=held, notes=list(res.get("notes") or ()) + [f"{len(held)} held by another card"])
    if not kept:
        out["outcome"] = "ok"
    return out


def run_checks(ids, ctx, kind):
    """Each check in its own savepoint and time budget: one failing check never hides the others (F1, F2). The checks that hold a document run
    first (L.ownership_order), so RI1 can leave out what they hold."""
    results = {}
    for cid in L.ownership_order(ids):
        fn = C.CHECK_FUNCS.get(cid)
        if not fn:
            continue
        t0, started, err = time.monotonic(), now_datetime(), None
        frappe.db.savepoint("paris_team_check")
        try:
            res = _drop_covered(cid, fn(ctx), _claimed() if cid == "RI1" else None)
            if time.monotonic() - t0 > CHECK_BUDGET_S:
                res = dict(res, complete=False, notes=list(res.get("notes") or ()) + ["over its time budget"])
            apply(cid, res, ctx)
            for ident in res.get("held") or ():          # an RI1 card made before its holder existed: one problem, one card (review M4)
                for r in frappe.get_all(DT, filters={"check_id": cid, "identity": ident, "state": ["in", list(L.OPEN_STATES)]}, pluck="name"):
                    _close(r, "held")
        except Exception as exc:  # noqa: BLE001  (one broken check never hides the others)
            try:
                frappe.db.rollback(save_point="paris_team_check")
            except Exception:  # noqa: BLE001  (a deadlock rolled the whole transaction back: the savepoint is gone, the round stops here)
                raise exc from None
            frappe.local.message_log = []
            err = type(exc).__name__
            frappe.log_error(title="paris_erp team check", message=f"{cid}: {err}")      # the class only, never a figure
            res = C.result("failed", complete=False)
        results[cid] = res
        _run_row(kind, cid, started, now_datetime(), res, error=err)
    return results




def _last_ran(cid):
    got = frappe.db.sql("""select max(`ended`) from `tabPARIS Team Run` where `check_id` = %s and `round` in ('morning', 'now')
                           and `outcome` in ('ok', 'cards')""", (cid,))
    return got[0][0] if got and got[0][0] else None


def _built():
    """The checks that run: of the pieces up to PIECE, those whose function is written (T3 is built in steps; one not written yet is shown as
    «لسه ما اتبناش», never as fine)."""
    return [c for c in L.built_checks(PIECE) if c in C.CHECK_FUNCS]


def _due_ids(day, force, managers=None):
    """The checks of today's round: daily ones, and a weekly / monthly one on its day OR when its last good run is older than its period (a
    missed Saturday runs on the next round)."""
    ids = []
    for cid in _built():
        meta = L.CHECKS[cid]
        if managers and meta["manager"] not in managers:
            continue
        due = force or "D" in meta["when"] or meta["when"] == "U"
        for w in ("W", "M"):
            if not due and w in meta["when"]:
                due = L.cadence_today(w, day) or L.catch_up_due(w, day, _last_ran(cid))
        if due:
            ids.append(cid)
    return ids


def _note_missed(day):
    """A round that could not run before 22:00 (server down) is recorded once as missed: the next message and the screen say so (F3)."""
    key = f"morning|{day}"
    if frappe.db.exists(RUN, {"run_key": key}):
        return None
    try:
        frappe.db.savepoint("paris_team_missed")
        name = _run_row("morning", "*", now_datetime(), now_datetime(), {"outcome": "missed", "cards": [], "complete": False}, run_key=key, manager="*")
        return name
    except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
        frappe.db.rollback(save_point="paris_team_missed")
        return None


def _prune_runs():
    with _Writer():
        frappe.db.delete(RUN, {"creation": ["<", add_days(now_datetime(), -RUN_KEEP_DAYS)]})


def _send_safely(what, fn):
    """T4: a failing message layer never undoes the round's cards, its run row or the sweep's cursor (review): its own savepoint, the error class
    logged, never a figure. A card it did not tell keeps needs_notice and goes in the next message."""
    frappe.db.savepoint("paris_team_send")
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_team_send")
        frappe.log_error(title="paris_erp team message", message=f"{what}: {type(exc).__name__}")
        return None


def morning_round(force=False, managers=None, now=None):
    """The round of the day (force: «شغّلهم دلوقتي» / the tests). Returns {run, results, summary} or None (team off, not its time, already run,
    another worker holds the lock: K1)."""
    s = settings()
    if not s["team_enabled"]:
        return None
    now = now or clock.now()
    if not force and not L.round_due(s, now):
        if now.hour * 60 + now.minute >= L.MISSED_AFTER:
            _note_missed(now.date())
        return None
    got = frappe.db.sql("select get_lock(%s, 0)", (LOCK,))
    if not got or not got[0][0]:
        return None
    try:
        day = now.date()
        key = f"now|{now_datetime().isoformat()}|{frappe.generate_hash(length=6)}" if force else f"morning|{day}"
        if not force and frappe.db.exists(RUN, {"run_key": key}):
            return None
        frappe.db.savepoint("paris_team_round")
        try:
            run = _run_row("now" if force else "morning", "*", now_datetime(), None, run_key=key, manager="*")
        except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
            frappe.db.rollback(save_point="paris_team_round")
            return None
        late = (not force) and L.round_late(s, now)
        if late:
            with _Writer():
                frappe.db.set_value(RUN, run, "notes", _j(["late"]), update_modified=False)
        ids = _due_ids(day, force, managers)
        results = run_checks(ids, _ctx("now" if force else "morning", full=True), "now" if force else "morning")
        housekeeping()
        _prune_runs()
        summ = L.summary(list(results.values()), open_cards=frappe.db.count(DT, {"state": ["in", list(L.OPEN_STATES)]}))   # as overview() (Gemini R31 claim 3)
        if not force:                      # T4: the day's one morning message (queued only; «شغّلهم دلوقتي» writes none)
            from paris_erp import team_send as S

            _send_safely("morning", lambda: S.morning(now, [dict(v, check_id=k) for k, v in results.items()]))
        with _Writer():
            frappe.db.set_value(RUN, run, {"ended": now_datetime(), "outcome": summ, "cards": sum(len(r["cards"]) for r in results.values())},
                                update_modified=False)
        return {"run": run, "results": {k: {"outcome": v["outcome"], "cards": len(v["cards"]), "complete": v["complete"]} for k, v in results.items()},
                "summary": summ, "late": late}
    finally:
        frappe.db.sql("select release_lock(%s)", (LOCK,))


def _touched_stocktakes(since):
    if not frappe.db.exists("DocType", C.STOCKTAKE):
        return set()
    rows = frappe.db.sql("""select `name` from `tabPARIS Stocktake` where `diff_lines` > 0 and `submitted_on` is not null
                            and (`submitted_on` >= %(s)s or `decided_on` >= %(s)s)""", {"s": since})
    return {r[0] for r in rows}


def sweep(now=None):
    """The urgent sweep (every 5 minutes): the urgent checks of the pieces built, from the stored cursor minus 10 minutes (the sources' times follow
    the System Settings time, so does the cursor). The permanent key of a one-off card absorbs repeats; the morning round reads 7 days again."""
    s = settings()
    if not s["team_enabled"] or not s["team_urgent_on"]:
        return None
    got = frappe.db.sql("select get_lock(%s, 0)", (LOCK,))
    if not got or not got[0][0]:
        return None
    try:
        stamp = now or now_datetime()
        cur = get_datetime(s["team_sweep_cursor"]) if s.get("team_sweep_cursor") else add_days(stamp, -1)
        since = max(cur - datetime.timedelta(minutes=OVERLAP_MIN), add_days(stamp, -1))   # a held cursor reads one day back at most
        ids = [c for c in _built() if "U" in L.CHECKS[c]["when"]]
        ctx = _ctx("sweep", since=since, full=False, touched=_touched_stocktakes(since))
        results = run_checks(ids, ctx, "sweep")
        housekeeping()
        from paris_erp import team_send as S

        _send_safely("urgent", lambda: S.urgent(clock.now() if now is None else now))       # T4: urgent notices, queued only
        _send_safely("closing", lambda: S.closing(clock.now() if now is None else now))     # D-142: the message after the branches close, queued only
        if all(r["outcome"] != "failed" and r.get("complete", True) for r in results.values()):
            _set_server(team_sweep_cursor=str(stamp))     # a failed or unfinished urgent check keeps the cursor: the next sweep reads it again (R32 c3)
        return {"results": {k: v["outcome"] for k, v in results.items()}, "since": str(since)}
    finally:
        frappe.db.sql("select release_lock(%s)", (LOCK,))


def scheduled_round():
    """*/15: a cheap look; when today's round is due and not done, the round itself runs in the long queue (design 2.5, review M6)."""
    try:
        s = settings()
        now = clock.now()
        if not s["team_enabled"]:
            return
        if not L.round_due(s, now):
            if now.hour * 60 + now.minute >= L.MISSED_AFTER:
                _note_missed(now.date())
                frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
            return
        if frappe.db.exists(RUN, {"run_key": f"morning|{now.date()}"}):
            return
        try:
            frappe.enqueue("paris_erp.team.round_job", queue="long", job_id="paris_team_round", deduplicate=True)
        except TypeError:
            frappe.enqueue("paris_erp.team.round_job", queue="long")
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp team round", message=type(exc).__name__)


def round_job():
    try:
        morning_round()
        frappe.db.commit()  # nosemgrep: a background job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp team round", message=type(exc).__name__)


def scheduled_sweep():
    try:
        sweep()
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp team sweep", message=type(exc).__name__)


# ---------------------------------------------------------------- the owner's screen (plain JSON in T1; the page comes with T2)
CARD_FIELDS = ["name", "check_id", "manager", "company", "branch", "kind", "severity", "amount", "quantity", "unit", "figures", "headline", "evidence",
               "route", "state", "first_seen", "last_seen", "last_change", "occurrences", "snooze_until", "owner_seen_on", "back_again_of", "always_show",
               "is_cost", "source_status", "closed_on", "close_reason"]


def _card_out(r):
    out = dict(r)
    for k in ("figures", "evidence"):
        try:
            out[k] = json.loads(r.get(k) or "[]")
        except ValueError:
            out[k] = []
    out["route"] = L.route(r.get("route"))
    out["manager_label"] = dict(L.MANAGERS).get(r.get("manager"))
    out["label"] = (L.CHECKS.get(r.get("check_id")) or {}).get("label")
    out["actions"] = [a for a in ("seen", "snooze", "dismiss", "wrong", "close") if _allowed(r, a)]
    for k in ("first_seen", "last_seen", "last_change", "snooze_until", "owner_seen_on", "closed_on"):
        if out.get(k):
            out[k] = str(out[k])
    return out


def _allowed(r, action):
    try:
        L.act(r, action, now_datetime(), reason="x" * L.REASON_MIN, days=1)
        return True
    except L.TeamError:
        return False


@frappe.whitelist(methods=["GET"])
def overview():
    """The owner's team: per manager the open cards by severity, and the last outcome of each of its checks (a missing feature or a failed check
    is shown as such: no «كله تمام» on a doubt)."""
    _require_reader()
    s = settings()
    rows = frappe.get_all(DT, filters={"state": ["in", list(L.OPEN_STATES)]}, fields=CARD_FIELDS, limit_page_length=0)
    last = {}
    for cid in _built():          # the newest row of each check, however old (review M1)
        got = frappe.get_all(RUN, filters={"check_id": cid}, fields=["check_id", "outcome", "complete", "ended"], order_by="creation desc", limit=1)
        if got:
            last[cid] = got[0]
    managers = []
    for mid, label in L.MANAGERS:
        ids = [c for c, m in L.CHECKS.items() if m["manager"] == mid]
        built = [c for c in ids if c in set(_built())]
        mine = [r for r in rows if r.manager == mid]
        checks = [{"check_id": c, "label": L.CHECKS[c]["label"], "outcome": (last.get(c) or {}).get("outcome") or "not_run",
                   "complete": bool((last.get(c) or {}).get("complete")), "built": c in built} for c in ids]
        managers.append({"manager": mid, "label": label, "open": len(mine), "built": bool(built),
                         "by_severity": {sev: sum(1 for r in mine if r.severity == sev) for sev in L.SEVERITIES},
                         "checks": checks, "summary": L.summary_text([{"outcome": x["outcome"], "complete": x["complete"]} for x in checks if x["built"]],
                                                                     open_cards=len(mine)) if built else "لسه ما اتبناش"})
    ran = [{"outcome": x["outcome"], "complete": x["complete"]} for m in managers for x in m["checks"] if x["built"]]
    return {"enabled": bool(s["team_enabled"]), "started_on": str(s["team_started_on"]) if s["team_started_on"] else None, "managers": managers,
            "open": len(rows), "summary": L.summary_text(ran, open_cards=len(rows)), "all_clear": L.all_clear(ran, open_cards=len(rows)),
            "missed_today": bool(frappe.db.exists(RUN, {"run_key": f"morning|{clock.today()}", "outcome": "missed"})),
            "late_today": L.LATE_AR if frappe.db.exists(RUN, {"run_key": f"morning|{clock.today()}", "notes": ["like", "%late%"]}) else None,
            "cards": [_card_out(r) for r in L.rank_cards([dict(r, age=0) for r in rows])][:100]}


def _require_viewer():
    """(mode, branches): "owner" (every card), "blind" (an open shift of his own: no card at all, D-026 / D-035, the daily report's rule) or
    "staff" with the branches where he holds TEAM-VIEW. Refused: the D-036 company-figure readers (a non-owner System Manager), chain-wide
    staff (the page shows a branch's cards; a chain is the owner's), and anybody with TEAM-VIEW in none of his branches (logged by the rule)."""
    from paris_erp import blind
    from paris_erp import branch as B
    from paris_erp import permission_rules as PR

    user = frappe.session.user
    if _owner_view(user):
        return "owner", None
    if not user or user == "Guest":
        _refuse("NOT_ALLOWED", _("{0}: sign in first.").format(WHAT))
    if blind.owner_only_figures(user):
        blind._closed(WHAT)
    if not B.is_restricted(user):
        _refuse("OWNER_ONLY", _("{0}: the chain's cards are the owner's; a branch's cards are for its manager (D-139).").format(WHAT))
    mine = B.user_branches(user)
    granted = [b for b in mine if PR.decide(user, "TEAM-VIEW", ACTIONS["TEAM-VIEW"], b) == "Grant"]
    if not granted:
        # a GET: refused and logged, never an ask queued to the owner on every page load (review)
        from paris_erp import audit_log

        audit_log.defer("permission_refused", None, None, reason=cstr(WHAT)[:140], details={"user": user, "rule": "TEAM-VIEW"})
        _refuse("OWNER_ONLY", _("{0}: you do not have this permission (the owner can give it).").format(WHAT))
    if blind.is_blind(user):
        return "blind", []
    return "staff", granted


def _staff_cards(user, branches, branch=None, manager=None, state=None):
    """A staff reader's cards: his branches, the checks staff may read, the source's own permission for that branch (decided now, by the
    owner's rules), never one about him; the allow-list of fields."""
    import importlib

    from paris_erp import permission_rules as PR

    if branch:
        branches = [b for b in branches if b == branch]
    if not branches or (state and state not in L.OPEN_STATES):
        return []                    # open cards only: the history (closed, dismissed) is the owner's (review)
    f = {"branch": ["in", branches], "is_cost": 0, "check_id": ["in", list(L.STAFF_SOURCE)],
         "state": state if state in L.OPEN_STATES else ["in", list(L.OPEN_STATES)]}
    if manager in L.MANAGER_IDS:
        f["manager"] = manager
    rows = frappe.get_all(DT, filters=f, fields=CARD_FIELDS, order_by="last_change desc", limit_page_length=200)
    people = {}
    for p in frappe.get_all(PERSON, filters={"parent": ["in", [r.name for r in rows] or [""]], "parenttype": DT}, fields=["parent", "user"],
                            limit_page_length=0):
        people.setdefault(p.parent, set()).add(p.user)
    allowed, out, counting = {}, [], {}
    for r in rows:
        if not L.staff_may_see(r, user, branches, people.get(r.name, ())):
            continue
        if r.check_id in L.STAFF_STOCK:          # a named counter of an open count of this branch sees no stock quantity (design 2.7)
            if r.branch not in counting:
                try:
                    from paris_erp import stocktake as STK

                    counting[r.branch] = STK.blind_warehouse(user, r.branch)
                except ImportError:
                    counting[r.branch] = False
            if counting[r.branch]:
                continue
        src = L.STAFF_SOURCE[r.check_id]
        if src:
            key = (src, r.branch)
            if key not in allowed:
                try:
                    mod = importlib.import_module(f"paris_erp.{src[0]}")
                    allowed[key] = PR.decide(user, src[1], mod.ACTIONS[src[1]], r.branch) == "Grant"
                except (ImportError, AttributeError, KeyError):
                    allowed[key] = False          # the source is not installed: its cards are not his
            if not allowed[key]:
                continue
        out.append(L.staff_card(r))
    return out


@frappe.whitelist(methods=["GET"])
def my_cards(branch=None, manager=None, state=None):
    """The cards for the caller: the owner every card; a TEAM-VIEW holder his branches' cards he may read (design 2.7); nobody during his own
    open shift. A GET changes nothing."""
    mode, branches = _require_viewer()
    if mode == "blind":
        return {"cards": [], "blind": True, "note": L.BLIND_NOTE_AR}
    if mode == "staff":
        return {"cards": _staff_cards(frappe.session.user, branches, cstr(branch)[:140] if branch else None, manager, state), "staff": True}
    f = {}
    if state in L.STATES:
        f["state"] = state
    else:
        f["state"] = ["in", list(L.OPEN_STATES)]
    if manager in L.MANAGER_IDS:
        f["manager"] = manager
    if branch:
        f["branch"] = cstr(branch)[:140]
    rows = frappe.get_all(DT, filters=f, fields=CARD_FIELDS, order_by="last_change desc", limit_page_length=200)
    return {"cards": [_card_out(r) for r in rows]}


@frappe.whitelist(methods=["POST"])
def act(card: str, action: str, reason: str | None = None, days=None, expected_state: str | None = None):
    """The owner's action on a card: seen, snooze (1 / 3 / 7 days), dismiss (reason; mutes the key 30 days), wrong (reason; counts against the
    check), close (a one-off fact, reason). The card row is locked; a stale expected_state gets the current card back (K3, K4)."""
    user = _require_reader(himself=True)
    if not isinstance(card, str) or not frappe.db.exists(DT, card):
        _refuse("BAD_PAYLOAD", _("Unknown card."), frappe.ValidationError)
    frappe.db.sql("select `name` from `tabPARIS Team Card` where `name` = %s for update", (card,))
    r = frappe.db.get_value(DT, card, CARD_FIELDS + ["card_key"], as_dict=True)
    if expected_state and expected_state != r.state:
        return {"changed": False, "card": _card_out({k: v for k, v in r.items() if k != "card_key"})}
    try:
        upd = L.act(r, cstr(action), now_datetime(), reason=reason, days=days)
    except L.TeamError as e:
        _refuse(e.code, cstr(e).split("] ", 1)[-1], frappe.ValidationError)
    why = upd.pop("reason", None)
    if upd.get("state") == "closed":
        upd["open_key"] = L.open_key(r.kind, r.card_key, False)
        upd["closed_by"] = user
    upd["last_change"] = now_datetime()
    _set(card, upd)
    _event(card, cstr(action), r.state, upd.get("state", r.state), reason=why, by=user)
    from paris_erp import audit_log

    # no check, branch or figure in the log: others read the audit log, and a card about a person must not be guessed from it (review L2)
    audit_log.log("team_card_action", DT, card, reason=cstr(action), branch="(management team)", sensitivity="owner", outcome="allowed",
                  rule="TEAM-ACT", details={"before": {"state": r.state}, "after": {"state": upd.get("state", r.state)}},
                  route=audit_log.route())
    return {"changed": True, "card": _card_out(frappe.db.get_value(DT, card, CARD_FIELDS, as_dict=True))}


@frappe.whitelist(methods=["POST"])
def run_now(manager: str | None = None):
    """«شغّلهم دلوقتي»: the owner runs the team (or one manager) now; once in 10 minutes."""
    _require_reader(himself=True)
    if not enabled():
        _refuse("TEAM_OFF", _("The management team is off; the owner switches it on in the settings."), frappe.ValidationError)
    s = settings()
    last = flt(s.get("team_last_run_now") or 0)
    if last and time.time() - last < RUN_NOW_EVERY_S:
        _refuse("TEAM_WAIT", _("The team ran a few minutes ago; try again in a few minutes."), frappe.ValidationError)
    if manager is not None and manager not in L.MANAGER_IDS:
        _refuse("BAD_PAYLOAD", _("Unknown manager."), frappe.ValidationError)
    mine = str(time.time())
    _set_server(team_last_run_now=mine)
    got = morning_round(force=True, managers=[manager] if manager else None)
    if not got:
        # busy (another worker holds the lock): this tap ran nothing, so it does not use his 10 minutes (Gemini R31 claim 2); a newer stamp of
        # another tap that did run stays
        if cstr(settings().get("team_last_run_now")) == mine:
            _set_server(team_last_run_now=s.get("team_last_run_now"))
        return {"summary": "busy"}
    return got
