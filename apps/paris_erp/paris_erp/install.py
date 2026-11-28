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


# Owner decisions D-025 #5 (1,500: a PROPOSED default) and #7.
LIMIT_DEFAULTS = {"cash_out_shift_limit": 1500, "gift_card_max_balance": 5000}


def ensure_settings_default():
    # A Single has no stored value until it is first saved; store the documented defaults once.
    for field, value in dict({FEATURE_FIELD: 1}, **LIMIT_DEFAULTS).items():
        stored = frappe.db.sql("select value from `tabSingles` where doctype=%s and field=%s", (SETTINGS, field))
        if not stored:
            frappe.db.set_single_value(SETTINGS, field, value)


# (doctype, fieldname) that paris_erp queries with locking reads; see patches/add_closing_opening_index.py.
INDEXES = [("POS Closing Entry", "pos_opening_entry")]


def ensure_indexes():
    """Create each index once, and record search_index=1 as a Property Setter (module PARIS ERP, so uninstall-app
    removes it). Without that record Frappe's schema sync drops an index on a field whose search_index is 0."""
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter

    for doctype, field in INDEXES:
        frappe.db.add_index(doctype, [field])   # named `<field>_index`, as Frappe's own search_index; no-op if present
        filters = {"doc_type": doctype, "field_name": field, "property": "search_index"}
        name = frappe.db.get_value("Property Setter", filters, "name")
        if not name:
            name = make_property_setter(doctype, field, "search_index", "1", "Check", validate_fields_for_doctype=False).name
        elif frappe.db.get_value("Property Setter", name, "value") != "1":
            frappe.db.set_value("Property Setter", name, "value", "1")
        frappe.db.set_value("Property Setter", name, "module", "PARIS ERP")


# Approves cash moves above the POS Profile cap. Deliberately not "Sales Manager": ERPNext 16 lets only Sales Manager
# open and close a POS shift, so every cashier holds that role and could approve their own cash out.
APPROVER_ROLE = "PARIS Branch Manager"


# Owner decision D-026: the owner may approve a cross-branch return (#3); a cashier role that may never be combined with
# an Accounts role (#5, paris_erp.roles).
OTHER_ROLES = ("PARIS Owner", "PARIS Cashier")


def ensure_roles():
    for role in (APPROVER_ROLE,) + OTHER_ROLES:
        if not frappe.db.exists("Role", role):
            frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)


def after_install():
    ensure_custom_fields()
    ensure_settings_default()
    ensure_indexes()   # install marks patches as done without running them, so the index is created here too
    ensure_roles()


def after_migrate():
    ensure_roles()
    ensure_settings_default()


def before_uninstall():
    """The User Permission rows that paris_erp.branch made go with the app (they would keep restricting the users)."""
    from paris_erp.branch import remove_user_permissions

    remove_user_permissions()


def after_uninstall():
    """Rebuild the "Installed Applications" table once the removal is committed. Frappe rebuilds it inside the uninstall
    transaction from the cached `installed_apps` default; a worker that re-reads the old (still committed) value into the
    cache at that moment makes it list paris_erp again (seen in the paris-erp workflow after its stop/start step).
    After the commit, the cache can only be refilled with the new value."""
    frappe.clear_cache()
    frappe.get_single("Installed Applications").update_versions()
    frappe.db.commit()
