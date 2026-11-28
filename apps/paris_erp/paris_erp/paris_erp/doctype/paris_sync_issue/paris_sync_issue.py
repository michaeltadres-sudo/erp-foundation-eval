"""PARIS Sync Issue: the review log of offline sales that could not be posted as they were (docs/PARIS_POS_API.md).
Audit finding AUD-5: every cashier holds Sales Manager (ERPNext 16 needs it to open and close a POS shift), and Sales
Manager has write access here, so a cashier could mark their own issue Resolved or rewrite its message. Owner decision
D-011(2): the branch manager reviews sync issues. So:
- what the server recorded (type, uuid, profile, invoice, time, message, details, payload) never changes after insert;
- only a reviewer (PARIS Branch Manager, Accounts Manager, System Manager) changes the status or the resolution note."""
import json

import frappe
from frappe import _
from frappe.model.document import Document

REVIEWER_ROLES = ("PARIS Branch Manager", "Accounts Manager", "System Manager")
RECORDED = ("issue_type", "client_uuid", "pos_profile", "sales_invoice", "offline_created_at", "message", "details", "payload")


def _norm(value):
    """JSON fields may come back re-serialised by the desk form; compare their content, not their text."""
    if isinstance(value, str) and value.strip()[:1] in ("{", "["):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value or None


class PARISSyncIssue(Document):
    def validate(self):
        if self.is_new():
            return
        before = self.get_doc_before_save()
        if not before:
            return
        changed = [f for f in RECORDED if _norm(before.get(f)) != _norm(self.get(f)) and str(before.get(f) or "") != str(self.get(f) or "")]
        if changed:
            frappe.throw(_("[SYNC_ISSUE_LOCKED] What the server recorded on a sync issue cannot be changed: {0}").format(", ".join(changed)))
        reviewed = (before.get("status") != self.get("status")) or ((before.get("resolution_note") or None) != (self.get("resolution_note") or None))
        user = frappe.session.user
        if reviewed and user != "Administrator" and not set(REVIEWER_ROLES) & set(frappe.get_roles(user)):
            frappe.throw(_("[PERMISSION] Only a PARIS Branch Manager or an accountant reviews a sync issue."), frappe.PermissionError)
