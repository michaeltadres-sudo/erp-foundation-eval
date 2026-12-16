"""PARIS Discount Cap (F37b, D-120): the owner's caps on discounts given on Sales Invoices made outside the cashier screen, per person or per
role (read by paris_erp.discounts.backoffice_caps_for). ONLY the designated owner account creates, changes or deletes a row (the check sits on
the document, so every route is covered); nobody sets a cap for himself or for the owner; every change and every refused attempt is a PARIS
Audit Log row (limit_change, in the owner's daily exceptions report). A person's row is bound to the User record it was made for."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime

from paris_erp import audit_log
from paris_erp.owner import is_owner, same_user

FIELDS = ("line_pct", "inv_pct", "line_amt", "inv_amt")


def _only_owner(doc, what):
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall:
        return
    if is_owner(frappe.session.user):
        return
    audit_log.defer("control_change_refused", doc.doctype, doc.name, reason=what,
                    details={"control": "PARIS Discount Cap", "attempt": what, "user": doc.get("user"), "role": doc.get("role")})
    frappe.throw(_("[OWNER_ONLY] Only the designated owner account sets the discount caps ({0}).").format(what), frappe.PermissionError)


def _values(d):
    return {k: flt(d.get(k)) for k in FIELDS} if d else None


class PARISDiscountCap(Document):
    def validate(self):
        before = None if self.is_new() else self.get_doc_before_save()
        _only_owner(self, "cap" if before is None else "change")
        if self.applies_to == "Person":
            self.role = None
            if not self.user:
                frappe.throw(_("[BAD_PAYLOAD] Choose the person."))
            if same_user(frappe.session.user, self.user) or is_owner(self.user):
                frappe.throw(_("[BAD_PAYLOAD] The owner needs no cap, and nobody sets a cap for himself."), frappe.PermissionError)
        elif self.applies_to == "Role":
            self.user = None
            if not self.role or self.role in ("Guest", "Administrator"):
                frappe.throw(_("[BAD_PAYLOAD] Choose the role."))
        else:
            frappe.throw(_("[BAD_PAYLOAD] A cap applies to a person or a role."))
        for k in FIELDS:
            v = flt(self.get(k))
            if v < 0 or (k.endswith("_pct") and v > 100):
                frappe.throw(_("[BAD_PAYLOAD] {0}: a percentage is 0 to 100 and an amount is not negative.").format(k))
        if len((self.reason or "").strip()) < 10:
            frappe.throw(_("[BAD_PAYLOAD] Give the reason for this cap (at least 10 characters)."))
        if before is not None and (before.applies_to != self.applies_to or not same_user(before.user or "", self.user or "")
                                   or (before.role or "") != (self.role or "")):
            frappe.throw(_("[BAD_PAYLOAD] The person or role of a cap cannot be changed: delete it and make a new one."))
        if before is None:
            self.user_creation = frappe.db.get_value("User", self.user, "creation") if self.user else None
            self.set_by, self.set_on = frappe.session.user, now_datetime()
        else:
            self.user_creation, self.set_by, self.set_on = before.user_creation, before.set_by, before.set_on
        key = {"applies_to": self.applies_to, "name": ["!=", self.name or ""]}
        key.update({"user": self.user} if self.applies_to == "Person" else {"role": self.role})
        dup = frappe.db.get_value(self.doctype, key, "name")
        if dup:
            frappe.throw(_("[DUPLICATE] There is already a cap for this {0} ({1}): change that one.").format(self.applies_to.lower(), dup))

    def on_update(self):
        before = self.get_doc_before_save()
        audit_log.log("limit_change", self.doctype, self.name, reason=self.reason, target_user=self.user or None,
                      details={"control": "PARIS Discount Cap", "applies_to": self.applies_to, "role": self.role, "before": _values(before),
                               "after": _values(self)})

    def on_trash(self):
        _only_owner(self, "removal")
        audit_log.log("limit_change", self.doctype, self.name, reason="removed", target_user=self.user or None,
                      details={"control": "PARIS Discount Cap", "applies_to": self.applies_to, "role": self.role, "before": _values(self), "after": None})

    def before_rename(self, old, new, merge=False):
        frappe.throw(_("[BAD_PAYLOAD] A discount cap is not renamed."), frappe.PermissionError)
