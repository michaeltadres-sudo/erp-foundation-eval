"""The cashier is never an accountant (owner decision D-026 #5), enforced on the server.

A cashier is a user listed on a POS Profile (Applicable for Users) or holding the PARIS Cashier role. An accountant role
is Accounts User or Accounts Manager. No user may be both, whichever way the roles arrive:
- User validate: the user's roles as they will be saved (direct edit, frappe.client.save / set_value / insert of a Has
  Role row, which all save the User; and the roles a Role Profile puts on the user, filled in before this hook runs);
- POS Profile validate: listing a user who already holds an accountant role;
- Role Profile validate: a profile that gives an accountant role to a cashier who uses it, or that holds both kinds.
Users holding System Manager (and Administrator) are outside this rule: they are the owner / administrators.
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
LISTED_ALLOWED_ROLES = CASHIER_ALLOWED_ROLES | {"System Manager"}


def _check_cashier_roles(user, roles, listed=None):
    roles = set(roles)
    if user == "Administrator":
        return
    if CASHIER_ROLE in roles and roles - CASHIER_ALLOWED_ROLES:
        _refuse_roles(user, roles - CASHIER_ALLOWED_ROLES)
    extra = roles - LISTED_ALLOWED_ROLES
    if "System Manager" in roles or not extra:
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
    return user == "Administrator" or bool(set(roles) & set(EXEMPT_ROLES))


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
    if not _exempt(doc.parent, roles) and roles & set(ACCOUNTS_ROLES) and (CASHIER_ROLE in roles or _listed_on_profile(doc.parent)):
        _refuse(_("{0} is a cashier and cannot get an accountant role.").format(doc.parent))


def validate_role_profile(doc, method=None):
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    roles = {r.role for r in (doc.get("roles") or [])}
    if CASHIER_ROLE in roles and roles - CASHIER_ALLOWED_ROLES:
        _refuse_roles(_("Role Profile {0}").format(doc.name), roles - CASHIER_ALLOWED_ROLES)
    if roles - CASHIER_ALLOWED_ROLES and doc.name and frappe.db.exists("Role Profile", doc.name):
        for user in _profile_users(doc.name):
            if user != "Administrator" and CASHIER_ROLE in frappe.get_roles(user):
                _refuse_roles(user, roles - CASHIER_ALLOWED_ROLES)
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
        if user != "Administrator" and "System Manager" not in roles and extra:
            out.append({"user": user, "roles_outside_allow_list": sorted(extra)})
    return out
