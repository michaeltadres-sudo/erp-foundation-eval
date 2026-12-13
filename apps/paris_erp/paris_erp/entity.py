"""H4 (D-112, Gemini risk 9; D-068 (6), D-069, D-081): multi-entity boundaries.

A legal entity is an ERPNext Company (D-068 (6)); a user is scoped to entities by ERPNext User Permissions on Company. ERPNext applies those
permissions to documents, lists and most reports by itself. This module closes what tests/paris/h4_runtime_attacks.py proved open:

1. check_method_company: whitelisted methods that take a company argument and read outside the document permissions
   (erpnext...payment_entry.get_outstanding_reference_documents returned entity B's open invoices to a user scoped to entity A). Every method
   paris_erp wraps (paris_erp.overrides._guarded_original: the balance methods, query_report.run, the dispatchers) refuses a company the user is
   not scoped to. Users with no User Permission on Company (the chain-wide roles of a one-entity chain) are not affected.
2. Inter-entity invoices (ERPNext inter-company, D-069): a counterpart must match its origin on submit (paris_erp.entity_logic), so A's receivable
   stays equal to B's payable; the origin cannot be cancelled while a counterpart made from it stands (cancel the counterpart first). These hold
   for every user, the bench console included, as the books do."""
import frappe
from frappe import _

from paris_erp import entity_logic as L

MISMATCH = "INTER_ENTITY_MISMATCH"
COUNTERPART_POSTED = "INTER_ENTITY_COUNTERPART_POSTED"
NOT_YOUR_ENTITY = "NOT_YOUR_ENTITY"


# ---------------------------------------------------------------- 1. company arguments of methods
def allowed_companies(user=None):
    """None = not scoped (no User Permission on Company); else the set of companies the user is scoped to."""
    from frappe.core.doctype.user_permission.user_permission import get_user_permissions

    user = user or frappe.session.user
    if user in ("Administrator", "Guest"):
        return None
    perms = (get_user_permissions(user) or {}).get("Company") or []
    if not perms:
        return None
    return {p.get("doc") for p in perms if p.get("doc")}


def check_method_company(method, form):
    allowed = allowed_companies()
    if allowed is None:
        return
    for company in L.companies_named(form):
        if company not in allowed:
            frappe.throw(_("[{0}] {1} reads the books of {2}, an entity you are not scoped to").format(NOT_YOUR_ENTITY, method, company),
                         frappe.PermissionError)


# ---------------------------------------------------------------- 2. inter-entity invoices
def _skip():
    f = frappe.flags
    return bool(f.in_install or f.in_migrate or f.in_patch or f.in_uninstall)


def _refuse(code, doc, problems):
    frappe.throw(_("[{0}] {1} {2}: {3}").format(code, doc.doctype, doc.name, "; ".join(problems)), frappe.ValidationError)


def purchase_invoice_before_submit(doc, method=None):
    """A purchase invoice made from another entity's sales invoice: only that invoice's lines, at its net price, within its quantities over all
    counterparts."""
    ref = doc.get("inter_company_invoice_reference")
    if _skip() or not ref or doc.get("is_return"):
        return
    origin = frappe.db.get_value("Sales Invoice", ref, ["docstatus", "company", "currency"], as_dict=True)
    if not origin or origin.docstatus != 1:
        _refuse(MISMATCH, doc, [_("its origin sales invoice {0} is not submitted").format(ref)])
    problems = []
    if origin.company == doc.company:
        problems.append(_("the origin is in the same company"))
    if origin.currency != doc.currency:
        problems.append(_("currency {0} differs from the origin's {1}").format(doc.currency, origin.currency))
    rows = {r.name: {"item_code": r.item_code, "qty": r.qty, "net_rate": r.net_rate}
            for r in frappe.get_all("Sales Invoice Item", filters={"parent": ref, "parenttype": "Sales Invoice"},
                                    fields=["name", "item_code", "qty", "net_rate"])}
    already = dict(frappe.db.sql("""select pii.sales_invoice_item, sum(pii.qty) from `tabPurchase Invoice Item` pii
        join `tabPurchase Invoice` pi on pi.name = pii.parent
        where pi.docstatus = 1 and pi.inter_company_invoice_reference = %s and pi.name != %s and ifnull(pi.is_return, 0) = 0
        group by pii.sales_invoice_item""", (ref, doc.name)))
    lines = [{"link": r.get("sales_invoice_item"), "item_code": r.item_code, "qty": r.qty, "net_rate": r.net_rate} for r in doc.items]
    problems += L.counterpart_line_problems(rows, lines, already)
    if problems:
        _refuse(MISMATCH, doc, problems)


def sales_invoice_before_submit(doc, method=None):
    """A sales invoice made from another entity's purchase invoice: one to one, the same items, quantities and amounts."""
    ref = doc.get("inter_company_invoice_reference")
    if _skip() or not ref or doc.get("is_return"):
        return
    origin = frappe.db.get_value("Purchase Invoice", ref, ["docstatus", "company", "currency"], as_dict=True)
    if not origin or origin.docstatus != 1:
        _refuse(MISMATCH, doc, [_("its origin purchase invoice {0} is not submitted").format(ref)])
    problems = []
    if origin.company == doc.company:
        problems.append(_("the origin is in the same company"))
    if origin.currency != doc.currency:
        problems.append(_("currency {0} differs from the origin's {1}").format(doc.currency, origin.currency))
    other = frappe.db.get_value("Sales Invoice", {"inter_company_invoice_reference": ref, "docstatus": 1, "name": ["!=", doc.name]}, "name")
    if other:
        problems.append(_("{0} is already the sales invoice of {1}").format(other, ref))
    o = frappe.get_all("Purchase Invoice Item", filters={"parent": ref, "parenttype": "Purchase Invoice"}, fields=["item_code", "qty", "net_amount"])
    c = [{"item_code": r.item_code, "qty": r.qty, "net_amount": r.net_amount} for r in doc.items]
    problems += L.one_to_one_problems(o, c)
    if problems:
        _refuse(MISMATCH, doc, problems)


def _counterparts_made_from(doc, counter_doctype):
    rows = frappe.get_all(counter_doctype, filters={"inter_company_invoice_reference": doc.name, "docstatus": 1}, fields=["name", "creation"])
    return [r.name for r in rows if L.made_from(r.creation, doc.creation)]


def sales_invoice_before_cancel(doc, method=None):
    if _skip():
        return
    made = _counterparts_made_from(doc, "Purchase Invoice")
    if made:
        _refuse(COUNTERPART_POSTED, doc, [_("the other entity's purchase invoice {0} was made from it and is posted: cancel it first").format(", ".join(made))])


def purchase_invoice_before_cancel(doc, method=None):
    if _skip():
        return
    made = _counterparts_made_from(doc, "Sales Invoice")
    if made:
        _refuse(COUNTERPART_POSTED, doc, [_("the other entity's sales invoice {0} was made from it and is posted: cancel it first").format(", ".join(made))])
