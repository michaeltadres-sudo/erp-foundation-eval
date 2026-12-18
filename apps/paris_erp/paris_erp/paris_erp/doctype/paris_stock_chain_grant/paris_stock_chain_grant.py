"""PARIS Stock Chain Grant (D-075 part 2, D-076 T2): CHAIN-WIDE STOCK for one named person. The grant store read by paris_erp.capabilities._granted (capability STK-CHAIN).

OWNER_ONLY, server side, on the document itself (insert, save, delete, rename: /api/resource, /api/v2/document, frappe.client.*, set_value, bulk, Data Import): the designated owner in
his own cookie session with a fresh step-up. Administrator, any other System Manager, the accountant, an API key: refused and logged. The row carries a seal (HMAC with the site key):
a row made by SQL or an edited row opens nothing, a role does not make one. Revocation = deleting the row; effective at once (nothing is cached). Never on by default: nothing creates a row."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, add_months, getdate, now_datetime

from paris_erp import audit_log, clock
from paris_erp.owner import is_owner, same_user
from paris_erp.stock_chain_logic import compute_seal, holder_roles_ok, may_change_grant

EVENT = "stock_chain_grant"


def seal_key():
    """The HMAC key: derived from the site's encryption key (never printed, never stored in a row)."""
    import hashlib

    from frappe.utils.password import get_encryption_key

    return hashlib.sha256(("paris-stock-chain-grant|" + str(get_encryption_key())).encode()).hexdigest()


def _only_owner(what, doc):
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall:
        return
    from paris_erp import stepup

    method = audit_log.auth_method()
    owner = is_owner(frappe.session.user)
    fresh = bool(owner) and (method == "bench" or not stepup.needed())
    if may_change_grant(owner, fresh, method, bool(audit_log.impersonator())):
        return
    user = doc.name or doc.get("user")
    has = bool(user) and bool(frappe.db.exists(doc.doctype, user))
    audit_log.defer("control_change_refused", doc.doctype, user, reason=what,
                    details={"control": "PARIS Stock Chain Grant", "attempt": what, "user": user, "owner": bool(owner), "stepup": bool(fresh),
                             "before": {"chain_stock": int(has)}, "after": {"chain_stock": 0 if what == "revocation" else 1}})
    frappe.throw(_("[OWNER_ONLY] Only the designated owner, with his step-up, grants or revokes chain-wide stock ({0}).").format(what), frappe.PermissionError)


def _alert_owner(subject, name):
    from paris_erp.owner import owner_account

    owner = owner_account()
    if not owner:
        return
    try:
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "document_type": "PARIS Stock Chain Grant", "document_name": name,
                            "subject": frappe.utils.escape_html(f"PARIS: {subject} (by {frappe.session.user})")})
        n.flags.ignore_permissions = True
        n.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp stock chain grant alert", message=str(exc)[:300])


def _branch_of(user):
    from paris_erp import branch as B

    return B.keeper_branch(user) or "(chain)"


class PARISStockChainGrant(Document):
    def validate(self):
        before = None if self.is_new() else self.get_doc_before_save()
        _only_owner("grant" if before is None else "change", self)
        if same_user(frappe.session.user, self.user) or is_owner(self.user):
            frappe.throw(_("[BAD_PAYLOAD] The owner needs no grant, and nobody grants himself."))
        if before is not None and not same_user(before.user, self.user):
            frappe.throw(_("[BAD_PAYLOAD] The user of a grant cannot be changed: revoke it and grant again."))
        if len((self.reason or "").strip()) < 10:
            frappe.throw(_("[BAD_PAYLOAD] Give the reason for this grant (at least 10 characters)."))
        if not frappe.db.get_value("User", self.user, "enabled"):
            frappe.throw(_("[BAD_PAYLOAD] {0} is not an enabled user.").format(self.user))
        roles = frappe.get_roles(self.user)
        if not holder_roles_ok(roles):
            frappe.throw(_("[ROLE_COMBINATION] Chain-wide stock goes to a PARIS Stock Keeper or a PARIS Branch Manager who holds no cashier, IT, cost-reading, accounting or Stock / Purchase role."))
        self._set_validity()
        if before is None:
            self.granted_by, self.granted_on = frappe.session.user, now_datetime()
            self.user_creation = frappe.db.get_value("User", self.user, "creation")
        else:
            self.granted_by, self.granted_on, self.user_creation = before.granted_by, before.granted_on, before.user_creation
        self.seal = compute_seal(seal_key(), self.as_dict())

    def _set_validity(self):
        d = self.duration or "No end date"
        self.duration = d
        today = clock.today()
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
        audit_log.log(EVENT, self.doctype, self.name, reason=self.reason, branch=_branch_of(self.user), sensitivity="owner",
                      details={"action": action, "user": self.user, "granted_by": frappe.session.user, "duration": self.duration, "valid_until": str(self.valid_until or ""),
                               "before": {"chain_stock": 0 if before is None else 1}, "after": {"chain_stock": 1}})
        _alert_owner(f"chain-wide stock {action}: {self.user} ({self.duration})", self.name)

    def on_trash(self):
        _only_owner("revocation", self)
        _alert_owner(f"chain-wide stock revoked: {self.user}", self.name)
        audit_log.log(EVENT, self.doctype, self.name, reason=self.reason, branch=_branch_of(self.user), sensitivity="owner",
                      details={"action": "revoked", "user": self.user, "revoked_by": frappe.session.user, "granted_by": self.granted_by,
                               "before": {"chain_stock": 1}, "after": {"chain_stock": 0}})

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[BAD_PAYLOAD] A chain-wide stock grant is revoked and granted again, never renamed."))
