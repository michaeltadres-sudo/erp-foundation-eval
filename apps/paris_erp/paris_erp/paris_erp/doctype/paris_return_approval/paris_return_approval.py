"""PARIS Return Approval (paris_erp.api.pos: request_return_approval, decide_return_approval, submit_return). Every
change goes through the cashier API (request, decision by the receiving branch's manager, single use); no role has
write access and this controller refuses a save from anywhere else. track_changes keeps the full history."""
import frappe
from frappe import _
from frappe.model.document import Document


class PARISReturnApproval(Document):
    def validate(self):
        from paris_erp.pos_guard import in_cashier_api

        if not in_cashier_api():
            frappe.throw(_("[APPROVAL_API_ONLY] A return approval is requested, decided and used only through the PARIS cashier API."),
                         frappe.PermissionError)

    def on_trash(self):
        frappe.throw(_("[APPROVAL_API_ONLY] A return approval cannot be deleted."), frappe.PermissionError)
