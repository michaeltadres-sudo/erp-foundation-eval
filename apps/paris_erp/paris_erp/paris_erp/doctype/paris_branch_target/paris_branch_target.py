"""PARIS Branch Target (PBT, D-072: Michael 18-19 Dec 2026): the owner's sales target of one branch for one period. The owner alone reads and
writes it (paris_erp.branch_target); never shared, renamed or kept in a change history."""
from frappe.model.document import Document


class PARISBranchTarget(Document):
    def validate(self):
        from paris_erp import branch_target

        branch_target.validate_doc(self)

    def on_update(self):
        from paris_erp import branch_target

        branch_target.on_update_doc(self)

    def on_trash(self):
        from paris_erp import branch_target

        branch_target.on_trash_doc(self)

    def after_delete(self):
        from paris_erp import branch_target

        branch_target.after_delete_doc(self)

    def before_rename(self, old, new, merge=False):
        from paris_erp import branch_target

        branch_target.before_rename_doc(self, old, new, merge)
