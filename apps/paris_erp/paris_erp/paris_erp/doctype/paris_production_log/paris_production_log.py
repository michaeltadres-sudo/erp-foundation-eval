"""PARIS Production Log (PIECE-1): written only through paris_erp.payroll.record_production / decide_production; never deleted."""
from frappe.model.document import Document

from paris_erp import payroll


class PARISProductionLog(Document):
    def validate(self):
        payroll.validate_production(self)

    def on_trash(self):
        payroll.on_trash_locked(self)
