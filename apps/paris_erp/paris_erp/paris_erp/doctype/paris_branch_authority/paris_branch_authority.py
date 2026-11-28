"""PARIS Branch Authority (owner decision D-025 #3): a PARIS Branch Manager approves cash withdrawals only for the
branches whose POS Profiles list him. Any other branch needs one of these rows, created by a System Manager, enabled on
purpose (off by default), with a reason; the doctype tracks every change and paris_erp.api.pos logs every use."""
import frappe
from frappe import _
from frappe.model.document import Document

from paris_erp.branch import MANAGER_ROLE


class PARISBranchAuthority(Document):
    def validate(self):
        if not frappe.db.exists("Has Role", {"parent": self.user, "parenttype": "User", "role": MANAGER_ROLE}):
            frappe.throw(_("[BAD_PAYLOAD] {0} is not a {1}").format(self.user, MANAGER_ROLE))
        if len((self.reason or "").strip()) < 10:
            frappe.throw(_("[BAD_PAYLOAD] Give the reason for this authority (at least 10 characters)."))
        if self.is_new():
            self.granted_by = frappe.session.user
        elif self.granted_by != frappe.db.get_value(self.doctype, self.name, "granted_by"):
            frappe.throw(_("[BAD_PAYLOAD] Granted By cannot be changed."))

    def on_trash(self):
        frappe.throw(_("A branch authority is disabled, not deleted, so its history stays."))
