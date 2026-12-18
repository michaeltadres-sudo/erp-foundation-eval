"""PARIS Supplier Alert (F13, D-083): rows written by paris_erp.supplier_watch only; never changed by hand, deleted or renamed."""
from frappe.model.document import Document

from paris_erp import supplier_watch


class PARISSupplierAlert(Document):
    def validate(self):
        supplier_watch.validate_row(self)

    def on_trash(self):
        supplier_watch.refuse_change(self)

    def before_rename(self, old, new, merge=False):
        supplier_watch.refuse_change(self)
