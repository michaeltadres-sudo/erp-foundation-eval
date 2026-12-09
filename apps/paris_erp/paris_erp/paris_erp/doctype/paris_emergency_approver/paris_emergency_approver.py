"""PARIS Emergency Approver (D-066): designated and removed by the designated owner only - the access guard's rule AC-EMERGENCY-APPROVER is ENFORCED in EVERY guard mode
(review E RE-3: an approved audit window included; his own session, a fresh step-up and his passkey). Never the owner, Administrator or a never-list account. Removing the designation revokes the approver's passkeys."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime


class PARISEmergencyApprover(Document):
    def validate(self):
        from paris_erp import capabilities
        from paris_erp.owner import is_designated

        u = self.user
        if not u or is_designated(u) or u in ("Administrator", "Guest") or capabilities._never(u):
            frappe.throw(_("[BAD_PAYLOAD] The emergency approver is a person of his own: not the owner, not Administrator, not a never-list account."), frappe.ValidationError)
        if not frappe.db.get_value("User", u, "enabled"):
            frappe.throw(_("[BAD_PAYLOAD] {0} is not an enabled user.").format(u), frappe.ValidationError)
        if len((self.reason or "").strip()) < 10:
            frappe.throw(_("[BAD_PAYLOAD] Give the reason (at least 10 characters)."), frappe.ValidationError)
        # review E RE-3 (D-072): designated_by / designated_on are the server's at EVERY save - the user who designated, as stored; a value sent by a client is replaced
        if self.is_new():
            self.designated_by, self.designated_on = frappe.session.user, now_datetime()
        else:
            stored = frappe.db.get_value(self.doctype, self.name, ["designated_by", "designated_on"], as_dict=True) or {}
            self.designated_by, self.designated_on = stored.get("designated_by"), stored.get("designated_on")

    def after_insert(self):
        from paris_erp import emergency

        emergency.approver_changed(self.user, "designated", self.reason)

    def on_trash(self):
        from paris_erp import access_control as AC
        from paris_erp import emergency

        AC.guard(self, "on_trash")          # review E RE-3: the owner-only rule answers BEFORE the removal revokes the approver's passkeys (the hook call after it is a no-op)

        emergency.approver_changed(self.user, "removed", self.reason)
