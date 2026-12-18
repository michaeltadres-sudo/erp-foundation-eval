"""PARIS Bank Statement (F9 / D-083): the rules are in paris_erp.bank_rec (server) and paris_erp.bank_rec_logic (pure)."""
from frappe.model.document import Document


class PARISBankStatement(Document):
    def validate(self):
        from paris_erp import bank_rec

        bank_rec.validate_doc(self)

    def on_trash(self):
        from paris_erp import bank_rec

        bank_rec.on_trash_doc(self)
