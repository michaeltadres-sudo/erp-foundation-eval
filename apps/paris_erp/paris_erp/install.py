"""Install steps for paris_erp. Every step is idempotent, so running it again changes nothing."""
import json
import os

import frappe

SETTINGS = "PARIS Settings"
FEATURE_FIELD = "enable_cash_difference_posting"
_KEEP = ("fieldname", "fieldtype", "label", "options", "description", "insert_after", "read_only", "no_copy",
         "search_index", "module", "allow_on_submit", "unique", "print_hide", "default", "permlevel")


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
LIMIT_DEFAULTS = {"season_required": 1, "cash_out_shift_limit": 1500, "gift_card_max_balance": 5000, "setup_load_mode_days": 14, "mutual_approval_window_days": 7}
LIMIT_DEFAULTS.update({"supplier_price_alert_percent": 5, "supplier_price_require_approval": 0, "supplier_credit_note_days": 14})     # F13 (D-083)
LIMIT_DEFAULTS["advance_owner_limit"] = 2000      # F16 (D-083): a PROPOSED default; the owner sets his own limit (an open owner decision)
LIMIT_DEFAULTS["deposit_refund_rule"] = "Full refund"         # F21 (D-084): the refund rule until the owner chooses another (open owner decision)
LIMIT_DEFAULTS["obligation_reminder_days"] = 7      # F34 (D-086): the owner's default reminder, days before a due date (his setting)
LIMIT_DEFAULTS.update({"bank_rec_date_window_days": 3, "bank_rec_fee_tolerance": 0})      # F9 / D-083
LIMIT_DEFAULTS["discount_floor_cost_percent"] = 100       # F37: the discount floor = the cost itself until the owner changes it


def ensure_settings_default():
    # A Single has no stored value until it is first saved; store the documented defaults once.
    from paris_erp.supplier_score_logic import DEFAULTS as SSC_DEFAULTS      # F30 (D-086): a fresh install has the documented defaults, not 0
    from paris_erp.cashflow_logic import DEFAULTS as CASHFLOW_DEFAULTS      # F26 (D-085): a fresh install stores the documented default (0)
    from paris_erp.margin_logic import DEFAULTS as MARGIN_DEFAULTS      # F24 (D-085): a fresh install stores the documented default (0 = off)
    from paris_erp.size_curve_logic import DEFAULTS as SZC_DEFAULTS      # F23 (D-085): a fresh install has the documented defaults, not 0
    from paris_erp.auto_po_logic import DEFAULT_WEEKDAY as APO_DAY, DEFAULTS as APO_DEFAULTS      # F22 (D-085): defaults, not 0, on a fresh install
    from paris_erp import morning_summary_logic
    from paris_erp.dead_stock_logic import DEFAULTS as DSA_DEFAULTS      # F19 (D-084): a fresh install has the documented defaults, not 0
    from paris_erp import anomaly_logic
    from paris_erp.transfer_suggest_logic import DEFAULTS as TRS_DEFAULTS      # F18 (D-084): a fresh install has the documented defaults, not 0
    from paris_erp.season_pack_logic import DEFAULTS as SPK_DEFAULTS      # F14 (D-083): a fresh install has the documented defaults, not 0

    defaults = dict({FEATURE_FIELD: 1, "handover_late_hours": 24, "approvals_reminder_hours": 24, "damaged_supplier_notice": 0, "stocktake_small_max_pieces": 3, "stocktake_small_max_percent": 1}, **LIMIT_DEFAULTS, **SPK_DEFAULTS, **TRS_DEFAULTS, **DSA_DEFAULTS, **APO_DEFAULTS, apo_weekday=APO_DAY, **SZC_DEFAULTS, **MARGIN_DEFAULTS, **CASHFLOW_DEFAULTS, **SSC_DEFAULTS)
    # F25 (D-085): handover_late_hours 24 above: an unconfirmed cash handover is late after 24 hours until the owner says otherwise
    # F29 (D-086): approvals_reminder_hours 24 above: the inbox reminds the owner of requests waiting more than 24 hours until he says otherwise
    # F31 (D-086): damaged_supplier_notice 0 above: supplier notices of damaged-goods claims are off until the owner switches them on
    # F4 (D-079): the small-difference limits of the monthly stocktake (3 pieces per item, 1 % of the pieces counted) until the owner sets them (keys in the dict above)
    defaults.update({"campaign_consent_by_number": 1})      # D-138 (2): a customer who left his number agrees to offers, until he says stop
    defaults.update(anomaly_logic.defaults())        # F15: every anomaly rule on, at the documented threshold, from the first day
    defaults.update(morning_summary_logic.defaults())        # F20: on at 08:00 with five numbers, from the first day
    for field, value in defaults.items():
        stored = frappe.db.sql("select value from `tabSingles` where doctype=%s and field=%s", (SETTINGS, field))
        if not stored:
            frappe.db.set_single_value(SETTINGS, field, value)
    # F11 (D-083): the monthly statements' owner settings (fresh installs do not run patches): OFF, the owner switches them on; no wholesale
    # customer group is chosen for him (review Fable F11): until he picks one, only the customers he marks Always get a statement.
    from paris_erp import statement_logic

    for field, value in statement_logic.DEFAULTS.items():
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
OTHER_ROLES = ("PARIS Owner", "PARIS Cashier", "PARIS Stock Keeper",      # D-075: the per-branch stock keeper
               "PARIS WhatsApp Gateway")      # D-138 (2): the WhatsApp provider's account that reports incoming stop messages (no other right)


def ensure_roles():
    for role in (APPROVER_ROLE,) + OTHER_ROLES:
        if not frappe.db.exists("Role", role):
            frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 0 if role == "PARIS WhatsApp Gateway" else 1}).insert(ignore_permissions=True)


# Review 2 (P01, Q11): the PARIS Cashier is a dedicated least-privilege role: no Sales User, no Stock User, no Sales
# Manager. It reads and writes only what the cashier API does with the cashier's own permissions (Sales Invoice, the
# shift documents, a new customer and its contact) and reads the masters ERPNext's sale validation checks.
CASHIER_ROLE = "PARIS Cashier"
CASHIER_PERMS = {
    "Sales Invoice": ("read", "write", "create", "submit", "print"),
    # SHIFT-1 (D-132, Michael 20 Dec 2026): the rights held before SHIFT-1, unchanged; every opening the cashier makes, by open_shift or
    # by any other route, passes the same narrow PARIS checks (shift_open.check_opening, guard_opening). write and submit: ERPNext's
    # closing also saves the submitted opening's state with his permissions (shift_guard derives that state).
    "POS Opening Entry": ("read", "write", "create", "submit"),
    "POS Closing Entry": ("read", "write", "create", "submit"),
    "POS Profile": ("read", "select"),
    "Customer": ("read", "create", "select"),
    "Contact": ("read", "create", "write", "select"),
    "Item": ("read", "select"), "Item Price": ("read",), "Item Group": ("read", "select"), "Price List": ("read", "select"),
    "Warehouse": ("read", "select"), "Company": ("read", "select"), "Mode of Payment": ("read", "select"), "Account": ("select",),
    "UOM": ("read", "select"), "Currency": ("read", "select"), "Loyalty Program": ("read", "select"),
    "Customer Group": ("read", "select"), "Territory": ("read", "select"),
}
# D-075: the stock keeper works Stock Entry / Material Request of ONE branch (branch.py narrows every document and list to it). NO Stock Reconciliation, no ledger, no buying document,
# no cost (cost_guard level 2). Reads the masters a stock document needs.
KEEPER_PERMS = {
    "Stock Entry": ("read", "write", "create", "submit"), "Material Request": ("read", "write", "create", "submit"),     # R1-M3: no print until a live test shows a print view hides cost
    "Stock Entry Type": ("read", "select"), "Item": ("read", "select"), "Item Group": ("read", "select"), "UOM": ("read", "select"), "Warehouse": ("read", "select"),
    "Company": ("read", "select"), "Batch": ("read", "select"), "Serial No": ("select",), "Department": ("read", "select"), "Project": ("select",),     # R1-M4 / m4: link pickers only; no Bin (a keeper is denied it anyway)
}
# A branch manager sets a customer's credit limit (credit_guard) and reviews sync issues / cash moves of his branch.
MANAGER_PERMS = {"Customer": ("read", "write", "select")}
# Review 2 (C01) / D-025 Q8: the PARIS limit fields of a POS Profile are permission level 1, System Manager only.
# ERPNext gives System Manager no POS Profile permission at level 0, so without it the owner could not save a profile
# at all (and so not change a limit): read / write at level 0 too (no create, no delete).
# Owner decision D-033 (R8-8): the company-wide transaction figures ERPNext keeps on the Company (counts per day of the whole
# company's transactions, monthly sales totals) are permission level 1 on Company, readable by the owner roles only: a
# cashier or branch user reads the Company at level 0 and no longer gets these fields (REST, desk form, lists, exports).
COMPANY_FIGURE_FIELDS = ("transactions_annual_history", "total_monthly_sales", "sales_monthly_history")
COMPANY_FIGURE_READERS = ("System Manager", "PARIS Owner")
LIMIT_LEVEL_PERMS = {("POS Profile", "System Manager", 0): ("read", "write"), ("POS Profile", "System Manager", 1): ("read", "write"),
                     **{("Company", role, 1): ("read",) for role in COMPANY_FIGURE_READERS}}


def _rules():
    out = {}
    for dt, ptypes in CASHIER_PERMS.items():
        out[(dt, CASHIER_ROLE, 0)] = ptypes
    for dt, ptypes in MANAGER_PERMS.items():
        out[(dt, APPROVER_ROLE, 0)] = ptypes
    for dt, ptypes in KEEPER_PERMS.items():
        out[(dt, "PARIS Stock Keeper", 0)] = ptypes
    out.update(LIMIT_LEVEL_PERMS)
    from paris_erp.cost_guard import cost_rules

    out.update({k: v for k, v in cost_rules().items() if k not in out})       # D-057 RA-15: level-2 read of the cost fields
    return out


def ensure_company_figures():
    """D-033 (R8-8): Company's company-wide transaction figures move to permission level 1 (Property Setters of module PARIS
    ERP, removed again by uninstall-app)."""
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter

    for field in COMPANY_FIGURE_FIELDS:
        filters = {"doc_type": "Company", "field_name": field, "property": "permlevel"}
        name = frappe.db.get_value("Property Setter", filters, "name")
        if not name:
            name = make_property_setter("Company", field, "permlevel", "1", "Int", validate_fields_for_doctype=False).name
        elif frappe.db.get_value("Property Setter", name, "value") != "1":
            frappe.db.set_value("Property Setter", name, "value", "1")
        frappe.db.set_value("Property Setter", name, "module", "PARIS ERP")
    frappe.clear_cache(doctype="Company")


# SHIFT-1 (D-132): rights a PARIS role must not hold (a site set by hand still may have them set to 1; every migrate switches them off
# again). The cashier never cancels, deletes or amends a shift; he keeps create / submit behind the shift_open checks.
WITHDRAWN_PERMS = {("POS Opening Entry", CASHIER_ROLE, 0): ("cancel", "delete", "amend")}


def ensure_withdrawn():
    from frappe.permissions import update_permission_property

    for (dt, role, level), ptypes in WITHDRAWN_PERMS.items():
        row = frappe.db.get_value("Custom DocPerm", {"parent": dt, "role": role, "permlevel": level, "if_owner": 0}, ["name"] + list(ptypes), as_dict=True)
        if not row:
            continue
        for ptype in ptypes:
            if row.get(ptype):
                update_permission_property(dt, role, level, ptype, 0, validate=False)


def ensure_role_perms():
    from frappe.permissions import add_permission, update_permission_property

    for (dt, role, level), ptypes in _rules().items():
        if not frappe.db.exists("DocType", dt) or not frappe.db.exists("Role", role):
            continue
        if not frappe.db.exists("Custom DocPerm", {"parent": dt, "role": role, "permlevel": level, "if_owner": 0}):
            add_permission(dt, role, level)
        for ptype in ptypes:
            update_permission_property(dt, role, level, ptype, 1, validate=False)
    ensure_withdrawn()
    frappe.clear_cache()


def remove_role_perms():
    for (dt, role, level), _p in _rules().items():
        for name in frappe.get_all("Custom DocPerm", filters={"parent": dt, "role": role, "permlevel": level}, pluck="name"):
            frappe.delete_doc("Custom DocPerm", name, ignore_permissions=True, force=True)


def ensure_mode_row(only_if_initialised=False):
    """D-051 (RA-1 / RA-4): the access guard mode is stored EXPLICITLY (settings_read reads it raw; a missing row means damaged settings = enforce, nobody is the owner).
    Install writes `audit`. The patch for an existing site writes `audit` (the value it already had) only when other PARIS Settings rows exist, i.e. the settings were
    initialised before; a site whose settings were wiped is NOT healed silently by a migrate: the bench does that (access_control.restore_settings, logged)."""
    from paris_erp import settings_read

    if settings_read.raw("access_guard_mode") is not None:
        return False
    if only_if_initialised and not frappe.db.sql("select 1 from `tabSingles` where `doctype` = %s limit 1", (SETTINGS,)):
        return False
    frappe.db.set_single_value(SETTINGS, "access_guard_mode", "audit")
    return True


def after_install():
    ensure_custom_fields()
    ensure_settings_default()
    ensure_mode_row()
    # D-032 (5): a fresh install starts in the initial setup load mode; the owner switches it off when the setup is done.
    # (Not on migrate: an existing site never gets it switched on silently.)
    from paris_erp.limits import switch_on_at_install

    switch_on_at_install()      # review 8 R8-4: logged, with an end date (setup_load_mode_days, default 14)
    ensure_indexes()   # install marks patches as done without running them, so the index is created here too
    ensure_roles()
    from paris_erp import role_screens

    role_screens.ensure_roles()               # F36: PARIS Stock Keeper (D-075), PARIS Salesperson
    ensure_role_perms()
    ensure_company_figures()
    from paris_erp import labels

    labels.ensure_print_formats()      # F3
    from paris_erp.cost_guard import ensure_cost_fields

    ensure_cost_fields()
    from paris_erp import emergency

    emergency.expect_current()          # D-066: a fresh site's switches are the expected values


def after_migrate():
    ensure_roles()
    from paris_erp import role_screens

    role_screens.ensure_roles()               # F36: PARIS Stock Keeper (D-075), PARIS Salesperson
    ensure_role_perms()
    ensure_company_figures()
    ensure_settings_default()
    from paris_erp import capture_tools, cost_guard, labels

    labels.ensure_print_formats()             # F3

    cost_guard.ensure_cost_fields()           # D-057 RA-15
    capture_tools.purge()                     # D-057 NF-1: no recording survives a deploy
    from paris_erp import stepup

    stepup.retire_webcrypto_devices()         # D-062 RC-3: browser keys sign nothing any more; marked Revoked with one row
    from paris_erp import emergency

    if emergency._expected() is None:
        emergency.expect_current()            # D-066: the values a fresh or migrated site has are the expected ones (out-of-band changes are compared with them)


def before_uninstall():
    """The User Permission rows that paris_erp.branch made go with the app (they would keep restricting the users)."""
    from paris_erp.branch import remove_user_permissions

    remove_user_permissions()
    remove_role_perms()
    from paris_erp.cost_guard import remove_cost_fields

    remove_cost_fields()


def after_uninstall():
    """Rebuild the "Installed Applications" table once the removal is committed. Frappe rebuilds it inside the uninstall
    transaction from the cached `installed_apps` default; a worker that re-reads the old (still committed) value into the
    cache at that moment makes it list paris_erp again (seen in the paris-erp workflow after its stop/start step).
    After the commit, the cache can only be refilled with the new value."""
    frappe.clear_cache()
    frappe.get_single("Installed Applications").update_versions()
    frappe.db.commit()
