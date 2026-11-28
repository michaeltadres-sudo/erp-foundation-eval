"""TEST masters for the PARIS cashier screen (desk page /desk/paris-pos). Used by tests/paris/pos_ui_e2e.py and by the
hands-on trial (tests/trial_erpnext.py paris). Safe to run more than once on the same site. TEST data only.
  ensure_paris_pos(profile, branch_wh, cashier, password)  accounts, Gift Card mode, PARIS settings, loyalty program,
                                                             POS Profile (PARIS discount limit, credit allowed), cashier user,
                                                             a loyal and a credit TEST customer, cash-move reasons"""
import datetime
import struct
import zlib
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from erp_api import ABBR, COMPANY, S, URL, call, get_doc, get_list, insert, wh  # noqa: E402
from erp_setup import ensure_pos_masters  # noqa: E402

WALK_IN = "TEST Walk-in Customer"
LOYAL, LOYAL_MOBILE = "TEST Loyal Customer", "01099990001"
CREDIT, CREDIT_MOBILE, CREDIT_LIMIT = "TEST UI Credit Customer", "01099990002", 1000
MOVE_REASON_OUT, MOVE_REASON_IN = "TEST UI Supplies", "TEST UI Float"
MAX_DISC = 15
# Least privilege, as PR #1 (CD11), PR #2 (P42) and the audit: ERPNext 16 lets only Sales Manager open/close a POS shift;
# a TEST role grants Sales Invoice read/write/create/submit + POS Profile read (instead of Accounts User). Owner decision
# D-025 #6 makes the accountants (Accounts User) readers of the expected drawer amount, so a cashier holding Accounts
# User would not have a blind count: the screen's cashier must be a plain cashier.
CASHIER_ROLE = "TEST PARIS Cashier"
# Review 2 P01 / D-027: the dedicated least-privilege PARIS Cashier role (permissions set by the app's install); no Sales
# User, Sales Manager or Stock User, which let a cashier move stock without a sale.
CASHIER_ROLES = ["PARIS Cashier"]
CASHIER_ROLE_PERMS = {"Sales Invoice": ["read", "write", "create", "submit"], "POS Profile": ["read"]}


def ensure_cashier_role():
    if not get_list("Role", ["name"], {"name": CASHIER_ROLE}):
        insert({"doctype": "Role", "role_name": CASHIER_ROLE, "desk_access": 1})
    pm = "frappe.core.page.permission_manager.permission_manager."
    for dt, ptypes in CASHIER_ROLE_PERMS.items():
        if not get_list("Custom DocPerm", ["name"], {"parent": dt, "role": CASHIER_ROLE, "permlevel": 0}):
            call(pm + "add", parent=dt, role=CASHIER_ROLE, permlevel=0)
        for ptype in ptypes:
            call(pm + "update", doctype=dt, role=CASHIER_ROLE, permlevel=0, ptype=ptype, value=1)


def test_png(w=48, h=48, rgb=(30, 60, 120)):
    """A small solid-colour PNG generated here (no external file), so the model picker shows a real picture."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def put(path, data):
    r = S.put(f"{URL}/api/resource/{path}", json=data, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"update {path} -> {r.status_code}: {r.text[:300]}")
    return r.json()["data"]


def account(name, parent_name, account_type=None, root=None):
    full = f"{name} - {ABBR}"
    if not get_list("Account", ["name"], {"name": full}):
        parent = get_list("Account", ["name"], {"company": COMPANY, "is_group": 1, "account_name": parent_name})
        parent = parent or get_list("Account", ["name"], {"company": COMPANY, "is_group": 1, "root_type": root})
        doc = {"doctype": "Account", "account_name": name, "parent_account": parent[0]["name"], "company": COMPANY}
        if account_type:
            doc["account_type"] = account_type
        insert(doc)
    return full


def ensure_company_masters():
    ensure_pos_masters(WALK_IN)
    comp = get_doc("Company", COMPANY)
    gc = account("TEST Gift Card Liability", "Current Liabilities", "Bank", "Liability")
    if not get_list("Mode of Payment", ["name"], {"name": "Gift Card"}):
        insert({"doctype": "Mode of Payment", "mode_of_payment": "Gift Card", "type": "General",
                "accounts": [{"company": COMPANY, "default_account": gc}]})
    moves = account("TEST Cash In Out", "Indirect Expenses", None, "Expense")
    diff = account("TEST Cash Difference", "Indirect Expenses", None, "Expense")
    loy_exp = account("TEST Loyalty Expense", "Indirect Expenses", None, "Expense")
    put(f"Company/{COMPANY}", {"paris_cash_move_account": moves, "paris_cash_difference_account": diff})
    # cash-move reasons are a fixed list mapped to accounts (owner decision 3)
    for name, direction in ((MOVE_REASON_OUT, "Out"), (MOVE_REASON_IN, "In")):
        if not get_list("PARIS Cash Move Reason", ["name"], {"name": name}):
            insert({"doctype": "PARIS Cash Move Reason", "reason_name": name, "company": COMPANY, "account": moves, "direction": direction, "enabled": 1})
    today = datetime.date.today().isoformat()
    if not get_list("Loyalty Program", ["name"], {"name": "TEST Loyalty"}):
        insert({"doctype": "Loyalty Program", "loyalty_program_name": "TEST Loyalty", "loyalty_program_type": "Single Tier Program",
                "from_date": today, "company": COMPANY, "conversion_factor": 1, "expense_account": loy_exp,
                "cost_center": comp["cost_center"], "collection_rules": [{"tier_name": "TEST Base", "min_spent": 0, "collection_factor": 10}]})
    cg = get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"]
    terr = get_list("Territory", ["name"], {"is_group": 0})[0]["name"]
    # points are earned only with a name and a valid mobile (owner decision 4)
    if not get_list("Customer", ["name"], {"customer_name": LOYAL}):
        insert({"doctype": "Customer", "customer_name": LOYAL, "customer_type": "Individual", "customer_group": cg, "territory": terr,
                "loyalty_program": "TEST Loyalty", "paris_mobile": LOYAL_MOBILE})
    # a new customer has no credit (owner decision 1): the credit customer gets its limit from a manager (here: setup)
    if not get_list("Customer", ["name"], {"customer_name": CREDIT}):
        insert({"doctype": "Customer", "customer_name": CREDIT, "customer_type": "Individual", "customer_group": cg, "territory": terr,
                "paris_mobile": CREDIT_MOBILE, "credit_limits": [{"company": COMPANY, "credit_limit": CREDIT_LIMIT}]})
    return comp


def ensure_model_picture(template="TEST-M01"):
    """Attach a generated TEST picture to one model, so the picker shows a real image (others show the placeholder)."""
    if (get_doc("Item", template).get("image") or "").startswith("/files/"):
        return get_doc("Item", template)["image"]
    r = S.post(f"{URL}/api/method/upload_file", files={"file": (f"{template.lower()}-test.png", test_png(), "image/png")},
               data={"is_private": 0, "doctype": "Item", "docname": template, "fieldname": "image"}, timeout=120)
    r.raise_for_status()
    url = r.json()["message"]["file_url"]
    put(f"Item/{template}", {"image": url})
    return url


def ensure_cashier(cashier, password, roles=None):
    ensure_cashier_role()
    roles = roles or CASHIER_ROLES
    for r in roles:
        if not get_list("Role", ["name"], {"name": r}):
            insert({"doctype": "Role", "role_name": r, "desk_access": 1})
    if not get_list("User", ["name"], {"name": cashier}):
        insert({"doctype": "User", "email": cashier, "first_name": "TEST", "last_name": "Cashier", "send_welcome_email": 0,
                "new_password": password, "roles": [{"role": r} for r in roles]})
    else:
        put(f"User/{cashier}", {"new_password": password, "roles": [{"role": r} for r in roles]})


def ensure_profile(profile, branch_wh, cashier, comp):
    cash_acc = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash",
                    company=COMPANY)["account"]
    if not get_list("POS Profile", ["name"], {"name": profile}):
        insert({"doctype": "POS Profile", "__newname": profile, "company": COMPANY, "customer": WALK_IN, "warehouse": wh(branch_wh),
                "currency": "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp["write_off_account"],
                "write_off_cost_center": comp["cost_center"], "cost_center": comp["cost_center"], "validate_stock_on_save": 1,
                "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1, "account_for_change_amount": cash_acc,
                "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                             {"mode_of_payment": "Gift Card", "default": 0}],
                "applicable_for_users": [{"user": cashier, "default": 1}]})
    put(f"POS Profile/{profile}", {"paris_max_discount_percent": MAX_DISC})


def ensure_paris_pos(profile, branch_wh, cashier, password):
    comp = ensure_company_masters()
    ensure_cashier(cashier, password)
    ensure_profile(profile, branch_wh, cashier, comp)
    image = ensure_model_picture()
    return {"profile": profile, "warehouse": wh(branch_wh), "image": image}
