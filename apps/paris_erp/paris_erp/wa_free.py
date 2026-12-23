"""WA-FREE (D-140): the program's INTERNAL alerts on WhatsApp through a free gateway, behind the PARIS WhatsApp Message queue.

Never customers: the sender takes only rows the program's own code marked `wa_route = internal` (a person, a once-only key); invoices,
statements and campaigns keep an empty route and are never touched here. A row is sent only when the owner switched it on, a gateway is
chosen (only the test gateway "mock" exists: nothing leaves the server until he confirms the real one), the person agreed HIMSELF (his own
consent, never someone else's) and has not stopped, his number is an Egypt mobile, and today's cap is not reached. Every message ends with a
stop link (opens in the program signed in; no public endpoint). A failed send is tried again (1, 5, 15 minutes), then given up and the owner gets the program's own notification instead.
The gateway's account id and token are owner-only settings he enters himself (Password field: stored encrypted), never in code, logs or chat."""
import hashlib
import hmac
import json

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, get_datetime, getdate, now_datetime

from paris_erp import wa_free_logic as L

WA = "PARIS WhatsApp Message"
REC = "PARIS WA Recipient"
LOCK = "paris_wa_free_run"
MOCK_KEY = "paris_wa_free_mock"
SETTINGS_FIELDS = ("wa_free_on", "wa_free_provider", "wa_free_daily_cap", "wa_free_link_only")
RECEIVER_ROLES = ("PARIS Branch Manager",)


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _refuse(code, msg, exc=frappe.PermissionError):
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS WhatsApp"))


def _owner():
    from paris_erp.owner import owner_account

    return owner_account()


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


def _require_reader(who):
    """The gate of every endpoint here: "owner" (the designated owner only) or "self" (a person signed in as himself; his own row only)."""
    user = frappe.session.user
    if who == "owner":
        if not _is_owner(user):
            _refuse("OWNER_ONLY", _("The WhatsApp recipients are the owner's."))
        return user
    if user in ("Guest", "Administrator"):
        _refuse("WA_NOT_ALLOWED", _("Only a person signed in as himself agrees to or stops WhatsApp alerts."))
    return user


def settings():
    from paris_erp import settings_read

    try:
        return L.settings({k: settings_read.raw(k) for k in SETTINGS_FIELDS})
    except ValueError:
        return L.settings({})          # a damaged value never switches sending on


OWNER_FIELDS = SETTINGS_FIELDS + ("wa_free_instance", "wa_free_token")


def _changed_fields(doc):
    from paris_erp import settings_read

    def norm(k, v):
        if k in ("wa_free_on", "wa_free_link_only"):
            return cint(v)
        if k == "wa_free_daily_cap":
            return cint(v) if cstr(v).strip() else L.DEFAULT_CAP
        return cstr(v).strip()

    out = []
    for k in OWNER_FIELDS:
        if k == "wa_free_token":                 # a Password field reads back as stars; any other value is a new token
            v = cstr(doc.get(k))
            if v and set(v) != {"*"}:
                out.append(k)
        elif norm(k, settings_read.raw(k)) != norm(k, doc.get(k)):
            out.append(k)
    return out


def validate_settings(doc, method=None):
    """The WhatsApp settings are the owner account's alone (review H1: permlevel 1 alone lets a System Manager write them), in his own
    session with the step-up, as the other owner settings; logged by name, never by value."""
    if _skip():
        return
    changes = _changed_fields(doc)
    if not changes:
        return
    from paris_erp import access_control as AC
    from paris_erp import limits, owner_guard
    from paris_erp.owner import owner_account

    if not _is_owner(frappe.session.user):
        limits._refuse_owner(_("Changing the WhatsApp alert settings ({0})").format(", ".join(changes)))
    if owner_account() and AC.mode() == "enforce" and not owner_guard._console():
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the WhatsApp alert settings", why="owner session required")
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", "change of the WhatsApp alert settings", why="step-up required")
    try:
        L.settings({k: doc.get(k) for k in SETTINGS_FIELDS})
    except ValueError as e:
        _refuse("BAD_PAYLOAD", str(e), frappe.ValidationError)
    from paris_erp import audit_log

    audit_log.log("wa_free_settings", "PARIS Settings", "PARIS Settings", reason="the owner changed the WhatsApp alert settings",
                  details={"fields": changes})


def guard_message(doc, method=None):
    """Only the program's own code marks a row internal, and an internal row's route, person and key never change afterwards."""
    if _skip() or frappe.flags.get("paris_wa_free_write"):
        return
    if doc.is_new():
        if doc.get("wa_route") or doc.get("recipient_user") or doc.get("dedup_key"):
            _refuse("WA_LOCKED", _("Internal WhatsApp alerts are queued by the program only."))
        return
    before = frappe.db.get_value(WA, doc.name, ["wa_route", "recipient_user", "dedup_key", "attempts", "sent_on", "provider_ref", "next_try"],
                                 as_dict=True) or {}
    for k in ("wa_route", "recipient_user", "dedup_key", "attempts", "sent_on", "provider_ref", "next_try"):
        if cstr(before.get(k)) != cstr(doc.get(k)):
            _refuse("WA_LOCKED", _("The route of an internal WhatsApp alert is written by the program only."))
    if before.get("wa_route"):
        old = frappe.db.get_value(WA, doc.name, ["status", "error", "message", "phone"], as_dict=True) or {}
        locked = ("message", "phone") if frappe.flags.get("paris_whatsapp_sender") else ("status", "error", "message", "phone")
        if any(cstr(old.get(k)) != cstr(doc.get(k)) for k in locked):      # the future official sending service may mark status / error only
            _refuse("WA_LOCKED", _("An internal WhatsApp alert is not edited or sent again by hand."))


# ---------------------------------------------------------------------------------------------------------------- producers (server code only)
def queue_internal(user, text, kind, day, extra=""):
    """Queue one internal alert for `user` (Pending; the sender decides). Once per (kind, day, user, extra). Returns the row name or None."""
    if not user or not text:
        return None
    key = L.dedup_key(kind, str(day), user, extra)
    if frappe.db.exists(WA, {"dedup_key": key}):
        return None
    frappe.flags.paris_wa_free_write = True
    try:
        frappe.db.savepoint("paris_wa_free_queue")
        m = frappe.get_doc({"doctype": WA, "status": "Pending", "phone": "(the agreed number)", "customer_name": user, "message": cstr(text)[:1000],
                            "owner_only": 1 if _is_owner(user) else 0, "wa_route": "internal", "recipient_user": user, "dedup_key": key})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        return m.name
    except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
        frappe.db.rollback(save_point="paris_wa_free_queue")
        return None
    finally:
        frappe.flags.paris_wa_free_write = False


# ---------------------------------------------------------------------------------------------------------------- the recipients table
def recipient_has_permission(doc=None, ptype=None, user=None, **kwargs):
    """Nobody reads or writes PARIS WA Recipient through Frappe's own routes; the owner reads it through recipients()."""
    return False


def recipient_query_conditions(user=None, doctype=None):
    return "1=0"


# ---------------------------------------------------------------------------------------------------------------- consent and stop
def _rec(user):
    return frappe.db.get_value(REC, {"user": user}, ["name", "user", "phone", "consent_on", "stopped_on", "key_version"], as_dict=True)


def _write_rec(user, values):
    name = frappe.db.get_value(REC, {"user": user}, "name")
    doc = frappe.get_doc(REC, name) if name else frappe.new_doc(REC)
    doc.user = user
    doc.update(values)
    doc.flags.paris_wa_free_write = True
    doc.flags.ignore_permissions = True
    doc.save() if name else doc.insert()
    return doc


def _stop_key(rec):
    from frappe.utils.password import get_encryption_key

    sig = hmac.new(get_encryption_key().encode(), f"wa-stop|{rec.name}|{cint(rec.key_version)}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{rec.name}.{sig}"


def _audit(event, user, reason, details=None):
    from paris_erp import audit_log

    audit_log.log(event, REC, None, reason=reason, details=dict(details or {}, person=user))


@frappe.whitelist(methods=["POST"])
def my_consent(phone: str):
    """The person HIMSELF agrees to get the program's internal alerts on this Egypt mobile (the owner, or a branch manager). A new consent makes
    a new stop link (the old one stops working)."""
    user = _require_reader("self")
    if not (_is_owner(user) or set(frappe.get_roles(user)) & set(RECEIVER_ROLES)):
        _refuse("WA_NOT_ALLOWED", _("Only the owner and branch managers get the program's alerts."))
    if (getattr(frappe.session, "data", None) or {}).get("impersonated_by"):
        _refuse("WA_NOT_ALLOWED", _("Only a person signed in as himself agrees to WhatsApp alerts (not while impersonated)."))
    try:
        p = L.normalize_phone(phone)
    except ValueError:
        _refuse("BAD_PAYLOAD", _("Write an Egypt mobile number (010, 011, 012 or 015)."), frappe.ValidationError)
    old = _rec(user)
    _write_rec(user, {"phone": p, "consent_on": now_datetime(), "stopped_on": None, "stop_reason": None,
                      "key_version": cint(old.key_version) + 1 if old else 1})
    _audit("wa_free_consent", user, "agreed to the program's internal alerts on WhatsApp", {"last3": p[-3:]})
    if not _is_owner(user):                  # the owner always knows who gets alerts and on a number ending in what (review M3)
        _notify_owner(_("{0} agreed to the program's WhatsApp alerts on a number ending in {1}.").format(user, p[-3:]))
    return {"ok": True, "phone_end": p[-3:]}


@frappe.whitelist(methods=["POST"])
def my_stop():
    user = _require_reader("self")
    if _rec(user):
        _write_rec(user, {"stopped_on": now_datetime(), "stop_reason": "himself"})
        _audit("wa_free_stop", user, "stopped WhatsApp alerts himself")
    return {"ok": True}


@frappe.whitelist(methods=["GET"])
def stop_link(key: str | None = None):
    """The stop link at the end of every message: it opens in the program, signed in, and stops HIS OWN WhatsApp alerts (no public endpoint:
    a link preview, or anybody else who has the link, stops nothing). Nothing else changes."""
    if frappe.session.user == "Guest":       # not signed in on this phone: sign in, then the same link (review H2)
        frappe.local.flags.redirect_location = "/login?redirect-to=" + frappe.utils.quote(f"/api/method/paris_erp.wa_free.stop_link?key={cstr(key)[:120]}")
        raise frappe.Redirect
    user = _require_reader("self")
    name, _sep, _sig = cstr(key).partition(".")
    rec = frappe.db.get_value(REC, name, ["name", "user", "key_version", "stopped_on"], as_dict=True) if name and len(name) < 40 else None
    ok = bool(rec) and rec.user == user and hmac.compare_digest(_stop_key(rec), cstr(key))
    if ok and not rec.stopped_on:
        _write_rec(user, {"stopped_on": now_datetime(), "stop_reason": "the stop link"})
        _audit("wa_free_stop", user, "stopped WhatsApp alerts from the link in a message")
        frappe.db.commit()  # nosemgrep: a GET is not committed by Frappe at the end of the request (review H2); this one write is the link's whole purpose
    frappe.local.message_log = []
    frappe.respond_as_web_page(_("WhatsApp"), "اتوقفت رسايل البرنامج على الواتساب. تقدر ترجّعها من البرنامج." if ok else "اللينك ده مش شغال لحسابك.",
                               indicator_color="green" if ok else "red", http_status_code=200 if ok else 403)


@frappe.whitelist(methods=["GET"])
def recipients():
    """The owner's list: who agreed, the last 3 digits only, stopped or not."""
    _require_reader("owner")
    rows = frappe.get_all(REC, fields=["user", "phone", "consent_on", "stopped_on", "stop_reason"], order_by="creation asc", limit_page_length=0)
    return {"recipients": [{"user": r.user, "phone_end": cstr(r.phone)[-3:], "agreed_on": str(r.consent_on or ""), "stopped": bool(r.stopped_on),
                            "stopped_by": r.stop_reason} for r in rows], "risks": L.RISKS_AR, "settings": settings()}


@frappe.whitelist(methods=["POST"])
def remove(user: str):
    """The owner stops someone's WhatsApp alerts (only the person himself can agree again)."""
    _require_reader("owner")
    if not isinstance(user, str) or not _rec(user):
        _refuse("BAD_PAYLOAD", _("Unknown person."), frappe.ValidationError)
    _write_rec(user, {"stopped_on": now_datetime(), "stop_reason": "the owner"})
    _audit("wa_free_stop", user, "the owner stopped this person's WhatsApp alerts")
    return {"ok": True}


def _may_receive(user):
    if not user or not frappe.db.get_value("User", user, "enabled"):
        return False
    return _is_owner(user) or bool(set(frappe.get_roles(user)) & set(RECEIVER_ROLES))


# ---------------------------------------------------------------------------------------------------------------- the gateways
class MockGateway:
    """The test gateway: nothing leaves the server; the message is kept in the cache for the tests (the last 200)."""

    def send(self, phone, text, idem):
        if frappe.flags.get("paris_wa_mock_fail"):
            raise ConnectionError("mock gateway down (test)")
        rec = json.dumps({"to": phone, "text": text, "idem": idem})
        frappe.cache.rpush(MOCK_KEY, rec)
        frappe.cache.ltrim(MOCK_KEY, -200, -1)
        return "mock-" + hashlib.sha256(rec.encode()).hexdigest()[:12]


def _gateway(provider):
    if provider == "mock":
        return MockGateway()
    raise ValueError("unknown gateway")


def mock_sent():
    """The test gateway's messages (tests only)."""
    return [json.loads(x) for x in (frappe.cache.lrange(MOCK_KEY, 0, -1) or [])]


# ---------------------------------------------------------------------------------------------------------------- the sender
def _notify_owner(subject):
    owner = _owner()
    if not owner:
        return                                  # no designated owner: nobody to tell (never Administrator by WhatsApp)
    try:
        frappe.db.savepoint("paris_wa_free_notify")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": cstr(subject)[:140]})
        n.flags.ignore_permissions = True
        n.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_wa_free_notify")
        frappe.log_error(title="paris_erp wa_free notify", message=type(exc).__name__)


def _fallback(row, why):
    """The program's own notification to the owner when an alert could not go on WhatsApp: once a day per reason (review L10), no figures."""
    key = f"paris_wa_free_fallback|{why}|{getdate(now_datetime())}"
    if frappe.cache.get_value(key):
        return
    frappe.cache.set_value(key, 1, expires_in_sec=26 * 3600)
    _notify_owner(_("A WhatsApp alert could not be sent ({0}); open the program to see it.").format(why))


def _set(name, values):
    frappe.flags.paris_wa_free_write = True
    try:
        frappe.db.set_value(WA, name, values, update_modified=False)
    finally:
        frappe.flags.paris_wa_free_write = False


def run(now=None):
    """Every minute: the internal alerts that may go now. Returns {sent, held, skipped, failed} or None (off / no gateway / busy)."""
    s = settings()
    if not s["on"] or not s["provider"]:
        return None
    got = frappe.db.sql("select get_lock(%s, 0)", (LOCK,))
    if not got or not got[0][0]:
        return None
    out = {"sent": 0, "held": 0, "skipped": 0, "failed": 0}
    try:
        now = get_datetime(now) if now else now_datetime()
        gw = _gateway(s["provider"])
        rows = frappe.get_all(WA, filters={"status": "Pending", "wa_route": "internal"}, order_by="creation asc", limit_page_length=50,
                              fields=["name", "recipient_user", "message", "attempts", "next_try", "creation"])
        day = getdate(now)
        for r in rows:
            if r.next_try and get_datetime(r.next_try) > now:
                continue
            if r.creation and get_datetime(r.creation) < add_to_date(now, days=-1):
                _set(r.name, {"status": "Failed", "error": "expired"})        # an alert a day old is no longer news (review L9); no notice
                frappe.db.commit()  # nosemgrep
                out["skipped"] += 1
                continue
            sent_today = frappe.db.count(WA, {"status": "Sent", "wa_route": "internal", "sent_on": [">=", str(day)]})
            act, why = L.decide(s, _rec(r.recipient_user), sent_today)
            if act == "send" and not _may_receive(r.recipient_user):
                act, why = "skip", "not_allowed"      # the person's account or role changed since he agreed (review M4)
            if act == "hold":
                out["held"] += 1
                if why == "cap":
                    break
                continue
            if act == "skip":
                _set(r.name, {"status": "Failed", "error": why})
                frappe.db.commit()  # nosemgrep: a scheduler job commits its own work
                _fallback(r, why)
                out["skipped"] += 1
                continue
            rec = _rec(r.recipient_user)
            tries = cint(r.attempts) + 1
            wait = L.retry_after(tries)
            _set(r.name, {"attempts": tries, "next_try": add_to_date(now, seconds=int(wait.total_seconds())) if wait else None})
            frappe.db.commit()  # nosemgrep: the try is counted before the gateway is called; a crash between the send and the Sent mark can
            # send once more (the gateway gets the row name as its once-only key; the real one must honour it, review L8)
            text = L.outgoing_text(r.message, s["link_only"], frappe.utils.get_url(f"/api/method/paris_erp.wa_free.stop_link?key={_stop_key(rec)}"),
                                   frappe.utils.get_url("/app"))
            try:
                ref = gw.send(L.normalize_phone(rec.phone), text, r.name)
            except Exception as exc:  # noqa: BLE001  (a gateway fault never stops the others)
                frappe.log_error(title="paris_erp wa_free send", message=type(exc).__name__)
                if wait is None:
                    _set(r.name, {"status": "Failed", "error": f"gave up after {tries} tries ({type(exc).__name__})"})
                    frappe.db.commit()  # nosemgrep
                    _fallback(r, "gateway")
                    out["failed"] += 1
                continue
            _set(r.name, {"status": "Sent", "sent_on": now_datetime(), "provider_ref": cstr(ref)[:140], "error": None, "next_try": None})
            frappe.db.commit()  # nosemgrep
            out["sent"] += 1
        return out
    finally:
        frappe.db.sql("select release_lock(%s)", (LOCK,))
