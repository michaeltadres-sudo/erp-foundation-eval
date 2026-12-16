"""PARIS Alert Heartbeat (B6, R5-03, paris_erp/alert_mail.py): one row ('app') whose beat_ts the application rewrites every minute while the owner's alert
e-mails are on. The OUTSIDE monitor (scripts/paris_alert_monitor.py, on the standby / witness host) reads it with a login that may read this table only, and
mails the owner when it is too old (the scheduler or the site is stuck). Written by paris_erp.alert_mail only (a raw statement); never through the desk."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISAlertHeartbeat(Document):
    def validate(self):
        if not self.flags.get("paris_backup_write") and not (frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch):
            frappe.throw(_("[ACCESS_OWNER_ONLY] The alert heartbeat is written by the application only."), frappe.PermissionError)

    def on_trash(self):
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[ACCESS_OWNER_ONLY] The alert heartbeat is not deleted."), frappe.PermissionError)
