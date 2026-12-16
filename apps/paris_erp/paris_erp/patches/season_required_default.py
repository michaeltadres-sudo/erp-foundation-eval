"""RF1 B2: D-079 makes the season mandatory on every purchase line. A site that never stored PARIS Settings.season_required gets the value 1 now (idempotent:
a stored value, including the owner's 0, is never touched)."""
import frappe


def execute():
    if not frappe.db.sql("select 1 from `tabSingles` where doctype='PARIS Settings' and field='season_required'"):
        frappe.db.set_single_value("PARIS Settings", "season_required", 1)
