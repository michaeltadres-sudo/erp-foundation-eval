"""OWNER LAB (D-074) fake-data seed. Runs INSIDE the ERPNext backend container with the bench's Python, as the bench (the server operator's path):

    cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/lab_seed.py /tmp/lab_users.json

Everything it makes is FAKE and named TEST / LAB: company TEST PARIS GROUP (made by scripts/erpnext_setup.sh), three branches, the activities PARIS and DONNA,
300 clothing variants with colours, sizes, barcodes, buying and selling prices, TEST suppliers and customers, opening stock bought through Purchase Receipts and
Purchase Invoices (no Stock Reconciliation; negative stock stays off), about 30 days of POS sales, returns and transfers between branches, one user per role.
Nothing here talks to any PARIS system, to ETA, or to any paid service. ERPNext core is not changed: only documents are made, through ERPNext's own controllers.

Order (each step is skipped when its result is already there, so a second run continues where a first one stopped):
  masters -> items and prices -> users -> POS profiles -> purchases -> 30 days of history -> settings (setup load mode off, owner designated) -> fingerprint
The access guard mode (enforce) is switched on afterwards from the bench by lab/lab_up.sh, with paris_erp.access_control.set_mode, the documented path.

History: the PARIS cashier API always posts on today's date, so the 30 past days cannot be made through it. Past sales are made here, on the server, in the
shape the cashier API's own review drafts use (is_pos 1, the branch's POS Profile, set_posting_time 1), as the branch's cashier (owner field), inside
paris_erp.pos_guard.cashier_api() - the marker the cashier API sets for its own code path. They are tagged in `remarks` with LAB_TAG. Every sale made in the lab
from now on goes through the real cashier screen and all its checks."""
import datetime
import hashlib
import json
import os
import random
import sys

import frappe

LAB_TAG = "LAB FAKE HISTORY"
COMPANY, ABBR = "TEST PARIS GROUP", "TPG"
SELL_PL, BUY_PL = "TEST LAB Selling", "TEST LAB Buying"
WALK_IN = "TEST Walk-in Customer"
DAYS = 30
RNG = random.Random(20261210)          # deterministic: the same fake data on every build

BRANCHES = [  # code, warehouse, POS profile, activity, branch label
    ("BR1", "TEST-WH-BR1", "TEST BR1 PARIS Downtown", "PARIS", "TEST PARIS Downtown"),
    ("BR2", "TEST-WH-BR2", "TEST BR2 PARIS Mall", "PARIS", "TEST PARIS Mall"),
    ("BR3", "TEST-WH-BR3", "TEST BR3 DONNA City", "DONNA", "TEST DONNA City"),
]
COLOURS = [("Black", "BLK"), ("White", "WHT"), ("Navy", "NVY"), ("Red", "RED"), ("Beige", "BEG")]
SIZES = [("S", "S"), ("M", "M"), ("L", "L"), ("XL", "XL")]
GROUPS = ["TEST Dresses", "TEST Blouses", "TEST Pants", "TEST Jackets", "TEST Skirts"]
SUPPLIERS = ["TEST Supplier Cairo Textiles", "TEST Supplier Alex Garments", "TEST Supplier Delta Knitwear", "TEST Supplier Giza Denim"]
CUSTOMERS = 20

# role sets per lab user (the key is the role name used in lab_users.json)
ROLES = {
    "owner": ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "Purchase Manager", "Purchase Master Manager",
              "Item Manager", "PARIS Owner"],
    "manager_br1": ["PARIS Branch Manager", "PARIS Cashier"],
    "cashier_br1": ["PARIS Cashier"],
    "cashier_br2": ["PARIS Cashier"],
    "cashier_br3": ["PARIS Cashier"],
    "accountant": ["Accounts User"],
    "stock": ["Stock User"],
}
NAMES = {"owner": ("LAB", "Owner"), "manager_br1": ("LAB", "Manager BR1"), "cashier_br1": ("LAB", "Cashier BR1"), "cashier_br2": ("LAB", "Cashier BR2"),
         "cashier_br3": ("LAB", "Cashier BR3"), "accountant": ("LAB", "Accountant"), "stock": ("LAB", "Stock Keeper")}
PROFILE_USERS = {"BR1": ["cashier_br1", "manager_br1"], "BR2": ["cashier_br2"], "BR3": ["cashier_br3"]}


def say(msg):
    print(f"[lab_seed] {msg}", flush=True)


def wh(code):
    return f"{code} - {ABBR}"


def ean13(body12):
    s = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(body12))
    return body12 + str((10 - s % 10) % 10)


def ensure(doctype, name, doc):
    if frappe.db.exists(doctype, name):
        return frappe.get_doc(doctype, name)
    d = frappe.get_doc(dict(doc, doctype=doctype))
    d.insert(ignore_permissions=True)
    return d


def leaf(doctype, parent_field):
    return frappe.get_all(doctype, filters={"is_group": 0}, pluck="name", order_by="creation asc", limit=1)[0]


def account(name, parent_like, account_type=None, root=None):
    full = f"{name} - {ABBR}"
    if frappe.db.exists("Account", full):
        return full
    parent = frappe.db.get_value("Account", {"company": COMPANY, "is_group": 1, "account_name": parent_like}, "name") \
        or frappe.db.get_value("Account", {"company": COMPANY, "is_group": 1, "root_type": root}, "name")
    d = {"doctype": "Account", "account_name": name, "parent_account": parent, "company": COMPANY}
    if account_type:
        d["account_type"] = account_type
    frappe.get_doc(d).insert(ignore_permissions=True)
    return full


def mop_account(mop):
    return frappe.db.get_value("Mode of Payment Account", {"parent": mop, "company": COMPANY}, "default_account")


# ------------------------------------------------------------------------------------------------------------------------------ masters
def masters():
    comp = frappe.get_doc("Company", COMPANY)
    root_cc = frappe.db.get_value("Cost Center", {"company": COMPANY, "is_group": 1, "parent_cost_center": ["in", ["", None]]}, "name")
    for act in ("PARIS", "DONNA"):
        ensure("Cost Center", f"TEST {act} - {ABBR}", {"cost_center_name": f"TEST {act}", "parent_cost_center": root_cc, "company": COMPANY, "is_group": 0})
        ensure("Brand", f"TEST {act}", {"brand": f"TEST {act}", "description": f"Activity {act} (fake, Owner Lab)"})
    for g in GROUPS:
        ensure("Item Group", g, {"item_group_name": g, "parent_item_group": "All Item Groups", "is_group": 0})
    ensure("Item Attribute", "TEST Colour", {"attribute_name": "TEST Colour", "item_attribute_values": [{"attribute_value": c, "abbr": a} for c, a in COLOURS]})
    ensure("Item Attribute", "TEST Size", {"attribute_name": "TEST Size", "item_attribute_values": [{"attribute_value": s, "abbr": a} for s, a in SIZES]})
    for _code, w, _p, _a, label in BRANCHES:
        ensure("Warehouse", wh(w), {"warehouse_name": w, "company": COMPANY})
    ensure("Price List", SELL_PL, {"price_list_name": SELL_PL, "selling": 1, "buying": 0, "currency": "EGP", "enabled": 1})
    ensure("Price List", BUY_PL, {"price_list_name": BUY_PL, "selling": 0, "buying": 1, "currency": "EGP", "enabled": 1})
    sg = leaf("Supplier Group", "supplier_group")
    for s in SUPPLIERS:
        ensure("Supplier", s, {"supplier_name": s, "supplier_group": sg, "supplier_type": "Company", "country": "Egypt"})
    cg, terr = leaf("Customer Group", "customer_group"), leaf("Territory", "territory")
    # payments
    cash_acc = frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": COMPANY}, "name")
    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == COMPANY for a in cash.accounts):
        cash.append("accounts", {"company": COMPANY, "default_account": cash_acc})
        cash.save(ignore_permissions=True)
    if not frappe.db.exists("Mode of Payment", "TEST Card"):
        card_acc = account("TEST Card Clearing", frappe.db.get_value("Account", {"account_type": "Bank", "is_group": 1, "company": COMPANY}, "account_name"), "Bank", "Asset")
        frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": "TEST Card", "type": "Bank",
                        "accounts": [{"company": COMPANY, "default_account": card_acc}]}).insert(ignore_permissions=True)
    if not frappe.db.exists("Mode of Payment", "Gift Card"):
        gc = account("TEST Gift Card Liability", "Current Liabilities", "Bank", "Liability")
        frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": "Gift Card", "type": "General",
                        "accounts": [{"company": COMPANY, "default_account": gc}]}).insert(ignore_permissions=True)
    moves = account("TEST Cash In Out", "Indirect Expenses", None, "Expense")
    diff = account("TEST Cash Difference", "Indirect Expenses", None, "Expense")
    loy_exp = account("TEST Loyalty Expense", "Indirect Expenses", None, "Expense")
    if comp.get("paris_cash_move_account") != moves or comp.get("paris_cash_difference_account") != diff:
        comp.paris_cash_move_account, comp.paris_cash_difference_account = moves, diff
        comp.save(ignore_permissions=True)
    for name, direction in (("TEST Shop supplies", "Out"), ("TEST Cleaning", "Out"), ("TEST Change float", "In")):
        ensure("PARIS Cash Move Reason", name, {"reason_name": name, "company": COMPANY, "account": moves, "direction": direction, "enabled": 1})
    start = (datetime.date.today() - datetime.timedelta(days=DAYS + 10)).isoformat()
    ensure("Loyalty Program", "TEST Loyalty", {"loyalty_program_name": "TEST Loyalty", "loyalty_program_type": "Single Tier Program", "from_date": start,
                                               "company": COMPANY, "conversion_factor": 1, "expense_account": loy_exp, "cost_center": comp.cost_center,
                                               "collection_rules": [{"tier_name": "TEST Base", "min_spent": 0, "collection_factor": 10}]})
    if not frappe.db.exists("Customer", {"customer_name": WALK_IN}):
        frappe.get_doc({"doctype": "Customer", "customer_name": WALK_IN, "customer_type": "Individual", "customer_group": cg,
                        "territory": terr}).insert(ignore_permissions=True)
    first = ["Mona", "Sara", "Nour", "Heba", "Dina", "Rana", "Yara", "Laila", "Hana", "Salma", "Aya", "Mariam", "Farida", "Reem", "Nada", "Jana", "Malak", "Lina",
             "Habiba", "Tasneem"]
    for i in range(1, CUSTOMERS + 1):
        nm = f"TEST Customer {i:02d} {first[i - 1]}"
        if not frappe.db.exists("Customer", {"customer_name": nm}):
            d = {"doctype": "Customer", "customer_name": nm, "customer_type": "Individual", "customer_group": cg, "territory": terr,
                 "paris_mobile": f"0109999{i:04d}"}
            if i <= 8:
                d["loyalty_program"] = "TEST Loyalty"
            if i in (19, 20):
                d["credit_limits"] = [{"company": COMPANY, "credit_limit": 2000}]
            frappe.get_doc(d).insert(ignore_permissions=True)
    frappe.db.commit()
    say("masters ready")


# ------------------------------------------------------------------------------------------------------------------------------ items
def models():
    """25 models: 15 of the activity PARIS, 10 of DONNA; each in 3 colours x 4 sizes = 12 variants -> 300 variants."""
    out = []
    kinds = {"TEST Dresses": "Dress", "TEST Blouses": "Blouse", "TEST Pants": "Pants", "TEST Jackets": "Jacket", "TEST Skirts": "Skirt"}
    for act, prefix, n in (("PARIS", "P", 15), ("DONNA", "D", 10)):
        for i in range(1, n + 1):
            group = GROUPS[(i - 1) % len(GROUPS)]
            retail = {"TEST Dresses": 650, "TEST Blouses": 320, "TEST Pants": 420, "TEST Jackets": 890, "TEST Skirts": 380}[group] + 10 * RNG.randint(0, 12)
            colours = RNG.sample(COLOURS, 3)
            out.append({"code": f"TEST-{prefix}{i:02d}", "name": f"TEST {act} {kinds[group]} {i:02d}", "activity": act, "group": group,
                        "retail": retail, "cost": round(retail * RNG.uniform(0.42, 0.55)), "colours": colours, "n": (1 if act == "PARIS" else 2) * 100 + i})
    return out


def lab_season():
    """paris-lab merge (D-079 / F1): every purchase line needs a season, so the lab items carry one: the current fake winter season of the lab,
    created through the normal master (Winter <year>, from 400 days back to 400 days ahead so the fake history fits in it)."""
    if not frappe.db.exists("DocType", "PARIS Season"):
        return None
    y = frappe.utils.getdate(frappe.utils.today()).year
    n = f"Winter {y}"
    if not frappe.db.exists("PARIS Season", n):
        frappe.get_doc({"doctype": "PARIS Season", "season_type": "Winter", "year": y, "season_name": n, "enabled": 1,
                        "start_date": str(frappe.utils.add_days(frappe.utils.today(), -400)),
                        "end_date": str(frappe.utils.add_days(frappe.utils.today(), 400))}).insert(ignore_permissions=True)
    return n


def items(ms):
    from erpnext.controllers.item_variant import create_variant

    season = lab_season()
    made = 0
    for m in ms:
        if not frappe.db.exists("Item", m["code"]):
            frappe.get_doc({"doctype": "Item", "item_code": m["code"], "item_name": m["name"], "item_group": m["group"], "brand": f"TEST {m['activity']}",
                            "stock_uom": "Nos", "is_stock_item": 1, "has_variants": 1, "variant_based_on": "Item Attribute", "include_item_in_manufacturing": 0,
                            "description": f"{m['name']} - activity {m['activity']} (fake, Owner Lab)", "standard_rate": m["retail"],
                            "attributes": [{"attribute": "TEST Colour"}, {"attribute": "TEST Size"}],
                            **({"paris_season": season} if season else {})}).insert(ignore_permissions=True)
        for ci, (colour, cab) in enumerate(m["colours"]):
            for si, (size, sab) in enumerate(SIZES):
                code = f"{m['code']}-{cab}-{sab}"
                m.setdefault("variants", []).append(code)
                if frappe.db.exists("Item", code):
                    continue
                v = create_variant(m["code"], {"TEST Colour": colour, "TEST Size": size})
                v.item_code = code
                v.item_name = f"{m['name']} {colour} {size}"
                v.brand = f"TEST {m['activity']}"
                v.append("barcodes", {"barcode": ean13(f"29{m['n']:04d}{COLOURS.index((colour, cab)):02d}{si:02d}00"), "barcode_type": "EAN"})
                if season:
                    v.paris_season = season
                v.insert(ignore_permissions=True)
                made += 1
        frappe.db.commit()
    if season:
        for m in ms:
            for code in [m["code"]] + m.get("variants", []):
                if not frappe.db.get_value("Item", code, "paris_season"):
                    frappe.db.set_value("Item", code, "paris_season", season, update_modified=False)
        frappe.db.commit()
    # prices: one selling price per variant (the model's retail price), one buying price (the model's cost)
    for m in ms:
        for code in m["variants"]:
            for pl, rate in ((SELL_PL, m["retail"]), (BUY_PL, m["cost"])):
                if not frappe.db.exists("Item Price", {"item_code": code, "price_list": pl}):
                    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": pl, "price_list_rate": rate}).insert(ignore_permissions=True)
    frappe.db.commit()
    say(f"items ready: {len(ms)} models, {sum(len(m['variants']) for m in ms)} variants ({made} new), selling + buying prices")


# ------------------------------------------------------------------------------------------------------------------------------ users and POS profiles
def users(creds):
    from frappe.utils.password import update_password

    for key, roles in ROLES.items():
        email = creds[key]["user"]
        if not frappe.db.exists("User", email):
            first, last = NAMES[key]
            frappe.get_doc({"doctype": "User", "email": email, "first_name": first, "last_name": last, "send_welcome_email": 0, "user_type": "System User",
                            "language": "en", "time_zone": "Africa/Cairo", "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True)
        update_password(email, creds[key]["password"], logout_all_sessions=True)
    # the setup wizard's own account (scripts/erpnext_setup.sh, a random password nobody keeps) is not a lab user: disabled
    for name in frappe.get_all("User", filters={"name": ["not in", ["Administrator", "Guest"] + [c["user"] for c in creds.values()]], "enabled": 1}, pluck="name"):
        frappe.db.set_value("User", name, "enabled", 0)
    frappe.db.commit()
    say(f"users ready: {', '.join(ROLES)}")


def profiles(creds):
    comp = frappe.get_doc("Company", COMPANY)
    cash_acc = mop_account("Cash")
    for code, w, prof, act, _label in BRANCHES:
        if not frappe.db.exists("POS Profile", prof):
            d = frappe.get_doc({"doctype": "POS Profile", "__newname": prof, "company": COMPANY, "customer": WALK_IN, "warehouse": wh(w), "currency": "EGP",
                                "selling_price_list": SELL_PL, "write_off_account": comp.write_off_account, "write_off_cost_center": f"TEST {act} - {ABBR}",
                                "cost_center": f"TEST {act} - {ABBR}", "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1,
                                "allow_partial_payment": 1, "account_for_change_amount": cash_acc, "paris_max_discount_percent": 15,
                                "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                                             {"mode_of_payment": "Gift Card", "default": 0}],
                                "applicable_for_users": [{"user": creds[k]["user"], "default": 1} for k in PROFILE_USERS[code]]})
            d.paris_limit_change_reason = f"Owner Lab setup of the fake branch {code} ({act}): cashier discount limit 15 percent"
            d.insert(ignore_permissions=True, set_name=prof)
    frappe.db.commit()
    say("POS profiles ready: " + ", ".join(b[2] for b in BRANCHES))


# ------------------------------------------------------------------------------------------------------------------------------ the «fast» invoice (24 Dec 2026)
# Fake ways to pay for the lab only (design paris-erp/invoice-design.md): a wallet and InstaPay, each with its own clearing account, so the day's
# closing can be matched (F9 already reads Bank, InstaPay, Wallet and Cash statements). The shops' real wallets, accounts and numbers are set
# before opening, never in this repo.
EXTRA_MODES = (("TEST Wallet", "TEST Wallet Clearing"), ("TEST InstaPay", "TEST InstaPay Clearing"))


def payment_modes():
    """Each fake way and its account, then added to every lab POS Profile that does not have it yet (also a lab made before this)."""
    bank_group = frappe.db.get_value("Account", {"account_type": "Bank", "is_group": 1, "company": COMPANY}, "account_name")
    for mop, acc_name in EXTRA_MODES:
        if not frappe.db.exists("Mode of Payment", mop):
            acc = account(acc_name, bank_group, "Bank", "Asset")
            frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": mop, "type": "Bank",
                            "accounts": [{"company": COMPANY, "default_account": acc}]}).insert(ignore_permissions=True)
    for _code, _w, prof, _act, _label in BRANCHES:
        if not frappe.db.exists("POS Profile", prof):
            continue
        d = frappe.get_doc("POS Profile", prof)
        have = {p.mode_of_payment for p in d.payments}
        added = [mop for mop, _a in EXTRA_MODES if mop not in have]
        for mop in added:
            d.append("payments", {"mode_of_payment": mop, "default": 0})
        if added:
            d.paris_limit_change_reason = f"Owner Lab: the fake ways to pay {', '.join(added)} for the fast invoice"
            d.save(ignore_permissions=True)
    frappe.db.commit()
    say("payment ways ready: Cash, TEST Card, Gift Card, " + ", ".join(m for m, _a in EXTRA_MODES))


def payment_labels():
    """Our own Arabic name of each fake way (Mode of Payment.paris_label_ar, review of the invoice item 1): clearly TEST, and all different,
    so the lab shows the label winning over the guess. The shops' real ways get their names before opening."""
    labels = {"TEST Card": "فيزا تجربة", "TEST Wallet": "محفظة تجربة", "TEST InstaPay": "إنستاباي تجربة"}
    if not frappe.get_meta("Mode of Payment").has_field("paris_label_ar"):
        say("payment labels skipped: the field is not installed yet")
        return
    for mop, ar in labels.items():
        if frappe.db.exists("Mode of Payment", mop) and frappe.db.get_value("Mode of Payment", mop, "paris_label_ar") != ar:
            frappe.db.set_value("Mode of Payment", mop, "paris_label_ar", ar)
    frappe.db.commit()
    say("payment labels set: " + ", ".join(labels))


def legal_settings():
    """The legal line of the customer's copy (decided 24 Dec 2026) with clearly invented values: the lab company's tax registration number and
    commercial register, each branch's address and a phone that nobody can own (000-...). Before opening: the real ones from the accountant."""
    comp = frappe.get_doc("Company", COMPANY)
    want = {"tax_id": "TEST-000-000-000", "paris_commercial_register": "TEST-CR-00000"}
    if comp.meta.has_field("paris_commercial_register") and any(comp.get(k) != v for k, v in want.items()):
        comp.update(want)
        comp.save(ignore_permissions=True)
    for i, (code, w, _prof, _act, label) in enumerate(BRANCHES, start=1):
        d = frappe.get_doc("Warehouse", wh(w))
        vals = {"address_line_1": f"TEST عنوان تجريبي لفرع {code} ({label})", "city": "TEST مدينة تجريبية", "phone_no": f"000-0000-{i:03d}"}
        if any(d.get(k) != v for k, v in vals.items()):
            d.update(vals)
            d.save(ignore_permissions=True)
    frappe.db.commit()
    say("legal line set with invented TEST values")


# ------------------------------------------------------------------------------------------------------------------------------ purchases (opening stock)
def day(offset):
    return (datetime.date.today() - datetime.timedelta(days=offset)).isoformat()


def purchase(supplier, warehouse, lines, posting, pay=True, cost_center=None):
    """A Purchase Receipt (stock in), the Purchase Invoice made from it, and - when `pay` - a Payment Entry. Returns the receipt's name."""
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

    pr = frappe.get_doc({"doctype": "Purchase Receipt", "company": COMPANY, "supplier": supplier, "posting_date": posting, "posting_time": "10:00:00",
                         "set_posting_time": 1, "set_warehouse": warehouse, "buying_price_list": BUY_PL, "currency": "EGP",
                         "remarks": f"{LAB_TAG}: goods received from a fake supplier",
                         "items": [{"item_code": c, "qty": q, "rate": r, "warehouse": warehouse, "cost_center": cost_center} for c, q, r in lines]})
    pr.insert(ignore_permissions=True)
    pr.submit()
    pi = make_purchase_invoice(pr.name)
    pi.set_posting_time = 1
    pi.posting_date = posting
    pi.bill_no = f"TEST-BILL-{pr.name[-5:]}"
    pi.bill_date = posting
    pi.remarks = f"{LAB_TAG}: supplier invoice (fake)"
    pi.insert(ignore_permissions=True)
    pi.submit()
    if pay:
        pe = get_payment_entry("Purchase Invoice", pi.name)
        pe.posting_date = posting
        pe.reference_no, pe.reference_date = f"TEST-PAY-{pi.name[-5:]}", posting
        pe.mode_of_payment = "Cash"
        pe.paid_from = mop_account("Cash")
        pe.remarks = f"{LAB_TAG}: supplier paid in cash (fake)"
        pe.insert(ignore_permissions=True)
        pe.submit()
    return pr.name


def opening_stock(ms):
    if frappe.db.exists("Purchase Receipt", {"remarks": ["like", f"{LAB_TAG}%"], "docstatus": 1}):
        say("opening purchases already there")
        return
    costs = {code: m["cost"] for m in ms for code in m["variants"]}
    n = 0
    for code, w, _p, act, _l in BRANCHES:
        mine = [m for m in ms if m["activity"] == act]
        for si, sup in enumerate(SUPPLIERS[:3] if act == "PARIS" else SUPPLIERS[2:]):
            lines = []
            for m in mine[si::3 if act == "PARIS" else 2]:
                for v in m["variants"]:
                    lines.append((v, RNG.randint(4, 7), costs[v]))
            if lines:
                purchase(sup, wh(w), lines, day(DAYS + 5), pay=(si != 1), cost_center=f"TEST {act} - {ABBR}")
                n += 1
        frappe.db.commit()
    say(f"opening stock bought: {n} purchase receipts + invoices")


# ------------------------------------------------------------------------------------------------------------------------------ 30 days of history
def stock_map():
    rows = frappe.get_all("Bin", filters={"warehouse": ["in", [wh(b[1]) for b in BRANCHES]]}, fields=["item_code", "warehouse", "actual_qty"])
    return {(r.warehouse, r.item_code): r.actual_qty for r in rows}


def sale(branch, cashier, posting, ptime, lines, customer, pay_card, disc):
    from paris_erp.pos_guard import cashier_api

    _code, w, prof, act, _l = branch
    total = sum(q * r for _c, q, r in lines)
    net = round(total * (1 - disc / 100.0), 2)
    pays = [{"mode_of_payment": "TEST Card" if pay_card else "Cash", "amount": net, "account": mop_account("TEST Card" if pay_card else "Cash")}]
    si = frappe.get_doc({"doctype": "Sales Invoice", "company": COMPANY, "customer": customer, "is_pos": 1, "is_created_using_pos": 0, "pos_profile": prof,
                         "update_stock": 1, "set_posting_time": 1, "posting_date": posting, "posting_time": ptime, "set_warehouse": wh(w),
                         "selling_price_list": SELL_PL, "currency": "EGP", "ignore_pricing_rule": 1, "cost_center": f"TEST {act} - {ABBR}", "disable_rounded_total": 1,
                         "account_for_change_amount": mop_account("Cash"), "additional_discount_percentage": disc, "apply_discount_on": "Grand Total",
                         "remarks": f"{LAB_TAG}: sale of {posting}", "owner": cashier,
                         "items": [{"item_code": c, "qty": q, "price_list_rate": r, "rate": r, "warehouse": wh(w), "cost_center": f"TEST {act} - {ABBR}"}
                                   for c, q, r in lines],
                         "payments": pays})
    with cashier_api():
        si.insert(ignore_permissions=True)
        if abs(si.payments[0].amount - si.grand_total) > 0.001:
            si.payments[0].amount = si.grand_total
            si.save(ignore_permissions=True)
        si.submit()
    return si


def sale_return(si, posting, owner, qty_rows):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
    from paris_erp.pos_guard import cashier_api

    ret = make_sales_return(si.name)
    ret.set_posting_time = 1
    ret.posting_date, ret.posting_time = posting, "23:15:00"
    ret.owner = owner
    ret.remarks = f"{LAB_TAG}: return of {si.name}"
    keep = []
    for row in ret.items:
        if row.item_code in qty_rows:
            row.qty = -abs(qty_rows[row.item_code])
            keep.append(row)
    ret.items = keep
    ret.calculate_taxes_and_totals()
    ret.payments = ret.payments[:1]
    ret.payments[0].amount = ret.grand_total
    with cashier_api():
        ret.insert(ignore_permissions=True)
        if abs(ret.payments[0].amount - ret.grand_total) > 0.001:
            ret.payments[0].amount = ret.grand_total
            ret.save(ignore_permissions=True)
        ret.submit()
    return ret


def transfer(src, dst, lines, posting, owner):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "company": COMPANY,
                         "set_posting_time": 1, "posting_date": posting, "posting_time": "09:30:00", "from_warehouse": wh(src), "to_warehouse": wh(dst),
                         "remarks": f"{LAB_TAG}: transfer {src} -> {dst}", "owner": owner,
                         "items": [{"item_code": c, "qty": q, "s_warehouse": wh(src), "t_warehouse": wh(dst)} for c, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se


def history(ms, creds):
    if frappe.db.exists("Sales Invoice", {"remarks": ["like", f"{LAB_TAG}%"], "docstatus": 1}):
        say("history already there")
        return
    price = {code: m["retail"] for m in ms for code in m["variants"]}
    stock = stock_map()
    customers = frappe.get_all("Customer", filters={"customer_name": ["like", "TEST Customer %"]}, pluck="name", order_by="name asc")
    walk_in = frappe.db.get_value("Customer", {"customer_name": WALK_IN}, "name")
    cashier = {"BR1": creds["cashier_br1"]["user"], "BR2": creds["cashier_br2"]["user"], "BR3": creds["cashier_br3"]["user"]}
    count = {"sales": 0, "returns": 0, "transfers": 0, "purchases": 0}
    for off in range(DAYS, 0, -1):
        posting = day(off)
        dow = (datetime.date.today() - datetime.timedelta(days=off)).weekday()
        if off in (21, 14, 7):               # a weekly transfer from the busier branch to the other PARIS branch, and a restock purchase
            src, dst = ("TEST-WH-BR1", "TEST-WH-BR2") if off != 14 else ("TEST-WH-BR2", "TEST-WH-BR1")
            avail = [c for (w_, c), q in stock.items() if w_ == wh(src) and q >= 3]
            lines = [(c, 2) for c in RNG.sample(avail, min(6, len(avail)))]
            if lines:
                transfer(src, dst, lines, posting, creds["owner"]["user"])
                for c, q in lines:
                    stock[(wh(src), c)] -= q
                    stock[(wh(dst), c)] = stock.get((wh(dst), c), 0) + q
                count["transfers"] += 1
            act = "DONNA" if off == 14 else "PARIS"
            w = "TEST-WH-BR3" if act == "DONNA" else "TEST-WH-BR1"
            low = sorted([c for m in ms if m["activity"] == act for c in m["variants"]], key=lambda c: stock.get((wh(w), c), 0))[:10]
            cost = {code: m["cost"] for m in ms for code in m["variants"]}
            purchase(SUPPLIERS[3] if act == "DONNA" else SUPPLIERS[0], wh(w), [(c, 4, cost[c]) for c in low], posting, pay=(off != 7),
                     cost_center=f"TEST {act} - {ABBR}")
            for c in low:
                stock[(wh(w), c)] = stock.get((wh(w), c), 0) + 4
            count["purchases"] += 1
        for branch in BRANCHES:
            code, w = branch[0], branch[1]
            base = {"BR1": 9, "BR2": 7, "BR3": 5}[code] + (3 if dow in (3, 4) else 0)       # Thursday / Friday are busier
            made = []
            for k in range(RNG.randint(base - 2, base + 2)):
                avail = [c for (w_, c), q in stock.items() if w_ == wh(w) and q > 0]
                if not avail:
                    break
                picks = RNG.sample(avail, min(len(avail), RNG.choice((1, 1, 1, 2, 2, 3))))
                lines = [(c, 1, price[c]) for c in picks]
                named = RNG.random() < 0.35
                cust = RNG.choice(customers) if named else walk_in
                disc = RNG.choice((0, 0, 0, 0, 5, 10)) if named else 0
                hh = 11 + int(k * 10 / max(base, 1))
                si = sale(branch, cashier[code], posting, f"{min(hh, 21):02d}:{RNG.randint(0, 59):02d}:00", lines, cust, RNG.random() < 0.3, disc)
                for c, q, _r in lines:
                    stock[(wh(w), c)] -= q
                made.append((si, lines))
                count["sales"] += 1
            if made and RNG.random() < 0.45:     # a return on some days: one piece of one of the day's sales
                si, lines = RNG.choice(made)
                c = lines[0][0]
                sale_return(si, posting, cashier[code], {c: 1})
                stock[(wh(w), c)] += 1
                count["returns"] += 1
        frappe.db.commit()
        if off % 5 == 0:
            say(f"history: day -{off} done ({count})")
    say(f"history ready: {count}")


LAB_USERS = {"cashier_br1": "lab.cashier.br1@test.example", "cashier_br2": "lab.cashier.br2@test.example", "cashier_br3": "lab.cashier.br3@test.example"}
TOPUP_MAX_DAYS = 60


def is_lab_site():
    """Only the Owner Lab and the trial copy (both built by lab/lab_up.sh): the fake company, the lab owner designated, the lab's own history."""
    from paris_erp.owner import owner_account

    return (frappe.db.exists("Company", COMPANY) and owner_account() == "lab.owner@test.example"
            and bool(frappe.db.exists("Sales Invoice", {"remarks": ["like", f"{LAB_TAG}%"], "docstatus": 1})))


def topup():
    """TRIAL (24 Dec): fake sales from the day after the last fake day up to YESTERDAY, in the shape of history() (same tag, same branches and
    cashiers), so last week's comparison and the daily report of past days have data. Never for today (review of f2c11d2 L1: whoever sells
    today as a lab cashier, the owner trying the BR1 cashier included, sees only his own sales of today, never made-up ones of the same cashier
    and day). Never twice for one day (a day that already has a sale with the tag is skipped), never on another site (is_lab_site), and nothing
    is changed or removed: sales entered by hand stay as they are. Each day's sales are deterministic (seeded by the date). At most
    TOPUP_MAX_DAYS days in one run."""
    from paris_erp import clock

    if not is_lab_site():
        raise SystemExit("REFUSED: this is not the Owner Lab or the trial copy (fake company, lab owner and lab history not all found)")
    today = clock.today()
    last = frappe.db.sql("select max(posting_date) from `tabSales Invoice` where docstatus = 1 and remarks like %s", (f"{LAB_TAG}%",))[0][0]
    start = max(frappe.utils.getdate(last) + datetime.timedelta(days=1), today - datetime.timedelta(days=TOPUP_MAX_DAYS))
    back = os.environ.get("LAB_TOPUP_FROM_DAYS_AGO")          # only the lab check: start earlier, to prove that a day with its sales is skipped
    if back and back.isdigit() and int(back) <= TOPUP_MAX_DAYS:
        start = today - datetime.timedelta(days=int(back))
    price = {r.item_code: r.price_list_rate for r in frappe.get_all("Item Price", filters={"price_list": SELL_PL}, fields=["item_code", "price_list_rate"])}
    stock = stock_map()
    customers = frappe.get_all("Customer", filters={"customer_name": ["like", "TEST Customer %"]}, pluck="name", order_by="name asc")
    walk_in = frappe.db.get_value("Customer", {"customer_name": WALK_IN}, "name")
    cashier = {"BR1": LAB_USERS["cashier_br1"], "BR2": LAB_USERS["cashier_br2"], "BR3": LAB_USERS["cashier_br3"]}
    count = {"days": 0, "sales": 0, "returns": 0, "skipped": 0}
    d = start
    while d < today:                     # up to yesterday only (L1)
        posting = d.isoformat()
        if frappe.db.exists("Sales Invoice", {"remarks": f"{LAB_TAG}: sale of {posting}", "docstatus": 1}):
            count["skipped"] += 1
            d += datetime.timedelta(days=1)
            continue
        rng = random.Random(f"topup {posting}")
        for branch in BRANCHES:
            code, w = branch[0], branch[1]
            base = {"BR1": 9, "BR2": 7, "BR3": 5}[code] + (3 if d.weekday() in (3, 4) else 0)
            made = []
            for k in range(rng.randint(base - 2, base + 2)):
                avail = sorted(c for (w_, c), q in stock.items() if w_ == wh(w) and q > 0 and price.get(c))
                if not avail:
                    break
                picks = rng.sample(avail, min(len(avail), rng.choice((1, 1, 1, 2, 2, 3))))
                lines = [(c, 1, price[c]) for c in picks]
                named = rng.random() < 0.35
                cust = rng.choice(customers) if (named and customers) else walk_in
                disc = rng.choice((0, 0, 0, 0, 5, 10)) if named else 0
                hh = 11 + int(k * 10 / max(base, 1))
                si = sale(branch, cashier[code], posting, f"{min(hh, 21):02d}:{rng.randint(0, 59):02d}:00", lines, cust, rng.random() < 0.3, disc)
                for c, q, _r in lines:
                    stock[(wh(w), c)] -= q
                made.append((si, lines))
                count["sales"] += 1
            if made and rng.random() < 0.45:
                si, lines = rng.choice(made)
                sale_return(si, posting, cashier[code], {lines[0][0]: 1})
                stock[(wh(w), lines[0][0])] += 1
                count["returns"] += 1
        frappe.db.commit()
        count["days"] += 1
        d += datetime.timedelta(days=1)
    say(f"topup done: {count}")
    print("LAB_TOPUP " + json.dumps(count, sort_keys=True), flush=True)


# ------------------------------------------------------------------------------------------------------------------------------ settings and the owner
def settings(creds):
    """While no owner is designated, Administrator (the bench) is the owner (D-033): the initial setup load mode is switched off with a reason, then the lab
    owner is designated. A TOTP secret is made for him (his authenticator app needs it for the passkey registration, D-058)."""
    s = frappe.get_doc("PARIS Settings")
    owner = creds["owner"]["user"]
    if s.get("setup_load_mode"):
        s.setup_load_mode = 0
        s.limit_change_reason = "Owner Lab: the fake initial data load is finished; the setup load mode is switched off"
        s.save(ignore_permissions=True)
        frappe.db.commit()
        s = frappe.get_doc("PARIS Settings")
    if s.get("owner_account") != owner:
        s.owner_account = owner
        s.limit_change_reason = "Owner Lab: the fake owner account is the designated owner of this lab"
        s.save(ignore_permissions=True)
        frappe.db.commit()
    from frappe.twofactor import get_otpsecret_for_

    secret = get_otpsecret_for_(owner)
    frappe.db.commit()
    say("setup load mode off; lab owner designated")
    return secret


def fingerprint():
    """Counts that describe the clean lab state (compared after a reset)."""
    q = lambda sql: frappe.db.sql(sql)[0][0]  # noqa: E731
    return {
        "items_variants": q("select count(*) from tabItem where variant_of like 'TEST-%%'"),
        "sales_invoices": q("select count(*) from `tabSales Invoice` where docstatus=1 and is_return=0"),
        "returns": q("select count(*) from `tabSales Invoice` where docstatus=1 and is_return=1"),
        "purchase_receipts": q("select count(*) from `tabPurchase Receipt` where docstatus=1"),
        "purchase_invoices": q("select count(*) from `tabPurchase Invoice` where docstatus=1"),
        "transfers": q("select count(*) from `tabStock Entry` where docstatus=1 and purpose='Material Transfer'"),
        "stock_qty": int(q("select coalesce(sum(actual_qty),0) from tabBin")),
        "customers": q("select count(*) from tabCustomer"),
        "users_enabled": q("select count(*) from tabUser where enabled=1"),
        "pos_opening_entries": q("select count(*) from `tabPOS Opening Entry`"),
        "owner_devices": q("select count(*) from `tabPARIS Owner Device`"),
        "sales_total": float(q("select coalesce(sum(grand_total),0) from `tabSales Invoice` where docstatus=1")),
        # who may do what: a change to any of these after the snapshot makes the fingerprint differ (review of ab1e851, item 3)
        "has_role_sha": rows_sha("select parent, role from `tabHas Role` where parenttype='User' order by parent, role"),
        "user_permission_sha": rows_sha("select user, allow, for_value, applicable_for, is_default, apply_to_all_doctypes from `tabUser Permission` "
                                        "order by user, allow, for_value, applicable_for"),
        "owner_device_sha": rows_sha("select kid, user, status, key_type from `tabPARIS Owner Device` order by kid"),
        "pos_profile_user_sha": rows_sha("select parent, user from `tabPOS Profile User` order by parent, user"),
        "access_guard_mode": frappe.db.sql("select value from tabSingles where doctype='PARIS Settings' and field='access_guard_mode'")[0][0],
        "owner_account": (frappe.db.sql("select value from tabSingles where doctype='PARIS Settings' and field='owner_account'") or [[None]])[0][0],
        "setup_load_mode": int((frappe.db.sql("select value from tabSingles where doctype='PARIS Settings' and field='setup_load_mode'") or [[0]])[0][0] or 0),
    }


def rows_sha(sql):
    return hashlib.sha256(json.dumps([list(map(str, r)) for r in frappe.db.sql(sql)]).encode()).hexdigest()[:16]


def main():
    creds = json.load(open(sys.argv[1]))
    frappe.init(site="frontend", sites_path=".")
    frappe.connect()
    frappe.set_user("Administrator")
    frappe.flags.mute_emails = True
    try:
        what = sys.argv[2] if len(sys.argv) > 2 else "all"
        if what == "fingerprint":
            print("LAB_FINGERPRINT " + json.dumps(fingerprint(), sort_keys=True), flush=True)
            return
        if what == "topup":
            topup()
            return
        if frappe.db.get_single_value("Stock Settings", "allow_negative_stock"):
            raise SystemExit("negative stock is allowed on this site: the lab keeps it off")
        masters()
        ms = models()
        items(ms)
        users(creds)
        profiles(creds)
        payment_modes()
        payment_labels()
        legal_settings()
        opening_stock(ms)
        history(ms, creds)
        secret = settings(creds)
        # the owner's TOTP secret is never printed (the output goes to logs): a 600 file in the container, which lab_up.sh moves to lab_state/
        old = os.umask(0o077)
        try:
            with open("/tmp/lab_owner_totp", "w") as fh:
                fh.write(secret)
        finally:
            os.umask(old)
        print("LAB_FINGERPRINT " + json.dumps(fingerprint(), sort_keys=True), flush=True)
        say("DONE")
    finally:
        frappe.destroy()


if __name__ == "__main__":
    main()
