"""PARIS Pay Adjustment (D-146): written only through paris_erp.payroll (record_adjustment, decide_adjustment); never deleted."""
from frappe.model.document import Document

from paris_erp import payroll


class PARISPayAdjustment(Document):
    def validate(self):
        payroll.validate_adjustment(self)

    def on_trash(self):
        payroll.on_trash_locked(self)
