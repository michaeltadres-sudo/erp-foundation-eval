"""D-145 item 3 (owner, 26 Dec 2026, «آه، ابدأ فيهم»): GOODS RECEIVING AT THE BRANCH, QUANTITIES ONLY.

What must hold (CHECK goods_receiving <name>=PASS|FAIL): the stock keeper and the manager of a branch see the purchase orders coming to their
branch, never another's, and never a price; a cashier is refused (NOT_A_RECEIVER); a keeper of another branch is refused (NOT_YOUR_BRANCH); a
bad count is refused (BAD_PAYLOAD); a count makes a DRAFT purchase receipt with the counted quantity in his branch (never submitted), answers
the difference without a price and is logged; a second count while that draft waits is refused (BUSY). Fake data only (TEST users, branches,
item, supplier and orders). Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import json
import re
import secrets

import frappe

SYS = "goods_receiving"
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
    u = frappe.get_doc({"doctype": "User", "email": f"grcv.{key}.{TAG}@example.com", "first_name": f"GRCV {key}", "send_welcome_email": 0,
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
    try:
        _run()
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        for k, v in raw.items():
            set_setting(k, v[0][0] if v else None)
        _info("settings restored")


PRICE_WORDS = ("rate", "amount", "price", "valuation", "total", "40")


def _priceless(obj):
    s = str(obj).lower()
    return not any(w in s for w in PRICE_WORDS[:-1]) and "'40" not in s and " 40," not in s and " 40}" not in s


def _run():
    from frappe.utils import add_days, flt, nowdate

    from paris_erp import goods_receiving as GR
    from paris_erp import owner as OW

    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "Purchase Manager",
                   "Purchase Master Manager", "Item Manager", "PARIS Owner"]
    had_owner = OW.owner_account()
    BMA = make_user("bma", ["PARIS Branch Manager", "PARIS Cashier"])
    CA = make_user("cash", ["PARIS Cashier"])
    KA = make_user("kpa", ["PARIS Stock Keeper"])
    KB = make_user("kpb", ["PARIS Stock Keeper"])
    if not had_owner:
        owner = make_user("owner", ROLES_OWNER)
        frappe.db.commit()
        set_setting("owner_account", owner)
    frappe.db.commit()
    OWNER = OW.owner_account()
    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST GRCV {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST GRCV walkin {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"GRCV WA {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"GRCV WB {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def make_profile(key, wh, users):
        def go():
            p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST GRCV {key} {TAG}", "company": COMPANY, "customer": walkin, "warehouse": wh,
                                "currency": cur, "selling_price_list": PL, "write_off_account": comp.write_off_account,
                                "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                                "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                                "applicable_for_users": [{"user": u, "default": 0} for u in users], "paris_cash_move_cap": 503,
                                "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                                "paris_limit_change_reason": f"TEST GRCV goods receiving profile {key} for the runtime run {TAG}"})
            p.insert(ignore_permissions=True)
            return p.name
        return as_user(OWNER, go)
    make_profile("PA", WA, [CA, BMA])
    for u, w in ((KA, WA), (KB, WB)):
        as_user(OWNER, lambda u=u, w=w: frappe.get_doc({"doctype": "PARIS Stock Keeper", "user": u, "warehouse": w}).insert(ignore_permissions=True))
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    season = {}
    if frappe.db.exists("DocType", "PARIS Season"):          # D-072: F1 (D-079) every purchase line carries a season, copied from the piece, as a real one does
        if not frappe.db.exists("PARIS Season", "Summer 2097"):
            frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": 2097, "season_name": "Summer 2097", "enabled": 1,
                            "start_date": str(add_days(nowdate(), -60)), "end_date": str(add_days(nowdate(), 300))}).insert(ignore_permissions=True)
        season = {"paris_season": "Summer 2097"}
    item = frappe.get_doc({"doctype": "Item", "item_code": f"TEST-GRCV-{TAG}", "item_name": f"TEST GRCV piece {TAG}", "item_group": group, "stock_uom": "Nos",
                           "is_stock_item": 1, **season}).insert(ignore_permissions=True).name
    sgroup = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1)
    supplier = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST GRCV supplier {TAG}", **({"supplier_group": sgroup[0]} if sgroup else {})}).insert(
        ignore_permissions=True).name
    frappe.db.commit()

    def make_po(wh):
        def go():
            po = frappe.get_doc({"doctype": "Purchase Order", "supplier": supplier, "company": COMPANY, "transaction_date": nowdate(),
                                 "schedule_date": str(add_days(nowdate(), 7)), "set_warehouse": wh,
                                 "items": [{"item_code": item, "qty": 5, "rate": 40, "warehouse": wh, "schedule_date": str(add_days(nowdate(), 7))}]})
            po.insert(ignore_permissions=True)
            po.submit()
            return po.name
        return as_user(OWNER, go)
    POA, POB = make_po(WA), make_po(WB)
    frappe.db.commit()

    def orders(r):
        return {x.get("purchase_order") for x in (r or {}).get("orders", [])}
    ok, r = attempt(KA, lambda: GR.pending())
    _out("keeper_sees_the_order_of_his_branch_not_the_other", ok and POA in orders(r) and POB not in orders(r), str(orders(r) if ok else r)[:200])
    _out("keeper_sees_no_price", ok and _priceless(r), str(r)[:300])
    ok, r = attempt(BMA, lambda: GR.pending())
    _out("manager_sees_the_order_of_his_branch", ok and POA in orders(r) and POB not in orders(r), str(orders(r) if ok else r)[:200])
    ok, r = attempt(CA, lambda: GR.pending())
    _out("cashier_refused", not ok and "NOT_A_RECEIVER" in str(r), str(r)[:200])
    row = frappe.db.get_value("Purchase Order Item", {"parent": POA}, "name")
    ok, r = attempt(KB, lambda: GR.count(POA, json.dumps([{"row": row, "qty": 4}])))
    _out("keeper_of_another_branch_refused", not ok and "NOT_YOUR_BRANCH" in str(r), str(r)[:200])
    for bad in ([{"row": row, "qty": -1}], [{"row": row, "qty": "x"}], [{"row": "other", "qty": 1}], []):
        ok, r = attempt(KA, lambda bad=bad: GR.count(POA, json.dumps(bad)))
        _out(f"bad_count_refused_{len(str(bad))}", not ok and "BAD_PAYLOAD" in str(r), str(r)[:160])
    ok, r = attempt(KA, lambda: GR.count(POA, json.dumps([{"row": row, "qty": 4}]), "TEST one piece missing"))
    pr = (r or {}).get("receipt") if ok else None
    pri = frappe.db.get_value("Purchase Receipt", pr, ["docstatus", "set_warehouse"], as_dict=True) if pr else None
    lines = frappe.get_all("Purchase Receipt Item", filters={"parent": pr}, fields=["qty", "warehouse", "purchase_order"]) if pr else []
    _out("count_makes_a_draft_receipt_with_the_counted_quantity", ok and pri and pri.docstatus == 0 and [(x.qty, x.warehouse, x.purchase_order) for x in lines] == [(4, WA, POA)],
         f"{r if not ok else ''} {pri} {lines}")
    _out("the_answer_has_no_price", ok and _priceless(r), str(r)[:300])
    _out("the_difference_is_in_the_answer", ok and any(d.get("due") == 5 and d.get("counted") == 4 for d in (r.get("differences") or [])), str(r)[:300])
    logged = frappe.get_all("PARIS Audit Log", filters={"reference_name": pr, "event": "goods_counted"}, limit=1) if pr else []
    _out("the_count_is_logged", bool(logged), str(logged))
    ok, r = attempt(BMA, lambda: GR.count(POA, json.dumps([{"row": row, "qty": 5}])))
    _out("a_second_count_while_the_draft_waits_is_refused", not ok and "BUSY" in str(r), str(r)[:200])
    # review 29 Dec (group C, findings 2, 3, 12): the draft carries the order's rate on the server; branch staff never open, change, submit or
    # delete it through the desk; a receipt they build themselves is refused; a closed order is refused; the owner submits the draft and
    # the order's received pieces move; a later count above what is still due is recorded with its difference
    rate = frappe.db.get_value("Purchase Receipt Item", {"parent": pr}, "rate") if pr else None
    _out("the_draft_carries_the_orders_rate_on_the_server", pr and flt(rate) == 40, str(rate))
    import frappe.client as FC
    for who in (KA, BMA):
        for label, fn in (("get", lambda: FC.get("Purchase Receipt", pr)), ("getdoc", lambda: frappe.get_doc("Purchase Receipt", pr).check_permission("read")),
                          ("list", lambda: FC.get_list("Purchase Receipt", fields=["name", "grand_total"], limit_page_length=5)),
                          ("save", lambda: frappe.get_doc("Purchase Receipt", pr).save()),
                          ("submit", lambda: frappe.get_doc("Purchase Receipt", pr).submit()),
                          ("delete", lambda: FC.delete("Purchase Receipt", pr))):
            ok, r = attempt(who, fn)
            seen = ok and label == "list" and not r
            _out(f"staff_{'keeper' if who == KA else 'manager'}_cannot_{label}_the_draft", (not ok) or seen, str(r)[:160])
    still = frappe.db.get_value("Purchase Receipt", pr, "docstatus") if pr else None
    _out("the_draft_is_still_a_draft_after_the_staff_tries", still == 0, str(still))

    def own_receipt():
        d = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": supplier, "company": COMPANY, "posting_date": nowdate(), "set_warehouse": WA,
                            "items": [{"item_code": item, "qty": 1, "rate": 1, "warehouse": WA}]})
        d.insert(ignore_permissions=True)
        return d.name
    ok, r = attempt(KA, own_receipt)
    _out("a_receipt_the_keeper_builds_himself_is_refused", not ok and "BRANCH_STOCK_GUARD" in str(r), str(r)[:200])
    POC = make_po(WA)
    frappe.db.set_value("Purchase Order", POC, "status", "Closed")
    frappe.db.commit()
    rowc = frappe.db.get_value("Purchase Order Item", {"parent": POC}, "name")
    ok, r = attempt(KA, lambda: GR.count(POC, json.dumps([{"row": rowc, "qty": 5}])))
    _out("a_closed_order_is_refused", not ok and "NOT_OPEN" in str(r), str(r)[:200])
    ok, r = attempt(KA, lambda: GR.pending())
    _out("a_closed_order_is_not_listed", ok and POC not in orders(r), str(orders(r) if ok else r)[:200])
    ok, r = attempt(OWNER, lambda: frappe.get_doc("Purchase Receipt", pr).submit())
    _out("the_owner_submits_the_draft", ok and frappe.db.get_value("Purchase Receipt", pr, "docstatus") == 1, str(r)[:300])
    got = frappe.db.get_value("Purchase Order Item", row, "received_qty")
    _out("the_orders_received_pieces_move_to_the_count", flt(got) == 4, str(got))
    ok, r = attempt(KA, lambda: GR.count(POA, json.dumps([{"row": row, "qty": 3}]), "TEST more than due"))
    pr2 = (r or {}).get("receipt") if ok else None
    _out("a_count_above_what_is_due_is_recorded_with_its_difference",
         ok and any(d.get("due") == 1 and d.get("counted") == 3 and d.get("difference") == 2 for d in (r.get("differences") or [])), str(r)[:300])
    ok, r = attempt(OWNER, lambda: frappe.get_doc("Purchase Receipt", pr).cancel())
    for x in (pr2, pr if ok else None):
        if x and frappe.db.get_value("Purchase Receipt", x, "docstatus") == 0:
            frappe.db.sql("delete from `tabPurchase Receipt Item` where parent=%s", (x,))
            frappe.db.sql("delete from `tabPurchase Receipt` where name=%s", (x,))
    frappe.db.commit()

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_goods_receiving_runtime", "exec"), {"__name__": "__paris_goods_receiving__"})

print("INFO goods_receiving end of script", flush=True)
