"""Review 9 R9-2 / R9-3: the owner account is protected, and a grant is bound to the person.

R9-2. The designation (PARIS Settings.owner_account, D-033) is only as strong as the account behind it: a System Manager or
Administrator who may reset that account's password acts as the owner (grants figures, switches the setup mode on). So, while
an owner account is designated, ONLY that account (signed in as himself, not through an impersonation session) changes its
password, email, username, enabled flag, user type, roles / role profile, API key and secret, login window / IP restriction,
deletes or renames it, resets its 2FA secret, or impersonates it. Administrator and every other System Manager are refused on
every route (the checks sit on the User document: /api/resource, v1, v2, frappe.client.*, savedocs, Data Import, bulk) and on
the two methods that act on an account without saving it (frappe.twofactor.reset_otp_secret, user.impersonate: before_request).
Every refusal is a PARIS Audit Log row (control_change_refused) naming the real actor.
Recovery of a lost owner account: server access only (bench console; no request and no background job): that path is allowed and
every change made on it is logged (event owner_account_change). See docs/PARIS_POS_API.md.

R9-3. A grant follows the person, not the user ID: a user who holds a grant, or who is the owner account, cannot be renamed
(refused and logged; the grant row would otherwise keep the old id as its name, and whoever later carries that id would inherit
it). blind.has_figures_grant also requires the grant's user field to equal the id, so a stale row is never a grant."""
import frappe
from frappe import _
from frappe.utils import cstr

from paris_erp import audit_log
from paris_erp.owner import owner_account

USER = "User"
PROTECTED_FIELDS = ("email", "username", "enabled", "new_password", "api_key", "api_secret", "user_type", "role_profile_name",
                    "login_after", "login_before", "restrict_ip", "bypass_restrict_ip_check_if_2fa_enabled")
# methods that act on an account without saving its document: {method: argument that names the account}
ACCOUNT_METHODS = {"frappe.twofactor.reset_otp_secret": "user", "frappe.core.doctype.user.user.impersonate": "user"}


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _console():
    """bench console / bench execute: no web request and no background job (the documented recovery path)."""
    return not getattr(frappe.local, "request", None) and not getattr(frappe.local, "job", None)


def protected(name):
    designated = owner_account()
    return bool(designated) and name == designated


def _is_the_owner_himself():
    return frappe.session.user == owner_account() and not audit_log.impersonator()


def refuse(what, name, before=None, after=None, direct=False):
    before = before or {"owner_account_protected": True}
    after = after or {"attempted": what}
    details = {"control": "owner account", "attempt": what, "account": name, "before": before, "after": after}
    if direct:      # before_request: nothing is written yet, so the row of the refused attempt is committed here
        try:
            audit_log.log("control_change_refused", USER, name, reason=what, details=details)
            frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
    else:
        audit_log.defer("control_change_refused", USER, name, reason=what, details=details)
    frappe.local.message_log = []
    frappe.throw(_("[OWNER_ACCOUNT] The designated owner account is changed only by the owner himself ({0}).").format(what),
                 frappe.PermissionError, title=_("PARIS owner"))


def _log_console(what, name):
    audit_log.log("owner_account_change", USER, name, reason=what, branch="(owner account)", details={"via": "bench console", "attempt": what, "before": {"owner_account_protected": True}, "after": {"changed_on": "bench console"}})


def check(what, name, direct=False):
    """The one rule: allowed for the owner himself and for the bench console (logged); refused for everybody else."""
    if _skip() or not protected(name) or _is_the_owner_himself():
        return
    if _console():
        _log_console(what, name)
        return
    refuse(what, name, direct=direct)


def validate_user(doc, method=None):
    """Runs at before_validate AND validate. The comparison is with the stored record (not doc_before_save), and before_validate sees a
    typed new_password: the User controller's own validate clears it into a private attribute before the validate hooks run."""
    if _skip() or doc.is_new() or not protected(doc.name) or _is_the_owner_himself():
        return
    stored = frappe.db.get_value(USER, doc.name, list(PROTECTED_FIELDS), as_dict=True) or {}
    changed = [f for f in PROTECTED_FIELDS if f != "new_password" and cstr(doc.get(f)) != cstr(stored.get(f))]
    if doc.get("new_password"):
        changed.append("new_password")
    stored_roles = sorted(frappe.get_all("Has Role", filters={"parent": doc.name, "parenttype": USER}, pluck="role"))
    if "roles" in doc.as_dict() and sorted(r.role for r in doc.get("roles") or []) != stored_roles:
        changed.append("roles")
    if changed:
        if _console():
            _log_console("changed " + ", ".join(changed), doc.name)
            return
        secret = ("new_password", "api_secret")
        refuse("change of " + ", ".join(changed), doc.name, before={f: ("(secret)" if f in secret else cstr(stored.get(f))) for f in changed if f != "roles"},
               after={f: ("(secret)" if f in secret else cstr(doc.get(f))) for f in changed if f != "roles"})


def on_trash(doc, method=None):
    check("delete", doc.name)


def before_rename(doc, method=None, old=None, new=None, *a, **kw):
    if _skip():
        return
    old = old or doc.name
    if protected(old):
        check("rename to " + cstr(new), old)


def after_rename(doc, method=None, old=None, new=None, *a, **kw):
    """R9-3: a figures grant belongs to the person who received it from the owner and is bound to the id it was made for: when the id is
    renamed the grant is dropped (and logged); the owner grants again to the new id. Nobody who later carries the old id inherits it."""
    if _skip() or not old or not frappe.db.exists("PARIS Figures Grant", old):
        return
    frappe.flags.paris_grant_dropped_by_rename = {"old": old, "new": new, "by": frappe.session.user}
    try:
        frappe.delete_doc("PARIS Figures Grant", old, ignore_permissions=True, force=True)
    finally:
        frappe.flags.paris_grant_dropped_by_rename = None


def route(cmd, fd):
    """before_request: the account methods that do not save the User document (every user, Administrator included)."""
    arg = ACCOUNT_METHODS.get(cmd)
    if not arg:
        return
    target = (fd or {}).get(arg)
    if cmd == "frappe.twofactor.reset_otp_secret" and not target:
        target = frappe.session.user
    if isinstance(target, str) and protected(target):
        check(cmd, target, direct=True)
