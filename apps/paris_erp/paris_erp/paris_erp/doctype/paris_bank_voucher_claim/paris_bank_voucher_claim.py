"""PARIS Bank Voucher Claim (F9, review of 11 Dec, B1): written by paris_erp.bank_rec.mark_reviewed only; never changed or deleted."""
from frappe.model.document import Document


class PARISBankVoucherClaim(Document):
    def validate(self):
        from paris_erp import bank_rec

        bank_rec.validate_claim(self)

    def on_trash(self):
        from paris_erp import bank_rec

        bank_rec.validate_claim(self, deleting=True)
