"""PARIS prepaid gift cards (docs/PARIS_POS_API.md, V4/V5). ERPNext's Coupon Code "Gift Card" is a customer-bound
discount coupon without a balance, so PARIS keeps its own: PARIS Gift Card (balance) + PARIS Gift Card Entry (ledger).
Money side: issue / top-up = Journal Entry Dr payment account, Cr the "Gift Card" Mode of Payment account (a liability
clearing account); redemption = a "Gift Card" payment row on the Sales Invoice (Dr that account, Cr receivable).
The balance changes only here, with the card row locked (SELECT ... FOR UPDATE) for the rest of the transaction."""
import frappe
from frappe import _
from frappe.utils import flt, today

GIFT_CARD_MODE = "Gift Card"


def lock_card(card_code):
    """Return the card as a dict with the row locked until the transaction ends, or None."""
    rows = frappe.db.sql("select name, card_code, company, status, balance from `tabPARIS Gift Card` where name=%s for update",
                         (card_code,), as_dict=True)
    return rows[0] if rows else None


def add_entry(card_code, entry_type, amount, **links):
    """Write one ledger entry and move the (locked) card balance by amount. Returns (entry name, new balance)."""
    card = lock_card(card_code)
    new_balance = flt(flt(card.balance) + flt(amount), 2)
    if new_balance < -0.005:
        frappe.throw(_("[GIFT_CARD_BALANCE] Gift card {0} has {1} left.").format(card_code, card.balance))
    entry = frappe.get_doc(dict({"doctype": "PARIS Gift Card Entry", "gift_card": card_code, "entry_type": entry_type, "amount": amount,
                                 "balance_after": new_balance, "posting_date": today()}, **{k: v for k, v in links.items() if v}))
    entry.flags.ignore_permissions = True
    entry.insert()
    frappe.db.set_value("PARIS Gift Card", card_code, "balance", new_balance, update_modified=False)
    return entry.name, new_balance


def gift_card_payment(doc):
    return sum(flt(p.amount) for p in (doc.get("payments") or []) if p.mode_of_payment == GIFT_CARD_MODE)


def block_direct_gift_card_payment(doc, method=None):
    """Sales Invoice before_submit: a Gift Card payment is only valid when the cashier API checked and booked it."""
    if abs(gift_card_payment(doc)) > 0.005 and not doc.flags.get("paris_gift_card_checked"):
        frappe.throw(_("[GIFT_CARD_API_ONLY] A Gift Card payment must go through the PARIS cashier screen, which checks the "
                       "card's live balance."), title=_("Gift card"))


def reverse_on_cancel(doc, method=None):
    """Sales Invoice on_cancel: give the redeemed amount back to the card."""
    if not frappe.db.table_exists("PARIS Gift Card Entry"):
        return
    for e in frappe.get_all("PARIS Gift Card Entry", filters={"sales_invoice": doc.name, "entry_type": "Redeem"},
                            fields=["gift_card", "amount"]):
        if not frappe.db.exists("PARIS Gift Card Entry", {"sales_invoice": doc.name, "entry_type": "Reversal", "gift_card": e.gift_card}):
            add_entry(e.gift_card, "Reversal", -flt(e.amount), sales_invoice=doc.name, pos_profile=doc.pos_profile)
