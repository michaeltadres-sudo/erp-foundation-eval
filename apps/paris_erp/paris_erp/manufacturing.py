"""MFG-TRIAL (MFG-1 study step 2; lab and fake data only): one BELLA model made in ERPNext's own manufacturing, with the stage labour in the
cost of a piece taken from the owner's piece rates (PIECE-1).

draft_bom: OWNER ONLY (the piece rates are pay, read like a salary), never a D-036 account. It writes a DRAFT BOM for the model: the materials
he lists, and as its labour per piece the sum of the month's piece rates of the stages he lists (the model's own, else the stage's;
ERPNext's "operating cost per BOM quantity": no workstations, no job cards; the stages themselves are counted in PARIS Production Log); a
stage with no rate is refused (NO_RATE), never costed at 0. Nothing is submitted: he looks at it and submits it in ERPNext. The Work Order and its stock entries are
ERPNext's own; the runtime trial checks that they pass this program's stock guards and that the finished piece costs materials + labour."""
import json
import math

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from paris_erp import manufacturing_logic as L
from paris_erp.payroll import PIECE, _d036, _is_owner, _month, _refuse


@frappe.whitelist(methods=["POST"])
def draft_bom(item: str, materials, operations, quantity=1, month: str | None = None, company: str | None = None):
    from paris_erp import audit_log
    from paris_erp import clock

    user = frappe.session.user
    _d036(user, _("Pay"))
    if not _is_owner(user):
        _refuse("OWNER_ONLY", _("Only the owner makes a model's cost from the piece rates (they are pay)."))
    try:
        materials = json.loads(materials) if isinstance(materials, str) else materials
        operations = json.loads(operations) if isinstance(operations, str) else operations
    except ValueError:
        _refuse("BAD_PAYLOAD", _("The materials and the stages are lists."), frappe.ValidationError)
    if L.materials_problem(materials) or not isinstance(operations, list) or not operations or len(operations) > L.MAX_LINES \
            or not all(isinstance(o, str) for o in operations):
        _refuse("BAD_PAYLOAD", _("List the materials (each with a quantity above 0) and the stages."), frappe.ValidationError)
    if not isinstance(item, str) or not frappe.db.exists("Item", item):
        _refuse("NOT_FOUND", _("No such model."), frappe.ValidationError)
    qty = flt(quantity)
    if not math.isfinite(qty) or not 0 < qty <= L.MAX_QTY:
        _refuse("BAD_PAYLOAD", _("The quantity is above 0."), frappe.ValidationError)
    for x in materials:
        uom = frappe.db.get_value("Item", x["item_code"], "stock_uom")
        if not uom:
            _refuse("NOT_FOUND", _("No such material: {0}").format(x["item_code"]), frappe.ValidationError)
        # review 1 #1: ERPNext refuses a fraction of a whole-number unit only when the BOM is submitted; refuse it here, at the draft
        if cint(frappe.db.get_value("UOM", uom, "must_be_whole_number")) and flt(x["qty"]) * qty != int(flt(x["qty"]) * qty):
            _refuse("BAD_PAYLOAD", _("{0} is counted in whole {1}: no fraction.").format(x["item_code"], uom), frappe.ValidationError)
    for o in operations:
        if not frappe.db.exists("Operation", o):
            _refuse("NOT_FOUND", _("No such stage: {0}").format(o), frappe.ValidationError)
    mon = _month(month or str(clock.today())[:7])
    rates = [dict(r) for r in frappe.get_all(PIECE, fields=["operation", "item", "rate", "from_month"], limit_page_length=0)]
    rows, missing = L.piece_operations(rates, operations, item, mon)
    if missing:
        _refuse("NO_RATE", _("These stages have no rate per piece for that month yet: {0}").format(", ".join(missing)), frappe.ValidationError)
    company = company or frappe.db.get_value("Item Default", {"parent": item}, "company") or frappe.defaults.get_user_default("Company") \
        or frappe.db.get_single_value("Global Defaults", "default_company")
    if not company or not frappe.db.exists("Company", company):
        _refuse("NOT_FOUND", _("No such company."), frappe.ValidationError)
    cost = L.cost_per_piece([], rows)
    currency = frappe.get_cached_value("Company", company, "default_currency")
    bom = frappe.get_doc({"doctype": "BOM", "item": item, "quantity": qty, "company": company, "currency": currency, "conversion_rate": 1,
                          "rm_cost_as_per": "Valuation Rate",
                          "with_operations": 0, "fg_based_operating_cost": 1, "operating_cost_per_bom_quantity": cost["labour"],
                          "items": [{"item_code": x["item_code"], "qty": flt(x["qty"]) * qty} for x in materials]})
    bom.flags.ignore_permissions = True
    bom.insert()
    audit_log.log("model_cost_drafted", "BOM", bom.name, details={"item": item, "month": mon, "stages": [r["operation"] for r in rows]})
    per = flt(bom.total_cost) / qty
    return {"bom": bom.name, "month": mon, "cost_per_piece": round(per, 2), "labour_per_piece": round(flt(bom.operating_cost) / qty, 2),
            "materials_per_piece": round(flt(bom.raw_material_cost) / qty, 2), "note": cstr(_("A draft: look at it and submit it in ERPNext."))}
