"""Loyalty side of a PARIS return (review finding 1). ERPNext's own return path for an invoice with a loyalty program
deletes ALL of the original's Loyalty Point Entries (earned and redeemed) and re-creates only the earned ones, so a
partial return gives back every redeemed point, and it throws if the earned points were already spent elsewhere.
PARIS therefore clears loyalty_program on its returns and writes the two adjustments itself, linked to the return:
- "PARIS return: redeemed points back": the pro-rata share of the points the sale redeemed (pos_logic.refund_split);
- "PARIS return: earned points taken back": the earned points come down to what the kept part of the sale earns.
Cancelling the return deletes both (on_cancel)."""
import frappe
from frappe.utils import cint, flt

POINTS_BACK = "PARIS return: redeemed points back"
EARNED_BACK = "PARIS return: earned points taken back"
NO_EXPIRY = "9999-12-31"


def _lpe(orig, ret_name, points, reason, expiry):
    doc = frappe.get_doc({"doctype": "Loyalty Point Entry", "company": orig.company, "loyalty_program": orig.loyalty_program,
                          "customer": orig.customer, "invoice_type": "Sales Invoice", "invoice": ret_name, "loyalty_points": points,
                          "purchase_amount": 0, "expiry_date": expiry or NO_EXPIRY, "posting_date": frappe.utils.today(),
                          "discretionary_reason": reason})
    doc.flags.ignore_permissions = True    # ERPNext writes its own point entries the same way
    doc.insert()
    return doc.name


def apply(orig, ret_name, points_back, cum_returned):
    """Write the loyalty adjustments of one return. orig: the original Sales Invoice (Document)."""
    if not orig.loyalty_program:
        return
    returns = frappe.get_all("Sales Invoice", filters={"return_against": orig.name, "docstatus": 1}, pluck="name")
    if points_back > 0:
        exp = frappe.db.sql("select max(expiry_date) from `tabLoyalty Point Entry` where invoice=%s and loyalty_points < 0", orig.name)[0][0]
        _lpe(orig, ret_name, cint(points_back), POINTS_BACK, exp)
    if cint(orig.get("dont_create_loyalty_points")):
        return
    from erpnext.accounts.doctype.loyalty_program.loyalty_program import get_loyalty_program_details_with_points

    lp = get_loyalty_program_details_with_points(orig.customer, orig.loyalty_program, company=orig.company, include_expired_entry=True)
    factor = flt(lp.get("collection_factor")) or 1.0
    target = max(0, cint((flt(orig.grand_total) - cint(orig.loyalty_amount) - flt(cum_returned)) / factor))
    earned = frappe.db.sql("""select coalesce(sum(loyalty_points), 0), max(expiry_date) from `tabLoyalty Point Entry`
                              where invoice=%s and loyalty_points > 0 and ifnull(redeem_against, '') = ''""", orig.name)[0]
    adjusted = 0
    if returns:
        adjusted = flt(frappe.db.sql("""select coalesce(sum(loyalty_points), 0) from `tabLoyalty Point Entry`
                                        where invoice in %s and discretionary_reason=%s""", (tuple(returns), EARNED_BACK))[0][0])
    delta = target - cint(flt(earned[0]) + adjusted)
    if delta < 0:
        _lpe(orig, ret_name, delta, EARNED_BACK, earned[1])


def on_cancel(doc, method=None):
    """Sales Invoice on_cancel: a cancelled PARIS return takes its loyalty adjustments back."""
    if cint(doc.is_return):
        frappe.db.sql("delete from `tabLoyalty Point Entry` where invoice=%s and discretionary_reason in (%s, %s)",
                      (doc.name, POINTS_BACK, EARNED_BACK))
