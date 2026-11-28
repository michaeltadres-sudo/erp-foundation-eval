"""The cashier is never an accountant (owner decision D-026 #5), enforced on the server.

A cashier is a user listed on a POS Profile (Applicable for Users) or holding the PARIS Cashier role. An accountant role
is Accounts User or Accounts Manager. No user may be both, whichever way the roles arrive:
- User validate: the user's roles as they will be saved (direct edit, frappe.client.save / set_value / insert of a Has
  Role row, which all save the User; and the roles a Role Profile puts on the user, filled in before this hook runs);
- POS Profile validate: listing a user who already holds an accountant role;
- Role Profile validate: a profile that gives an accountant role to a cashier who uses it, or that holds both kinds.
Users holding System Manager (and Administrator) are outside this rule: they are the owner / administrators.
Refusals: [CASHIER_NOT_ACCOUNTANT] (HTTP 403)."""
import frappe
from frappe import _

ACCOUNTS_ROLES = ("Accounts User", "Accounts Manager")
CASHIER_ROLE = "PARIS Cashier"
EXEMPT_ROLES = ("System Manager",)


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
        if not _exempt(row.user, roles) and set(roles) & set(ACCOUNTS_ROLES):
            _refuse(_("{0} holds an accountant role and cannot be a cashier of {1}.").format(row.user, doc.name))


def validate_role_profile(doc, method=None):
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    roles = {r.role for r in (doc.get("roles") or [])}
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
