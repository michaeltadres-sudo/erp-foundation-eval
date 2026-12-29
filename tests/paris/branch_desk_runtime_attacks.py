"""D-145 item 2 (owner, 26 Dec 2026, «آه، ابدأ فيهم»): ONE BRANCH-MANAGER SCREEN, HIS BRANCHES ONLY, READ ONLY.

What must hold (CHECK branch_desk <name>=PASS|FAIL): each branch manager sees the returns and cash moves waiting for approval and the transfers
sent to HIS branch whose receipt is not confirmed, and never another branch's; the stocktake list comes from the stocktake's own scoped list; a
cashier and a stock user are refused (NOT_A_MANAGER); the owner sees every branch; opening the screen changes nothing; a confirmed transfer
leaves it; no cost figure is on it. Fake data only (TEST users, branches, profiles, and fake rows written into the tables, removed at the end).
Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import re
import secrets

import frappe

SYS = "branch_desk"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
ITEMS = []
SETTINGS_KEYS = ("owner_account",)


def _clean(s, n=400):
    return re.sub(r"\s+", " ", str(s or "")).replace("=", ":").replace("Traceback", "Tb")[:n]


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {_clean(detail)}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def _code(text):
    m = re.search(r"\[([A-Z][A-Z0-9_]{2,})\]", text or "")
    return m.group(1) if m else None


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def attempt(user, fn):
    """(ok, result or error text); the transaction is rolled back after a refusal."""
    try:
        r = as_user(user, fn)
        frappe.db.commit()
        return True, r
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        frappe.local.message_log = []
        return False, _err(e)


def make_user(key, roles):
    u = frappe.get_doc({"doctype": "User", "email": f"bdesk.{key}.{TAG}@example.com", "first_name": f"BDESK {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return u.name


def set_setting(field, value):
    frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (field,))
    if value is not None:
        frappe.db.sql("insert into `tabSingles` (doctype, field, value) values ('PARIS Settings', %s, %s)", (field, str(value)))
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()


def run():
    frappe.set_user("Administrator")
    raw = {k: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (k,)) for k in SETTINGS_KEYS}
    MADE = []
    try:
        _run(MADE)
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        for dt, name in reversed(MADE):         # the fake rows this script wrote straight into the tables
            try:
                if dt == "Stock Entry":
                    frappe.db.sql("delete from `tabStock Entry Detail` where parent=%s", (name,))
                frappe.db.sql(f"delete from `tab{dt}` where name=%s", (name,))
            except Exception as e:  # noqa: BLE001
                _info(f"{dt} {name} not removed: {_err(e)}")
        frappe.db.commit()
        for k, v in raw.items():
            set_setting(k, v[0][0] if v else None)
        _info("fake rows removed, settings restored")


def _run(MADE):
    from paris_erp import branch_desk as BD
    from paris_erp import owner as OW

    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "Purchase Manager",
                   "Purchase Master Manager", "Item Manager", "PARIS Owner"]
    had_owner = OW.owner_account()
    BMA = make_user("bma", ["PARIS Branch Manager", "PARIS Cashier"])
    BMB = make_user("bmb", ["PARIS Branch Manager", "PARIS Cashier"])
    CA = make_user("cash", ["PARIS Cashier"])
    KP = make_user("keeper", ["Stock User"])
    if not had_owner:
        owner = make_user("owner", ROLES_OWNER)
        frappe.db.commit()
        set_setting("owner_account", owner)
    frappe.db.commit()
    OWNER = OW.owner_account()
    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST BDESK {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST BDESK walkin {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"BDESK WA {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"BDESK WB {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def make_profile(key, wh, users):
        def go():
            p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST BDESK {key} {TAG}", "company": COMPANY, "customer": walkin, "warehouse": wh,
                                "currency": cur, "selling_price_list": PL, "write_off_account": comp.write_off_account,
                                "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                                "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                                "applicable_for_users": [{"user": u, "default": 0} for u in users], "paris_cash_move_cap": 503,
                                "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                                "paris_limit_change_reason": f"TEST BDESK branch manager screen profile {key} for the runtime run {TAG}"})
            p.insert(ignore_permissions=True)
            return p.name
        return as_user(OWNER, go)
    PA = make_profile("PA", WA, [CA, BMA])
    PB = make_profile("PB", WB, [BMB])
    frappe.db.commit()

    # fake rows written straight into the tables (the screen only reads them; each one's own approval is tested in its own suite)
    def row(doc):
        d = frappe.get_doc(doc)
        d.name = f"TEST-BDESK-{doc['doctype'].split()[-1].upper()}-{secrets.token_hex(3)}"
        d.db_insert()
        for ch in d.get_all_children():
            ch.parent, ch.parenttype = d.name, d.doctype
            ch.db_insert()
        MADE.append((d.doctype, d.name))
        return d.name
    RA = {k: row({"doctype": "PARIS Return Approval", "status": "Pending", "company": COMPANY, "receiving_branch": w, "original_branch": w, "qty": 1, "amount": 100,
                  "reason": f"TEST BDESK return {TAG}", "requested_by": CA, "requested_on": frappe.utils.now_datetime()}) for k, w in (("A", WA), ("B", WB))}
    CM = {k: row({"doctype": "PARIS Cash Move", "direction": "Out", "amount": 50, "approval_status": "Pending", "pos_profile": p, "company": COMPANY,
                  "posting_date": frappe.utils.nowdate(), "user": CA, "note": f"TEST BDESK payout {TAG}", "docstatus": 0}) for k, p in (("A", PA), ("B", PB))}
    item = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, pluck="name", limit=1)[0]
    SE = {k: row({"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "company": COMPANY, "docstatus": 1,
                  "posting_date": frappe.utils.nowdate(), "paris_receipt_status": "Pending",
                  "items": [{"doctype": "Stock Entry Detail", "item_code": item, "qty": 2, "transfer_qty": 2, "conversion_factor": 1, "s_warehouse": src, "t_warehouse": w,
                             "docstatus": 1}]}) for k, w, src in (("A", WA, WB), ("B", WB, WA))}
    frappe.db.commit()

    def names(r, key):
        return {x.get("name") for x in (r or {}).get(key, [])}
    for who, mine, other in ((BMA, "A", "B"), (BMB, "B", "A")):
        k = "bma" if who == BMA else "bmb"
        ok, r = attempt(who, lambda: BD.overview())
        _out(f"{k}_opens_his_screen", ok, str(r)[:200] if not ok else "")
        if not ok:
            continue
        _out(f"{k}_sees_his_return_not_the_other", RA[mine] in names(r, "returns") and RA[other] not in names(r, "returns"), str(names(r, "returns"))[:200])
        _out(f"{k}_sees_his_cash_move_not_the_other", CM[mine] in names(r, "cash_moves") and CM[other] not in names(r, "cash_moves"), str(names(r, "cash_moves"))[:200])
        _out(f"{k}_sees_the_transfer_to_his_branch_not_the_other", SE[mine] in names(r, "transfers") and SE[other] not in names(r, "transfers"),
             str(names(r, "transfers"))[:200])
        _out(f"{k}_gets_the_stocktake_list", isinstance(r.get("stocktakes"), list), str(type(r.get("stocktakes"))))
        _out(f"{k}_no_cost_on_the_screen", not any(x in str(r) for x in ("valuation_rate", "basic_rate", "incoming_rate", "'cost'")), "")
    for k, u in (("cashier", CA), ("stock_user", KP)):
        ok, r = attempt(u, lambda: BD.overview())
        _out(f"{k}_refused", not ok and "NOT_A_MANAGER" in str(r), str(r)[:200])
    ok, r = attempt(OWNER, lambda: BD.overview())
    _out("owner_sees_every_branch", ok and {RA["A"], RA["B"]} <= names(r, "returns") and {SE["A"], SE["B"]} <= names(r, "transfers"), str(r)[:200] if not ok else "")
    before = [frappe.db.get_value(dt, n, "modified") for dt, n in MADE]
    as_user(BMA, lambda: BD.overview())
    _out("the_screen_changes_nothing", before == [frappe.db.get_value(dt, n, "modified") for dt, n in MADE], "")
    frappe.db.set_value("Stock Entry", SE["A"], "paris_receipt_status", "Received", update_modified=False)
    frappe.db.commit()
    ok, r = attempt(BMA, lambda: BD.overview())
    _out("a_received_transfer_leaves_the_screen", ok and SE["A"] not in names(r, "transfers"), str(names(r, "transfers") if ok else r)[:200])

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_branch_desk_runtime", "exec"), {"__name__": "__paris_branch_desk__"})

print("INFO branch_desk end of script", flush=True)
