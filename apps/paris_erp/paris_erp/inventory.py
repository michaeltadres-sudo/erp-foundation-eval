"""D-041 WP2: the inventory of standing access (design G.2), as data for the owner. It changes nothing: it lists who holds what today so that the owner can
review it before enforcement (WP3) starts. Owner only (the designated owner, or Administrator while none is designated); bench is allowed."""
import frappe
from frappe.utils import add_days, now_datetime

from paris_erp import access_registry as REG
from paris_erp.owner import is_owner


def _owner_only():
    if getattr(frappe.local, "request", None) and not is_owner():
        frappe.throw(frappe._("The access inventory is for the owner account only."), frappe.PermissionError)


def _holders(role):
    return sorted(set(frappe.get_all("Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent")))


@frappe.whitelist(methods=["GET", "POST"])
def report():
    """Every standing access the owner should know about, as lists."""
    if getattr(frappe.local, "request", None):
        frappe.only_for("System Manager")          # the permission gate; the owner test is the rule
    _owner_only()
    enabled = set(frappe.get_all("User", filters={"enabled": 1}, pluck="name"))
    since = add_days(now_datetime(), -90)
    admin_logins = frappe.get_all("Activity Log", filters={"user": "Administrator", "operation": "Login", "creation": [">=", since]},
                                  fields=["creation", "ip_address", "status"], order_by="creation desc", limit_page_length=200)
    owner_users = set(frappe.get_all("Custom DocPerm", filters={"owner": "Administrator"}, pluck="name"))
    return {
        "system_managers": [u for u in _holders("System Manager") if u in enabled],
        "sensitive_roles": {r: [u for u in _holders(r) if u in enabled] for r in REG.SENSITIVE_ROLES},
        "administrator_logins_90d": [{"at": str(r.creation), "ip": r.ip_address, "status": r.status} for r in admin_logins],
        "api_keys": sorted(frappe.get_all("User", filters={"api_key": ["is", "set"], "enabled": 1}, pluck="name")),
        "oauth_tokens": frappe.get_all("OAuth Bearer Token", filters={"status": "Active"}, fields=["user", "client", "expiration_time"], limit_page_length=200),
        "impersonate_perms": frappe.get_all("Custom DocPerm", filters={"impersonate": 1}, fields=["parent", "role"]) if frappe.get_meta("Custom DocPerm").has_field("impersonate") else [],
        "custom_docperms_not_by_owner": [r.name for r in frappe.get_all("Custom DocPerm", fields=["name", "owner"], limit_page_length=1000) if r.name not in owner_users],
        "accountants": sorted(set(_holders("Accounts User")) | set(_holders("Accounts Manager"))),
        "figures_grants": frappe.get_all("PARIS Figures Grant", fields=["name", "user"], limit_page_length=200),
        "stock_chain_grants": frappe.get_all("PARIS Stock Chain Grant", fields=["name", "user"], limit_page_length=200) if frappe.db.table_exists("PARIS Stock Chain Grant") else [],
        "mode": "audit",
    }
