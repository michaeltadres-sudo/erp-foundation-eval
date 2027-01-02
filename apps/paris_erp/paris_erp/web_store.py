"""WEB-1 (lab only, Michael 1 Jan 2027 «3 اه»): what PARIS adds around Frappe's Webshop app while it is tried in the lab.

A returning shopper's second cart (2 Jan 2027, lab run 53223486682): a Website User gets one Contact when the account is made (no link) and
Webshop makes a second one linked to his Customer at his first cart. For every later cart Webshop picks "the Contact of this e-mail" without
asking which, finds the unlinked one, and ERPNext refuses the cart ("Contact Person does not belong to ..."). Before a shopping-cart Quotation
is validated, its contact is set to the shopper's own Contact linked to that Customer, when there is one. Nothing else in the cart changes, and
nothing happens for any other Quotation or when Webshop is not installed."""
import frappe
from frappe.utils import cstr


def _linked(contact, doctype, name):
    return bool(frappe.db.exists("Dynamic Link", {"parenttype": "Contact", "parent": contact, "link_doctype": doctype, "link_name": name}))


def fix_cart_contact(doc, method=None):
    if cstr(doc.get("order_type")) != "Shopping Cart" or doc.docstatus != 0:
        return
    party_type, party = cstr(doc.get("quotation_to")), cstr(doc.get("party_name"))
    email = cstr(doc.get("contact_email"))
    if party_type != "Customer" or not party or not email:
        return
    if doc.get("contact_person") and _linked(doc.contact_person, party_type, party):
        return
    for name in frappe.get_all("Contact", filters={"email_id": email}, pluck="name", order_by="creation asc"):
        if _linked(name, party_type, party):
            doc.contact_person = name
            return
