"""Integration tests for the PARIS cashier API (paris_erp.api.pos, contract in docs/PARIS_POS_API.md), through
ERPNext's REST API on the throwaway CI site. TEST data only, branch TEST-WH-BR4, POS Profile "TEST POS API".
Every result is a "CHECK paris_pos <name>=PASS|FAIL|NOT TESTED expected=... actual=..." line measured from the system.
A test that raises is recorded as FAIL with the exception, so a missing API shows up as FAIL lines, not a crash.

Who calls what (review finding 8): every sale, return, cash move, gift card and sync call runs as the least-privilege
TEST cashier of PR #1 (Sales User, Sales Manager, Stock User + "TEST PARIS Cashier" with Sales Invoice read/write/create/
submit and POS Profile read; no Accounts role, no System Manager). Administrator only prepares TEST masters, reads the
results, and runs the admin-only tests (P32 direct REST invoice, P33 other user, manager approvals, Item Price change)."""
import datetime
import json
import pathlib
import re
import secrets
import sys
import threading
import time
import traceback
import uuid

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from erp_api import ABBR, COMPANY, S, URL, call, get_doc, get_list, insert, onhand, wh  # noqa: E402
from erp_setup import ensure_pos_masters  # noqa: E402

R = Report("paris_pos")
API = "paris_erp.api.pos."
W, W2 = "TEST-WH-BR4", "TEST-WH-BR5"
PROFILE, PROFILE_B = "TEST POS API", "TEST POS API B"
CUST = "TEST Walk-in Customer"
LOYAL = "TEST Loyal Customer"
MAX_DISC = 15                  # cashier cap
MAX_DISC_MANAGER = 25          # owner decision 28 Nov: managers get a higher cap
MANAGER_LIMIT = 1000           # credit limit a manager gives a customer (new customers start at 0, finding 7)
CAP = 500                      # PARIS cash move cap per move (POS Profile default)
GC_ACC = f"TEST Gift Card Liability - {ABBR}"
MOVE_ACC = f"TEST Cash In Out - {ABBR}"
REASON_OUT, REASON_IN = "TEST Petty Expenses", "TEST Change Float"
OPENING_CASH = 500.0
CASHIER, CASHIER2, MANAGER = "pos.cashier@test.example", "pos.cashier2@test.example", "pos.manager@test.example"
CASHIER_ROLE = "TEST PARIS Cashier"
# Review 2 P01 / D-027: the dedicated least-privilege PARIS Cashier role (permissions set by the app's install); no Sales
# User, Sales Manager or Stock User, which let a cashier move stock without a sale.
CASHIER_ROLES = ["PARIS Cashier"]
CASHIER_ROLE_PERMS = {"Sales Invoice": ["read", "write", "create", "submit"], "POS Profile": ["read"]}
APPROVER_ROLE = "PARIS Branch Manager"
today = datetime.date.today().isoformat()
ST = {}   # state shared between tests


def info(msg):
    print(f"INFO paris_pos {msg}", flush=True)


def now(delta_seconds=0):
    return (datetime.datetime.now() + datetime.timedelta(seconds=delta_seconds)).strftime("%Y-%m-%d %H:%M:%S")


def new_uuid():
    return str(uuid.uuid4())


# ---------------- REST helpers ----------------
def api(method, sess=None, **data):
    """Call a paris_erp.api.pos method (as the cashier unless sess is given). (ok, message) or (False, CODE)."""
    sess = sess or C
    payload = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in data.items() if v is not None}
    r = sess.post(f"{URL}/api/method/{API}{method}", data=payload, timeout=900)
    if r.status_code < 400:
        return True, r.json().get("message")
    m = re.search(r"\[([A-Z_]+)\]", r.text)
    code = m.group(1) if m else f"http{r.status_code}:{' '.join(r.text.split())[:200]}"
    return False, code


def put(path, data, sess=S):
    r = sess.put(f"{URL}/api/resource/{path}", json=data, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"update {path} -> {r.status_code}: {r.text[:300]}")
    return r.json()["data"]


def insert_as(sess, doc):
    r = sess.post(f"{URL}/api/resource/{doc['doctype']}", json=doc, timeout=300)
    if r.status_code >= 400:
        raise RuntimeError(f"insert {doc['doctype']} -> {r.status_code}: {r.text[:300]}")
    return r.json()["data"]


def try_setup(label, fn):
    try:
        return fn()
    except Exception as e:   # the red run has older app code; setup must not stop the tests from reporting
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


def login(user, pw):
    s = requests.Session()
    s.post(URL + "/api/method/login", data={"usr": user, "pwd": pw}, timeout=60).raise_for_status()
    return s


# ---------------- TEST masters (Administrator) ----------------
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


def ensure_user(email, roles, pw):
    for r in roles:
        if not get_list("Role", ["name"], {"name": r}):
            insert({"doctype": "Role", "role_name": r, "desk_access": 1})
    if get_list("User", ["name"], {"name": email}):
        put(f"User/{email}", {"new_password": pw, "roles": [{"role": r} for r in roles]})
    else:
        insert({"doctype": "User", "email": email, "first_name": "TEST", "last_name": email.split("@")[0], "send_welcome_email": 0,
                "new_password": pw, "roles": [{"role": r} for r in roles]})


def ensure_cashier_role():
    if not get_list("Role", ["name"], {"name": CASHIER_ROLE}):
        insert({"doctype": "Role", "role_name": CASHIER_ROLE, "desk_access": 1})
    PM = "frappe.core.page.permission_manager.permission_manager."
    for dt, ptypes in CASHIER_ROLE_PERMS.items():
        if not get_list("Custom DocPerm", ["name"], {"parent": dt, "role": CASHIER_ROLE, "permlevel": 0}):
            call(PM + "add", parent=dt, role=CASHIER_ROLE, permlevel=0)
        for p in ptypes:
            call(PM + "update", doctype=dt, role=CASHIER_ROLE, permlevel=0, ptype=p, value=1)


def ensure_profile(name, warehouse, users, default_user=None):
    """ERPNext allows a user to be the default on one POS Profile only."""
    if not get_list("POS Profile", ["name"], {"name": name}):
        insert({"doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": CUST, "warehouse": wh(warehouse), "currency": "EGP",
                "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC,
                "cost_center": CC, "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1,
                "account_for_change_amount": ACC["Cash"],
                "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                             {"mode_of_payment": "Gift Card", "default": 0}],
                "applicable_for_users": [{"user": u, "default": 1 if u == default_user else 0} for u in users]})
    try_setup(f"{name} discount limits and cash move cap", lambda: put(f"POS Profile/{name}", {
        "paris_max_discount_percent": MAX_DISC, "paris_max_discount_percent_manager": MAX_DISC_MANAGER, "paris_cash_move_cap": CAP}))


def open_shift(profile, sess, user=CASHIER):
    return insert_as(sess, {"doctype": "POS Opening Entry", "period_start_date": now(), "posting_date": today, "company": COMPANY,
                            "pos_profile": profile, "user": user, "docstatus": 1,
                            "balance_details": [{"mode_of_payment": "Cash", "opening_amount": OPENING_CASH},
                                                {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                                {"mode_of_payment": "Gift Card", "opening_amount": 0}]})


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
DIFF_ACC = account("TEST Cash Difference", "Indirect Expenses", None, "Expense")
try_setup("company cash difference account", lambda: put(f"Company/{COMPANY}", {"paris_cash_difference_account": DIFF_ACC}))
# Finding 7: a site set up with the first version of the app may still carry a default credit limit for new customers.
# It must have no effect: a customer the cashier creates starts with no credit (P10).
try_setup("old default credit limit setting", lambda: put("PARIS Settings/PARIS Settings", {"default_credit_limit": MANAGER_LIMIT}))
for rname, direction in ((REASON_OUT, "Out"), (REASON_IN, "In")):
    try_setup(f"cash move reason {rname}", lambda rname=rname, direction=direction: get_list("PARIS Cash Move Reason", ["name"], {"name": rname}) or insert(
        {"doctype": "PARIS Cash Move Reason", "reason_name": rname, "company": COMPANY, "account": MOVE_ACC, "direction": direction, "enabled": 1}))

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
try_setup("loyal customer mobile", lambda: put(f"Customer/{LOYAL_ID}", {"paris_mobile": "01099999999"}))   # owner decision 4: name + phone
LOYAL_NO_PHONE = "TEST Loyal No Phone"
if not get_list("Customer", ["name"], {"customer_name": LOYAL_NO_PHONE}):
    insert({"doctype": "Customer", "customer_name": LOYAL_NO_PHONE, "customer_type": "Individual",
            "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
            "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"], "loyalty_program": "TEST Loyalty"})
LOYAL_NO_PHONE_ID = get_list("Customer", ["name"], {"customer_name": LOYAL_NO_PHONE})[0]["name"]

PW = {u: "Test-" + secrets.token_hex(8) for u in (CASHIER, CASHIER2, MANAGER)}
ensure_cashier_role()
ensure_user(CASHIER, CASHIER_ROLES, PW[CASHIER])
ensure_user(CASHIER2, CASHIER_ROLES, PW[CASHIER2])
# The manager sells in a shift of their own (P48), so they also hold the cashier roles; APPROVER_ROLE is what makes them a manager.
ensure_user(MANAGER, CASHIER_ROLES + [APPROVER_ROLE], PW[MANAGER])
# Owner decision D-025 #3: a manager approves only in a branch whose POS Profile lists him, so the manager (who approves
# PROFILE's cash moves and cancels its gift cards in P39/P40) is listed on PROFILE (branch BR4) as well as on PROFILE_B.
ensure_profile(PROFILE, W, [CASHIER, CASHIER2, MANAGER], default_user=CASHIER)
ensure_profile(PROFILE_B, W2, [CASHIER2, MANAGER], default_user=MANAGER)    # ERPNext: one open shift per user
C = login(CASHIER, PW[CASHIER])
C2 = login(CASHIER2, PW[CASHIER2])
M = login(MANAGER, PW[MANAGER])
CASHIER_HAS = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": CASHIER, "parenttype": "User"}, parent="User"))
info(f"cashier {CASHIER} roles: {CASHIER_HAS}")
OPENING = open_shift(PROFILE, C)
info(f"cashier opened shift {OPENING['name']} on {PROFILE} ({W}); payment accounts {ACC}")

PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(min_qty=1, min_price=0, warehouse=W):
    """A variant with at least min_qty on hand in the warehouse and a retail price >= min_price that no test used."""
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(warehouse), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: b["item_code"]):
        s = b["item_code"]
        if s not in _used and PRICE.get(s, 0) >= min_price:
            _used.add(s)
            return s, PRICE[s]
    raise RuntimeError(f"no TEST item with {min_qty} on hand and price >= {min_price} left in {warehouse}")


def sale(lines, payments, profile=PROFILE, **extra):
    """lines: [(sku, qty, discount%)]; payments: [(mode, amount)]."""
    p = {"client_uuid": new_uuid(), "pos_profile": profile,
         "items": [{"item_code": s, "qty": q, "discount_percentage": d} for s, q, d in lines],
         "payments": [{"mode_of_payment": m, "amount": a} for m, a in payments]}
    p.update(extra)
    return p


def offline(lines, payments, **extra):
    """An offline sale as the cashier screen queues it: marked offline, with the time it was made."""
    # now(), not a few seconds back: on a fast runner the shift may have opened less than 5 s earlier, and a sale from
    # before the shift opened is (correctly) kept for review as BEFORE_SHIFT. The future tolerance is 5 minutes.
    extra.setdefault("offline_created_at", now())
    return sale(lines, payments, offline=1, **extra)


def parallel(fns):
    out = [None] * len(fns)

    def run(i, fn):
        try:
            out[i] = fn()
        except Exception as e:
            out[i] = ("exception", str(e)[:200])
    ts = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(fns)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return out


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
             inv["customer"], onhand(sku, W) - before, inv["owner"]),
            ("created", 1, float(p), float(p + 50), 50.0, 0.0, CUST, -1, CASHIER))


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
def P10_new_customer_has_no_credit_until_a_manager_sets_a_limit():
    """Finding 7: a customer the cashier creates starts with credit limit 0."""
    a, pa = take(min_price=200)
    first = sale([(a, 1, 0)], [("Cash", 100)], customer_name="TEST Credit Buyer", customer_phone="01022222222")
    c1 = api("submit_invoice", payload=first)[1]
    created_by_refusal = get_list("Customer", ["name"], {"paris_mobile": "01022222222"})
    b, pb = take()
    ok, cash = api("submit_invoice", payload=sale([(b, 1, 0)], [("Cash", pb)], customer_name="TEST Credit Buyer", customer_phone="01022222222"))
    cust = get_doc("Customer", cash["customer"]) if ok else {}
    limits = [c["credit_limit"] for c in cust.get("credit_limits", []) if c["company"] == COMPANY and c["credit_limit"]]
    if ok:   # the manager (TEST data: Administrator) gives the customer a limit
        cust["credit_limits"] = [c for c in cust.get("credit_limits", []) if c["company"] != COMPANY] + [{"company": COMPANY, "credit_limit": MANAGER_LIMIT}]
        put(f"Customer/{cust['name']}", {"credit_limits": cust["credit_limits"],
                                          "paris_credit_limit_reason": f"TEST P-test manager gives a credit limit, run {new_uuid()[:6]}"})
    c, pc = take(min_price=200)
    ok3, r = api("submit_invoice", payload=sale([(c, 1, 0)], [("Cash", 100)], customer_name="TEST Credit Buyer", customer_phone="010 2222 2222"))
    inv = get_doc("Sales Invoice", r["invoice"]) if ok3 else {}
    ST["credit_customer"], ST["credit_unpaid"] = (inv.get("customer"), pc - 100) if ok3 else (None, 0)
    R.check("P10_new_customer_has_no_credit_until_a_manager_sets_a_limit",
            (c1, len(created_by_refusal), (cash or {}).get("status") if ok else cash, limits,
             (inv.get("docstatus"), inv.get("outstanding_amount"), inv.get("paris_customer_phone")) if ok3 else r),
            ("CREDIT_LIMIT", 0, "created", [], (1, float(pc - 100), "01022222222")))


@test
def P11_credit_over_limit_refused():
    prior = ST.get("credit_unpaid", 0)
    lines, total = [], 0
    while total + prior <= MANAGER_LIMIT:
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
    pl["items"][0]["price"] = 1.0       # a client price is ignored; the server price list rules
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
             onhand(s["a"], W) - before, [(p["mode_of_payment"], p["amount"]) for p in ret["payments"] if p["amount"]], ret["outstanding_amount"]),
            (1, s["invoice"], -float(s["pa"]), [(s["a"], -1.0)], 1, [("Cash", -float(s["pa"]))], 0.0))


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
def P19_cash_move_reason_required_from_the_fixed_list():
    c1 = api("cash_move", pos_profile=PROFILE, direction="out", amount=50, reason="   ")[1]
    c2 = api("cash_move", pos_profile=PROFILE, direction="out", amount=50)[1]
    c3 = api("cash_move", pos_profile=PROFILE, direction="out", amount=50, reason="TEST any free text")[1]
    c4 = api("cash_move", pos_profile=PROFILE, direction="out", amount=50, reason=REASON_IN)[1]     # a cash-in reason
    n = len(get_list("PARIS Cash Move", ["name"], {"pos_opening_entry": OPENING["name"]}))
    R.check("P19_cash_move_reason_required_from_the_fixed_list", (c1, c2, c3, c4, n),
            ("REASON_REQUIRED", "REASON_REQUIRED", "REASON_UNKNOWN", "REASON_UNKNOWN", 0))


@test
def P20_cash_move_out_and_in():
    u = new_uuid()
    ok, r = api("cash_move", pos_profile=PROFILE, direction="out", amount=50, reason=REASON_OUT, note="TEST bought water", client_uuid=u)
    if not ok:
        return R.check("P20_cash_move_out_and_in", r, "created")
    ok2, r2 = api("cash_move", pos_profile=PROFILE, direction="in", amount=30, reason=REASON_IN)
    ok3, r3 = api("cash_move", pos_profile=PROFILE, direction="out", amount=50, reason=REASON_OUT, client_uuid=u)
    R.check("P20_cash_move_out_and_in",
            (r["status"], r["drawer_effect"], gl_rows("Journal Entry", r["journal_entry"]), (r2 or {}).get("drawer_effect"),
             (r3 or {}).get("status"), (r3 or {}).get("cash_move") == r["cash_move"]),
            ("created", -50.0, sorted([(MOVE_ACC, 50.0, 0.0), (ACC["Cash"], 0.0, 50.0)]), 30.0, "duplicate", True))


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


def card_balance(code, sess=None):
    ok, r = api("gift_card_balance", sess=sess, pos_profile=PROFILE, card_code=code)
    return r["balance"] if ok else r


def issue_card(amount):
    ok, r = api("gift_card_issue", pos_profile=PROFILE, amount=amount, mode_of_payment="Cash")
    return (r["card_code"], r) if ok else (None, r)


@test
def P24_gift_card_issue_random_code_and_topup():
    ok, r = api("gift_card_issue", pos_profile=PROFILE, card_code="TEST-CHOSEN-BY-CASHIER", amount=300, mode_of_payment="Cash")
    if not ok:
        return R.check("P24_gift_card_issue_random_code_and_topup", r, "issued")
    code = r["card_code"]
    ST["card"] = code
    b1 = card_balance(code)
    ok2, r2 = api("gift_card_topup", pos_profile=PROFILE, card_code=code, amount=200, mode_of_payment="Cash")
    R.check("P24_gift_card_issue_random_code_and_topup",
            (bool(re.fullmatch(r"GC-[A-HJ-NP-Z2-9]{12}", code)), b1, card_balance(code), gl_rows("Journal Entry", r["journal_entry"]),
             get_doc("Journal Entry", r["journal_entry"]).get("paris_gift_card_entry") == r["entry"]),
            (True, 300.0, 500.0, sorted([(ACC["Cash"], 300.0, 0.0), (GC_ACC, 0.0, 300.0)]), True))
    # owner decision 5: no expiry for now (provisional until the accountant reviews gift-card accounting)
    R.check("P24b_gift_card_has_no_expiry", sorted(k for k in get_doc("PARIS Gift Card", code) if "expir" in k or "valid" in k), [])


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
def P27_offline_redemption_refused_but_sale_kept_for_review():
    code = ST["card"]
    sku, p = take()
    pts = loyalty_points()
    c1 = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p - 50)], gift_card={"card_code": code, "amount": 50}, offline=1))[1]
    lo = offline([(sku, 1, 0)], [("Cash", p - 5)], customer=LOYAL_ID, redeem_loyalty_points=5)
    gc = offline([(sku, 1, 0)], [("Cash", p - 50)], gift_card={"card_code": code, "amount": 50})
    ok, res = api("sync_offline", batch=[lo, gc])
    got = [(x["status"], x.get("code")) for x in res["results"]] if ok else res
    inv = invoices_with_uuid(lo["client_uuid"]) + invoices_with_uuid(gc["client_uuid"])
    R.check("P27_offline_redemption_refused_but_sale_kept_for_review",
            (c1, got, len(sync_issues(lo["client_uuid"], "Offline Redemption")), len(sync_issues(gc["client_uuid"], "Offline Redemption")),
             card_balance(code), loyalty_points() == pts, sorted(i["docstatus"] for i in inv)),
            ("GIFT_CARD_OFFLINE", [("review", "LOYALTY_OFFLINE"), ("review", "GIFT_CARD_OFFLINE")], 1, 1, 300.0, True, [0, 0]))


@test
def P28_sync_offline_created_and_idempotent():
    a, pa = take()
    b, pb = take()
    before = {a: onhand(a, W), b: onhand(b, W)}
    batch = [offline([(a, 1, 0)], [("Cash", pa)]),
             offline([(b, 1, 0)], [("TEST Card", pb)], customer_name="TEST Offline Buyer", customer_phone="01244444444")]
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
    x = offline([(sku, n + 1, 0)], [("Cash", p * (n + 1))])
    ok, r = api("sync_offline", batch=[x])
    ok2, r2 = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = invoices_with_uuid(x["client_uuid"])
    R.check("P29_sync_stock_conflict_logged",
            (res["status"], res.get("code"), [i["docstatus"] for i in inv], len(sync_issues(x["client_uuid"], "Stock")), onhand(sku, W),
             (r2["results"][0]["status"], r2["results"][0]["invoice"] == res.get("invoice")) if ok2 else r2),
            ("review", "INSUFFICIENT_STOCK", [0], 1, n, ("review", True)))


@test
def P30_sync_ignores_client_price():
    """Finding 2: a price sent by the client is ignored; the sale is priced at the server's price. A sale paid at a lower
    client price no longer balances, so it is kept as a Draft for review, never posted at the client's price."""
    sku, p = take()
    x = offline([(sku, 1, 0)], [("Cash", p - 20)])
    x["items"][0]["price"] = p - 20
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = get_doc("Sales Invoice", res["invoice"]) if res.get("invoice") else {}
    R.check("P30_sync_ignores_client_price",
            (res["status"], res.get("code"), inv.get("docstatus"), inv.get("grand_total"), (inv.get("items") or [{}])[0].get("price_list_rate"),
             len(sync_issues(x["client_uuid"], "Price"))),
            ("review", "PRICE_MISMATCH", 0, float(p), float(p), 1))


@test
def P30b_sync_uses_the_price_valid_when_sold_offline():
    sku, p = take()
    ST["since"] = now(-1)
    sold_at = now(-1)
    time.sleep(2)
    ip = get_list("Item Price", ["name"], {"item_code": sku, "price_list": "TEST RETAIL"})[0]["name"]
    put(f"Item Price/{ip}", {"price_list_rate": p + 40})          # the price goes up after the offline sale
    ST["repriced"] = (sku, p + 40)
    info(f"P30b {sku} sold at {sold_at} for {p}, price now {p + 40}; price log: "
         + str(try_setup("price log", lambda: get_list("PARIS Price Change", ["old_rate", "new_rate", "creation"], {"item_code": sku}))))
    x = offline([(sku, 1, 0)], [("Cash", p)], offline_created_at=sold_at)
    x["items"][0]["price"] = p + 999                                # ignored
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = get_doc("Sales Invoice", res["invoice"]) if res.get("invoice") else {}
    R.check("P30b_sync_uses_the_price_valid_when_sold_offline",
            (res["status"], inv.get("docstatus"), inv.get("grand_total"), len(sync_issues(x["client_uuid"]))),
            ("created", 1, float(p), 0))


@test
def P30c_sync_discount_cap_against_server_price():
    sku, p = take()
    x = offline([(sku, 1, MAX_DISC + 5)], [("Cash", round(p * (1 - (MAX_DISC + 5) / 100), 2))])
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = invoices_with_uuid(x["client_uuid"])
    R.check("P30c_sync_discount_cap_against_server_price",
            (res["status"], res.get("code"), [i["docstatus"] for i in inv], len(sync_issues(x["client_uuid"]))),
            ("review", "DISCOUNT_OVER_LIMIT", [0], 1))


@test
def P30d_sync_accepts_only_entries_marked_offline():
    sku, p = take()
    x = sale([(sku, 1, 0)], [("Cash", p)], offline_created_at=now(-5))     # not marked offline
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    R.check("P30d_sync_accepts_only_entries_marked_offline",
            (res["status"], res.get("code"), len(invoices_with_uuid(x["client_uuid"])), len(sync_issues(x["client_uuid"]))),
            ("refused", "NOT_OFFLINE", 0, 0))


@test
def P30e_sync_implausible_time_kept_for_review():
    sku, p = take()
    fut = offline([(sku, 1, 0)], [("Cash", p)], offline_created_at=now(86400))
    missing = offline([(sku, 1, 0)], [("Cash", p)])
    missing.pop("offline_created_at")
    ok, r = api("sync_offline", batch=[fut, missing])
    got = [(x["status"], x.get("code")) for x in r["results"]] if ok else r
    inv = invoices_with_uuid(fut["client_uuid"]) + invoices_with_uuid(missing["client_uuid"])
    R.check("P30e_sync_implausible_time_kept_for_review",
            (got, sorted(i["docstatus"] for i in inv), len(sync_issues(fut["client_uuid"], "Timestamp")), len(sync_issues(missing["client_uuid"], "Timestamp"))),
            ([("review", "OFFLINE_TIME"), ("review", "OFFLINE_TIME")], [0, 0], 1, 1))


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
    """Admin-only: a Sales Invoice with a Gift Card payment created directly through REST (not the API)."""
    sku, p = take()
    r = S.post(f"{URL}/api/resource/Sales Invoice", timeout=300, json={
        "doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "is_pos": 1, "is_created_using_pos": 0, "pos_profile": PROFILE,
        "update_stock": 1, "posting_date": today, "set_warehouse": wh(W), "selling_price_list": "TEST RETAIL", "currency": "EGP",
        "taxes": [], "docstatus": 1, "account_for_change_amount": ACC["Cash"],
        # D-025 #1: without a written reason the POS guard refuses it first (POS_API_ONLY); with one it is an allowed,
        # logged exception, so what is left to refuse it is the gift card guard this test is about.
        "paris_exception_reason": "TEST P32 direct invoice with a gift card payment",
        "items": [{"item_code": sku, "qty": 1, "price_list_rate": p, "rate": p, "warehouse": wh(W)}],
        "payments": [{"mode_of_payment": "Gift Card", "amount": p, "account": GC_ACC}]})
    R.check("P32_direct_gift_card_payment_blocked", (r.status_code >= 400, "GIFT_CARD_API_ONLY" in r.text), (True, True))


@test
def P33_user_not_on_profile_refused():
    """Admin creates a user who is not a cashier of the profile; every API entry point refuses before reading data."""
    user, pw = "pos.api.other@test.example", "Test-" + secrets.token_hex(8)
    ensure_user(user, ["Sales User", "Accounts User", "Stock User"], pw)
    other = login(user, pw)
    pl = ST["p05"][0]
    codes = [api("bootstrap", sess=other, pos_profile=PROFILE)[1],
             api("submit_invoice", sess=other, payload=pl)[1],                        # a known uuid: must not leak the invoice
             api("gift_card_balance", sess=other, pos_profile=PROFILE, card_code=ST.get("card") or "x")[1],
             api("cash_move", sess=other, pos_profile=PROFILE, direction="out", amount=10, reason=REASON_OUT)[1]]
    R.check("P33_user_not_on_profile_refused", codes, ["PERMISSION"] * 4)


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
            ((float(unpaid), float(MANAGER_LIMIT), float(MANAGER_LIMIT - unpaid), True), (float(unpaid), float(MANAGER_LIMIT), True)))


@test
def P36_offline_credit_accepted_at_sync_and_zero_limit_logged():
    """Owner decision: offline credit is accepted. A new customer has limit 0 (finding 7), so the sync logs it."""
    sku, p = take(min_price=200)
    x = offline([(sku, 1, 0)], [("Cash", 50)], customer_name="TEST Offline Credit", customer_phone="01555555555")
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = get_doc("Sales Invoice", res["invoice"]) if res.get("invoice") else {}
    R.check("P36_offline_credit_accepted_at_sync_and_zero_limit_logged",
            (res["status"], res.get("code"), inv.get("docstatus"), inv.get("outstanding_amount"), inv.get("paris_customer_phone"),
             len(sync_issues(x["client_uuid"], "credit_limit_exceeded")) if ok else None),
            ("created", "CREDIT_LIMIT_EXCEEDED", 1, float(p - 50), "01555555555", 1))


@test
def P37_offline_credit_over_limit_posted_and_logged():
    cust = ST.get("credit_customer")
    if not cust:
        return R.check("P37_offline_credit_over_limit_posted_and_logged", "(P10 failed: no credit customer)", "posted")
    ok0, b = api("customer_balance", customer=cust, pos_profile=PROFILE)
    before = b["outstanding"] if ok0 else 0
    lines, total = [], 0
    while before + total <= MANAGER_LIMIT:
        sku, p = take(min_qty=2)
        lines.append((sku, 2, 0))
        total += 2 * p
    x = offline(lines, [("Cash", 0)], customer_name="TEST Credit Buyer", customer_phone="01022222222")
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = get_doc("Sales Invoice", res["invoice"]) if res.get("invoice") else {}
    ok2, after = api("customer_balance", customer=cust, pos_profile=PROFILE)
    R.check("P37_offline_credit_over_limit_posted_and_logged",
            (res["status"], res.get("code"), inv.get("docstatus"), inv.get("customer"), inv.get("outstanding_amount"),
             len(sync_issues(x["client_uuid"], "credit_limit_exceeded")), after["outstanding"] if ok2 else after),
            ("created", "CREDIT_LIMIT_EXCEEDED", 1, cust, float(total), 1, float(before + total)))


@test
def P38_return_refunds_gift_card_and_points_not_cash():
    """Finding 1: a sale paid with a gift card, points and cash, returned in two halves. Each share goes back where it came
    from: the card balance and the points are restored, and only the cash share is paid out in cash."""
    code, _r = issue_card(300)
    if not code:
        return R.check("P38_return_refunds_gift_card_and_points_not_cash", _r, "card issued")
    sku, p = take(min_qty=2, min_price=200)
    pts0 = loyalty_points()
    ok, r = api("submit_invoice", payload=sale([(sku, 2, 0)], [("Cash", 2 * p - 110)], customer=LOYAL_ID, redeem_loyalty_points=10,
                                                gift_card={"card_code": code, "amount": 100}))
    if not ok:
        return R.check("P38_return_refunds_gift_card_and_points_not_cash", r, "sale created")
    ok1, f = api("find_invoice_for_return", pos_profile=PROFILE, invoice=r["invoice"])
    row = f["invoices"][0]["lines"][0]["row"] if ok1 else None
    rets, mid_card = [], None
    for i in range(2):
        okr, rr = api("submit_return", payload={"client_uuid": new_uuid(), "pos_profile": PROFILE, "original_invoice": r["invoice"],
                                                "lines": [{"row": row, "qty": 1}]})
        rets.append(rr if okr else {"error": rr})
        if i == 0:
            mid_card = card_balance(code)
    docs = [get_doc("Sales Invoice", x["return_invoice"]) for x in rets if x.get("return_invoice")]
    lpe = get_list("Loyalty Point Entry", ["invoice", "loyalty_points", "discretionary_reason"], {"customer": LOYAL_ID,
                   "invoice": ["in", [r["invoice"]] + [d["name"] for d in docs]]})
    info(f"P38 points before {pts0}, after {loyalty_points()}; point entries of the sale and its returns: {lpe}; returns: {rets}")
    pays = [sorted((pp["mode_of_payment"], pp["amount"]) for pp in d["payments"] if pp["amount"]) for d in docs]
    half_cash = -float(p - 55)
    R.check("P38_return_refunds_gift_card_and_points_not_cash",
            (pays, mid_card, card_balance(code), loyalty_points() == pts0, [d["outstanding_amount"] for d in docs],
             round(sum(pp[1] for d in pays for pp in d if pp[0] == "Cash"), 2)),
            ([[("Cash", half_cash), ("Gift Card", -50.0)]] * 2, 250.0, 300.0, True, [0.0, 0.0], round(2 * half_cash, 2)))


@test
def P39_gift_card_cancel_and_reconcile():
    """Finding 5: cancelling a gift-card sale gives the amount back to the card; the issue Journal Entry cannot be cancelled
    directly; a manager cancels an issue through the card; the balance always equals the ledger."""
    code, _r = issue_card(100)
    if not code:
        return R.check("P39_gift_card_cancel_and_reconcile", _r, "card issued")
    sku, p = take(min_price=200)
    ok, r = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p - 60)], gift_card={"card_code": code, "amount": 60}))
    after_sale = card_balance(code)
    try:   # admin cancels the sale: D-025 #1, only as a logged exception with a reason
        call("paris_erp.pos_guard.exception_action", invoice=r["invoice"], action="cancel", reason="TEST P39 admin cancels the sale")
        cancel_sale = "cancelled"
    except Exception as e:
        cancel_sale = "refused: " + str(e)[:150]
    after_cancel = card_balance(code)
    try:
        call("frappe.client.cancel", doctype="Journal Entry", name=_r["journal_entry"])
        direct = "cancelled"
    except Exception as e:
        direct = "GIFT_CARD_JE" if "GIFT_CARD_JE" in str(e) else "refused: " + str(e)[:150]
    cashier_try = api("gift_card_cancel_entry", entry=_r["entry"])[1]
    okm, m = api("gift_card_cancel_entry", sess=M, entry=_r["entry"], reason="TEST P39 card sold by mistake, money given back")
    okr, rec = api("gift_card_reconcile", sess=M)
    R.check("P39_gift_card_cancel_and_reconcile",
            (after_sale, cancel_sale, after_cancel, direct, cashier_try, (m or {}).get("balance") if okm else m,
             get_doc("Journal Entry", _r["journal_entry"])["docstatus"], (rec or {}).get("mismatches") if okr else rec),
            (40.0, "cancelled", 100.0, "GIFT_CARD_JE", "PERMISSION", 0.0, 2, []))


@test
def P40_cash_out_above_cap_needs_manager_approval():
    """Finding 6: a cash out above the profile cap (500) waits for a PARIS Branch Manager; the cashier cannot approve it."""
    ok, r = api("cash_move", pos_profile=PROFILE, direction="out", amount=CAP + 100, reason=REASON_OUT, note="TEST supplier paid in cash")
    if not ok:
        return R.check("P40_cash_out_above_cap_needs_manager_approval", r, "pending_approval")
    self_approve = api("approve_cash_move", cash_move=r["cash_move"], approve=1)[1]
    ok2, a = api("approve_cash_move", sess=M, cash_move=r["cash_move"], approve=1)
    ok3, r3 = api("cash_move", pos_profile=PROFILE, direction="out", amount=CAP + 1, reason=REASON_OUT)
    ok4, rej = api("approve_cash_move", sess=M, cash_move=(r3 or {}).get("cash_move"), approve=0) if ok3 else (False, r3)
    mv = get_doc("PARIS Cash Move", r["cash_move"])
    rejected = get_doc("PARIS Cash Move", r3["cash_move"]) if ok3 else {}
    R.check("P40_cash_out_above_cap_needs_manager_approval",
            (r["status"], r.get("journal_entry"), r["drawer_effect"], self_approve, (a or {}).get("status") if ok2 else a,
             mv["docstatus"], mv["approved_by"], gl_rows("Journal Entry", mv["journal_entry"]) if mv.get("journal_entry") else None,
             (rej or {}).get("status") if ok4 else rej, (rejected.get("docstatus"), rejected.get("approval_status"))),
            ("pending_approval", None, 0.0, "PERMISSION", "approved", 1, MANAGER,
             sorted([(MOVE_ACC, float(CAP + 100), 0.0), (ACC["Cash"], 0.0, float(CAP + 100))]), "rejected", (0, "Rejected")))


@test
def P41_close_shift_endpoint():
    """Finding 3: close_shift shows the server's expected amount (with cash moves) and takes the counted amount."""
    opening = open_shift(PROFILE_B, C2, user=CASHIER2)          # cashier 2: cashier 1 already has a shift open on profile A
    sku, p = take(warehouse=W2)
    ok, r = api("submit_invoice", sess=C2, payload=sale([(sku, 1, 0)], [("Cash", p)], profile=PROFILE_B))
    okm, mv = api("cash_move", sess=C2, pos_profile=PROFILE_B, direction="out", amount=50, reason=REASON_OUT)
    # D-025 #6 blind count: the cashier's preview has no expected amount; the closing answer shows it after the count.
    # The server's expected figure before the count is read as the branch manager (shift_summary).
    okp, pre = api("close_shift", sess=C2, pos_profile=PROFILE_B, preview=1)
    oks, summ = api("shift_summary", sess=M, pos_profile=PROFILE_B)
    cash_exp = next((x["expected_amount"] for x in summ["modes"] if x["mode_of_payment"] == "Cash"), None) if oks else summ
    blind = (pre.get("blind"), "expected_amount" in json.dumps(pre)) if okp else pre
    okc, cl = api("close_shift", sess=C2, pos_profile=PROFILE_B, counted={"Cash": OPENING_CASH + p - 50 - 20, "TEST Card": 0, "Gift Card": 0})
    doc = get_doc("POS Closing Entry", cl["closing"]) if okc else {}
    row = next((x for x in doc.get("payment_reconciliation", []) if x["mode_of_payment"] == "Cash"), {})
    R.check("P41_close_shift_endpoint",
            (ok and okm, cash_exp, blind, [m["name"] for m in pre["moves"]] if okp else None, doc.get("docstatus"), row.get("expected_amount"),
             row.get("difference"), (cl or {}).get("expected", {}).get("Cash") if okc else cl, (cl or {}).get("differences", {}).get("Cash") if okc else cl,
             bool(doc.get("paris_cash_difference_je")), (mv or {}).get("cash_move", "?") in (doc.get("paris_cash_moves") or ""),
             get_doc("POS Opening Entry", opening["name"])["status"]),
            (True, float(OPENING_CASH + p - 50), (1, False), [(mv or {}).get("cash_move")], 1, float(OPENING_CASH + p - 50), -20.0,
             float(OPENING_CASH + p - 50), -20.0, True, True, "Closed"))


@test
def P42_cashier_is_least_privilege():
    """Finding 8: the cashier has no Accounts role and cannot write the documents the API writes with ignore_permissions."""
    tries = {}
    for dt, doc in (("Journal Entry", {"voucher_type": "Journal Entry", "company": COMPANY, "posting_date": today,
                                       "accounts": [{"account": ACC["Cash"], "debit_in_account_currency": 1},
                                                    {"account": MOVE_ACC, "credit_in_account_currency": 1, "cost_center": CC}]}),
                    ("PARIS Gift Card Entry", {"gift_card": ST.get("card") or "x", "entry_type": "Top Up", "amount": 1000, "posting_date": today}),
                    ("PARIS Gift Card", {"card_code": "TEST-SELF-MADE", "company": COMPANY}),
                    ("PARIS Cash Move", {"direction": "Out", "amount": 10, "reason": REASON_OUT, "mode_of_payment": "Cash", "pos_profile": PROFILE,
                                         "pos_opening_entry": OPENING["name"], "company": COMPANY, "posting_date": today}),
                    ("PARIS Sync Issue", {"issue_type": "Error", "status": "Resolved"})):
        rr = C.post(f"{URL}/api/resource/{dt}", json=dict(doc, doctype=dt), timeout=120)
        tries[dt] = rr.status_code
    R.check("P42_cashier_is_least_privilege",
            ([r for r in CASHIER_HAS if r.startswith("Accounts") or r in ("System Manager", APPROVER_ROLE)], tries),
            ([], {"Journal Entry": 403, "PARIS Gift Card Entry": 403, "PARIS Gift Card": 403, "PARIS Cash Move": 403, "PARIS Sync Issue": 403}))


@test
def P43_concurrent_duplicate_uuid():
    """Finding 12: two requests with the same uuid at the same time give one invoice; the loser is told to retry or gets the
    duplicate, never 'refused'."""
    sku, p = take()
    before = onhand(sku, W)
    pl = sale([(sku, 1, 0)], [("Cash", p)])
    Ca, Cb = login(CASHIER, PW[CASHIER]), login(CASHIER, PW[CASHIER])
    online = parallel([lambda: api("submit_invoice", sess=Ca, payload=pl), lambda: api("submit_invoice", sess=Cb, payload=pl)])
    st_on = sorted((x[1]["status"] if x[0] else x[1]) if isinstance(x, tuple) and len(x) == 2 and x[0] in (True, False) else str(x) for x in online)
    sku2, p2 = take()
    x = offline([(sku2, 1, 0)], [("Cash", p2)])
    synced = parallel([lambda: api("sync_offline", sess=Ca, batch=[x]), lambda: api("sync_offline", sess=Cb, batch=[x])])
    st_sync = sorted(s[1]["results"][0]["status"] if s[0] else s[1] for s in synced)
    ok_on = set(st_on) <= {"created", "duplicate", "DUPLICATE_IN_PROGRESS"} and "created" in st_on
    ok_sync = set(st_sync) <= {"created", "duplicate", "retry"} and "created" in st_sync
    R.check("P43_concurrent_duplicate_uuid",
            (ok_on, len(invoices_with_uuid(pl["client_uuid"])), onhand(sku, W) - before, ok_sync, len(invoices_with_uuid(x["client_uuid"])),
             len(sync_issues(x["client_uuid"]))),
            (True, 1, -1, True, 1, 0))
    info(f"P43 statuses online={st_on} sync={st_sync}")


@test
def P44_offline_sale_after_shift_or_other_user_kept_as_draft():
    """Finding 4 (owner rule 'never drop an offline sale'): a sale made yesterday, or synced by a cashier who does not own the
    open shift, is saved as a Draft with its original date and a Sync Issue; it is not posted into today's shift."""
    sku, p = take()
    yday = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime("%Y-%m-%d 15:00:00")
    x = offline([(sku, 1, 0)], [("Cash", p)], offline_created_at=yday)
    ok, r = api("sync_offline", batch=[x])
    res = r["results"][0] if ok else {"status": r}
    inv = get_doc("Sales Invoice", res["invoice"]) if res.get("invoice") else {}
    sku2, p2 = take()
    y = offline([(sku2, 1, 0)], [("Cash", p2)])
    ok2, r2 = api("sync_offline", sess=C2, batch=[y])          # cashier 2 is on the profile but does not own the open shift
    res2 = r2["results"][0] if ok2 else {"status": r2}
    inv2 = get_doc("Sales Invoice", res2["invoice"]) if res2.get("invoice") else {}
    R.check("P44_offline_sale_after_shift_or_other_user_kept_as_draft",
            (res["status"], res.get("code"), inv.get("docstatus"), str(inv.get("posting_date")), len(sync_issues(x["client_uuid"], "Session")),
             res2["status"], res2.get("code"), inv2.get("docstatus"), len(sync_issues(y["client_uuid"], "Session"))),
            ("review", "OTHER_DAY", 0, yday[:10], 1, "review", "OTHER_USER", 0, 1))


@test
def P45_since_cache_includes_price_changes():
    """Finding 14: bootstrap(since) returns an item whose price changed even though the Item itself did not change."""
    if "repriced" not in ST:
        return R.check("P45_since_cache_includes_price_changes", "(P30b failed)", "repriced item")
    sku, newp = ST["repriced"]
    ok, b = api("bootstrap", pos_profile=PROFILE, since=ST["since"])
    row = next((i for i in b["items"] if i["item_code"] == sku), {}) if ok else {}
    R.check("P45_since_cache_includes_price_changes", (row.get("price"), len(b["items"]) < 300 if ok else b), (float(newp), True))


@test
def P46_concurrent_loyalty_redemption():
    """Finding 9: two redemptions of the whole balance at the same time; exactly one goes through."""
    pts = loyalty_points()
    if not isinstance(pts, int) or pts < 2:
        return R.check("P46_concurrent_loyalty_redemption", f"not enough points: {pts}", ">= 2 points")
    a, pa = take(min_price=200)
    b, pb = take(min_price=200)
    redeem = min(pts, 100)
    Ca, Cb = login(CASHIER, PW[CASHIER]), login(CASHIER, PW[CASHIER])
    res = parallel([lambda: api("submit_invoice", sess=Ca, payload=sale([(a, 1, 0)], [("Cash", pa - redeem)], customer=LOYAL_ID, redeem_loyalty_points=redeem)),
                    lambda: api("submit_invoice", sess=Cb, payload=sale([(b, 1, 0)], [("Cash", pb - redeem)], customer=LOYAL_ID, redeem_loyalty_points=redeem))])
    st = sorted((x[1]["status"] if x[0] else x[1]) for x in res)
    R.check("P46_concurrent_loyalty_redemption", (st, loyalty_points() >= 0), (sorted(["created", "LOYALTY_BALANCE"]), True))


@test
def P47_concurrent_returns_of_one_line():
    """Finding 10: two returns of the last returnable piece at the same time; exactly one goes through."""
    sku, p = take()
    ok, r = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)]))
    if not ok:
        return R.check("P47_concurrent_returns_of_one_line", r, "sale created")
    row = api("find_invoice_for_return", pos_profile=PROFILE, invoice=r["invoice"])[1]["invoices"][0]["lines"][0]["row"]
    Ca, Cb = login(CASHIER, PW[CASHIER]), login(CASHIER, PW[CASHIER])
    def mk(s):
        return lambda: api("submit_return", sess=s, payload={"client_uuid": new_uuid(), "pos_profile": PROFILE, "original_invoice": r["invoice"],
                                                             "lines": [{"row": row, "qty": 1}]})
    res = parallel([mk(Ca), mk(Cb)])
    st = sorted((x[1]["status"] if x[0] else x[1]) for x in res)
    n = len(get_list("Sales Invoice", ["name"], {"return_against": r["invoice"], "docstatus": 1}))
    R.check("P47_concurrent_returns_of_one_line", (st, n), (sorted(["created", "RETURN_QTY"]), 1))


@test
def P48_discount_cap_by_role():
    """Owner decision 2: the cashier cap (15) applies to a cashier; a PARIS Branch Manager gets the manager cap (25).
    D-029 #1: above the cashier cap the manager must give a clear reason (refused without one, or with a placeholder);
    a cashier never goes above his cap, even with a reason."""
    sku, p = take(warehouse=W2)
    cashier = api("submit_invoice", payload=sale([(sku, 1, MAX_DISC + 5)], [("Cash", p)], profile=PROFILE,
                                                 discount_reason="TEST P48 cashier asks for more than his cap"))[1]
    opening = try_setup("manager shift on profile B", lambda: open_shift(PROFILE_B, M, user=MANAGER))
    disc = MAX_DISC + 5
    pay = [("Cash", round(p * (1 - disc / 100), 2))]
    no_reason = api("submit_invoice", sess=M, payload=sale([(sku, 1, disc)], pay, profile=PROFILE_B))[1]
    placeholder = api("submit_invoice", sess=M, payload=sale([(sku, 1, disc)], pay, profile=PROFILE_B, discount_reason="xxxxxxxxxx"))[1]
    ok, r = api("submit_invoice", sess=M, payload=sale([(sku, 1, disc)], pay, profile=PROFILE_B,
                                                       discount_reason="TEST P48 manager: end of line piece, small mark on the sleeve"))
    over = api("submit_invoice", sess=M, payload=sale([(sku, 1, MAX_DISC_MANAGER + 5)], [("Cash", p)], profile=PROFILE_B,
                                                      discount_reason="TEST P48 manager above his own cap"))[1]
    inv = get_doc("Sales Invoice", r["invoice"]) if ok else {}
    R.check("P48_discount_cap_by_role", (cashier, bool(opening), no_reason, placeholder, (inv.get("docstatus"), inv.get("grand_total")) if ok else r, over),
            ("DISCOUNT_OVER_LIMIT", True, "DISCOUNT_REASON_REQUIRED", "REASON_QUALITY", (1, round(p * (1 - disc / 100), 2)), "DISCOUNT_OVER_LIMIT"))


@test
def P49_loyalty_only_with_name_and_phone():
    """Owner decision 4: points are earned only when the customer has a name and a phone; a walk-in earns nothing."""
    a, pa = take(min_price=200)
    b, pb = take(min_price=200)
    ok1, r1 = api("submit_invoice", payload=sale([(a, 1, 0)], [("Cash", pa)], customer=LOYAL_NO_PHONE_ID))
    ok2, r2 = api("submit_invoice", payload=sale([(b, 1, 0)], [("Cash", pb)]))                 # walk-in
    def lpe(r):
        return len(get_list("Loyalty Point Entry", ["name"], {"invoice": r["invoice"]}))
    R.check("P49_loyalty_only_with_name_and_phone", (lpe(r1) if ok1 else r1, lpe(r2) if ok2 else r2), (0, 0))

@test
def P50_return_after_earned_points_were_redeemed():
    """Lead (UI e2e U15b): a return of a loyalty sale whose earned points were already spent must go through (ERPNext's
    own return path refuses it with "Loyalty Points earned has been redeemed"); the earned points are taken back.
    A fresh customer, so the redemption can only consume the points of that one sale."""
    name = "TEST Loyal Fresh " + secrets.token_hex(3)
    insert({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "loyalty_program": "TEST Loyalty",
            "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
            "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"]})
    cust = get_list("Customer", ["name"], {"customer_name": name})[0]["name"]
    try_setup("fresh customer mobile", lambda: put(f"Customer/{cust}", {"paris_mobile": "0111" + str(secrets.randbelow(10**7)).zfill(7)}))
    a, pa = take(min_price=200)
    ok, sa = api("submit_invoice", payload=sale([(a, 1, 0)], [("Cash", pa)], customer=cust))
    if not ok:
        return R.check("P50_return_after_earned_points_were_redeemed", sa, "sale created")
    earned = get_list("Loyalty Point Entry", ["name", "loyalty_points"], {"invoice": sa["invoice"], "loyalty_points": [">", 0]})
    pts = api("loyalty_balance", customer=cust)[1]["points"]
    b, pb = take(min_price=200)
    okb, sb = api("submit_invoice", payload=sale([(b, 1, 0)], [("Cash", pb - pts)], customer=cust, redeem_loyalty_points=pts))
    spent = len(get_list("Loyalty Point Entry", ["name"], {"redeem_against": earned[0]["name"]})) if earned else 0
    before = api("loyalty_balance", customer=cust)[1]["points"]
    row = api("find_invoice_for_return", pos_profile=PROFILE, invoice=sa["invoice"])[1]["invoices"][0]["lines"][0]["row"]
    okr, rr = api("submit_return", payload={"client_uuid": new_uuid(), "pos_profile": PROFILE, "original_invoice": sa["invoice"],
                                            "lines": [{"row": row, "qty": 1}]})
    after = api("loyalty_balance", customer=cust)[1]["points"]
    info(f"P50 earned {earned}, redeemed {pts} in {(sb or {}).get('invoice') if okb else sb}, entries spent against it {spent}, "
         f"points {before} -> {after}, return {rr}")
    R.check("P50_return_after_earned_points_were_redeemed",
            (okb, spent > 0, (rr or {}).get("status") if okr else rr, after - before if okr else None),
            (True, True, "created", -int(earned[0]["loyalty_points"]) if earned else "(no points earned)"))


# ---------------- the «fast» sales invoice (design paris-erp/invoice-design.md, 24 Dec 2026): the server stays the judge
def set_price(sku, rate):
    """Administrator moves a TEST item's retail price UP to the design's example (above its TEST cost, so no price floor is reached)."""
    ip = get_list("Item Price", ["name"], {"item_code": sku, "price_list": "TEST RETAIL"})[0]["name"]
    put(f"Item Price/{ip}", {"price_list_rate": rate})
    PRICE[sku] = rate


def inv_payments(name):
    return {p["mode_of_payment"]: p["amount"] for p in get_doc("Sales Invoice", name)["payments"] if p["amount"]}


def copy_of(r):
    """The customer's copy as the screen builds it from the answer: (rows, payments, total, rounding)."""
    rows = sorted((i["item_code"], i["qty"], i["price_list_rate"], i["line_discount"], i["sales_person"]) for i in r.get("items") or [])
    return rows, {p["mode_of_payment"]: p["amount"] for p in r.get("payments") or []}, r.get("grand_total"), r.get("rounding_adjustment")


@test
def P51_invoice_1310_with_line_and_invoice_discounts_is_1250():
    """4 % off a 450 piece, 20 off a 620 piece (a fixed amount per piece), a 240 piece, 22 off the invoice: 1310 -> 1250. Cash 700 + card 550
    leaves 0. The optional address is kept on the sale; the answer carries what the copy prints, equal to the saved invoice."""
    (a, _), (b, _), (c, _) = take(min_qty=2), take(min_qty=2), take(min_qty=2)        # 2: P56 sells the same pieces again offline
    for sku, rate in ((a, 450), (b, 620), (c, 240)):
        set_price(sku, rate)
    pl = sale([(a, 1, 4), (b, 1, 0), (c, 1, 0)], [("Cash", 700), ("TEST Card", 550)], discount_amount=22, customer_address="TEST عنوان العميل 12")
    pl["items"][1]["discount_amount"] = 20
    ok, r = api("submit_invoice", payload=pl)
    ST["p51"] = (pl, r, (a, b, c))
    if not ok:
        return R.check("P51_invoice_1310_with_line_and_invoice_discounts_is_1250", r, "created")
    inv = get_doc("Sales Invoice", r["invoice"])
    rows = {i["item_code"]: (i["price_list_rate"], i["paris_line_discount"], i["qty"]) for i in inv["items"]}
    shares = round(sum(i["paris_invoice_discount_share"] * i["qty"] for i in inv["items"]), 2)
    saved = (sorted((i["item_code"], i["qty"], i["price_list_rate"], i["paris_line_discount"], i.get("paris_sales_person")) for i in inv["items"]),
             inv_payments(inv["name"]), inv["rounded_total"] or inv["grand_total"], inv["rounding_adjustment"])
    R.check("P51_invoice_1310_with_line_and_invoice_discounts_is_1250",
            (r["status"], inv["rounded_total"] or inv["grand_total"], inv["outstanding_amount"], inv["change_amount"], inv_payments(inv["name"]), rows, shares,
             inv.get("paris_customer_address"), r.get("customer_address"), copy_of(r) == saved, r.get("net_grand_total")),
            ("created", 1250.0, 0.0, 0.0, {"Cash": 700.0, "TEST Card": 550.0}, {a: (450.0, 18.0, 1.0), b: (620.0, 20.0, 1.0), c: (240.0, 0.0, 1.0)}, 22.0,
             "TEST عنوان العميل 12", "TEST عنوان العميل 12", True, 1250.0))


@test
def P52_fixed_amount_with_quantity_2_comes_off_each_piece():
    sku, p = take(min_qty=2, min_price=100)
    pl = sale([(sku, 2, 0)], [("Cash", 2 * (p - 25))])
    pl["items"][0]["discount_amount"] = 25
    ok, r = api("submit_invoice", payload=pl)
    inv = get_doc("Sales Invoice", r["invoice"]) if ok else {}
    row = (inv.get("items") or [{}])[0]
    R.check("P52_fixed_amount_with_quantity_2_comes_off_each_piece",
            (r["status"] if ok else r, row.get("qty"), row.get("rate"), row.get("paris_line_discount"), inv.get("rounded_total") or inv.get("grand_total"),
             inv.get("outstanding_amount")),
            ("created", 2.0, float(p - 25), 25.0, float(2 * (p - 25)), 0.0))


@test
def P53_both_kinds_on_one_line_or_one_invoice_refused():
    sku, p = take()
    line = sale([(sku, 1, 5)], [("Cash", p)])
    line["items"][0]["discount_amount"] = 10
    inv = sale([(sku, 1, 0)], [("Cash", p)], discount_percentage=2, discount_amount=10)
    got = [api("submit_invoice", payload=x)[1] for x in (line, inv)]
    R.check("P53_both_kinds_on_one_line_or_one_invoice_refused", (got, len(invoices_with_uuid(line["client_uuid"])) + len(invoices_with_uuid(inv["client_uuid"]))),
            (["BAD_PAYLOAD", "BAD_PAYLOAD"], 0))


@test
def P54_three_ways_at_once_and_card_above_the_total_stops():
    sku, p = take(min_price=200)
    code, _r = issue_card(50)
    three = sale([(sku, 1, 0)], [("Cash", p - 150), ("TEST Card", 100)], gift_card={"card_code": code, "amount": 50})
    ok, r = api("submit_invoice", payload=three)
    inv = get_doc("Sales Invoice", r["invoice"]) if ok else {}
    sku2, p2 = take()
    over = sale([(sku2, 1, 0)], [("TEST Card", p2 + 10)])
    over_mix = sale([(sku2, 1, 0)], [("TEST Card", p2 + 10), ("Cash", 5)])
    cash_change = sale([(sku2, 1, 0)], [("TEST Card", p2 - 20), ("Cash", 50)])
    oc, rc = api("submit_invoice", payload=cash_change)
    R.check("P54_three_ways_at_once_and_card_above_the_total_stops",
            (r["status"] if ok else r, inv_payments(inv["name"]) if inv else None, inv.get("outstanding_amount"), api("submit_invoice", payload=over)[1],
             api("submit_invoice", payload=over_mix)[1], rc.get("change_amount") if oc else rc, len(invoices_with_uuid(over["client_uuid"]))),
            ("created", {"Cash": float(p - 150), "TEST Card": 100.0, "Gift Card": 50.0}, 0.0, "PAYMENT_TOO_HIGH", "PAYMENT_TOO_HIGH", 30.0, 0))


@test
def P55_two_rows_of_one_item_stay_two_rows():
    """Two salespeople on the same item: the screen sends two rows of one item (here without salespeople: this branch has none, F5's runtime
    test proves the salespeople and the commission); the server keeps both rows, each with its own discount, and the stock goes down by 2."""
    sku, p = take(min_qty=2, min_price=100)
    before = onhand(sku, W)
    pl = sale([(sku, 1, 0), (sku, 1, 10)], [("Cash", p + round(p * 0.9, 2))])
    ok, r = api("submit_invoice", payload=pl)
    inv = get_doc("Sales Invoice", r["invoice"]) if ok else {}
    R.check("P55_two_rows_of_one_item_stay_two_rows",
            (r["status"] if ok else r, [(i["item_code"], i["qty"], i["discount_percentage"]) for i in inv.get("items", [])], before - onhand(sku, W),
             len(r.get("items") or []) if ok else None),
            ("created", [(sku, 1.0, 0.0), (sku, 1.0, 10.0)], 2, 2))


@test
def P56_offline_then_synced_equals_online():
    """The same «fast» invoice made offline, then synced: same totals, payments, address and rows as the server's own sale of it."""
    if "p51" not in ST or not isinstance(ST["p51"][1], dict):
        return R.check("P56_offline_then_synced_equals_online", "(P51 failed)", "P51's sale")
    pl, r51, (a, b, c) = ST["p51"]
    if min(onhand(x, W) for x in (a, b, c)) < 1:
        return R.check("P56_offline_then_synced_equals_online", "no stock left for the same pieces", "stock")
    x = offline([(a, 1, 4), (b, 1, 0), (c, 1, 0)], [("Cash", 700), ("TEST Card", 550)], discount_amount=22, customer_address="TEST عنوان العميل 12")
    x["items"][1]["discount_amount"] = 20
    ok, res = api("sync_offline", batch=[x])
    one = res["results"][0] if ok else {"status": res}
    inv = get_doc("Sales Invoice", one["invoice"]) if one.get("invoice") else {}
    first = get_doc("Sales Invoice", r51["invoice"])
    key = lambda d: (d.get("rounded_total") or d.get("grand_total"), d.get("outstanding_amount"), d.get("paris_customer_address"),  # noqa: E731
                     sorted((i["item_code"], i["qty"], i["rate"], i["paris_line_discount"], i["paris_invoice_discount_share"]) for i in d.get("items", [])))
    R.check("P56_offline_then_synced_equals_online", (one["status"], inv.get("docstatus"), key(inv) == key(first), inv_payments(inv["name"]) if inv else None),
            ("created", 1, True, {"Cash": 700.0, "TEST Card": 550.0}))


@test
def P57_bootstrap_carries_the_legal_line_and_the_ways():
    ok, b = api("bootstrap", pos_profile=PROFILE)
    lg = (b or {}).get("legal") if ok else b
    R.check("P57_bootstrap_carries_the_legal_line_and_the_ways",
            (sorted(lg) if isinstance(lg, dict) else lg, sorted(m["mode_of_payment"] for m in b["payment_modes"]) if ok else None),
            (["address", "commercial_register", "company", "phone", "tax_number"], ["Cash", "Gift Card", "TEST Card"]))


@test
def P34_desk_closing_after_cash_moves():
    """Finding 3: the native desk closing sends expected = opening + invoice payments (it does not know the cash moves and
    gift-card cash). The server overwrites it with its own figure; a tampered expected amount is still refused."""
    end = (datetime.datetime.now() + datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    sess = api("shift_summary", sess=S, pos_profile=PROFILE)      # D-025 #6: the cashier's preview is blind; Administrator reads it
    sess_inv = call("erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices", start=OPENING["period_start_date"], end=end,
                    pos_profile=PROFILE, user=CASHIER)
    paid = {p["mode_of_payment"]: p["amount"] for p in sess_inv["payments"]}
    server = {x["mode_of_payment"]: x["expected_amount"] for x in sess[1]["modes"]} if sess[0] else {}
    info(f"desk closing: invoice payments {paid}; server expected {server}")

    def closing(bump=0):
        recon = []
        for b in OPENING["balance_details"]:
            m = b["mode_of_payment"]
            desk = b["opening_amount"] + paid.get(m, 0) + (bump if m == "Cash" else 0)
            recon.append({"mode_of_payment": m, "opening_amount": b["opening_amount"], "expected_amount": desk,
                          "closing_amount": server.get(m, desk), "difference": server.get(m, desk) - desk})
        inv = sess_inv["invoices"]
        return {"doctype": "POS Closing Entry", "pos_opening_entry": OPENING["name"], "period_start_date": OPENING["period_start_date"],
                "period_end_date": end, "posting_date": today, "company": COMPANY, "pos_profile": PROFILE, "user": CASHIER,
                "grand_total": sum(i["grand_total"] for i in inv), "net_total": sum(i["net_total"] for i in inv),
                "total_quantity": sum(i["total_qty"] for i in inv), "payment_reconciliation": recon, "docstatus": 1,
                "sales_invoices": [{"sales_invoice": i["name"], "posting_date": i["posting_date"], "customer": i["customer"],
                                    "grand_total": i["grand_total"], "is_return": i["is_return"], "return_against": i["return_against"]}
                                   for i in inv if i["doctype"] == "Sales Invoice"]}
    # D-026 #2: the cashier cannot submit a desk closing at all any more; the same desk closing is checked as the owner's
    # logged exception (same opening, user, numbers), so the drawer / cash-difference checks below are unchanged.
    try:
        insert_as(C, closing())
        cashier_desk = "accepted"
    except RuntimeError as e:
        cashier_desk = "POS_API_ONLY" if "POS_API_ONLY" in str(e) else "refused: " + str(e)[:120]
    reason = {"paris_exception_reason": "TEST P34 desk closing as the owner's exception"}
    try:
        insert_as(S, dict(closing(bump=100), **reason))
        tampered = "accepted"
    except RuntimeError as e:
        tampered = "refused" if "mismatch" in str(e).lower() or "do not match" in str(e) else "refused: " + str(e)[:120]
    try:
        cl = get_doc("POS Closing Entry", insert_as(S, dict(closing(), **reason))["name"])
        cash = next(x for x in cl["payment_reconciliation"] if x["mode_of_payment"] == "Cash")
        got = (cl["docstatus"], cash["expected_amount"], cash["difference"], cl.get("paris_cash_difference_je") or None,
               "cash out" in (cl.get("paris_cash_moves") or "") and "gift card issue" in (cl.get("paris_cash_moves") or ""))
    except RuntimeError as e:
        got = "refused: " + str(e)[:300]
    R.check("P34_desk_closing_after_cash_moves", (cashier_desk, tampered, got),
            ("POS_API_ONLY", "refused", (1, server.get("Cash"), 0.0, None, True) if server else "(close_shift preview failed)"))


for fn in TESTS:
    try:
        fn()
    except Exception as e:
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_pos_api.json")
