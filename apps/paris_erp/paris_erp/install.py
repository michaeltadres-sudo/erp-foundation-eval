"""Install steps for paris_erp. Every step is idempotent, so running it again changes nothing."""
import json
import os

import frappe

SETTINGS = "PARIS Settings"
FEATURE_FIELD = "enable_cash_difference_posting"
_KEEP = ("fieldname", "fieldtype", "label", "options", "description", "insert_after", "read_only", "no_copy",
         "search_index", "module", "allow_on_submit", "unique", "print_hide", "default")


def custom_field_defs():
    """The custom fields, read from the same fixtures file that `migrate` imports."""
    with open(os.path.join(os.path.dirname(__file__), "fixtures", "custom_field.json"), encoding="utf-8") as f:
        rows = json.load(f)
    out = {}
    for r in rows:
        out.setdefault(r["dt"], []).append({k: r[k] for k in _KEEP if k in r})
    return out


def ensure_custom_fields():
    # Frappe imports fixtures only after after_install has run; create the fields here so they exist at once.
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields(custom_field_defs(), update=True)


def ensure_settings_default():
    # A Single has no stored value until it is first saved; store the documented default (on) once.
    stored = frappe.db.sql("select value from `tabSingles` where doctype=%s and field=%s", (SETTINGS, FEATURE_FIELD))
    if not stored:
        frappe.db.set_single_value(SETTINGS, FEATURE_FIELD, 1)


# Approves cash moves above the POS Profile cap. Deliberately not "Sales Manager": ERPNext 16 lets only Sales Manager
# open and close a POS shift, so every cashier holds that role and could approve their own cash out.
APPROVER_ROLE = "PARIS Branch Manager"


def ensure_roles():
    if not frappe.db.exists("Role", APPROVER_ROLE):
        frappe.get_doc({"doctype": "Role", "role_name": APPROVER_ROLE, "desk_access": 1}).insert(ignore_permissions=True)


def after_install():
    ensure_custom_fields()
    ensure_settings_default()
    ensure_roles()


def after_migrate():
    ensure_roles()


def after_uninstall():
    """Rebuild the "Installed Applications" table once the removal is committed. Frappe rebuilds it inside the uninstall
    transaction from the cached `installed_apps` default; a worker that re-reads the old (still committed) value into the
    cache at that moment makes it list paris_erp again (seen in the paris-erp workflow after its stop/start step).
    After the commit, the cache can only be refilled with the new value."""
    frappe.clear_cache()
    frappe.get_single("Installed Applications").update_versions()
    frappe.db.commit()
