"""PARIS prepaid gift cards (docs/PARIS_POS_API.md, V4/V5). ERPNext's Coupon Code "Gift Card" is a customer-bound
discount coupon without a balance, so PARIS keeps its own: PARIS Gift Card (balance) + PARIS Gift Card Entry (ledger).
Money side: issue / top-up = Journal Entry Dr payment account, Cr the "Gift Card" Mode of Payment account (a liability
clearing account); redemption = a "Gift Card" payment row on the Sales Invoice (Dr that account, Cr receivable); a
return gives the card share back with a negative Gift Card payment row (Dr receivable, Cr the liability).
The balance changes only here, with the card row locked (SELECT ... FOR UPDATE) for the rest of the transaction, and
every change first checks that the cached balance still equals the sum of the card's ledger entries.
An issue / top-up Journal Entry is linked to its entry (Journal Entry.paris_gift_card_entry) and cannot be cancelled
directly: cancel_entry() cancels it together with an "Issue Cancelled" ledger entry, if the money is still on the card."""
import secrets

import frappe
from frappe import _
from frappe.utils import flt, today

GIFT_CARD_MODE = "Gift Card"
JE_LINK = "paris_gift_card_entry"
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # no 0/O/1/I: read aloud or typed at the till


def new_card_code():
    """GC- + 12 random characters (60 bits of entropy), unique."""
    for _i in range(10):
        code = "GC-" + "".join(secrets.choice(_ALPHABET) for _j in range(12))
        if not frappe.db.exists("PARIS Gift Card", code):
            return code
    frappe.throw(_("Could not generate a unique gift card code"))


def lock_card(card_code):
    """Return the card as a dict with the row locked until the transaction ends, or None."""
    rows = frappe.db.sql("select name, card_code, company, status, balance from `tabPARIS Gift Card` where name=%s for update",
                         (card_code,), as_dict=True)
    return rows[0] if rows else None


def ledger_sum(card_code, lock=False):
    """Sum of the card's ledger. lock=True is a locking read: under MariaDB REPEATABLE READ a plain read uses the
    transaction's snapshot, which misses entries a concurrent sale committed while this one waited for the card lock,
    so a correct balance was refused as GIFT_CARD_LEDGER_MISMATCH (audit finding AUD-6)."""
    return flt(frappe.db.sql("select coalesce(sum(amount), 0) from `tabPARIS Gift Card Entry` where gift_card=%s" + (" for update" if lock else ""),
                             (card_code,))[0][0], 2)


def add_entry(card_code, entry_type, amount, **links):
    """Write one ledger entry and move the (locked) card balance by amount. Returns (entry name, new balance)."""
    card = lock_card(card_code)
    ledger = ledger_sum(card_code, lock=True)
    if abs(flt(card.balance) - ledger) > 0.005:
        frappe.throw(_("[GIFT_CARD_LEDGER_MISMATCH] Gift card {0}: balance {1} does not match its ledger {2}. Ask the accountant.").format(
            card_code, card.balance, ledger))
    new_balance = flt(flt(card.balance) + flt(amount), 2)
    if new_balance < -0.005:
        frappe.throw(_("[GIFT_CARD_BALANCE] Gift card {0} has {1} left.").format(card_code, card.balance))
    entry = frappe.get_doc(dict({"doctype": "PARIS Gift Card Entry", "gift_card": card_code, "entry_type": entry_type, "amount": amount,
                                 "balance_after": new_balance, "posting_date": today()}, **{k: v for k, v in links.items() if v}))
    entry.flags.ignore_permissions = True      # the ledger is written only by this module; users have read access only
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
    """Sales Invoice on_cancel: undo every gift card movement of the invoice (a sale's redemption goes back onto the
    card; a return's refund onto the card is taken off again)."""
    if not frappe.db.table_exists("PARIS Gift Card Entry"):
        return
    for e in frappe.get_all("PARIS Gift Card Entry", filters={"sales_invoice": doc.name, "entry_type": ["in", ["Redeem", "Return"]]},
                            fields=["gift_card", "amount", "entry_type"]):
        if not frappe.db.exists("PARIS Gift Card Entry", {"sales_invoice": doc.name, "entry_type": "Reversal", "gift_card": e.gift_card}):
            add_entry(e.gift_card, "Reversal", -flt(e.amount), sales_invoice=doc.name, pos_profile=doc.pos_profile)


def block_direct_je_cancel(doc, method=None):
    """Journal Entry before_cancel: a gift card issue / top-up entry is cancelled only through cancel_entry()."""
    entry = doc.get(JE_LINK)
    if entry and not doc.flags.get("paris_cancel_from_gift_card"):
        frappe.throw(_("[GIFT_CARD_JE] Journal Entry {0} sold or topped up gift card money (entry {1}). Cancel it from the gift card "
                       "(PARIS cashier API gift_card_cancel_entry), which also takes the amount off the card.").format(doc.name, frappe.bold(entry)),
                     title=_("Cancel through the gift card"))


def cancel_entry(entry_name, pos_opening_entry=None):
    """Cancel an Issue / Top Up: the amount must still be on the card. Writes an 'Issue Cancelled' entry (-amount, same
    mode, linked to the current shift if given) and cancels the Journal Entry. Returns the new balance."""
    e = frappe.db.get_value("PARIS Gift Card Entry", entry_name, ["name", "gift_card", "entry_type", "amount", "journal_entry", "mode_of_payment",
                                                                  "pos_profile"], as_dict=True)
    if not e or e.entry_type not in ("Issue", "Top Up"):
        frappe.throw(_("[BAD_PAYLOAD] {0} is not a gift card issue or top-up").format(entry_name))
    if frappe.db.exists("PARIS Gift Card Entry", {"entry_type": "Issue Cancelled", "journal_entry": e.journal_entry}):
        frappe.throw(_("[BAD_PAYLOAD] {0} is already cancelled").format(entry_name))
    _entry, balance = add_entry(e.gift_card, "Issue Cancelled", -flt(e.amount), mode_of_payment=e.mode_of_payment, pos_profile=e.pos_profile,
                                pos_opening_entry=pos_opening_entry, journal_entry=e.journal_entry)
    if e.journal_entry and frappe.db.get_value("Journal Entry", e.journal_entry, "docstatus") == 1:
        je = frappe.get_doc("Journal Entry", e.journal_entry)
        je.flags.ignore_permissions = True
        je.flags.paris_cancel_from_gift_card = True
        je.cancel()
    return balance


def reconcile():
    """Cards whose cached balance differs from the sum of their ledger entries (should be none)."""
    rows = frappe.db.sql("""select c.name, c.balance, coalesce(sum(e.amount), 0) as ledger
                            from `tabPARIS Gift Card` c left join `tabPARIS Gift Card Entry` e on e.gift_card = c.name
                            group by c.name, c.balance""", as_dict=True)
    bad = [{"card_code": r.name, "balance": flt(r.balance), "ledger": flt(r.ledger)} for r in rows if abs(flt(r.balance) - flt(r.ledger)) > 0.005]
    return {"cards": len(rows), "mismatches": bad}
