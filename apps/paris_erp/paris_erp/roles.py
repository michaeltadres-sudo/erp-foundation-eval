"""The cashier is never an accountant (owner decision D-026 #5), enforced on the server.

A cashier is a user listed on a POS Profile (Applicable for Users) or holding the PARIS Cashier role. An accountant role
is Accounts User or Accounts Manager. No user may be both, whichever way the roles arrive:
- User validate: the user's roles as they will be saved (direct edit, frappe.client.save / set_value / insert of a Has
  Role row, which all save the User; and the roles a Role Profile puts on the user, filled in before this hook runs);
- POS Profile validate: listing a user who already holds an accountant role;
- Role Profile validate: a profile that gives an accountant role to a cashier who uses it, or that holds both kinds.
Only the designated owner account (paris_erp.owner, D-033 R8-9) is outside this rule; the System Manager role alone is not.
Refusals: [CASHIER_NOT_ACCOUNTANT] (HTTP 403).

Review 3 F2: a holder of the PARIS Cashier role may combine it ONLY with the roles in CASHIER_ALLOWED_ROLES (an
allow-list; no System Manager exemption here): Auditor, PARIS Owner, Stock / Sales / Accounts / System managers and any
other role that reads or acts chain-wide are refused, through every route: the User (direct, frappe.client, /api/v1,
/api/v2), a Has Role row saved on its own (insert, set_value, PUT / PATCH), a Role Profile, and the POS Profile
listing. PARIS Branch Manager is on the list on purpose: a branch manager sells and approves through the cashier
screen of his own branches (D-025 #2 / #3), and the role is branch-restricted (branch.is_restricted).
Refusals: [CASHIER_ROLES] (HTTP 403)."""
import frappe
from frappe import _

from paris_erp.owner import is_owner

ACCOUNTS_ROLES = ("Accounts User", "Accounts Manager")
CASHIER_ROLE = "PARIS Cashier"
EXEMPT_ROLES = ("System Manager",)
CASHIER_ALLOWED_ROLES = {"PARIS Cashier", "PARIS Branch Manager", "All", "Guest", "Desk User"}


def _refuse_roles(user, extra):
    frappe.throw(_("[CASHIER_ROLES] {0} holds the PARIS Cashier role, which combines only with {1}; refused: {2}.").format(
        user, ", ".join(sorted(CASHIER_ALLOWED_ROLES - {"All", "Guest"})), ", ".join(sorted(extra))), frappe.PermissionError,
        title=_("Cashier roles"))


# Owner decision D-032 (2): an ALLOW-list for everyone on a sales screen (listed on a POS Profile), not a block-list:
# the cashier roles only. System Manager (the owner, who may open a shift himself) and Administrator are the exceptions.
LISTED_ALLOWED_ROLES = CASHIER_ALLOWED_ROLES   # D-033 (R8-9): System Manager is not on the list; only the designated owner account is exempt


def _check_keeper_roles(user, roles):
    """D-075 / D-057: a PARIS Stock Keeper holds that role and nothing else (no cashier, manager, accountant, Stock / Purchase role). Allow-list, owner exempt."""
    from paris_erp.stock_keeper_logic import keeper_forbidden_roles

    extra = keeper_forbidden_roles(roles)
    if extra and not is_owner(user):
        frappe.throw(_("[ROLE_COMBINATION] {0} holds the PARIS Stock Keeper role, which combines with no other role; refused: {1}.").format(user, ", ".join(sorted(extra))),
                     frappe.PermissionError, title=_("Stock keeper roles"))


def _check_cashier_roles(user, roles, listed=None):
    roles = set(roles)
    _check_keeper_roles(user, roles)
    if is_owner(user):
        return
    if CASHIER_ROLE in roles and roles - CASHIER_ALLOWED_ROLES:
        _refuse_roles(user, roles - CASHIER_ALLOWED_ROLES)
    extra = roles - LISTED_ALLOWED_ROLES
    if not extra:
        return
    if listed is None:
        listed = bool(user) and _listed_on_profile(user)
    if listed:
        frappe.throw(_("[CASHIER_ROLES] {0} is on a sales screen (listed on a POS Profile): the roles allowed there are {1}; "
                       "refused: {2}. Give the user the PARIS Cashier role (D-032).").format(
            user, ", ".join(sorted(LISTED_ALLOWED_ROLES - {"All", "Guest"})), ", ".join(sorted(extra))),
            frappe.PermissionError, title=_("Cashier roles"))


def _refuse(msg):
    frappe.throw(_("[CASHIER_NOT_ACCOUNTANT] {0} A cashier never holds an accountant role (owner decision D-026).").format(msg),
                 frappe.PermissionError, title=_("Cashier and accountant"))


def _exempt(user, roles):
    return is_owner(user)           # D-033 (R8-9): the designated owner account, not the System Manager role


def _listed_on_profile(user, exclude_profile=None):
    filters = {"user": user, "parenttype": "POS Profile"}
    if exclude_profile:
        filters["parent"] = ["!=", exclude_profile]
    return bool(frappe.get_all("POS Profile User", filters=filters, limit=1))


def validate_user(doc, method=None):
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    roles = {r.role for r in (doc.get("roles") or [])}
    _check_cashier_roles(doc.name, roles)
    from paris_erp.cost_guard import validate_roles

    validate_roles(doc.name, roles)            # D-057 RA-15 (F): no Stock / Purchase role for PARIS staff
    if _exempt(doc.name, roles) or not roles & set(ACCOUNTS_ROLES):
        return
    if CASHIER_ROLE in roles:
        _refuse(_("{0} would hold {1} and an accountant role.").format(doc.name, CASHIER_ROLE))
    if doc.name and _listed_on_profile(doc.name):
        _refuse(_("{0} is a cashier on a POS Profile and cannot get an accountant role.").format(doc.name))


def validate_pos_profile(doc, method=None):
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    for row in doc.get("applicable_for_users") or []:
        if not row.user:
            continue
        roles = frappe.get_roles(row.user)
        _check_cashier_roles(row.user, roles, listed=True)
        if not _exempt(row.user, roles) and set(roles) & set(ACCOUNTS_ROLES):
            _refuse(_("{0} holds an accountant role and cannot be a cashier of {1}.").format(row.user, doc.name))


def validate_pos_profile_user(doc, method=None):
    """Review 8 R8-2: a POS Profile User row (one listing of a user on a sales screen) is itself checked: the allow-list for
    everyone listed (D-032 (2)) and the cashier-is-never-an-accountant rule (D-026 #5). The parent POS Profile validate
    checks the same for every row it saves; this covers a row that is saved on its own (also refused by
    paris_erp.child_guard on every route; here as the second layer, so that the rule holds even if that one is bypassed).
    `doc` may be a plain dict (bench execute): only .get is used."""
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
        return
    user = doc.get("user")
    if not user:
        return
    roles = frappe.get_roles(user)
    _check_cashier_roles(user, roles, listed=True)
    if not _exempt(user, roles) and set(roles) & set(ACCOUNTS_ROLES):
        _refuse(_("{0} holds an accountant role and cannot be a cashier of {1}.").format(user, doc.get("parent") or "a POS Profile"))


def _profile_users(name):
    users = set(frappe.get_all("User Role Profile", filters={"role_profile": name, "parenttype": "User"}, pluck="parent"))
    users.update(frappe.get_all("User", filters={"role_profile_name": name}, pluck="name"))
    return users


def validate_has_role(doc, method=None):
    """A Has Role row saved on its own (insert / set_value / PUT / PATCH of the child, not through its User)."""
    if frappe.flags.in_install or frappe.flags.in_migrate or doc.parenttype != "User" or not doc.parent:
        return
    others = set(frappe.get_all("Has Role", filters={"parent": doc.parent, "parenttype": "User", "name": ["!=", doc.name or ""]}, pluck="role"))
    roles = others | {doc.role}
    _check_cashier_roles(doc.parent, roles)
    from paris_erp.cost_guard import validate_roles

    validate_roles(doc.parent, roles)          # D-057 RA-15 (F)
    if not _exempt(doc.parent, roles) and roles & set(ACCOUNTS_ROLES) and (CASHIER_ROLE in roles or _listed_on_profile(doc.parent)):
        _refuse(_("{0} is a cashier and cannot get an accountant role.").format(doc.parent))


def validate_role_profile(doc, method=None):
    """Review 8 R8-7: a refused edit of a Role Profile reaches the editor as the error of his own request (403) AND is an
    exception in the owner's report: written after the request ends (the refusal rolls the transaction back, and a
    document hook cannot commit), see paris_erp.audit_log.defer / flush_deferred."""
    try:
        _validate_role_profile(doc)
    except frappe.PermissionError as e:
        from paris_erp.audit_log import defer

        defer("control_change_refused", "Role Profile", doc.name, reason=None,
              details={"refused": True, "attempted_by": frappe.session.user, "roles_attempted": sorted(r.role for r in (doc.get("roles") or [])),
                       "error": " ".join(str(e).split())[:400], "before": {"roles": sorted(frappe.get_all("Has Role", filters={"parent": doc.name or "", "parenttype": "Role Profile"}, pluck="role"))},
                       "after": {"roles": sorted(r.role for r in (doc.get("roles") or []))}})
        raise


def _validate_role_profile(doc):
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    roles = {r.role for r in (doc.get("roles") or [])}
    from paris_erp.stock_keeper_logic import keeper_forbidden_roles

    if keeper_forbidden_roles(roles):
        _check_keeper_roles(_("Role Profile {0}").format(doc.name), roles)
    if CASHIER_ROLE in roles and roles - CASHIER_ALLOWED_ROLES:
        _refuse_roles(_("Role Profile {0}").format(doc.name), roles - CASHIER_ALLOWED_ROLES)
    if roles - CASHIER_ALLOWED_ROLES and doc.name and frappe.db.exists("Role Profile", doc.name):
        # Review 8 R8-7: the allow-list for everyone LISTED on a POS Profile, not only for holders of PARIS Cashier. Frappe
        # re-saves a profile's users in a background job, where a refusal would never reach the person editing the
        # profile: the edit itself fails here, loudly. The roles a user would hold afterwards: his own, without what this
        # profile gave him so far, plus what it gives him now.
        before = set(frappe.get_all("Has Role", filters={"parent": doc.name, "parenttype": "Role Profile"}, pluck="role"))
        for user in sorted(_profile_users(doc.name)):
            if is_owner(user):
                continue
            after = (set(frappe.get_roles(user)) - (before - roles)) | roles
            _check_cashier_roles(user, after)
    if not roles & set(ACCOUNTS_ROLES):
        return
    if CASHIER_ROLE in roles:
        _refuse(_("Role Profile {0} would give both {1} and an accountant role.").format(doc.name, CASHIER_ROLE))
    users = set()
    if doc.name and frappe.db.exists("Role Profile", doc.name):
        users.update(frappe.get_all("User Role Profile", filters={"role_profile": doc.name, "parenttype": "User"}, pluck="parent"))
        users.update(frappe.get_all("User", filters={"role_profile_name": doc.name}, pluck="name"))
    for user in users:
        user_roles = frappe.get_roles(user)
        if _exempt(user, user_roles):
            continue
        if CASHIER_ROLE in user_roles or _listed_on_profile(user):
            _refuse(_("Role Profile {0} is used by the cashier {1}.").format(doc.name, user))


@frappe.whitelist()
def listed_users_outside_allow_list():
    """D-032 (2) migration aid for the owner: users listed on a POS Profile who hold a role outside the allow-list
    (to be moved to PARIS Cashier before they can be listed again)."""
    frappe.only_for(("System Manager",))
    out = []
    for user in sorted(set(frappe.get_all("POS Profile User", filters={"parenttype": "POS Profile"}, pluck="user"))):
        roles = set(frappe.get_roles(user))
        extra = roles - LISTED_ALLOWED_ROLES
        if not is_owner(user) and extra:
            out.append({"user": user, "roles_outside_allow_list": sorted(extra)})
    return out
