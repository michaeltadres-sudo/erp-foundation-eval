"""PARIS Health Settings (MON-1, D-133 (3)): the owner's thresholds and the update routine's schedule, plus the health job's own state.
Changed only through paris_erp.health.save_settings (the owner, logged) and by the jobs themselves (flag paris_health_writer); never through the desk."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISHealthSettings(Document):
    def validate(self):
        if not self.flags.get("paris_health_writer") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[OWNER_ONLY] The health settings are changed on the owner's health page only."), frappe.PermissionError)
