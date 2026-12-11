"""F15: the anomaly rules start at their defaults (stored once, so a later save of PARIS Settings by anyone does not read them as an owner's change)."""
import frappe

from paris_erp import anomaly_logic as L


def execute():
    frappe.reload_doc("paris_erp", "doctype", "paris_settings")
    defaults = {f"anomaly_{r['id']}_on": 1 for r in L.RULES}
    defaults.update({f"anomaly_{r['id']}_threshold": r["threshold"] for r in L.RULES})
    defaults.update({"anomaly_work_start": L.WORK_START, "anomaly_work_end": L.WORK_END})
    for f, v in defaults.items():
        if frappe.db.get_single_value("PARIS Settings", f) in (None, ""):
            frappe.db.set_single_value("PARIS Settings", f, v)
