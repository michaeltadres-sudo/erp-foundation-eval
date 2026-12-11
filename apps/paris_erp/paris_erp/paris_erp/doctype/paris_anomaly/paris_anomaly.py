"""PARIS Anomaly (F15, D-083): the rules are in paris_erp.anomaly; rows are insert-only, written by the anomaly run."""
from frappe.model.document import Document

from paris_erp import anomaly


class PARISAnomaly(Document):
    def validate(self):
        anomaly.validate_row(self)

    def on_trash(self):
        anomaly.refuse_change(self)

    def before_rename(self, old, new, merge=False):
        anomaly.refuse_change(self)
