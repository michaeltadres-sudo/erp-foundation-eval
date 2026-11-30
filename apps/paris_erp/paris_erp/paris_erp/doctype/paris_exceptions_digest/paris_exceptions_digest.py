"""PARIS Exceptions Digest (paris_erp/exceptions_report.py): one per day, written by the server only (the scheduled
job or the owner's rebuild); no role creates, changes or deletes one by hand."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISExceptionsDigest(Document):
    def validate(self):
        if not self.flags.get("paris_exceptions_digest"):
            frappe.throw(_("[DIGEST_READ_ONLY] The daily exceptions digest is written by the server only."), frappe.PermissionError)

    def on_trash(self):
        # review 8 R8-5: nobody deletes a digest, Administrator included (only removing the whole app does)
        if not frappe.flags.in_uninstall:
            frappe.throw(_("[DIGEST_READ_ONLY] The daily exceptions digest is not deleted (not even by Administrator)."), frappe.PermissionError)
