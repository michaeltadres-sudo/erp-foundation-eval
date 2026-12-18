"""PARIS Commission Rule (F5, D-080): written by paris_erp.sales_team only; never changed, deleted or renamed by hand (Administrator included)."""
from frappe.model.document import Document


class PARISCommissionRule(Document):
    def validate(self):
        from paris_erp import sales_team

        sales_team.validate_doc(self)

    def on_trash(self):
        from paris_erp import sales_team

        sales_team.on_trash_doc(self)

    def before_rename(self, old, new, merge=False):
        from paris_erp import sales_team

        sales_team.before_rename_doc(self, old, new, merge)
