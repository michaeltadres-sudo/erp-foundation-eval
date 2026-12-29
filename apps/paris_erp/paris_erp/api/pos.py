"""PARIS cashier screen API (contract: docs/PARIS_POS_API.md). Every refusal raises PARISPOSError with a message that
starts with "[CODE]". All checks run before anything is committed; the request transaction makes each call atomic, and
sync_offline isolates each entry with a savepoint. Sales are ERPNext Sales Invoices (is_pos, is_created_using_pos).

Every entry point checks the POS Profile (the caller must be one of its cashiers) BEFORE it reads anything by uuid or
code (review finding 11). ignore_permissions is used only for documents the cashier role must not write itself:
the generated Journal Entries (cash moves, gift cards), the gift card and its ledger, PARIS Cash Move, PARIS Sync Issue,
PARIS WhatsApp Message and the loyalty adjustments of a return. Sales Invoices and Customers are written with the
cashier's own permissions (review finding 8)."""
import json
import math
import re

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, get_datetime, now_datetime, today

from paris_erp import branch as B
from paris_erp import pos_logic as L
from paris_erp import promotions as PROMO
from paris_erp import reason as RQ
from paris_erp.audit_log import log
from paris_erp.drawer import lock_open_shift, shift_cash_out, shift_cash_out_limit
from paris_erp.gift_card import GIFT_CARD_MODE, add_entry, lock_card
from paris_erp.pos_guard import cashier_api

APPROVER_ROLE = "PARIS Branch Manager"
APPROVAL = "PARIS Return Approval"
# Owner decision D-025 #7 (default; PARIS Settings, System Manager only). The shift cash-out limit is in drawer.py.
DEFAULT_GIFT_CARD_MAX = 5000.0
# Owner decision D-025 #6: who may see the expected drawer amount (blind count for everyone else).
EXPECTED_READERS = ("Accounts User", "Accounts Manager", "System Manager")

SI = "Sales Invoice"
UUID_FIELD = "paris_client_uuid"
STORE_CREDIT_PREFIX = "SC-"      # EXCH-1: a customer's store-credit card (paris_erp.exchange)
TOL = 0.01
# Largest amount or quantity the API accepts: a Currency/Float column (decimal 21,9) cannot hold 1e12 (audit finding AUD-3).
MAX_NUMBER = 1e11


class PARISPOSError(frappe.ValidationError):
    http_status_code = 417


def fail(code, message):
    frappe.throw(f"[{code}] {message}", PARISPOSError, title=_("PARIS cashier"))


def _json(value, what="payload", kind=None):
    if isinstance(value, (dict, list)):
        data = value
    else:
        try:
            data = json.loads(value or "")
        except ValueError:
            fail("BAD_PAYLOAD", f"{what} is not valid JSON")
    if kind is not None and not isinstance(data, kind):     # audit AUD-3: a list/number/null payload was a 500
        fail("BAD_PAYLOAD", f"{what} must be a JSON {'object' if kind is dict else 'list'}")
    return data


def _num(value, what):
    """flt(value), refused when it is NaN, infinite or too large to store (audit AUD-3: a NaN discount passed every
    comparison of the discount cap, and NaN/Infinity amounts reached the database as a 500)."""
    if isinstance(value, (bool, list, dict)):
        fail("BAD_PAYLOAD", f"{what} is not a valid number")
    v = flt(value)
    if math.isnan(v) or math.isinf(v) or abs(v) >= MAX_NUMBER:
        fail("BAD_PAYLOAD", f"{what} is not a valid number")
    return v


def _rows(value, what):
    """A list of JSON objects (items, payments, return lines)."""
    value = value or []
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        fail("BAD_PAYLOAD", f"{what} must be a list of objects")
    return value


# ---------------------------------------------------------------- access, settings, shift
def _profile(pos_profile):
    if not pos_profile or not isinstance(pos_profile, str) or not frappe.db.exists("POS Profile", pos_profile):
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


def _open_shift(profile, required=True, closing=False):
    """closing=True (close_shift only, D-145 (1)): the caller's own shift opened on an EARLIER day is accepted, so a shift left open at night is
    closed the next morning from the cashier screen (the closing logs shift_closed_late); every other call still needs today's shift."""
    from paris_erp import shift_guard      # review 9 R9-1: open = submitted and no submitted closing (status is not trusted)

    rows = shift_guard.open_shifts(pos_profile=profile.name)
    if not rows:
        if required:
            fail("NO_OPEN_SHIFT", f"no open POS shift for {profile.name}")
        return None
    shift = rows[0]
    if required:
        if len(rows) > 1:
            fail("NO_OPEN_SHIFT", f"{profile.name} has more than one open shift; close the extra ones")
        opened_on = get_datetime(shift.period_start_date).date()
        if opened_on != get_datetime(today()).date() and not (closing and opened_on < get_datetime(today()).date()):
            fail("NO_OPEN_SHIFT", f"shift {shift.name} was opened on another day; close it and open a new one")
        if shift.user != frappe.session.user:
            fail("NO_OPEN_SHIFT", f"shift {shift.name} belongs to {shift.user}; open your own shift")
        if _owner_drawer(profile):
            from paris_erp.owner_till import owner_himself

            if not owner_himself():          # D-148 review: an impersonation or a token in the owner's name does not sell in his drawer
                fail("OWNER_ONLY", f"{profile.name} is the owner's own drawer; only the owner signed in as himself uses it")
        if lock_open_shift(shift.name) != "Open":      # serialised with a closing of the same shift (finding 13)
            fail("NO_OPEN_SHIFT", f"shift {shift.name} has just been closed")
    return shift


def _is_manager(user=None):
    user = user or frappe.session.user
    roles = frappe.get_roles(user)
    return user == "Administrator" or APPROVER_ROLE in roles or "System Manager" in roles


def _require_manager():
    if not _is_manager():
        fail("PERMISSION", f"this needs the {APPROVER_ROLE} role")


OWNER_ROLE = "PARIS Owner"


def _is_owner(user=None):
    """The owner: System Manager or PARIS Owner (owner decision D-026 #3), and Administrator."""
    user = user or frappe.session.user
    roles = frappe.get_roles(user)
    return user == "Administrator" or "System Manager" in roles or OWNER_ROLE in roles


MANAGER_OR_OWNER = (APPROVER_ROLE, "System Manager", OWNER_ROLE)


def _branch_approver(branch, what, allow_authority=True):
    """Owner decision D-025 #3: a manager approves only for a branch whose POS Profile lists him. Another branch needs
    an enabled PARIS Branch Authority (returned, so the caller logs its use). The owner (System Manager) is chain-wide."""
    if _is_owner() or B.manages_branch(branch):
        return None
    auth = B.authority_for(branch) if allow_authority else None
    if auth:
        return auth
    fail("PERMISSION", f"{what}: {frappe.session.user} is not a branch manager of {branch}")


def _settings_number(field, default):
    v = flt(frappe.db.get_single_value("PARIS Settings", field))
    return v if v > 0 else default


def _shift_cash_out_limit(profile):
    """Owner decision D-025 #5: POS Profile.paris_cash_out_shift_cap, else PARIS Settings (0 or empty = not set)."""
    return shift_cash_out_limit(profile.name)


def _gift_card_max():
    return _settings_number("gift_card_max_balance", DEFAULT_GIFT_CARD_MAX)


def _discount_cap(profile):
    """Owner decision 28 Nov: a PARIS Branch Manager gets the manager cap. Sales Manager does NOT count as a manager here:
    ERPNext 16 lets only Sales Manager open and close a POS shift, so every cashier holds that role."""
    cashier = flt(profile.get("paris_max_discount_percent"))
    manager = profile.get("paris_max_discount_percent_manager")
    if _is_manager() and manager not in (None, ""):
        return max(cashier, flt(manager))
    return cashier


def _cash_move_cap(profile):
    cap = profile.get("paris_cash_move_cap")
    return 500.0 if cap in (None, "") else flt(cap)


def _mode_types(profile):
    names = [p.mode_of_payment for p in profile.payments]
    types = dict(frappe.get_all("Mode of Payment", filters={"name": ["in", names]}, fields=["name", "type"], as_list=True)) if names else {}
    return {n: types.get(n) for n in names}


def _mode_labels(profile):
    """Our own Arabic name of each way (Mode of Payment.paris_label_ar, review of the invoice item 1), for the screen only: the money rules
    read the mode name and its type (_mode_types), never this. A site before the fixture has no field: no label, the screen guesses."""
    names = [p.mode_of_payment for p in profile.payments]
    if not names or not frappe.get_meta("Mode of Payment").has_field("paris_label_ar"):
        return {}
    return {n: cstr(v).strip() for n, v in frappe.get_all("Mode of Payment", filters={"name": ["in", names]}, fields=["name", "paris_label_ar"],
                                                        as_list=True) if cstr(v).strip()}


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
    prices, promo, _touched = PROMO.apply(profile, prices)          # D-146: the till's price IS the promotion price on its days (no floor sent)
    stock = _stock(profile, [i.name for i in items])
    from paris_erp import stocktake

    blind = stocktake.blind_warehouse(frappe.session.user, profile.warehouse)        # F4: a named counter of an open count sees no stock there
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
             "regular_price": promo[i.name]["regular_price"] if i.name in promo else None, "promotion": promo[i.name]["promotion"] if i.name in promo else None,
             "stock": None if blind else stock.get(i.name, 0.0), "image": i.image or t_images.get(i.variant_of) or None}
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
    labels = _mode_labels(profile)
    filters = _profile_item_filters(profile)
    if since:
        # A price change does not touch the Item, so changed Item Prices of the profile's list count too (finding 14).
        changed = set(frappe.get_all("Item", filters=dict(filters, modified=[">", since]), pluck="name"))
        repriced = frappe.get_all("Item Price", filters={"price_list": profile.selling_price_list, "modified": [">", since]}, pluck="item_code")
        if repriced:
            changed.update(frappe.get_all("Item", filters=dict(filters, name=["in", repriced]), pluck="name"))
        promoted = PROMO.changed_codes(profile, since)        # D-146: a promotion changed, started or ended since the last read
        if promoted is None:
            changed.update(frappe.get_all("Item", filters=filters, pluck="name"))
        elif promoted:
            changed.update(frappe.get_all("Item", filters=dict(filters, name=["in", list(promoted)]), pluck="name"))
        codes = list(changed)
    else:
        codes = frappe.get_all("Item", filters=filters, pluck="name")
    rows = _item_rows(profile, codes)
    shift = _open_shift(profile, required=False)
    from paris_erp import sales_team

    people = sales_team.pos_people(profile)        # F5 (D-091): the salesperson of each line is picked from this branch's
    from paris_erp import discounts as DS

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
                    "max_discount_percent_for_me": _discount_cap(profile),
                    "discounts": DS.bootstrap_info(profile),       # F37: my caps (% and amounts), the owner's reasons list; never the floor's value
                    "cash_move_cap": _cash_move_cap(profile), "is_manager": cint(_is_manager()),
                    "cash_out_shift_limit": _shift_cash_out_limit(profile), "gift_card_max": _gift_card_max(),
                    "allow_credit": cint(profile.allow_partial_payment), "default_customer": profile.customer,
                    "loyalty_enabled": cint(bool(frappe.db.exists("Loyalty Program", {"company": profile.company}))),
                    "salesperson_required": cint(bool(people)) if not _owner_drawer(profile) else 0,      # D-148: none needed in the owner's own drawer
                    "exchange": _exchange_info()},
        "open_shift": {"name": shift.name, "period_start_date": str(shift.period_start_date), "user": shift.user} if shift else None,
        "payment_modes": [{"mode_of_payment": p.mode_of_payment, "type": types.get(p.mode_of_payment), "default": cint(p.default),
                           "label_ar": labels.get(p.mode_of_payment) or None}
                          for p in profile.payments],
        "items": rows, "templates": _templates(rows), "sales_people": people,
        "legal": _legal(profile),
        "receipt": _receipt(),
        "customers": [{"customer": c.name, "customer_name": c.customer_name, "mobile": c.paris_mobile,
                       "loyalty_program": c.loyalty_program, "loyalty_points": cint(points.get(c.name) or 0),
                       "outstanding": flt(outstanding.get(c.name), 2), "credit_limit": flt(limits.get(c.name), 2),
                       "balance_as_of": as_of} for c in customers],
    }


def _legal(profile):
    """The legal line at the foot of every customer copy (owner decision 24 Dec 2026, Consumer Protection Law 181/2018 arts. 5 and 10), from
    settings only: the tax registration number (Company.tax_id) and the commercial register (Company.paris_commercial_register) of the
    company, the shop's address and phone of the branch (its Warehouse: address_line_1/2, city, phone_no or mobile_no). Cached with the rest
    of the bootstrap, so offline copies have it too. An empty setting is empty here and prints nothing."""
    def pick(doctype, name, fields):
        meta = frappe.get_meta(doctype)
        have = [f for f in fields if meta.has_field(f)]
        row = frappe.db.get_value(doctype, name, have, as_dict=True) if (name and have) else None
        return {f: cstr((row or {}).get(f)).strip() for f in fields}

    comp = pick("Company", profile.company, ["tax_id", "paris_commercial_register"])
    wh = pick("Warehouse", profile.warehouse, ["address_line_1", "address_line_2", "city", "phone_no", "mobile_no"])
    return {"company": cstr(profile.company), "tax_number": comp["tax_id"], "commercial_register": comp["paris_commercial_register"],
            "address": "، ".join(x for x in (wh["address_line_1"], wh["address_line_2"], wh["city"]) if x),
            "phone": wh["phone_no"] or wh["mobile_no"]}


def _receipt():
    """D-145 item 5: the owner's settings for the customer's copy. The policy text as he typed it (cut at 600 characters, printed escaped);
    the logo only when it is a public file of this site (/files/..., no '..'), never a private file or another address; the paper 80 or 58 mm."""
    def get(f):
        try:
            return cstr(frappe.db.get_single_value("PARIS Settings", f) or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    logo = get("receipt_logo")
    if not (logo.startswith("/files/") and ".." not in logo and re.match(r"^/files/[A-Za-z0-9_ .()\-\u0600-\u06ff]+$", logo)):
        logo = ""
    return {"policy": get("receipt_policy")[:600], "logo": logo, "width": 58 if get("receipt_width") == "58" else 80}


def _address(data):
    """The customer's address for the copy (optional, typed at the till; our own field, no ERPNext Address is made)."""
    return cstr((data or {}).get("customer_address")).strip()[:300] or None


def _exchange_info():
    """EXCH-1: what the cashier screen needs to know offline (the window and the offline limit per shift; no money figure)."""
    from paris_erp import exchange

    st = exchange.settings()
    return {"window_days": st["window_days"], "offline_limit": st["offline_limit"], "settles": ["store_credit", "cash"]}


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
def gift_card_balance(pos_profile: str, card_code: str):
    profile = _profile(pos_profile)
    card = frappe.db.get_value("PARIS Gift Card", cstr(card_code).strip(), ["card_code", "balance", "status", "company"], as_dict=True)
    if not card or card.company != profile.company:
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
def customer_balance(customer: str, pos_profile: str):
    """Live outstanding balance and credit limit of a customer (online)."""
    from erpnext.selling.doctype.customer.customer import get_credit_limit, get_customer_outstanding

    company = _profile(pos_profile).company
    if not customer or not frappe.db.exists("Customer", customer):
        fail("BAD_PAYLOAD", f"customer {customer} does not exist")
    limit = flt(get_credit_limit(customer, company))
    outstanding = flt(get_customer_outstanding(customer, company))
    return {"customer": customer, "company": company, "outstanding": flt(outstanding, 2), "credit_limit": flt(limit, 2),
            "available_credit": flt(max(0.0, limit - outstanding), 2) if limit > 0 else 0.0, "balance_as_of": str(now_datetime())}


# ---------------------------------------------------------------- customers
def _resolve_customer(profile, data, phone, name, create=True):
    """Returns the Customer id. An explicit id wins; else a phone finds or (with a name) creates the customer;
    else the profile's walk-in customer. A new customer has NO credit limit (owner decision 28 Nov / finding 7):
    credit starts only after a manager sets a limit."""
    if data.get("customer"):
        if not frappe.db.exists("Customer", data["customer"]):
            fail("BAD_PAYLOAD", f"customer {data['customer']} does not exist")
        return data["customer"]
    if phone:
        found = frappe.db.get_value("Customer", {"paris_mobile": phone}, "name")
        if found:
            return found
        if name and create:
            base = frappe.db.get_value("Customer", profile.customer, ["customer_group", "territory"], as_dict=True) or {}
            doc = frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual",
                                  "customer_group": base.get("customer_group") or frappe.db.get_value("Customer Group", {"is_group": 0}),
                                  "territory": base.get("territory") or frappe.db.get_value("Territory", {"is_group": 0}),
                                  "paris_mobile": phone, "mobile_no": phone})
            doc.insert()                       # with the cashier's own Customer permission (Sales User)
            return doc.name
    return profile.customer


def _has_name_and_phone(profile, customer, name, phone):
    """Owner decision 28 Nov: loyalty points are earned only by a customer with a name and a valid mobile."""
    if customer == profile.customer:
        return False
    c = frappe.db.get_value("Customer", customer, ["customer_name", "paris_mobile"], as_dict=True) or {}
    return bool(name or c.get("customer_name")) and (L.valid_phone(phone) or L.valid_phone(c.get("paris_mobile")))


# ---------------------------------------------------------------- the sale
def _existing(uuid, profile=None):
    """The invoice already saved with this uuid, only if it belongs to the caller's profile (finding 11)."""
    if not uuid:
        return None
    row = frappe.db.get_value(SI, {UUID_FIELD: uuid}, ["name", "docstatus", "pos_profile"], as_dict=True)
    if row and profile and row.pos_profile != profile.name:
        fail("BAD_PAYLOAD", "this client_uuid belongs to another POS Profile")
    return row


def _response(name, status):
    inv = frappe.db.get_value(SI, name, ["name", "docstatus", "customer", "paris_customer_name", "paris_customer_phone", "grand_total",
                                         "rounded_total", "paid_amount", "change_amount", "outstanding_amount", "loyalty_points",
                                         "is_return", "return_against", "rounding_adjustment", "paris_customer_address"], as_dict=True)
    gc = frappe.db.get_value("PARIS Gift Card Entry", {"sales_invoice": name, "entry_type": "Redeem"}, ["gift_card", "balance_after"], as_dict=True)
    wa = frappe.db.get_value("PARIS WhatsApp Message", {"sales_invoice": name}, "name")
    return {"status": status, "invoice": inv.name, "docstatus": inv.docstatus, "customer": inv.customer,
            "customer_name": inv.paris_customer_name, "customer_phone": inv.paris_customer_phone,
            "grand_total": flt(inv.rounded_total or inv.grand_total), "paid_amount": flt(inv.paid_amount),
            "change_amount": flt(inv.change_amount), "outstanding_amount": flt(inv.outstanding_amount),
            "loyalty_points_redeemed": cint(inv.loyalty_points), "gift_card_balance": flt(gc.balance_after) if gc else None,
            "whatsapp_message": wa,
            # the «fast» invoice's customer copy is printed from the SAVED invoice (design 24 Dec 2026): each row's list price, its own discount per
            # piece, its share of the invoice discount and its salesperson; every way paid; the total before the whole-pound rounding
            "net_grand_total": flt(inv.grand_total), "rounding_adjustment": flt(inv.rounding_adjustment), "customer_address": inv.paris_customer_address,
            "items": [{"item_code": i.item_code, "qty": flt(i.qty), "price_list_rate": flt(i.price_list_rate), "rate": flt(i.rate), "amount": flt(i.amount),
                       "line_discount": flt(i.paris_line_discount), "invoice_share": flt(i.paris_invoice_discount_share), "sales_person": i.paris_sales_person}
                      for i in frappe.get_all("Sales Invoice Item", filters={"parent": inv.name, "parenttype": SI},
                                              fields=["item_code", "qty", "price_list_rate", "rate", "amount", "paris_line_discount",
                                                      "paris_invoice_discount_share", "paris_sales_person"], order_by="idx asc")],
            "payments": [{"mode_of_payment": p.mode_of_payment, "amount": flt(p.amount)}
                         for p in frappe.get_all("Sales Invoice Payment", filters={"parent": inv.name, "parenttype": SI},
                                                 fields=["mode_of_payment", "amount"], order_by="idx asc") if flt(p.amount)]}


def _locked_points(customer, program, company):
    """Live points with the customer row locked and a locking read of the ledger, so two redemptions at the same time
    are serialised and the second one sees the first (finding 9)."""
    frappe.db.sql("select name from `tabCustomer` where name=%s for update", (customer,))
    rows = frappe.db.sql("""select loyalty_points from `tabLoyalty Point Entry` where customer=%s and loyalty_program=%s
                            and company=%s and expiry_date >= %s for update""", (customer, program, company, today()))
    return cint(sum(flt(r[0]) for r in rows))


def _price_at(profile, codes, when):
    """Server price of each item at the offline time (pricing.price_at: current Item Price unless a PARIS Price Change
    logged after that time says what it was). None for an item whose price cannot be known."""
    from paris_erp.pricing import price_at

    return price_at(profile.selling_price_list, codes, when)


def _build_and_submit(data, profile, offline=False, credit_notes=None, exchange=None):
    """The whole sale, rules in the contract's order; raises PARISPOSError on any refusal. Returns the invoice name.
    offline=True is the sync path: redemptions refused, the time and shift checked, prices at the offline time, an
    over-limit credit posted and noted in credit_notes (owner decision).
    exchange (EXCH-1, internal only, never from a payload): {"card": the customer's store-credit card, "cap": the returned value}; the new
    sale of an exchange takes min(total, cap) as a Gift Card payment from that card, online and offline (the exchange's own value, not a
    redemption of a balance); paris_erp.exchange writes the card's ledger and checks everything else. A gift_card in the payload is ignored."""
    credit_notes = credit_notes if credit_notes is not None else []
    # Only sync_offline (which logs the credit_limit_exceeded Sync Issue) may post an over-limit credit sale. An online
    # submit_invoice that merely says "offline": 1 keeps the online credit check (audit finding AUD-2).
    from_sync = bool(offline)
    uuid = cstr(data.get("client_uuid")).strip()
    if not uuid or len(uuid) > 64:
        fail("BAD_PAYLOAD", "client_uuid is required (at most 64 characters)")
    _check_invoice_type()
    redeem_points = cint(data.get("redeem_loyalty_points"))
    gift = data.get("gift_card") or None if exchange is None else None
    if gift is not None and not isinstance(gift, dict):
        fail("BAD_PAYLOAD", "gift_card must be an object")
    offline = offline or cint(data.get("offline"))
    if offline and redeem_points:
        fail("LOYALTY_OFFLINE", "loyalty points can only be redeemed online, with the live balance")
    if offline and gift:
        fail("GIFT_CARD_OFFLINE", "a gift card can only be redeemed online, with the live balance")
    when = cstr(data.get("offline_created_at")).strip() if offline else None
    if offline:
        shift = _open_shift(profile, required=False)
        problem = L.offline_time_problem(when, str(now_datetime())[:19], str(shift.period_start_date)[:19] if shift else None)
        if problem in ("missing", "future"):
            fail("OFFLINE_TIME", f"offline_created_at {when!r} is {problem}")
        if not shift:
            fail("NO_OPEN_SHIFT", f"no open shift on {profile.name} to post the offline sale of {when}")
        if problem == "other_day":
            fail("OTHER_DAY", f"sold offline on {when[:10]}, not in today's shift")
        if problem == "before_shift":
            fail("BEFORE_SHIFT", f"sold offline at {when}, before shift {shift.name} opened")
        if shift.user != frappe.session.user:
            fail("OTHER_USER", f"the open shift {shift.name} belongs to {shift.user}")
        shift = _open_shift(profile)            # same checks plus the lock
    else:
        shift = _open_shift(profile)
    types = _mode_types(profile)

    phone = L.normalize_phone(data.get("customer_phone"))
    name = cstr(data.get("customer_name")).strip()
    if phone and not L.valid_phone(phone):
        fail("BAD_PHONE", f"{data.get('customer_phone')!r} is not an Egyptian mobile number (01 then 0/1/2/5, 11 digits)")

    lines = _rows(data.get("items"), "items")
    if not lines:
        fail("BAD_PAYLOAD", "the invoice has no items")
    codes = [cstr(x.get("item_code")) for x in lines]
    known = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", codes]}, fields=["name", "disabled", "has_variants", "is_stock_item"])}
    for c in codes:
        if c not in known or cint(known[c].disabled) or cint(known[c].has_variants):
            fail("UNKNOWN_ITEM", f"{c} is not a sellable item")
    # Prices always come from the server (finding 2): now online, at the offline time on sync. A client price is ignored.
    prices = _price_at(profile, codes, when) if offline else _prices(profile, codes)
    # D-146: the promotion of the day the sale was made (today online, the offline day on sync) is the price; owner-approved, so it is not
    # measured against any cap (the cashier discounts are, on top of it); an item under its floor keeps its regular price (paris_erp.promotions)
    prices, promo_of, touched = PROMO.apply(profile, prices, get_datetime(when).date() if offline else None, as_of=when if offline else None)
    client_price_differs = False
    rows, plan_in, need = [], [], {}
    for i, x in enumerate(lines, start=1):
        qty, disc = _num(x.get("qty"), f"line {i} qty"), _num(x.get("discount_percentage"), f"line {i} discount")
        amt = _num(x.get("discount_amount"), f"line {i} discount amount")       # F37: a fixed amount per piece
        if qty <= 0 or disc < 0 or disc > 100 or amt < 0:
            fail("BAD_PAYLOAD", f"line {i}: qty must be > 0 and discount between 0 and 100")
        price = prices.get(x["item_code"])
        if price is None:
            fail("PRICE_UNKNOWN" if offline else "NO_PRICE", f"{x['item_code']} has no known price in {profile.selling_price_list}"
                 + (f" at {when}" if offline else ""))
        if x.get("price") not in (None, "") and abs(flt(x.get("price")) - price) > TOL:
            client_price_differs = True
            if not offline and x["item_code"] in touched:
                # D-146: the screen read its prices before a promotion on this item started or ended: it reads them again, the customer is
                # never charged a price the screen did not show
                fail("PROMO_PRICE_CHANGED", f"{x['item_code']}: the offer price changed ({flt(x.get('price')):g} on the screen, {price:g} now); "
                     "read the prices again")
        need[x["item_code"]] = need.get(x["item_code"], 0.0) + qty
        plan_in.append({"item_code": x["item_code"], "price": price, "qty": qty, "pct": disc, "amt": amt})
        rows.append({"item_code": x["item_code"], "qty": qty, "price_list_rate": price, "discount_percentage": disc,
                     "warehouse": profile.warehouse, "paris_line_note": cstr(x.get("note")).strip() or None,
                     "paris_promotion": (promo_of.get(x["item_code"]) or {}).get("promotion"),
                     "paris_regular_price": (promo_of.get(x["item_code"]) or {}).get("regular_price")})
    inv_disc = _num(data.get("discount_percentage"), "invoice discount")
    if inv_disc < 0 or inv_disc > 100:
        fail("BAD_PAYLOAD", "invoice discount must be between 0 and 100")
    inv_amt = _num(data.get("discount_amount"), "invoice discount amount")
    # F37 (D-091): line / invoice discounts as % or amount, the caps per role (% and amount), the floor, an approval above them
    # (paris_erp.discounts). The invoice discount is folded into each line's net price (discount_logic.plan).
    from paris_erp import discount_logic as DL
    from paris_erp import discounts as DS

    # F28 (D-085) + X28: a campaign discount code is the invoice discount the owner approved for the customers his campaign reached (limits,
    # dates and the price floor checked on the server; never added to another invoice discount, typed as a percentage OR an amount; never
    # offline). It is checked BEFORE the plan and its percent goes INTO the plan, so it reaches the invoice. D-122 (owner, 16 Dec 2026): the
    # campaign's percent is owner-approved, so it is NOT measured against the cashier's (or anybody's) cap; the price floor is still checked on
    # the whole sale, and every OTHER discount on the sale (the line discounts) keeps every F37 cap and approval (DS.evaluate campaign_pct).
    camp, customer, plan_data = None, None, data
    if cstr(data.get("campaign_code")).strip():
        from paris_erp import campaigns as CAMP

        customer = _resolve_customer(profile, data, phone, name)
        try:
            after_lines = DL.plan(plan_in)              # the net price per piece after the line discounts only (the code's floor check)
        except DL.DiscountError as e:
            fail(e.code, e.message)
        camp = CAMP.check_code_for_sale(data.get("campaign_code"), customer, profile,
                                        [{"item_code": pl["item_code"], "rate": pl["rate"]} for pl in after_lines["lines"]],
                                        inv_disc + abs(inv_amt), offline=offline)
        inv_disc = camp["percent"]
        plan_data = dict(data, discount_percentage=inv_disc, discount_amount=0)

    try:
        ev = DS.evaluate(profile, plan_data, plan_in, offline=offline, campaign_pct=camp["percent"] if camp else 0)
    except DL.DiscountError as e:
        fail(e.code, e.message)
    plan = ev["plan"]
    for r, pl in zip(rows, plan["lines"]):
        r["rate"] = pl["rate"]
        if pl["unit_inv"] or pl["amt"]:
            r["discount_percentage"] = min(99.99, round((pl["price"] - pl["rate"]) * 100.0 / pl["price"], 4)) if pl["price"] and pl["rate"] > 0 else (
                100.0 if pl["price"] else 0.0)
        r["paris_line_discount"], r["paris_invoice_discount_share"] = pl["unit_line"], pl["unit_inv"]
    list_total, net_after = plan["gross"], plan["net"]
    approval = ev["approval"]
    # D-029 #1: any discount above the CASHIER cap (only a manager's cap allows it) needs a clear reason, judged like
    # every exception reason; the cashier's own cap above stays absolute (no reason lifts it without an approval, F37).
    cashier_cap = flt(profile.get("paris_max_discount_percent"))
    above_cashier = ev["cashier_errors"]
    discount_reason = cstr(data.get("discount_reason")).strip()
    if above_cashier and not approval:
        if len(discount_reason) < 10:
            fail("DISCOUNT_REASON_REQUIRED", f"a discount above the cashier cap ({cashier_cap:g}%) needs a clear reason (at least 10 characters): "
                 + "; ".join(above_cashier))
        bad = RQ.verdict(discount_reason, 10)
        if bad:
            fail(bad[0], f"discount above the cashier cap: {bad[1]}")

    # F5 (D-091): the salesperson of each line (the invoice's preselected; any line may name another of this branch); online every line of a
    # branch that has salespeople needs one; a sale posted by sync_offline is never refused for a missing one (logged after posting)
    from paris_erp import sales_team

    try:
        people, people_missing = sales_team.line_people(profile, data, lines, from_sync)     # sync_offline only (as AUD-2)
    except ValueError as e:
        fail(*e.args)
    for r, sp in zip(rows, people):
        r[sales_team.FIELD] = sp

    stock = _stock(profile, [c for c in need if cint(known[c].is_stock_item)])
    from paris_erp import stocktake

    blind = stocktake.blind_warehouse(frappe.session.user, profile.warehouse)        # F4: the refusal names no stock to a counter of an open count
    short = [(f"{c}: {q:g} wanted, not enough on hand" if blind else f"{c}: {q:g} wanted, {stock.get(c, 0.0):g} on hand") for c, q in need.items()
             if cint(known[c].is_stock_item) and q > stock.get(c, 0.0) + 1e-9]
    if short:
        fail("INSUFFICIENT_STOCK", "; ".join(short))

    if customer is None:                                # a sale with a campaign code resolved its customer before the plan (X28)
        customer = _resolve_customer(profile, data, phone, name)

    payments = []
    for p in _rows(data.get("payments"), "payments"):
        mode = p.get("mode_of_payment")
        if not isinstance(mode, str) or mode not in types or mode == GIFT_CARD_MODE:
            fail("BAD_PAYLOAD", f"mode of payment {mode!r} is not allowed here")
        payments.append({"mode_of_payment": mode, "type": types[mode], "amount": _num(p.get("amount"), f"{mode} amount")})

    cust_lp = frappe.db.get_value("Customer", customer, "loyalty_program")
    if cust_lp and frappe.db.get_value("Loyalty Program", cust_lp, "company") != profile.company:
        cust_lp = None
    loyalty = None
    if redeem_points:
        if not cust_lp:
            fail("LOYALTY_BALANCE", f"customer {customer} has no loyalty program")
        loyalty = _loyalty(customer, profile.company)
        live = _locked_points(customer, cust_lp, profile.company)
        if redeem_points < 0 or redeem_points > live:
            fail("LOYALTY_BALANCE", f"{redeem_points} points asked, {live} available")

    gift_amount, card = 0.0, None
    if gift:
        if GIFT_CARD_MODE not in types:
            fail("BAD_PAYLOAD", f"POS Profile {profile.name} has no {GIFT_CARD_MODE} mode of payment")
        card = lock_card(cstr(gift.get("card_code")).strip())
        gift_amount = _num(gift.get("amount"), "gift card amount")
        if not card or card.status != "Active" or card.company != profile.company:
            fail("GIFT_CARD_UNKNOWN", f"gift card {gift.get('card_code')} is unknown or disabled")
        if cstr(card.name).startswith(STORE_CREDIT_PREFIX) and frappe.db.get_value("PARIS Gift Card", card.name, "customer") != customer:
            # EXCH-1 (D-131): store credit belongs to the customer's phone number; it pays only that customer's sales
            fail("STORE_CREDIT_OTHER_CUSTOMER", f"{card.card_code} is the store credit of another customer")
        if gift_amount <= 0:
            fail("BAD_PAYLOAD", "gift card amount must be more than 0")
        if gift_amount > flt(card.balance) + 1e-9:
            fail("GIFT_CARD_BALANCE", f"gift card {card.card_code} has {flt(card.balance):g} left, {gift_amount:g} asked")
        payments.append({"mode_of_payment": GIFT_CARD_MODE, "type": types[GIFT_CARD_MODE], "amount": gift_amount})

    doc = frappe.get_doc({
        "doctype": SI, "company": profile.company, "customer": customer, "is_pos": 1, "is_created_using_pos": 1, "pos_profile": profile.name,
        "update_stock": 1, "posting_date": today(), "set_warehouse": profile.warehouse, "selling_price_list": profile.selling_price_list,
        "currency": profile.currency, "ignore_pricing_rule": 1, "taxes": [], "items": rows,
        "paris_discount_reason_code": (approval or {}).get("reason_code") or (data.get("discount_reason_code") if DS._reason_ok(data.get("discount_reason_code")) else None),
        "paris_discount_approval": (approval or {}).get("doc"), "paris_discount_approved_by": (approval or {}).get("by"),
        "account_for_change_amount": profile.account_for_change_amount or _payment_account(_cash_mode(profile, types), profile.company),
        "payments": [{"mode_of_payment": p["mode_of_payment"], "amount": p["amount"], "account": _payment_account(p["mode_of_payment"], profile.company)}
                     for p in payments],
        UUID_FIELD: uuid, "paris_customer_name": name or None, "paris_customer_phone": phone or None,
        "paris_customer_address": _address(data),
        "paris_invoice_note": cstr(data.get("note")).strip() or None,
        "paris_offline_created_at": when if offline else None,
    })
    if cust_lp:
        doc.loyalty_program = cust_lp
        if not _has_name_and_phone(profile, customer, name, phone):
            doc.dont_create_loyalty_points = 1      # owner decision: no name + phone, no points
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
    if exchange:
        # EXCH-1: the exchange's value pays the new sale first (its total is known only now, at the server's prices and discounts)
        take = L.money(min(flt(doc.rounded_total or doc.grand_total), flt(exchange["cap"])))
        if take > TOL:
            if GIFT_CARD_MODE not in types:
                fail("EXCHANGE_SETUP", f"POS Profile {profile.name} has no {GIFT_CARD_MODE} payment method")
            doc.append("payments", {"mode_of_payment": GIFT_CARD_MODE, "amount": take, "account": _payment_account(GIFT_CARD_MODE, profile.company)})
            payments.append({"mode_of_payment": GIFT_CARD_MODE, "type": types[GIFT_CARD_MODE], "amount": take})
            doc.flags.paris_gift_card_checked = True
            doc.save()

    total = flt(doc.rounded_total or doc.grand_total)
    s = L.settle(total, payments, extra_paid=flt(doc.loyalty_amount))
    if offline and client_price_differs and (s["code"] or s["unpaid"] > TOL):
        fail("PRICE_MISMATCH", f"the sale was paid {s['paid']:g} for a total of {total:g} at the server's price; the screen used other prices")
    if s["code"]:
        fail(s["code"], f"payments {s['paid']:g} do not fit the total {total:g} (change is given in cash only)")
    if s["unpaid"] > TOL:
        c_name = name or (frappe.db.get_value("Customer", customer, "customer_name") if customer != profile.customer else "")
        c_phone = phone or (frappe.db.get_value("Customer", customer, "paris_mobile") if customer != profile.customer else "")
        if not cint(profile.allow_partial_payment):
            fail("CREDIT_NOT_ALLOWED", f"POS Profile {profile.name} does not allow credit sales")
        if customer == profile.customer or not c_name or not c_phone:
            fail("CREDIT_PHONE_REQUIRED", "a credit sale needs the customer's name and mobile number")
        if not L.valid_phone(c_phone):
            fail("BAD_PHONE", f"{c_phone!r} is not an Egyptian mobile number")
        doc.paris_customer_name, doc.paris_customer_phone = c_name, c_phone
        if offline and from_sync:
            doc.flags.paris_offline_sync = True     # F7 (D-082 / D-008): the owner's overdue block never refuses a synced offline sale (it is logged)
            # Owner decision 28 Nov 05:08: an offline credit sale is posted even above the limit (or with no limit), and
            # logged for review. ERPNext's own on_submit credit check would refuse it, so it is skipped for this document
            # only (instance attribute; the class method is untouched for every other invoice).
            over = _credit_excess(customer, profile.company, s["unpaid"])
            if over:
                credit_notes.append(over)
                doc.check_credit_limit = lambda: None
        else:
            _check_credit(customer, profile.company, s["unpaid"])
            _check_overdue(customer)
    doc.flags.paris_gift_card_checked = bool(gift) or bool(exchange)
    doc.submit()
    # D-027 B / D-029 #1: a discount above the cashier cap is an exceptional discount in the owner's daily report:
    # employee (the user), the discount (per line, invoice, amount, effective %), the caps at that time, the approving
    # user (the manager whose role allowed it: the one who made the sale) and the reason.
    if above_cashier:
        over = {r["item_code"]: r["discount_percentage"] for r in rows if flt(r["discount_percentage"]) > cashier_cap + 1e-9}
        amount = L.money(list_total - net_after)
        manager_cap = profile.get("paris_max_discount_percent_manager")
        log("exceptional_discount", SI, doc.name, reason=discount_reason or (approval or {}).get("reason_code"), pos_profile=profile.name,
            details={"cashier_cap": cashier_cap, "applied_cap": _discount_cap(profile), "lines_over_cap": over, "invoice_discount": inv_disc,
                     "invoice_discount_amount": plan["invoice_discount"], "cashier_cap_errors": above_cashier, "approval": (approval or {}).get("doc"),
                     "offline": cint(offline), "approved_by": (approval or {}).get("by") or frappe.session.user,
                     "approver_role": "approval " + approval["method"] if approval else (APPROVER_ROLE if _is_manager() else None),
                     "before": {"list_total": L.money(list_total), "cashier_cap_percent": cashier_cap,
                                "manager_cap_percent": None if manager_cap in (None, "") else flt(manager_cap)},
                     "after": {"net_total": flt(doc.net_total), "grand_total": flt(doc.grand_total), "discounts": over, "invoice_discount": inv_disc,
                               "discount_amount": amount, "effective_percent": round(amount * 100.0 / list_total, 2) if list_total else 0.0}})
    if camp:
        CAMP.record_use(camp, customer, doc, profile, amount=plan["invoice_discount"])     # X28: the discount the code gave (F37 folds it into the lines)
    if people_missing:
        sales_team.on_line_people_missing(doc.name, profile, people_missing)
    DS.record(ev, doc.name, profile)
    if gift:
        add_entry(card.card_code, "Redeem", -gift_amount, sales_invoice=doc.name, pos_profile=profile.name,
                  pos_opening_entry=shift.name, mode_of_payment=GIFT_CARD_MODE)
    if cint(data.get("send_whatsapp")) and doc.paris_customer_phone:
        _queue_whatsapp(doc.name)
    return doc.name


def _credit_excess(customer, company, unpaid):
    """None when within the limit, else the numbers for the review log (a limit of 0 means no credit)."""
    from erpnext.selling.doctype.customer.customer import get_credit_limit, get_customer_outstanding

    limit = flt(get_credit_limit(customer, company))
    outstanding = flt(get_customer_outstanding(customer, company))
    if limit <= 0 or outstanding + unpaid > limit + TOL:
        return {"customer": customer, "credit_limit": limit, "outstanding_before": outstanding, "unpaid": unpaid,
                "over_by": flt(outstanding + unpaid - limit, 2), "reason": "no credit limit" if limit <= 0 else "above the limit"}
    return None


def _check_overdue(customer):
    """F7 (D-082): the owner's optional rule (PARIS Settings, default OFF): no new online credit sale while the customer's overdue amount is above the threshold."""
    from paris_erp import overdue

    why = overdue.block_reason(customer)
    if why:
        fail("OVERDUE_BLOCK", f"customer {customer}: {why}; new credit sales wait until the overdue invoices are paid")


def _check_credit(customer, company, unpaid):
    over = _credit_excess(customer, company, unpaid)
    if over:
        fail("CREDIT_LIMIT", f"customer {customer}: {over['reason']} (limit {over['credit_limit']:g}, would owe "
                             f"{over['outstanding_before'] + unpaid:g}); a manager sets the credit limit")


@frappe.whitelist(methods=["POST"])
def submit_invoice(payload: str):
    data = _json(payload, kind=dict)
    profile = _profile(data.get("pos_profile"))
    found = _existing(cstr(data.get("client_uuid")).strip(), profile)
    if found:
        return _response(found.name, "duplicate" if found.docstatus else "review")
    with cashier_api():        # D-025 #1: the only code path allowed to write a POS sale (paris_erp.pos_guard)
        return _response(_build_and_submit(data, profile), "created")


# ---------------------------------------------------------------- returns
def _returned_qty(row_names, lock=False):
    if not row_names:
        return {}
    rows = frappe.db.sql("""select sii.sales_invoice_item, sii.qty from `tabSales Invoice Item` sii
                            join `tabSales Invoice` si on si.name = sii.parent
                            where si.docstatus = 1 and si.is_return = 1 and sii.sales_invoice_item in %s""" + (" for update" if lock else ""),
                         (tuple(row_names),))
    out = {}
    for row, qty in rows:
        out[row] = out.get(row, 0.0) + abs(flt(qty))
    return out


def _invoice_lines(inv_name):
    """The lines of a sale as the return screen needs them (no customer data)."""
    items = frappe.get_all("Sales Invoice Item", filters={"parent": inv_name, "parenttype": SI},
                           fields=["name", "item_code", "item_name", "qty", "rate"], order_by="idx asc")
    back = _returned_qty([i.name for i in items])
    images = dict(frappe.get_all("Item", filters={"name": ["in", [i.item_code for i in items]]}, fields=["name", "image"], as_list=True)) if items else {}
    return [{"row": i.name, "item_code": i.item_code, "item_name": i.item_name, "qty": flt(i.qty), "returned_qty": back.get(i.name, 0.0),
             "returnable_qty": L.returnable_qty(i.qty, back.get(i.name, 0.0)), "rate": flt(i.rate), "image": images.get(i.item_code)}
            for i in items]


def _approval_row(name, lock=False):
    """The approval's current values. lock=True is a locking read (latest committed values, row locked until the end
    of the transaction): two decisions or two uses of one approval are serialised and the second sees the first."""
    if not name or not isinstance(name, str):
        return None
    rows = frappe.db.sql("""select name, status, company, original_invoice, original_pos_profile, original_branch, receiving_pos_profile,
                            receiving_branch, cross_branch, refund_mode, reason, requested_by, decided_by, return_invoice, `lines`, qty, amount
                            from `tabPARIS Return Approval` where name=%s""" + (" for update" if lock else ""), (name,), as_dict=True)
    return rows[0] if rows else None


@frappe.whitelist(methods=["POST", "GET"])
def find_invoice_for_return(pos_profile: str, invoice: str | None = None, date: str | None = None, phone: str | None = None,
                            approval: str | None = None):
    """Sales of the caller's branch (D-025 #2: another branch's sale is not shown). With an approved PARIS Return
    Approval of this branch, that one original sale is shown with its lines only (no customer data)."""
    profile = _profile(pos_profile)
    branch = B.branch_of_profile(profile.name)
    if approval:
        a = _approval_row(approval)
        if not a or a.receiving_branch != branch or a.status != "Approved":
            fail("APPROVAL_REQUIRED", f"{approval} is not an approved return approval of this branch")
        inv = frappe.db.get_value(SI, a.original_invoice, ["name", "posting_date", "grand_total", "rounded_total"], as_dict=True)
        return {"invoices": [{"invoice": inv.name, "posting_date": str(inv.posting_date), "grand_total": flt(inv.rounded_total or inv.grand_total),
                              "approval": a.name, "cross_branch": cint(a.cross_branch), "refund_mode": a.refund_mode,
                              "lines": _approved_view(a)}]}
    filters = {"docstatus": 1, "is_return": 0, "company": profile.company, "is_pos": 1,
               "pos_profile": ["in", B.profiles_of_branches([branch]) or [profile.name]]}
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
                                                       "paris_customer_address", "grand_total", "rounded_total"], order_by="creation desc", limit=50)
    return {"invoices": [{"invoice": inv.name, "posting_date": str(inv.posting_date), "customer": inv.customer,
                          "customer_name": inv.paris_customer_name, "customer_phone": inv.paris_customer_phone,
                          "customer_address": inv.paris_customer_address,      # for the return copy (review of the invoice item 5)
                          "grand_total": flt(inv.rounded_total or inv.grand_total), "lines": _invoice_lines(inv.name)} for inv in invs]}


# ---------------------------------------------------------------- return approvals (owner decision D-025 #2 and #4)
def _approved_lines(a):
    try:
        return {x["row"]: flt(x["qty"]) for x in json.loads(a.lines or "[]")}
    except (ValueError, KeyError, TypeError):
        return {}


def _approved_view(a):
    """The sale's lines limited to what the approval covers (review 2 #8)."""
    ok = _approved_lines(a)
    out = []
    for ln in _invoice_lines(a.original_invoice):
        if ln["row"] in ok:
            out.append(dict(ln, approved_qty=ok[ln["row"]], returnable_qty=min(ln["returnable_qty"], ok[ln["row"]])))
    return out


def _bind_lines(inv_name, asked):
    """Review 2 #8 / D-027 A: the lines, quantities and amount an approval covers. asked: [{"item_code" or "row", "qty"}]
    (the cashier names the pieces brought back); none = every line still returnable."""
    lines = _invoice_lines(inv_name)
    if not asked:
        bound = [{"row": ln["row"], "item_code": ln["item_code"], "qty": ln["returnable_qty"], "rate": ln["rate"]}
                 for ln in lines if ln["returnable_qty"] > 0]
    else:
        left = {ln["row"]: ln["returnable_qty"] for ln in lines}
        bound = []
        for x in _rows(asked, "lines"):
            qty = _num(x.get("qty"), "qty")
            cands = [ln for ln in lines if ln["row"] == x.get("row") or (not x.get("row") and ln["item_code"] == x.get("item_code"))]
            if qty <= 0 or not cands:
                fail("BAD_PAYLOAD", f"{x.get('row') or x.get('item_code')!r} is not a line of {inv_name}")
            for ln in cands:
                take = min(qty, left[ln["row"]])
                if take > 0:
                    bound.append({"row": ln["row"], "item_code": ln["item_code"], "qty": take, "rate": ln["rate"]})
                    left[ln["row"]] -= take
                    qty -= take
            if qty > 1e-9:
                fail("BAD_PAYLOAD", f"{x.get('row') or x.get('item_code')}: more than can still be returned")
    if not bound:
        fail("RETURN_QTY", f"nothing of {inv_name} can still be returned")
    return bound, flt(sum(b["qty"] for b in bound), 6), flt(sum(b["qty"] * b["rate"] for b in bound), 2)


@frappe.whitelist(methods=["POST"])
def request_return_approval(pos_profile: str, original_invoice: str, reason: str, refund_mode: str | None = None,
                            lines: str | None = None):
    """A cashier asks the manager of HIS branch to approve one return: of a sale made in another branch (D-025 #2), and/or
    a refund to another payment method than the original (D-025 #4). Nothing about the other branch's sale is shown
    until the manager approves."""
    profile = _profile(pos_profile)
    reason = cstr(reason).strip()
    if len(reason) < 5:
        fail("REASON_REQUIRED", "write the reason for the return approval (at least 5 characters)")
    bad = RQ.problem(reason, 5)          # D-027 B: a real reason, judged by the server
    if bad:
        fail(bad[0], f"return approval: {bad[1]}")
    orig = frappe.db.get_value(SI, original_invoice, ["name", "docstatus", "is_return", "is_pos", "company", "pos_profile"], as_dict=True) \
        if original_invoice and isinstance(original_invoice, str) else None
    if not orig or orig.docstatus != 1 or orig.is_return or not cint(orig.is_pos) or orig.company != profile.company or not orig.pos_profile:
        fail("BAD_PAYLOAD", f"{original_invoice} is not a submitted POS sale of {profile.company}")
    recv, origin = B.branch_of_profile(profile.name), B.branch_of_profile(orig.pos_profile)
    cross = origin != recv
    types = _mode_types(profile)
    if refund_mode:
        if not isinstance(refund_mode, str) or refund_mode not in types or refund_mode == GIFT_CARD_MODE:
            fail("BAD_PAYLOAD", f"refund mode {refund_mode!r} is not allowed")
    if not cross and not refund_mode:
        fail("NO_APPROVAL_NEEDED", f"{orig.name} was sold in this branch; return it directly")
    bound, bqty, bamount = _bind_lines(orig.name, _json(lines, "lines", kind=list) if lines else None)
    for a in frappe.get_all(APPROVAL, filters={"original_invoice": orig.name, "receiving_branch": recv, "status": ["in", ["Pending", "Approved"]],
                                               "refund_mode": refund_mode or ["is", "not set"]}, fields=["name", "status"]):
        return {"status": "pending_approval" if a.status == "Pending" else "approved", "approval": a.name, "cross_branch": cint(cross),
                "refund_mode": refund_mode or None}
    if RQ.repeated(reason):
        fail("REASON_REPEATED", "return approval: you already gave this very reason today for another document; write the reason for this one")
    with cashier_api():
        doc = frappe.get_doc({"doctype": APPROVAL, "status": "Pending", "company": profile.company, "original_invoice": orig.name,
                              "original_pos_profile": orig.pos_profile, "original_branch": origin, "receiving_pos_profile": profile.name,
                              "receiving_branch": recv, "cross_branch": cint(cross), "refund_mode": refund_mode or None, "reason": reason,
                              "lines": json.dumps(bound), "qty": bqty, "amount": bamount,
                              "requested_by": frappe.session.user, "requested_on": now_datetime()})
        doc.flags.ignore_permissions = True
        doc.insert()
    return {"status": "pending_approval", "approval": doc.name, "cross_branch": cint(cross), "refund_mode": refund_mode or None}


def _approval_view(a):
    return {"approval": a.name, "status": a.status, "original_invoice": a.original_invoice, "original_branch": a.original_branch,
            "receiving_branch": a.receiving_branch, "cross_branch": cint(a.cross_branch), "refund_mode": a.refund_mode, "reason": a.reason,
            "requested_by": a.requested_by, "qty": flt(a.qty), "amount": flt(a.amount), "lines": _approved_view(a)}


@frappe.whitelist(methods=["POST", "GET"])
def return_approvals(status: str | None = "Pending"):
    """A branch manager's list of return approvals of his own branches (with the lines he is asked to approve); the owner
    sees every branch's."""
    try:
        frappe.only_for(MANAGER_OR_OWNER)
    except frappe.PermissionError:
        frappe.local.message_log = []
        fail("PERMISSION", f"this needs the {APPROVER_ROLE} role or the owner")
    filters = {"status": status if status in ("Pending", "Approved", "Rejected", "Used") else "Pending"}
    if not _is_owner():
        filters["receiving_branch"] = ["in", B.user_branches() or ["-"]]
    names = frappe.get_all(APPROVAL, filters=filters, pluck="name", order_by="creation asc", limit=100)
    return {"approvals": [_approval_view(_approval_row(n)) for n in names]}


@frappe.whitelist(methods=["POST"])
def decide_return_approval(approval: str, approve: str | int = 1, note: str | None = None):
    """A PARIS Branch Manager of the RECEIVING branch (D-025 #2) or the owner (System Manager / PARIS Owner, D-026 #3)
    decides, never the cashier who asked. The approval records which of the two decided (approver_role) and gives no
    read access to the other branch: the API shows the one sale's lines, for this one return. Locking read: one decision."""
    try:
        frappe.only_for(MANAGER_OR_OWNER)
    except frappe.PermissionError:
        frappe.local.message_log = []
        fail("PERMISSION", f"this needs the {APPROVER_ROLE} role or the owner")
    a = _approval_row(approval, lock=True)
    if not a:
        fail("BAD_PAYLOAD", f"{approval} is not a return approval")
    if B.manages_branch(a.receiving_branch):
        approver_role = "Branch Manager"
    elif _is_owner():
        approver_role = "Owner"
    else:
        fail("PERMISSION", f"only a branch manager of {a.receiving_branch} or the owner decides this return")
    if a.requested_by == frappe.session.user:
        fail("PERMISSION", "you cannot approve your own request")
    if a.status != "Pending":
        fail("BAD_PAYLOAD", f"{a.name} is already {a.status}")
    ok = cint(approve)
    with cashier_api():
        doc = frappe.get_doc(APPROVAL, a.name)
        doc.status = "Approved" if ok else "Rejected"
        doc.decided_by, doc.decided_on, doc.decision_note = frappe.session.user, now_datetime(), cstr(note).strip() or None
        doc.approver_role = approver_role
        doc.flags.ignore_permissions = True
        doc.save()
        log("return_approval", APPROVAL, a.name, reason=a.reason, pos_profile=a.receiving_pos_profile,
            details={"decision": doc.status, "approver_role": approver_role, "note": doc.decision_note, "original_invoice": a.original_invoice, "original_branch": a.original_branch,
                     "cross_branch": cint(a.cross_branch), "refund_mode": a.refund_mode, "requested_by": a.requested_by,
                     "before": {"status": "Pending", "qty": flt(a.qty), "amount": flt(a.amount)},
                     "after": {"status": doc.status, "qty": flt(a.qty), "amount": flt(a.amount), "refund_mode": a.refund_mode}})
    out = {"status": "approved" if ok else "rejected", "approval": a.name, "approver_role": approver_role}
    if ok:
        out["lines"] = json.loads(a.lines or "[]")      # what was approved: row, item, qty, rate
        out["qty"], out["amount"] = flt(a.qty), flt(a.amount)
    return out


def _net_paid_by_mode(orig):
    """What the sale was paid in each mode other than the gift card (the cash share net of the change given back)."""
    net = {}
    for p in orig.payments:
        if p.mode_of_payment != GIFT_CARD_MODE and flt(p.amount) > 0:
            net[p.mode_of_payment] = flt(net.get(p.mode_of_payment)) + flt(p.amount)
    change = flt(orig.change_amount)
    if change > TOL and net:
        cash_modes = [m for m in net if frappe.get_cached_value("Mode of Payment", m, "type") == "Cash"]
        m = max(cash_modes or list(net), key=lambda x: (net[x], x))
        net[m] = flt(net[m] - change, 2)
    return {m: v for m, v in net.items() if v > TOL}


def _refunded_by_mode(names):
    out = {}
    if names:
        for p in frappe.get_all("Sales Invoice Payment", filters={"parent": ["in", names], "parenttype": SI}, fields=["mode_of_payment", "amount"]):
            if p.mode_of_payment != GIFT_CARD_MODE and flt(p.amount) < 0:
                out[p.mode_of_payment] = flt(out.get(p.mode_of_payment)) - flt(p.amount)
    return out


@frappe.whitelist(methods=["POST"])
def submit_return(payload: str):
    """Return chosen lines of a sale. Each payment share goes back where it came from (finding 1, owner decision 5,
    D-025 #4): the gift card share onto the card, the loyalty share as points, the rest to the original payment methods
    in proportion (a credit sale's debt is reduced first). Another refund method needs an approved PARIS Return Approval;
    so does a sale of another branch (D-025 #2): the stock comes back into THIS branch's warehouse and the money goes out
    of THIS branch's drawer. The original invoice row is locked, so two returns of the same line are serialised."""
    data = _json(payload, kind=dict)
    profile = _profile(data.get("pos_profile"))
    uuid = cstr(data.get("client_uuid")).strip()
    if not uuid or len(uuid) > 64:
        fail("BAD_PAYLOAD", "client_uuid is required (at most 64 characters)")
    found = _existing(uuid, profile)
    if found:
        return _return_response(found.name, "duplicate")
    with cashier_api():        # D-025 #1 (paris_erp.pos_guard)
        return _submit_return(data, profile, uuid)


def _submit_return(data, profile, uuid):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

    from paris_erp import returns

    _check_invoice_type()
    _open_shift(profile)
    types = _mode_types(profile)
    orig_name = data.get("original_invoice")
    locked = frappe.db.sql("select name from `tabSales Invoice` where name=%s for update", (orig_name,)) if orig_name and isinstance(orig_name, str) else None
    orig = frappe.get_doc(SI, orig_name) if locked else None
    if not orig or orig.docstatus != 1 or orig.is_return or orig.company != profile.company or not cint(orig.is_pos):
        fail("BAD_PAYLOAD", f"{orig_name} is not a submitted sale of {profile.company}")
    branch = B.branch_of_profile(profile.name)
    cross = B.branch_of_profile(orig.pos_profile) != branch
    approval = None
    if data.get("approval"):
        approval = _approval_row(data.get("approval"), lock=True)
        if not approval or approval.original_invoice != orig.name or approval.receiving_branch != branch:
            fail("APPROVAL_INVALID", f"{data.get('approval')} is not a return approval of {orig.name} for this branch")
        if approval.status == "Used":
            fail("APPROVAL_USED", f"{approval.name} was already used for return {approval.return_invoice}")
        if approval.status != "Approved":
            fail("APPROVAL_REQUIRED", f"{approval.name} is {approval.status}, not approved")
        if approval.decided_by == frappe.session.user:
            # D-027 A: two-person rule, no exception: the user who approved never executes the return.
            fail("PERMISSION", f"{approval.name} was approved by you: another user must execute the return")
    if cross and not (approval and cint(approval.cross_branch)):
        fail("BRANCH_APPROVAL_REQUIRED", f"{orig.name} was sold in another branch: the manager of this branch must approve the return first")
    sold = {i.name: i for i in orig.items}
    wanted = {}
    for ln in _rows(data.get("lines"), "lines"):
        row = ln.get("row")
        if not isinstance(row, str) or row not in sold:
            fail("BAD_PAYLOAD", f"row {row} is not a line of {orig.name}")
        wanted[row] = wanted.get(row, 0.0) + _num(ln.get("qty"), f"return qty of {row}")
    if not wanted:
        fail("BAD_PAYLOAD", "choose at least one line to return")
    back = _returned_qty(list(sold), lock=True)
    for row, qty in wanted.items():
        err = L.return_error(sold[row].qty, back.get(row, 0.0), qty)
        if err:
            fail("RETURN_QTY", f"{sold[row].item_code}: {err}")
    if approval:
        bad = L.approval_violation(_approved_lines(approval), wanted, 0.0, flt(approval.amount))
        if bad:
            fail(*bad)
    asked_mode = data.get("refund_mode") or None
    if asked_mode is not None and (not isinstance(asked_mode, str) or asked_mode not in types or asked_mode == GIFT_CARD_MODE):
        fail("BAD_PAYLOAD", f"refund mode {asked_mode!r} is not allowed (a gift card share goes back to its card by itself)")

    if cross:
        B.grant_read(SI, orig.name)       # ERPNext's make_sales_return checks read access on the original (approved above)
    try:
        ret = make_sales_return(orig.name)
    finally:
        B.revoke_read(SI, orig.name)
    # A credit sale's open debt is reduced first (contract). The credit note must then be booked against the ORIGINAL
    # invoice, else ERPNext keeps it on the return itself (update_outstanding_for_self) and the original still shows the
    # debt (audit finding AUD-7). Not with a loyalty share: its Journal Entry settles the return's own outstanding.
    unpaid_at_sale = flt(orig.rounded_total or orig.grand_total) - (flt(orig.paid_amount) - flt(orig.change_amount))
    if unpaid_at_sale > TOL and flt(orig.outstanding_amount) > TOL and not cint(orig.redeem_loyalty_points) and ret.meta.has_field("update_outstanding_for_self"):
        ret.update_outstanding_for_self = 0
    ret.items = [i for i in ret.items if i.sales_invoice_item in wanted]
    for i in ret.items:
        i.qty = -wanted[i.sales_invoice_item]
        i.warehouse = profile.warehouse        # stock comes back into the receiving branch (D-025 #2)
        i.paris_sales_person = sold[i.sales_invoice_item].get("paris_sales_person")     # F5 (D-091): deducted from the original line's salesperson
    ret.set_warehouse = profile.warehouse
    ret.pos_profile = profile.name             # the receiving branch's shift and drawer
    ret.is_pos, ret.is_created_using_pos, ret.update_stock = 1, 1, 1
    ret.posting_date = today()
    ret.set(UUID_FIELD, uuid)
    ret.paris_invoice_note = cstr(data.get("note")).strip() or None
    ret.payments = []
    ret.redeem_loyalty_points, ret.loyalty_points, ret.loyalty_amount = 0, 0, 0
    ret.write_off_amount = ret.base_write_off_amount = 0
    ret.insert()

    this_total = abs(flt(ret.rounded_total or ret.grand_total))
    if approval:
        bad = L.approval_violation(_approved_lines(approval), wanted, this_total, flt(approval.amount))
        if bad:
            fail(*bad)
    orig_total = flt(orig.rounded_total or orig.grand_total)
    prev = frappe.get_all(SI, filters={"return_against": orig.name, "docstatus": 1, "name": ["!=", ret.name]},
                          fields=["name", "grand_total", "rounded_total", "paris_loyalty_refund_points"])
    prev_names = [p.name for p in prev]
    gift_rows = frappe.get_all("PARIS Gift Card Entry", filters={"sales_invoice": orig.name, "entry_type": "Redeem"}, fields=["gift_card", "amount"])
    gift_paid = sum(-flt(g.amount) for g in gift_rows)
    prev_gift = flt(frappe.db.sql("select coalesce(sum(amount),0) from `tabPARIS Gift Card Entry` where entry_type='Return' and sales_invoice in %s",
                                  (tuple(prev_names),))[0][0]) if prev_names else 0.0
    conversion = flt(frappe.db.get_value("Loyalty Program", orig.loyalty_program, "conversion_factor")) if orig.loyalty_program else 0.0
    split = L.refund_split(orig_total, gift_paid, cint(orig.loyalty_points) if cint(orig.redeem_loyalty_points) else 0, conversion or 1,
                           sum(abs(flt(p.rounded_total or p.grand_total)) for p in prev), prev_gift,
                           sum(cint(p.paris_loyalty_refund_points) for p in prev), this_total)
    rest = split["rest"]
    # A credit sale's open debt is reduced before any cash goes out. Only a sale that was not fully paid has such a debt
    # (paid_amount includes the loyalty amount; the change went back to the customer).
    owed = max(0.0, flt(orig.outstanding_amount)) if unpaid_at_sale > TOL else 0.0
    cash_back = L.money(max(0.0, rest - owed))
    # D-025 #4: back to the original payment methods by default; another method only with an approved override.
    net_paid = _net_paid_by_mode(orig)
    by_mode = L.refund_by_mode(net_paid, _refunded_by_mode(prev_names), cash_back) if net_paid else (
        {_cash_mode(profile, types): cash_back} if cash_back > TOL else {})
    override = None
    if asked_mode and set(by_mode) - {asked_mode}:
        if not approval or approval.refund_mode != asked_mode:
            fail("APPROVAL_REQUIRED", f"the sale was paid by {', '.join(sorted(net_paid))}: a refund in {asked_mode} needs the branch manager's approval")
        override = dict(by_mode)
        by_mode = {asked_mode: cash_back} if cash_back > TOL else {}
    ret.set("payments", [])
    for mode, amount in sorted(by_mode.items()):
        if amount > TOL:
            ret.append("payments", {"mode_of_payment": mode, "amount": -amount, "account": _payment_account(mode, profile.company)})
    if split["gift"] > TOL:
        if GIFT_CARD_MODE not in types:
            fail("BAD_PAYLOAD", f"POS Profile {profile.name} has no {GIFT_CARD_MODE} mode to give the card share back")
        ret.append("payments", {"mode_of_payment": GIFT_CARD_MODE, "amount": -split["gift"], "account": _payment_account(GIFT_CARD_MODE, profile.company)})
    ret.paris_loyalty_refund_points = split["points"]
    ret.flags.paris_gift_card_checked = split["gift"] > TOL
    ret.save()
    ret.flags.paris_gift_card_checked = split["gift"] > TOL
    ret.flags.paris_return = True          # returns.before_submit: PARIS handles the loyalty side (returns.apply)
    ret.submit()
    if split["gift"] > TOL:
        remaining, card_shares = split["gift"], {}
        for g in gift_rows:     # usually one card; several cards are refilled in order
            take = min(remaining, -flt(g.amount))
            if take > 0:
                card_shares[g.gift_card] = card_shares.get(g.gift_card, 0) + take
                remaining -= take
        for card, amount in card_shares.items():
            add_entry(card, "Return", L.money(amount), sales_invoice=ret.name, pos_profile=profile.name, mode_of_payment=GIFT_CARD_MODE)
    if split["loyalty"] > TOL:
        # The points go back on the ledger (returns.apply); the money side of the loyalty share is a Journal Entry
        # Dr receivable against this return, Cr the redemption (expense) account, which settles the return's own
        # outstanding (update_outstanding_for_self). A write-off line would be booked against the ORIGINAL invoice.
        returns.settle_loyalty_share(ret, orig, split["loyalty"], profile)
    returns.apply(orig, ret.name, sum(abs(flt(p.rounded_total or p.grand_total)) for p in prev) + this_total,
                  sum(cint(p.paris_loyalty_refund_points) for p in prev) + split["points"])
    if approval:
        doc = frappe.get_doc(APPROVAL, approval.name)
        doc.status, doc.return_invoice, doc.used_by, doc.used_on = "Used", ret.name, frappe.session.user, now_datetime()
        doc.return_qty, doc.return_amount = flt(sum(wanted.values()), 6), this_total
        doc.flags.ignore_permissions = True
        doc.save()
        log("return_approval_used", SI, ret.name, reason=approval.reason, pos_profile=profile.name,
            details={"approval": approval.name, "original_invoice": orig.name, "original_branch": approval.original_branch,
                     "receiving_branch": branch, "approved_by": approval.decided_by, "executor": frappe.session.user,
                     "cross_branch": cint(approval.cross_branch), "refunds": by_mode, "approved_lines": json.loads(approval.lines or "[]"),
                     "approved_amount": flt(approval.amount), "return_lines": wanted, "return_qty": flt(sum(wanted.values()), 6),
                     "return_amount": this_total,
                     "before": {"approved_qty": flt(approval.qty), "approved_amount": flt(approval.amount)},
                     "after": {"returned_qty": flt(sum(wanted.values()), 6), "returned_amount": this_total}})
    if override is not None:
        log("refund_mode_override", SI, ret.name, reason=approval.reason, pos_profile=profile.name,
            details={"approval": approval.name, "approved_by": approval.decided_by, "original_split": override, "refunded": by_mode,
                     "before": {"refund_by_mode": override}, "after": {"refund_by_mode": by_mode}})
    return _return_response(ret.name, "created")


def _return_response(name, status):
    r = frappe.db.get_value(SI, name, ["name", "return_against", "grand_total", "rounded_total", "paid_amount", "paris_loyalty_refund_points"], as_dict=True)
    pay = frappe.get_all("Sales Invoice Payment", filters={"parent": name, "parenttype": SI}, fields=["mode_of_payment", "amount"])
    pay = [p for p in pay if flt(p.amount)]
    return {"status": status, "return_invoice": r.name, "return_against": r.return_against, "grand_total": flt(r.rounded_total or r.grand_total),
            "refunds": [{"mode": p.mode_of_payment, "amount": flt(p.amount)} for p in pay],
            "refund": {"mode": pay[0].mode_of_payment, "amount": flt(pay[0].amount)} if pay else None,
            "loyalty_points_back": cint(r.paris_loyalty_refund_points)}


# ---------------------------------------------------------------- cash moves
@frappe.whitelist(methods=["POST"])
def cash_move(pos_profile: str, direction: str | None = None, amount: str | float | None = None, reason: str | None = None,
              note: str | None = None, client_uuid: str | None = None):
    """Cash in/out with a reason from the fixed list (finding 6). A cash out above the profile's cap per move, or one
    that takes the shift's total cash out above the shift limit (D-025 #5), waits for the branch manager."""
    profile = _profile(pos_profile)
    reason = cstr(reason).strip()
    if not reason:
        fail("REASON_REQUIRED", "choose a reason for the cash in/out")
    d = cstr(direction).strip().lower()
    if d not in ("in", "out"):
        fail("BAD_PAYLOAD", "direction must be in or out")
    r = frappe.db.get_value("PARIS Cash Move Reason", reason, ["enabled", "company", "direction"], as_dict=True)
    if not r or not cint(r.enabled) or r.company != profile.company or r.direction not in ("Both", d.title(), None, ""):
        fail("REASON_UNKNOWN", f"{reason!r} is not a cash {d} reason of {profile.company}")
    if client_uuid:
        found = frappe.db.get_value("PARIS Cash Move", {"client_uuid": client_uuid}, ["name", "journal_entry", "direction", "amount", "docstatus",
                                                                                      "pos_profile", "approval_status"], as_dict=True)
        if found and found.pos_profile == profile.name:
            return {"status": "duplicate", "cash_move": found.name, "journal_entry": found.journal_entry, "approval_status": found.approval_status,
                    "drawer_effect": 0.0 if found.docstatus != 1 else (flt(found.amount) if found.direction == "In" else -flt(found.amount))}
    amt = _num(amount, "amount")
    if amt <= 0:
        fail("BAD_PAYLOAD", "amount must be more than 0")
    shift = _open_shift(profile)           # locks the shift row: the moves of one shift are serialised
    types = _mode_types(profile)
    over_move = amt > _cash_move_cap(profile) + 0.005
    limit = _shift_cash_out_limit(profile)
    taken = shift_cash_out(shift.name) if d == "out" else 0.0
    over_shift = d == "out" and taken + amt > limit + 0.005
    pending = over_move or over_shift
    doc = frappe.get_doc({"doctype": "PARIS Cash Move", "direction": d.title(), "amount": amt, "reason": reason, "note": cstr(note).strip() or None,
                          "mode_of_payment": _cash_mode(profile, types), "pos_profile": profile.name, "pos_opening_entry": shift.name,
                          "company": profile.company, "posting_date": today(), "user": frappe.session.user, "client_uuid": client_uuid or None,
                          "approval_status": "Pending" if pending else "Not Needed"})
    doc.flags.ignore_permissions = True        # the cashier has no right to write PARIS Cash Move directly (P42)
    doc.insert()
    if pending:
        return {"status": "pending_approval", "cash_move": doc.name, "journal_entry": None, "drawer_effect": 0.0,
                "approval_status": "Pending", "cap": _cash_move_cap(profile), "shift_limit": limit, "shift_cash_out": taken,
                "why": "move_cap" if over_move else "shift_limit"}
    doc.submit()
    return {"status": "created", "cash_move": doc.name, "journal_entry": doc.journal_entry, "approval_status": "Not Needed",
            "drawer_effect": amt if d == "in" else -amt}


@frappe.whitelist(methods=["POST"])
def approve_cash_move(cash_move: str, approve: str | int = 1):
    """A PARIS Branch Manager of the move's branch approves (posts) or rejects a cash move waiting for approval; not the
    cashier who asked (D-025 #3). Another branch only with an enabled PARIS Branch Authority, and that use is logged."""
    _require_manager()
    doc = frappe.get_doc("PARIS Cash Move", cash_move) if cash_move and isinstance(cash_move, str) and frappe.db.exists("PARIS Cash Move", cash_move) else None
    if not doc or doc.docstatus != 0 or doc.approval_status != "Pending":
        fail("BAD_PAYLOAD", f"{cash_move} is not a cash move waiting for approval")
    auth = _branch_approver(B.branch_of_profile(doc.pos_profile), f"cash move {doc.name}")
    if doc.owner == frappe.session.user:
        fail("PERMISSION", "you cannot approve your own cash move")
    doc.approved_by = frappe.session.user
    doc.flags.ignore_permissions = True
    doc.flags.paris_api_approval = True        # the controller accepts an approval only from here (audit AUD-4)
    if cint(approve):
        doc.approval_status = "Approved"
        doc.submit()
        out = {"status": "approved", "cash_move": doc.name, "journal_entry": doc.journal_entry}
    else:
        doc.approval_status = "Rejected"
        doc.save()
        out = {"status": "rejected", "cash_move": doc.name, "journal_entry": None}
    # D-027 B: every decision on a cash move above the limits is in the owner's exceptions report: one row, logged as the
    # cross-branch use of an authority when one was used, else as a cash limit approval (reason: the move's own reason).
    profile = frappe.get_cached_doc("POS Profile", doc.pos_profile)
    limits = {"cash_move_cap": _cash_move_cap(profile), "shift_cash_out_limit": _shift_cash_out_limit(profile)}
    det = {"decision": out["status"], "amount": flt(doc.amount), "direction": doc.direction, "requested_by": doc.owner,
           "before": dict(limits, status="Pending", amount=flt(doc.amount)), "after": {"status": out["status"].title(), "amount": flt(doc.amount),
                                                                                     "journal_entry": out["journal_entry"]}}
    if auth:
        log("cross_branch_approval", "PARIS Cash Move", doc.name, reason=auth.reason, pos_profile=doc.pos_profile, details=dict(det, authority=auth.name))
    else:
        log("cash_limit_approval", "PARIS Cash Move", doc.name, reason=" / ".join(x for x in (doc.reason, doc.get("note")) if x) or None,
            pos_profile=doc.pos_profile, details=det)
    return out


# ---------------------------------------------------------------- shift opening (SHIFT-1, owner decision D-132)
@frappe.whitelist(methods=["POST"])
def open_shift(pos_profile: str, opening_cash: str | float | None = None):
    """The cashier opens his own shift (D-132 option A): opening_cash is the cash in the drawer (a number, for the profile's
    cash mode) or {"Cash": 1500, "TEST Card": 0, ...}. The checks, the locks, the guarded insert and the log are in
    paris_erp.shift_open.open_for. Answer: {name, period_start_date, user, pos_profile, status, balance_details}."""
    from paris_erp import shift_open

    shift_open.check_caller(pos_profile, fail)     # D-132: a cashier (PARIS Cashier) listed on this enabled profile, logged refusals
    _profile(pos_profile)                          # the cashier API's own gate (review finding 11)
    r = shift_open.open_for(pos_profile, opening_cash, fail)
    if _owner_drawer(pos_profile):
        from paris_erp import owner_till

        owner_till.log_owner_shift("owner_shift_opened", pos_profile, r.get("name"), numbers={"opening_cash": opening_cash})
    return r


# ---------------------------------------------------------------- shift closing (finding 3)
def _shift_numbers(profile, shift):
    from erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry import get_session_invoices

    from paris_erp.drawer import drawer_extras, pending_moves, shift_moves, trusted_opening, trusted_payments

    end = str(frappe.utils.add_to_date(now_datetime(), minutes=1))[:19]
    invoices = get_session_invoices(shift.period_start_date, end, profile.name, shift.user)
    paid = {}
    for p in trusted_payments(invoices):             # review 8 R8-1: only rows saved with their submitted parent
        paid[p.mode_of_payment] = flt(paid.get(p.mode_of_payment)) + flt(p.amount)
    extras = drawer_extras(shift.name)
    opening = frappe.get_doc("POS Opening Entry", shift.name)
    opening_amounts = trusted_opening(shift.name)
    modes = []
    for m in opening_amounts:
        modes.append({"mode_of_payment": m, "opening_amount": flt(opening_amounts.get(m)), "invoice_payments": flt(paid.get(m), 2),
                      "drawer_moves": flt(extras.get(m), 2), "expected_amount": flt(flt(opening_amounts.get(m)) + flt(paid.get(m)) + flt(extras.get(m)), 2)})
    return opening, invoices, end, modes, shift_moves(shift.name), pending_moves(shift.name)


def _sees_expected(profile):
    """Owner decision D-025 #6 (blind count): the expected drawer amount is shown to the branch's managers and to the
    accountants / owner only, never to a cashier before he has submitted what he counted."""
    roles = set(frappe.get_roles())
    if frappe.session.user == "Administrator" or roles & set(EXPECTED_READERS):
        return True
    # D-032 (3): a branch manager selling on this profile himself (his own open shift) is blind for it, like a cashier
    from paris_erp.blind import sells_now

    return B.manages_branch(B.branch_of_profile(profile.name)) and not sells_now(frappe.session.user, profile.name)


def _blind(modes):
    return [{"mode_of_payment": m["mode_of_payment"], "opening_amount": m["opening_amount"]} for m in modes]


def _owner_drawer(profile):
    """D-148: the profile (a name or a document) is the owner's own drawer."""
    from paris_erp.owner_till import is_owner_drawer

    return is_owner_drawer(profile)


def _log_late_close(profile, shift, closing):
    """D-145 (1): a shift opened on an earlier day and closed now leaves one PARIS Audit Log row, in the same transaction, so the owner's daily
    exceptions report shows that it was closed late (by whom, the shift, the day it was opened and how many days later)."""
    opened_on = get_datetime(shift.period_start_date).date()
    days = (get_datetime(today()).date() - opened_on).days
    if days <= 0:
        return
    from paris_erp import audit_log

    audit_log.log("shift_closed_late", "POS Closing Entry", closing, pos_profile=profile.name,
                  reason=f"shift {shift.name} opened on {opened_on} was closed {days} day(s) later",
                  details={"shift": shift.name, "opened_on": str(opened_on), "days_late": days, "closed_at": str(now_datetime())[:19]})


@frappe.whitelist(methods=["POST", "GET"])
def close_shift(pos_profile: str, counted: str | None = None, preview: str | int = 0):
    """preview=1: the shift's modes, moves and pending approvals; the server's expected amount per mode (opening + sales
    + cash moves + gift-card cash) only for a manager of the branch or an accountant (blind count, D-025 #6).
    Otherwise counted = {"Cash": 1234.5, ...} (a mode left out counts as expected) closes the shift with a POS Closing
    Entry whose expected amounts are the server's, so the PARIS cash difference check posts the real difference; the
    answer then shows the expected amount and the difference of each mode."""
    profile = _profile(pos_profile)
    shift = _open_shift(profile, closing=True)     # D-145 (1): yesterday's own shift is closed here too, and logged as late
    opening, invoices, end, modes, moves, pending = _shift_numbers(profile, shift)
    if cint(preview):
        if _sees_expected(profile):
            return {"shift": shift.name, "modes": modes, "moves": moves, "pending_approval": pending, "blind": 0}
        return {"shift": shift.name, "modes": _blind(modes), "moves": moves, "pending_approval": pending, "blind": 1}
    if pending:
        fail("APPROVAL_PENDING", f"approve or reject the cash moves waiting for a manager first: {', '.join(pending)}")
    got = _json(counted, "counted") if counted else {}
    if not isinstance(got, dict) or "Cash" not in got and any(m["mode_of_payment"] == "Cash" for m in modes):
        fail("BAD_PAYLOAD", "counted must give at least the counted Cash")
    got = {k: _num(v, f"counted {k}") for k, v in got.items()}
    recon = [{"mode_of_payment": m["mode_of_payment"], "opening_amount": m["opening_amount"], "expected_amount": m["expected_amount"],
              "closing_amount": flt(got.get(m["mode_of_payment"], m["expected_amount"])),
              "difference": flt(flt(got.get(m["mode_of_payment"], m["expected_amount"])) - m["expected_amount"], 2)} for m in modes]
    doc = frappe.get_doc({"doctype": "POS Closing Entry", "pos_opening_entry": shift.name, "period_start_date": opening.period_start_date,
                          "period_end_date": end, "posting_date": today(), "company": profile.company, "pos_profile": profile.name,
                          "user": shift.user, "grand_total": sum(flt(i.grand_total) for i in invoices),
                          "net_total": sum(flt(i.net_total) for i in invoices), "total_quantity": sum(flt(i.total_qty) for i in invoices),
                          "payment_reconciliation": recon,
                          "sales_invoices": [{"sales_invoice": i.name, "posting_date": i.posting_date, "customer": i.customer,
                                              "grand_total": i.grand_total, "is_return": i.is_return, "return_against": i.return_against}
                                             for i in invoices if i.doctype == SI]})
    with cashier_api():      # D-026 #2: the only path that closes a shift without a logged exception (pos_guard)
        doc.insert()         # the cashier's own POS Closing Entry permission, like the desk
        doc.submit()
    _log_late_close(profile, shift, doc.name)
    if _owner_drawer(profile):
        from paris_erp import owner_till

        owner_till.log_owner_shift("owner_shift_closed", profile.name, shift.name, closing=doc.name,
                                   numbers={"differences": {r.mode_of_payment: flt(r.difference) for r in doc.payment_reconciliation},
                                            "grand_total": flt(doc.grand_total)})
    return {"status": "closed", "closing": doc.name, "journal_entry": doc.get("paris_cash_difference_je"),
            "differences": {r.mode_of_payment: flt(r.difference) for r in doc.payment_reconciliation},
            "expected": {r.mode_of_payment: flt(r.expected_amount) for r in doc.payment_reconciliation},
            "counted": {r.mode_of_payment: flt(r.closing_amount) for r in doc.payment_reconciliation}}


@frappe.whitelist(methods=["POST", "GET"])
def shift_summary(pos_profile: str):
    """The open shift of a POS Profile with the server's expected amounts (D-025 #6): for a branch manager of that
    branch, an accountant or the owner. A cashier gets PERMISSION (blind count)."""
    try:
        frappe.only_for((APPROVER_ROLE,) + EXPECTED_READERS)
    except frappe.PermissionError:
        frappe.local.message_log = []
        fail("PERMISSION", "the expected drawer amount is for the branch manager and the accountants")
    if not pos_profile or not isinstance(pos_profile, str) or not frappe.db.exists("POS Profile", pos_profile):
        fail("BAD_PAYLOAD", f"POS Profile {pos_profile!r} does not exist")
    profile = frappe.get_doc("POS Profile", pos_profile)
    if not _sees_expected(profile):
        fail("PERMISSION", f"{frappe.session.user} is not a branch manager of {B.branch_of_profile(profile.name)}")
    shift = _open_shift(profile, required=False)
    if not shift:
        fail("NO_OPEN_SHIFT", f"no open POS shift for {profile.name}")
    _opening, _invoices, _end, modes, moves, pending = _shift_numbers(profile, shift)
    return {"shift": shift.name, "user": shift.user, "modes": modes, "moves": moves, "pending_approval": pending, "blind": 0}


# ---------------------------------------------------------------- gift cards
def _gift_card_money(profile, shift, card_code, amount, mode, entry_type, client_uuid):
    from paris_erp.gift_card import JE_LINK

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
    je.flags.ignore_permissions = True       # the cashier has no Journal Entry rights; only this generated entry skips them
    je.insert()
    je.submit()
    entry, balance = add_entry(card_code, entry_type, amount, mode_of_payment=mode, pos_profile=profile.name, pos_opening_entry=shift.name,
                               journal_entry=je.name, client_uuid=client_uuid or None)
    frappe.db.set_value("Journal Entry", je.name, JE_LINK, entry, update_modified=False)    # blocks a direct cancel (finding 5)
    return {"card_code": card_code, "balance": balance, "entry": entry, "journal_entry": je.name}


def _gift_dup(client_uuid, profile):
    if not client_uuid:
        return None
    e = frappe.db.get_value("PARIS Gift Card Entry", {"client_uuid": client_uuid}, ["gift_card", "name", "journal_entry", "pos_profile"], as_dict=True)
    if e and e.pos_profile == profile.name:
        return {"status": "duplicate", "card_code": e.gift_card, "entry": e.name, "journal_entry": e.journal_entry,
                "balance": flt(frappe.db.get_value("PARIS Gift Card", e.gift_card, "balance"))}


@frappe.whitelist(methods=["POST"])
def gift_card_issue(pos_profile: str, amount: str | float, mode_of_payment: str | None = None, customer: str | None = None,
                    client_uuid: str | None = None):
    """Sell a new gift card. The server makes a random code (finding 11); a code sent by the client is ignored.
    No expiry for now (owner decision 28 Nov, provisional until the accountant's review)."""
    from paris_erp.gift_card import new_card_code

    profile = _profile(pos_profile)
    dup = _gift_dup(client_uuid, profile)
    if dup:
        return dup
    amt = _num(amount, "amount")
    if amt <= 0:
        fail("BAD_PAYLOAD", "amount must be more than 0")
    cap = _gift_card_max()
    if amt > cap + 0.005:
        fail("GIFT_CARD_LIMIT", f"a gift card holds at most {cap:g}")
    if customer and not frappe.db.exists("Customer", customer):
        fail("BAD_PAYLOAD", f"customer {customer} does not exist")
    shift = _open_shift(profile)
    code = new_card_code()
    card = frappe.get_doc({"doctype": "PARIS Gift Card", "card_code": code, "company": profile.company, "status": "Active", "balance": 0,
                           "customer": customer or None, "issued_on": today()})
    card.flags.ignore_permissions = True
    card.insert()
    out = _gift_card_money(profile, shift, code, amt, mode_of_payment or _cash_mode(profile, _mode_types(profile)), "Issue", client_uuid)
    return dict(out, status="created")


@frappe.whitelist(methods=["POST"])
def gift_card_topup(pos_profile: str, card_code: str, amount: str | float, mode_of_payment: str | None = None,
                    client_uuid: str | None = None):
    profile = _profile(pos_profile)
    dup = _gift_dup(client_uuid, profile)
    if dup:
        return dup
    code = cstr(card_code).strip()
    card = lock_card(code)
    if not card or card.status != "Active" or card.company != profile.company:
        fail("GIFT_CARD_UNKNOWN", f"gift card {code} is unknown or disabled")
    amt = _num(amount, "amount")
    if amt <= 0:
        fail("BAD_PAYLOAD", "amount must be more than 0")
    cap = _gift_card_max()
    if flt(card.balance) + amt > cap + 0.005:      # card row locked above: two top-ups at once are serialised
        fail("GIFT_CARD_LIMIT", f"a gift card holds at most {cap:g}; {code} has {flt(card.balance):g}")
    shift = _open_shift(profile)
    out = _gift_card_money(profile, shift, code, amt, mode_of_payment or _cash_mode(profile, _mode_types(profile)), "Top Up", client_uuid)
    return dict(out, status="created")


@frappe.whitelist(methods=["POST"])
def gift_card_cancel_entry(entry: str, reason: str | None = None):
    """A manager cancels a gift card issue or top-up (the money must still be on the card): an 'Issue Cancelled' ledger
    entry and the Journal Entry is cancelled. The cash goes out of the drawer of the profile's open shift, if any."""
    from paris_erp import gift_card

    _require_manager()
    pos_profile = frappe.db.get_value("PARIS Gift Card Entry", entry, "pos_profile") if entry and isinstance(entry, str) else None
    if not pos_profile:
        fail("BAD_PAYLOAD", f"{entry} is not a gift card entry")
    auth = _branch_approver(B.branch_of_profile(pos_profile), f"gift card entry {entry}")     # D-025 #3
    reason = _exception_reason(reason, "gift card cancel", "PARIS Gift Card Entry", entry)      # lead decision on D-027 B
    shift = frappe.db.get_value("POS Opening Entry", {"pos_profile": pos_profile, "status": "Open", "docstatus": 1}, "name")
    if shift and lock_open_shift(shift) != "Open":
        shift = None
    amount, card_code = frappe.db.get_value("PARIS Gift Card Entry", entry, ["amount", "gift_card"])
    balance = gift_card.cancel_entry(entry, pos_opening_entry=shift)
    det = {"action": "gift card issue cancelled", "amount": flt(amount), "gift_card": card_code,
           "before": {"entry": "active", "amount": flt(amount)}, "after": {"entry": "cancelled", "card_balance": balance}}
    if auth:
        log("cross_branch_approval", "PARIS Gift Card Entry", entry, reason=reason, pos_profile=pos_profile,
            details=dict(det, authority=auth.name, authority_reason=auth.reason))
    else:       # review 3 F3: every gift card cancel is a row of the owner's exceptions report
        log("gift_card_cancel", "PARIS Gift Card Entry", entry, reason=reason, pos_profile=pos_profile, details=det)
    return {"status": "cancelled", "entry": entry, "balance": balance, "shift": shift}


def _exception_reason(reason, what, reference_doctype=None, reference_name=None):
    """Lead decision on D-027 B: an exceptional or control action needs a specific reason (the reason-quality rules)."""
    reason = cstr(reason).strip()
    if len(reason) < 10:
        fail("REASON_REQUIRED", f"{what}: write the reason (at least 10 characters)")
    bad = RQ.verdict(reason, 10, reference_doctype=reference_doctype, reference_name=reference_name)
    if bad:
        fail(bad[0], f"{what}: {bad[1]}")
    return reason


CANCEL_MOVE_ROLES = ("Accounts Manager", "System Manager")


@frappe.whitelist(methods=["POST"])
def cancel_cash_move(cash_move: str, reason: str | None = None):
    """Lead decision on D-027 B: a posted cash move is cancelled only with a specific reason, by the chief accountant or
    the owner (the roles that may cancel it). The reason is stored on the move (paris_cancel_reason) and logged as
    cash_move_cancel with before / after. (From the desk: write the reason on the move, then Cancel.)"""
    try:
        frappe.only_for(CANCEL_MOVE_ROLES)
    except frappe.PermissionError:
        frappe.local.message_log = []
        fail("PERMISSION", "a cash move is cancelled by the chief accountant or the owner only")
    if not cash_move or not isinstance(cash_move, str) or not frappe.db.exists("PARIS Cash Move", cash_move):
        fail("BAD_PAYLOAD", f"{cash_move} is not a cash move")
    reason = _exception_reason(reason, "cash move cancel", "PARIS Cash Move", cash_move)
    doc = frappe.get_doc("PARIS Cash Move", cash_move)
    if doc.docstatus != 1:
        fail("BAD_PAYLOAD", f"{cash_move} is not a posted cash move")
    doc.check_permission("cancel")
    doc.flags.paris_cancel_reason = reason
    doc.paris_cancel_reason = reason
    doc.db_set("paris_cancel_reason", reason, update_modified=False)
    doc.cancel()
    return {"status": "cancelled", "cash_move": doc.name, "journal_entry": doc.journal_entry}


@frappe.whitelist(methods=["POST", "GET"])
def gift_card_reconcile():
    """Manager check: every card's cached balance against the sum of its ledger entries."""
    from paris_erp import gift_card

    _require_manager()
    out = gift_card.reconcile()
    if not _is_owner():         # a branch manager sees only the cards sold in his branches (D-025 #2)
        mine = set(frappe.get_all("PARIS Gift Card Entry", filters={"entry_type": "Issue", "pos_profile": ["in", B.allowed_profiles() or ["-"]]},
                                  pluck="gift_card"))
        out = {"cards": len(mine), "mismatches": [m for m in out["mismatches"] if m["card_code"] in mine]}
    return out


# ---------------------------------------------------------------- offline sync
def _issue(uuid, kind, message, entry, invoice=None, details=None):
    """One PARIS Sync Issue per (uuid, type); a retried batch does not add another."""
    found = frappe.db.get_value("PARIS Sync Issue", {"client_uuid": uuid, "issue_type": kind}, "name")
    if found:
        return found
    doc = frappe.get_doc({"doctype": "PARIS Sync Issue", "issue_type": kind, "status": "Open", "client_uuid": uuid,
                          "pos_profile": entry.get("pos_profile") if frappe.db.exists("POS Profile", entry.get("pos_profile") or "") else None,
                          "sales_invoice": invoice, "offline_created_at": _plausible_dt(entry.get("offline_created_at")),
                          "message": cstr(message)[:1000], "details": json.dumps(details or {}, default=str, ensure_ascii=False, indent=1),
                          "payload": json.dumps(entry, default=str, ensure_ascii=False, indent=1)})
    doc.flags.ignore_permissions = True
    doc.insert()
    return doc.name


_KIND = {"LOYALTY_OFFLINE": "Offline Redemption", "GIFT_CARD_OFFLINE": "Offline Redemption",
         "CREDIT_LIMIT": "Credit", "CREDIT_PHONE_REQUIRED": "Credit", "CREDIT_NOT_ALLOWED": "Credit", "BAD_PHONE": "Credit",
         "NO_OPEN_SHIFT": "Session", "OTHER_DAY": "Session", "OTHER_USER": "Session", "BEFORE_SHIFT": "Session",
         "OFFLINE_TIME": "Timestamp", "INSUFFICIENT_STOCK": "Stock",
         "PRICE_MISMATCH": "Price", "PRICE_UNKNOWN": "Price", "DISCOUNT_OVER_LIMIT": "Price", "DISCOUNT_REASON_REQUIRED": "Price", "DISCOUNT_BELOW_FLOOR": "Price", "DISCOUNT_NOT_ALLOWED": "Price",
         "REASON_QUALITY": "Price", "REASON_REPEATED": "Price", "PAYMENT_TOO_HIGH": "Payment",
         "UNKNOWN_ITEM": "Item", "NO_PRICE": "Item"}


def _code_of(exc):
    import re

    m = re.search(r"\[([A-Z_]+)\]", str(exc))
    return m.group(1) if m else "ERROR"


def _plausible_dt(value):
    try:
        d = get_datetime(cstr(value)[:19]) if value else None
    except Exception:
        return None
    return str(d)[:19] if d and d <= get_datetime(now_datetime()) else None


def _review_draft(entry, profile):
    """Never drop an offline sale (owner rule): save what can be saved as a Draft Sales Invoice for review, with its own
    date and data, outside any shift (is_created_using_pos 0), so nothing is posted to today's ledger or closing.
    Returns the draft's name, or None when even a draft cannot be made (the Sync Issue then keeps the full payload)."""
    sp = "paris_draft_" + frappe.generate_hash(length=8)
    frappe.db.savepoint(sp)
    try:
        when = _plausible_dt(entry.get("offline_created_at"))
        phone = L.normalize_phone(entry.get("customer_phone"))
        customer = profile.customer
        if entry.get("customer") and frappe.db.exists("Customer", entry.get("customer")):
            customer = entry["customer"]
        elif L.valid_phone(phone):
            customer = frappe.db.get_value("Customer", {"paris_mobile": phone}, "name") or customer
        codes = [cstr(x.get("item_code")) for x in entry.get("items") or []]
        prices, promo_then = (_price_at(profile, codes, when) if when else {}), {}
        if prices:
            # D-146: the promotion of the offline day that existed when the sale was made, as the sale itself (review 29 Dec, findings 3, 9)
            prices, promo_then, _t = PROMO.apply(profile, prices, get_datetime(when).date(), as_of=when)
        current, promo_now, _t = PROMO.apply(profile, _prices(profile, codes))
        types = _mode_types(profile)
        from paris_erp import sales_team

        draft_sp = sales_team.draft_people(profile, entry)        # F5: kept when it is this branch's salesperson
        items = []
        for n, x in enumerate(entry.get("items") or []):
            c = cstr(x.get("item_code"))
            price = prices.get(c, current.get(c))
            if price is None or not frappe.db.exists("Item", c):
                continue
            amt = min(abs(flt(x.get("discount_amount"))), price)          # F37: a fixed amount per piece is kept on the draft for review
            pm = (promo_then if c in prices else promo_now).get(c) or {}
            items.append({"item_code": c, "qty": flt(x.get("qty")) or 1, "price_list_rate": price, "rate": price - amt if amt else price,
                          "discount_percentage": 0 if amt else flt(x.get("discount_percentage")), "warehouse": profile.warehouse,
                          "paris_line_note": cstr(x.get("note")).strip() or None,
                          "paris_promotion": pm.get("promotion"), "paris_regular_price": pm.get("regular_price"),
                          "paris_sales_person": draft_sp[n] if n < len(draft_sp) else None})
        if not items:
            frappe.db.rollback(save_point=sp)
            return None
        doc = frappe.get_doc({
            "doctype": SI, "company": profile.company, "customer": customer, "is_pos": 1, "is_created_using_pos": 0,
            "pos_profile": profile.name, "update_stock": 1, "set_posting_time": 1,
            "posting_date": (when or str(now_datetime()))[:10], "posting_time": (when or str(now_datetime()))[11:19],
            "set_warehouse": profile.warehouse, "selling_price_list": profile.selling_price_list, "currency": profile.currency,
            "ignore_pricing_rule": 1, "taxes": [], "items": items, "additional_discount_percentage": flt(entry.get("discount_percentage")),
            "discount_amount": 0 if flt(entry.get("discount_percentage")) else abs(flt(entry.get("discount_amount"))), "apply_discount_on": "Grand Total",
            "account_for_change_amount": profile.account_for_change_amount or _payment_account(_cash_mode(profile, types), profile.company),
            "payments": [{"mode_of_payment": p.get("mode_of_payment"), "amount": flt(p.get("amount")),
                          "account": _payment_account(p.get("mode_of_payment"), profile.company)}
                         for p in entry.get("payments") or [] if p.get("mode_of_payment") in types and p.get("mode_of_payment") != GIFT_CARD_MODE],
            UUID_FIELD: cstr(entry.get("client_uuid")).strip(), "paris_customer_name": cstr(entry.get("customer_name")).strip() or None,
            "paris_customer_phone": cstr(entry.get("customer_phone")).strip()[:40] or None,
            "paris_customer_address": _address(entry),
            "paris_invoice_note": cstr(entry.get("note")).strip() or None, "paris_offline_created_at": when})
        doc.insert()
        return doc.name
    except Exception as e:
        frappe.db.rollback(save_point=sp)
        frappe.local.message_log = []
        frappe.log_error(title="PARIS sync review draft", message=str(e)[:2000])
        return None


def _sync_one(entry):
    if entry.get("kind") == "exchange":        # EXCH-1 (D-130): an offline exchange from the same queue, same client id rules
        from paris_erp import exchange

        return exchange.sync_one(entry)
    uuid = cstr(entry.get("client_uuid")).strip()
    if not uuid:
        return {"client_uuid": None, "status": "refused", "code": "BAD_PAYLOAD", "invoice": None, "issue": None}
    try:
        profile = _profile(entry.get("pos_profile"))
    except PARISPOSError as e:
        frappe.local.message_log = []
        return {"client_uuid": uuid, "status": "refused", "code": _code_of(e), "invoice": None, "issue": None}
    if not cint(entry.get("offline")):
        return {"client_uuid": uuid, "status": "refused", "code": "NOT_OFFLINE", "invoice": None, "issue": None,
                "message": "sync_offline takes only sales made offline; send online sales to submit_invoice"}
    try:
        found = _existing(uuid, profile)
    except PARISPOSError as e:
        frappe.local.message_log = []
        return {"client_uuid": uuid, "status": "refused", "code": _code_of(e), "invoice": None, "issue": None}
    if found:
        if found.docstatus == 1:
            return {"client_uuid": uuid, "status": "duplicate", "invoice": found.name, "code": None, "issue": None}
        issue = frappe.db.get_value("PARIS Sync Issue", {"client_uuid": uuid, "status": "Open"}, ["name", "issue_type", "details"], as_dict=True)
        code = None
        if issue:
            try:
                code = json.loads(issue.details or "{}").get("code")
            except ValueError:
                code = None
        return {"client_uuid": uuid, "status": "review", "invoice": found.name, "issue": issue.name if issue else None, "code": code}
    sp = "paris_sync_" + frappe.generate_hash(length=8)
    frappe.db.savepoint(sp)
    credit = []
    try:
        name = _build_and_submit(entry, profile, offline=True, credit_notes=credit)
    except Exception as e:
        frappe.db.rollback(save_point=sp)
        frappe.local.message_log = []
        code = _code_of(e)
        if code == "DUPLICATE_IN_PROGRESS":
            # Another request is saving the same sale right now: tell the client to send it again (finding 12).
            return {"client_uuid": uuid, "status": "retry", "invoice": None, "code": code, "issue": None}
        draft = _review_draft(entry, profile)
        issue = _issue(uuid, _KIND.get(code, "Error"), str(e), entry, invoice=draft, details={"code": code, "exception": type(e).__name__})
        return {"client_uuid": uuid, "status": "review", "invoice": draft, "code": code, "issue": issue}
    issue, code = None, None
    if credit:
        code = "CREDIT_LIMIT_EXCEEDED"
        issue = _issue(uuid, "credit_limit_exceeded", f"offline credit sale posted: {credit[0]['reason']}", entry,
                       invoice=name, details=dict(credit[0], code=code))
    return {"client_uuid": uuid, "status": "created", "invoice": name, "code": code, "issue": issue}


@frappe.whitelist(methods=["POST"])
def sync_offline(batch: str):
    """Offline sales (each marked offline, with its client_uuid and offline_created_at). Never drops one: anything
    that cannot be posted as it is becomes a Draft + a PARIS Sync Issue for review (owner rule, finding 4)."""
    entries = _json(batch, "batch")
    if not isinstance(entries, list):
        fail("BAD_PAYLOAD", "batch must be a JSON list")
    if len(entries) > 200:
        fail("BAD_PAYLOAD", "at most 200 invoices per batch")
    with cashier_api():        # D-025 #1 (paris_erp.pos_guard)
        results = [_sync_one(e if isinstance(e, dict) else {}) for e in entries]
    # D-145 item 8: a sale that reached the server two hours late alerts the owner and the branch's managers, in a job queued after this
    # request's commit (review 29 Dec, finding 7: a fault there never undoes the sales); only what the alert needs is passed, in order
    rows = [(cstr(e.get("pos_profile")) if isinstance(e, dict) else "", cstr(e.get("offline_created_at"))[:19] if isinstance(e, dict) else "",
             cstr(r.get("status")) if isinstance(r, dict) else "") for e, r in zip(entries, results)]
    if any(st == "created" for _p, _t, st in rows):
        try:
            frappe.enqueue("paris_erp.unsent_alert.late_job", queue="short", rows=rows, user=frappe.session.user, enqueue_after_commit=True)
        except Exception:  # noqa: BLE001  (the alert is not worth a failed sync)
            frappe.log_error(title="paris_erp unsent late arrivals: queue", message=frappe.get_traceback())
    return {"results": results}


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
    if not invoice or not isinstance(invoice, str) or not frappe.db.exists(SI, invoice):
        fail("BAD_PAYLOAD", f"invoice {invoice} does not exist")
    profile = frappe.db.get_value(SI, invoice, "pos_profile")
    if profile:
        _profile(profile)            # the caller must be a cashier of that sale's POS Profile (before any read)
    if not frappe.has_permission(SI, "read", invoice):
        frappe.local.message_log = []
        fail("PERMISSION", f"no access to invoice {invoice}")
    return _queue_whatsapp(invoice)
