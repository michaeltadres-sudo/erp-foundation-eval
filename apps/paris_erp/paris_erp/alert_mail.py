"""B6 part ALERT (R5-03 + RB4 F5): the owner's alerts LEAVE the system by e-mail (SMTP). OFF by default.

- The settings (on/off, recipient, sender, SMTP server / port / login, STARTTLS required) are fields of PARIS Backup Settings, owner-only like every B1-B4 owner
  setting: changed only through save_alert_settings (capability BKP-SETTINGS = the owner with his step-up code), audited, alerted (to the old AND the new
  recipient when it changes). A desk / REST save of PARIS Backup Settings is refused (backup.guard_settings).
- The SMTP password is in Frappe's encrypted password store (fieldname alert_smtp_password, no field in the doctype): set by the owner (save_alert_password)
  or at the bench (set_alert_password); never returned, printed, logged, audited or put in a message (it is in backup.secret_values(): every alert / error text
  is scrubbed).
- The CA file used to verify the SMTP server's certificate (when it is not in the system trust store) is a bench-only site config key,
  `paris_alert_smtp_ca_file`, never settable from the web. Without it the system trust store is used.
- backup.alert() (every owner alert: backup failure, refused attempt, standby problem, ...) calls send_alert() FIRST, before any database write: when the
  database is READ-ONLY (a fenced primary, RB4 F5) or a write fails, the e-mail still goes; the alert row is kept in Redis (remember) and written by
  every_minute() when writes are back. The replica monitor's held alerts (replica.hold, no database write) also mail through send_alert().
- De-duplication / rate limit (no alert storm, RB2 m6): alert_logic.limit_decide (the same alert once per 30 minutes, at most 20 alert mails an hour, the
  held-back count told in the next mail); the state is in Redis.
- In a web request the mail is sent from a background thread (a till never waits for an SMTP server); in a job or the console it is sent at once.
- every_minute() (scheduler) writes the heartbeat (PARIS Alert Heartbeat 'app', database clock) while the alert e-mails are on: the OUTSIDE monitor
  (scripts/paris_alert_monitor.py, on the standby / witness host) mails the owner when it is too old.
No real account is configured anywhere: CI uses a fake SMTP server started by tests/paris/b6a_runtime_attacks.py inside the backend container.
"""
import logging
import socket
import threading
import time

import frappe
from frappe import _
from frappe.utils import cint, cstr

from paris_erp import alert_logic as AL
from paris_erp import backup as B

CACHE = "paris_alert_mail:"
PW_FIELD = "alert_smtp_password"
HEARTBEAT = "PARIS Alert Heartbeat"
TIMEOUT_S = 10
_LOCAL_STATE = {}           # fallback when Redis does not answer (one worker only, better than nothing)
_log_std = logging.getLogger("paris_alert_mail")


# ------------------------------------------------------------------------------------------------------------------------------ reading
def settings():
    """The alert e-mail settings, raw read (a Property Setter or a permission cannot change what is sent), defaults filled in: OFF, port 587, STARTTLS on."""
    s = frappe.db.get_singles_dict(B.SETTINGS) or {}
    out = dict(AL.MAIL_DEFAULTS)
    for k in AL.MAIL_KEYS:
        v = s.get(k)
        if v is None or cstr(v) == "":
            continue
        out[k] = cint(v) if k in ("alert_email_enabled", "alert_smtp_starttls", "alert_smtp_port") else cstr(v)
    return out


def password():
    from frappe.utils.password import get_decrypted_password

    try:
        return cstr(get_decrypted_password(B.SETTINGS, B.SETTINGS, PW_FIELD, raise_exception=False) or "")
    except Exception:  # noqa: BLE001
        return ""


def secret_values():
    return B.secret_values()          # the S3 keys and the alert SMTP password


def _ca_file():
    return cstr(frappe.conf.get("paris_alert_smtp_ca_file") or "") or None


def _log(title, exc):
    """Never raises (a READ-ONLY database refuses the Error Log row too)."""
    text = B.safe(exc, 300)
    try:
        frappe.log_error(title=title, message=text)
    except Exception:  # noqa: BLE001
        try:
            frappe.logger("paris_alert_mail").error(f"{title}: {text}")
        except Exception:  # noqa: BLE001
            _log_std.error("%s: %s", title, text)


def _cache_get(k, default=None):
    try:
        v = frappe.cache.get_value(CACHE + k)
        return default if v is None else v
    except Exception:  # noqa: BLE001
        return _LOCAL_STATE.get(k, default)


def _cache_set(k, v, ttl=None):
    _LOCAL_STATE[k] = v
    try:
        frappe.cache.set_value(CACHE + k, v, expires_in_sec=ttl)
    except Exception:  # noqa: BLE001
        pass


def _source():
    if getattr(frappe.local, "request", None):
        how = "web request"
    elif getattr(frappe.local, "job", None):
        how = "scheduler job"
    else:
        how = "bench"
    return f"the PARIS application on {socket.gethostname()} ({how})"


# ------------------------------------------------------------------------------------------------------------------------------ sending
def _send_all(msgs, pw, ca):
    """(result, error text). Never raises; the error text is scrubbed."""
    errors = []
    for cfg, msg in msgs:
        try:
            AL.send_mail(cfg, msg, pw, ca_file=ca, timeout=TIMEOUT_S)
        except AL.MailError as exc:
            errors.append(str(exc))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{type(exc).__name__}")
    if not errors:
        return "sent", ""
    return ("failed" if len(errors) == len(msgs) else "partly sent"), AL.scrub("; ".join(errors), [pw])[:300]


def _thread_send(msgs, pw, ca, secrets):
    res, err = _send_all(msgs, pw, ca)
    if res != "sent":
        _log_std.warning("PARIS alert e-mail %s: %s", res, AL.scrub(err, secrets))


def send_alert(subject, detail=None, key=None, cfgs=None):
    """Mail one owner alert (rate-limited). 'off' | 'held' | 'sent' | 'queued' (web request: a background thread sends it) | 'failed' | 'partly sent'.
    No database write: it works while the database is READ-ONLY. `cfgs`: explicit mail configs (a settings change tells the old and the new recipient)."""
    try:
        s = settings()
    except Exception as exc:  # noqa: BLE001  (the database does not answer: the outside monitor covers that)
        _log_std.warning("PARIS alert e-mail: settings unreadable: %s", type(exc).__name__)
        return "failed"
    if cfgs is None:
        if not cint(s.get("alert_email_enabled")):
            return "off"
        cfgs = [AL.mail_config(s)]
    cfgs = [c for c in cfgs if AL.ready(c)]
    if not cfgs:
        return "off"
    now = time.time()
    ok, st, held = AL.limit_decide(_cache_get("limit", {}), AL.alert_key(subject, key), now)
    _cache_set("limit", st, ttl=7200)
    if not ok:
        _cache_set("last", {"at": int(now), "result": "held"}, ttl=86400 * 30)
        return "held"
    pw, ca, secrets = password(), _ca_file(), secret_values()
    msgs = [(c, AL.build_message(subject, detail, c, site=frappe.local.site, source=_source(), now=now, secrets=secrets, held=held)) for c in cfgs]
    if getattr(frappe.local, "request", None):
        threading.Thread(target=_thread_send, args=(msgs, pw, ca, secrets), name="paris-alert-mail", daemon=False).start()
        _cache_set("last", {"at": int(now), "result": "queued"}, ttl=86400 * 30)
        return "queued"
    res, err = _send_all(msgs, pw, ca)
    if res == "failed" and held:
        st2 = _cache_get("limit", {})
        st2["held"] = int(st2.get("held") or 0) + held          # the held-back count is told in the next mail that does go
        _cache_set("limit", st2, ttl=7200)
    _cache_set("last", {"at": int(now), "result": res, "error": AL.scrub(err, secrets)}, ttl=86400 * 30)
    return res


# ------------------------------------------------------------------------------------------------------------------------------ alerts the database could not record
def remember(subject, detail=None):
    """An alert whose row could not be written (READ-ONLY database): kept in Redis, written by every_minute() when writes are back (mail already sent)."""
    items = _cache_get("unrecorded", [])
    if not isinstance(items, list):
        items = []
    items.append({"text": cstr(subject)[:600], "detail": cstr(detail or "")[:300], "at": int(time.time())})
    _cache_set("unrecorded", items[-200:], ttl=86400 * 14)


def flush_unrecorded():
    items = _cache_get("unrecorded", [])
    if not items or not isinstance(items, list):
        return 0
    try:
        frappe.cache.delete_value(CACHE + "unrecorded")
    except Exception:  # noqa: BLE001
        pass
    _LOCAL_STATE.pop("unrecorded", None)
    for it in items:
        B.alert(f"{it.get('text')} (alert of {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(int(it.get('at') or 0)))}, recorded late: the database was not writable)",
                detail=it.get("detail"), mail=False)          # a write that fails again puts it back (backup.alert -> remember)
    return len(items)


# ------------------------------------------------------------------------------------------------------------------------------ heartbeat
def beat():
    """While the alert e-mails are on: PARIS Alert Heartbeat 'app' = now (database clock). The outside monitor reads it with a login limited to this table."""
    if not cint(settings().get("alert_email_enabled")):
        return False
    frappe.db.sql("""insert into `tabPARIS Alert Heartbeat` (name, beat_ts, creation, modified, owner, modified_by, docstatus, idx)
                      values ('app', unix_timestamp(), now(6), now(6), 'Administrator', 'Administrator', 0, 0)
                      on duplicate key update beat_ts = unix_timestamp(), modified = now(6)""")
    return True


def every_minute():
    for fn, title in ((beat, "PARIS alert heartbeat"), (flush_unrecorded, "PARIS alert: late alert rows")):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            _log(title, exc)
    try:
        frappe.db.commit()  # nosemgrep: scheduler job
    except Exception as exc:  # noqa: BLE001
        _log("PARIS alert heartbeat commit", exc)


def heartbeat_age():
    r = frappe.db.sql("select unix_timestamp() - beat_ts from `tabPARIS Alert Heartbeat` where name = 'app'")
    return cint(r[0][0]) if r and r[0][0] is not None else None


# ------------------------------------------------------------------------------------------------------------------------------ the owner
def apply_settings(values, by):
    """Checked save of the alert e-mail fields (the caller checked the capability). Audited; alerted to the OLD and the NEW recipient."""
    before = settings()
    try:
        clean = AL.clean_mail_settings(values or {}, before)
    except ValueError as exc:
        frappe.throw(_("[ALERT_SETTING] {0}").format(cstr(exc)), frappe.ValidationError)
    doc = frappe.get_doc(B.SETTINGS)
    doc.flags.paris_backup_write = True
    doc.flags.ignore_permissions = True
    doc.update(clean)
    doc.last_changed_by = by
    doc.save()
    after = settings()
    changed = {k: [before.get(k), after.get(k)] for k in clean if cstr(before.get(k)) != cstr(after.get(k))}
    if changed:
        B._audit("limit_change", "owner alert e-mail settings changed", details={"control": "alert e-mail", "changed": changed})
        text = f"Alert e-mail settings changed by {by}: " + ", ".join(sorted(changed)) + ("" if cint(after["alert_email_enabled"]) else " (the alert e-mail is now OFF)")
        B.alert(text, detail="alert e-mail settings", mail=False)
        old_cfg, new_cfg = AL.mail_config(before), AL.mail_config(after)
        cfgs = []
        if cint(before["alert_email_enabled"]):
            cfgs.append(old_cfg)                       # switching off or moving the alerts elsewhere is told to the old recipient
        if cint(after["alert_email_enabled"]) and (not cfgs or new_cfg != old_cfg):
            cfgs.append(new_cfg)
        if cfgs:
            send_alert(text, "alert e-mail settings", key="alert-settings", cfgs=cfgs)
    return {"changed": sorted(changed)}


@frappe.whitelist(methods=["POST"])
def save_alert_settings(**values):
    """The owner (capability BKP-SETTINGS, step-up) changes the alert e-mail settings. Never a password or a CA file (ignored here)."""
    B._need("BKP-SETTINGS", "Change of the alert e-mail settings")          # first: a refused attempt is logged and alerted before the plain permission error
    B._require_reader()
    return apply_settings(values, frappe.session.user)


def _store_password(pw):
    from frappe.utils.password import set_encrypted_password

    pw = cstr(pw)
    if not 1 <= len(pw) <= 512 or any(c in pw for c in "\r\n\x00"):
        raise ValueError("the password is not valid")
    set_encrypted_password(B.SETTINGS, B.SETTINGS, pw, PW_FIELD)


@frappe.whitelist(methods=["POST"])
def save_alert_password(password=None):  # noqa: A002 (the parameter name the owner's screen sends)
    """The owner (BKP-SETTINGS, step-up) sets the SMTP password. Straight into the encrypted password store: never returned, logged, audited (only the fact)."""
    _p = password
    try:
        B._need("BKP-SETTINGS", "Change of the alert e-mail password")
        B._require_reader()
        try:
            _store_password(_p)
        except Exception:  # noqa: BLE001  (never echo the value)
            frappe.throw(_("[ALERT_SETTING] The password was not saved: check it and try again."), frappe.ValidationError)
    finally:
        frappe.local.form_dict.pop("password", None)
        _p = None
    B._audit("limit_change", "owner alert e-mail password set", details={"control": "alert e-mail password", "changed": ["(password set)"]})
    B.alert(f"The alert e-mail password was set by {frappe.session.user}", detail="alert e-mail password set")
    return {"saved": True}


def set_alert_password(pw):
    """BENCH console at go-live (nothing travels through the web): bench --site <site> console, then paris_erp.alert_mail.set_alert_password(...)."""
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("set_alert_password is for the bench console only")
    try:
        _store_password(pw)
    except Exception:  # noqa: BLE001
        raise ValueError("the password was not saved: it is not valid") from None
    B._audit("limit_change", "owner alert e-mail password set (bench)", details={"control": "alert e-mail password", "changed": ["(password set)"]})
    frappe.db.commit()  # nosemgrep: go-live setting
    return True


@frappe.whitelist(methods=["POST"])
def send_test_email():
    """The owner (BKP-SETTINGS, step-up) sends one test message now (not rate-limited; works before the alerts are switched on). Audited."""
    B._need("BKP-SETTINGS", "Sending a test alert e-mail")
    B._require_reader()
    cfg = AL.mail_config(settings())
    if not AL.ready(cfg):
        return {"sent": False, "to": cfg["to"], "error": "the alert e-mail is not set up (recipient, SMTP server, sender)"}
    secrets = secret_values()
    msg = AL.build_message(f"test message (sent by {frappe.session.user})", "If you read this, the PARIS alerts can reach you by e-mail.", cfg,
                           site=frappe.local.site, source=_source(), secrets=secrets)
    res, err = _send_all([(cfg, msg)], password(), _ca_file())
    B._audit("backup_alert", f"alert test e-mail {res}", details={"to": cfg["to"], "error": AL.scrub(err, secrets)})
    _cache_set("last", {"at": int(time.time()), "result": f"test {res}", "error": AL.scrub(err, secrets)}, ttl=86400 * 30)
    return {"sent": res == "sent", "to": cfg["to"], "error": AL.scrub(err, secrets)}


@frappe.whitelist()
def alert_status():
    """The owner's view (BKP-VIEW): the settings (never the password: only whether one is set), the last result, the heartbeat age, alerts waiting to be recorded."""
    B._need("BKP-VIEW", "Reading the alert e-mail status")
    B._require_reader()
    s = settings()
    try:
        age = heartbeat_age()
    except Exception:  # noqa: BLE001
        age = None
    unrec = _cache_get("unrecorded", [])
    return {"enabled": cint(s["alert_email_enabled"]), "to": s["alert_email_to"], "from": s["alert_email_from"], "host": s["alert_smtp_host"],
            "port": cint(s["alert_smtp_port"]), "user": s["alert_smtp_user"], "starttls": cint(s["alert_smtp_starttls"]), "password_set": bool(password()),
            "ready": AL.ready(AL.mail_config(s)), "last": _cache_get("last"), "heartbeat_age_s": age,
            "waiting_to_be_recorded": len(unrec) if isinstance(unrec, list) else 0}
