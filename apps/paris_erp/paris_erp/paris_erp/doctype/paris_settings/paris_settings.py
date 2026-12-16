"""PARIS Settings. Its limits (shift cash-out limit, gift card maximum) are changed by the owner only (permission level
1) and each change needs a fresh reason and is logged with the values before and after (D-027 B, paris_erp/limits.py)."""
from frappe.model.document import Document

from paris_erp import anomaly, limits
from paris_erp import overdue
from paris_erp import limits, morning_summary


class PARISSettings(Document):
    def validate(self):
        overdue.validate_settings(self)          # F7: the overdue controls make sense (their change is logged by limits like every limit)
        limits.validate_settings(self)
        anomaly.validate_settings(self)        # F15: the anomaly rules are the owner's alone
        from paris_erp import supplier_watch

        supplier_watch.validate_settings(self)      # F13 (D-083): the supplier alert settings are the owner's
        morning_summary.validate_settings(self)        # F20: the morning summary is the owner's alone

    def on_update(self):
        limits.on_update_settings(self)
