"""Install steps for paris_erp. Every step is idempotent, so running it again changes nothing."""
import json
import os

import frappe

SETTINGS = "PARIS Settings"
FEATURE_FIELD = "enable_cash_difference_posting"
_KEEP = ("fieldname", "fieldtype", "label", "options", "description", "insert_after", "read_only", "no_copy",
         "search_index", "module", "allow_on_submit", "unique", "print_hide")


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


def after_install():
    ensure_custom_fields()
    ensure_settings_default()
