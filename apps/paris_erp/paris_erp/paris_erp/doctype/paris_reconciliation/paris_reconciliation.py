"""PARIS Reconciliation (F8, D-082): the rules are in paris_erp/reconcile.py."""
import frappe
from frappe.model.document import Document


class PARISReconciliation(Document):
    def validate(self):
        from paris_erp import reconcile

        reconcile.validate_doc(self)

    def on_trash(self):
        frappe.throw("[PERMISSION] A reconciliation is kept as a record; it is never deleted.", frappe.PermissionError)
