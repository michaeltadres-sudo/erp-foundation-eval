"""BEFORE OPENING: which legal settings of the customer copy are still empty (design paris-erp/invoice-design.md §5; review of the invoice,
item 3). Pure (no Frappe), unit-tested in tests/paris/test_pos_invoice_review_fixes.py; paris_erp.legal_readiness reads the settings and
decides who may see the list (the owner only)."""

COMPANY_FIELDS = ("tax_id", "paris_commercial_register")
ADDRESS_FIELDS = ("address_line_1", "address_line_2", "city")
PHONE_FIELDS = ("phone_no", "mobile_no")


def _s(v):
    return str(v if v is not None else "").strip()


def missing_rows(companies, warehouses):
    """companies [{name, tax_id, paris_commercial_register}], warehouses [{name, company, address_line_1, ..., phone_no, mobile_no}] -> the rows
    with something missing, companies first, each in the order given: {"kind", "name", ("company",) "missing": [field, or address / phone]}.
    The same reading as the copy (api/pos.py _legal): an address is any of the address lines or the city, a phone is phone_no or mobile_no."""
    rows = []
    for c in companies or []:
        miss = [f for f in COMPANY_FIELDS if not _s(c.get(f))]
        if miss:
            rows.append({"kind": "company", "name": c.get("name"), "missing": miss})
    for w in warehouses or []:
        miss = [k for k, fields in (("address", ADDRESS_FIELDS), ("phone", PHONE_FIELDS)) if not any(_s(w.get(f)) for f in fields)]
        if miss:
            rows.append({"kind": "warehouse", "name": w.get("name"), "company": w.get("company"), "missing": miss})
    return rows
