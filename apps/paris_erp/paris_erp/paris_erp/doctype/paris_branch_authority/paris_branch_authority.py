"""PARIS Branch Authority (owner decision D-025 #3): a PARIS Branch Manager approves cash withdrawals only for the
branches whose POS Profiles list him. Any other branch needs one of these rows, created by a System Manager, enabled on
purpose (off by default), with a reason; the doctype tracks every change and paris_erp.api.pos logs every use."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cstr

from paris_erp import reason as RQ
from paris_erp.audit_log import log
from paris_erp.branch import MANAGER_ROLE

WATCHED = ("user", "warehouse", "enabled", "valid_until", "reason")


class PARISBranchAuthority(Document):
    def validate(self):
        if not frappe.db.exists("Has Role", {"parent": self.user, "parenttype": "User", "role": MANAGER_ROLE}):
            frappe.throw(_("[BAD_PAYLOAD] {0} is not a {1}").format(self.user, MANAGER_ROLE))
        if len((self.reason or "").strip()) < 10:
            frappe.throw(_("[BAD_PAYLOAD] Give the reason for this authority (at least 10 characters)."))
        before = None if self.is_new() else self.get_doc_before_save()
        if before is None or RQ.normalize(before.reason) != RQ.normalize(self.reason):
            RQ.check(self.reason, 10, "branch authority", self.doctype, self.name)      # D-027 B
        changed = {f: [before.get(f) if before else None, self.get(f)] for f in WATCHED
                   if cstr(before.get(f) if before else "") != cstr(self.get(f)) and (before or self.get(f))}
        self.flags.paris_authority_change = changed or None
        if self.is_new():
            self.granted_by = frappe.session.user
        elif self.granted_by != frappe.db.get_value(self.doctype, self.name, "granted_by"):
            frappe.throw(_("[BAD_PAYLOAD] Granted By cannot be changed."))

    def on_update(self):
        """D-027 B: every grant, change, enable or disable is a row of the owner's exceptions report (before / after)."""
        ch = self.flags.get("paris_authority_change")
        if not ch:
            return
        self.flags.paris_authority_change = None
        log("authority_change", self.doctype, self.name, reason=self.reason, branch=self.warehouse,
            details={"user": self.user, "granted_by": self.granted_by, "fields": list(ch),
                     "before": {f: v[0] for f, v in ch.items()}, "after": {f: v[1] for f, v in ch.items()}})

    def on_trash(self):
        frappe.throw(_("A branch authority is disabled, not deleted, so its history stays."))
