"""D-066 (Michael, 4 Dec 2026; OD-A2-6 / review D RD-6): the emergency bench switches, redesigned.

The three switches that lower a PARIS protection - the access guard mode to audit (access_control.set_mode), the step-up off (stepup.set_stepup_required 0) and the device
binding off (stepup.set_binding_required 0) - no longer act when the shell operator runs them. The bench creates a REQUEST (status Waiting). It takes effect only when
  - the designated owner approves it with his own passkey (paris_erp.emergency.approve: his own cookie session, a passkey assertion with user verification for THAT request), or
  - the designated emergency approver (PARIS Emergency Approver, Beshoy) approves it with HIS OWN passkey (registered through his own first-device window and enrolment code).
Nobody else, and no single person alone (the bench operator cannot approve; the approver cannot request). Once approved it is Active for at most four hours, then the protection
restores itself (at every request and from the scheduler); a request that nobody approves expires (four hours). Raising a protection (mode enforce, step-up on, binding on) acts
at once from the bench and ends an active lowering of the same switch.
Alerts: on the request, the approval, the restore and the expiry the owner AND the approver get a desk notification, a queued message (PARIS WhatsApp Message, sent when the
off-box channel exists, D-002) and an owner-sensitivity row (event emergency_*; the daily digest lists these first). Every row is part of the sealed, append-only audit chain.
Bootstrap (D-033): while NO owner has EVER been designated on this site (the sealed history: a designation row in the PARIS Audit Log, not the current field) a bench switch
acts at once, logged as an emergency request approved by "bootstrap". Once any designation exists in the history the bootstrap path is closed for good, even if the owner field is
later emptied.
Out-of-band changes (review D RD-6 / RD_E6): the device binding is ON by code (D-065); the site config key paris_device_binding_required is not read for the effect any more and
must be ABSENT. Its presence, and an access guard mode or step-up setting that differs from the value the last legitimate change left (the expected values, kept with every
change), is detected at every request, in the bench, and by the sealer job: one config_drift row (rule AC-CONFIG-DRIFT) and the alerts, once per observed value.
Honest limit (D-066): a person with full server or database access can bypass software controls; this makes it harder and visible."""
import json
import secrets
import time

import frappe
from frappe import _
from frappe.utils import cint, cstr, now_datetime

from paris_erp import audit_log, clock
from paris_erp.owner import owner_account, same_user

DOCTYPE = "PARIS Emergency Request"
APPROVER = "PARIS Emergency Approver"
SWITCHES = {"mode_audit": "the access guard mode to audit", "stepup_off": "the owner step-up off", "binding_off": "the owner device binding off"}
RULES = {"mode_audit": ("AC-MODE", "access mode"), "stepup_off": ("AC-STEPUP", "step-up setting"), "binding_off": ("AC-FIRST-DEVICE", "device binding")}     # the rows keep the rule they had
MAX_SECONDS = 4 * 3600
MIN_SECONDS = 60
WAIT_SECONDS = 4 * 3600
DEADLINE_KEY = "paris_emergency_deadline"
EXPECTED_KEY = "paris_expected_switches"
DRIFT_KEY = "paris_drift_seen"
BINDING_CONF = "paris_device_binding_required"


# ---------------------------------------------------------------------------------------------------------------- helpers
def _bench_only(name):
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError(f"{name} is for the bench console only")


def _os_user():
    from paris_erp.stepup import _os_user as osu

    return osu()


def ever_designated():
    """True once ANY owner designation exists in the sealed history (or one is designated now). The D-033 bootstrap path is closed for good after that."""
    if owner_account():
        return True
    return bool(frappe.db.sql("""select name from `tabPARIS Audit Log` where event = 'owner_designated'
                                 or (event = 'limit_change' and details like %s and reference_doctype = 'PARIS Settings') limit 1""", ('%"owner_account"%',)))


def approver_user():
    """The designated emergency approver who was designated by the CURRENT owner (a designation by an earlier owner does not carry over)."""
    owner = owner_account()
    if not owner or owner == "UNRESOLVED":
        return None
    for r in frappe.get_all(APPROVER, fields=["user", "designated_by"], ignore_permissions=True, limit_page_length=5):
        if same_user(r.designated_by, owner):
            return r.user
    return None


def is_approver(user=None):
    a = approver_user()
    return bool(a) and same_user(user or frappe.session.user, a)


def _row(event, name, reason, details=None, outcome="allowed"):
    audit_log.log(event, DOCTYPE, name or "(none)", reason=reason, branch="(access control)", sensitivity="owner", outcome=outcome, rule="AC-EMERGENCY",
                  route="bench" if not getattr(frappe.local, "request", None) else audit_log.route(),
                  details=dict({"control": "emergency switch", "os_user": _os_user() if not getattr(frappe.local, "request", None) else None}, **(details or {})))


def _alert(subject, name=None):
    """Desk notification + queued message to the owner and to the approver (each once)."""
    people = [u for u in (owner_account(), approver_user()) if u and u != "UNRESOLVED"]
    sent = []
    for u in dict.fromkeys(people):
        try:
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": u, "type": "Alert", "document_type": DOCTYPE if name else None, "document_name": name,
                                "subject": frappe.utils.escape_html(subject)[:140], "email_content": frappe.utils.escape_html(subject)})
            n.flags.ignore_permissions = True
            n.insert()
            sent.append(u)
        except Exception as exc:  # noqa: BLE001
            frappe.log_error(title="paris_erp emergency alert", message=cstr(exc)[:300])
        try:
            phone = cstr(frappe.db.get_value("User", u, "mobile_no") or frappe.db.get_value("User", u, "phone") or "") or "(no phone on file)"
            m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": u, "message": subject[:1000]})
            m.flags.ignore_permissions = True
            m.flags.ignore_mandatory = True
            m.flags.ignore_links = True
            m.insert()
        except Exception as exc:  # noqa: BLE001  (the off-box channel does not exist yet, D-002: the queued row is what it will send)
            frappe.log_error(title="paris_erp emergency message", message=cstr(exc)[:300])
    return sent


def _open_deadlines():
    """(name, status, deadline in epoch seconds) of every open request: Active -> active_until, Waiting -> expires_at (review E RE-1: real time, never the site's zone)."""
    out = []
    for r in frappe.db.sql("select name, status, active_until, active_until_ts, expires_at, expires_at_ts from `tabPARIS Emergency Request` "
                           "where status in ('Active', 'Waiting')", as_dict=True):
        out.append((r.name, r.status, clock.row_ts(r, "active_until" if r.status == "Active" else "expires_at")))
    return out


def _set_deadline():
    ts = [t for _n, _s, t in _open_deadlines() if t is not None]
    frappe.cache.set_value(DEADLINE_KEY, repr(min(ts)) if ts else "none")      # epoch seconds (UTC): a change of the site's time zone cannot move it


def active(switch):
    """The Active request of this switch that is still within its time, or None. (Effect of binding_off is computed from this; the mode and step-up are written.)"""
    rows = frappe.db.sql("select name, active_until, active_until_ts from `tabPARIS Emergency Request` where status='Active' and switch=%s", (switch,), as_dict=True)
    live = [(clock.row_ts(r, "active_until") or 0, r.name) for r in rows]
    live = [x for x in live if x[0] > clock.ts()]
    return max(live)[1] if live else None


# ---------------------------------------------------------------------------------------------------------------- the effect of each switch
def _apply(switch, lower):
    from paris_erp import settings_read

    if switch == "mode_audit":
        frappe.db.set_single_value("PARIS Settings", "access_guard_mode", "audit" if lower else "enforce")
    elif switch == "stepup_off":
        frappe.db.set_single_value("PARIS Settings", "stepup_required", 0 if lower else 1)
    # binding_off: no stored value; stepup.binding_required() is False only while an approved request is active
    expect_current()
    return {"mode": settings_read.mode(), "stepup_required": settings_read.stepup_required()}


def lowered_state(switch):
    from paris_erp import settings_read
    from paris_erp import stepup

    if switch == "mode_audit":
        return settings_read.mode() == "audit"
    if switch == "stepup_off":
        return not settings_read.stepup_required()
    return not stepup.binding_required()


# ---------------------------------------------------------------------------------------------------------------- bench: a switch is a request
def switch(name, lower, reason=None, duration_seconds=None, wait_seconds=None, row_event="access_mode_change", before=None, after=None):
    """Called by the three bench commands. Raising acts at once (and ends an active lowering of the switch). Lowering creates a request, acts at once only in the bootstrap
    (no owner ever designated), and answers 'already active' while an approved request of the same switch is active."""
    _bench_only(f"emergency switch {name}")
    if name not in SWITCHES:
        raise ValueError(f"unknown switch {name}")
    osu = _os_user()
    rule, control = RULES[name]
    common = {"control": control, "emergency": True, "switch": name, "os_user": osu, "before": before or {}, "after": after or {}}
    if not lower:
        ended = []
        for r in frappe.get_all(DOCTYPE, filters={"switch": name, "status": "Active"}, pluck="name", ignore_permissions=True):
            _close(r, "Restored", f"bench ({osu}): protection raised")
            ended.append(r)
        for r in frappe.get_all(DOCTYPE, filters={"switch": name, "status": "Waiting"}, pluck="name", ignore_permissions=True):
            _close(r, "Cancelled", f"bench ({osu}): protection raised before an approval")
        state = _apply(name, False)
        audit_log.log(row_event, "PARIS Settings", "PARIS Settings", reason=reason or f"{SWITCHES[name]}: protection restored from the bench", branch="(access control)",
                      details=dict(common, raised=True, ended=ended, state=state), sensitivity="owner", outcome="allowed", rule=rule, route="bench")
        _set_deadline()
        frappe.db.commit()  # nosemgrep: a bench command commits its own work
        return {"switch": name, "status": "raised", "ended": ended, "os_user": osu}
    if len(cstr(reason).strip()) < 10:
        frappe.throw(_("[EMERGENCY] Give the reason (at least 10 characters)."), frappe.ValidationError)
    secs = max(MIN_SECONDS, min(MAX_SECONDS, cint(duration_seconds) or MAX_SECONDS))
    wait = max(MIN_SECONDS, min(WAIT_SECONDS, cint(wait_seconds) or WAIT_SECONDS))
    already = active(name)
    if already:
        audit_log.log(row_event, "PARIS Settings", "PARIS Settings", reason=f"{SWITCHES[name]}: already lowered under the approved request {already}", branch="(access control)",
                      details=dict(common, request=already, lowered=True, already_active=True), sensitivity="owner", outcome="allowed", rule=rule, route="bench")
        frappe.db.commit()  # nosemgrep: a bench command commits its own work
        return {"switch": name, "status": "Active", "request": already, "os_user": osu}
    now, exp = now_datetime(), clock.ts() + wait
    doc = frappe.get_doc({"doctype": DOCTYPE, "switch": name, "status": "Waiting", "reason": cstr(reason).strip()[:500], "os_user": osu, "requested_at": now,
                          "expires_at": clock.from_ts(exp), "expires_at_ts": exp, "duration_seconds": secs})
    doc.flags.paris_emergency_write = True
    doc.flags.ignore_permissions = True
    doc.insert()
    bootstrap = not ever_designated()
    audit_log.log(row_event, "PARIS Settings", "PARIS Settings", reason=cstr(reason).strip()[:500] or f"{SWITCHES[name]} requested from the bench", branch="(access control)",
                  details=dict(common, request=doc.name, lowered=True, requested=True, bootstrap=bootstrap, duration_seconds=secs), sensitivity="owner", outcome="allowed",
                  rule=rule, route="bench")
    _row("emergency_requested", doc.name, f"emergency request {doc.name}: {SWITCHES[name]} for {secs} s, by {osu}: {cstr(reason).strip()[:300]}",
         {"switch": name, "duration_seconds": secs, "expires_at": str(doc.expires_at), "bootstrap": bootstrap, "before": {"status": None}, "after": {"status": "Waiting"}})
    if bootstrap:
        _activate(doc.name, "bootstrap (no owner was ever designated on this site, D-033)", None)
    else:
        _alert(f"PARIS EMERGENCY REQUEST {doc.name}: {SWITCHES[name]} for {secs // 60} min, asked on the server by {osu}. It acts only if you approve it with your passkey; "
               "if you did not expect it, do nothing (it expires) and call the person in charge.", doc.name)
    _set_deadline()
    frappe.db.commit()  # nosemgrep: a bench command commits its own work
    st = frappe.db.get_value(DOCTYPE, doc.name, ["status", "active_until"], as_dict=True)
    return {"switch": name, "request": doc.name, "status": st.status, "active_until": str(st.active_until or ""), "bootstrap": bootstrap, "os_user": osu,
            "approve": "the owner or the emergency approver approves it with his passkey (desk, paris_erp.emergency.approve)"}


def _activate(name, by, kid):
    doc = frappe.get_doc(DOCTYPE, name)
    until_ts = clock.ts() + min(MAX_SECONDS, cint(doc.duration_seconds) or MAX_SECONDS)
    until = clock.from_ts(until_ts)              # shown in PARIS time; the code compares until_ts (real time, review E RE-1)
    frappe.db.sql("update `tabPARIS Emergency Request` set status='Active', approved_by=%s, approved_kid=%s, approved_at=%s, active_until=%s, active_until_ts=%s "
                  "where name=%s and status='Waiting'", (by, kid, now_datetime(), until, until_ts, name))
    state = _apply(doc.switch, True)
    _row("emergency_approved", name, f"emergency request {name} approved by {by}: {SWITCHES[doc.switch]} until {until}",
         {"switch": doc.switch, "approved_by": by, "kid": kid, "active_until": str(until), "state": state, "before": {"status": "Waiting"}, "after": {"status": "Active"}})
    _alert(f"PARIS EMERGENCY {name} IS ACTIVE: {SWITCHES[doc.switch]} until {until} (approved by {by}). It restores itself at that time.", name)
    _set_deadline()


def desk_seconds():
    """D-073: four hours. A CI site (paris_ci_site) may ask for less with paris_desk_lowering_seconds (at least MIN_SECONDS), so the restore is measured in a test."""
    conf = frappe.conf or {}
    asked = cint(conf.get("paris_desk_lowering_seconds"))
    if asked and cint(conf.get("paris_ci_site")):
        return max(MIN_SECONDS, min(MAX_SECONDS, asked))
    return MAX_SECONDS


def desk_lowering(reason):
    """D-073 (Michael, review E RE-2 option B): the owner's own desk lowering of the guard mode (limits.validate_settings: the owner himself, a written reason, a
    lower_mode ticket, his passkey while binding is on) is an Active D-066 emergency request at once: four hours at most (real time), alerts to the owner and the
    approver, sealed emergency_* rows (top of the digest), drift detection as for any switch; tick() restores it when its time runs out."""
    from paris_erp import stepup

    secs = desk_seconds()
    now, until_ts = now_datetime(), clock.ts() + secs
    by = f"owner ({frappe.session.user}) from the desk"
    doc = frappe.get_doc({"doctype": DOCTYPE, "switch": "mode_audit", "status": "Active", "reason": cstr(reason).strip()[:500] or "the owner lowered the mode from the desk",
                          "os_user": "(desk)", "requested_at": now, "expires_at": clock.from_ts(clock.ts()), "expires_at_ts": clock.ts(), "duration_seconds": secs,
                          "approved_by": by, "approved_kid": stepup.proof_kid(), "approved_at": now, "active_until": clock.from_ts(until_ts), "active_until_ts": until_ts})
    doc.flags.paris_emergency_write = True
    doc.flags.ignore_permissions = True
    doc.insert()
    _row("emergency_requested", doc.name, f"emergency request {doc.name}: {SWITCHES['mode_audit']} from the desk by the owner for {secs} s",
         {"switch": "mode_audit", "duration_seconds": secs, "desk": True, "before": {"status": None}, "after": {"status": "Active"}})
    _row("emergency_approved", doc.name, f"emergency request {doc.name} active at once (the owner, desk): until {doc.active_until}",
         {"switch": "mode_audit", "approved_by": by, "kid": doc.approved_kid, "active_until": str(doc.active_until), "desk": True, "before": {"status": "Waiting"}, "after": {"status": "Active"}})
    _alert(f"PARIS EMERGENCY {doc.name} IS ACTIVE: {SWITCHES['mode_audit']} lowered from the desk by the owner until {doc.active_until}. It restores itself at that time.", doc.name)
    _set_deadline()
    return doc.name


def desk_raised():
    """D-073: the owner put the mode back to enforce from the desk: an Active mode_audit request ends now (Restored, row, alerts)."""
    ended = []
    for r in frappe.get_all(DOCTYPE, filters={"switch": "mode_audit", "status": "Active"}, pluck="name", ignore_permissions=True):
        _close(r, "Restored", f"owner ({frappe.session.user}) raised the mode from the desk")
        ended.append(r)
    if ended:
        _set_deadline()
    return ended


def _close(name, status, by):
    doc = frappe.get_doc(DOCTYPE, name)
    was = doc.status
    frappe.db.sql("update `tabPARIS Emergency Request` set status=%s, closed_at=%s, closed_by=%s where name=%s and status=%s", (status, now_datetime(), by, name, was))
    state = _apply(doc.switch, False) if was == "Active" else None
    _row(f"emergency_{status.lower()}", name, f"emergency request {name} {status.lower()} ({by}): {SWITCHES[doc.switch]}",
         {"switch": doc.switch, "by": by, "state": state, "before": {"status": was}, "after": {"status": status}})
    _alert(f"PARIS emergency {name} {status.lower()}: {SWITCHES[doc.switch]} ({by}).", name)


def has_permission(doc=None, ptype=None, user=None, **kwargs):
    """The gate of every web method here (and the doctype's has_permission hook): the designated owner or the designated emergency approver - nobody else, Administrator
    included (D-066). Raises for anybody else when called as a gate (doc is None)."""
    user = user or frappe.session.user
    ok = bool((owner_account() and same_user(user, owner_account())) or is_approver(user))
    if not ok and doc is None:
        frappe.throw(_("[ACCESS_OWNER_ONLY] For the owner and the emergency approver."), frappe.PermissionError)
    return ok


# ---------------------------------------------------------------------------------------------------------------- the owner / the approver decide (web, passkey)
def _decider():
    """The designated owner or the designated emergency approver, in his own cookie session, with a passkey assertion of HIS OWN active passkey for this request."""
    from paris_erp import access_control as AC
    from paris_erp import stepup

    user = frappe.session.user
    who = None
    if owner_account() and same_user(user, owner_account()) and AC._owner_himself():
        who = "owner"
    elif is_approver(user) and audit_log.auth_method() == "cookie" and not audit_log.impersonator():
        who = "approver"
    if not who:
        AC._refuse_direct("AC-EMERGENCY", "decide an emergency request", why="only the owner or the designated emergency approver, in his own session, with his passkey")
    kid = stepup.proof_kid()
    if not kid or kid not in stepup.devices(user):
        stepup._refuse("device_proof", _("[STEP_UP_REQUIRED] [DEVICE_PROOF_REQUIRED] An emergency request is decided only with your own passkey (fingerprint / screen lock).")
                       + stepup._nonce_text(), "emergency decision refused: not signed by a passkey of the decider")
    return who, kid


@frappe.whitelist(methods=["POST"])
def approve(request=None):
    has_permission()
    who, kid = _decider()
    rows = frappe.db.sql("select name, status, expires_at, expires_at_ts, switch from `tabPARIS Emergency Request` where name=%s for update", (cstr(request),), as_dict=True)
    if not rows:
        frappe.throw(_("[EMERGENCY] No such request."), frappe.ValidationError)
    rec = rows[0]
    if rec.status != "Waiting" or (clock.row_ts(rec, "expires_at") or 0) < clock.ts():
        frappe.throw(_("[EMERGENCY] This request is {0}.").format(rec.status if rec.status != "Waiting" else "expired"), frappe.ValidationError)
    _activate(rec.name, f"{who} ({frappe.session.user})", kid)
    frappe.db.commit()  # nosemgrep: the approval, its effect and its row are one decision
    return {"request": rec.name, "status": "Active", "until": str(frappe.db.get_value(DOCTYPE, rec.name, "active_until"))}


@frappe.whitelist(methods=["POST"])
def reject(request=None):
    has_permission()
    who, _kid = _decider()
    st = frappe.db.get_value(DOCTYPE, cstr(request), "status")
    if st not in ("Waiting", "Active"):
        frappe.throw(_("[EMERGENCY] This request is {0}.").format(st or "unknown"), frappe.ValidationError)
    _close(cstr(request), "Cancelled" if st == "Waiting" else "Restored", f"{who} ({frappe.session.user})")
    _set_deadline()
    frappe.db.commit()  # nosemgrep: the decision and its row are kept together
    return {"request": request, "status": "Cancelled" if st == "Waiting" else "Restored"}


@frappe.whitelist()
def pending():
    """The open requests, for the owner and the approver (their desk)."""
    has_permission()
    return frappe.get_all(DOCTYPE, filters={"status": ["in", ["Waiting", "Active"]]}, fields=["name", "switch", "status", "reason", "os_user", "requested_at", "expires_at",
                                                                                            "active_until", "duration_seconds"], ignore_permissions=True)


# ---------------------------------------------------------------------------------------------------------------- automatic restore / expiry
def tick(force=False):
    """At every request (cheap: one cache read) and from the scheduler: restore what passed its four hours, expire what nobody approved."""
    try:
        deadline = frappe.cache.get_value(DEADLINE_KEY)
    except Exception:  # noqa: BLE001
        deadline = None
    if not force and deadline:
        if deadline == "none":
            return []
        try:
            if clock.ts() < float(deadline):
                return []
        except Exception:  # noqa: BLE001
            pass
    done = []
    now = clock.ts()
    for name, status, t in _open_deadlines():
        if t is None or t > now:
            continue
        if status == "Active":
            _close(name, "Restored", "automatic restore (the time ran out)")
        else:
            _close(name, "Expired", "nobody approved it in time")
        done.append(name)
    _set_deadline()
    if done:
        frappe.db.commit()  # nosemgrep: the restore of a protection must survive whatever the request does next
    return done


def scheduled():
    tick(force=True)
    check_drift()


def request_tick():
    """before_request: the restore / expiry tick, and the out-of-band check (each at most once per request)."""
    try:
        tick()
        check_drift()
    except Exception:  # noqa: BLE001  (never stops a request; the scheduler does the same work)
        frappe.log_error(title="paris_erp emergency tick")


# ---------------------------------------------------------------------------------------------------------------- the approver (designation, his own passkey)
def approver_changed(user, what, reason):
    _row("emergency_approver", user, f"emergency approver {what}: {user} by {frappe.session.user}: {cstr(reason)[:200]}",
         {"approver": user, "what": what, "by": frappe.session.user, "before": {"approver": user if what == "removed" else None},
          "after": {"approver": user if what == "designated" else None}})
    if what == "removed":
        from paris_erp import stepup

        for kid in frappe.get_all(stepup.DEVICE, filters={"user": user, "status": "Active"}, pluck="name", ignore_permissions=True):
            frappe.db.set_value(stepup.DEVICE, kid, {"status": "Revoked", "revoked_at": now_datetime()})
        frappe.local.paris_devices = None
    _alert(f"PARIS: emergency approver {what}: {user}.")


APPROVER_WINDOW_KEY = "paris_approver_window"


def open_approver_window(reason=None):
    """Bench only: a one-time window (15 minutes) in which the designated approver registers his FIRST passkey, with the one-time enrolment code printed here."""
    _bench_only("open_approver_window")
    from paris_erp import stepup

    a = approver_user()
    if not a:
        frappe.throw(_("[FIRST_DEVICE_WINDOW] No emergency approver is designated by the current owner."), frappe.ValidationError)
    if len(cstr(reason).strip()) < 10:
        frappe.throw(_("[FIRST_DEVICE_WINDOW] Give the reason (at least 10 characters)."), frappe.ValidationError)
    if stepup.devices(a):
        frappe.throw(_("[FIRST_DEVICE_WINDOW] The approver already has a passkey (remove and designate him again to start over)."), frappe.ValidationError)
    secs = stepup.first_device_window_seconds()
    enrol = stepup._new_enrolment_code()
    frappe.cache.set(frappe.cache.make_key(APPROVER_WINDOW_KEY), json.dumps({"user": a, "until": time.time() + secs, "enrol": stepup._enrol_hash(enrol), "fails": 0}), ex=secs + 1)
    _row("emergency_approver", a, f"approver first-passkey window opened for {secs} s: {cstr(reason).strip()[:200]}", {"approver": a, "seconds": secs, "before": {"window": False},
                                                                                                                         "after": {"window": True}})
    frappe.db.commit()  # nosemgrep: a bench command commits its own work
    return {"approver": a, "seconds": secs, "enrolment_code": enrol}


@frappe.whitelist(methods=["POST"])
def approver_nonce(op=None):
    """A server nonce for the approver's own cookie session (registration, or bound to one operation for a proof)."""
    has_permission()
    from paris_erp import stepup

    if not is_approver() or audit_log.auth_method() != "cookie" or audit_log.impersonator():
        frappe.throw(_("[ACCESS_OWNER_ONLY] For the designated emergency approver in his own session."), frappe.PermissionError)
    if op is not None and not (len(cstr(op)) == 32 and all(c in "0123456789abcdef" for c in cstr(op))):
        frappe.throw(_("[BAD_PAYLOAD] op is the 32-hex-character id of one operation."), frappe.ValidationError)
    return {"nonces": [stepup.issue_nonce(cstr(op) if op else None)], "ttl": stepup.NONCE_TTL}


@frappe.whitelist(methods=["POST"])
def register_approver_passkey(nonce=None, public_key=None, credential_id=None, authenticator_data=None, client_data_json=None, label=None, enrolment_code=None):
    """The approver's FIRST passkey only: his own cookie session, the approver window open, its one-time enrolment code (three wrong codes close it), presence AND user
    verification, the right origin and relying party. Logged and alerted to the owner and the approver."""
    has_permission()
    from paris_erp import stepup

    user = frappe.session.user
    if not is_approver(user) or audit_log.auth_method() != "cookie" or audit_log.impersonator():
        frappe.throw(_("[ACCESS_OWNER_ONLY] For the designated emergency approver in his own session."), frappe.PermissionError)
    key = frappe.cache.make_key(APPROVER_WINDOW_KEY)
    raw_w = frappe.cache.get(key)
    w = json.loads(raw_w.decode() if isinstance(raw_w, bytes) else raw_w) if raw_w else None
    if not w or time.time() > float(w.get("until") or 0) or not same_user(w.get("user"), user):
        frappe.throw(_("[FIRST_DEVICE_WINDOW] No approver window is open: the server opens one (paris_erp.emergency.open_approver_window)."), frappe.PermissionError)
    raw = frappe.cache.eval(stepup.CONSUME_SCRIPT, 1, stepup._nonce_key(cstr(nonce)))
    rec = json.loads(raw.decode() if isinstance(raw, bytes) else raw) if raw else {}
    if not raw or not same_user(rec.get("user"), user) or rec.get("sid") != stepup._sid_hash():
        frappe.throw(_("[BAD_PAYLOAD] The registration nonce is unknown, used, expired or of another session."), frappe.ValidationError)
    if not (w.get("enrol") and cstr(enrolment_code).strip() and secrets.compare_digest(w["enrol"], stepup._enrol_hash(enrolment_code))):
        w["fails"] = cint(w.get("fails")) + 1
        if w["fails"] >= 3:
            frappe.cache.delete(key)
        else:
            frappe.cache.set(key, json.dumps(w), ex=max(1, int(float(w["until"]) - time.time())))
        _row("emergency_approver", user, "approver passkey refused: wrong or missing enrolment code", {"approver": user, "fails": w["fails"]}, outcome="refused")
        frappe.db.commit()  # nosemgrep: the record of a refused enrolment survives
        frappe.throw(_("[FIRST_DEVICE_WINDOW] The enrolment code is wrong or missing."), frappe.PermissionError)
    try:
        kid, _pub = stepup._spki_kid(cstr(public_key).strip())
        ad, cdj = stepup._b64u_decode(cstr(authenticator_data)), stepup._b64u_decode(cstr(client_data_json))
    except Exception:  # noqa: BLE001
        frappe.throw(_("[BAD_PAYLOAD] The passkey registration is not readable (a P-256 key is required)."), frappe.ValidationError)
    import hashlib

    why = stepup._client_data_ok(cdj, "webauthn.create", stepup._b64u(hashlib.sha256(f"paris-register-wa1|{nonce}".encode()).digest())) or stepup._auth_data_ok(ad)[0]
    if why:
        frappe.throw(_("[BAD_PAYLOAD] Passkey registration refused: {0}.").format(why), frappe.ValidationError)
    if frappe.db.exists(stepup.DEVICE, kid) or stepup.devices(user):
        frappe.throw(_("[BAD_PAYLOAD] This device is already registered, or the approver already has one."), frappe.ValidationError)
    frappe.cache.delete(key)
    doc = frappe.get_doc({"doctype": stepup.DEVICE, "kid": kid, "user": user, "public_key": cstr(public_key).strip(), "label": cstr(label).strip()[:80] or "approver passkey",
                          "status": "Active", "registered_at": now_datetime(), "key_type": "webauthn", "credential_id": cstr(credential_id)[:400],
                          "sign_count": int.from_bytes(ad[33:37], "big"), "rp_id": stepup.expected_rp_id(), "enrolled_via": "approver_window"})
    doc.flags.paris_stepup_write = True
    doc.flags.ignore_permissions = True
    doc.insert()
    frappe.local.paris_devices = None
    _row("emergency_approver", user, f"approver passkey registered: {kid}", {"approver": user, "kid": kid, "before": {"devices": 0}, "after": {"devices": 1}})
    _alert(f"PARIS: the emergency approver {user} registered his passkey.")
    frappe.db.commit()  # nosemgrep: the registration and its row are kept together
    return {"ok": True, "kid": kid}


def alert_job(subject):
    """Worker: the alerts of an out-of-band change seen inside a request (written in their own transaction)."""
    _alert(subject)
    frappe.db.commit()  # nosemgrep: the alerts are their own work


# ---------------------------------------------------------------------------------------------------------------- out-of-band changes (RD-6 / RD_E6)
def _observed():
    from paris_erp import settings_read
    from paris_erp import stepup

    raw = stepup._conf_raw(BINDING_CONF)
    return {"binding_config": None if raw in (None, "") else cstr(raw), "access_guard_mode": settings_read.raw("access_guard_mode"),
            "stepup_required": settings_read.raw("stepup_required")}


def _expected():
    try:
        return json.loads(frappe.db.get_default(EXPECTED_KEY) or "null")
    except ValueError:
        return None


def expect_current():
    """A legitimate change (bench raise, approval, restore, bootstrap, the owner's own desk change, install / migrate) records the values it leaves as the expected ones."""
    obs = _observed()
    obs["binding_config"] = None                       # D-065: the key must be absent; binding is ON by code
    frappe.db.set_default(EXPECTED_KEY, json.dumps(obs))
    return obs


def check_drift():
    """Compares what is stored now with the expected values. A difference that was not reported before (for that observed value) is one config_drift row and the alerts."""
    if getattr(frappe.local, "paris_drift_checked", False):
        return None
    frappe.local.paris_drift_checked = True
    exp = _expected()
    if exp is None:
        return None
    obs = _observed()
    found = {k: {"expected": exp.get(k), "found": obs.get(k)} for k in obs if cstr(obs.get(k)) != cstr(exp.get(k))}
    try:
        seen = json.loads(frappe.cache.get_value(DRIFT_KEY) or "{}")
    except (ValueError, TypeError):
        seen = {}
    new = {k: v for k, v in found.items() if cstr(seen.get(k)) != cstr(v["found"])}
    seen = {k: v["found"] for k, v in found.items()}
    frappe.cache.set_value(DRIFT_KEY, json.dumps(seen))
    if not new:
        return found or None
    what = ", ".join(f"{k}: expected {v['expected']!r}, found {v['found']!r}" for k, v in new.items())
    details = {"control": "out-of-band change", "found": new, "binding": "binding_config" in new, "before": {k: v["expected"] for k, v in new.items()},
               "after": {k: v["found"] for k, v in new.items()}}
    reason = f"PARIS protection changed outside the application (site config or database): {what}"
    if getattr(frappe.local, "request", None):
        audit_log.defer("config_drift", "PARIS Settings", "PARIS Settings", reason=reason, details=details,
                        extra={"sensitivity": "owner", "rule": "AC-CONFIG-DRIFT", "outcome": "refused"})
        frappe.enqueue("paris_erp.emergency.alert_job", queue="short", enqueue_after_commit=False, subject=f"PARIS ALERT: {reason[:110]}")
    else:
        audit_log.log("config_drift", "PARIS Settings", "PARIS Settings", reason=reason, branch="(access control)", details=details, sensitivity="owner", outcome="refused",
                      rule="AC-CONFIG-DRIFT", route="bench" if not getattr(frappe.local, "job", None) else "job")
        _alert(f"PARIS ALERT: {reason[:110]}")
        frappe.db.commit()  # nosemgrep: the record of an out-of-band change survives
    return found
