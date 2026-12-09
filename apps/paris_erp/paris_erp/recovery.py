"""D-058 (OD-A2-1): recovery of the owner account after a lost device. Bench (server) only, two persons, a delay, and everything old revoked at the end.

  set_second_person_secret()   bench: makes the second person's (Beshoy's) recovery code: 192 random bits, shown ONCE, stored only as a PBKDF2-SHA256 hash
                               (600 000 rounds, random salt) in Frappe's __Auth table, which no web route reads. A new call replaces it.
  start(reason, reset_totp)    bench: opens a recovery (status Waiting) for the designated owner; not before now + 48 hours. One Waiting recovery at a time (row lock).
                               An owner_recovery row (sealed by the audit chain) is the owner's alert (top of the digest).
  cancel(recovery)             web: the designated owner himself (his cookie session, his code and - once he has one - his device: access_control.require_owner).
                               cancel_bench: the bench. Nobody else can stop, shorten or complete a recovery.
  complete(recovery, code)     bench: after the delay, with the second person's code (constant-time check; 5 wrong codes lock the recovery). The code is used ONCE (its
                               hash is deleted). Then, in one transaction: every device of the owner revoked, every session of the owner ended, his OAuth tokens and
                               codes revoked, his API key removed, every pending step-up record, device-proof nonce and owner-job proof deleted, the wrong-code locks
                               cleared, and (reset_totp) his authenticator secret cleared. Every step is an owner_recovery row.
The delay may be SHORTENED only on a CI site (site config paris_ci_site AND paris_recovery_delay_seconds, never below one minute); production has neither key.
What this does NOT stop: a person with a shell or database access can bypass any application control (docs/PARIS_IT_ROLE_DESIGN.md E.1, threat T2): against him only
the sealed rows and the operating controls help."""
import getpass
import hashlib
import hmac
import os
import secrets

import frappe
from frappe import _
from frappe.utils import cint, cstr, now_datetime

from paris_erp import audit_log, clock
from paris_erp.owner import owner_account

DOCTYPE = "PARIS Owner Recovery"
SECRET_KEY = ("PARIS Owner Recovery", "second_person", "secret")
ITERATIONS = 600_000
DELAY, CI_FLOOR, MAX_WRONG = 48 * 3600, 60, 5
SETTINGS = "PARIS Settings"


def _bench_only(name):
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError(f"{name} is for the bench console only")


def _os_user():
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return os.environ.get("USER") or "unknown"


def delay_seconds():
    conf = frappe.get_site_config() or {}
    asked = cint(conf.get("paris_recovery_delay_seconds"))
    if asked and cint(conf.get("paris_ci_site")):
        return max(CI_FLOOR, min(DELAY, asked))
    return DELAY


def _hash(code, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", cstr(code).encode(), salt.encode(), ITERATIONS).hex()
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest}"


def _check(code, stored):
    try:
        algo, it, salt, digest = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", cstr(code).encode(), salt.encode(), int(it)).hex()
    except Exception:  # noqa: BLE001
        return False
    return algo == "pbkdf2_sha256" and hmac.compare_digest(got, digest)


def _stored():
    rows = frappe.db.sql("select password from `__Auth` where doctype=%s and name=%s and fieldname=%s", SECRET_KEY)
    return rows[0][0] if rows else None


def _store(value):
    frappe.db.sql("delete from `__Auth` where doctype=%s and name=%s and fieldname=%s", SECRET_KEY)
    if value:
        frappe.db.sql("insert into `__Auth` (doctype, name, fieldname, `password`, encrypted) values (%s, %s, %s, %s, 0)", (*SECRET_KEY, value))


def _row(name, step, outcome="allowed", details=None, reason=None):
    audit_log.log("owner_recovery", DOCTYPE, name or "(none)", reason=reason or f"owner recovery: {step}", branch="(access control)", sensitivity="owner", outcome=outcome,
                  rule="AC-OWNER-RECOVERY", route="bench" if not getattr(frappe.local, "request", None) else audit_log.route(),
                  details=dict({"control": "owner recovery", "step": step, "os_user": _os_user() if not getattr(frappe.local, "request", None) else None,
                                "before": {"step": step}, "after": {"outcome": outcome}}, **(details or {})))


def _refuse(name, step, text, details=None):
    _row(name, step, "refused", details)
    frappe.db.commit()  # nosemgrep: the record of a refused recovery step must survive the refusal
    frappe.throw(text, frappe.PermissionError)


def set_second_person_secret(reason=None):
    """Bench only. Returns the new code ONCE (print it twice, seal it, give it to the second person); only its slow hash is kept."""
    _bench_only("set_second_person_secret")
    code = secrets.token_urlsafe(24)                 # 192 random bits
    _store(_hash(code))
    _row(None, "second person secret set", details={"bits": 192, "replaced": True}, reason=reason or "owner recovery: second person secret set from the bench")
    frappe.db.commit()  # nosemgrep: a bench command commits its own work
    return {"code": code, "bits": 192}


def start(reason=None, reset_totp=0):
    _bench_only("recovery.start")
    owner = owner_account()
    if not owner or owner == "UNRESOLVED":
        frappe.throw(_("[RECOVERY] No owner account is designated."), frappe.ValidationError)
    if len(cstr(reason).strip()) < 10:
        frappe.throw(_("[RECOVERY] Give the reason (at least 10 characters)."), frappe.ValidationError)
    if not _stored():
        frappe.throw(_("[RECOVERY] No second-person recovery code is set (set_second_person_secret)."), frappe.ValidationError)
    waiting = frappe.db.sql("select name from `tabPARIS Owner Recovery` where status='Waiting' for update")
    if waiting:
        _refuse(waiting[0][0], "start refused: a recovery is already waiting", _("[RECOVERY] A recovery is already waiting: {0}.").format(waiting[0][0]))
    now, nb = now_datetime(), clock.ts() + delay_seconds()          # review E RE-1: the delay is real time (epoch, UTC); not_before is the value shown, in PARIS time
    doc = frappe.get_doc({"doctype": DOCTYPE, "status": "Waiting", "owner_account": owner, "reason": cstr(reason).strip()[:500], "reset_totp": 1 if cint(reset_totp) else 0,
                          "requested_at": now, "not_before": clock.from_ts(nb), "not_before_ts": nb, "os_user": _os_user(), "failed_attempts": 0})
    doc.flags.paris_recovery_write = True
    doc.flags.ignore_permissions = True
    doc.insert()
    _row(doc.name, "started", details={"owner": owner, "not_before": str(doc.not_before), "delay_seconds": delay_seconds(), "reset_totp": doc.reset_totp, "alert": "owner and second person"})
    _alert_owner(owner, doc.name, f"PARIS: a recovery of your account was started from the server; it can complete after {doc.not_before}. If you did not ask for it, "
                 "cancel it now (desk, with your code and passkey).")
    frappe.db.commit()  # nosemgrep: a bench command commits its own work
    return {"recovery": doc.name, "not_before": str(doc.not_before), "delay_seconds": delay_seconds()}


def _alert_owner(owner, name, subject):
    """review D RD-4 (D-064, design D-058 b.5): the owner is told at once in his desk (Notification Log, shown on every page) and a row records that he was."""
    try:
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "document_type": DOCTYPE, "document_name": name,
                            "subject": frappe.utils.escape_html(subject)[:140], "email_content": frappe.utils.escape_html(subject)})
        n.flags.ignore_permissions = True
        n.insert()
        _row(name, "owner alerted", details={"alert": "desk notification", "notification": n.name, "owner": owner})
    except Exception as exc:  # noqa: BLE001  (the recovery row above is the record; a failed alert is recorded too)
        _row(name, "owner alert failed", outcome="refused", details={"alert": "desk notification", "error": str(exc)[:200]})


def _lock(name):
    rows = frappe.db.sql("select name, status, not_before, not_before_ts, failed_attempts, owner_account, reset_totp from `tabPARIS Owner Recovery` where name=%s for update", (name,), as_dict=True)
    return rows[0] if rows else None


def _set(name, **values):
    doc = frappe.get_doc(DOCTYPE, name)
    doc.update(values)
    doc.flags.paris_recovery_write = True
    doc.flags.ignore_permissions = True
    doc.save()


def revoke_everything(user, reset_totp=False):
    """Every device, session, token, API key, pending step-up record, proof nonce and owner-job proof of the owner. Used by complete (and nothing else)."""
    from paris_erp import stepup

    out = {}
    kids = frappe.get_all("PARIS Owner Device", filters={"user": user, "status": "Active"}, pluck="name", ignore_permissions=True)
    for kid in kids:
        frappe.db.set_value("PARIS Owner Device", kid, {"status": "Revoked", "revoked_at": now_datetime()})
    out["devices revoked"] = len(kids)
    frappe.local.paris_devices = None
    from frappe.sessions import clear_sessions

    before = frappe.db.sql("select count(*) from `tabSessions` where user=%s", (user,))[0][0]
    clear_sessions(user=user, keep_current=False, force=True)
    out["sessions ended"] = before
    if frappe.db.table_exists("OAuth Bearer Token"):
        out["oauth tokens revoked"] = len(frappe.get_all("OAuth Bearer Token", filters={"user": user, "status": "Active"}, pluck="name", ignore_permissions=True))
        frappe.db.sql("update `tabOAuth Bearer Token` set status='Revoked' where user=%s", (user,))
    if frappe.db.table_exists("OAuth Authorization Code"):
        frappe.db.sql("delete from `tabOAuth Authorization Code` where user=%s", (user,))
    had_key = bool(frappe.db.get_value("User", user, "api_key"))
    frappe.db.set_value("User", user, "api_key", None, update_modified=False)
    frappe.db.sql("delete from `__Auth` where doctype='User' and name=%s and fieldname='api_secret'", (user,))
    out["api key removed"] = had_key
    for prefix in ("paris_stepup_at:", "paris_stepup_ticket:", "paris_proof_nonce2:", "paris_jobproof:", "paris_stepup_failn_sid:"):
        frappe.cache.delete_keys(prefix)
    frappe.cache.delete(stepup._failkey(user))
    frappe.cache.delete(stepup._window_key())          # D-058 (OD-A2-3): no first-device window survives a recovery; the server opens a new one on purpose
    out["pending step-up records, nonces and job proofs"] = "deleted"
    if reset_totp:
        from frappe.twofactor import clear_default

        clear_default(user + "_otpsecret")
        clear_default(user + "_otplogin")
        out["authenticator secret"] = "cleared"
    return out


def complete(recovery=None, second_person_secret=None):
    _bench_only("recovery.complete")
    rec = _lock(cstr(recovery))
    if not rec:
        frappe.throw(_("[RECOVERY] No such recovery."), frappe.ValidationError)
    if rec.status != "Waiting":
        _refuse(rec.name, f"complete refused: status {rec.status}", _("[RECOVERY] This recovery is {0}.").format(rec.status))
    if clock.ts() < (clock.row_ts(rec, "not_before") or float("inf")):
        _refuse(rec.name, "complete refused: the delay is not over", _("[RECOVERY] Not before {0}.").format(rec.not_before), {"not_before": str(rec.not_before)})
    stored = _stored()
    if not stored or not _check(second_person_secret, stored):
        n = cint(rec.failed_attempts) + 1
        _set(rec.name, failed_attempts=n, **({"status": "Locked", "closed_at": now_datetime(), "closed_by": "bench (wrong codes)", "outcome": "locked after wrong codes"} if n >= MAX_WRONG else {}))
        _refuse(rec.name, "complete refused: wrong or already used code" + (" - recovery locked" if n >= MAX_WRONG else ""), _("[RECOVERY] The code is wrong or was already used."),
                {"wrong_codes": n, "locked": n >= MAX_WRONG})
    if not same_owner(rec.owner_account):
        _refuse(rec.name, "complete refused: the designated owner changed", _("[RECOVERY] The designated owner changed since the recovery started."))
    # review D RD-5 (D-064): the claim comes BEFORE any work and is committed while the row lock is held: the code is deleted (single use) and the row is
    # Completed in one transaction. A second completion waits on the lock, then finds Completed and is refused without touching the row; Frappe's session
    # clean-up in revoke_everything commits on its own, so nothing after the claim can leave the recovery half done and Waiting.
    frappe.db.sql("update `tabPARIS Owner Recovery` set status='Completed', closed_at=%s, closed_by=%s, outcome=%s where name=%s and status='Waiting'",
                            (now_datetime(), f"bench ({_os_user()})", "revoking", rec.name))
    if not frappe.db.sql("select row_count()")[0][0]:
        _refuse(rec.name, "complete refused: already completed", _("[RECOVERY] This recovery is {0}.").format("Completed"))
    _store(None)                                     # single use: a used code can never be used again
    frappe.db.commit()  # nosemgrep: the claim (status Completed + code deleted) is one transaction, before any revocation
    try:
        done = revoke_everything(rec.owner_account, bool(cint(rec.reset_totp)))
    except Exception as exc:
        frappe.db.rollback()
        _row(rec.name, "completed: revocation failed (run stepup.revoke_all_devices from the bench)", outcome="refused", details={"error": str(exc)[:300]})
        frappe.db.commit()  # nosemgrep: the record of the failure survives
        raise
    frappe.db.set_value(DOCTYPE, rec.name, "outcome", frappe.as_json(done)[:1000], update_modified=False)
    _row(rec.name, "completed", details={"revoked": done, "code": "used and deleted"})
    _alert_owner(rec.owner_account, rec.name, "PARIS: the recovery of your account was completed; every old device and session was revoked.")
    frappe.db.commit()  # nosemgrep: a bench command commits its own work
    return {"recovery": rec.name, "status": "Completed", "revoked": done}


def same_owner(user):
    from paris_erp.owner import same_user

    return bool(user) and same_user(user, owner_account())


def _cancel(name, by):
    rec = _lock(cstr(name))
    if not rec:
        frappe.throw(_("[RECOVERY] No such recovery."), frappe.ValidationError)
    if rec.status != "Waiting":
        _refuse(rec.name, f"cancel refused: status {rec.status}", _("[RECOVERY] This recovery is {0}.").format(rec.status))
    _set(rec.name, status="Cancelled", closed_at=now_datetime(), closed_by=by, outcome="cancelled")
    _row(rec.name, "cancelled", details={"by": by})
    frappe.db.commit()  # nosemgrep: the cancellation and its row are kept together
    return {"recovery": rec.name, "status": "Cancelled"}


@frappe.whitelist(methods=["POST"])
def cancel(recovery=None):
    """The owner stops a recovery he did not ask for: his own cookie session, with his code (and his device once he has one). Refused for everybody else, in every mode."""
    frappe.has_permission(SETTINGS, "read", throw=True)
    from paris_erp import access_control as AC

    if AC.mode() != "enforce" and not AC._owner_himself():
        AC._refuse_direct("AC-OWNER-RECOVERY", "cancel owner recovery", None)
    if not AC.require_owner("cancel owner recovery", None, "AC-OWNER-RECOVERY"):
        AC._refuse_direct("AC-OWNER-RECOVERY", "cancel owner recovery", None)
    return _cancel(recovery, f"owner ({frappe.session.user})")


def cancel_bench(recovery=None, reason=None):
    _bench_only("recovery.cancel_bench")
    return _cancel(recovery, f"bench ({_os_user()}): {cstr(reason)[:120]}")


# review C RC_R01: the recovery documents (who asked, why, when, the status) are read by the owner alone (and by Administrator, held by the owner, D-059). No list,
# report or form shows them to another System Manager.
def _reader(user):
    from paris_erp.owner import is_owner

    user = user or frappe.session.user
    return user == "Administrator" or is_owner(user)


def query_conditions(user=None, doctype=None):
    return "" if _reader(user) else "1=0"


def has_permission(doc, ptype=None, user=None, **kwargs):
    return bool(_reader(user))

