"""D-051 repair round A (RA-1 / RA-4): store the access guard mode explicitly (see install.ensure_mode_row). Idempotent."""
import frappe


def execute():
    if not frappe.db.exists("DocType", "PARIS Settings"):
        return
    from paris_erp.install import ensure_mode_row

    ensure_mode_row(only_if_initialised=True)
