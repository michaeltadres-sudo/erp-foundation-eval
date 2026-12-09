"""Review E RE-1 (D-072): the open emergency requests and waiting recoveries made before the fix get their real-time deadline (epoch seconds, UTC) from the value
shown (PARIS time). The code reads the shown value the same way when the epoch field is empty; this patch only makes it explicit."""
import frappe

from paris_erp import clock


def execute():
    for doctype, fields, status in (("PARIS Emergency Request", ("active_until", "expires_at"), ("Active", "Waiting")), ("PARIS Owner Recovery", ("not_before",), ("Waiting",))):
        if not frappe.db.table_exists(doctype):
            continue
        frappe.reload_doc("paris_erp", "doctype", doctype.lower().replace(" ", "_"))
        for row in frappe.get_all(doctype, filters={"status": ["in", list(status)]}, fields=["name"] + [f for x in fields for f in (x, f"{x}_ts")]):
            for f in fields:
                if row.get(f) and not row.get(f"{f}_ts"):
                    frappe.db.set_value(doctype, row.name, f"{f}_ts", clock.to_ts(row.get(f)), update_modified=False)
