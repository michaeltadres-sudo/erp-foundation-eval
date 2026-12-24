"""PARIS Permission Rule (D-097): the owner's per-person choice for one action (Grant / Ask / Block), read by paris_erp.permission_rules.

ONLY the designated owner account creates, changes or deletes a rule (the check sits on the document, so every route is covered); nobody makes a
rule for himself or for the owner; every change and every refused attempt is a PARIS Audit Log row. A rule is bound to the User record it was
made for (a renamed or re-created user id never inherits it). D-118: a rule naming a branch is set only for a branch the person works in."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from paris_erp import audit_log
from paris_erp.owner import is_owner, same_user
from paris_erp.permission_rules import works_in_branch


def _only_owner(doc, what):
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall:
        return
    if is_owner(frappe.session.user):
        return
    audit_log.defer("control_change_refused", doc.doctype, doc.name, reason=what,
                    details={"control": "PARIS Permission Rule", "attempt": what, "user": doc.get("user"), "action": doc.get("action"),
                             "decision": doc.get("decision")})
    frappe.throw(_("[OWNER_ONLY] Only the designated owner account sets who may do what ({0}).").format(what), frappe.PermissionError)


def _forget_boot(user):
    """Review L4 (24 Dec): Frappe keeps each person's desk boot in its cache ("bootinfo"), and the desk's hidden links (role_screens.boot_session:
    the sidebar's rows, paris_workspace.hide) are computed in it. A changed or removed rule drops that person's cached boot, so his next page
    load is drawn from the rule as it now is. Only the view: every target checks the rule itself on the server, cached boot or not."""
    if not user:
        return
    try:
        frappe.cache.hdel("bootinfo", user)
    except Exception:  # noqa: BLE001  (the rule is saved all the same; the links follow at his next sign-in)
        frappe.log_error(title="paris_erp permission rule: boot cache", message=frappe.get_traceback())


class PARISPermissionRule(Document):
    def validate(self):
        before = None if self.is_new() else self.get_doc_before_save()
        _only_owner(self, "rule" if before is None else "change")
        if same_user(frappe.session.user, self.user) or is_owner(self.user):
            frappe.throw(_("[BAD_PAYLOAD] The owner needs no rule, and nobody sets a rule for himself."), frappe.PermissionError)
        if before is not None and (not same_user(before.user, self.user) or before.action != self.action or (before.branch or "") != (self.branch or "")):
            frappe.throw(_("[BAD_PAYLOAD] The person, action and branch of a rule cannot be changed: delete it and make a new one."))
        if self.branch and not works_in_branch(self.user, self.branch):
            # D-118 (Michael, 15 Dec): Grant, Ask or Block only for a branch the person works in (the F29 NOT_HIS_BRANCH definition); a rule of a
            # branch he no longer works in is not changed (it can be deleted). A rule with no branch is unchanged.
            frappe.throw(_("[NOT_HIS_BRANCH] {0} does not work in {1}: a permission rule is set only for a branch the person works in (D-118). "
                           "Make the rule without a branch, or change the person's branches first.").format(self.user, self.branch),
                         frappe.ValidationError)
        if len((self.reason or "").strip()) < 10:
            frappe.throw(_("[BAD_PAYLOAD] Give the reason for this rule (at least 10 characters)."))
        self.action = (self.action or "").strip().upper()
        if not self.action or len(self.action) > 40:
            frappe.throw(_("[BAD_PAYLOAD] The action id is missing or too long."))
        if before is None:
            self.user_creation = frappe.db.get_value("User", self.user, "creation")
            self.set_by, self.set_on = frappe.session.user, now_datetime()
        else:
            self.user_creation, self.set_by, self.set_on = before.user_creation, before.set_by, before.set_on
        from paris_erp import permission_rules

        dup = permission_rules.duplicate_rule(self.user, self.action, self.branch, self.name)      # locked: two saves at once keep one rule (V4)
        if dup:
            frappe.throw(_("[DUPLICATE] {0} already has a rule for this action and branch ({1}): change that one.").format(self.user, dup))

    def on_update(self):
        before = self.get_doc_before_save()
        audit_log.log("permission_rule", self.doctype, self.name, reason=self.reason, target_user=self.user,
                      details={"action": self.action, "branch": self.branch, "before": before.decision if before else None, "after": self.decision,
                               "valid_until": str(self.valid_until or "")})
        _forget_boot(self.user)

    def on_trash(self):
        _only_owner(self, "removal")
        audit_log.log("permission_rule", self.doctype, self.name, reason="removed", target_user=self.user,
                      details={"action": self.action, "branch": self.branch, "before": self.decision, "after": None})
        _forget_boot(self.user)

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[BAD_PAYLOAD] A permission rule is not renamed."), frappe.PermissionError)
