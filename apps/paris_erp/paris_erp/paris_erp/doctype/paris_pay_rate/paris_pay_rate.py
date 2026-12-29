"""PARIS Pay Rate (D-146): the rules (owner only, a reason, logged, never deleted) are in paris_erp.payroll."""
from frappe.model.document import Document

from paris_erp import payroll


class PARISPayRate(Document):
    def validate(self):
        payroll.validate_rate(self)

    def on_update(self):
        payroll.on_update_rate(self)

    def on_trash(self):
        payroll.on_trash_locked(self)
