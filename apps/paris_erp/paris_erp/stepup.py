"""D-047 WP3b (OD-7): the step-up second factor ("sudo") for the owner's security actions.

With `access_guard_mode = enforce` and an owner designated, every change the owner makes to who may do what (users, roles, profiles, permissions, sensitive shares, passwords /
keys / 2FA of others, the owner designation) is refused unless the owner entered a code of his authenticator app in THIS session in the last ten minutes. The control is the
server check (access_control.decide / require_owner / limits); the dialog in public/js/paris_stepup.js only helps a person to answer it.

What is stored, and where (Redis cache, keyed by the session id, so it is per SESSION and not per user):
  paris_stepup_at:<sid>      {user, at, fp}       written only after a valid code; fp = sha256 of the client address and the client string (a copy of the cookie used from
                                                  another client does not inherit it); valid for `window()` seconds (600; the site config may make it SHORTER, never longer)
  paris_stepup_ticket:<sid>  {user, at, fp, purpose}   single use, `ticket_ttl()` seconds (120): the code that lowers the access guard mode from the desk
  paris_stepup_used:<user>:<step>   the 30-second step of a code that was accepted: the same code is not accepted twice (replay)
  paris_stepup_fail:<user>   wrong codes of the last ten minutes: five lock the step-up (the bench clears it: reset_attempts)

The code is checked against the secret Frappe already holds for the owner's own two-factor login (`<user>_otpsecret`). A secret is NEVER made here: an owner without one is told
to set up a device (or to use the bench, docs/PARIS_WP3_ROLLBACK.md). Only a cookie session of the owner can verify: not Administrator, not a System Manager, not an API token.
The code itself is never written to the log or the cache."""
import hashlib
import hmac
import json
import re
import time

import frappe
from frappe import _
from frappe.utils import cint, cstr

from paris_erp import audit_log
from paris_erp.owner import is_owner, owner_account, same_user

WINDOW, TICKET = 600, 120
MAX_FAILS, FAIL_SECONDS, USED_SECONDS = 5, 600, 180
PURPOSES = ("lower_mode",)
SETTINGS = "PARIS Settings"


def _conf_seconds(name, cap):
    """site_config.json is read from the file (Frappe keeps frappe.conf per worker): the value may SHORTEN the time, never go over the cap."""
    value = None
    try:
        with open(frappe.get_site_path("site_config.json")) as fh:
            value = json.load(fh).get(name)
    except Exception:  # noqa: BLE001
        pass
    n = cint(value)
    return min(cap, n) if n >= 1 else cap


def window():
    return _conf_seconds("paris_stepup_window", WINDOW)


def ticket_ttl():
    return _conf_seconds("paris_stepup_ticket", TICKET)


def required():
    """PARIS Settings.stepup_required (default 1); only the bench can lower it (set_stepup_required)."""
    try:
        v = frappe.db.get_single_value(SETTINGS, "stepup_required")
    except Exception:  # noqa: BLE001
        return True
    return v is None or v == "" or cint(v) == 1


def fingerprint():
    ip = cstr(getattr(frappe.local, "request_ip", "") or "")
    ua = cstr(frappe.get_request_header("User-Agent") or "") if getattr(frappe.local, "request", None) else ""
    return hashlib.sha256(f"{ip}|{ua}".encode()).hexdigest()[:32]


def _sid():
    return cstr(getattr(frappe.session, "sid", "") or "")


def _record(kind):
    sid = _sid()
    if not sid or sid == "Guest" or audit_log.auth_method() != "cookie":
        return None                       # a token, Basic or OAuth request has no session of its own: it can never hold a step-up
    return frappe.cache.get_value(f"paris_stepup_{kind}:{sid}", use_local_cache=False)


def _valid(rec, seconds):
    return bool(rec) and rec.get("user") == frappe.session.user and rec.get("fp") == fingerprint() and 0 <= time.time() - float(rec.get("at") or 0) <= seconds


def fresh():
    """True when THIS session entered a valid code in the last `window()` seconds (from this client)."""
    return _valid(_record("at"), window())


def needed():
    """The owner's security actions must be refused for want of a code: enforce mode, an owner designated, the setting on, and no fresh code in this session."""
    from paris_erp import access_control as AC

    return AC.mode() == "enforce" and bool(owner_account()) and required() and not fresh()


def consume_ticket(purpose):
    """The single-use code of one purpose (lowering the mode): True once, then False. It is deleted whether or not it is still good."""
    sid = _sid()
    rec = _record("ticket")
    if sid:
        frappe.cache.delete_value(f"paris_stepup_ticket:{sid}")
    return bool(rec) and rec.get("purpose") == purpose and _valid(rec, ticket_ttl())


def message(purpose=None):
    tag = "[STEP_UP_REQUIRED" + (":" + purpose if purpose else "") + "]"
    if purpose:
        return _("{0} Lowering the access guard mode needs a code of your authenticator app entered for this action alone, and a written reason.").format(tag)
    return _("{0} Enter the code of your authenticator app (it stays valid for ten minutes in this session).").format(tag)


def _secret(user):
    """The owner's TOTP secret as Frappe stores it; None when he has none. Never created here (frappe.twofactor.get_otpsecret_for_ would create one)."""
    from frappe.twofactor import get_default          # Frappe keeps the secrets under the defaults parent __2fa; this reads, it never creates
    from frappe.utils.password import decrypt

    raw = get_default(user + "_otpsecret")
    if not raw:
        return None
    try:
        return decrypt(raw, key=f"{user}.otpsecret")
    except Exception:  # noqa: BLE001
        return None


def _step_of(secret, otp):
    """The 30-second step the code belongs to (this one or a neighbour), or None."""
    import pyotp

    if not re.fullmatch(r"\d{6}", otp or ""):
        return None
    totp, now = pyotp.TOTP(secret), int(time.time())
    for off in (0, -1, 1):
        if hmac.compare_digest(totp.at(now + off * 30), otp):
            return now // 30 + off
    return None


def _fails(user):
    return cint(frappe.cache.get_value(f"paris_stepup_fail:{user}", use_local_cache=False))


def _row(event, outcome, reason, details=None, deferred=False):
    fn = audit_log.defer if deferred else audit_log.log
    shown = dict(details or {})
    kw = dict(reason=reason, branch="(access control)", details=dict({"control": "step-up", "request": audit_log.route(), "before": {"step_up": "not verified in this session"},
                                                                   "after": {"step_up": "verified" if outcome == "allowed" else "refused"}}, **shown))
    if deferred:
        fn(event, "User", frappe.session.user, extra=dict(sensitivity="owner", rule="AC-STEPUP", route=audit_log.route(), outcome=outcome, target_doctype="User",
                                                          target_name=frappe.session.user, target_user=frappe.session.user), **kw)
    else:
        fn(event, "User", frappe.session.user, sensitivity="owner", rule="AC-STEPUP", outcome=outcome, **kw)


def _refuse(code, text, reason, details=None):
    _row("stepup_refused", "refused", reason, dict(details or {}, refused=code), deferred=True)
    frappe.local.message_log = []
    from paris_erp.access_control import AccessRefused

    frappe.throw(text, AccessRefused)


@frappe.whitelist(methods=["POST"])
def verify(otp=None, purpose=None):
    """The owner's code. `purpose="lower_mode"` makes the single-use ticket that lowering the access guard mode from the desk needs (a code is needed for it even when the ten
    minutes are still running)."""
    frappe.has_permission(SETTINGS, "read", throw=True)
    from paris_erp import access_control as AC

    user = frappe.session.user
    if not (is_owner(user) and audit_log.auth_method() == "cookie" and not audit_log.impersonator() and owner_account() and same_user(user, owner_account())):
        AC._refuse_direct("AC-STEPUP", "step-up verification", why="only the designated owner, signed in with his own session")
    if purpose not in (None, "") and purpose not in PURPOSES:
        frappe.throw(_("[BAD_PAYLOAD] unknown purpose"), frappe.ValidationError)
    secret = _secret(user)
    if not secret:
        _refuse("no_device", _("[STEP_UP_NO_DEVICE] No authenticator app is set up for this account. Set one up in your user settings, or use the server (bench) path of docs/PARIS_WP3_ROLLBACK.md."),
                "step-up refused: the owner has no second-factor secret")
    if _fails(user) >= MAX_FAILS:
        _refuse("locked", _("[STEP_UP_LOCKED] Too many wrong codes. Try again in ten minutes, or ask for the server (bench) path of docs/PARIS_WP3_ROLLBACK.md."),
                "step-up refused: five wrong codes in ten minutes")
    step = _step_of(secret, cstr(otp).strip())
    used_key = f"paris_stepup_used:{user}:{step}"
    if step is None or frappe.cache.get_value(used_key, use_local_cache=False):
        frappe.cache.set_value(f"paris_stepup_fail:{user}", _fails(user) + 1, expires_in_sec=FAIL_SECONDS)
        _refuse("bad_code", _("[STEP_UP_BAD_CODE] The code is wrong, old or already used."), "step-up refused: wrong, old or replayed code", {"wrong_codes_in_a_row": _fails(user)})
    frappe.cache.set_value(used_key, 1, expires_in_sec=USED_SECONDS)
    frappe.cache.delete_value(f"paris_stepup_fail:{user}")
    sid = _sid()
    rec = {"user": user, "at": time.time(), "fp": fingerprint()}
    frappe.cache.set_value(f"paris_stepup_at:{sid}", rec, expires_in_sec=window() + 5)
    if purpose:
        frappe.cache.set_value(f"paris_stepup_ticket:{sid}", dict(rec, purpose=purpose), expires_in_sec=ticket_ttl() + 5)
    _row("stepup_verified", "allowed", "step-up: a valid code was entered" + (f" for {purpose}" if purpose else ""),
         {"purpose": purpose or "security actions", "valid_seconds": window(), "ticket_seconds": ticket_ttl() if purpose else None})
    frappe.db.commit()  # nosemgrep: the record of a verified step-up is kept with the request
    return {"ok": True, "valid_seconds": window(), "purpose": purpose or None}


def reset_attempts(user):
    """Bench only: clears the wrong-code lock of one account (an attacker's wrong codes lock the owner's step-up for ten minutes; the bench is the way out)."""
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("reset_attempts is for the bench console only")
    frappe.cache.delete_value(f"paris_stepup_fail:{user}")
    return {"user": user, "cleared": True}


def set_stepup_required(value, reason=None):
    """Bench only (the rollback of WP3b): `bench --site <site> execute paris_erp.stepup.set_stepup_required --kwargs "{'value': 0, 'reason': '...'}"`. Logged with the OS user.
    The desk refuses every change of this field (limits.validate_settings)."""
    import getpass
    import os

    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("set_stepup_required is for the bench console only")
    old = 1 if frappe.db.get_single_value(SETTINGS, "stepup_required") in (None, "") else cint(frappe.db.get_single_value(SETTINGS, "stepup_required"))
    new = 1 if cint(value) else 0
    frappe.db.set_single_value(SETTINGS, "stepup_required", new)
    try:
        os_user = getpass.getuser()
    except Exception:  # noqa: BLE001
        os_user = os.environ.get("USER") or "unknown"
    audit_log.log("access_mode_change", SETTINGS, SETTINGS, reason=reason or f"stepup_required set to {new} from the bench console", branch="(access control)",
                  details={"control": "step-up setting", "os_user": os_user, "lowered": bool(old and not new), "before": {"stepup_required": old}, "after": {"stepup_required": new}},
                  sensitivity="owner", outcome="allowed", rule="AC-STEPUP", route="bench")
    frappe.db.commit()  # nosemgrep: a bench command commits its own work
    return {"stepup_required": new, "was": old, "os_user": os_user}
