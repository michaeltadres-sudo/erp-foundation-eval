"""PARIS Branch Authority (owner decision D-025 #3): a PARIS Branch Manager approves cash withdrawals only for the
branches whose POS Profiles list him. Any other branch needs one of these rows, created by a System Manager, enabled on
purpose (off by default), with a reason; the doctype tracks every change and paris_erp.api.pos logs every use."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr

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
        self._server_fields(before, changed or {})

    def _server_fields(self, before, changed):
        """D-057 RA-14: enabled_by / enabled_at / last_changed_by are written by the server only (a value sent by a client is replaced), so the form never shows the owner as
        the author of someone else's change; while enabled, valid_until is required and short."""
        from frappe.utils import add_days, getdate, now_datetime

        from paris_erp import clock

        from paris_erp.audit_log import impersonator
        from paris_erp.branch import max_authority_days

        actor = impersonator() or frappe.session.user
        for f in ("enabled_by", "enabled_at", "last_changed_by"):
            self.set(f, before.get(f) if before else None)
        if changed:
            self.last_changed_by = actor
        if cint(self.enabled) and (before is None or set(changed) & {"enabled", "user", "warehouse", "valid_until"}):
            self.enabled_by, self.enabled_at = actor, now_datetime()
        if cint(self.enabled):
            if not self.valid_until:
                frappe.throw(_("[BAD_PAYLOAD] Valid Until is required while the authority is enabled (at most {0} days).").format(max_authority_days()))
            start = getdate(self.enabled_at) if self.enabled_at else clock.today()
            if getdate(self.valid_until) < clock.today():
                frappe.throw(_("[BAD_PAYLOAD] Valid Until is in the past."))
            if getdate(self.valid_until) > getdate(add_days(start, max_authority_days())):
                frappe.throw(_("[BAD_PAYLOAD] Valid Until may be at most {0} days after the authority is enabled.").format(max_authority_days()))

    def on_update(self):
        """D-027 B: every grant, change, enable or disable is a row of the owner's exceptions report (before / after)."""
        ch = self.flags.get("paris_authority_change")
        if not ch:
            return
        self.flags.paris_authority_change = None
        log("authority_change", self.doctype, self.name, reason=self.reason, branch=self.warehouse,
            details={"user": self.user, "granted_by": self.granted_by, "enabled_by": self.enabled_by, "last_changed_by": self.last_changed_by, "fields": list(ch),
                     "before": {f: v[0] for f, v in ch.items()}, "after": {f: v[1] for f, v in ch.items()}})

    def on_trash(self):
        frappe.throw(_("A branch authority is disabled, not deleted, so its history stays."))
