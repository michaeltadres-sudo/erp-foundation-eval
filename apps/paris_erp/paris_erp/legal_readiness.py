"""BEFORE OPENING: the empty legal settings of the customer copy (design paris-erp/invoice-design.md §5; review of the invoice, item 3).

The copy's legal line (api/pos.py _legal, Consumer Protection Law 181/2018 arts. 5 and 10) is read from settings only and an empty setting
prints nothing, so a missing value is silent at the till. This lists them for the branches that print copies (the companies and warehouses of
the enabled POS Profiles): per company the tax registration number (Company.tax_id) and the commercial register
(Company.paris_commercial_register); per branch warehouse an address (address lines or city) and a phone (phone_no or mobile_no).
Shown as a count on the owner home's alerts (owner_home PROVIDERS, called as the owner) and listed by `missing`, behind the owner home's own
gate (the owner only, every refusal audited there). A read: nothing is written and nothing is opened to any role. The real values come from
the accountant before opening. The arithmetic is in legal_readiness_logic.py."""
import frappe

from paris_erp import legal_readiness_logic as L


def collect():
    """The companies and warehouses of the enabled POS Profiles, with the fields the copy prints (a field not installed reads as empty)."""
    profiles = frappe.get_all("POS Profile", filters={"disabled": 0}, fields=["company", "warehouse"], order_by="name")

    def read(doctype, names, fields):
        meta = frappe.get_meta(doctype)
        have = [f for f in fields if meta.has_field(f)]
        out = []
        for n in names:
            row = frappe.db.get_value(doctype, n, have, as_dict=True) if have else None
            out.append(dict({f: (row or {}).get(f) for f in fields}, name=n))
        return out

    comps = read("Company", sorted({p.company for p in profiles if p.company}), L.COMPANY_FIELDS)
    whs = read("Warehouse", sorted({p.warehouse for p in profiles if p.warehouse}), ("company",) + L.ADDRESS_FIELDS + L.PHONE_FIELDS)
    return comps, whs


def missing_list():
    """The owner home's provider: {"rows": [...]} (the owner home shows their count)."""
    comps, whs = collect()
    return {"rows": L.missing_rows(comps, whs)}


@frappe.whitelist(methods=["GET"])
def missing():
    """The list itself, for the owner only (and the owner lab check)."""
    from paris_erp import owner_home

    owner_home.has_permission(throw=True, what="Legal settings before opening")
    rows = missing_list()["rows"]
    return {"ready": not rows, "rows": rows}
