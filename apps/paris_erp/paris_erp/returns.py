"""Loyalty side of a PARIS return (review finding 1).
ERPNext's own return path cannot be switched off: Sales Invoice.loyalty_program is fetched from the customer
(fetch_from customer.loyalty_program) on every save, and a return with a loyalty program makes ERPNext delete ALL of the
original's Loyalty Point Entries (earned and redeemed) and re-create only the earned ones from
(grand_total - loyalty_amount - returned). So after any return ERPNext has given back every redeemed point, and on a
full return it even writes a negative earned entry.
PARIS therefore lets ERPNext run and then writes ONE correcting entry per return ("PARIS return: points adjusted",
linked to the return), so that the original and its returns together hold exactly:
    earned  = max(0, int((grand_total - loyalty_amount - returned so far) / collection factor))   (0 without name+phone)
    redeemed = -(points redeemed by the sale - points given back so far)   (pos_logic.refund_split, pro rata)
The money side of the redeemed share is a Journal Entry against the return (settle_loyalty_share); cancelling the
return cancels that entry first (before_cancel) and deletes the correcting entry (on_cancel)."""
import frappe
from frappe.utils import cint, flt

ADJUSTED = "PARIS return: points adjusted"
NO_EXPIRY = "9999-12-31"


def apply(orig, ret_name, cum_returned, cum_points_back):
    """Write the correcting point entry of one return (after ERPNext's own return processing)."""
    if not orig.loyalty_program:
        return
    returns = frappe.get_all("Sales Invoice", filters={"return_against": orig.name, "docstatus": 1}, pluck="name")
    redeemed = cint(orig.loyalty_points) if cint(orig.redeem_loyalty_points) else 0
    earned_target = 0
    if not cint(orig.get("dont_create_loyalty_points")):
        from erpnext.accounts.doctype.loyalty_program.loyalty_program import get_loyalty_program_details_with_points

        lp = get_loyalty_program_details_with_points(orig.customer, orig.loyalty_program, company=orig.company, include_expired_entry=True)
        factor = flt(lp.get("collection_factor")) or 1.0
        earned_target = max(0, cint((flt(orig.grand_total) - cint(orig.loyalty_amount) - flt(cum_returned)) / factor))
    desired = earned_target - (redeemed - cint(cum_points_back))
    current = flt(frappe.db.sql("select coalesce(sum(loyalty_points), 0) from `tabLoyalty Point Entry` where invoice=%s", orig.name)[0][0])
    if returns:
        current += flt(frappe.db.sql("""select coalesce(sum(loyalty_points), 0) from `tabLoyalty Point Entry`
                                        where invoice in %s and discretionary_reason=%s""", (tuple(returns), ADJUSTED))[0][0])
    delta = cint(desired - current)
    if delta:
        doc = frappe.get_doc({"doctype": "Loyalty Point Entry", "company": orig.company, "loyalty_program": orig.loyalty_program,
                              "customer": orig.customer, "invoice_type": "Sales Invoice", "invoice": ret_name, "loyalty_points": delta,
                              "purchase_amount": 0, "expiry_date": NO_EXPIRY, "posting_date": frappe.utils.today(),
                              "discretionary_reason": ADJUSTED})
        doc.flags.ignore_permissions = True    # ERPNext writes its own point entries the same way
        doc.insert()


def settle_loyalty_share(ret, orig, amount, profile):
    cost_center = orig.loyalty_redemption_cost_center or profile.cost_center or frappe.get_cached_value("Company", ret.company, "cost_center")
    je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": ret.company, "posting_date": ret.posting_date,
                         "user_remark": f"PARIS return {ret.name}: loyalty share of {orig.name} given back as points",
                         "accounts": [{"account": ret.debit_to, "party_type": "Customer", "party": ret.customer, "debit_in_account_currency": amount,
                                       "reference_type": "Sales Invoice", "reference_name": ret.name, "cost_center": cost_center},
                                      {"account": orig.loyalty_redemption_account, "credit_in_account_currency": amount, "cost_center": cost_center}]})
    je.flags.ignore_permissions = True   # the cashier has no Journal Entry rights; only this generated entry skips them
    je.insert()
    je.submit()
    return je.name


def before_cancel(doc, method=None):
    """Sales Invoice before_cancel: a PARIS return's loyalty Journal Entry is cancelled with it."""
    if not cint(doc.is_return):
        return
    for name in frappe.get_all("Journal Entry Account", filters={"reference_type": "Sales Invoice", "reference_name": doc.name, "docstatus": 1},
                               pluck="parent", distinct=True):
        je = frappe.get_doc("Journal Entry", name)
        if (je.user_remark or "").startswith(f"PARIS return {doc.name}:"):
            je.flags.ignore_permissions = True
            je.cancel()


def on_cancel(doc, method=None):
    """Sales Invoice on_cancel: a cancelled PARIS return takes its loyalty adjustments back."""
    if cint(doc.is_return):
        frappe.db.sql("delete from `tabLoyalty Point Entry` where invoice=%s and discretionary_reason=%s", (doc.name, ADJUSTED))
