"""TEAM-1 «فريقك» (owner 23 Dec 2026, the seven choices; design paris-erp/management-team-design.md), build step 1.

- A manager is a list of deterministic checks over the calculators that feed the program's own screens (team_checks); no model, no account,
  no write to any business document. The managers only read and suggest (choice 7 «يقترح بس»).
- PARIS Team Card / Card Event / Run: written here only (validate_written), the owner's alone to read (has_permission, query conditions, and
  the D-036 refusal at every route for Administrator once an owner is designated), never deleted.
- The master switch (PARIS Settings team_enabled) is OFF by default: off, no job does anything and the program behaves as today. Switching it
  on records team_started_on, so one-off facts from before are not raised.
- The morning round runs once a day at the owner's time (choice 3: 10:00, team_round_time), from a */15 job, under a lock; one failing
  check never hides the others (a savepoint each) and is shown as «ما قدرتش أراجع», never as «كله تمام».
- Nothing is sent in this step: no WhatsApp row, no push (they come with the trial copy online and the new number, choice 1)."""
import json

from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, flt, get_datetime, getdate, now_datetime

from paris_erp import clock
from paris_erp import team_checks as C
from paris_erp import team_logic as L

CARD, EVENT, RUN = "PARIS Team Card", "PARIS Team Card Event", "PARIS Team Run"
DTS = (CARD, EVENT, RUN)
PATH = "app/paris-team"
SETTINGS = "PARIS Settings"
DEFAULT_TIME, EARLIEST, LATEST = "10:00", "07:45", "22:00"


def _refuse(code, msg, exc=frappe.PermissionError):
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS team"))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _is_owner(user):
    from paris_erp.owner import is_owner, owner_account

    return bool(is_owner(user)) or (user == "Administrator" and not owner_account())


def _owner_only(user=None):
    user = user or frappe.session.user
    if not _is_owner(user):
        _refuse("OWNER_ONLY", _("«فريقك» is the owner's for now."))


# ---------------------------------------------------------------- the records: written here only, the owner's to read, never deleted
def validate_written(doc, method=None):
    if _skip():
        return
    if not frappe.flags.get("paris_team_writing"):
        _refuse("TEAM_LOCKED", _("The team's records are written by the team only."))


def on_trash_locked(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _refuse("TEAM_LOCKED", _("The team's records are never deleted."))


def team_permission(doc=None, ptype=None, user=None):
    user = user or frappe.session.user
    return _is_owner(user) and ptype in ("read", "select", "report", "print", "export")


def team_query(user=None):
    return "" if _is_owner(user or frappe.session.user) else "1=0"


class _writing:
    def __enter__(self):
        self.old = frappe.flags.get("paris_team_writing")
        frappe.flags.paris_team_writing = True

    def __exit__(self, *a):
        frappe.flags.paris_team_writing = self.old


def _insert(doc):
    d = frappe.get_doc(doc)
    d.flags.ignore_permissions = True
    with _writing():
        d.insert()
    return d


def _set(name, values):
    with _writing():
        frappe.db.set_value(CARD, name, values, update_modified=True)


def _event(card, event, old_state=None, new_state=None, old_amount=None, new_amount=None, note=None):
    _insert({"doctype": EVENT, "card": card, "event": event, "old_state": old_state, "new_state": new_state, "by_user": frappe.session.user,
             "on": now_datetime(), "old_amount": old_amount, "new_amount": new_amount, "note": cstr(note)[:300] or None})


# ---------------------------------------------------------------- settings
def _setting(field, default=None):
    row = frappe.db.sql("select `value` from `tabSingles` where `doctype` = %s and `field` = %s", (SETTINGS, field))
    v = row[0][0] if row else None
    return default if v in (None, "") else v


def enabled():
    return bool(cint(_setting("team_enabled", 0)))


def _parse_time(text):
    t = cstr(text).strip() or DEFAULT_TIME
    try:
        h, m = t.split(":")
        h, m = int(h), int(m)
    except ValueError:
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return f"{h:02d}:{m:02d}"


def validate_settings(doc, method=None):
    """The morning time: HH:MM from 07:45 (the morning summary and the supplier alerts run before it) to before 22:00. Switching the team on
    records when, so one-off facts from before it are never raised."""
    if _skip():
        return
    t = _parse_time(doc.get("team_round_time"))
    if t is None or not (EARLIEST <= t < LATEST):
        _refuse("BAD_PAYLOAD", _("The team's morning time is HH:MM, from 07:45 to before 22:00."), frappe.ValidationError)
    doc.team_round_time = t
    before = doc.get_doc_before_save()
    was_on = cint(before.get("team_enabled")) if before else cint(_setting("team_enabled", 0))
    old_start = before.get("team_started_on") if before else _setting("team_started_on")
    # review 1 #3: the switch-on time is the program's alone (moving it would silence one-off facts): set at switch-on, never by hand
    doc.team_started_on = now_datetime() if (cint(doc.get("team_enabled")) and not was_on) else old_start


def round_due(now, round_time, done_today):
    """The morning round is due once a day, from the owner's time until 22:00 (a round missed while the server was down runs on return)."""
    t = _parse_time(round_time) or DEFAULT_TIME
    hm = f"{now.hour:02d}:{now.minute:02d}"
    return (not done_today) and t <= hm < LATEST


# ---------------------------------------------------------------- the round
def _ctx():
    # review 1 #2: the documents' own clock (System Settings, as now_datetime writes submitted_on, period_start_date, posting_date)
    now = now_datetime()
    started = _setting("team_started_on")
    return {"as_of": now, "today": now.date(), "companies": frappe.get_all("Company", pluck="name"),
            "started_on": get_datetime(started) if started else None}


def _installed(check_id):
    need = C.NEEDS.get(check_id)
    if not need:
        return True
    if need.startswith("paris_erp."):
        try:
            __import__(need)
            return True
        except ImportError:
            return False
    return bool(frappe.db.exists("DocType", need))


def _done_today(kind, day):
    return bool(frappe.db.exists(RUN, {"round": kind, "day": day, "check_id": "_round"}))


def run_round(kind="morning", force=False):
    """One round of every built check. A named lock (two workers never run it together) and, for the morning round, a unique day row claimed
    first (review 1 #7: the snapshot is refreshed after the lock, and a second worker's claim fails on the unique key)."""
    got = frappe.db.sql("select get_lock('paris_team_round', 0)")[0][0]
    if not cint(got):
        return {"skipped": "locked"}
    try:
        frappe.db.commit()                      # a fresh snapshot: what another worker committed before the lock is seen
        ctx = _ctx()
        if not force and _done_today(kind, ctx["today"]):
            return {"skipped": "done"}
        key = f"{kind}|{ctx['today']}" if kind == "morning" else f"{kind}|{ctx['as_of']}|{frappe.generate_hash(length=8)}"
        try:
            claim = _insert({"doctype": RUN, "round": kind, "day": ctx["today"], "check_id": "_round", "manager": "", "started": ctx["as_of"],
                             "outcome": "incomplete", "complete": 0, "as_of": ctx["as_of"], "round_key": key})
        except frappe.UniqueValidationError:
            frappe.db.rollback()
            frappe.local.message_log = []
            return {"skipped": "done"}
        _wake_snoozed(ctx["as_of"])
        wday = _transfer_day()
        results = []
        for m in L.MANAGERS:
            for check_id in m["checks"]:
                if L.due(check_id, getdate(ctx["today"]).weekday(), kind, weekly_day=wday):      # a weekly check on the transfer screen's day
                    results.append(_run_check(kind, m["id"], check_id, ctx))
        open_n = _open_count(ctx["as_of"])
        state = L.team_state(results, open_n)
        ran = all(r["complete"] and r["outcome"] in ("ok", "cards") for r in results)
        with _writing():
            frappe.db.set_value(RUN, claim.name, {"ended": now_datetime(), "cards": open_n, "complete": int(ran),
                                                  "outcome": ("cards" if open_n else "ok") if ran else "incomplete"})
        frappe.db.commit()
        return {"state": state, "results": results, "open": open_n}
    finally:
        frappe.db.sql("select release_lock('paris_team_round')")


def _visible(as_of, fields):
    """Open cards, a snoozed one only once its day has come (review 1 #5: a snooze hides the card from the screen and the count until then)."""
    rows = frappe.get_all(CARD, filters={"state": ["in", [x for x in L.OPEN_STATES if x != "snoozed"]]}, fields=fields, limit_page_length=0)
    return rows + frappe.get_all(CARD, filters={"state": "snoozed", "snooze_until": ["<=", as_of]}, fields=fields, limit_page_length=0)


def _open_count(as_of):
    return len(_visible(as_of, ["name"]))


def _transfer_day():
    """The weekday the transfer screen runs its analysis (its own settings, default Saturday); ST3 follows it (review 1 #6)."""
    try:
        from paris_erp import transfer_suggest as TS

        return int(TS.settings().get("trs_run_weekday", L.SATURDAY))
    except Exception:  # noqa: BLE001  (a damaged setting: the default day)
        frappe.clear_messages()
        return L.SATURDAY


def _wake_snoozed(as_of):
    for r in frappe.get_all(CARD, filters={"state": "snoozed", "snooze_until": ["<=", as_of]}, pluck="name", limit_page_length=0):
        _set(r, {"state": "seen", "snooze_until": None})
        _event(r, "snooze_ended", "snoozed", "seen")


def _run_check(kind, manager, check_id, ctx):
    started = now_datetime()
    out = {"check_id": check_id, "manager": manager, "outcome": "not_installed", "complete": False, "cards": 0}
    if _installed(check_id):
        frappe.db.savepoint("paris_team_check")
        try:
            res = C.CHECKS[check_id](ctx)
            keys = set()
            for c in res["cards"]:
                keys.add(_upsert(c, ctx["as_of"]))
            _close_gone(check_id, res, keys, ctx["as_of"])
            out.update(outcome=res["outcome"], complete=bool(res["complete"]), cards=len(res["cards"]))
        except frappe.QueryDeadlockError:
            raise                               # InnoDB rolled the whole round back: end it, the job runner retries it
        except Exception as exc:  # noqa: BLE001  (one failing check never hides the others; no figure in the run row)
            try:
                frappe.db.rollback(save_point="paris_team_check")
            except Exception:  # noqa: BLE001  (a deadlock already rolled the whole transaction back: nothing to undo)
                pass
            frappe.local.message_log = []
            out.update(outcome="failed", complete=False, error=type(exc).__name__)
    _insert({"doctype": RUN, "round": kind, "day": ctx["today"], "manager": manager, "check_id": check_id, "started": started, "ended": now_datetime(),
             "outcome": out["outcome"], "cards": out["cards"], "complete": int(out["complete"]), "as_of": ctx["as_of"],
             "error_class": out.get("error")})
    return out


def _upsert(c, as_of):
    """One problem, one card: the same facts update the open card (figures, last seen, count); a severity rise ends a snooze or a mute."""
    key = L.card_key(c["check_id"], c["company"], c["branch"], c["subject"], c["period"])
    row = frappe.db.sql(f"select `name`, `state`, `severity`, `amount`, `quantity` from `tab{CARD}` where `open_key` = %s for update",
                        (L.open_key(c["kind"], key, closed=False),), as_dict=True)
    figures = {"severity": c["severity"], "amount": flt(c["amount"]), "quantity": flt(c["quantity"]), "headline": c["headline"][:500],
               "steps": json.dumps(c["steps"], ensure_ascii=False), "evidence": json.dumps(c["evidence"], ensure_ascii=False)[:5000],
               "route": c["route"], "people": json.dumps(c["people"], ensure_ascii=False), "last_seen": as_of, "as_of": as_of, "complete": 1}
    if row:
        r = row[0]
        if r.state == "closed":
            return key                          # a one-off fact once closed never comes back
        rise = L.SEVERITIES.index(c["severity"]) > L.SEVERITIES.index(r.severity or "Low")
        vals = dict(figures, occurrences=cint(frappe.db.get_value(CARD, r.name, "occurrences")) + 1)
        if rise and r.state in ("snoozed", "dismissed", "wrong"):
            vals.update(state="seen", snooze_until=None)
            _event(r.name, "severity_up", r.state, "seen", flt(r.amount), c["amount"])
        _set(r.name, vals)
        return key
    d = _insert(dict(figures, doctype=CARD, check_id=c["check_id"], manager=c["manager"], company=c["company"], branch=c["branch"], kind=c["kind"],
                     card_key=key, open_key=L.open_key(c["kind"], key, closed=False), source_action=c.get("source_action"),
                     always_show=int(c.get("always_show") or 0), state="new", first_seen=as_of, occurrences=1))
    _event(d.name, "opened", None, "new", None, c["amount"])
    return key


def stocktake_closes(card):
    """ST1 closes only when the stocktake is decided AND the owner has seen the card (his rule: every difference reaches him)."""
    ev = json.loads(card.get("evidence") or "[]")
    name = ev[0]["name"] if ev else None
    decided = bool(name and frappe.db.get_value("PARIS Stocktake", name, "decided_on"))
    return decided and bool(card.get("owner_seen_on"))


def _close(name, reason, by="فريقك"):
    row = frappe.db.get_value(CARD, name, ["state", "kind", "amount"], as_dict=True)
    _set(name, {"state": "closed", "closed_on": now_datetime(), "closed_by": by, "close_reason": reason})
    if row.kind == "S":
        # a standing problem frees its key so it may open again; NULL (not an empty string) so many closed cards never collide on the unique index
        frappe.db.sql(f"update `tab{CARD}` set `open_key` = NULL where `name` = %s", (name,))
    _event(name, "closed", row.state, "closed", flt(row.amount), None, reason)


def _close_gone(check_id, res, keys, as_of):
    """A standing problem closes as solved only when its check ran ok AND complete and the fact is gone ('failed' or 'incomplete' never close
    anything); a stocktake card closes when decided and seen; a snooze that ended shows the card again."""
    outcome = res.get("outcome")
    clean = outcome in ("ok", "cards") and res.get("complete")
    for r in frappe.get_all(CARD, filters={"check_id": check_id, "state": ["!=", "closed"]},
                            fields=["name", "kind", "card_key", "state", "evidence", "owner_seen_on", "snooze_until", "muted_on"], limit_page_length=0):
        if check_id == "ST1":
            if stocktake_closes(r):
                _close(r.name, "الجرد اتقرر، وإنت شفته")
            continue
        if r.kind == "S" and clean and r.card_key in (res.get("ended") or ()) and r.card_key not in keys:
            _close(r.name, "خلص الشهر: الكارت كان عن الشهر اللي فات")      # review 7 #2: a month's figure ends with its month
            continue
        if r.kind == "S" and clean and (outcome == "ok" or r.card_key not in keys):
            _close(r.name, "اتحل: الحساب طلع سليم")
            continue
        # a one-off fact leaves the open list 14 days after he saw it (kept in the history); a muted standing problem frees its key after 30
        if r.kind == "O" and r.owner_seen_on and get_datetime(r.owner_seen_on) <= add_to_date(as_of, days=-14):
            _close(r.name, "اتشاف من 14 يوم")
        elif r.kind == "S" and r.state in ("dismissed", "wrong") and r.muted_on and get_datetime(r.muted_on) <= add_to_date(as_of, days=-30):
            _close(r.name, "خلص كتم التنبيه (30 يوم)")


def scheduled():
    """*/15: off unless the owner switched the team on; then the morning round once a day from his time."""
    if not enabled():
        return
    # the owner's time is read on the PARIS clock (his wall clock); the round itself runs in the long queue (heavy checks, time budget)
    now = clock.now()
    if round_due(now, _setting("team_round_time", DEFAULT_TIME), _done_today("morning", getdate(now_datetime()))):
        frappe.enqueue("paris_erp.team.run_round", queue="long", timeout=1800, kind="morning", job_id="paris_team_morning", deduplicate=True)


# ---------------------------------------------------------------- the owner's screen and actions
EVIDENCE_DOCTYPES = ("Stock Entry", "PARIS Damaged Lot", "PARIS Cash Handover", "PARIS Deposit", "POS Closing Entry", "PARIS Cheque", "PARIS Obligation", "Purchase Order", "PARIS Anomaly", "PARIS Transfer Suggestion", "Sales Invoice", "PARIS Stocktake", "PARIS Sync Issue", "POS Opening Entry", "Item", "PARIS Cash Move", "PARIS Return Approval")


def _evidence_links(raw):
    """The card's documents as links of this site only (/app/<doctype>/<name>) for the doctypes a check names; nothing else is followed."""
    try:
        rows = json.loads(raw or "[]")
    except ValueError:
        return []
    out = []
    for e in rows if isinstance(rows, list) else []:
        dt, name = (e or {}).get("doctype"), cstr((e or {}).get("name"))
        if dt in EVIDENCE_DOCTYPES and name and "/" not in name and "\\" not in name:
            out.append({"label": L.safe_name(name, 40), "url": "/app/" + frappe.scrub(dt).replace("_", "-") + "/" + quote(name, safe="")})
    return out[:10]


def _card_out(r):
    return {"evidence": _evidence_links(r.get("evidence")), "name": r.name, "check_id": r.check_id, "manager": r.manager, "branch": r.branch, "severity": r.severity, "amount": r.amount,
            "quantity": r.quantity, "headline": r.headline, "steps": json.loads(r.steps or "[]"), "route": r.route, "state": r.state,
            "first_seen": str(r.first_seen or ""), "last_seen": str(r.last_seen or ""), "occurrences": r.occurrences,
            "always_show": bool(r.always_show), "learning": r.manager in L.LEARNING_MANAGERS, "can": [a for a, s in CARD_ACTIONS.items() if L.can_change(r.state, s, r.check_id)]}


CARD_FIELDS = ["name", "check_id", "manager", "branch", "severity", "amount", "quantity", "headline", "steps", "route", "state", "first_seen",
               "last_seen", "occurrences", "always_show", "closed_on", "close_reason", "evidence"]


@frappe.whitelist(methods=["GET"])
def overview():
    """«فريقك»: the managers with their last check, the open cards ranked, what was closed lately. Reading changes nothing."""
    _owner_only()
    runs = {}
    for r in frappe.get_all(RUN, filters={"check_id": ["!=", "_round"]}, fields=["manager", "check_id", "outcome", "complete", "ended"],
                            order_by="creation desc", limit_page_length=200):
        runs.setdefault(r.check_id, r)
    managers = []
    now = now_datetime()
    open_rows = _visible(now, CARD_FIELDS)
    snoozed = frappe.db.count(CARD, {"state": "snoozed", "snooze_until": [">", now]})
    for m in L.MANAGERS:
        mine = [runs[c] for c in m["checks"] if c in runs]
        if m.get("learning"):
            status = "learning"                  # choice 6: «تحت التدريب» whatever its checks found; its cards are shown, never counted
        elif not m["checks"]:
            status = "waiting" if m.get("waiting") else "not_built"
        elif len(mine) < len(m["checks"]):
            status = "not_run"
        elif any(x.outcome in ("failed", "not_installed") for x in mine):
            status = "failed"
        elif any(not x.complete for x in mine):
            status = "incomplete"
        else:
            status = "cards" if any(c.manager == m["id"] for c in open_rows) else "ok"
        managers.append({"id": m["id"], "name_ar": m["name_ar"], "status": status, "last": str(max((x.ended for x in mine), default="") or ""),
                         "open": sum(1 for c in open_rows if c.manager == m["id"]), "waiting": m.get("waiting")})
    cards = [_card_out(r) for r in L.rank([frappe._dict(r) for r in open_rows], len(open_rows) or 1, per_manager=None)]
    waiting = [c for c in cards if c["manager"] not in L.LEARNING_MANAGERS]
    closed = frappe.get_all(CARD, filters={"state": "closed"}, fields=CARD_FIELDS, order_by="closed_on desc", limit_page_length=20)
    last_round = frappe.get_all(RUN, filters={"check_id": "_round"}, fields=["day", "ended", "outcome"], order_by="creation desc", limit_page_length=1)
    return {"as_of": str(now)[:19], "enabled": enabled(), "round_time": _parse_time(_setting("team_round_time", DEFAULT_TIME)), "managers": managers, "cards": cards,
            "needs_you": len(waiting), "snoozed": snoozed, "urgent": sum(1 for c in waiting if c["severity"] in ("High", "Critical")),
            "closed": [dict(name=c.name, headline=c.headline, closed_on=str(c.closed_on or ""), close_reason=c.close_reason) for c in closed],
            "last_round": dict(last_round[0]) if last_round else None, "state_ar": L.STATE_AR, "outcome_ar": L.OUTCOME_AR}


@frappe.whitelist(methods=["GET"])
def morning_preview():
    """The owner's preview of the morning message (design 2.9, level a), as it would read now. No sending line is linked, so nothing is queued
    («no line, no row»): no message and no row is written and nothing is sent (an F20 source that fails may leave its own error log row).
    F20's dead-stock and stocktake value lines are left out (cost)."""
    _owner_only()
    ov = overview()                             # the cards he sees on the screen (_visible): snoozed ones left out
    cards = [c for c in ov["cards"] if c["manager"] not in L.LEARNING_MANAGERS]
    not_checked = [m["name_ar"] for m in ov["managers"] if m["id"] not in L.LEARNING_MANAGERS and m["status"] in ("failed", "incomplete", "not_run")]
    lr = ov["last_round"] or {}
    if cstr(lr.get("day")) != cstr(getdate(_ctx()["today"])):
        not_checked.append("مراجعة النهارده لسه ما خلصتش")      # review 10 #11: «كله تمام» only after today's round
    names = list(frappe.get_all("Supplier", pluck="supplier_name", limit_page_length=5000))
    f20 = ""
    try:
        from paris_erp import morning_summary as MS

        names += list(MS._people_names() or [])
        cfg = dict(MS.settings())
        cfg["picks"] = [p for p in cfg.get("picks") or [] if p not in ("dead_stock", "stocktake")]
        f20 = MS.build(None, cfg)["text"]
    except ImportError:
        pass
    except frappe.ValidationError:
        frappe.clear_messages()                 # review 10 #1: damaged F20 settings: F20 could not be checked
        not_checked.append("ملخص الصبح")
    except ValueError:
        # review 10 #2: F20's own personal check refused its text: the design's fallback, the notice-only text
        return {"text": L.NOTICE_TEXT, "push": L.PUSH_TEXTS["cards" if cards else "could_not_check"], "shown": 0, "rest": len(cards),
                "fallback": True, "why": "f20", "queued": False, "as_of": ov["as_of"]}
    msg = L.morning_message(f20, cards, not_checked, names=names)
    return dict(msg, queued=False, as_of=ov["as_of"])


def owner_home_card():
    """The badge on /paris-home: how many cards wait for him and how many are urgent (a count, no figure), and whether the team is on."""
    _owner_only()
    cards = [c for c in _visible(now_datetime(), ["severity", "manager"]) if c.manager not in L.LEARNING_MANAGERS]
    return {"n": len(cards), "urgent": sum(1 for c in cards if c.severity in ("High", "Critical")), "on": int(enabled())}


CARD_ACTIONS = {"seen": "seen", "mine": "mine", "snooze": "snoozed", "dismiss": "dismissed", "wrong": "wrong", "close": "closed"}


@frappe.whitelist(methods=["POST"])
def act(card: str, action: str, expected_state: str, reason: str | None = None, days=None):
    """The owner's answer on a card. The card is locked and its state compared with the one he saw (two taps or two devices: the second
    gets the card as it is now). A dismissal, a «غلط» and a close by hand carry a reason; a snooze is 1, 3 or 7 days."""
    from paris_erp import audit_log

    _owner_only()
    if action not in CARD_ACTIONS:
        _refuse("BAD_PAYLOAD", _("Unknown action."), frappe.ValidationError)
    row = frappe.db.sql(f"select `name`, `state`, `check_id`, `kind`, `card_key`, `evidence`, `owner_seen_on` from `tab{CARD}` where `name` = %s for update",
                        (card,), as_dict=True)
    if not row:
        _refuse("NOT_FOUND", _("No such card."), frappe.ValidationError)
    r = row[0]
    if r.state != expected_state:
        return {"changed": False, "card": _card_out(frappe.get_all(CARD, filters={"name": card}, fields=CARD_FIELDS)[0])}
    new = CARD_ACTIONS[action]
    if new == r.state == "seen":
        return {"changed": False, "card": _card_out(frappe.get_all(CARD, filters={"name": card}, fields=CARD_FIELDS)[0])}
    if not L.can_change(r.state, new, r.check_id):
        _refuse("TEAM_STATE", _("This card cannot be changed that way."), frappe.ValidationError)
    why = cstr(reason).strip()
    if new in ("dismissed", "wrong", "closed") and len(why) < 5:
        _refuse("REASON_REQUIRED", _("Write why (a few words)."), frappe.ValidationError)
    vals = {"state": new}
    if new in ("seen", "mine") or not r.owner_seen_on:
        vals["owner_seen_on"] = r.owner_seen_on or now_datetime()
    if new == "snoozed":
        d = cint(days)
        if d not in (1, 3, 7):
            _refuse("BAD_PAYLOAD", _("A snooze is 1, 3 or 7 days."), frappe.ValidationError)
        vals["snooze_until"] = add_to_date(now_datetime(), days=d)
    if new == "closed":
        vals.update(closed_on=now_datetime(), closed_by=frappe.session.user, close_reason=why)
    if new in ("dismissed", "wrong"):
        vals.update({"close_reason": why, "muted_on": now_datetime()})
    _set(card, vals)
    if new == "closed" and r.kind == "S":
        frappe.db.sql(f"update `tab{CARD}` set `open_key` = NULL where `name` = %s", (card,))      # as _close: NULL, never ""
    _event(card, action, r.state, new, note=why or None)          # history: PARIS Team Card Event (append only)
    audit_log.log("team_card_" + action, CARD, card, reason=why or None, details={"check": r.check_id, "from": r.state, "to": new})
    if r.check_id == "ST1" and stocktake_closes(frappe.db.get_value(CARD, card, ["evidence", "owner_seen_on"], as_dict=True)):
        _close(card, "الجرد اتقرر، وإنت شفته")
    return {"changed": True, "card": _card_out(frappe.get_all(CARD, filters={"name": card}, fields=CARD_FIELDS)[0])}


@frappe.whitelist(methods=["POST"])
def run_now():
    """The owner runs a round now (once in 10 minutes), also while the switch is off: the cards wait on his screen, nothing is sent."""
    _owner_only()
    last = frappe.get_all(RUN, filters={"round": "now", "check_id": "_round"}, fields=["started"], order_by="creation desc", limit_page_length=1)
    if last and get_datetime(last[0].started) > add_to_date(now_datetime(), minutes=-10):
        _refuse("TOO_SOON", _("The team ran a few minutes ago; try again in ten minutes."), frappe.ValidationError)
    out = run_round("now", force=True)
    return {"state": out.get("state"), "open": out.get("open"), "skipped": out.get("skipped"),
            "results": [{k: x[k] for k in ("check_id", "manager", "outcome", "complete", "cards")} for x in out.get("results", [])]}


# ---------------------------------------------------------------- D-036 at every route (Frappe skips has_permission hooks for Administrator)
def refuse_request(user, path, fd):
    from paris_erp import blind

    if not user or user == "Guest" or not blind.owner_only_figures(user):
        return None
    fd = fd or {}
    path = cstr(path)
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in DTS:
        named.add(fd.get("parent"))
    try:
        method = cstr(blind.method_of(path, fd))
    except Exception:  # noqa: BLE001
        method = ""
    if named & set(DTS) or method.startswith("paris_erp.team.") or path.strip("/") in (PATH, "desk/paris-team"):
        frappe.local.message_log = []
        _refuse("COMPANY_FIGURES", _("«فريقك» is the owner's (D-036)."))
    return None


def before_request():
    request_obj = getattr(frappe.local, "request", None)
    if request_obj is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request_obj, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/printview", "/app/", "/desk/")) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()

