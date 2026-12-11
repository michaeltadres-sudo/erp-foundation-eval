"""PARIS Backup Settings (D-087): changed only through paris_erp.backup.save_settings (owner, capability BKP-SETTINGS, step-up). Any other save (a System Manager on the
desk, REST, import) is refused, logged and alerted by paris_erp.backup.guard_settings."""
import frappe
from frappe.model.document import Document


class PARISBackupSettings(Document):
    def validate(self):
        from paris_erp import backup

        backup.guard_settings(self)
