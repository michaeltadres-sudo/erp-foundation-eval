"""D-047 WP3b test helper: the designated TEST owner's second factor for the FIXTURES of the older suites.

Once `access_guard_mode = enforce` and an owner is designated, every security change of the owner needs a code entered in the last ten minutes in his session
(paris_erp.stepup.verify). The older suites (audit_pos, review 3 / 8 .. 13, the wp3 suite) sign the TEST owner in with a password and let him write fixtures. This module
does for them what the desk dialog (public/js/paris_stepup.js) does for a person: when the server answers 403 with `[STEP_UP_REQUIRED]`, it sends the TOTP code of the
signed-in account and repeats the request ONCE. The request that was refused had written nothing (the refusal comes before any write), so repeating it is safe.

It changes no expectation: an actor that is not the owner never gets here (his refusal is [ACCESS_OWNER_ONLY], not [STEP_UP_REQUIRED]). The secret of the TEST owner is read from the
site by bench (the TEST site only; production keeps the real secret in the owner's authenticator app). The wp3b suite switches this helper OFF: it drives the step-up by hand.

Installed by tests/common.py (every suite imports it); it patches requests.Session.request and does nothing else."""
import os
import sys
import time
from urllib.parse import urlsplit

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
OFF = False
_orig = requests.Session.request
_secrets = {}
_used = set()
CALLS = {"stepups": 0}


def _secret(user, fresh=False):
    """The owner's secret from the site (bench). `fresh` forgets the one remembered: a suite may have reset the owner's second factor (frappe.twofactor.reset_otp_secret), which makes a new one."""
    if fresh:
        _secrets.pop(user, None)
    if user not in _secrets:
        from d041_fixtures import bench
        _secrets[user] = bench("frappe.twofactor.get_otpsecret_for_", args=[user]).strip().strip("'\"")
    return _secrets[user]


def _code(secret):
    """A code of a 30-second step this process has not sent before (the server refuses a replayed code)."""
    from d041_fixtures import totp
    while True:
        now = time.time()
        c = int(now // 30)
        for off in (0, 1, -1):
            if (secret, c + off) not in _used:
                _used.add((secret, c + off))
                return totp(secret, at=(c + off) * 30)
        time.sleep(31 - now % 30)


ALLOWED = {}          # coordinator condition (8 Dec): id(Session) -> the sid that session got from its OWN password sign-in. Only these sessions are answered with a passkey.


def allow(session):
    """A suite marks a session as its legitimate owner session (done automatically for a session that signed in with a password in this process)."""
    sid = session.cookies.get("sid")
    if sid:
        ALLOWED[id(session)] = sid


def _allowed(session):
    """The SAME Session object that signed in, still on the sid it got: a copy of the cookie (another Session object, or a cookie set by hand) is never answered."""
    return bool(ALLOWED.get(id(session))) and ALLOWED.get(id(session)) == session.cookies.get("sid")


def _request(self, method, url, *a, **kw):
    resp = _orig(self, method, url, *a, **kw)
    try:
        if str(url).endswith("/api/method/login") and resp.status_code == 200:
            body = kw.get("data") if isinstance(kw.get("data"), dict) else (kw.get("json") if isinstance(kw.get("json"), dict) else {})
            if body.get("usr"):
                self._paris_user = body["usr"]
                allow(self)
        if OFF or resp.status_code != 403 or "[STEP_UP_REQUIRED" not in resp.text or getattr(self, "_paris_busy", False):
            return resp
        user = getattr(self, "_paris_user", None)
        if not user:
            return resp
        parts = urlsplit(str(url))
        base = f"{parts.scheme}://{parts.netloc}"
        purpose = "lower_mode" if "[STEP_UP_REQUIRED:lower_mode]" in resp.text else None
        self._paris_busy = True
        try:
            if "DEVICE_" in resp.text or _bound(user):
                return _with_passkey(self, user, base, purpose, method, url, a, kw, resp)
            data = {"otp": _code(_secret(user))}
            if purpose:
                data["purpose"] = purpose
            v = _orig(self, "POST", f"{base}/api/method/paris_erp.stepup.verify", data=data, timeout=60)
            if v.status_code >= 400:
                data["otp"] = _code(_secret(user, fresh=True))
                v = _orig(self, "POST", f"{base}/api/method/paris_erp.stepup.verify", data=data, timeout=60)
            if v.status_code >= 400:
                return resp
            CALLS["stepups"] += 1
            return _orig(self, method, url, *a, **kw)
        finally:
            self._paris_busy = False
    except Exception:  # noqa: BLE001
        return resp


def _bound(user):
    try:
        from d041_fixtures import sql
        return bool(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active' and key_type='webauthn' limit 1", [user]))
    except Exception:  # noqa: BLE001
        return False


def _with_passkey(self, user, base, purpose, method, url, a, kw, resp):
    """D-065 (policy edit of this helper): mandatory device binding is ON. What the desk does for a person with a passkey: the TEST owner's software passkey (registered
    through the bench window + enrolment code the first time, kept for the job in a file) signs the step-up (with his code) and then the refused request itself."""
    import emergency_harness as EH
    import soft_passkey as SP
    from d041_fixtures import designated_owner

    if not _allowed(self) or (designated_owner() or "").lower() != user.lower() or a or kw.get("files"):
        return resp                                         # not the suite's own owner session (a copied cookie, another user): no answer at all
    pk, fresh_sess = EH.ensure_passkey(self, user, "stepup_auto")
    if fresh_sess is not self:
        self.cookies.update(fresh_sess.cookies)            # the owner's earlier passkeys were revoked (they were not held by this job): signed in again
        allow(self)
    send = lambda sess, m, u, **k: _orig(sess, m, u, **k)  # noqa: E731
    data = {"otp": _code(_secret(user))}
    if purpose:
        data["purpose"] = purpose
    vurl = f"{base}/api/method/paris_erp.stepup.verify"
    v = _orig(self, "POST", vurl, data=data, headers={"X-Paris-Proof": SP.header_for(send, self, pk, "POST", vurl, data=data) or ""}, timeout=60)
    if v.status_code >= 400:
        data["otp"] = _code(_secret(user, fresh=True))
        v = _orig(self, "POST", vurl, data=data, headers={"X-Paris-Proof": SP.header_for(send, self, pk, "POST", vurl, data=data) or ""}, timeout=60)
    if v.status_code >= 400:
        return resp
    CALLS["stepups"] += 1
    hk = {k: kw[k] for k in ("data", "json", "params", "headers") if k in kw}
    h = SP.header_for(send, self, pk, method, url, **hk)
    kw2 = dict(kw, headers=dict(kw.get("headers") or {}, **({"X-Paris-Proof": h} if h else {})))
    return _orig(self, method, url, **kw2)


def install():
    if requests.Session.request is not _request:
        requests.Session.request = _request
