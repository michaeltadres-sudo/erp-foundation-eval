"""PARIS Figures Grant (owner decision D-034): the owner lets a named person see the sales figures of his own branch.

Default for every cashier and manager: blind (paris_erp.blind). One row per user = "may see figures". ONLY the designated owner
account (PARIS Settings owner_account, D-033; paris_erp.owner.is_owner) creates, changes or deletes a row: Administrator, any other
System Manager and the chief accountant are refused on every route, because the checks sit on the document itself (insert, save,
delete, rename: /api/resource, /api/v1/resource, /api/v2/document, frappe.client.*, set_value, bulk update / delete, Data Import).
Every grant and removal is a PARIS Audit Log row (event figures_grant: who, for whom, when, before / after) shown in the daily
exceptions digest; a refused attempt is logged too. The effect (paris_erp.blind.sees_branch_figures) reads this table on every
request, so a removal applies at once."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, add_months, getdate, now_datetime

from paris_erp import audit_log, clock
from paris_erp import branch as B
from paris_erp.owner import is_owner, same_user


def _branch_of(user):
    """The branch the grant is about (the warehouse of the first POS Profile that lists the user); the report row needs one."""
    profiles = B.profiles_of_user(user)
    return (B.branch_of_profile(profiles[0]) if profiles else None) or "(not listed on a POS Profile)"


def _only_owner(what, doc):
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall:
        return
    if is_owner(frappe.session.user) or (what == "removal" and frappe.flags.paris_grant_dropped_by_rename):
        return              # (the second: the system drops the grant of a renamed user id, owner_guard.after_rename; logged by on_trash)
    user = doc.name or doc.get("user")
    has = bool(user) and bool(frappe.db.exists(doc.doctype, user))
    audit_log.defer("control_change_refused", doc.doctype, user, reason=what,
                    details={"control": "PARIS Figures Grant", "attempt": what, "user": user,
                             "before": {"may_see_figures": int(has)}, "after": {"may_see_figures": 0 if what == "removal" else 1}})
    frappe.throw(_("[OWNER_ONLY] Only the designated owner account grants or removes the right to see sales figures ({0}).").format(what),
                 frappe.PermissionError)


def _alert_owner(subject, name):
    """D-062 (NEW-A2-1): every grant, change and removal is told to the owner at once in his desk (the row above is the record; this is the alert)."""
    from paris_erp.owner import owner_account

    owner = owner_account()
    if not owner:
        return
    try:
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "document_type": "PARIS Figures Grant", "document_name": name,
                            "subject": frappe.utils.escape_html(f"PARIS: {subject} (by {frappe.session.user})")})
        n.flags.ignore_permissions = True
        n.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp figures grant alert", message=str(exc)[:300])


class PARISFiguresGrant(Document):
    def validate(self):
        before = None if self.is_new() else self.get_doc_before_save()
        _only_owner("grant" if before is None else "change", self)
        if same_user(frappe.session.user, self.user) or is_owner(self.user):
            frappe.throw(_("[BAD_PAYLOAD] The owner account needs no grant, and nobody grants himself."))
        if before is not None and not same_user(before.user, self.user):
            frappe.throw(_("[BAD_PAYLOAD] The user of a grant cannot be changed: remove it and grant again."))
        if len((self.reason or "").strip()) < 10:
            frappe.throw(_("[BAD_PAYLOAD] Give the reason for this grant (at least 10 characters)."))
        if not frappe.db.get_value("User", self.user, "enabled"):
            frappe.throw(_("[BAD_PAYLOAD] {0} is not an enabled user.").format(self.user))
        self._set_validity()
        if before is None:
            self.granted_by, self.granted_on = frappe.session.user, now_datetime()
            self.user_creation = frappe.db.get_value("User", self.user, "creation")     # R9-3: the stable identity of the person's record
        else:
            self.granted_by, self.granted_on = before.granted_by, before.granted_on
            self.user_creation = before.user_creation

    def _set_validity(self):
        """D-060 / D-062: the owner chooses the duration; the server sets valid_until from it (a chosen date must be in the future)."""
        d = self.duration or "No end date"
        self.duration = d
        today = clock.today()                  # review E RE-1: the PARIS date, from UTC (not the site's time zone setting)
        if d == "One week":
            self.valid_until = add_days(today, 7)
        elif d == "One month":
            self.valid_until = add_months(today, 1)
        elif d == "Three months":
            self.valid_until = add_months(today, 3)
        elif d == "Until a date":
            if not self.valid_until or getdate(self.valid_until) < today:
                frappe.throw(_("[BAD_PAYLOAD] Choose the date until which this grant lasts (today or later)."))
        elif d == "No end date":
            self.valid_until = None
        else:
            frappe.throw(_("[BAD_PAYLOAD] Unknown duration {0}.").format(d))

    def on_update(self):
        before = self.get_doc_before_save()
        action = "granted" if before is None else "changed"
        audit_log.log("figures_grant", self.doctype, self.name, reason=self.reason, branch=_branch_of(self.user), sensitivity="owner",
                      details={"action": action, "user": self.user, "granted_by": frappe.session.user, "duration": self.duration, "valid_until": str(self.valid_until or ""),
                               "before": {"may_see_figures": 0 if before is None else 1}, "after": dict({"may_see_figures": 1}, **({"valid_until": str(self.valid_until)} if self.valid_until else {}))})
        _alert_owner(f"figures grant {action}: {self.user} ({self.duration}{', until ' + str(self.valid_until) if self.valid_until else ''})", self.name)

    def on_trash(self):
        _only_owner("removal", self)
        _alert_owner(f"figures grant removed: {self.user}", self.name)
        audit_log.log("figures_grant", self.doctype, self.name, reason=self.reason, branch=_branch_of(self.user), sensitivity="owner",
                      details={"action": "removed", "user": self.user, "removed_by": frappe.session.user, "via": ("user rename " + str(frappe.flags.paris_grant_dropped_by_rename)) if frappe.flags.paris_grant_dropped_by_rename else "owner", "granted_by": self.granted_by,
                               "before": {"may_see_figures": 1}, "after": {"may_see_figures": 0}})

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[BAD_PAYLOAD] A figures grant is removed and granted again, never renamed."))
