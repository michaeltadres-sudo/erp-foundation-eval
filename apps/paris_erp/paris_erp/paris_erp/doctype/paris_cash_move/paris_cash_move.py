"""PARIS Cash Move: cash put into (In) or taken out of (Out) a POS drawer during a shift, with a required reason.
Submitting posts one Journal Entry between the drawer's cash account and Company.paris_cash_move_account in the same
transaction; cancelling cancels it. drawer.drawer_extras() adds submitted moves to the shift's expected cash."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

ACCOUNT_FIELD = "paris_cash_move_account"


class PARISCashMove(Document):
    def validate(self):
        self.reason = (self.reason or "").strip()
        if not self.reason:
            frappe.throw(_("[REASON_REQUIRED] A cash move needs a written reason."), title=_("Reason required"))
        if flt(self.amount) <= 0:
            frappe.throw(_("[BAD_PAYLOAD] The amount must be more than 0."))
        if self.direction not in ("In", "Out"):
            frappe.throw(_("[BAD_PAYLOAD] Direction must be In or Out."))
        opening = frappe.db.get_value("POS Opening Entry", self.pos_opening_entry, ["status", "docstatus", "pos_profile"], as_dict=True)
        if not opening or opening.docstatus != 1 or opening.pos_profile != self.pos_profile:
            frappe.throw(_("[NO_OPEN_SHIFT] POS Opening Entry {0} is not a submitted shift of {1}.").format(self.pos_opening_entry, self.pos_profile))
        if self.docstatus == 0 and opening.status != "Open":
            frappe.throw(_("[NO_OPEN_SHIFT] The shift {0} is already closed.").format(self.pos_opening_entry))
        if not self.user:
            self.user = frappe.session.user

    def on_submit(self):
        from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account

        other = frappe.db.get_value("Company", self.company, ACCOUNT_FIELD)
        if not other:
            frappe.throw(_("[SETUP_MISSING] Set the PARIS Cash Move Account on Company {0}.").format(self.company))
        cash = get_bank_cash_account(self.mode_of_payment, self.company)["account"]
        cost_center = (frappe.db.get_value("POS Profile", self.pos_profile, "cost_center")
                       or frappe.get_cached_value("Company", self.company, "cost_center"))
        amount = flt(self.amount, self.precision("amount"))
        debit, credit = (cash, other) if self.direction == "In" else (other, cash)
        je = frappe.get_doc({
            "doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": self.company, "posting_date": self.posting_date,
            "user_remark": _("PARIS cash {0}: {1} ({2})").format(self.direction.lower(), self.reason, self.name),
            "accounts": [
                {"account": debit, "debit_in_account_currency": amount, "cost_center": cost_center},
                {"account": credit, "credit_in_account_currency": amount, "cost_center": cost_center},
            ]})
        je.flags.ignore_permissions = True
        je.insert()
        je.submit()
        self.db_set("journal_entry", je.name)

    def on_cancel(self):
        if self.journal_entry and frappe.db.get_value("Journal Entry", self.journal_entry, "docstatus") == 1:
            je = frappe.get_doc("Journal Entry", self.journal_entry)
            je.flags.ignore_permissions = True
            je.cancel()
