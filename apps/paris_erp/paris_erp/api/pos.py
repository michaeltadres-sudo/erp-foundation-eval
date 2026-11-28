"""PARIS cashier screen API (contract: docs/PARIS_POS_API.md). Every refusal raises PARISPOSError with a message that
starts with "[CODE]". All checks run before anything is committed; the request transaction makes each call atomic, and
sync_offline isolates each entry with a savepoint. Sales are ERPNext Sales Invoices (is_pos, is_created_using_pos)."""
import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, get_datetime, now_datetime, today

from paris_erp import pos_logic as L
from paris_erp.gift_card import GIFT_CARD_MODE, add_entry, lock_card

SI = "Sales Invoice"
UUID_FIELD = "paris_client_uuid"
TOL = 0.01


class PARISPOSError(frappe.ValidationError):
    http_status_code = 417


def fail(code, message):
    frappe.throw(f"[{code}] {message}", PARISPOSError, title=_("PARIS cashier"))


def _json(value, what="payload"):
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value or "")
    except ValueError:
        fail("BAD_PAYLOAD", f"{what} is not valid JSON")


# ---------------------------------------------------------------- access, settings, shift
def _profile(pos_profile):
    if not pos_profile or not frappe.db.exists("POS Profile", pos_profile):
        fail("BAD_PAYLOAD", f"POS Profile {pos_profile!r} does not exist")
    user = frappe.session.user
    if user != "Administrator" and "System Manager" not in frappe.get_roles(user) and not frappe.db.exists(
            "POS Profile User", {"parent": pos_profile, "parenttype": "POS Profile", "user": user}):
        fail("PERMISSION", f"{user} is not a cashier of POS Profile {pos_profile}")
    profile = frappe.get_doc("POS Profile", pos_profile)
    if cint(profile.disabled):
        fail("PERMISSION", f"POS Profile {pos_profile} is disabled")
    return profile


def _check_invoice_type():
    kind = frappe.db.get_single_value("POS Settings", "invoice_type") or SI
    if kind != SI:
        fail("POS_SETTINGS_INVOICE_TYPE", "POS Settings > Invoice Type must be Sales Invoice for the PARIS cashier screen")


def _open_shift(profile, required=True):
    rows = frappe.get_all("POS Opening Entry", filters={"pos_profile": profile.name, "status": "Open", "docstatus": 1},
                          fields=["name", "period_start_date", "user"], order_by="period_start_date desc")
    if not rows:
        if required:
            fail("NO_OPEN_SHIFT", f"no open POS shift for {profile.name}")
        return None
    shift = rows[0]
    if required:
        if len(rows) > 1:
            fail("NO_OPEN_SHIFT", f"{profile.name} has more than one open shift; close the extra ones")
        if get_datetime(shift.period_start_date).date() != get_datetime(today()).date():
            fail("NO_OPEN_SHIFT", f"shift {shift.name} was opened on another day; close it and open a new one")
        if shift.user != frappe.session.user:
            fail("NO_OPEN_SHIFT", f"shift {shift.name} belongs to {shift.user}; open your own shift")
    return shift


def _mode_types(profile):
    names = [p.mode_of_payment for p in profile.payments]
    types = dict(frappe.get_all("Mode of Payment", filters={"name": ["in", names]}, fields=["name", "type"], as_list=True)) if names else {}
    return {n: types.get(n) for n in names}


def _payment_account(mode, company):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account

    return get_bank_cash_account(mode, company)["account"]


def _cash_mode(profile, types):
    for p in profile.payments:
        if types.get(p.mode_of_payment) == "Cash":
            return p.mode_of_payment
    return "Cash"


# ---------------------------------------------------------------- items
def _attr_kind(attribute):
    a = (attribute or "").lower()
    if "colo" in a:
        return "color"
    if "size" in a:
        return "size"
    return None


def _prices(profile, codes):
    if not codes:
        return {}
    out = {}
    for p in frappe.get_all("Item Price", filters={"price_list": profile.selling_price_list, "item_code": ["in", list(codes)]},
                            fields=["item_code", "price_list_rate", "customer", "valid_from", "valid_upto"],
                            order_by="valid_from asc"):
        if p.customer:
            continue
        if p.valid_upto and get_datetime(p.valid_upto).date() < get_datetime(today()).date():
            continue
        if p.valid_from and get_datetime(p.valid_from).date() > get_datetime(today()).date():
            continue
        out[p.item_code] = flt(p.price_list_rate)
    return out


def _stock(profile, codes):
    if not codes:
        return {}
    return {b.item_code: flt(b.actual_qty) for b in frappe.get_all(
        "Bin", filters={"warehouse": profile.warehouse, "item_code": ["in", list(codes)]}, fields=["item_code", "actual_qty"])}


def _item_rows(profile, codes):
    """Sellable rows (priced in the profile's price list) for the given item codes, in code order."""
    codes = sorted(set(codes))
    if not codes:
        return []
    items = frappe.get_all("Item", filters={"name": ["in", codes], "disabled": 0, "has_variants": 0, "is_sales_item": 1},
                           fields=["name", "item_name", "variant_of", "image", "stock_uom"])
    prices = _prices(profile, [i.name for i in items])
    items = [i for i in items if i.name in prices]
    stock = _stock(profile, [i.name for i in items])
    names = [i.name for i in items]
    templates = {i.variant_of for i in items if i.variant_of}
    t_images = dict(frappe.get_all("Item", filters={"name": ["in", list(templates)]}, fields=["name", "image"], as_list=True)) if templates else {}
    attrs, barcodes = {}, {}
    if names:
        for a in frappe.get_all("Item Variant Attribute", filters={"parent": ["in", names], "parenttype": "Item"},
                                fields=["parent", "attribute", "attribute_value"], order_by="idx asc"):
            attrs.setdefault(a.parent, {})[a.attribute] = a.attribute_value
        for b in frappe.get_all("Item Barcode", filters={"parent": ["in", names], "parenttype": "Item"}, fields=["parent", "barcode"]):
            barcodes.setdefault(b.parent, []).append(b.barcode)
    return [{"item_code": i.name, "item_name": i.item_name, "template": i.variant_of, "uom": i.stock_uom,
             "attributes": attrs.get(i.name, {}), "barcodes": barcodes.get(i.name, []), "price": prices[i.name],
             "stock": stock.get(i.name, 0.0), "image": i.image or t_images.get(i.variant_of) or None}
            for i in sorted(items, key=lambda x: x.name)]


def _profile_item_filters(profile):
    filters = {"disabled": 0, "has_variants": 0, "is_sales_item": 1}
    groups = [g.item_group for g in (profile.get("item_groups") or [])]
    if groups:
        from frappe.utils.nestedset import get_descendants_of

        allowed = set(groups)
        for g in groups:
            allowed.update(get_descendants_of("Item Group", g))
        filters["item_group"] = ["in", list(allowed)]
    return filters


def _templates(rows):
    by_t = {}
    for r in rows:
        if not r["template"]:
            continue
        t = by_t.setdefault(r["template"], {"template": r["template"], "colors": [], "sizes": []})
        for attr, val in r["attributes"].items():
            kind = _attr_kind(attr)
            if kind and val not in t[kind + "s"]:
                t[kind + "s"].append(val)
    if by_t:
        info = {t.name: t for t in frappe.get_all("Item", filters={"name": ["in", list(by_t)]}, fields=["name", "item_name", "image"])}
        for name, t in by_t.items():
            t["item_name"] = info.get(name, {}).get("item_name")
            t["image"] = info.get(name, {}).get("image")
    return sorted(by_t.values(), key=lambda t: t["template"])


# ---------------------------------------------------------------- read API
@frappe.whitelist(methods=["POST", "GET"])
def bootstrap(pos_profile: str, since: str | None = None):
    """Everything the cashier screen caches for offline work (contract: bootstrap)."""
    profile = _profile(pos_profile)
    _check_invoice_type()
    types = _mode_types(profile)
    filters = _profile_item_filters(profile)
    if since:
        filters["modified"] = [">", since]
    codes = frappe.get_all("Item", filters=filters, pluck="name")
    rows = _item_rows(profile, codes)
    shift = _open_shift(profile, required=False)
    cfilters = {"disabled": 0}
    if since:
        cfilters["modified"] = [">", since]
    customers = frappe.get_all("Customer", filters=cfilters, fields=["name", "customer_name", "paris_mobile", "loyalty_program"])
    points = dict(frappe.db.sql("""select customer, sum(loyalty_points) from `tabLoyalty Point Entry`
                                   where company=%s and expiry_date >= %s group by customer""", (profile.company, today())))
    as_of = str(now_datetime())
    outstanding = _outstanding_all(profile.company)
    limits = _limits_all(profile.company)
    return {
        "server_time": str(now_datetime()), "invoice_doctype": SI,
        "profile": {"name": profile.name, "company": profile.company, "warehouse": profile.warehouse,
                    "price_list": profile.selling_price_list, "currency": profile.currency,
                    "max_discount_percent": flt(profile.get("paris_max_discount_percent")),
                    "allow_credit": cint(profile.allow_partial_payment), "default_customer": profile.customer,
                    "loyalty_enabled": cint(bool(frappe.db.exists("Loyalty Program", {"company": profile.company})))},
        "open_shift": {"name": shift.name, "period_start_date": str(shift.period_start_date), "user": shift.user} if shift else None,
        "payment_modes": [{"mode_of_payment": p.mode_of_payment, "type": types.get(p.mode_of_payment), "default": cint(p.default)}
                          for p in profile.payments],
        "items": rows, "templates": _templates(rows),
        "customers": [{"customer": c.name, "customer_name": c.customer_name, "mobile": c.paris_mobile,
                       "loyalty_program": c.loyalty_program, "loyalty_points": cint(points.get(c.name) or 0),
                       "outstanding": flt(outstanding.get(c.name), 2), "credit_limit": flt(limits.get(c.name), 2),
                       "balance_as_of": as_of} for c in customers],
    }


@frappe.whitelist(methods=["POST", "GET"])
def search_items(pos_profile: str, query: str, limit: int | str | None = 20):
    profile = _profile(pos_profile)
    q = cstr(query).strip()
    if not q:
        return {"items": []}
    limit = min(max(cint(limit) or 20, 1), 200)
    like = f"%{q}%"
    filters = _profile_item_filters(profile)
    codes = set(frappe.get_all("Item", filters=filters, or_filters={"name": ["like", like], "item_name": ["like", like],
                                                                     "variant_of": ["like", like]}, pluck="name", limit=limit * 3))
    codes.update(frappe.get_all("Item Barcode", filters={"barcode": ["like", like], "parenttype": "Item"}, pluck="parent", limit=limit))
    return {"items": _item_rows(profile, codes)[:limit]}


@frappe.whitelist(methods=["POST", "GET"])
def scan_barcode(pos_profile: str, barcode: str):
    profile = _profile(pos_profile)
    code = frappe.db.get_value("Item Barcode", {"barcode": cstr(barcode).strip(), "parenttype": "Item"}, "parent")
    if not code and frappe.db.exists("Item", cstr(barcode).strip()):
        code = cstr(barcode).strip()
    rows = _item_rows(profile, [code]) if code else []
    if not rows:
        fail("ITEM_NOT_FOUND", f"no sellable item with barcode {barcode}")
    return {"item": rows[0]}


@frappe.whitelist(methods=["POST", "GET"])
def variant_grid(pos_profile: str, template: str):
    profile = _profile(pos_profile)
    codes = frappe.get_all("Item", filters={"variant_of": template, "disabled": 0}, pluck="name")
    rows = _item_rows(profile, codes)
    if not rows:
        fail("ITEM_NOT_FOUND", f"no sellable variants of {template}")
    t = _templates(rows)[0]
    cells = []
    for r in rows:
        kinds = {_attr_kind(a): v for a, v in r["attributes"].items()}
        cells.append({"color": kinds.get("color"), "size": kinds.get("size"), "item_code": r["item_code"], "price": r["price"],
                      "stock": r["stock"], "image": r["image"]})
    return {"template": template, "item_name": t.get("item_name"), "image": t.get("image"), "colors": t["colors"], "sizes": t["sizes"], "cells": cells}


@frappe.whitelist(methods=["POST", "GET"])
def loyalty_balance(customer: str):
    if not frappe.db.exists("Customer", customer):
        fail("BAD_PAYLOAD", f"customer {customer} does not exist")
    frappe.has_permission("Customer", "read", customer, throw=True)
    return _loyalty(customer)


def _loyalty(customer, company=None):
    from erpnext.accounts.doctype.loyalty_program.loyalty_program import get_loyalty_details

    program = frappe.db.get_value("Customer", customer, "loyalty_program")
    if not program:
        return {"customer": customer, "loyalty_program": None, "points": 0, "conversion_factor": 0, "value": 0}
    lp = frappe.db.get_value("Loyalty Program", program, ["company", "conversion_factor", "expense_account", "cost_center"], as_dict=True)
    d = get_loyalty_details(customer, program, today(), company or lp.company)
    points = cint(d.get("loyalty_points") or 0)
    return {"customer": customer, "loyalty_program": program, "points": points, "conversion_factor": flt(lp.conversion_factor),
            "value": flt(points * flt(lp.conversion_factor), 2), "company": lp.company,
            "expense_account": lp.expense_account, "cost_center": lp.cost_center}


@frappe.whitelist(methods=["POST", "GET"])
def gift_card_balance(card_code: str):
    card = frappe.db.get_value("PARIS Gift Card", cstr(card_code).strip(), ["card_code", "balance", "status"], as_dict=True)
    if not card:
        fail("GIFT_CARD_UNKNOWN", f"gift card {card_code} does not exist")
    return {"card_code": card.card_code, "balance": flt(card.balance), "status": card.status}


# ---------------------------------------------------------------- customer balance (owner decision 28 Nov: shown on the screen)
def _outstanding_all(company):
    """Receivable balance per customer from the ledger (debit - credit), the same source as ERPNext's outstanding."""
    return {r[0]: flt(r[1]) for r in frappe.db.sql("""select party, sum(debit - credit) from `tabGL Entry`
        where company=%s and party_type='Customer' and is_cancelled=0 group by party""", (company,))}


def _limits_all(company):
    return {r[0]: flt(r[1]) for r in frappe.db.sql("""select parent, credit_limit from `tabCustomer Credit Limit`
        where parenttype='Customer' and company=%s""", (company,))}


@frappe.whitelist(methods=["POST", "GET"])
def customer_balance(customer: str, pos_profile: str | None = None):
    """Live outstanding balance and credit limit of a customer (online)."""
    from erpnext.selling.doctype.customer.customer import get_credit_limit, get_customer_outstanding

    if not customer or not frappe.db.exists("Customer", customer):
        fail("BAD_PAYLOAD", f"customer {customer} does not exist")
    if pos_profile:
        company = _profile(pos_profile).company
    else:
        frappe.has_permission("Customer", "read", customer, throw=True)
        company = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
    limit = flt(get_credit_limit(customer, company))
    outstanding = flt(get_customer_outstanding(customer, company))
    return {"customer": customer, "company": company, "outstanding": flt(outstanding, 2), "credit_limit": flt(limit, 2),
            "available_credit": flt(max(0.0, limit - outstanding), 2) if limit > 0 else 0.0, "balance_as_of": str(now_datetime())}


# ---------------------------------------------------------------- customers
def _resolve_customer(profile, data, phone, name):
    """Returns the Customer id. An explicit id wins; else a phone finds or (with a name) creates the customer;
    else the profile's walk-in customer."""
    if data.get("customer"):
        if not frappe.db.exists("Customer", data["customer"]):
            fail("BAD_PAYLOAD", f"customer {data['customer']} does not exist")
        return data["customer"]
    if phone:
        found = frappe.db.get_value("Customer", {"paris_mobile": phone}, "name")
        if found:
            return found
        if name:
            base = frappe.db.get_value("Customer", profile.customer, ["customer_group", "territory"], as_dict=True) or {}
            limit = flt(frappe.db.get_single_value("PARIS Settings", "default_credit_limit"))
            doc = frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual",
                                  "customer_group": base.get("customer_group") or frappe.db.get_value("Customer Group", {"is_group": 0}),
                                  "territory": base.get("territory") or frappe.db.get_value("Territory", {"is_group": 0}),
                                  "paris_mobile": phone, "mobile_no": phone,
                                  "credit_limits": [{"company": profile.company, "credit_limit": limit}] if limit > 0 else []})
            doc.flags.ignore_permissions = True
            doc.insert()
            return doc.name
    return profile.customer


# ---------------------------------------------------------------- the sale
def _existing(uuid):
    return frappe.db.get_value(SI, {UUID_FIELD: uuid}, ["name", "docstatus"], as_dict=True) if uuid else None


def _response(name, status):
    inv = frappe.db.get_value(SI, name, ["name", "docstatus", "customer", "paris_customer_name", "paris_customer_phone", "grand_total",
                                         "rounded_total", "paid_amount", "change_amount", "outstanding_amount", "loyalty_points",
                                         "is_return", "return_against"], as_dict=True)
    gc = frappe.db.get_value("PARIS Gift Card Entry", {"sales_invoice": name, "entry_type": "Redeem"}, ["gift_card", "balance_after"], as_dict=True)
    wa = frappe.db.get_value("PARIS WhatsApp Message", {"sales_invoice": name}, "name")
    return {"status": status, "invoice": inv.name, "docstatus": inv.docstatus, "customer": inv.customer,
            "customer_name": inv.paris_customer_name, "customer_phone": inv.paris_customer_phone,
            "grand_total": flt(inv.rounded_total or inv.grand_total), "paid_amount": flt(inv.paid_amount),
            "change_amount": flt(inv.change_amount), "outstanding_amount": flt(inv.outstanding_amount),
            "loyalty_points_redeemed": cint(inv.loyalty_points), "gift_card_balance": flt(gc.balance_after) if gc else None,
            "whatsapp_message": wa}


class _Review(Exception):
    """Raised inside sync_offline when the entry is kept as a draft for review."""

    def __init__(self, code, kind, message, details=None):
        super().__init__(message)
        self.code, self.kind, self.message, self.details = code, kind, message, details or {}


def _build_and_submit(data, offline_sync=False, conflicts=None, conflicts_credit=None):
    """The whole sale, rules in the contract's order. Returns the invoice name (submitted, or a draft under review
    when offline_sync hits a stock shortage, signalled with _Review after the draft is saved)."""
    conflicts = conflicts if conflicts is not None else []
    conflicts_credit = conflicts_credit if conflicts_credit is not None else []
    uuid = cstr(data.get("client_uuid")).strip()
    if not uuid or len(uuid) > 64:
        fail("BAD_PAYLOAD", "client_uuid is required (at most 64 characters)")
    profile = _profile(data.get("pos_profile"))
    _check_invoice_type()
    offline = offline_sync or cint(data.get("offline"))
    redeem_points = cint(data.get("redeem_loyalty_points"))
    gift = data.get("gift_card") or None
    if offline and redeem_points:
        fail("LOYALTY_OFFLINE", "loyalty points can only be redeemed online, with the live balance")
    if offline and gift:
        fail("GIFT_CARD_OFFLINE", "a gift card can only be redeemed online, with the live balance")
    shift = _open_shift(profile)
    types = _mode_types(profile)

    phone = L.normalize_phone(data.get("customer_phone"))
    name = cstr(data.get("customer_name")).strip()
    bad_phone = bool(phone) and not L.valid_phone(phone)
    if bad_phone and not offline_sync:
        fail("BAD_PHONE", f"{data.get('customer_phone')!r} is not an Egyptian mobile number (01 then 0/1/2/5, 11 digits)")

    lines = data.get("items") or []
    if not lines:
        fail("BAD_PAYLOAD", "the invoice has no items")
    codes = [cstr(x.get("item_code")) for x in lines]
    known = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", codes]}, fields=["name", "disabled", "has_variants", "is_stock_item"])}
    for c in codes:
        if c not in known or cint(known[c].disabled) or cint(known[c].has_variants):
            fail("UNKNOWN_ITEM", f"{c} is not a sellable item")
    prices = _prices(profile, codes)
    rows, list_total, net_total, need = [], 0.0, 0.0, {}
    for i, x in enumerate(lines, start=1):
        qty, disc = flt(x.get("qty")), flt(x.get("discount_percentage"))
        if qty <= 0 or disc < 0 or disc > 100:
            fail("BAD_PAYLOAD", f"line {i}: qty must be > 0 and discount between 0 and 100")
        price = prices.get(x["item_code"])
        if price is None:
            fail("NO_PRICE", f"{x['item_code']} has no price in {profile.selling_price_list}")
        client_price = x.get("price")
        if offline_sync and client_price not in (None, "") and abs(flt(client_price) - price) > TOL:
            conflicts.append({"item_code": x["item_code"], "offline_price": flt(client_price), "server_price": price})
            price = flt(client_price)      # the customer paid the offline price; the difference is reviewed
        rate = L.money(price * (1 - disc / 100.0))
        list_total += price * qty
        net_total += rate * qty
        need[x["item_code"]] = need.get(x["item_code"], 0.0) + qty
        rows.append({"item_code": x["item_code"], "qty": qty, "price_list_rate": price, "discount_percentage": disc, "rate": rate,
                     "warehouse": profile.warehouse, "paris_line_note": cstr(x.get("note")).strip() or None})
    inv_disc = flt(data.get("discount_percentage"))
    if inv_disc < 0 or inv_disc > 100:
        fail("BAD_PAYLOAD", "invoice discount must be between 0 and 100")
    errs = L.discount_errors([r["discount_percentage"] for r in rows], inv_disc, list_total, net_total * (1 - inv_disc / 100.0),
                             profile.get("paris_max_discount_percent"))
    if errs:
        fail("DISCOUNT_OVER_LIMIT", "; ".join(errs))

    stock = _stock(profile, [c for c in need if cint(known[c].is_stock_item)])
    short = [{"item_code": c, "needed": q, "on_hand": stock.get(c, 0.0)} for c, q in need.items()
             if cint(known[c].is_stock_item) and q > stock.get(c, 0.0) + 1e-9]
    if short and not offline_sync:
        fail("INSUFFICIENT_STOCK", "; ".join(f"{s['item_code']}: {s['needed']:g} wanted, {s['on_hand']:g} on hand" for s in short))

    # Offline sale with a bad phone: never create a customer from it; keep the sale as a draft for review below.
    customer = _resolve_customer(profile, data, "" if bad_phone else phone, name)

    payments = []
    for p in data.get("payments") or []:
        mode = p.get("mode_of_payment")
        if mode not in types or mode == GIFT_CARD_MODE:
            fail("BAD_PAYLOAD", f"mode of payment {mode!r} is not allowed here")
        payments.append({"mode_of_payment": mode, "type": types[mode], "amount": flt(p.get("amount"))})

    loyalty = None
    if redeem_points:
        loyalty = _loyalty(customer, profile.company)
        if not loyalty["loyalty_program"]:
            fail("LOYALTY_BALANCE", f"customer {customer} has no loyalty program")
        if redeem_points < 0 or redeem_points > loyalty["points"]:
            fail("LOYALTY_BALANCE", f"{redeem_points} points asked, {loyalty['points']} available")

    gift_amount, card = 0.0, None
    if gift:
        if GIFT_CARD_MODE not in types:
            fail("BAD_PAYLOAD", f"POS Profile {profile.name} has no {GIFT_CARD_MODE} mode of payment")
        card = lock_card(cstr(gift.get("card_code")).strip())
        gift_amount = flt(gift.get("amount"))
        if not card or card.status != "Active" or card.company != profile.company:
            fail("GIFT_CARD_UNKNOWN", f"gift card {gift.get('card_code')} is unknown or disabled")
        if gift_amount <= 0:
            fail("BAD_PAYLOAD", "gift card amount must be more than 0")
        if gift_amount > flt(card.balance) + 1e-9:
            fail("GIFT_CARD_BALANCE", f"gift card {card.card_code} has {flt(card.balance):g} left, {gift_amount:g} asked")
        payments.append({"mode_of_payment": GIFT_CARD_MODE, "type": types[GIFT_CARD_MODE], "amount": gift_amount})

    cash_acc_mode = _cash_mode(profile, types)
    doc = frappe.get_doc({
        "doctype": SI, "company": profile.company, "customer": customer, "is_pos": 1, "is_created_using_pos": 1, "pos_profile": profile.name,
        "update_stock": 1, "posting_date": today(), "set_warehouse": profile.warehouse, "selling_price_list": profile.selling_price_list,
        "currency": profile.currency, "ignore_pricing_rule": 1, "taxes": [], "items": rows,
        "additional_discount_percentage": inv_disc, "apply_discount_on": "Grand Total",
        "account_for_change_amount": profile.account_for_change_amount or _payment_account(cash_acc_mode, profile.company),
        "payments": [{"mode_of_payment": p["mode_of_payment"], "amount": p["amount"], "account": _payment_account(p["mode_of_payment"], profile.company)}
                     for p in payments],
        UUID_FIELD: uuid, "paris_customer_name": name or None, "paris_customer_phone": phone or None,
        "paris_invoice_note": cstr(data.get("note")).strip() or None,
        "paris_offline_created_at": data.get("offline_created_at") if offline_sync else None,
    })
    cust_lp = frappe.db.get_value("Customer", customer, "loyalty_program")
    if cust_lp and frappe.db.get_value("Loyalty Program", cust_lp, "company") == profile.company:
        doc.loyalty_program = cust_lp            # earning (ERPNext only earns when the invoice names the program)
    if redeem_points:
        doc.redeem_loyalty_points = 1
        doc.loyalty_points = redeem_points
        doc.loyalty_redemption_account = loyalty["expense_account"]
        doc.loyalty_redemption_cost_center = loyalty["cost_center"]
    doc.flags.paris_gift_card_checked = bool(gift)
    try:
        doc.insert()
    except frappe.UniqueValidationError:
        fail("DUPLICATE_IN_PROGRESS", f"another request is saving client_uuid {uuid}; retry to get its invoice")

    if short:   # offline_sync only: keep the sale as a draft for the branch manager
        raise _Review("INSUFFICIENT_STOCK", "Stock", "stock is short in the branch", {"short": short, "invoice": doc.name})

    total = flt(doc.rounded_total or doc.grand_total)
    s = L.settle(total, payments, extra_paid=flt(doc.loyalty_amount))
    if s["code"]:
        fail(s["code"], f"payments {s['paid']:g} do not fit the total {total:g} (change is given in cash only)")
    if s["unpaid"] > TOL:
        c_name = name or (frappe.db.get_value("Customer", customer, "customer_name") if customer != profile.customer else "")
        c_phone = phone or (frappe.db.get_value("Customer", customer, "paris_mobile") if customer != profile.customer else "")
        problem = None
        if not cint(profile.allow_partial_payment):
            problem = ("CREDIT_NOT_ALLOWED", f"POS Profile {profile.name} does not allow credit sales")
        elif customer == profile.customer or not c_name or not c_phone:
            problem = ("CREDIT_PHONE_REQUIRED", "a credit sale needs the customer's name and mobile number")
        elif not L.valid_phone(c_phone):
            problem = ("BAD_PHONE", f"{c_phone!r} is not an Egyptian mobile number")
        if problem and offline_sync:
            # The goods already left with the customer: keep the sale as a draft for review, never drop it.
            raise _Review(problem[0], "Credit", problem[1], {"invoice": doc.name, "unpaid": s["unpaid"]})
        if problem:
            fail(*problem)
        doc.paris_customer_name, doc.paris_customer_phone = c_name, c_phone
        if offline_sync:
            # Owner decision 28 Nov 2026: an offline credit sale is posted even if the limit is now exceeded, and
            # logged for review. ERPNext's own on_submit credit check would refuse it, so it is skipped for this
            # document only (instance attribute; the class method is untouched for every other invoice).
            over = _credit_excess(customer, profile.company, s["unpaid"])
            if over:
                conflicts_credit.append(over)
                doc.check_credit_limit = lambda: None
        else:
            _check_credit(customer, profile.company, s["unpaid"])
    elif bad_phone:   # offline cash sale with a bad phone: kept as a draft so the number can be fixed, then posted
        raise _Review("BAD_PHONE", "Credit", f"{data.get('customer_phone')!r} is not an Egyptian mobile number", {"invoice": doc.name})
    doc.flags.paris_gift_card_checked = bool(gift)
    doc.submit()
    if gift:
        add_entry(card.card_code, "Redeem", -gift_amount, sales_invoice=doc.name, pos_profile=profile.name,
                  pos_opening_entry=shift.name, mode_of_payment=GIFT_CARD_MODE)
    if cint(data.get("send_whatsapp")) and doc.paris_customer_phone:
        _queue_whatsapp(doc.name)
    return doc.name


def _credit_excess(customer, company, unpaid):
    """None when within the limit, else the numbers for the review log."""
    from erpnext.selling.doctype.customer.customer import get_credit_limit, get_customer_outstanding

    limit = flt(get_credit_limit(customer, company))
    outstanding = flt(get_customer_outstanding(customer, company))
    if limit <= 0 or outstanding + unpaid > limit + TOL:
        return {"customer": customer, "credit_limit": limit, "outstanding_before": outstanding, "unpaid": unpaid,
                "over_by": flt(outstanding + unpaid - limit, 2)}
    return None


def _check_credit(customer, company, unpaid):
    from erpnext.selling.doctype.customer.customer import get_credit_limit, get_customer_outstanding

    limit = flt(get_credit_limit(customer, company))
    if limit <= 0:
        fail("CREDIT_LIMIT", f"customer {customer} has no credit limit; credit sales need one")
    outstanding = flt(get_customer_outstanding(customer, company))
    if outstanding + unpaid > limit + TOL:
        fail("CREDIT_LIMIT", f"customer {customer} would owe {outstanding + unpaid:g}, above the limit {limit:g}")


@frappe.whitelist(methods=["POST"])
def submit_invoice(payload: str):
    data = _json(payload)
    found = _existing(cstr(data.get("client_uuid")).strip())
    if found:
        return _response(found.name, "duplicate" if found.docstatus else "review")
    return _response(_build_and_submit(data), "created")


# ---------------------------------------------------------------- returns
def _returned_qty(row_names):
    if not row_names:
        return {}
    rows = frappe.db.sql("""select sii.sales_invoice_item, sum(sii.qty) from `tabSales Invoice Item` sii
                            join `tabSales Invoice` si on si.name = sii.parent
                            where si.docstatus = 1 and si.is_return = 1 and sii.sales_invoice_item in %s
                            group by sii.sales_invoice_item""", (tuple(row_names),))
    return {r[0]: abs(flt(r[1])) for r in rows}


@frappe.whitelist(methods=["POST", "GET"])
def find_invoice_for_return(pos_profile: str, invoice: str | None = None, date: str | None = None, phone: str | None = None):
    profile = _profile(pos_profile)
    filters = {"docstatus": 1, "is_return": 0, "company": profile.company, "is_pos": 1}
    if invoice:
        filters["name"] = invoice
    elif date:
        filters["posting_date"] = date
        filters["pos_profile"] = profile.name
    else:
        fail("BAD_PAYLOAD", "give an invoice number or a date")
    if phone:
        filters["paris_customer_phone"] = L.normalize_phone(phone)
    invs = frappe.get_all(SI, filters=filters, fields=["name", "posting_date", "customer", "paris_customer_name", "paris_customer_phone",
                                                       "grand_total", "rounded_total"], order_by="creation desc", limit=50)
    out = []
    for inv in invs:
        items = frappe.get_all("Sales Invoice Item", filters={"parent": inv.name, "parenttype": SI},
                               fields=["name", "item_code", "item_name", "qty", "rate"], order_by="idx asc")
        back = _returned_qty([i.name for i in items])
        images = dict(frappe.get_all("Item", filters={"name": ["in", [i.item_code for i in items]]}, fields=["name", "image"], as_list=True))
        out.append({"invoice": inv.name, "posting_date": str(inv.posting_date), "customer": inv.customer,
                    "customer_name": inv.paris_customer_name, "customer_phone": inv.paris_customer_phone,
                    "grand_total": flt(inv.rounded_total or inv.grand_total),
                    "lines": [{"row": i.name, "item_code": i.item_code, "item_name": i.item_name, "qty": flt(i.qty),
                               "returned_qty": back.get(i.name, 0.0), "returnable_qty": L.returnable_qty(i.qty, back.get(i.name, 0.0)),
                               "rate": flt(i.rate), "image": images.get(i.item_code)} for i in items]})
    return {"invoices": out}


@frappe.whitelist(methods=["POST"])
def submit_return(payload: str):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

    data = _json(payload)
    uuid = cstr(data.get("client_uuid")).strip()
    if not uuid or len(uuid) > 64:
        fail("BAD_PAYLOAD", "client_uuid is required (at most 64 characters)")
    found = _existing(uuid)
    if found:
        return _return_response(found.name, "duplicate")
    profile = _profile(data.get("pos_profile"))
    _check_invoice_type()
    _open_shift(profile)
    types = _mode_types(profile)
    orig_name = data.get("original_invoice")
    orig = frappe.db.get_value(SI, orig_name, ["name", "docstatus", "is_return", "company", "is_pos"], as_dict=True) if orig_name else None
    if not orig or orig.docstatus != 1 or orig.is_return or orig.company != profile.company:
        fail("BAD_PAYLOAD", f"{orig_name} is not a submitted sale of {profile.company}")
    sold = {i.name: i for i in frappe.get_all("Sales Invoice Item", filters={"parent": orig.name, "parenttype": SI},
                                               fields=["name", "item_code", "qty"])}
    wanted = {}
    for ln in data.get("lines") or []:
        row = ln.get("row")
        if row not in sold:
            fail("BAD_PAYLOAD", f"row {row} is not a line of {orig.name}")
        wanted[row] = wanted.get(row, 0.0) + flt(ln.get("qty"))
    if not wanted:
        fail("BAD_PAYLOAD", "choose at least one line to return")
    back = _returned_qty(list(wanted))
    for row, qty in wanted.items():
        err = L.return_error(sold[row].qty, back.get(row, 0.0), qty)
        if err:
            fail("RETURN_QTY", f"{sold[row].item_code}: {err}")
    refund_mode = data.get("refund_mode") or _cash_mode(profile, types)
    if refund_mode not in types or refund_mode == GIFT_CARD_MODE:
        fail("BAD_PAYLOAD", f"refund mode {refund_mode!r} is not allowed")

    ret = make_sales_return(orig.name)
    ret.items = [i for i in ret.items if i.sales_invoice_item in wanted]
    for i in ret.items:
        i.qty = -wanted[i.sales_invoice_item]
        i.warehouse = profile.warehouse
    ret.set_warehouse = profile.warehouse
    ret.pos_profile = profile.name
    ret.is_pos, ret.is_created_using_pos, ret.update_stock = 1, 1, 1
    ret.posting_date = today()
    ret.set(UUID_FIELD, uuid)
    ret.paris_invoice_note = cstr(data.get("note")).strip() or None
    ret.payments = []
    ret.redeem_loyalty_points, ret.loyalty_points, ret.loyalty_amount = 0, 0, 0
    ret.insert()
    total = flt(ret.rounded_total or ret.grand_total)       # negative
    outstanding = flt(frappe.db.get_value(SI, orig.name, "outstanding_amount"))
    refund = total if outstanding <= TOL else min(0.0, total + outstanding)   # a credit sale's debt is reduced first
    ret.set("payments", [])
    if abs(refund) > TOL:
        ret.append("payments", {"mode_of_payment": refund_mode, "amount": refund, "account": _payment_account(refund_mode, profile.company)})
    ret.save()
    ret.submit()
    return _return_response(ret.name, "created")


def _return_response(name, status):
    r = frappe.db.get_value(SI, name, ["name", "return_against", "grand_total", "rounded_total", "paid_amount"], as_dict=True)
    pay = frappe.get_all("Sales Invoice Payment", filters={"parent": name, "parenttype": SI}, fields=["mode_of_payment", "amount"])
    pay = [p for p in pay if flt(p.amount)]
    return {"status": status, "return_invoice": r.name, "return_against": r.return_against, "grand_total": flt(r.rounded_total or r.grand_total),
            "refund": {"mode": pay[0].mode_of_payment, "amount": flt(pay[0].amount)} if pay else None}


# ---------------------------------------------------------------- cash moves
@frappe.whitelist(methods=["POST"])
def cash_move(pos_profile: str, direction: str | None = None, amount: str | float | None = None, reason: str | None = None,
              client_uuid: str | None = None):
    reason = cstr(reason).strip()
    if not reason:
        fail("REASON_REQUIRED", "a cash in/out needs a written reason")
    if client_uuid:
        found = frappe.db.get_value("PARIS Cash Move", {"client_uuid": client_uuid}, ["name", "journal_entry", "direction", "amount"], as_dict=True)
        if found:
            return {"status": "duplicate", "cash_move": found.name, "journal_entry": found.journal_entry,
                    "drawer_effect": flt(found.amount) if found.direction == "In" else -flt(found.amount)}
    profile = _profile(pos_profile)
    d = cstr(direction).strip().lower()
    if d not in ("in", "out"):
        fail("BAD_PAYLOAD", "direction must be in or out")
    amt = flt(amount)
    if amt <= 0:
        fail("BAD_PAYLOAD", "amount must be more than 0")
    shift = _open_shift(profile)
    types = _mode_types(profile)
    doc = frappe.get_doc({"doctype": "PARIS Cash Move", "direction": d.title(), "amount": amt, "reason": reason,
                          "mode_of_payment": _cash_mode(profile, types), "pos_profile": profile.name, "pos_opening_entry": shift.name,
                          "company": profile.company, "posting_date": today(), "user": frappe.session.user, "client_uuid": client_uuid or None})
    doc.flags.ignore_permissions = True
    doc.insert()
    doc.submit()
    return {"status": "created", "cash_move": doc.name, "journal_entry": doc.journal_entry, "drawer_effect": amt if d == "in" else -amt}


# ---------------------------------------------------------------- gift cards
def _gift_card_money(profile, shift, card_code, amount, mode, entry_type, client_uuid):
    types = _mode_types(profile)
    if mode not in types or mode == GIFT_CARD_MODE:
        fail("BAD_PAYLOAD", f"mode of payment {mode!r} is not allowed for selling a gift card")
    liability = _payment_account(GIFT_CARD_MODE, profile.company)
    cost_center = profile.cost_center or frappe.get_cached_value("Company", profile.company, "cost_center")
    je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": profile.company, "posting_date": today(),
                         "cheque_no": card_code, "cheque_date": today(),
                         "user_remark": _("PARIS gift card {0}: {1}").format(entry_type.lower(), card_code),
                         "accounts": [{"account": _payment_account(mode, profile.company), "debit_in_account_currency": amount, "cost_center": cost_center},
                                      {"account": liability, "credit_in_account_currency": amount, "cost_center": cost_center}]})
    je.flags.ignore_permissions = True
    je.insert()
    je.submit()
    entry, balance = add_entry(card_code, entry_type, amount, mode_of_payment=mode, pos_profile=profile.name, pos_opening_entry=shift.name,
                               journal_entry=je.name, client_uuid=client_uuid or None)
    return {"card_code": card_code, "balance": balance, "entry": entry, "journal_entry": je.name}


def _gift_dup(client_uuid):
    if not client_uuid:
        return None
    e = frappe.db.get_value("PARIS Gift Card Entry", {"client_uuid": client_uuid}, ["gift_card", "name", "journal_entry"], as_dict=True)
    if e:
        return {"status": "duplicate", "card_code": e.gift_card, "entry": e.name, "journal_entry": e.journal_entry,
                "balance": flt(frappe.db.get_value("PARIS Gift Card", e.gift_card, "balance"))}


@frappe.whitelist(methods=["POST"])
def gift_card_issue(pos_profile: str, card_code: str, amount: str | float, mode_of_payment: str | None = None,
                    customer: str | None = None, client_uuid: str | None = None):
    dup = _gift_dup(client_uuid)
    if dup:
        return dup
    profile = _profile(pos_profile)
    code = cstr(card_code).strip()
    if not code or len(code) > 64:
        fail("BAD_PAYLOAD", "card_code is required")
    amt = flt(amount)
    if amt <= 0:
        fail("BAD_PAYLOAD", "amount must be more than 0")
    if frappe.db.exists("PARIS Gift Card", code):
        fail("GIFT_CARD_EXISTS", f"gift card {code} already exists; use top-up")
    shift = _open_shift(profile)
    if customer and not frappe.db.exists("Customer", customer):
        fail("BAD_PAYLOAD", f"customer {customer} does not exist")
    card = frappe.get_doc({"doctype": "PARIS Gift Card", "card_code": code, "company": profile.company, "status": "Active", "balance": 0,
                           "customer": customer or None, "issued_on": today()})
    card.flags.ignore_permissions = True
    card.insert()
    out = _gift_card_money(profile, shift, code, amt, mode_of_payment or _cash_mode(profile, _mode_types(profile)), "Issue", client_uuid)
    return dict(out, status="created")


@frappe.whitelist(methods=["POST"])
def gift_card_topup(pos_profile: str, card_code: str, amount: str | float, mode_of_payment: str | None = None,
                    client_uuid: str | None = None):
    dup = _gift_dup(client_uuid)
    if dup:
        return dup
    profile = _profile(pos_profile)
    code = cstr(card_code).strip()
    card = lock_card(code)
    if not card or card.status != "Active" or card.company != profile.company:
        fail("GIFT_CARD_UNKNOWN", f"gift card {code} is unknown or disabled")
    amt = flt(amount)
    if amt <= 0:
        fail("BAD_PAYLOAD", "amount must be more than 0")
    shift = _open_shift(profile)
    out = _gift_card_money(profile, shift, code, amt, mode_of_payment or _cash_mode(profile, _mode_types(profile)), "Top Up", client_uuid)
    return dict(out, status="created")


# ---------------------------------------------------------------- offline sync
def _issue(uuid, kind, message, entry, invoice=None, details=None):
    """One open PARIS Sync Issue per (uuid, type); a retried batch does not add another."""
    found = frappe.db.get_value("PARIS Sync Issue", {"client_uuid": uuid, "issue_type": kind}, "name")
    if found:
        return found
    doc = frappe.get_doc({"doctype": "PARIS Sync Issue", "issue_type": kind, "status": "Open", "client_uuid": uuid,
                          "pos_profile": entry.get("pos_profile") if frappe.db.exists("POS Profile", entry.get("pos_profile") or "") else None,
                          "sales_invoice": invoice, "offline_created_at": entry.get("offline_created_at") or None,
                          "message": message[:1000], "details": json.dumps(details or {}, default=str, ensure_ascii=False, indent=1),
                          "payload": json.dumps(entry, default=str, ensure_ascii=False, indent=1)})
    doc.flags.ignore_permissions = True
    doc.insert()
    return doc.name


_KIND = {"LOYALTY_OFFLINE": "Offline Redemption", "GIFT_CARD_OFFLINE": "Offline Redemption", "CREDIT_LIMIT": "Credit",
         "CREDIT_PHONE_REQUIRED": "Credit", "CREDIT_NOT_ALLOWED": "Credit", "BAD_PHONE": "Credit", "NO_OPEN_SHIFT": "Session"}


def _code_of(exc):
    import re

    m = re.search(r"\[([A-Z_]+)\]", str(exc))
    return m.group(1) if m else "ERROR"


def _sync_one(entry):
    uuid = cstr(entry.get("client_uuid")).strip()
    if not uuid:
        return {"client_uuid": None, "status": "refused", "code": "BAD_PAYLOAD", "invoice": None, "issue": None}
    found = _existing(uuid)
    if found:
        if found.docstatus == 1:
            return {"client_uuid": uuid, "status": "duplicate", "invoice": found.name, "code": None, "issue": None}
        issue = frappe.db.get_value("PARIS Sync Issue", {"client_uuid": uuid, "status": "Open"}, ["name", "issue_type"], as_dict=True)
        return {"client_uuid": uuid, "status": "review", "invoice": found.name, "issue": issue.name if issue else None,
                "code": "INSUFFICIENT_STOCK" if issue and issue.issue_type == "Stock" else None}
    sp = "paris_sync_" + frappe.generate_hash(length=8)
    frappe.db.savepoint(sp)
    conflicts, credit = [], []
    try:
        name = _build_and_submit(entry, offline_sync=True, conflicts=conflicts, conflicts_credit=credit)
    except _Review as r:
        name = r.details.get("invoice")
        issue = _issue(uuid, r.kind, r.message, entry, invoice=name, details=r.details)
        return {"client_uuid": uuid, "status": "review", "invoice": name, "code": r.code, "issue": issue}
    except Exception as e:
        frappe.db.rollback(save_point=sp)
        frappe.local.message_log = []
        code = _code_of(e)
        kind = _KIND.get(code, "Stock" if code == "INSUFFICIENT_STOCK" else "Error")
        issue = _issue(uuid, kind, str(e), entry, details={"code": code, "exception": type(e).__name__})
        return {"client_uuid": uuid, "status": "refused", "invoice": None, "code": code, "issue": issue}
    issue, code = None, None
    if conflicts:
        issue = _issue(uuid, "Price", "sold offline at a price that has changed since", entry, invoice=name, details={"lines": conflicts})
    if credit:
        code = "CREDIT_LIMIT_EXCEEDED"
        issue = _issue(uuid, "credit_limit_exceeded", "offline credit sale posted above the customer's credit limit", entry,
                       invoice=name, details=credit[0])
    return {"client_uuid": uuid, "status": "created", "invoice": name, "code": code, "issue": issue}


@frappe.whitelist(methods=["POST"])
def sync_offline(batch: str):
    entries = _json(batch, "batch")
    if not isinstance(entries, list):
        fail("BAD_PAYLOAD", "batch must be a JSON list")
    if len(entries) > 200:
        fail("BAD_PAYLOAD", "at most 200 invoices per batch")
    return {"results": [_sync_one(e if isinstance(e, dict) else {}) for e in entries]}


# ---------------------------------------------------------------- WhatsApp (stub)
def _queue_whatsapp(invoice):
    found = frappe.db.get_value("PARIS WhatsApp Message", {"sales_invoice": invoice}, ["name", "status"], as_dict=True)
    if found:
        return {"message": found.name, "status": found.status, "created": False}
    inv = frappe.db.get_value(SI, invoice, ["name", "paris_customer_phone", "paris_customer_name", "customer_name", "grand_total",
                                            "rounded_total", "outstanding_amount", "posting_date", "currency"], as_dict=True)
    if not inv or not inv.paris_customer_phone:
        fail("BAD_PAYLOAD", f"invoice {invoice} has no customer mobile number")
    who = inv.paris_customer_name or inv.customer_name
    text = (f"PARIS - invoice {inv.name} ({inv.posting_date}) for {who}: total {flt(inv.rounded_total or inv.grand_total):g} {inv.currency}"
            + (f", still due {flt(inv.outstanding_amount):g}" if flt(inv.outstanding_amount) > TOL else "") + ". Thank you.")
    doc = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "sales_invoice": inv.name, "status": "Pending",
                          "phone": inv.paris_customer_phone, "customer_name": who, "message": text})
    doc.flags.ignore_permissions = True
    doc.insert()
    return {"message": doc.name, "status": "Pending", "created": True}


@frappe.whitelist(methods=["POST"])
def queue_whatsapp_invoice(invoice: str):
    """STUB: records a pending message only. No external service is called (a paid provider needs the owner's approval)."""
    if not invoice or not frappe.db.exists(SI, invoice):
        fail("BAD_PAYLOAD", f"invoice {invoice} does not exist")
    frappe.has_permission(SI, "read", invoice, throw=True)
    return _queue_whatsapp(invoice)
