"""PARIS Damaged Loss Account (F31, D-086): the owner's setting of each company's damaged-goods loss account (paris_erp.damaged.validate_loss)."""
from frappe.model.document import Document


class PARISDamagedLossAccount(Document):
    def validate(self):
        from paris_erp import damaged

        damaged.validate_loss(self)

    def on_update(self):
        from paris_erp import damaged

        damaged.on_update_loss(self)

    def on_trash(self):
        from paris_erp import damaged

        damaged.on_trash_loss(self)

    def before_rename(self, old, new, merge=False):
        from frappe import PermissionError, throw

        throw("[DMG_LOCKED] A loss-account setting is not renamed: make a new one.", PermissionError)
