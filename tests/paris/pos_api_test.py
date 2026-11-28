"""Integration tests for the PARIS cashier API (paris_erp.api.pos, contract in docs/PARIS_POS_API.md), through
ERPNext's REST API on the throwaway CI site. TEST data only, branch TEST-WH-BR4, POS Profile "TEST POS API".
Every result is a "CHECK paris_pos <name>=PASS|FAIL|NOT TESTED expected=... actual=..." line measured from the system.
A test that raises is recorded as FAIL with the exception, so a missing API shows up as FAIL lines, not a crash."""
import datetime
import json
import pathlib
import re
import secrets
import sys
import traceback
import uuid

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from erp_api import ABBR, COMPANY, S, URL, call, get_doc, get_list, insert, onhand, wh  # noqa: E402
from erp_setup import ensure_pos_masters  # noqa: E402

R = Report("paris_pos")
API = "paris_erp.api.pos."
W = "TEST-WH-BR4"
PROFILE = "TEST POS API"
CUST = "TEST Walk-in Customer"
LOYAL = "TEST Loyal Customer"
MAX_DISC = 15
DEFAULT_CREDIT = 1000
GC_ACC = f"TEST Gift Card Liability - {ABBR}"
MOVE_ACC = f"TEST Cash In Out - {ABBR}"
OPENING_CASH = 500.0
today = datetime.date.today().isoformat()
ST = {}   # state shared between tests


def info(msg):
    print(f"INFO paris_pos {msg}", flush=True)


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def new_uuid():
    return str(uuid.uuid4())


# ---------------- REST helpers ----------------
def api(method, sess=S, **data):
    """Call a paris_erp.api.pos method. Returns (ok, message) on success, (False, CODE) on a refusal."""
    payload = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in data.items() if v is not None}
    r = sess.post(f"{URL}/api/method/{API}{method}", data=payload, timeout=900)
    if r.status_code < 400:
        return True, r.json().get("message")
    m = re.search(r"\[([A-Z_]+)\]", r.text)
    code = m.group(1) if m else f"http{r.status_code}:{' '.join(r.text.split())[:200]}"
    return False, code


def put(path, data):
    r = S.put(f"{URL}/api/resource/{path}", json=data, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"update {path} -> {r.status_code}: {r.text[:300]}")
    return r.json()["data"]


def try_setup(label, fn):
    try:
        return fn()
    except Exception as e:   # the red run has no custom fields yet; setup must not stop the tests from reporting
        info(f"setup step '{label}' failed: {str(e)[:300]}")
        return None


def invoices_with_uuid(u):
    return get_list("Sales Invoice", ["name", "docstatus"], {"paris_client_uuid": u})


def sync_issues(u, kind=None):
    f = {"client_uuid": u}
    if kind:
        f["issue_type"] = kind
    return get_list("PARIS Sync Issue", ["name", "issue_type", "status"], f)


def gl_rows(voucher_type, voucher_no):
    rows = get_list("GL Entry", ["account", "debit", "credit"], {"voucher_type": voucher_type, "voucher_no": voucher_no, "is_cancelled": 0})
    return sorted((g["account"], g["debit"], g["credit"]) for g in rows)


# ---------------- TEST masters ----------------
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


ensure_pos_masters(CUST)
COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
ACC = {m: call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment=m, company=COMPANY)["account"]
       for m in ("Cash", "TEST Card")}
account("TEST Gift Card Liability", "Current Liabilities", "Bank", "Liability")
if not get_list("Mode of Payment", ["name"], {"name": "Gift Card"}):
    insert({"doctype": "Mode of Payment", "mode_of_payment": "Gift Card", "type": "General",
            "accounts": [{"company": COMPANY, "default_account": GC_ACC}]})
account("TEST Cash In Out", "Indirect Expenses", None, "Expense")
LOY_EXP = account("TEST Loyalty Expense", "Indirect Expenses", None, "Expense")
try_setup("company cash move account", lambda: put(f"Company/{COMPANY}", {"paris_cash_move_account": MOVE_ACC}))
try_setup("PARIS Settings default credit limit", lambda: put("PARIS Settings/PARIS Settings", {"default_credit_limit": DEFAULT_CREDIT}))
# The cash difference feature of paris_erp is on by default; give it its TEST account so the closing test can submit.
DIFF_ACC = account("TEST Cash Difference", "Indirect Expenses", None, "Expense")
try_setup("company cash difference account", lambda: put(f"Company/{COMPANY}", {"paris_cash_difference_account": DIFF_ACC}))

if not get_list("Loyalty Program", ["name"], {"name": "TEST Loyalty"}):
    insert({"doctype": "Loyalty Program", "loyalty_program_name": "TEST Loyalty", "loyalty_program_type": "Single Tier Program",
            "from_date": today, "company": COMPANY, "conversion_factor": 1, "expense_account": LOY_EXP, "cost_center": CC,
            "collection_rules": [{"tier_name": "TEST Base", "min_spent": 0, "collection_factor": 10}]})
if not get_list("Customer", ["name"], {"customer_name": LOYAL}):
    cg = get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"]
    terr = get_list("Territory", ["name"], {"is_group": 0})[0]["name"]
    insert({"doctype": "Customer", "customer_name": LOYAL, "customer_type": "Individual", "customer_group": cg, "territory": terr,
            "loyalty_program": "TEST Loyalty"})
LOYAL_ID = get_list("Customer", ["name"], {"customer_name": LOYAL})[0]["name"]

if not get_list("POS Profile", ["name"], {"name": PROFILE}):
    insert({"doctype": "POS Profile", "__newname": PROFILE, "company": COMPANY, "customer": CUST, "warehouse": wh(W), "currency": "EGP",
            "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC,
            "cost_center": CC, "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1,
            "account_for_change_amount": ACC["Cash"],
            "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                         {"mode_of_payment": "Gift Card", "default": 0}],
            "applicable_for_users": [{"user": "Administrator", "default": 1}]})
try_setup("POS Profile discount limit", lambda: put(f"POS Profile/{PROFILE}", {"paris_max_discount_percent": MAX_DISC}))
OPENING = insert({"doctype": "POS Opening Entry", "period_start_date": now(), "posting_date": today, "company": COMPANY,
                  "pos_profile": PROFILE, "user": "Administrator", "docstatus": 1,
                  "balance_details": [{"mode_of_payment": "Cash", "opening_amount": OPENING_CASH},
                                      {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                      {"mode_of_payment": "Gift Card", "opening_amount": 0}]})
info(f"opened shift {OPENING['name']} on {PROFILE} ({W}); payment accounts {ACC}")

PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(min_qty=1, min_price=0):
    """A variant with at least min_qty on hand in W and a retail price >= min_price that no other test used."""
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(W), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: b["item_code"]):
        s = b["item_code"]
        if s not in _used and PRICE.get(s, 0) >= min_price:
            _used.add(s)
            return s, PRICE[s]
    raise RuntimeError(f"no TEST item with {min_qty} on hand and price >= {min_price} left in {W}")


def sale(lines, payments, **extra):
    """lines: [(sku, qty, discount%)]; payments: [(mode, amount)]."""
    p = {"client_uuid": new_uuid(), "pos_profile": PROFILE,
         "items": [{"item_code": s, "qty": q, "discount_percentage": d} for s, q, d in lines],
         "payments": [{"mode_of_payment": m, "amount": a} for m, a in payments]}
    p.update(extra)
    return p


# ---------------- tests ----------------
TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


@test
def P01_bootstrap():
    ok, b = api("bootstrap", pos_profile=PROFILE)
    if not ok:
        return R.check("P01_bootstrap", b, "ok")
    items = b["items"]
    s = "TEST-M01-BLK-M"
    row = next((i for i in items if i["item_code"] == s), {})
    modes = {m["mode_of_payment"] for m in b["payment_modes"]}
    got = {"invoice_doctype": b["invoice_doctype"], "max_discount": b["profile"]["max_discount_percent"],
           "allow_credit": b["profile"]["allow_credit"], "open_shift": (b.get("open_shift") or {}).get("name"),
           "modes": sorted(modes), "items": len(items), "templates": len(b["templates"]),
           "all_rows_have_price_stock_image": all(i.get("price", 0) > 0 and "stock" in i and "image" in i for i in items),
           "sample": (row.get("price"), row.get("stock"), (row.get("attributes") or {}).get("TEST Size"), bool(row.get("barcodes"))),
           "walk_in_in_customers": any(c["customer"] == CUST for c in b["customers"])}
    want = {"invoice_doctype": "Sales Invoice", "max_discount": MAX_DISC, "allow_credit": 1, "open_shift": OPENING["name"],
            "modes": ["Cash", "Gift Card", "TEST Card"], "items": 300, "templates": 10, "all_rows_have_price_stock_image": True,
            "sample": (PRICE[s], onhand(s, W), "M", True), "walk_in_in_customers": True}
    R.check("P01_bootstrap", got, want)


@test
def P02_search_items():
    ok, res = api("search_items", pos_profile=PROFILE, query="TEST-M01", limit=50)
    items = res["items"] if ok else []
    R.check("P02_search_items", (ok, len(items), all(i["item_code"].startswith("TEST-M01") for i in items)), (True, 30, True))


@test
def P03_scan_barcode():
    bc = get_list("Item Barcode", ["barcode"], {"parent": "TEST-M01-BLK-M"}, parent="Item")[0]["barcode"]
    ok, res = api("scan_barcode", pos_profile=PROFILE, barcode=bc)
    ok2, res2 = api("scan_barcode", pos_profile=PROFILE, barcode="0000000000000")
    R.check("P03_scan_barcode", ((res or {}).get("item", {}).get("item_code") if ok else res, res2),
            ("TEST-M01-BLK-M", "ITEM_NOT_FOUND"))


@test
def P04_variant_grid():
    ok, g = api("variant_grid", pos_profile=PROFILE, template="TEST-M01")
    if not ok:
        return R.check("P04_variant_grid", g, "ok")
    cell = next((c for c in g["cells"] if c["item_code"] == "TEST-M01-BLK-M"), {})
    R.check("P04_variant_grid", (len(g["colors"]), len(g["sizes"]), len(g["cells"]), cell.get("color"), cell.get("size"), cell.get("stock")),
            (5, 6, 30, "BLK", "M", onhand("TEST-M01-BLK-M", W)))


@test
def P05_cash_sale_split_payment_with_change():
    sku, p = take()
    before = onhand(sku, W)
    pl = sale([(sku, 1, 0)], [("TEST Card", 100), ("Cash", p - 100 + 50)])
    ok, r = api("submit_invoice", payload=pl)
    ST["p05"] = (pl, r, sku, before)
    if not ok:
        return R.check("P05_cash_sale_split_payment_with_change", r, "created")
    inv = get_doc("Sales Invoice", r["invoice"])
    R.check("P05_cash_sale_split_payment_with_change",
            (r["status"], inv["docstatus"], inv["grand_total"], inv["paid_amount"], inv["change_amount"], inv["outstanding_amount"],
             inv["customer"], onhand(sku, W) - before),
            ("created", 1, float(p), float(p + 50), 50.0, 0.0, CUST, -1))


@test
def P06_name_and_phone_on_cash_sale():
    sku, p = take()
    ok, r = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)], customer_name="TEST Buyer One", customer_phone="01011111111"))
    if not ok:
        return R.check("P06_name_and_phone_on_cash_sale", r, "created")
    ST["p06_invoice"] = r["invoice"]
    inv = get_doc("Sales Invoice", r["invoice"])
    R.check("P06_name_and_phone_on_cash_sale", (inv["paris_customer_name"], inv["paris_customer_phone"], inv["outstanding_amount"]),
            ("TEST Buyer One", "01011111111", 0.0))


@test
def P07_duplicate_uuid_returns_same_invoice():
    pl, first, sku, before = ST["p05"]
    ok, r = api("submit_invoice", payload=pl)
    R.check("P07_duplicate_uuid_returns_same_invoice",
            ((r or {}).get("status") if ok else r, (r or {}).get("invoice") if ok else None, len(invoices_with_uuid(pl["client_uuid"])),
             onhand(sku, W) - before),
            ("duplicate", first.get("invoice") if isinstance(first, dict) else "(P05 failed)", 1, -1))


@test
def P08_credit_without_phone_refused():
    sku, p = take()
    a = sale([(sku, 1, 0)], [("Cash", 50)])
    b = sale([(sku, 1, 0)], [("Cash", 50)], customer_name="TEST No Phone")
    c = sale([(sku, 1, 0)], [("Cash", 50)], customer_phone="01033333333")
    codes = [api("submit_invoice", payload=x)[1] for x in (a, b, c)]
    left = sum(len(invoices_with_uuid(x["client_uuid"])) for x in (a, b, c))
    R.check("P08_credit_without_phone_refused", (codes, left), (["CREDIT_PHONE_REQUIRED"] * 3, 0))


@test
def P09_bad_phone_refused():
    sku, p = take()
    phones = ["0101234567", "01312345678", "+201012345678", "010123456789"]
    codes = [api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", 50)], customer_name="TEST Bad Phone", customer_phone=ph))[1]
             for ph in phones]
    cash_code = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)], customer_phone="0201234567"))[1]
    R.check("P09_bad_phone_refused", (codes, cash_code), (["BAD_PHONE"] * 4, "BAD_PHONE"))


@test
def P10_credit_sale_with_name_and_phone():
    sku, p = take(min_price=200)
    ok, r = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", 100)], customer_name="TEST Credit Buyer",
                                                customer_phone="010 2222 2222"))
    if not ok:
        return R.check("P10_credit_sale_with_name_and_phone", r, "created")
    inv = get_doc("Sales Invoice", r["invoice"])
    cust = get_doc("Customer", inv["customer"])
    limits = [c["credit_limit"] for c in cust.get("credit_limits", []) if c["company"] == COMPANY]
    ST["credit_customer"], ST["credit_unpaid"] = inv["customer"], p - 100
    R.check("P10_credit_sale_with_name_and_phone",
            (inv["docstatus"], inv["outstanding_amount"], inv["paris_customer_phone"], cust.get("paris_mobile"), cust["customer_name"], limits,
             inv["customer"] != CUST),
            (1, float(p - 100), "01022222222", "01022222222", "TEST Credit Buyer", [float(DEFAULT_CREDIT)], True))


@test
def P11_credit_over_limit_refused():
    prior = ST.get("credit_unpaid", 0)
    lines, total = [], 0
    while total + prior <= DEFAULT_CREDIT:
        sku, p = take(min_qty=2)
        lines.append((sku, 2, 0))
        total += 2 * p
    pl = sale(lines, [("Cash", 0)], customer_name="TEST Credit Buyer", customer_phone="01022222222")
    ok, r = api("submit_invoice", payload=pl)
    R.check("P11_credit_over_limit_refused", (r if not ok else "accepted", len(invoices_with_uuid(pl["client_uuid"]))), ("CREDIT_LIMIT", 0))


@test
def P12_discount_over_limit_refused():
    sku, p = take()
    a = sale([(sku, 1, MAX_DISC + 5)], [("Cash", p)])
    b = sale([(sku, 1, 0)], [("Cash", p)], discount_percentage=MAX_DISC + 5)
    c = sale([(sku, 1, 10)], [("Cash", p)], discount_percentage=10)
    R.check("P12_discount_over_limit_refused", [api("submit_invoice", payload=x)[1] for x in (a, b, c)], ["DISCOUNT_OVER_LIMIT"] * 3)


@test
def P13_discount_within_limit_and_server_price():
    sku, p = take()
    pl = sale([(sku, 1, 10)], [("Cash", round(p * 0.9, 2))])
    pl["items"][0]["price"] = 1.0       # a client price is ignored online; the server price list rules
    ok, r = api("submit_invoice", payload=pl)
    if not ok:
        return R.check("P13_discount_within_limit_and_server_price", r, "created")
    inv = get_doc("Sales Invoice", r["invoice"])
    R.check("P13_discount_within_limit_and_server_price", (inv["grand_total"], inv["items"][0]["price_list_rate"]), (round(p * 0.9, 2), float(p)))


@test
def P14_line_and_invoice_notes():
    sku, p = take()
    pl = sale([(sku, 1, 0)], [("Cash", p)], note="TEST gift wrap please")
    pl["items"][0]["note"] = "TEST shorten the sleeves"
    ok, r = api("submit_invoice", payload=pl)
    if not ok:
        return R.check("P14_line_and_invoice_notes", r, "created")
    inv = get_doc("Sales Invoice", r["invoice"])
    R.check("P14_line_and_invoice_notes", (inv["paris_invoice_note"], inv["items"][0]["paris_line_note"]),
            ("TEST gift wrap please", "TEST shorten the sleeves"))


@test
def P15_sale_over_stock_refused():
    sku, p = take()
    n = onhand(sku, W)
    pl = sale([(sku, n + 1, 0)], [("Cash", p * (n + 1))])
    ok, r = api("submit_invoice", payload=pl)
    R.check("P15_sale_over_stock_refused", (r if not ok else "accepted", onhand(sku, W), len(invoices_with_uuid(pl["client_uuid"]))),
            ("INSUFFICIENT_STOCK", n, 0))


@test
def P16_find_invoice_for_return():
    a, pa = take(min_qty=2)
    b, pb = take()
    ok, r = api("submit_invoice", payload=sale([(a, 2, 0), (b, 1, 0)], [("Cash", 2 * pa + pb)]))
    if not ok:
        return R.check("P16_find_invoice_for_return", r, "created")
    ST["ret"] = {"invoice": r["invoice"], "a": a, "pa": pa, "b": b}
    ok1, by_no = api("find_invoice_for_return", pos_profile=PROFILE, invoice=r["invoice"])
    ok2, by_date = api("find_invoice_for_return", pos_profile=PROFILE, date=today)
    lines = {ln["item_code"]: ln for ln in (by_no["invoices"][0]["lines"] if ok1 and by_no["invoices"] else [])}
    ST["ret"]["rows"] = {k: v["row"] for k, v in lines.items()}
    R.check("P16_find_invoice_for_return",
            (len(by_no["invoices"]) if ok1 else by_no, lines.get(a, {}).get("returnable_qty"), lines.get(b, {}).get("returnable_qty"),
             ok2 and r["invoice"] in [i["invoice"] for i in by_date["invoices"]]),
            (1, 2.0, 1.0, True))


@test
def P17_partial_return_linked_to_original():
    s = ST["ret"]
    before = onhand(s["a"], W)
    ok, r = api("submit_return", payload={"client_uuid": new_uuid(), "pos_profile": PROFILE, "original_invoice": s["invoice"],
                                          "lines": [{"row": s["rows"][s["a"]], "qty": 1}], "refund_mode": "Cash"})
    if not ok:
        return R.check("P17_partial_return_linked_to_original", r, "created")
    ret = get_doc("Sales Invoice", r["return_invoice"])
    R.check("P17_partial_return_linked_to_original",
            (ret["is_return"], ret["return_against"], ret["grand_total"], [(i["item_code"], i["qty"]) for i in ret["items"]],
             onhand(s["a"], W) - before, [(p["mode_of_payment"], p["amount"]) for p in ret["payments"] if p["amount"]]),
            (1, s["invoice"], -float(s["pa"]), [(s["a"], -1.0)], 1, [("Cash", -float(s["pa"]))]))


@test
def P18_return_more_than_sold_refused():
    s = ST["ret"]
    c1 = api("submit_return", payload={"client_uuid": new_uuid(), "pos_profile": PROFILE, "original_invoice": s["invoice"],
                                       "lines": [{"row": s["rows"][s["a"]], "qty": 2}]})[1]   # 2 sold, 1 already back
    c2 = api("submit_return", payload={"client_uuid": new_uuid(), "pos_profile": PROFILE, "original_invoice": s["invoice"],
                                       "lines": [{"row": s["rows"][s["b"]], "qty": 2}]})[1]   # 1 sold
    ok, f = api("find_invoice_for_return", pos_profile=PROFILE, invoice=s["invoice"])
    left = {ln["item_code"]: ln["returnable_qty"] for ln in f["invoices"][0]["lines"]} if ok else f
    R.check("P18_return_more_than_sold_refused", (c1, c2, left), ("RETURN_QTY", "RETURN_QTY", {s["a"]: 1.0, s["b"]: 1.0}))


@test
def P19_cash_out_without_reason_refused():
    c1 = api("cash_move", pos_profile=PROFILE, direction="out", amount=50, reason="   ")[1]
    c2 = api("cash_move", pos_profile=PROFILE, direction="out", amount=50)[1]
    n = len(get_list("PARIS Cash Move", ["name"], {"pos_opening_entry": OPENING["name"]}))
    R.check("P19_cash_out_without_reason_refused", (c1, c2, n), ("REASON_REQUIRED", "REASON_REQUIRED", 0))


@test
def P20_cash_move_out_and_in():
    u = new_uuid()
    ok, r = api("cash_move", pos_profile=PROFILE, direction="out", amount=50, reason="TEST bought water", client_uuid=u)
    if not ok:
        return R.check("P20_cash_move_out_and_in", r, "created")
    ok2, r2 = api("cash_move", pos_profile=PROFILE, direction="in", amount=30, reason="TEST change float from the safe")
    ok3, r3 = api("cash_move", pos_profile=PROFILE, direction="out", amount=50, reason="TEST bought water", client_uuid=u)
    ST["moves"] = 30 - 50
    R.check("P20_cash_move_out_and_in",
            (r["drawer_effect"], gl_rows("Journal Entry", r["journal_entry"]), (r2 or {}).get("drawer_effect"),
             (r3 or {}).get("status"), (r3 or {}).get("cash_move") == r["cash_move"]),
            (-50.0, sorted([(MOVE_ACC, 50.0, 0.0), (ACC["Cash"], 0.0, 50.0)]), 30.0, "duplicate", True))


def loyalty_points():
    ok, r = api("loyalty_balance", customer=LOYAL_ID)
    return r["points"] if ok else r


@test
def P21_loyalty_points_earned():
    sku, p = take(min_price=200)
    before = loyalty_points()
    ok, r = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)], customer=LOYAL_ID))
    if not ok:
        return R.check("P21_loyalty_points_earned", r, "created")
    lpe = get_list("Loyalty Point Entry", ["loyalty_points"], {"invoice": r["invoice"]})
    R.check("P21_loyalty_points_earned", ([e["loyalty_points"] for e in lpe], loyalty_points() - before if isinstance(before, int) else before),
            ([int(p // 10)], int(p // 10)))


@test
def P22_loyalty_redeem_online():
    sku, p = take(min_price=200)
    before = loyalty_points()
    ok, r = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p - 10)], customer=LOYAL_ID, redeem_loyalty_points=10))
    if not ok:
        return R.check("P22_loyalty_redeem_online", r, "created")
    inv = get_doc("Sales Invoice", r["invoice"])
    R.check("P22_loyalty_redeem_online",
            (inv["redeem_loyalty_points"], inv["loyalty_points"], inv["loyalty_amount"], inv["outstanding_amount"], loyalty_points() - before),
            (1, 10, 10.0, 0.0, -10 + int((p - 10) // 10)))


@test
def P23_loyalty_redeem_over_balance_refused():
    sku, p = take()
    pts = loyalty_points()
    pl = sale([(sku, 1, 0)], [("Cash", p)], customer=LOYAL_ID, redeem_loyalty_points=(pts if isinstance(pts, int) else 0) + 1000)
    ok, r = api("submit_invoice", payload=pl)
    R.check("P23_loyalty_redeem_over_balance_refused", (r if not ok else "accepted", loyalty_points() == pts), ("LOYALTY_BALANCE", True))


def card_balance(code):
    ok, r = api("gift_card_balance", card_code=code)
    return r["balance"] if ok else r


@test
def P24_gift_card_issue_and_topup():
    code = "TEST-GC-" + secrets.token_hex(4).upper()
    ST["card"] = code
    ok, r = api("gift_card_issue", pos_profile=PROFILE, card_code=code, amount=300, mode_of_payment="Cash")
    if not ok:
        return R.check("P24_gift_card_issue_and_topup", r, "issued")
    b1 = card_balance(code)
    ok2, r2 = api("gift_card_topup", pos_profile=PROFILE, card_code=code, amount=200, mode_of_payment="Cash")
    again = api("gift_card_issue", pos_profile=PROFILE, card_code=code, amount=10, mode_of_payment="Cash")[1]
    R.check("P24_gift_card_issue_and_topup",
            (b1, card_balance(code), gl_rows("Journal Entry", r["journal_entry"]), again),
            (300.0, 500.0, sorted([(ACC["Cash"], 300.0, 0.0), (GC_ACC, 0.0, 300.0)]), "GIFT_CARD_EXISTS"))


@test
def P25_gift_card_redeem_online():
    sku, p = take(min_price=200)
    code = ST["card"]
    ok, r = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p - 200)], gift_card={"card_code": code, "amount": 200}))
    if not ok:
        return R.check("P25_gift_card_redeem_online", r, "created")
    inv = get_doc("Sales Invoice", r["invoice"])
    R.check("P25_gift_card_redeem_online",
            (card_balance(code), sorted((x["mode_of_payment"], x["amount"]) for x in inv["payments"] if x["amount"]), inv["outstanding_amount"]),
            (300.0, sorted([("Cash", float(p - 200)), ("Gift Card", 200.0)]), 0.0))


@test
def P26_gift_card_overspend_refused():
    sku, p = take(min_qty=2)
    code = ST["card"]
    before = card_balance(code)
    pl = sale([(sku, 2, 0)], [("Cash", 2 * p - 301)], gift_card={"card_code": code, "amount": 301})
    ok, r = api("submit_invoice", payload=pl)
    R.check("P26_gift_card_overspend_refused", (r if not ok else "accepted", card_balance(code), before, len(invoices_with_uuid(pl["client_uuid"]))),
            ("GIFT_CARD_BALANCE", 300.0, 300.0, 0))


@test
def P27_offline_redemption_refused():
    code = ST["card"]
    sku, p = take()
    pts = loyalty_points()
    c1 = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p - 50)], gift_card={"card_code": code, "amount": 50}, offline=1))[1]
    lo = sale([(sku, 1, 0)], [("Cash", p - 5)], customer=LOYAL_ID, redeem_loyalty_points=5, offline_created_at=now())
    gc = sale([(sku, 1, 0)], [("Cash", p - 50)], gift_card={"card_code": code, "amount": 50}, offline_created_at=now())
    ok, res = api("sync_offline", batch=[lo, gc])
    got = [(x["status"], x.get("code")) for x in res["results"]] if ok else res
    R.check("P27_offline_redemption_refused",
            (c1, got, len(sync_issues(lo["client_uuid"], "Offline Redemption")), len(sync_issues(gc["client_uuid"], "Offline Redemption")),
             card_balance(code), loyalty_points() == pts, len(invoices_with_uuid(lo["client_uuid"])) + len(invoices_with_uuid(gc["client_uuid"]))),
            ("GIFT_CARD_OFFLINE", [("refused", "LOYALTY_OFFLINE"), ("refused", "GIFT_CARD_OFFLINE")], 1, 1, 300.0, True, 0))


@test
def P28_sync_offline_created_and_idempotent():
    a, pa = take()
    b, pb = take()
    before = {a: onhand(a, W), b: onhand(b, W)}
    batch = [sale([(a, 1, 0)], [("Cash", pa)], offline_created_at=now()),
             sale([(b, 1, 0)], [("TEST Card", pb)], customer_name="TEST Offline Buyer", customer_phone="01244444444", offline_created_at=now())]
    for x, pr in zip(batch, (pa, pb)):
        x["items"][0]["price"] = pr
    ok, r1 = api("sync_offline", batch=batch)
    ok2, r2 = api("sync_offline", batch=batch)
    s1 = [(x["status"], x["invoice"]) for x in r1["results"]] if ok else r1
    s2 = [(x["status"], x["invoice"]) for x in r2["results"]] if ok2 else r2
    names = [x[1] for x in s1] if ok else []
    R.check("P28_sync_offline_created_and_idempotent",
            ([x[0] for x in s1] if ok else s1, s2, {a: onhand(a, W) - before[a], b: onhand(b, W) - before[b]}),
            (["created", "created"], [("duplicate", n) for n in names] or "(first sync failed)", {a: -1, b: -1}))


@test
def P29_sync_stock_conflict_logged():
    sku, p = take()
    n = onhand(sku, W)
    x = sale([(sku, n + 1, 0)], [("Cash", p * (n + 1))], offline_created_at=now())
    x["items"][0]["price"] = p
    ok, r = api("sync_offline", batch=[x])
    ok2, r2 = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = invoices_with_uuid(x["client_uuid"])
    R.check("P29_sync_stock_conflict_logged",
            (res["status"], res.get("code"), [i["docstatus"] for i in inv], len(sync_issues(x["client_uuid"], "Stock")), onhand(sku, W),
             (r2["results"][0]["status"], r2["results"][0]["invoice"] == res.get("invoice")) if ok2 else r2),
            ("review", "INSUFFICIENT_STOCK", [0], 1, n, ("review", True)))


@test
def P30_sync_price_conflict_logged():
    sku, p = take()
    old = p - 20
    x = sale([(sku, 1, 0)], [("Cash", old)], offline_created_at=now())
    x["items"][0]["price"] = old
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = get_doc("Sales Invoice", res["invoice"]) if res.get("invoice") else {}
    R.check("P30_sync_price_conflict_logged",
            (res["status"], inv.get("docstatus"), inv.get("grand_total"), len(sync_issues(x["client_uuid"], "Price"))),
            ("created", 1, float(old), 1))


@test
def P31_whatsapp_stub_queued():
    inv = ST.get("p06_invoice")
    ok, r1 = api("queue_whatsapp_invoice", invoice=inv)
    ok2, r2 = api("queue_whatsapp_invoice", invoice=inv)
    no_phone = (ST["p05"][1] or {}).get("invoice") if isinstance(ST.get("p05", (0, 0))[1], dict) else None
    c3 = api("queue_whatsapp_invoice", invoice=no_phone)[1] if no_phone else "(P05 failed)"
    msgs = get_list("PARIS WhatsApp Message", ["name", "status", "phone"], {"sales_invoice": inv}) if ok else []
    R.check("P31_whatsapp_stub_queued",
            ((r1 or {}).get("created") if ok else r1, (r2 or {}).get("created") if ok2 else r2, [(m["status"], m["phone"]) for m in msgs], c3),
            (True, False, [("Pending", "01011111111")], "BAD_PAYLOAD"))


@test
def P32_direct_gift_card_payment_blocked():
    sku, p = take()
    r = S.post(f"{URL}/api/resource/Sales Invoice", timeout=300, json={
        "doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "is_pos": 1, "is_created_using_pos": 1, "pos_profile": PROFILE,
        "update_stock": 1, "posting_date": today, "set_warehouse": wh(W), "selling_price_list": "TEST RETAIL", "currency": "EGP",
        "taxes": [], "docstatus": 1, "account_for_change_amount": ACC["Cash"],
        "items": [{"item_code": sku, "qty": 1, "price_list_rate": p, "rate": p, "warehouse": wh(W)}],
        "payments": [{"mode_of_payment": "Gift Card", "amount": p, "account": GC_ACC}]})
    R.check("P32_direct_gift_card_payment_blocked", (r.status_code >= 400, "GIFT_CARD_API_ONLY" in r.text), (True, True))


@test
def P33_user_not_on_profile_refused():
    user, pw = "pos.api.other@test.example", "Test-" + secrets.token_hex(8)
    if not get_list("User", ["name"], {"name": user}):
        insert({"doctype": "User", "email": user, "first_name": "TEST", "last_name": "Other", "send_welcome_email": 0, "new_password": pw,
                "roles": [{"role": r} for r in ("Sales User", "Accounts User", "Stock User")]})
    else:
        put(f"User/{user}", {"new_password": pw})
    other = requests.Session()
    other.post(URL + "/api/method/login", data={"usr": user, "pwd": pw}, timeout=60).raise_for_status()
    R.check("P33_user_not_on_profile_refused", api("bootstrap", sess=other, pos_profile=PROFILE)[1], "PERMISSION")


@test
def P35_customer_balance_endpoint_and_cache():
    cust, unpaid = ST.get("credit_customer"), ST.get("credit_unpaid")
    if not cust:
        return R.check("P35_customer_balance_endpoint_and_cache", "(P10 failed: no credit customer)", "balance")
    ok, b = api("customer_balance", customer=cust, pos_profile=PROFILE)
    ok2, boot = api("bootstrap", pos_profile=PROFILE)
    row = next((c for c in boot["customers"] if c["customer"] == cust), {}) if ok2 else {}
    R.check("P35_customer_balance_endpoint_and_cache",
            ((b["outstanding"], b["credit_limit"], b["available_credit"], bool(b["balance_as_of"])) if ok else b,
             (row.get("outstanding"), row.get("credit_limit"), bool(row.get("balance_as_of"))) if ok2 else boot),
            ((float(unpaid), float(DEFAULT_CREDIT), float(DEFAULT_CREDIT - unpaid), True), (float(unpaid), float(DEFAULT_CREDIT), True)))


@test
def P36_offline_credit_accepted_at_sync():
    sku, p = take(min_price=200)
    x = sale([(sku, 1, 0)], [("Cash", 50)], customer_name="TEST Offline Credit", customer_phone="01555555555", offline_created_at=now())
    x["items"][0]["price"] = p
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = get_doc("Sales Invoice", res["invoice"]) if res.get("invoice") else {}
    R.check("P36_offline_credit_accepted_at_sync",
            (res["status"], inv.get("docstatus"), inv.get("outstanding_amount"), inv.get("paris_customer_phone"),
             len(get_list("PARIS Sync Issue", ["name"], {"client_uuid": x["client_uuid"]})) if ok else None),
            ("created", 1, float(p - 50), "01555555555", 0))


@test
def P37_offline_credit_over_limit_posted_and_logged():
    cust = ST.get("credit_customer")
    if not cust:
        return R.check("P37_offline_credit_over_limit_posted_and_logged", "(P10 failed: no credit customer)", "posted")
    ok0, b = api("customer_balance", customer=cust, pos_profile=PROFILE)
    before = b["outstanding"] if ok0 else 0
    lines, total = [], 0
    while before + total <= DEFAULT_CREDIT:
        sku, p = take(min_qty=2)
        lines.append((sku, 2, 0))
        total += 2 * p
    x = sale(lines, [("Cash", 0)], customer_name="TEST Credit Buyer", customer_phone="01022222222", offline_created_at=now())
    for ln in x["items"]:
        ln["price"] = PRICE[ln["item_code"]]
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = get_doc("Sales Invoice", res["invoice"]) if res.get("invoice") else {}
    ok2, after = api("customer_balance", customer=cust, pos_profile=PROFILE)
    R.check("P37_offline_credit_over_limit_posted_and_logged",
            (res["status"], res.get("code"), inv.get("docstatus"), inv.get("customer"), inv.get("outstanding_amount"),
             len(sync_issues(x["client_uuid"], "credit_limit_exceeded")), after["outstanding"] if ok2 else after),
            ("created", "CREDIT_LIMIT_EXCEEDED", 1, cust, float(total), 1, float(before + total)))


@test
def P34_closing_counts_cash_moves_and_gift_cards():
    """Close the shift with the counted cash exactly equal to opening + sales cash + cash moves + gift-card cash:
    the PARIS closing check must accept it and post no cash difference."""
    end = (datetime.datetime.now() + datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    sess = call("erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices", start=OPENING["period_start_date"], end=end,
                pos_profile=PROFILE, user="Administrator")
    paid = {p["mode_of_payment"]: p["amount"] for p in sess["payments"]}
    moves = sum((1 if m["direction"] == "In" else -1) * m["amount"]
                for m in get_list("PARIS Cash Move", ["direction", "amount"], {"pos_opening_entry": OPENING["name"], "docstatus": 1}))
    gift = sum(e["amount"] for e in get_list("PARIS Gift Card Entry", ["amount"], {"pos_opening_entry": OPENING["name"], "mode_of_payment": "Cash",
                                                                                     "entry_type": ["in", ["Issue", "Top Up"]]}))
    info(f"closing: invoice payments {paid}; cash moves {moves}; gift card cash {gift}")
    recon = []
    for b in OPENING["balance_details"]:
        m = b["mode_of_payment"]
        exp = b["opening_amount"] + paid.get(m, 0) + ((moves + gift) if m == "Cash" else 0)
        recon.append({"mode_of_payment": m, "opening_amount": b["opening_amount"], "expected_amount": exp, "closing_amount": exp, "difference": 0})
    inv = sess["invoices"]
    try:
        cl = insert({"doctype": "POS Closing Entry", "pos_opening_entry": OPENING["name"], "period_start_date": OPENING["period_start_date"],
                     "period_end_date": end, "posting_date": today, "company": COMPANY, "pos_profile": PROFILE, "user": "Administrator",
                     "grand_total": sum(i["grand_total"] for i in inv), "net_total": sum(i["net_total"] for i in inv),
                     "total_quantity": sum(i["total_qty"] for i in inv), "payment_reconciliation": recon, "docstatus": 1,
                     "sales_invoices": [{"sales_invoice": i["name"], "posting_date": i["posting_date"], "customer": i["customer"],
                                         "grand_total": i["grand_total"], "is_return": i["is_return"], "return_against": i["return_against"]}
                                        for i in inv if i["doctype"] == "Sales Invoice"]})
        cl = get_doc("POS Closing Entry", cl["name"])
        got = (cl["docstatus"], cl.get("paris_cash_difference_je") or None, moves != 0 and gift != 0)
    except RuntimeError as e:
        got = "refused: " + str(e)[:300]
    R.check("P34_closing_counts_cash_moves_and_gift_cards", got, (1, None, True))


for fn in TESTS:
    try:
        fn()
    except Exception as e:
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_pos_api.json")
