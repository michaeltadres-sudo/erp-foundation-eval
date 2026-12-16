"""PARIS Customer Statement (F11, D-083): written by paris_erp.statements only; the rules are there."""
from frappe.model.document import Document

from paris_erp import statements


class PARISCustomerStatement(Document):
    def before_insert(self):
        statements.guard_record(self, "insert")

    def validate(self):
        statements.guard_record(self, "change")

    def on_trash(self):
        statements.guard_record(self, "delete")

    def before_rename(self, old, new, merge=False):
        statements.guard_record(self, "rename")
