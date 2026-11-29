"""Review 8 R8-4: a site that has the setup load mode on from before this rule gets an end date for it (today + the days in
PARIS Settings, default 14), logged. Idempotent: does nothing when the mode is off or already has an end date."""
import frappe


def execute():
    if not frappe.db.exists("DocType", "PARIS Settings"):
        return
    from paris_erp.limits import expire_setup_load_mode

    expire_setup_load_mode()        # "armed" the first time; "on" / "off" / "expired" afterwards (a mode past its date is switched off)
