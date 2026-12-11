"""PARIS Damaged Lot (F31, D-086): written by paris_erp.damaged only; never changed, deleted or renamed afterwards (Administrator included)."""
from frappe.model.document import Document


class PARISDamagedLot(Document):
    def validate(self):
        from paris_erp import damaged

        damaged.validate_lot(self)

    def on_trash(self):
        from paris_erp import damaged

        damaged.on_trash_lot(self)

    def before_rename(self, old, new, merge=False):
        from paris_erp import damaged

        damaged.before_rename_lot(self, old, new, merge)
