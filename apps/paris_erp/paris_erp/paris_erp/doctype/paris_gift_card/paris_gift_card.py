"""PARIS Gift Card: the balance is a cache of the card's ledger (PARIS Gift Card Entry) and only gift_card.py moves it.
A saved form cannot change it, and a card with ledger entries cannot be deleted."""
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class PARISGiftCard(Document):
    def validate(self):
        if self.is_new():
            if flt(self.balance):
                frappe.throw(_("A new gift card starts at 0; money is added by an Issue entry."))
            return
        stored = flt(frappe.db.get_value(self.doctype, self.name, "balance"))
        if abs(stored - flt(self.balance)) > 0.005:
            frappe.throw(_("[GIFT_CARD_API_ONLY] The balance of gift card {0} changes only through its ledger.").format(self.name))

    def on_trash(self):
        if frappe.db.exists("PARIS Gift Card Entry", {"gift_card": self.name}):
            frappe.throw(_("Gift card {0} has ledger entries and cannot be deleted; disable it instead.").format(self.name))
