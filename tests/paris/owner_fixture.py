"""D-051 RA-11 test helper: fixtures that list a cashier on a POS Profile are written by the designated owner, because that is now the owner's act (AC-POS-PROFILE-ACCESS).

Until this round the older suites created and edited their POS Profiles as Administrator. With an owner designated, Administrator is no longer the owner and the server refuses
it, which is the policy. A fixture is not an attack step: it goes through the owner's session, exactly as a person would do it (the code of the step-up is sent by stepup_auto when the
server asks for it). While NO owner is designated Administrator is the owner (D-033) and the fixture session is Administrator's, as before.

The TEST owner's password is not known here (each suite chooses its own). The hash is read from the site by bench, a known password is set for the length of one sign-in, and the hash is put
back: the owner's own password and his other sessions are not touched (update_password is called without logging his sessions out). TEST site only; bench is the exempt path.

Attack steps never use this: they keep their own sessions (and Administrator's `S`), so the refusals they expect are still what they measure."""
import secrets
import sys
import time

import requests

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
PW = "Fx-" + secrets.token_hex(8) + "-Qq9!"
_cache = {}


def _alive(s, url):
    try:
        r = s.get(f"{url}/api/method/frappe.auth.get_logged_user", timeout=30)
        return r.status_code == 200 and "@" in str(r.json().get("message"))
    except Exception:  # noqa: BLE001
        return False


def fixture_session():
    """The session that writes owner-only fixtures: the designated owner's, or Administrator's while nobody is designated."""
    from erp_api import S, URL
    try:
        from d041_fixtures import bench, designated_owner, sql
        owner = designated_owner()
    except Exception:  # noqa: BLE001  (a site without the app: Administrator, as before)
        return S
    if not owner or owner == "Administrator":
        return S
    s = _cache.get(owner)
    if s is not None and _alive(s, URL):
        return s
    # The TEST owners of the older suites carry System Manager only; Frappe's own role permission for POS Profile belongs to Accounts Manager. The owner of the live site has the roles
    # of a manager; on the TEST site the role is added by SQL (the bench is the exempt path) so that the permission engine does not mask what the suites measure.
    if not sql("select name from `tabHas Role` where parent=%s and parenttype='User' and role='Accounts Manager'", [owner]):
        sql("insert into `tabHas Role` (name, creation, modified, modified_by, owner, docstatus, idx, parent, parentfield, parenttype, role) "
            "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 0, %s, 'roles', 'User', 'Accounts Manager')", ["fx" + secrets.token_hex(6), owner])
        bench("frappe.clear_cache", kwargs={"user": owner})
    import stepup_auto
    from d041_fixtures import totp
    h = (sql("select password from `__Auth` where doctype='User' and name=%s and fieldname='password'", [owner]) or [{}])[0].get("password")
    bench("frappe.utils.password.update_password", args=[owner, PW], kwargs={"logout_all_sessions": False})
    try:
        s = requests.Session()
        r = s.post(f"{URL}/api/method/login", data={"usr": owner, "pwd": PW}, timeout=60)
        r.raise_for_status()
        j = r.json()
        if (j.get("verification") or {}) or j.get("tmp_id"):
            secret = stepup_auto._secret(owner, fresh=True)
            r = s.post(f"{URL}/api/method/login", data={"cmd": "login", "tmp_id": j.get("tmp_id"), "otp": stepup_auto._code(secret) if secret else totp(secret), "usr": owner, "pwd": PW}, timeout=60)
            r.raise_for_status()
        s._paris_user = owner
    finally:
        if h:
            sql("update `__Auth` set password=%s where doctype='User' and name=%s and fieldname='password'", [h, owner])
    _cache[owner] = s
    time.sleep(0)
    return s
