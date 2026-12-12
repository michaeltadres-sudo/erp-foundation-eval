"""PARIS Stocktake Count (F4, D-079): written by paris_erp.stocktake only; never changed, deleted or renamed by hand (Administrator included)."""
from frappe.model.document import Document


class PARISStocktakeCount(Document):
    def validate(self):
        from paris_erp import stocktake

        stocktake.validate_doc(self)

    def on_trash(self):
        from paris_erp import stocktake

        stocktake.on_trash_doc(self)

    def before_rename(self, old, new, merge=False):
        from paris_erp import stocktake

        stocktake.before_rename_doc(self, old, new, merge)
