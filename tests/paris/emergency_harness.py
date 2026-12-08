"""D-066 test harness (coordinator decision B, 8 Dec 2026): the REAL approval path, used by the workflow before a suite that needs a lowered protection, and by our own
suites' set_mode / set_stepup_required / set_binding_required helpers.

  lower(switch, reason)   the bench creates the request (the same bench command the suite or a person would run); unless it is already active (the bootstrap of a site
                          where no owner was ever designated, or an approved request of the same switch), the designated owner approves it with his passkey:
                          his own cookie session, a passkey assertion bound to the approve request. When NO owner is designated at that moment, a harness TEST owner
                          is designated for the approval (Administrator's D-033 designation) and the designation is cleared again afterwards (bench), as the
                          workflow already does before each suite.
  raise_all()             mode enforce, step-up on, binding on (each acts at once and ends an active lowering).
Every approval is a normal, sealed request / approval row. Nothing here bypasses the approval: without it the request has no effect (A2_EM01 proves it).
The owner's password is not known here: as tests/paris/owner_fixture.py does, a known password is set for one sign-in and the stored hash is put back.

CLI: python3 tests/paris/emergency_harness.py lower mode_audit,binding_off "reason"    |    python3 tests/paris/emergency_harness.py raise "reason"
"""
import json
import os
import secrets
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests  # noqa: E402
import soft_passkey as SP  # noqa: E402
from d041_fixtures import bench, bench_json, compose, designated_owner, sql, totp, SITE  # noqa: E402
from erp_api import S, URL  # noqa: E402

M = "/api/method/"
HARNESS_OWNER = "paris.harness.owner@test.paris"
COMMANDS = {"mode_audit": ("paris_erp.access_control.set_mode", {"mode": "audit"}), "stepup_off": ("paris_erp.stepup.set_stepup_required", {"value": 0}),
            "binding_off": ("paris_erp.stepup.set_binding_required", {"value": 0})}
try:
    import stepup_auto as _SA
    _orig = _SA._orig                 # the unpatched request (tests/common.py installs stepup_auto on requests.Session)
except Exception:  # noqa: BLE001
    _orig = requests.Session.request
_used = set()


def info(msg):
    print(f"INFO paris_emergency_harness {msg}", flush=True)


def send(sess, method, url, **kw):
    kw.setdefault("timeout", 60)
    return _orig(sess, method, url, **kw)


def bench_out(method, kwargs):
    rc, out = compose("exec", "-T", "backend", "bench", "--site", SITE, "execute", method, "--kwargs", repr(kwargs))
    return out


def last_json(out):
    for line in reversed((out or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def _code(secret):
    try:
        return _SA._code(secret)          # one register of used 30-second steps per process (stepup_auto's): a code is never sent twice
    except Exception:  # noqa: BLE001
        pass
    while True:
        now = time.time()
        c = int(now // 30)
        for off in (0, 1, -1):
            if (secret, c + off) not in _used:
                _used.add((secret, c + off))
                return totp(secret, at=(c + off) * 30)
        time.sleep(31 - now % 30)


def owner_login(owner):
    """A session of the designated owner (a known password for one sign-in; the stored hash is put back)."""
    pw = "Eh-" + secrets.token_hex(8) + "-Qq9!"
    h = (sql("select password from `__Auth` where doctype='User' and name=%s and fieldname='password'", [owner]) or [{}])[0].get("password")
    bench("frappe.utils.password.update_password", args=[owner, pw], kwargs={"logout_all_sessions": False})
    try:
        s = requests.Session()
        s.headers["User-Agent"] = "PARIS-emergency-harness/1.0"
        r = send(s, "POST", f"{URL}{M}login", data={"usr": owner, "pwd": pw})
        j = r.json() if r.status_code == 200 else {}
        if j.get("verification") or j.get("tmp_id"):
            secret = bench("frappe.twofactor.get_otpsecret_for_", args=[owner]).strip().strip("'\"")
            r = send(s, "POST", f"{URL}{M}login", data={"cmd": "login", "tmp_id": j.get("tmp_id"), "otp": _code(secret), "usr": owner, "pwd": pw})
        if r.status_code != 200:
            raise RuntimeError(f"owner login {r.status_code} {(r.text or '')[:200]}")
        s._paris_user = owner
        return s
    finally:
        if h:
            sql("update `__Auth` set password=%s where doctype='User' and name=%s and fieldname='password'", [h, owner])


def ensure_passkey(sess, owner, reason):
    """The owner's software passkey: the one this job registered (file), still active on the site; otherwise registered now through the strict first-device path (bench
    window + one-time enrolment code + his own session + his code). When the owner has active passkeys this job does not hold, they are revoked first (logged)."""
    pk = SP.known(owner, URL.rstrip("/"))
    active = {r["name"] for r in sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [owner])}
    if pk and pk.kid in active:
        return pk, sess
    if active:
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST harness: the owner's passkeys are not held by this job ({reason})"[:200]})
        sess = owner_login(owner)
    bench("frappe.installer.update_site_config", args=["paris_webauthn_origin", URL.rstrip("/")])
    out = bench_out("paris_erp.stepup.open_first_device_window", {"reason": f"TEST harness first passkey ({reason})"[:200]})
    enrol = (last_json(out) or {}).get("enrolment_code")
    pk = SP.SoftPasskey(URL.rstrip("/"))
    n = SP.raw_nonce(send, sess, URL)
    secret = bench("frappe.twofactor.get_otpsecret_for_", args=[owner]).strip().strip("'\"")
    data = dict(pk.registration(n), otp=_code(secret), label=SP.new_label(), enrolment_code=enrol)
    r = send(sess, "POST", f"{URL}{M}paris_erp.stepup.register_passkey", data=data)
    bench_out("paris_erp.stepup.close_first_device_window", {"reason": f"TEST harness first passkey done ({reason})"[:200]})
    if r.status_code != 200:
        raise RuntimeError(f"harness passkey registration: {r.status_code} {(r.text or '')[:300]}")
    SP.remember(owner, pk)
    return pk, sess


def signed(sess, pk, method, url, approver=False, **kw):
    h = SP.header_for(send, sess, pk, method, url, approver=approver, **kw)
    headers = dict(kw.pop("headers", None) or {}, **({"X-Paris-Proof": h} if h else {}))
    return send(sess, method, url, headers=headers, **kw)


def _harness_owner():
    if not sql("select name from tabUser where name=%s", [HARNESS_OWNER]):
        bench("frappe.client.insert", kwargs={"doc": {"doctype": "User", "email": HARNESS_OWNER, "first_name": "PARIS harness owner", "send_welcome_email": 0,
                                                       "new_password": "Hh-" + secrets.token_hex(8) + "-Qq9!", "roles": [{"role": "System Manager"}]}})
    r = send(S, "PUT", f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"owner_account": HARNESS_OWNER, "limit_change_reason": f"TEST harness owner for an emergency approval {secrets.token_hex(4)}"})     # a new reason each time (LIMIT_REASON_REQUIRED)
    if r.status_code >= 400:
        raise RuntimeError(f"harness owner designation: {r.status_code} {(r.text or '')[:300]}")
    return HARNESS_OWNER


HARNESS_APPROVER = "paris.harness.approver@test.paris"


def approver_known():
    """(user, session, passkey) of the emergency approver designated by the CURRENT owner whose passkey this job holds, or None."""
    owner = designated_owner()
    if not owner:
        return None
    rows = sql("select user, designated_by from `tabPARIS Emergency Approver`")
    for r in rows:
        if (r.get("designated_by") or "").lower() != owner.lower():
            continue
        pk = SP.known(r["user"], URL.rstrip("/"))
        if pk and sql("select name from `tabPARIS Owner Device` where name=%s and user=%s and status='Active'", [pk.kid, r["user"]]):
            s = owner_login(r["user"])
            return r["user"], s, pk
    return None


def prepare_approver(reason, keep_owner_passkey=False):
    """Our own suites (coordinator decision A/B): the suite's TEST owner designates the TEST emergency approver once (his session, his code and his passkey), and the
    approver registers HIS OWN passkey through the approver window and its enrolment code. From then on an approval does not depend on the owner's device state.
    keep_owner_passkey=False revokes the harness passkey of the owner again (logged), so the suite starts from 'the owner has no device'."""
    if approver_known():
        return True
    owner = designated_owner()
    if not owner:
        raise RuntimeError("no owner is designated")
    sess = owner_login(owner)
    pk, sess = ensure_passkey(sess, owner, reason)
    secret = bench("frappe.twofactor.get_otpsecret_for_", args=[owner]).strip().strip("'\"")
    v = signed(sess, pk, "POST", f"{URL}{M}paris_erp.stepup.verify", data={"otp": _code(secret)})
    info(f"owner step-up for the approver designation: {v.status_code}")
    if not sql("select name from tabUser where name=%s", [HARNESS_APPROVER]):
        bench("frappe.client.insert", kwargs={"doc": {"doctype": "User", "email": HARNESS_APPROVER, "first_name": "PARIS harness approver", "send_welcome_email": 0,
                                                       "new_password": "Ha-" + secrets.token_hex(8) + "-Qq9!", "roles": [{"role": "Sales User"}]}})
    sql("delete from `tabPARIS Emergency Approver` where user=%s", [HARNESS_APPROVER])        # a designation by an earlier TEST owner (the test site only)
    r = signed(sess, pk, "POST", f"{URL}/api/resource/PARIS Emergency Approver", json={"user": HARNESS_APPROVER, "reason": f"TEST harness approver ({reason})"[:200]})
    info(f"approver designation: {r.status_code} {(r.text or '')[:200]!r}")
    if r.status_code >= 400:
        raise RuntimeError(f"approver designation: {r.status_code} {(r.text or '')[:300]}")
    sql("update `tabPARIS Owner Device` set status='Revoked', revoked_at=now() where user=%s and status='Active'", [HARNESS_APPROVER])
    out = bench_out("paris_erp.emergency.open_approver_window", {"reason": f"TEST harness approver passkey ({reason})"[:200]})
    enrol = (last_json(out) or {}).get("enrolment_code")
    a = owner_login(HARNESS_APPROVER)
    apk = SP.SoftPasskey(URL.rstrip("/"))
    n = SP.raw_nonce(send, a, URL, approver=True)
    r = send(a, "POST", f"{URL}{M}paris_erp.emergency.register_approver_passkey", data=dict(apk.registration(n), label=SP.new_label(), enrolment_code=enrol))
    info(f"approver passkey: {r.status_code} {(r.text or '')[:200]!r}")
    if r.status_code >= 400:
        raise RuntimeError(f"approver passkey: {r.status_code} {(r.text or '')[:300]}")
    SP.remember(HARNESS_APPROVER, apk)
    if not keep_owner_passkey:
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST harness: the suite starts without an owner device ({reason})"[:200]})
        SP.forget(owner)
    time.sleep(31 - time.time() % 30)     # the suite's own codes start on a 30-second step the harness has not used (the server refuses a replayed step)
    return True


def approve(request, reason):
    a = approver_known()
    if a:
        user, sess, pk = a
        r = signed(sess, pk, "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": request}, approver=True)
        info(f"approve {request} by the approver {user}: {r.status_code} {(r.text or '')[:200]!r}")
        if r.status_code != 200:
            raise RuntimeError(f"approval of {request}: {r.status_code} {(r.text or '')[:300]}")
        return r.json().get("message")
    owner = designated_owner()
    temp = False
    if not owner:
        owner, temp = _harness_owner(), True
    try:
        sess = owner_login(owner)
        pk, sess = ensure_passkey(sess, owner, reason)
        r = signed(sess, pk, "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": request})
        info(f"approve {request} by {owner}: {r.status_code} {(r.text or '')[:200]!r}")
        if r.status_code != 200:
            raise RuntimeError(f"approval of {request}: {r.status_code} {(r.text or '')[:300]}")
        return r.json().get("message")
    finally:
        if temp:
            bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])


def lower(switch, reason, duration_seconds=None):
    meth, kw = COMMANDS[switch]
    kw = dict(kw, reason=f"TEST {reason}"[:300])
    if duration_seconds:
        kw["duration_seconds"] = duration_seconds
    out = last_json(bench_out(meth, kw)) or {}
    info(f"request {switch}: {out}")
    if out.get("status") == "Active":
        return out
    if not out.get("request"):
        raise RuntimeError(f"no request was made for {switch}: {out}")
    return approve(out["request"], reason)


def raise_all(reason):
    for meth, kw in (("paris_erp.access_control.set_mode", {"mode": "enforce"}), ("paris_erp.stepup.set_stepup_required", {"value": 1}),
                     ("paris_erp.stepup.set_binding_required", {"value": 1})):
        bench_json(meth, kwargs=dict(kw, reason=f"TEST {reason}"[:300]))


if __name__ == "__main__":
    what = sys.argv[1]
    if what == "lower":
        for sw in sys.argv[2].split(","):
            lower(sw.strip(), sys.argv[3] if len(sys.argv) > 3 else "workflow")
    elif what == "raise":
        raise_all(sys.argv[2] if len(sys.argv) > 2 else "workflow")
