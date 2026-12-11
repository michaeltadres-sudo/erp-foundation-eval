"""PARIS Damaged Warehouse (F31, D-086): the owner's setting of each branch's damaged-goods warehouse (paris_erp.damaged.validate_mapping)."""
from frappe.model.document import Document


class PARISDamagedWarehouse(Document):
    def validate(self):
        from paris_erp import damaged

        damaged.validate_mapping(self)

    def on_update(self):
        from paris_erp import damaged

        damaged.on_update_mapping(self)

    def on_trash(self):
        from paris_erp import damaged

        damaged.on_trash_mapping(self)

    def before_rename(self, old, new, merge=False):
        from frappe import PermissionError, throw

        throw("[DMG_LOCKED] A damaged-warehouse setting is not renamed: make a new one.", PermissionError)
