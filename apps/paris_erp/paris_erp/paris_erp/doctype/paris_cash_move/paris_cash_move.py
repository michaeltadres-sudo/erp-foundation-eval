"""PARIS Cash Move: cash put into (In) or taken out of (Out) a POS drawer during a shift.
- The reason is a Link to the fixed list "PARIS Cash Move Reason"; the reason's account is the other side of the entry.
- A move above POS Profile.paris_cash_move_cap (default 500) needs a PARIS Branch Manager's approval before it can be
  submitted; until then it is a Draft with approval_status Pending, does not touch the drawer or the ledger, and blocks
  the closing of the shift (drawer.closing_before_submit).
- Submitting posts one Journal Entry (cash account <-> reason account) in the same transaction; cancelling cancels it.
- The shift's opening row is locked while a move is validated, so a move and the closing of its shift are serialised."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from paris_erp.drawer import lock_open_shift, shift_cash_out, shift_cash_out_limit

DEFAULT_CAP = 500.0


def cap_of(pos_profile):
    cap = frappe.db.get_value("POS Profile", pos_profile, "paris_cash_move_cap")
    return DEFAULT_CAP if cap is None or cap == "" else flt(cap)


class PARISCashMove(Document):
    def validate(self):
        if not self.reason:
            frappe.throw(_("[REASON_REQUIRED] Choose a reason for the cash move."), title=_("Reason required"))
        r = frappe.db.get_value("PARIS Cash Move Reason", self.reason, ["enabled", "company", "account", "direction"], as_dict=True)
        if not r or not r.enabled or r.company != self.company:
            frappe.throw(_("[REASON_UNKNOWN] {0} is not an enabled cash move reason of {1}.").format(self.reason, self.company))
        if r.direction not in (None, "", "Both") and r.direction != self.direction:
            frappe.throw(_("[REASON_UNKNOWN] Reason {0} is only for cash {1}.").format(self.reason, r.direction.lower()))
        self.account = r.account
        if flt(self.amount) <= 0:
            frappe.throw(_("[BAD_PAYLOAD] The amount must be more than 0."))
        if self.direction not in ("In", "Out"):
            frappe.throw(_("[BAD_PAYLOAD] Direction must be In or Out."))
        opening = frappe.db.get_value("POS Opening Entry", self.pos_opening_entry, ["docstatus", "pos_profile"], as_dict=True)
        if not opening or opening.docstatus != 1 or opening.pos_profile != self.pos_profile:
            frappe.throw(_("[NO_OPEN_SHIFT] POS Opening Entry {0} is not a submitted shift of {1}.").format(self.pos_opening_entry, self.pos_profile))
        if lock_open_shift(self.pos_opening_entry) != "Open":
            frappe.throw(_("[NO_OPEN_SHIFT] The shift {0} is already closed.").format(self.pos_opening_entry))
        if not self.user:
            self.user = frappe.session.user
        self._guard_approval()

    def _guard_approval(self):
        """Audit finding AUD-4: approval_status / approved_by are set only by the cashier API's approve_cash_move (which
        checks the PARIS Branch Manager role and refuses self-approval). A role with plain write access on this doctype
        (Accounts Manager) could otherwise mark a move Approved, name any approver and submit it; the amount, reason and
        direction of a move waiting for approval cannot be changed either, so the manager approves what was asked."""
        if self.flags.get("paris_api_approval"):
            return
        if self.is_new():
            if self.approval_status not in ("Pending", "Not Needed") or self.approved_by:
                frappe.throw(_("[APPROVAL_REQUIRED] A cash move is approved only through approve_cash_move."))
            return
        before = frappe.db.get_value(self.doctype, self.name, ["approval_status", "approved_by", "amount", "direction", "reason"], as_dict=True)
        if before and (before.approval_status != self.approval_status or (before.approved_by or None) != (self.approved_by or None)
                       or abs(flt(before.amount) - flt(self.amount)) > 0.005 or before.direction != self.direction
                       or before.reason != self.reason):
            frappe.throw(_("[APPROVAL_REQUIRED] Only approve_cash_move changes the approval of a cash move; its amount, direction "
                           "and reason are fixed once it is saved."))

    def before_update_after_submit(self):
        self._guard_approval()      # approval_status / approved_by are allow_on_submit: no rewrite of who approved

    def before_submit(self):
        approved = self.approval_status == "Approved" and self.flags.get("paris_api_approval")
        if flt(self.amount) > cap_of(self.pos_profile) + 0.005 and not approved:
            frappe.throw(_("[APPROVAL_REQUIRED] A cash move above {0} needs a PARIS Branch Manager's approval.").format(cap_of(self.pos_profile)))
        if self.direction == "Out" and not approved:
            # Owner decision D-025 #5: the cash out of a whole shift is capped too (the shift row is locked in validate).
            limit = shift_cash_out_limit(self.pos_profile)
            if shift_cash_out(self.pos_opening_entry, exclude=self.name) + flt(self.amount) > limit + 0.005:
                frappe.throw(_("[APPROVAL_REQUIRED] The cash taken out of this shift would go above {0}: a PARIS Branch Manager must approve.").format(limit))

    def on_submit(self):
        from paris_erp.erp_compat import mode_account as get_bank_cash_account   # UPG-1664: the plain lookup (erp_compat)

        cash = get_bank_cash_account(self.mode_of_payment, self.company)["account"]
        cost_center = (frappe.db.get_value("POS Profile", self.pos_profile, "cost_center")
                       or frappe.get_cached_value("Company", self.company, "cost_center"))
        amount = flt(self.amount, self.precision("amount"))
        debit, credit = (cash, self.account) if self.direction == "In" else (self.account, cash)
        je = frappe.get_doc({
            "doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": self.company, "posting_date": self.posting_date,
            "user_remark": _("PARIS cash {0}: {1}{2} ({3})").format(self.direction.lower(), self.reason,
                                                                   (" - " + self.note) if self.note else "", self.name),
            "accounts": [
                {"account": debit, "debit_in_account_currency": amount, "cost_center": cost_center},
                {"account": credit, "credit_in_account_currency": amount, "cost_center": cost_center},
            ]})
        je.flags.ignore_permissions = True   # the cashier has no Journal Entry rights; only this generated entry skips them
        je.insert()
        je.submit()
        self.db_set("journal_entry", je.name)

    def before_cancel(self):
        """Lead decision on D-027 B: a cancel needs a specific reason: from paris_erp.api.pos.cancel_cash_move, or written
        on the posted move (paris_cancel_reason, allow on submit) before the desk Cancel; judged by the reason rules."""
        from paris_erp import reason as RQ

        reason = (self.flags.get("paris_cancel_reason") or self.get("paris_cancel_reason") or "").strip()
        if len(reason) < 10:
            frappe.throw(_("[REASON_REQUIRED] Write the reason for cancelling this cash move (field PARIS cancel reason, at least 10 "
                           "characters), or use paris_erp.api.pos.cancel_cash_move."), frappe.ValidationError, title=_("Reason required"))
        bad = RQ.verdict(reason, 10, reference_doctype=self.doctype, reference_name=self.name)
        if bad:
            frappe.throw(_("[{0}] Cash move cancel: {1}").format(bad[0], bad[1]), frappe.ValidationError, title=_("Reason required"))
        self.paris_cancel_reason = reason

    def on_cancel(self):
        # review 3 F3: cancelling a posted cash move is an exception in the owner's report (who, amount, before / after)
        from paris_erp.audit_log import log

        log("cash_move_cancel", self.doctype, self.name, reason=self.paris_cancel_reason, pos_profile=self.pos_profile,
            details={"direction": self.direction, "amount": self.amount, "cash_reason": self.reason, "requested_by": self.owner,
                     "before": {"status": "posted", "amount": self.amount, "journal_entry": self.journal_entry},
                     "after": {"status": "cancelled", "journal_entry": self.journal_entry}})
        if self.journal_entry and frappe.db.get_value("Journal Entry", self.journal_entry, "docstatus") == 1:
            je = frappe.get_doc("Journal Entry", self.journal_entry)
            je.flags.ignore_permissions = True
            je.cancel()
