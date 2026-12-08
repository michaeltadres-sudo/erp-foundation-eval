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
import secrets
import time

import frappe
from frappe import _
from frappe.utils import cint, cstr

from paris_erp import audit_log
from paris_erp.owner import is_owner, owner_account, same_user

WINDOW, TICKET = 300, 120      # D-052: five minutes (was ten); the site config may only shorten it
MAX_FAILS, FAIL_SECONDS, USED_SECONDS = 5, 600, 180
PURPOSES = ("lower_mode",)
PROOF_HEADER = "X-Paris-Proof"
PROOF_SKEW, MAX_DEVICES = 120, 5
DEVICE = "PARIS Owner Device"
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


# ---------------------------------------------------------------------------------------------------------------- D-058 (OD-A2-3): mandatory binding (flag, OFF) and the first-device window
FIRST_WINDOW = 900                     # 15 minutes at most; the site config key paris_first_device_window_seconds may only shorten it
WINDOW_KEY = "paris_first_device_window"


def _conf_raw(name):
    try:
        with open(frappe.get_site_path("site_config.json")) as fh:
            return json.load(fh).get(name)
    except Exception:  # noqa: BLE001
        return None


def binding_required():
    """D-065 (Michael, 4 Dec 2026): mandatory device binding is ON - by code, not by a file. Nothing of the owner's security path works without his registered passkey (no
    code-only step-up, ever: before the first device, after a recovery, after revoke-all); the first device is registered only inside a one-time first-device window opened from
    the bench, with its enrolment code. It is OFF only while an emergency request 'binding_off' approved by the owner or the emergency approver with his passkey is active
    (D-066, at most four hours). The old site config key paris_device_binding_required is not read for the effect; its presence is an out-of-band change (emergency.check_drift)."""
    cached = getattr(frappe.local, "paris_binding", None)
    if cached is not None:
        return cached
    from paris_erp import emergency

    try:
        emergency.check_drift()
        on = not emergency.active("binding_off")
    except Exception:  # noqa: BLE001  (a fault never lowers it)
        on = True
    frappe.local.paris_binding = on
    return on


ENROL_REQUIRED_KEY = "paris_device_enrolment_required"


def enrolment_required(user=None):
    """D-062 / D-064 #7 (coordinator 4 Dec): an owner whose device keys were retired (WebCrypto) does NOT fall back to the code-only path: until he enrols a passkey
    through the first-device path (bench window + one-time enrolment code + his own session + his code) every sensitive action is refused. True while the owner has an
    ACTIVE WebCrypto key or the retirement marked him; cleared by his passkey enrolment. An owner who never had a device keeps the opt-in path (flag OFF)."""
    user = user or owner_account()
    if not user:
        return False
    if same_user(cstr(frappe.db.get_default(ENROL_REQUIRED_KEY) or ""), user):
        return True
    return bool(frappe.db.exists(DEVICE, {"user": user, "status": "Active", "key_type": ["!=", "webauthn"]}))


def device_needed():
    """No code-only path: mandatory binding is on (bench flag) or the owner must enrol a passkey after his WebCrypto keys were retired."""
    return binding_required() or enrolment_required()


def _mark_enrolment_required(user, kids):
    frappe.db.set_default(ENROL_REQUIRED_KEY, user)
    audit_log.log("device_enrolment_required", DEVICE, user, reason="D-062: the owner's WebCrypto keys were retired; every sensitive action waits for a passkey enrolled "
                  "through the first-device path (bench window + enrolment code)", branch="(access control)", sensitivity="owner", outcome="allowed", rule="AC-FIRST-DEVICE",
                  route="migrate" if not getattr(frappe.local, "request", None) else audit_log.route(),
                  details={"control": "device binding", "retired": kids, "before": {"code_only": False}, "after": {"enrolment_required": True}})
    try:
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "document_type": DEVICE, "document_name": kids[0] if kids else None,
                            "subject": _("PARIS: your browser device keys were retired. Register a passkey: ask for a first-device window and its enrolment code on the server.")})
        n.flags.ignore_permissions = True
        n.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp enrolment notification", message=cstr(exc)[:300])


def _clear_enrolment_required(user, kid):
    if same_user(cstr(frappe.db.get_default(ENROL_REQUIRED_KEY) or ""), user):
        frappe.db.set_default(ENROL_REQUIRED_KEY, "")
        audit_log.log("device_enrolment_required", DEVICE, kid, reason="D-062: the owner enrolled a passkey through the first-device path; sensitive actions need it from now on",
                      branch="(access control)", sensitivity="owner", outcome="allowed", rule="AC-FIRST-DEVICE",
                      details={"control": "device binding", "kid": kid, "before": {"enrolment_required": True}, "after": {"enrolment_required": False}})


def first_device_window_seconds():
    return _conf_seconds("paris_first_device_window_seconds", FIRST_WINDOW)


def _window_key():
    return frappe.cache.make_key(WINDOW_KEY)


def _window_rec():
    raw = frappe.cache.get(_window_key())
    if not raw:
        return None
    try:
        rec = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    except ValueError:
        return None
    return rec if time.time() <= float(rec.get("until") or 0) else None


def first_device_window_state():
    """Bench: whether a first-device window is open, until when, for which addresses (never a secret)."""
    rec = _window_rec()
    last = frappe.cache.get(frappe.cache.make_key(LAST_ENROLMENT_KEY))
    try:
        last = json.loads(last.decode() if isinstance(last, bytes) else last) if last else None
    except ValueError:
        last = None
    return {"open": bool(rec), "until": rec.get("until") if rec else None, "ips": rec.get("ips") if rec else None, "binding_required": binding_required(), "enrolment_required": enrolment_required(),
            "enrolment_failures": cint(frappe.cache.get(_enrol_fail_key()) or 0) if rec else None, "last_enrolment": last}


# review C RC-4: inside a window a stolen cookie and one phished code are not enough: the registration also needs the ONE-TIME ENROLMENT CODE that the bench command
# opening the window prints on the server console (the owner reads it there or is told it by whoever ran the command, and types it on the device he enrols). Three wrong or
# missing enrolment codes close the window. Every enrolment is an owner-sensitivity row and a notification in the owner's desk at once.
ENROL_MAX_FAILS = 3
LAST_ENROLMENT_KEY = "paris_first_device_last_enrolment"
ENROL_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _enrol_fail_key():
    return frappe.cache.make_key("paris_first_device_enrol_fails")


def _enrol_hash(code):
    norm = "".join(ch for ch in cstr(code).upper() if ch.isalnum())
    return hashlib.sha256(f"paris-enrol|{norm}".encode()).hexdigest()


def _new_enrolment_code():
    raw = "".join(secrets.choice(ENROL_ALPHABET) for _i in range(16))          # 16 x 5 bits = 80 bits, typed on a phone as four groups of four
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))


def _check_enrolment(rec, enrolment_code):
    """After the owner's code is judged: the window's one-time enrolment code. A wrong or missing one is counted; the third closes the window."""
    if rec.get("enrol") and secrets.compare_digest(rec["enrol"], _enrol_hash(enrolment_code)) and cstr(enrolment_code).strip():
        return
    n = cint(frappe.cache.eval(COUNT_SCRIPT, 1, _enrol_fail_key(), FIRST_WINDOW + 60))
    if n >= ENROL_MAX_FAILS:
        frappe.cache.delete(_window_key())
        _window_row("closed", f"{n} wrong or missing enrolment codes", {"ip": cstr(getattr(frappe.local, "request_ip", "") or "")}, outcome="refused")
        frappe.db.commit()  # nosemgrep: the closing of the window must survive the refusal
    _refuse("first_device_window", _("[FIRST_DEVICE_WINDOW] The one-time enrolment code printed by the server when it opened the window is missing or wrong."),
            "device registration refused: wrong or missing first-device enrolment code", {"enrolment_failures": n, "window_closed": n >= ENROL_MAX_FAILS})


def _alert_enrolment(user, kid, label, key_type):
    """The owner is told at once: an owner-sensitivity row (exceptions digest) and a notification in his desk; the window state shows the last enrolment."""
    info = {"kid": kid, "label": cstr(label)[:80], "key_type": key_type, "ip": cstr(getattr(frappe.local, "request_ip", "") or ""),
            "user_agent": cstr(frappe.get_request_header("User-Agent") or "")[:160] if getattr(frappe.local, "request", None) else "", "at": cstr(frappe.utils.now_datetime())}
    frappe.cache.set(frappe.cache.make_key(LAST_ENROLMENT_KEY), json.dumps(info), ex=30 * 86400)
    audit_log.log("first_device_enrolled", DEVICE, kid, reason=f"first device enrolled in a first-device window: {info['label'] or kid} from {info['ip']}", branch="(access control)",
                  details=dict({"control": "device binding", "before": {"devices": 0}, "after": {"devices": 1}}, **info), sensitivity="owner", outcome="allowed", rule="AC-FIRST-DEVICE")
    try:
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "document_type": DEVICE, "document_name": kid,
                            "subject": _("A first device was enrolled for your account ({0}, from {1}). If this was not you, ask for revoke_all_devices on the server now.").format(
                                frappe.utils.escape_html(info["label"] or kid), frappe.utils.escape_html(info["ip"]))})
        n.flags.ignore_permissions = True
        n.insert()
    except Exception as exc:  # noqa: BLE001  (the row above is the record; the desk notification is a courtesy)
        frappe.log_error(title="paris_erp first-device notification", message=cstr(exc)[:300])


def _bench_only(name):
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError(f"{name} is for the bench console only")


def _os_user():
    import getpass
    import os

    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return os.environ.get("USER") or "unknown"


def _window_row(step, reason, details=None, outcome="allowed"):
    audit_log.log("first_device_window", DEVICE, owner_account() or "(none)", reason=f"first-device window {step}: {reason}", branch="(access control)", sensitivity="owner",
                  outcome=outcome, rule="AC-FIRST-DEVICE", route="bench" if not getattr(frappe.local, "request", None) else audit_log.route(),
                  details=dict({"control": "device binding", "step": step, "binding_required": binding_required(), "before": {"window": step != "opened"},
                                "after": {"window": step == "opened"}}, **(details or {})))


def open_first_device_window(reason=None, ips=None):
    """Bench only: `bench --site <site> execute paris_erp.stepup.open_first_device_window --kwargs "{'reason': '...'}"`. One window, at most 15 minutes, used by ONE registration
    of the owner (his own cookie session and his code: the window is not the protection, it only allows the first registration to happen at all). `ips` (optional list) is an
    EXTRA layer: the registering request must then come from one of them. Refused while the owner has an active device (new devices are approved from an enrolled one)."""
    _bench_only("open_first_device_window")
    if not owner_account():
        frappe.throw(_("[FIRST_DEVICE_WINDOW] No owner account is designated."), frappe.ValidationError)
    if len(cstr(reason).strip()) < 10:
        frappe.throw(_("[FIRST_DEVICE_WINDOW] Give the reason (at least 10 characters)."), frappe.ValidationError)
    if bound():
        frappe.throw(_("[FIRST_DEVICE_WINDOW] The owner already has an active device: a new device is approved from it (or revoke_all_devices first)."), frappe.ValidationError)
    secs = first_device_window_seconds()
    ips = [cstr(x).strip() for x in (ips or []) if cstr(x).strip()]
    enrol = _new_enrolment_code()
    rec = {"at": time.time(), "until": time.time() + secs, "ips": ips, "by": _os_user(), "enrol": _enrol_hash(enrol)}
    frappe.cache.delete(_enrol_fail_key())
    frappe.cache.set(_window_key(), json.dumps(rec), ex=secs + 1)
    _window_row("opened", cstr(reason).strip(), {"seconds": secs, "ips": ips, "os_user": rec["by"], "enrolment_code": "printed once on the console, stored as a hash"})
    frappe.db.commit()  # nosemgrep: a bench command commits its own work
    out = first_device_window_state()
    out["enrolment_code"] = enrol            # printed ONCE by bench execute; never stored in clear, never shown again
    return out


def close_first_device_window(reason=None):
    """Bench only: closes an open first-device window (logged when one was open)."""
    _bench_only("close_first_device_window")
    return _close_window(cstr(reason).strip() or "closed from the bench console")


def _close_window(reason):
    was = bool(_window_rec())
    frappe.cache.delete(_window_key())
    if was:
        _window_row("closed", reason, {"os_user": _os_user()})
        frappe.db.commit()  # nosemgrep: a bench command commits its own work
    return {"was_open": was}


def set_binding_required(value, reason=None, duration_seconds=None, wait_seconds=None):
    """Bench only. D-065 / D-066: ON (value 1) acts at once and ends an active lowering; OFF (value 0) is an emergency REQUEST that acts only after the owner or the emergency
    approver approves it with his passkey, for at most four hours (paris_erp.emergency)."""
    _bench_only("set_binding_required")
    from paris_erp import emergency

    old = binding_required()
    out = emergency.switch("binding_off", cint(value) != 1, reason=reason or f"mandatory device binding {'on' if cint(value) == 1 else 'off'} from the bench console",
                           duration_seconds=duration_seconds, wait_seconds=wait_seconds, before={"binding_required": old}, after={"binding_required": cint(value) == 1})
    frappe.local.paris_binding = None
    out["binding_required"] = binding_required()
    return out


def _first_device_gate():
    """Binding ON and no device yet: the registration needs an open first-device window (and, when the window names addresses, one of them)."""
    rec = _window_rec()
    if not rec:
        _refuse("first_device_window", _("[FIRST_DEVICE_WINDOW] Mandatory device binding is on and no first-device window is open: the server opens one (docs/PARIS_WP3_ROLLBACK.md)."),
                "device registration refused: no first-device window is open")
    ips = rec.get("ips") or []
    ip = cstr(getattr(frappe.local, "request_ip", "") or "")
    if ips and ip not in ips:
        _refuse("first_device_window", _("[FIRST_DEVICE_WINDOW] This first-device window is for another address."),
                "device registration refused: the first-device window is for another address", {"ip": ip})
    return rec


def _use_window(kid):
    """The window is used ONCE: consumed atomically just before the device is stored (two registrations racing: one wins)."""
    raw = frappe.cache.eval(CONSUME_SCRIPT, 1, _window_key())
    if not raw:
        _refuse("first_device_window", _("[FIRST_DEVICE_WINDOW] The first-device window was used or has closed."), "device registration refused: the first-device window was used or closed")
    _window_row("used", f"device {kid}", {"kid": kid})


def ticket_ttl():
    return _conf_seconds("paris_stepup_ticket", TICKET)


def required():
    """PARIS Settings.stepup_required (default 1); only the bench can lower it (set_stepup_required). Read raw: exactly the row "0" switches it off (D-051)."""
    from paris_erp import settings_read

    return settings_read.stepup_required()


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
    """True when THIS session entered a valid code in the last `window()` seconds (from this client) and, once the owner has a registered device (D-052 RA-13), this very request
    is signed by the device key that was used when the code was entered."""
    rec = _record("at")
    if not _valid(rec, window()):
        return False
    if bound():
        kid = proof_kid()
        return bool(kid) and rec.get("kid") == kid
    return not device_needed()          # D-058 (OD-A2-3): binding ON and no device: no step-up at all (a code alone never suffices)


def state():
    """Why `fresh()` is False, for the refusal row (no secret in it): whether a code record exists for this session, its age, whether the client matches, whether devices are registered."""
    try:
        rec = _record("at")
        return {"record": bool(rec), "age": (round(time.time() - float(rec.get("at") or 0), 1) if rec else None), "user_ok": bool(rec) and rec.get("user") == frappe.session.user,
                "fp_ok": bool(rec) and rec.get("fp") == fingerprint(), "bound": bool(bound()), "window": window(), "auth_method": audit_log.auth_method()}
    except Exception as e:  # noqa: BLE001
        return {"state": f"fault {e!r}"[:120]}


def needed():
    """The owner's security actions must be refused for want of a code: enforce mode, an owner designated, the setting on, and no fresh code in this session."""
    from paris_erp import access_control as AC

    if not AC.owner_guard._console():
        AC._inject("stepup")
    return AC.mode() == "enforce" and bool(owner_account()) and required() and not fresh()


def consume_ticket(purpose):
    """The single-use code of one purpose (lowering the mode): True once, then False. It is deleted whether or not it is still good."""
    sid = _sid()
    rec = _record("ticket")
    if sid:
        frappe.cache.delete_value(f"paris_stepup_ticket:{sid}")
    ok = bool(rec) and rec.get("purpose") == purpose and _valid(rec, ticket_ttl())
    if ok and (bound() or device_needed()):
        kid = proof_kid()
        ok = bool(kid) and rec.get("kid") == kid
    return ok


def message(purpose=None):
    tag = "[STEP_UP_REQUIRED" + (":" + purpose if purpose else "") + "]"
    device = (" [DEVICE_PROOF_REQUIRED] This account has a registered device: the request must be signed by it (use the desk on that device, or the server path of docs/PARIS_WP3_ROLLBACK.md)."
              + _nonce_text()) if bound() and not proof_kid() else ""
    if not bound() and device_needed():
        device = " [DEVICE_REQUIRED] Mandatory device binding is on and the owner has no device: the server opens a first-device window (docs/PARIS_WP3_ROLLBACK.md)."
    if purpose:
        return _("{0} Lowering the access guard mode needs a code of your authenticator app entered for this action alone, and a written reason.").format(tag) + device
    return _("{0} Enter the code of your authenticator app (it stays valid for five minutes in this session).").format(tag) + device


# ---------------------------------------------------------------------------------------------------------------- D-052 RA-13: the device key
def _b64u(data):
    import base64

    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64u_decode(text):
    import base64

    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def devices(user=None):
    """{kid: public key (base64 SPKI)} of the ACTIVE devices of the owner. Cached for the request.
    D-062 (RC-3, option B): only PASSKEYS count. A WebCrypto browser key (key_type webcrypto, signed silently by page code) is no device for any sensitive action:
    it is ignored here, its v2 proofs are refused, and no new one is registered."""
    user = user or owner_account()
    cached = getattr(frappe.local, "paris_devices", None)
    if cached is not None and cached[0] and user and same_user(cached[0], user):
        return cached[1]
    out = {}
    if user:
        for r in frappe.get_all(DEVICE, filters={"user": user, "status": "Active", "key_type": "webauthn"}, fields=["name", "public_key"], limit_page_length=0,
                                ignore_permissions=True):
            out[r.name] = r.public_key
    frappe.local.paris_devices = (user, out)
    return out


def _device_user():
    """D-066: whose passkeys sign this request: the designated emergency approver's own, when he is the one signed in; otherwise the owner's."""
    try:
        from paris_erp import emergency

        if emergency.is_approver(frappe.session.user):
            return frappe.session.user
    except Exception:  # noqa: BLE001
        pass
    return owner_account()


def bound():
    """True once the owner has registered at least one device: from then on his step-up and every security request must be signed by a registered device key."""
    return bool(owner_account()) and bool(devices())


def _spki_kid(public_key_b64):
    """(kid, public key object) of a base64 SPKI P-256 public key; ValueError for anything else."""
    import base64
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        der = base64.b64decode(public_key_b64, validate=True)
        pub = serialization.load_der_public_key(der)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("not a public key") from exc
    if not isinstance(pub, ec.EllipticCurvePublicKey) or not isinstance(pub.curve, ec.SECP256R1):
        raise ValueError("not a P-256 public key")
    return hashlib.sha256(der).hexdigest()[:32], pub


def _signature_ok(pub, message_bytes, sig):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    if len(sig) != 64:
        return False
    try:
        pub.verify(encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")), message_bytes, ec.ECDSA(hashes.SHA256()))
        return True
    except InvalidSignature:
        return False


NONCE_TTL, NONCE_BATCH, NONCE_RATE = 120, 10, 600
CONSUME_SCRIPT = """
local v = redis.call('GET', KEYS[1])
if v then redis.call('DEL', KEYS[1]) end
return v
"""


def _sid_hash(sid=None):
    return hashlib.sha256(cstr(sid if sid is not None else _sid()).encode()).hexdigest()[:32]


def _nonce_key(nonce):
    return frappe.cache.make_key(f"paris_proof_nonce2:{nonce}")


def issue_nonce(op=None):
    """D-057 NF-2: a server nonce for the next signed request of THIS cookie session (single use, NONCE_TTL seconds). None outside a cookie session.
    D-058 (OD-A2-2): `op` binds the nonce to ONE operation (the hash of the method, the path with the query and the body of the refused request): a passkey proof is accepted
    only with a nonce bound to the operation it is sent with."""
    sid = _sid()
    if not sid or sid == "Guest" or frappe.session.user in ("", "Guest") or audit_log.auth_method() != "cookie":
        return None
    nonce = secrets.token_urlsafe(24)
    frappe.cache.set(_nonce_key(nonce), json.dumps({"user": frappe.session.user, "sid": _sid_hash(sid), "at": time.time(), "op": op}), ex=NONCE_TTL)
    return nonce


def request_op(request=None):
    """D-058: the operation id of a request = sha256 of METHOD | path?query | sha256(body), first 32 hex characters."""
    request = request or getattr(frappe.local, "request", None)
    if request is None:
        return None
    return hashlib.sha256(f"{request.method.upper()}|{request_target(request)}|{request_body_sha(request)}".encode()).hexdigest()[:32]


@frappe.whitelist(methods=["POST"])
def nonce(count=1, op=None):
    """Server nonces for the owner's device proofs (the owner's own cookie session only). A copied cookie can ask too, but it has no device key to sign with.
    `op` (32 hex characters = sha256 of METHOD | path?query | sha256(body), the operation the client is about to send) binds the nonce to that ONE operation: a
    passkey proof (wa1) is accepted only with a nonce bound to the request it comes with (the desk gets one from the refusal of the request instead)."""
    frappe.has_permission(SETTINGS, "read", throw=True)
    _owner_session_only()
    if op is not None:
        if not re.fullmatch(r"[0-9a-f]{32}", cstr(op)):
            frappe.throw(_("[BAD_PAYLOAD] op is the 32-hex-character id of one operation."), frappe.ValidationError)
        used = cint(frappe.cache.eval(COUNT_SCRIPT, 1, frappe.cache.make_key(f"paris_nonce_rate:{_sid_hash()}"), 60))
        if used > NONCE_RATE:
            frappe.throw(_("[RATE_LIMITED] Too many proof nonces in one minute."), frappe.PermissionError)
        return {"nonces": [issue_nonce(cstr(op))], "ttl": NONCE_TTL}
    n = max(1, min(NONCE_BATCH, cint(count) or 1))
    used = cint(frappe.cache.eval(COUNT_SCRIPT, 1, frappe.cache.make_key(f"paris_nonce_rate:{_sid_hash()}"), 60))
    if used > NONCE_RATE:
        frappe.throw(_("[RATE_LIMITED] Too many proof nonces in one minute."), frappe.PermissionError)
    return {"nonces": [issue_nonce() for _i in range(n)], "ttl": NONCE_TTL}


def proof_message(kid, ts, nonce_, method, target, body_sha):
    """D-057 NF-2 (proof v2): the signature covers the key id, the time, a SERVER nonce, the HTTP method, the path WITH the query string, and the sha256 of the raw body."""
    return f"paris-proof-v2|{kid}|{ts}|{nonce_}|{method.upper()}|{target}|{body_sha}".encode()


def request_target(request):
    q = request.query_string.decode("latin-1") if request.query_string else ""
    return request.path + ("?" + q if q else "")


def request_body_sha(request):
    return hashlib.sha256(request.get_data(cache=True) or b"").hexdigest()


def _verify_header(header):
    """(kid, None) for a valid v2 proof of THIS request; (None, why) otherwise. The nonce is consumed FIRST (one atomic script), whatever the rest of the check says."""
    request = getattr(frappe.local, "request", None)
    if request is None:
        return None, "no request"
    if not header or len(header) > 600:
        return None, "missing or too long"
    parts = header.split(".")
    if parts and parts[0] == "wa1":
        return _verify_passkey(parts)
    if len(parts) == 5 and parts[0] == "v2":
        # D-062 (RC-3): a WebCrypto proof is refused for every request; its nonce is still consumed so that it cannot be tried twice
        if re.fullmatch(r"[A-Za-z0-9_-]{16,64}", parts[3] or ""):
            frappe.cache.eval(CONSUME_SCRIPT, 1, _nonce_key(parts[3]))
        return None, "WebCrypto browser keys are retired (D-062): only a passkey with user verification signs a sensitive action"
    if len(parts) != 5 or parts[0] != "v2":
        return None, "not a v2 proof (v1 proofs are no longer accepted)"
    _v, k, ts, nonce_, sig = parts
    if not (re.fullmatch(r"[0-9a-f]{32}", k) and re.fullmatch(r"\d{10}", ts) and re.fullmatch(r"[A-Za-z0-9_-]{16,64}", nonce_)):
        return None, "malformed"
    raw = frappe.cache.eval(CONSUME_SCRIPT, 1, _nonce_key(nonce_))
    if not raw:
        return None, "unknown, used or expired nonce"
    rec = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    if not (frappe.session.user and same_user(rec.get("user"), frappe.session.user)):
        return None, "nonce of another user"
    if audit_log.auth_method() != "cookie" or rec.get("sid") != _sid_hash():
        return None, "nonce of another session"
    if abs(time.time() - int(ts)) > PROOF_SKEW:
        return None, "time outside the allowed skew"
    keys = devices()
    if k not in keys:
        return None, "not an active device of the owner"
    if frappe.db.get_value(DEVICE, k, "key_type") == "webauthn":
        return None, "a passkey signs only passkey proofs (wa1)"
    _, pub = _spki_kid(keys[k])
    if not _signature_ok(pub, proof_message(k, ts, nonce_, request.method, request_target(request), request_body_sha(request)), _b64u_decode(sig)):
        return None, "bad signature (other method, path, query or body)"
    return k, None


# ---------------------------------------------------------------------------------------------------------------- D-058 (OD-A2-2): passkeys (WebAuthn, platform)
UP, UV = 0x01, 0x04


def expected_origin():
    """The origin a passkey must have been used on: the site config paris_webauthn_origin, else the origin of this site as Frappe builds it (frappe.utils.get_url)."""
    conf = frappe.get_site_config() or {}
    return cstr(conf.get("paris_webauthn_origin") or frappe.utils.get_url()).rstrip("/")


def expected_rp_id():
    from urllib.parse import urlparse

    return urlparse(expected_origin()).hostname or ""


def passkey_challenge(kid, nonce_, op, method, target, body_sha):
    """The WebAuthn challenge of a sensitive request: the server nonce, the operation id and the request itself (method, path with query, body hash)."""
    return _b64u(hashlib.sha256(f"paris-proof-wa1|{kid}|{nonce_}|{op}|{method.upper()}|{target}|{body_sha}".encode()).digest())


def _client_data_ok(cdj, kind, challenge):
    try:
        cd = json.loads(cdj.decode())
    except Exception:  # noqa: BLE001
        return "client data unreadable"
    if cd.get("type") != kind:
        return "wrong ceremony type"
    if cd.get("challenge") != challenge:
        return "challenge does not match this operation"
    if cstr(cd.get("origin")).rstrip("/") != expected_origin():
        return "wrong origin"
    return None


def _auth_data_ok(ad):
    if len(ad) < 37:
        return "authenticator data too short", 0
    if ad[:32] != hashlib.sha256(expected_rp_id().encode()).digest():
        return "wrong relying party", 0
    flags = ad[32]
    if not (flags & UP):
        return "user presence missing", 0
    if not (flags & UV):
        return "user verification missing", 0
    return None, int.from_bytes(ad[33:37], "big")


def _der_ok(pub, data, sig):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        pub.verify(sig, data, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError):
        return False


def _verify_passkey(parts):
    """wa1.kid.nonce.authenticatorData.clientDataJSON.signature (base64url). The nonce is consumed first; it must be bound to THIS operation."""
    request = frappe.local.request
    if len(parts) != 6:
        return None, "malformed passkey proof"
    _v, k, nonce_, ad_b, cd_b, sig_b = parts
    if not (re.fullmatch(r"[0-9a-f]{32}", k) and re.fullmatch(r"[A-Za-z0-9_-]{16,64}", nonce_)):
        return None, "malformed"
    raw = frappe.cache.eval(CONSUME_SCRIPT, 1, _nonce_key(nonce_))
    if not raw:
        return None, "unknown, used or expired nonce"
    rec = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    if not (frappe.session.user and same_user(rec.get("user"), frappe.session.user)):
        return None, "nonce of another user"
    if audit_log.auth_method() != "cookie" or rec.get("sid") != _sid_hash():
        return None, "nonce of another session"
    op = request_op(request)
    if not rec.get("op") or rec.get("op") != op:
        return None, "the nonce was issued for another operation"
    keys = devices(_device_user())
    if k not in keys:
        return None, "not an active device of the owner"
    dev = frappe.db.get_value(DEVICE, k, ["key_type", "sign_count"], as_dict=True) or {}
    if dev.get("key_type") != "webauthn":
        return None, "this device is not a passkey"
    try:
        ad, cdj, sig = _b64u_decode(ad_b), _b64u_decode(cd_b), _b64u_decode(sig_b)
    except Exception:  # noqa: BLE001
        return None, "undecodable passkey proof"
    why = _client_data_ok(cdj, "webauthn.get", passkey_challenge(k, nonce_, op, request.method, request_target(request), request_body_sha(request)))
    if why:
        return None, why
    why, count = _auth_data_ok(ad)
    if why:
        return None, why
    _kid, pub = _spki_kid(keys[k])
    if not _der_ok(pub, ad + hashlib.sha256(cdj).digest(), sig):
        return None, "bad passkey signature"
    stored = cint(dev.get("sign_count"))
    if (count or stored) and count <= stored:
        return None, "signature counter did not increase (cloned authenticator?)"
    if count:
        frappe.db.set_value(DEVICE, k, "sign_count", count, update_modified=False)
    return k, None


@frappe.whitelist(methods=["POST"])
def register_passkey(otp=None, nonce=None, public_key=None, credential_id=None, authenticator_data=None, client_data_json=None, label=None, enrolment_code=None):
    """D-058 (OD-A2-2): registers a WebAuthn platform credential (ES256; the browser's getPublicKey() as base64 SPKI) as an owner device. The owner's own cookie session, a code of
    his authenticator app, a registration nonce of this session (paris_erp.stepup.nonce), user presence AND user verification, the right origin and relying party; once he has
    a device, the request must also be signed by one (a new device is approved from an enrolled one)."""
    frappe.has_permission(SETTINGS, "read", throw=True)
    user = _owner_session_only()
    was_bound = bound()
    signer = _need_device_proof()
    gate = not was_bound and device_needed()
    wrec = _first_device_gate() if gate else None
    raw = frappe.cache.eval(CONSUME_SCRIPT, 1, _nonce_key(cstr(nonce)))
    rec = json.loads(raw.decode() if isinstance(raw, bytes) else raw) if raw else {}
    if not raw or not same_user(rec.get("user"), user) or rec.get("sid") != _sid_hash():
        frappe.throw(_("[BAD_PAYLOAD] The registration nonce is unknown, used, expired or of another session."), frappe.ValidationError)
    try:
        kid, _pub = _spki_kid(cstr(public_key).strip())
        ad, cdj = _b64u_decode(cstr(authenticator_data)), _b64u_decode(cstr(client_data_json))
    except Exception:  # noqa: BLE001
        frappe.throw(_("[BAD_PAYLOAD] The passkey registration is not readable (a P-256 key is required)."), frappe.ValidationError)
    why = _client_data_ok(cdj, "webauthn.create", _b64u(hashlib.sha256(f"paris-register-wa1|{nonce}".encode()).digest())) or _auth_data_ok(ad)[0]
    if why:
        frappe.throw(_("[BAD_PAYLOAD] Passkey registration refused: {0}.").format(why), frappe.ValidationError)
    _check_code(user, otp)
    if gate:
        _check_enrolment(wrec, enrolment_code)
    if frappe.db.exists(DEVICE, kid):
        frappe.throw(_("[BAD_PAYLOAD] This device is already registered."), frappe.ValidationError)
    if len(devices(user)) >= MAX_DEVICES:
        frappe.throw(_("[BAD_PAYLOAD] At most {0} devices; revoke one first.").format(MAX_DEVICES), frappe.ValidationError)
    if gate:
        _use_window(kid)
    doc = frappe.get_doc({"doctype": DEVICE, "kid": kid, "user": user, "public_key": cstr(public_key).strip(), "label": cstr(label).strip()[:80], "status": "Active",
                          "registered_at": frappe.utils.now_datetime(), "registered_by_kid": signer, "key_type": "webauthn", "credential_id": cstr(credential_id)[:400],
                          "sign_count": int.from_bytes(ad[33:37], "big"), "rp_id": expected_rp_id(), "enrolled_via": "first_device_window" if gate else ""})
    doc.flags.paris_stepup_write = True
    doc.flags.ignore_permissions = True
    doc.insert()
    frappe.local.paris_devices = None
    audit_log.log("device_registered", DEVICE, kid, reason=f"owner passkey registered: {cstr(label).strip()[:80] or kid}", branch="(access control)",
                  details={"control": "device binding", "kid": kid, "key_type": "webauthn", "rp_id": expected_rp_id(), "approved_by_kid": signer, "first_device": not was_bound,
                           "request": audit_log.route(), "before": {"devices": len(devices(user)) - 1}, "after": {"devices": len(devices(user))}},
                  sensitivity="owner", outcome="allowed", rule="AC-OWNER-DEVICE")
    if gate:
        _alert_enrolment(user, kid, label, "webauthn")
        _clear_enrolment_required(user, kid)
    if not was_bound:
        # as register_device did for the first WebCrypto key: the code just entered steps this session up, bound to the new passkey (each request still needs its proof)
        frappe.cache.set_value(f"paris_stepup_at:{_sid()}", {"user": user, "at": time.time(), "fp": fingerprint(), "kid": kid}, expires_in_sec=window() + 5)
    frappe.db.commit()  # nosemgrep: the registration and its row are kept together
    return {"ok": True, "kid": kid, "key_type": "webauthn", "credential_id": cstr(credential_id)[:400]}


def check_proof_header():
    """Called by blind.before_request for EVERY request. A request that carries X-Paris-Proof has its nonce consumed here, whether or not a security check runs later; a proof
    that is present but not valid refuses the whole request (an honest client never sends one), with a row."""
    request = getattr(frappe.local, "request", None)
    header = frappe.get_request_header(PROOF_HEADER) if request is not None else None
    if not header:
        frappe.local.paris_proof = (None,)
        return None
    try:
        kid, why = _verify_header(header)
    except Exception as exc:  # noqa: BLE001  (a proof that cannot be read is an invalid proof)
        kid, why = None, f"unreadable ({type(exc).__name__})"
    frappe.local.paris_proof = (kid,)
    if kid:
        return kid
    try:
        audit_log.log("stepup_refused", "User", frappe.session.user or "Guest", reason="device proof invalid: " + why, branch="(access control)", sensitivity="owner", rule="AC-DEVICE-PROOF",
                      outcome="refused", details={"control": "device proof v2", "refused": "device_proof_invalid", "why": why, "request": audit_log.route(),
                                                  "before": {"proof": "presented"}, "after": {"proof": "refused"}})
        frappe.db.commit()  # nosemgrep: the record of a refused proof must survive the refusal
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
    frappe.local.message_log = []
    from paris_erp.access_control import AccessRefused

    frappe.throw(_("[STEP_UP_REQUIRED] [DEVICE_PROOF_INVALID] The device proof of this request is not valid ({0}). Every proof is good for one request, its body and its path only.").format(why),
                 AccessRefused)


def proof_kid():
    """The kid of the registered device that signed THIS request (proof v2, checked and consumed by check_proof_header in before_request), or None."""
    done = getattr(frappe.local, "paris_proof", None)
    if done is not None:
        return done[0]
    request = getattr(frappe.local, "request", None)
    header = frappe.get_request_header(PROOF_HEADER) if request is not None else None
    kid = None
    if header:
        try:
            kid, _why = _verify_header(header)
        except Exception:  # noqa: BLE001
            kid = None
    frappe.local.paris_proof = (kid,)
    return kid


def _nonce_text():
    op = request_op()
    n = issue_nonce(op)
    return f" [PROOF_NONCE:{n}] [PROOF_OP:{op}]" if n else ""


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


COUNT_SCRIPT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 or redis.call('TTL', KEYS[1]) < 0 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return n
"""


def _failkey(user):
    return frappe.cache.make_key(f"paris_stepup_failn:{user}")


MAX_SESSION_FAILS = 4        # attempts judged per session in ten minutes (the per-user lock is 5): one session alone never reaches it


def _sess_failkey():
    return frappe.cache.make_key(f"paris_stepup_failn_sid:{_sid_hash()}")


def _fails(user):
    return cint(frappe.cache.get(_failkey(user)))


def _attempt(user):
    """RA-12: ONE atomic Redis script counts the attempt (INCR, the expiry set on the first one): parallel requests cannot all read a value below the limit."""
    return cint(frappe.cache.eval(COUNT_SCRIPT, 1, _failkey(user), FAIL_SECONDS))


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


def _owner_session_only():
    """Only the designated owner, signed in with his own cookie session, may verify, register or revoke."""
    from paris_erp import access_control as AC

    user = frappe.session.user
    if not (is_owner(user) and audit_log.auth_method() == "cookie" and not audit_log.impersonator() and owner_account() and same_user(user, owner_account())):
        AC._refuse_direct("AC-STEPUP", "step-up verification", why="only the designated owner, signed in with his own session")
    return user


def _need_device_proof():
    """The kid that signed this request when the owner has a registered device; a refusal (a row, [DEVICE_PROOF_REQUIRED]) when he has and the request is not signed. None when unbound."""
    if not bound():
        return None
    kid = proof_kid()
    if not kid:
        _refuse("device_proof", _("[STEP_UP_REQUIRED] [DEVICE_PROOF_REQUIRED] This account has a registered device: this request must be signed by it. Use the desk on that device, or the server path "
                                  "of docs/PARIS_WP3_ROLLBACK.md.") + _nonce_text(), "step-up refused: the request is not signed by a registered device")
    return kid


def _check_code(user, otp):
    """The owner's code, judged once: no secret, a lock after five attempts (counted FIRST, atomically), a wrong / old code, a replayed code (SET NX). A valid code clears the counter."""
    secret = _secret(user)
    if not secret:
        _refuse("no_device", _("[STEP_UP_NO_DEVICE] No authenticator app is set up for this account. Set one up in your user settings, or use the server (bench) path of docs/PARIS_WP3_ROLLBACK.md."),
                "step-up refused: the owner has no second-factor secret")
    ns = cint(frappe.cache.eval(COUNT_SCRIPT, 1, _sess_failkey(), FAIL_SECONDS))      # D-057 NF-5 (RA-12): one session alone cannot reach the per-user lock
    if ns > MAX_SESSION_FAILS:
        _refuse("session_locked", _("[STEP_UP_LOCKED] Too many wrong codes in this session. Sign in again, or wait ten minutes."),
                "step-up refused: too many wrong codes in this session", {"attempts_in_this_session": ns})
    n = _attempt(user)
    if n > MAX_FAILS:
        _refuse("locked", _("[STEP_UP_LOCKED] Too many wrong codes. Try again in ten minutes, or ask for the server (bench) path of docs/PARIS_WP3_ROLLBACK.md."),
                "step-up refused: five wrong codes in ten minutes", {"attempts_in_the_window": n})
    step = _step_of(secret, cstr(otp).strip())
    if step is None or not frappe.cache.set(frappe.cache.make_key(f"paris_stepup_usedn:{user}:{step}"), 1, nx=True, ex=USED_SECONDS):
        _refuse("bad_code", _("[STEP_UP_BAD_CODE] The code is wrong, old or already used."), "step-up refused: wrong, old or replayed code", {"wrong_codes_in_a_row": n})
    frappe.cache.delete(_failkey(user))
    frappe.cache.delete(_sess_failkey())
    return step


@frappe.whitelist(methods=["POST"])
def verify(otp=None, purpose=None):
    """The owner's code. `purpose="lower_mode"` makes the single-use ticket that lowering the access guard mode from the desk needs (a code is needed for it even when the five
    minutes are still running). Once the owner has a registered device the request must be signed by it, and the step-up is bound to that key."""
    frappe.has_permission(SETTINGS, "read", throw=True)
    from paris_erp import access_control as AC

    AC._inject("verify")                          # CI only (paris_ci_mode + the bench's test fault): an unhandled error inside the code check, for the NF-1 log scan
    user = _owner_session_only()
    if purpose not in (None, "") and purpose not in PURPOSES:
        frappe.throw(_("[BAD_PAYLOAD] unknown purpose"), frappe.ValidationError)
    if device_needed() and not bound():        # D-058 (OD-A2-3): no device, no step-up (before the code is judged)
        _refuse("device_required", _("[STEP_UP_REQUIRED] [DEVICE_REQUIRED] Mandatory device binding is on and the owner has no device: the server opens a first-device window "
                                     "(docs/PARIS_WP3_ROLLBACK.md)."), "step-up refused: binding is mandatory and the owner has no device")
    kid = _need_device_proof()                    # before the code is judged: a copied cookie cannot even burn the owner's attempts
    _check_code(user, otp)
    sid = _sid()
    rec = {"user": user, "at": time.time(), "fp": fingerprint(), "kid": kid}
    frappe.cache.set_value(f"paris_stepup_at:{sid}", rec, expires_in_sec=window() + 5)
    if purpose:
        frappe.cache.set_value(f"paris_stepup_ticket:{sid}", dict(rec, purpose=purpose), expires_in_sec=ticket_ttl() + 5)
    _row("stepup_verified", "allowed", "step-up: a valid code was entered" + (f" for {purpose}" if purpose else ""),
         {"purpose": purpose or "security actions", "valid_seconds": window(), "ticket_seconds": ticket_ttl() if purpose else None, "device": kid})
    frappe.db.commit()  # nosemgrep: the record of a verified step-up is kept with the request
    return {"ok": True, "valid_seconds": window(), "purpose": purpose or None, "device_bound": bool(kid)}


@frappe.whitelist(methods=["POST"])
def register_device(otp=None, public_key=None, label=None, enrolment_code=None):
    """Registers a device key (a WebCrypto ECDSA P-256 public key, base64 SPKI) for the owner. Needs the owner's own cookie session, a valid code of his authenticator app for this
    action, and, once he has a device, a request signed by a device he already has (a new browser is approved from an enrolled one). Logged. The first registration also steps the
    session up (the code just entered)."""
    frappe.has_permission(SETTINGS, "read", throw=True)
    user = _owner_session_only()
    was_bound = bound()
    signer = _need_device_proof()
    gate = not was_bound and device_needed()
    wrec = _first_device_gate() if gate else None
    try:
        kid, _pub = _spki_kid(cstr(public_key).strip())
    except ValueError:
        frappe.throw(_("[BAD_PAYLOAD] The public key is not a P-256 key."), frappe.ValidationError)
    _check_code(user, otp)
    if gate:
        _check_enrolment(wrec, enrolment_code)
    # D-062 (RC-3): a WebCrypto browser key is no longer registered (page code signs with it silently); the owner registers a passkey (register_passkey)
    _refuse("webcrypto_retired", _("[BAD_PAYLOAD] [WEBCRYPTO_RETIRED] Browser keys are no longer registered (D-062): register a passkey of this device (fingerprint, face or screen lock)."),
            "device registration refused: WebCrypto browser keys are retired (D-062)")
    if frappe.db.exists(DEVICE, kid):
        frappe.throw(_("[BAD_PAYLOAD] This device is already registered."), frappe.ValidationError)
    if len(devices(user)) >= MAX_DEVICES:
        frappe.throw(_("[BAD_PAYLOAD] At most {0} devices; revoke one first.").format(MAX_DEVICES), frappe.ValidationError)
    if gate:
        _use_window(kid)
    doc = frappe.get_doc({"doctype": DEVICE, "kid": kid, "user": user, "public_key": cstr(public_key).strip(), "label": cstr(label).strip()[:80], "status": "Active",
                          "registered_at": frappe.utils.now_datetime(), "registered_by_kid": signer, "enrolled_via": "first_device_window" if gate else ""})
    doc.flags.paris_stepup_write = True
    doc.flags.ignore_permissions = True
    doc.insert()
    frappe.local.paris_devices = None
    audit_log.log("device_registered", DEVICE, kid, reason=f"owner device registered: {cstr(label).strip()[:80] or kid}", branch="(access control)",
                  details={"control": "device binding", "kid": kid, "label": cstr(label).strip()[:80], "approved_by_kid": signer, "first_device": not was_bound, "request": audit_log.route(),
                           "before": {"devices": len(devices(user)) - 1}, "after": {"devices": len(devices(user))}}, sensitivity="owner", outcome="allowed", rule="AC-OWNER-DEVICE")
    if gate:
        _alert_enrolment(user, kid, label, "webcrypto")
    if not was_bound:
        rec = {"user": user, "at": time.time(), "fp": fingerprint(), "kid": kid}
        frappe.cache.set_value(f"paris_stepup_at:{_sid()}", rec, expires_in_sec=window() + 5)
    frappe.db.commit()  # nosemgrep: the registration and its row are kept together
    return {"ok": True, "kid": kid, "devices": len(devices(user))}


@frappe.whitelist(methods=["POST"])
def revoke_device(kid=None, otp=None):
    """Revokes one device of the owner (owner's cookie, a code for this action, and a request signed by a registered device). Logged. Revoking the last one returns the account to
    code-only step-up; the row says so."""
    frappe.has_permission(SETTINGS, "read", throw=True)
    user = _owner_session_only()
    signer = _need_device_proof()
    _check_code(user, otp)
    kid = cstr(kid).strip()
    if kid not in devices(user):
        frappe.throw(_("[BAD_PAYLOAD] No such active device."), frappe.ValidationError)
    remaining = len(devices(user)) - 1
    doc = frappe.get_doc(DEVICE, kid)
    doc.status, doc.revoked_at = "Revoked", frappe.utils.now_datetime()
    doc.flags.paris_stepup_write = True
    doc.flags.ignore_permissions = True
    doc.save()
    frappe.local.paris_devices = None
    ended = end_what_keys_opened([kid])                # D-063 (c): its sessions, their nonces and step-up records, its job proofs
    audit_log.log("device_revoked", DEVICE, kid, reason=f"owner device revoked: {doc.label or kid}", branch="(access control)",
                  details={"control": "device binding", "kid": kid, "revoked_by_kid": signer, "last_device": remaining == 0, "request": audit_log.route(), "ended": ended,
                           "before": {"devices": remaining + 1}, "after": {"devices": remaining}}, sensitivity="owner", outcome="allowed", rule="AC-OWNER-DEVICE")
    frappe.db.commit()  # nosemgrep: the revocation and its row are kept together
    return {"ok": True, "devices": remaining}


@frappe.whitelist()
def list_devices():
    """The owner's devices (kid, label, status, dates): the owner only."""
    frappe.has_permission(SETTINGS, "read", throw=True)
    user = _owner_session_only()
    return frappe.get_all(DEVICE, filters={"user": user}, fields=["name as kid", "label", "status", "registered_at", "revoked_at", "key_type", "enrolled_via"], order_by="registered_at asc", ignore_permissions=True)


def revoke_all_devices(reason=None):
    """Bench only (the owner lost his device: docs/PARIS_WP3_ROLLBACK.md): revokes every active device of the owner, clears the wrong-code lock; logged with the OS user. The owner
    registers a new device afterwards (code-only step-up is back in the meantime)."""
    import getpass
    import os

    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("revoke_all_devices is for the bench console only")
    user = owner_account()
    # every active device of the owner, the retired WebCrypto keys included (D-062: they are no device, but they are revoked here too)
    kids = frappe.get_all(DEVICE, filters={"user": user, "status": "Active"}, pluck="name", ignore_permissions=True) if user else []
    for kid in kids:
        frappe.db.set_value(DEVICE, kid, {"status": "Revoked", "revoked_at": frappe.utils.now_datetime()})
    frappe.local.paris_devices = None
    end_what_keys_opened(kids)                         # D-063 (c)
    if user:
        frappe.cache.delete(_failkey(user))
    _close_window("closed by revoke_all_devices (a new window is opened on purpose, never left over)")
    try:
        os_user = getpass.getuser()
    except Exception:  # noqa: BLE001
        os_user = os.environ.get("USER") or "unknown"
    audit_log.log("device_revoked", DEVICE, user or "(none)", reason=reason or "all owner devices revoked from the bench console", branch="(access control)",
                  details={"control": "device binding", "os_user": os_user, "kids": kids, "before": {"devices": len(kids)}, "after": {"devices": 0}}, sensitivity="owner", outcome="allowed",
                  rule="AC-OWNER-DEVICE", route="bench")
    frappe.db.commit()  # nosemgrep: a bench command commits its own work
    return {"revoked": kids, "os_user": os_user}


def reset_attempts(user):
    """Bench only: clears the wrong-code lock of one account (an attacker's wrong codes lock the owner's step-up for ten minutes; the bench is the way out)."""
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("reset_attempts is for the bench console only")
    frappe.cache.delete_value(f"paris_stepup_fail:{user}")
    frappe.cache.delete(_failkey(user))
    frappe.cache.delete_keys("paris_stepup_failn_sid:")          # the per-session counters too (they hold no user name)
    return {"user": user, "cleared": True}


def set_stepup_required(value, reason=None, duration_seconds=None, wait_seconds=None):
    """Bench only. D-066: 1 (required) acts at once and ends an active lowering; 0 is an emergency REQUEST that acts only after the owner or the emergency approver approves it
    with his passkey, for at most four hours (paris_erp.emergency). The desk refuses every change of this field (limits.validate_settings)."""
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("set_stepup_required is for the bench console only")
    from paris_erp import emergency

    old = 1 if required() else 0
    new = 1 if cint(value) else 0
    out = emergency.switch("stepup_off", not new, reason=reason or f"stepup_required set to {new} from the bench console", duration_seconds=duration_seconds,
                           wait_seconds=wait_seconds, before={"stepup_required": old}, after={"stepup_required": new})
    out.update({"stepup_required": 1 if required() else 0, "was": old})
    return out


def retire_webcrypto_devices():
    """after_migrate (D-062, RC-3): every ACTIVE WebCrypto browser key is marked Revoked, with one row (they sign nothing any more; the owner registers a passkey)."""
    rows = frappe.get_all(DEVICE, filters={"status": "Active", "key_type": ["!=", "webauthn"]}, pluck="name", ignore_permissions=True) if frappe.db.table_exists(DEVICE) else []
    owners = {}
    for kid in rows:
        owners.setdefault(frappe.db.get_value(DEVICE, kid, "user"), []).append(kid)
        frappe.db.set_value(DEVICE, kid, {"status": "Revoked", "revoked_at": frappe.utils.now_datetime()}, update_modified=False)
    owner = owner_account()
    for user, kids in owners.items():
        if owner and same_user(user, owner):
            _mark_enrolment_required(user, kids)        # no silent fall-back to the code-only path (D-064 #7)
    if rows:
        audit_log.log("device_revoked", DEVICE, "(webcrypto keys)", reason="D-062: WebCrypto browser keys retired at migrate; only passkeys sign sensitive actions",
                      branch="(access control)", details={"control": "device binding", "kids": rows, "before": {"webcrypto": len(rows)}, "after": {"webcrypto": 0}},
                      sensitivity="owner", outcome="allowed", rule="AC-OWNER-DEVICE", route="migrate")
    frappe.local.paris_devices = None
    return rows


def _scan(prefix):
    """(key without the site prefix, raw value) of every cache key starting with prefix."""
    out = []
    for full in frappe.cache.get_keys(prefix) or []:
        k = full.decode() if isinstance(full, bytes) else str(full)
        out.append((k.split("|", 1)[1] if "|" in k else k, full))
    return out


def end_what_keys_opened(kids):
    """D-063 (c): revoking a device ends what it opened: every session that stepped up with it (the session itself, its step-up record and ticket, every nonce
    issued to it) and every pending owner-job proof signed by it. Returns the counts (no secret)."""
    from frappe.sessions import delete_session

    kids = set(kids or [])
    out = {"sessions ended": 0, "nonces deleted": 0, "job proofs deleted": 0}
    if not kids:
        return out
    sids = set()
    for key, _full in _scan("paris_stepup_at:"):
        rec = frappe.cache.get_value(key, use_local_cache=False) or {}
        if isinstance(rec, dict) and rec.get("kid") in kids:
            sid = key.split(":", 1)[1]
            sids.add(sid)
            frappe.cache.delete_value(key)
            frappe.cache.delete_value(f"paris_stepup_ticket:{sid}")
    hashes = {_sid_hash(sid) for sid in sids}
    for _key, full in _scan("paris_proof_nonce2:"):
        raw = frappe.cache.get(full)
        try:
            rec = json.loads(raw.decode() if isinstance(raw, bytes) else raw) if raw else {}
        except ValueError:
            rec = {}
        if rec.get("sid") in hashes:
            frappe.cache.delete(full)
            out["nonces deleted"] += 1
    from paris_erp import jobproof

    for key, _full in _scan(jobproof.KEY):
        rec = frappe.cache.get_value(key, use_local_cache=False) or {}
        if isinstance(rec, dict) and (rec.get("kid") in kids or rec.get("sid") in sids):
            frappe.cache.delete_value(key)
            out["job proofs deleted"] += 1
    for sid in sids:
        try:
            delete_session(sid, reason="PARIS: the owner device that stepped this session up was revoked (D-063)")
            out["sessions ended"] += 1
        except Exception as exc:  # noqa: BLE001
            frappe.log_error(title="paris_erp end session of a revoked device", message=cstr(exc)[:300])
    return out

