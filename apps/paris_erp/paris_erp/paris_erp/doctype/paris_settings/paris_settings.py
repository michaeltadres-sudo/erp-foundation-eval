"""PARIS Settings. Its limits (shift cash-out limit, gift card maximum) are changed by the owner only (permission level
1) and each change needs a fresh reason and is logged with the values before and after (D-027 B, paris_erp/limits.py)."""
from frappe.model.document import Document

from paris_erp import limits, morning_summary


class PARISSettings(Document):
    def validate(self):
        limits.validate_settings(self)
        morning_summary.validate_settings(self)        # F20: the morning summary is the owner's alone

    def on_update(self):
        limits.on_update_settings(self)
