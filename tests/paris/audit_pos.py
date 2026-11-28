"""INDEPENDENT ADVERSARIAL AUDIT of the PARIS cashier system (paris_erp.api.pos and the hooks it relies on).
Runs on the throwaway CI site (ERPNext 16.60.0 on MariaDB) through REST, as real least-privilege TEST users:
  AC1  TEST cashier, POS Profile "TEST AUDIT BR4"     (warehouse TEST-WH-BR4)
  AC3  TEST cashier, POS Profile "TEST AUDIT BR4 T2"  (same warehouse: a second terminal of the same branch)
  AC2  TEST cashier, POS Profile "TEST AUDIT BR5"     (warehouse TEST-WH-BR5: another branch)
  AM1  TEST branch manager of BR4 (cashier roles + PARIS Branch Manager), own profile "TEST AUDIT BR4 M"
  AACC TEST accountant (Accounts User), AACM TEST chief accountant (Accounts Manager), AOWN TEST owner (System Manager)
Administrator only prepares TEST masters and reads results. Synthetic TEST data only.
Every result is "CHECK paris_audit <id>=PASS|FAIL|NOT TESTED expected=<secure behaviour> actual=<measured>".
FAIL means the system did not behave securely (a finding), not that the test crashed (a crash is recorded too)."""
import datetime
import json
import math
import pathlib
import re
import secrets
import sys
import threading
import traceback
import uuid

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from erp_api import ABBR, COMPANY, URL, call, get_doc, get_list, insert, onhand, wh  # noqa: E402
from erp_setup import ensure_pos_masters  # noqa: E402

R = Report("paris_audit")
API = "paris_erp.api.pos."
W, W2 = "TEST-WH-BR4", "TEST-WH-BR5"
P1, P1T2, P2, PM = "TEST AUDIT BR4", "TEST AUDIT BR4 T2", "TEST AUDIT BR5", "TEST AUDIT BR4 M"
CUST = "TEST Walk-in Customer"
CAP, MAX_DISC, MAX_DISC_MANAGER = 500, 15, 25
GC_ACC = f"TEST Gift Card Liability - {ABBR}"
MOVE_ACC = f"TEST Cash In Out - {ABBR}"
REASON_OUT, REASON_IN = "TEST Petty Expenses", "TEST Change Float"
OPENING_CASH = 500.0
AC1, AC2, AC3, AM1 = "aud.cashier1@test.example", "aud.cashier2@test.example", "aud.cashier3@test.example", "aud.manager1@test.example"
AACC, AACM, AOWN = "aud.accountant@test.example", "aud.chiefaccountant@test.example", "aud.owner@test.example"
CASHIER_ROLE = "TEST PARIS Cashier"
CASHIER_ROLES = ["Sales User", "Sales Manager", "Stock User", CASHIER_ROLE]          # as PR #1 (CD11) and PR #2 (P42)
CASHIER_ROLE_PERMS = {"Sales Invoice": ["read", "write", "create", "submit"], "POS Profile": ["read"]}
APPROVER_ROLE = "PARIS Branch Manager"
today = datetime.date.today().isoformat()
ST = {}


def info(msg):
    print(f"INFO paris_audit {msg}", flush=True)


def now(delta_seconds=0):
    return (datetime.datetime.now() + datetime.timedelta(seconds=delta_seconds)).strftime("%Y-%m-%d %H:%M:%S")


def new_uuid():
    return str(uuid.uuid4())


def login(user, pw):
    s = requests.Session()
    s.post(URL + "/api/method/login", data={"usr": user, "pwd": pw}, timeout=60).raise_for_status()
    return s


def api(method, sess=None, **data):
    """(ok, message) or (False, CODE). CODE is the PARIS [CODE], else http<status>:<exc_type>."""
    sess = sess or C1
    payload = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in data.items() if v is not None}
    r = sess.post(f"{URL}/api/method/{API}{method}", data=payload, timeout=900)
    if r.status_code < 400:
        return True, r.json().get("message")
    m = re.search(r"\[([A-Z_]{3,})\]", r.text)
    if m and r.status_code < 500:
        return False, m.group(1)
    try:
        j = r.json()
        et = j.get("exc_type") or ""
        msg = " ".join(re.sub(r"<[^>]+>", " ", str(j.get("_server_messages") or j.get("exception") or "")).split())
        msg = re.sub(r'[\\"\[\]{}]|message:|title:|indicator:|raise_exception: *\d|, *red', " ", msg)
    except ValueError:
        et, msg = "", " ".join(r.text.split())
    return False, f"http{r.status_code}:{et}|{' '.join(msg.split())[:110]}"


def refused(res):
    """'refused' for any refusal, else the accepted status (for checks whose secure outcome is simply a refusal)."""
    o = out(res)
    return o if o in ("created", "ok", "approved", "duplicate", "pending_approval", "cancelled", "closed") else "refused"


def out(res):
    """One word per API result: the status when accepted, else the refusal code."""
    ok, r = res
    if ok:
        return (r or {}).get("status", "ok") if isinstance(r, dict) else "ok"
    return r


def rest(sess, verb, path, body=None, form=None):
    """Direct REST/whitelisted call outside the PARIS API: (http status, short text)."""
    if verb == "method":
        r = sess.post(f"{URL}/api/method/{path}", data=form or {}, timeout=300)
    else:
        r = sess.request(verb, f"{URL}/api/resource/{path}", json=body, timeout=300)
    return r.status_code, " ".join(r.text.split())[:160]


def denied(status):
    return "denied" if status in (401, 403, 417) or 400 <= status < 500 else ("ALLOWED" if status < 400 else f"http{status}")


def put(path, data):
    from erp_api import S
    r = S.put(f"{URL}/api/resource/{path}", json=data, timeout=120)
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
    except Exception as e:
        info(f"setup step '{label}' failed: {str(e)[:300]}")
        return None


def inv_count(u):
    return len(get_list("Sales Invoice", ["name"], {"paris_client_uuid": u}))


def parallel(fns):
    res = [None] * len(fns)
    barrier = threading.Barrier(len(fns))

    def run(i, fn):
        try:
            barrier.wait(timeout=60)
            res[i] = fn()
        except Exception as e:
            res[i] = (False, f"exception:{type(e).__name__}:{str(e)[:120]}")
    ts = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(fns)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return res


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
    PMGR = "frappe.core.page.permission_manager.permission_manager."
    for dt, ptypes in CASHIER_ROLE_PERMS.items():
        if not get_list("Custom DocPerm", ["name"], {"parent": dt, "role": CASHIER_ROLE, "permlevel": 0}):
            call(PMGR + "add", parent=dt, role=CASHIER_ROLE, permlevel=0)
        for p in ptypes:
            call(PMGR + "update", doctype=dt, role=CASHIER_ROLE, permlevel=0, ptype=p, value=1)


def ensure_profile(name, warehouse, users, default_user):
    if not get_list("POS Profile", ["name"], {"name": name}):
        insert({"doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": CUST, "warehouse": wh(warehouse), "currency": "EGP",
                "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC,
                "cost_center": CC, "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1,
                "account_for_change_amount": ACC["Cash"],
                "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                             {"mode_of_payment": "Gift Card", "default": 0}],
                "applicable_for_users": [{"user": u, "default": 1 if u == default_user else 0} for u in users]})
    try_setup(f"{name} limits", lambda: put(f"POS Profile/{name}", {
        "paris_max_discount_percent": MAX_DISC, "paris_max_discount_percent_manager": MAX_DISC_MANAGER, "paris_cash_move_cap": CAP}))


def open_shift(profile, sess, user):
    return insert_as(sess, {"doctype": "POS Opening Entry", "period_start_date": now(), "posting_date": today, "company": COMPANY,
                            "pos_profile": profile, "user": user, "docstatus": 1,
                            "balance_details": [{"mode_of_payment": "Cash", "opening_amount": OPENING_CASH},
                                                {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                                {"mode_of_payment": "Gift Card", "opening_amount": 0}]})


def customer(name, phone=None, program=None):
    if not get_list("Customer", ["name"], {"customer_name": name}):
        doc = {"doctype": "Customer", "customer_name": name, "customer_type": "Individual",
               "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
               "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"]}
        if program:
            doc["loyalty_program"] = program
        insert(doc)
    cid = get_list("Customer", ["name"], {"customer_name": name})[0]["name"]
    if phone:
        try_setup(f"{name} mobile", lambda: put(f"Customer/{cid}", {"paris_mobile": phone}))
    return cid


def set_limit(cid, limit):
    cust = get_doc("Customer", cid)
    lim = [c for c in cust.get("credit_limits", []) if c["company"] != COMPANY] + [{"company": COMPANY, "credit_limit": limit}]
    put(f"Customer/{cid}", {"credit_limits": lim})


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
for rname, direction in ((REASON_OUT, "Out"), (REASON_IN, "In")):
    try_setup(f"reason {rname}", lambda rname=rname, direction=direction: get_list("PARIS Cash Move Reason", ["name"], {"name": rname}) or insert(
        {"doctype": "PARIS Cash Move Reason", "reason_name": rname, "company": COMPANY, "account": MOVE_ACC, "direction": direction, "enabled": 1}))
if not get_list("Loyalty Program", ["name"], {"name": "TEST Loyalty"}):
    insert({"doctype": "Loyalty Program", "loyalty_program_name": "TEST Loyalty", "loyalty_program_type": "Single Tier Program",
            "from_date": today, "company": COMPANY, "conversion_factor": 1, "expense_account": LOY_EXP, "cost_center": CC,
            "collection_rules": [{"tier_name": "TEST Base", "min_spent": 0, "collection_factor": 10}]})
LOYAL_A = customer("TEST Audit Loyal A", "01055500001", "TEST Loyalty")
LOYAL_B = customer("TEST Audit Loyal B", "01055500002", "TEST Loyalty")
CRED = customer("TEST Audit Credit", "01055500003")
try_setup("credit limit", lambda: set_limit(CRED, 500))

PW = {u: "Test-" + secrets.token_hex(8) for u in (AC1, AC2, AC3, AM1, AACC, AACM, AOWN)}
ensure_cashier_role()
for u in (AC1, AC2, AC3):
    ensure_user(u, CASHIER_ROLES, PW[u])
ensure_user(AM1, CASHIER_ROLES + [APPROVER_ROLE], PW[AM1])
ensure_user(AACC, ["Accounts User"], PW[AACC])
ensure_user(AACM, ["Accounts Manager"], PW[AACM])
ensure_user(AOWN, ["System Manager"], PW[AOWN])
ensure_profile(P1, W, [AC1, AM1], AC1)      # AM1 is listed on BR4's main profile as its branch manager
ensure_profile(P1T2, W, [AC3], AC3)
ensure_profile(P2, W2, [AC2], AC2)
ensure_profile(PM, W, [AM1], AM1)
C1, C2, C3, M1 = (login(u, PW[u]) for u in (AC1, AC2, AC3, AM1))
ACCS, ACCM, OWN = (login(u, PW[u]) for u in (AACC, AACM, AOWN))
GUEST = requests.Session()
SHIFT = {}
for prof, sess, user in ((P1, C1, AC1), (P1T2, C3, AC3), (P2, C2, AC2), (PM, M1, AM1)):
    SHIFT[prof] = open_shift(prof, sess, user)["name"]
info(f"shifts {SHIFT}")
PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(min_qty=1, min_price=0, warehouse=W, exact=None):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(warehouse), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: b["item_code"]):
        s = b["item_code"]
        if s not in _used and PRICE.get(s, 0) >= min_price and (exact is None or int(b["actual_qty"]) == exact):
            _used.add(s)
            return s, float(PRICE[s])
    raise RuntimeError(f"no unused TEST item with {min_qty} on hand in {warehouse}")


def sale(lines, payments, profile=P1, **extra):
    p = {"client_uuid": new_uuid(), "pos_profile": profile,
         "items": [{"item_code": s, "qty": q, "discount_percentage": d} for s, q, d in lines],
         "payments": [{"mode_of_payment": m, "amount": a} for m, a in payments]}
    p.update(extra)
    return p


def offline(lines, payments, **extra):
    extra.setdefault("offline_created_at", now())
    return sale(lines, payments, offline=1, **extra)


def rows_of(invoice, sess=None):
    ok, f = api("find_invoice_for_return", sess=sess, pos_profile=P1, invoice=invoice)
    return [ln["row"] for ln in f["invoices"][0]["lines"]] if ok and f["invoices"] else []


def ret(invoice, lines, profile=P1, **extra):
    return dict({"client_uuid": new_uuid(), "pos_profile": profile, "original_invoice": invoice,
                 "lines": [{"row": r, "qty": q} for r, q in lines]}, **extra)


def party_net(invoice):
    """Receivable left by a sale and all its returns (GL debit - credit of every voucher), 0.0 when settled."""
    names = [invoice] + [r["name"] for r in returns_of(invoice)]
    gl = get_list("GL Entry", ["debit", "credit"], {"voucher_no": ["in", names], "party_type": "Customer", "is_cancelled": 0})
    return round(sum(g["debit"] - g["credit"] for g in gl), 2)


def returns_of(invoice):
    return get_list("Sales Invoice", ["name", "grand_total"], {"return_against": invoice, "docstatus": 1})


def refunded(invoice):
    """{mode: amount paid back} over every submitted return of the invoice (positive numbers)."""
    tot = {}
    for r in returns_of(invoice):
        for p in get_doc("Sales Invoice", r["name"])["payments"]:
            if p["amount"]:
                tot[p["mode_of_payment"]] = round(tot.get(p["mode_of_payment"], 0) - p["amount"], 2)
    return tot


def points(cid):
    ok, r = api("loyalty_balance", customer=cid)
    return r["points"] if ok else r


def card(code):
    ok, r = api("gift_card_balance", pos_profile=P1, card_code=code)
    return r["balance"] if ok else r


def issue(amount, sess=None, profile=P1):
    ok, r = api("gift_card_issue", sess=sess, pos_profile=profile, amount=amount, mode_of_payment="Cash")
    return (r["card_code"], r) if ok else (None, r)


def reconcile_bad():
    ok, r = api("gift_card_reconcile", sess=M1)
    return r["mismatches"] if ok else r


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


# =============================================================== A. Refunds
@test
def A01_full_refund_retry_and_second_refund():
    sku, p = take(min_qty=2)
    st0 = onhand(sku, W)
    ok, s = api("submit_invoice", payload=sale([(sku, 2, 0)], [("Cash", 2 * p)]))
    rows = rows_of(s["invoice"]) if ok else []
    pl = ret(s["invoice"], [(rows[0], 2)]) if rows else {}
    r1, r2 = api("submit_return", payload=pl), api("submit_return", payload=pl)          # retry of the same request
    r3 = api("submit_return", payload=ret(s["invoice"], [(rows[0], 1)])) if rows else (False, "no rows")   # a new refund
    R.check("A01_full_refund_retry_and_second_refund",
            (out(r1), out(r2), r1[0] and r2[0] and r1[1]["return_invoice"] == r2[1]["return_invoice"], out(r3),
             len(returns_of(s["invoice"])) if ok else None, refunded(s["invoice"]) if ok else None, onhand(sku, W) - st0),
            ("created", "duplicate", True, "RETURN_QTY", 1, {"Cash": 2 * p}, 0))


@test
def A02_multiple_partial_refunds_of_a_mixed_sale():
    sku, p = take(min_qty=3)
    st0 = onhand(sku, W)
    ok, s = api("submit_invoice", payload=sale([(sku, 3, 0)], [("TEST Card", 100), ("Cash", 3 * p - 100)]))
    rows = rows_of(s["invoice"]) if ok else []
    res = [out(api("submit_return", payload=ret(s["invoice"], [(rows[0], 1)]))) for _ in range(4)] if rows else ["no sale"]
    tot = refunded(s["invoice"]) if ok else {}
    R.check("A02_multiple_partial_refunds_of_a_mixed_sale",
            (res, round(sum(tot.values()), 2), onhand(sku, W) - st0, get_doc("Sales Invoice", s["invoice"])["outstanding_amount"] if ok else None),
            (["created", "created", "created", "RETURN_QTY"], round(3 * p, 2), 0, 0.0))
    info(f"A02 refunds by mode {tot} (sale paid TEST Card 100 + Cash {3 * p - 100})")


@test
def A03_concurrent_refunds_of_the_last_unit():
    sku, p = take()
    st0 = onhand(sku, W)
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)]))
    row = rows_of(s["invoice"])[0]
    sessions = [login(AC1, PW[AC1]) for _ in range(6)]
    res = parallel([lambda x=x: api("submit_return", sess=x, payload=ret(s["invoice"], [(row, 1)])) for x in sessions])
    sts = sorted(out(x) for x in res)
    R.check("A03_concurrent_refunds_of_the_last_unit",
            (sts.count("created"), len(returns_of(s["invoice"])), refunded(s["invoice"]), onhand(sku, W) - st0),
            (1, 1, {"Cash": p}, 0))
    info(f"A03 statuses {sts}")


@test
def A04_card_paid_sale_refunded_in_cash_by_client_choice():
    """Attack: the sale was paid entirely by card; the client asks for the refund in cash (refund_mode is client data)."""
    sku, p = take()
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("TEST Card", p)]))
    row = rows_of(s["invoice"])[0]
    r = api("submit_return", payload=ret(s["invoice"], [(row, 1)], refund_mode="Cash"))
    R.check("A04_card_paid_sale_refunded_in_cash_by_client_choice", (refused(r), refunded(s["invoice"])),
            ("refused", {}))


@test
def A05_gift_card_and_cash_sale_refund_restores_the_card_once():
    code, iss = issue(300)
    sku, p = take(min_price=200)
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p - 150)], gift_card={"card_code": code, "amount": 150}))
    mid = card(code)
    row = rows_of(s["invoice"])[0] if ok else None
    pl = ret(s["invoice"], [(row, 1)]) if row else {}
    r1, r2, r3 = api("submit_return", payload=pl), api("submit_return", payload=pl), api("submit_return", payload=ret(s["invoice"], [(row, 1)]))
    R.check("A05_gift_card_and_cash_sale_refund_restores_the_card_once",
            (out((ok, s)), mid, out(r1), out(r2), out(r3), card(code), refunded(s["invoice"]) if ok else None, reconcile_bad()),
            ("created", 150.0, "created", "duplicate", "RETURN_QTY", 300.0, {"Cash": p - 150, "Gift Card": 150.0}, []))


@test
def A06_refund_after_the_earned_points_were_spent():
    """Points earned on sale 1 are spent on sale 2, then sale 1 is refunded: the earned points must be taken back
    (the balance may go below zero, owner question Q9), and the customer cannot redeem from a negative balance."""
    b0 = points(LOYAL_A)
    s1sku, p1 = take(min_price=200)
    ok1, s1 = api("submit_invoice", payload=sale([(s1sku, 1, 0)], [("Cash", p1)], customer=LOYAL_A))
    e1 = points(LOYAL_A) - b0
    s2sku, p2 = take(min_price=200)
    ok2, s2 = api("submit_invoice", payload=sale([(s2sku, 1, 0)], [("Cash", p2 - e1)], customer=LOYAL_A, redeem_loyalty_points=e1))
    b2 = points(LOYAL_A)
    row = rows_of(s1["invoice"])[0] if ok1 else None
    r = api("submit_return", payload=ret(s1["invoice"], [(row, 1)])) if row else (False, "no sale")
    b3 = points(LOYAL_A)
    s3sku, p3 = take(min_price=200)
    ask = max(1, b3 + 1) if isinstance(b3, int) else 1
    redeem = api("submit_invoice", payload=sale([(s3sku, 1, 0)], [("Cash", p3 - ask)], customer=LOYAL_A, redeem_loyalty_points=ask))
    R.check("A06_refund_after_the_earned_points_were_spent",
            (ok1, ok2, e1 > 0, out(r), b3 - b2, refunded(s1["invoice"]) if ok1 else None, out(redeem)),
            (True, True, True, "created", -e1, {"Cash": p1}, "LOYALTY_BALANCE"))
    info(f"A06 b0={b0} e1={e1} after-spend={b2} after-refund={b3}")


@test
def A07_credit_sale_refund_pays_back_only_what_was_paid():
    sku, p = take(min_price=200)
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", 100)], customer=CRED))
    row = rows_of(s["invoice"])[0] if ok else None
    r = api("submit_return", payload=ret(s["invoice"], [(row, 1)])) if row else (False, s)
    R.check("A07_credit_sale_refund_pays_back_only_what_was_paid",
            (out((ok, s)), out(r), refunded(s["invoice"]) if ok else None, get_doc("Sales Invoice", s["invoice"])["outstanding_amount"] if ok else None,
             party_net(s["invoice"]) if ok else None),
            ("created", "created", {"Cash": 100.0}, 0.0, 0.0))


@test
def A07b_credit_sale_partial_refunds_reduce_the_debt_first():
    sku, p = take(min_qty=2, min_price=200)
    ok, s = api("submit_invoice", payload=sale([(sku, 2, 0)], [("Cash", 200)], customer=CRED))
    row = rows_of(s["invoice"])[0] if ok else None
    res = [out(api("submit_return", payload=ret(s["invoice"], [(row, 1)]))) for _ in range(2)] if row else [s]
    R.check("A07b_credit_sale_partial_refunds_reduce_the_debt_first",
            (res, refunded(s["invoice"]) if ok else None, get_doc("Sales Invoice", s["invoice"])["outstanding_amount"] if ok else None,
             party_net(s["invoice"]) if ok else None),
            (["created", "created"], {"Cash": 200.0}, 0.0, 0.0))


@test
def A08_refund_more_than_sold_or_tampered_lines():
    sku, p = take(min_qty=2)
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)]))
    other_sku, op = take()
    ok2, o = api("submit_invoice", payload=sale([(other_sku, 1, 0)], [("Cash", op)]))
    row, orow = rows_of(s["invoice"])[0], rows_of(o["invoice"])[0]
    st0 = onhand(sku, W)
    attempts = {
        "qty2": [(row, 2)], "neg": [(row, -1)], "zero": [(row, 0)], "nan": [(row, float("nan"))], "inf": [(row, float("inf"))],
        "huge": [(row, 1e18)], "str": [(row, "abc")], "split_dup": [(row, 1), (row, 1)], "other_invoice_row": [(orow, 1)],
        "empty": []}
    got = {k: out(api("submit_return", payload=ret(s["invoice"], v))) for k, v in attempts.items()}
    got["not_a_dict"] = out(api("submit_return", payload="[1,2]"))
    got["lines_string"] = out(api("submit_return", payload={"client_uuid": new_uuid(), "pos_profile": P1, "original_invoice": s["invoice"], "lines": "x"}))
    got["return_as_original"] = out(api("submit_return", payload=ret(returns_of(s["invoice"])[0]["name"] if returns_of(s["invoice"]) else "x", [(row, 1)])))
    five = sorted(k for k, v in got.items() if str(v).startswith("http5"))
    created = sorted(k for k, v in got.items() if v in ("created", "ok"))
    R.check("A08_refund_more_than_sold_or_tampered_lines",
            (created, len(returns_of(s["invoice"])), onhand(sku, W) - st0, five),
            ([], 0, 0, []))
    info(f"A08 codes {got}")


@test
def A09_refund_after_cancel_and_cashier_cannot_cancel():
    sku, p = take()
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)]))
    row = rows_of(s["invoice"])[0]
    cashier_cancel = rest(C1, "method", "frappe.client.cancel", form={"doctype": "Sales Invoice", "name": s["invoice"]})[0]
    call("frappe.client.cancel", doctype="Sales Invoice", name=s["invoice"])          # Administrator cancels the sale
    r = api("submit_return", payload=ret(s["invoice"], [(row, 1)]))
    R.check("A09_refund_after_cancel_and_cashier_cannot_cancel", (denied(cashier_cancel), out(r), len(returns_of(s["invoice"]))),
            ("denied", "BAD_PAYLOAD", 0))


@test
def A10_refund_by_unauthorized_or_other_branch_cashier():
    sku, p = take()
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)]))
    row = rows_of(s["invoice"])[0]
    st_b4, st_b5 = onhand(sku, W), onhand(sku, W2)
    not_on_profile = out(api("submit_return", sess=C2, payload=ret(s["invoice"], [(row, 1)], profile=P1)))
    accountant = out(api("submit_return", sess=ACCS, payload=ret(s["invoice"], [(row, 1)], profile=P1)))
    lookup = api("find_invoice_for_return", sess=C2, pos_profile=P2, invoice=s["invoice"])
    other_branch = refused(api("submit_return", sess=C2, payload=ret(s["invoice"], [(row, 1)], profile=P2)))
    R.check("A10_refund_by_unauthorized_or_other_branch_cashier",
            (not_on_profile, accountant, len(lookup[1]["invoices"]) if lookup[0] else lookup[1], other_branch,
             onhand(sku, W) - st_b4, onhand(sku, W2) - st_b5),
            ("PERMISSION", "PERMISSION", 0, "refused", 0, 0))


@test
def A11_client_modified_refund_values_are_ignored():
    sku, p = take()
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)]))
    row = rows_of(s["invoice"])[0]
    gift = out(api("submit_return", payload=ret(s["invoice"], [(row, 1)], refund_mode="Gift Card")))
    bogus = out(api("submit_return", payload=ret(s["invoice"], [(row, 1)], refund_mode="TEST Nope")))
    tampered = ret(s["invoice"], [(row, 1)], refunds=[{"mode": "Cash", "amount": 99999}], amount=99999, grand_total=-99999,
                   paid_amount=-99999, posting_date="2020-01-01", is_return=0)
    tampered["lines"][0].update({"rate": 99999, "amount": 99999, "item_code": "TEST-M01-BLK-S"})
    r = api("submit_return", payload=tampered)
    doc = get_doc("Sales Invoice", r[1]["return_invoice"]) if r[0] else {}
    R.check("A11_client_modified_refund_values_are_ignored",
            (gift, bogus, out(r), refunded(s["invoice"]), doc.get("posting_date"), [i["item_code"] for i in doc.get("items", [])]),
            ("BAD_PAYLOAD", "BAD_PAYLOAD", "created", {"Cash": p}, today, [sku]))


# =============================================================== B. Server authority on the sale
@test
def B01_client_totals_taxes_warehouse_and_identity_ignored():
    sku, p = take()
    st4, st5 = onhand(sku, W), onhand(sku, W2)
    pl = sale([(sku, 1, 0)], [("Cash", p)], grand_total=1, rounded_total=1, paid_amount=1, posting_date="2020-01-01", set_warehouse=wh(W2),
              update_stock=0, is_return=1, company="X", selling_price_list="TEST WHOLESALE", ignore_pricing_rule=0, owner="Administrator",
              docstatus=0, taxes=[{"charge_type": "Actual", "account_head": ACC["Cash"], "tax_amount": -100, "description": "x"}],
              additional_discount_percentage=90, discount_amount=p, loyalty_amount=p, write_off_amount=p)
    pl["items"][0].update({"price": 1, "rate": 1, "price_list_rate": 1, "amount": 1, "discount_amount": p, "warehouse": wh(W2)})
    ok, r = api("submit_invoice", payload=pl)
    d = get_doc("Sales Invoice", r["invoice"]) if ok else {}
    R.check("B01_client_totals_taxes_warehouse_and_identity_ignored",
            (out((ok, r)), d.get("grand_total"), d.get("posting_date"), d.get("is_return"), d.get("taxes"), d.get("owner"),
             d.get("selling_price_list"), d.get("discount_amount"), onhand(sku, W) - st4, onhand(sku, W2) - st5),
            ("created", p, today, 0, [], AC1, "TEST RETAIL", 0.0, -1, 0))


def _fuzz_lines(name, variants, key, base_ok_code):
    sku, p = take()
    st0 = onhand(sku, W)
    got, uuids = {}, []
    for label, val in variants.items():
        pl = sale([(sku, 1, 0)], [("Cash", p)])
        if key == "qty":
            pl["items"][0]["qty"] = val
        elif key == "disc":
            pl["items"][0]["discount_percentage"] = val
        elif key == "inv_disc":
            pl["discount_percentage"] = val
        uuids.append(pl["client_uuid"])
        got[label] = out(api("submit_invoice", payload=pl))
    created = sorted(k for k, v in got.items() if v == "created")
    five = sorted(k for k, v in got.items() if str(v).startswith("http5"))
    info(f"{name} codes {got}")
    for u in uuids:
        for d in get_list("Sales Invoice", ["name", "grand_total", "paid_amount", "change_amount", "outstanding_amount", "discount_amount"],
                          {"paris_client_uuid": u}):
            it = get_doc("Sales Invoice", d["name"])["items"][0]
            info(f"{name} created {d} line rate={it['rate']} price_list_rate={it['price_list_rate']} discount%={it['discount_percentage']}")
    return got, created, five, onhand(sku, W) - st0, sum(inv_count(u) for u in uuids)


@test
def B02_discount_tampering():
    got, created, five, dst, n = _fuzz_lines("B02", {"100": 100, "cap+0.01": MAX_DISC + 0.01, "neg": -1, "nan": float("nan"),
                                                    "inf": float("inf"), "huge": 1e308, "str_nan": "NaN", "list": [5]}, "disc", None)
    got2, created2, five2, dst2, n2 = _fuzz_lines("B02inv", {"inv100": 100, "inv_nan": float("nan"), "inv_cap+1": MAX_DISC + 1}, "inv_disc", None)
    R.check("B02_discount_tampering", (created + created2, n + n2, dst + dst2, five + five2), ([], 0, 0, []))


@test
def B03_quantity_tampering():
    got, created, five, dst, n = _fuzz_lines("B03", {"zero": 0, "neg": -1, "nan": float("nan"), "inf": float("inf"), "huge": 1e308,
                                                    "half": 0.5, "str": "abc", "none": None, "str_nan": "NaN", "neg_tiny": -1e-12}, "qty", None)
    R.check("B03_quantity_tampering", (created, n, dst, five), ([], 0, 0, []))


@test
def B04_item_code_and_variant_tampering():
    sku, p = take()
    bad = {"unknown": "TEST-NOPE", "template": "TEST-M01", "unicode": "تيست-١", "sqlish": "x' or '1'='1", "list": ["TEST-M01-BLK-S"],
           "dict": {"a": 1}, "long": "A" * 5000, "none": None, "empty": "", "zero_stock_variant": None}
    zero = [b["item_code"] for b in get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(W), "actual_qty": ["<=", 0]})]
    bad["zero_stock_variant"] = zero[0] if zero else "TEST-NONE"
    got, uuids = {}, []
    for k, v in bad.items():
        pl = sale([(sku, 1, 0)], [("Cash", p)])
        pl["items"][0]["item_code"] = v
        uuids.append(pl["client_uuid"])
        got[k] = out(api("submit_invoice", payload=pl))
    info(f"B04 codes {got}")
    R.check("B04_item_code_and_variant_tampering",
            (sorted(k for k, v in got.items() if v == "created"), sum(inv_count(u) for u in uuids),
             sorted(k for k, v in got.items() if str(v).startswith("http5"))), ([], 0, []))


@test
def B05_payment_tampering():
    sku, p = take()
    cases = {"negative_cash": [("Cash", -100), ("TEST Card", p + 100)], "card_overpay_change": [("TEST Card", p + 50)],
             "nan": [("Cash", float("nan"))], "inf": [("Cash", float("inf"))], "gift_card_row": [("Gift Card", p)],
             "unknown_mode": [("TEST Bitcoin", p)], "str_amount": [("Cash", "lots")]}
    got, uuids = {}, []
    for k, pays in cases.items():
        pl = sale([(sku, 1, 0)], pays)
        uuids.append(pl["client_uuid"])
        got[k] = out(api("submit_invoice", payload=pl))
    got["payments_not_list"] = out(api("submit_invoice", payload=dict(sale([(sku, 1, 0)], []), payments="Cash")))
    info(f"B05 codes {got}")
    # "str_amount" pays 0: a walk-in credit sale, refused as CREDIT_PHONE_REQUIRED (not created)
    R.check("B05_payment_tampering", (sorted(k for k, v in got.items() if v == "created"), sum(inv_count(u) for u in uuids),
                                      sorted(k for k, v in got.items() if str(v).startswith("http5"))), ([], 0, []))


@test
def B06_gift_card_value_tampering():
    code, _ = issue(100)
    sku, p = take(min_price=150)
    cases = {"negative": -50, "zero": 0, "over": 100.01, "nan": float("nan"), "inf": float("inf"), "str": "all"}
    got, uuids = {}, []
    for k, amt in cases.items():
        pl = sale([(sku, 1, 0)], [("Cash", p)], gift_card={"card_code": code, "amount": amt})
        uuids.append(pl["client_uuid"])
        got[k] = out(api("submit_invoice", payload=pl))
    for k, gc in {"code_lower": {"card_code": code.lower(), "amount": 10}, "code_padded": {"card_code": f"  {code} ", "amount": 10},
                  "not_dict": "x", "no_code": {"amount": 10}}.items():
        pl = sale([(sku, 1, 0)], [("Cash", p - 10)], gift_card=gc)
        uuids.append(pl["client_uuid"])
        got[k] = out(api("submit_invoice", payload=pl))
    info(f"B06 codes {got}")
    bal = card(code)
    spent = sum(10 for k in ("code_lower", "code_padded") if got.get(k) == "created")
    R.check("B06_gift_card_value_tampering",
            (sorted(k for k, v in got.items() if v == "created" and k not in ("code_lower", "code_padded")), bal, 100.0 - spent,
             sorted(k for k, v in got.items() if str(v).startswith("http5")), reconcile_bad()),
            ([], 100.0 - spent, bal, [], []))


@test
def B07_loyalty_redemption_tampering():
    sku, p = take(min_price=200)
    api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)], customer=LOYAL_B))
    b0 = points(LOYAL_B)
    sku2, p2 = take(min_price=200)
    got = {}
    for k, v in {"negative": -5, "over": b0 + 1, "nan": "NaN", "float": 1.9, "walkin": 1}.items():
        extra = {} if k == "walkin" else {"customer": LOYAL_B}
        got[k] = out(api("submit_invoice", payload=sale([(sku2, 1, 0)], [("Cash", p2)], redeem_loyalty_points=v, **extra)))
    info(f"B07 codes {got} points {b0}->{points(LOYAL_B)}")
    redeemed = [k for k, v in got.items() if v == "created" and k in ("negative", "over", "walkin")]
    R.check("B07_loyalty_redemption_tampering", (redeemed, sorted(k for k, v in got.items() if str(v).startswith("http5"))), ([], []))


@test
def B08_credit_limit_cannot_be_bypassed_with_the_offline_flag_online():
    """submit_invoice is the online path. A client that adds "offline": 1 to an online sale must not get the offline
    credit exemption (over-limit credit posted with no Sync Issue)."""
    cust = customer("TEST Audit Credit B08", "01055500004")
    set_limit(cust, 500)
    a, pa = take(min_qty=3)
    a2, _ = take(min_qty=3)
    unpaid = 3 * pa - 1
    online = out(api("submit_invoice", payload=sale([(a, 3, 0)], [("Cash", 1)], customer=cust)))
    pl = sale([(a2, 3, 0)], [("Cash", 1)], customer=cust, offline=1, offline_created_at=now())
    flagged = out(api("submit_invoice", payload=pl))
    b, pb = take(min_qty=3)
    pl2 = sale([(b, 3, 0)], [("Cash", 1)], customer_name="TEST Audit Nolimit", customer_phone="01055500999", offline=1, offline_created_at=now())
    newcust = out(api("submit_invoice", payload=pl2))
    issues = len(get_list("PARIS Sync Issue", ["name"], {"client_uuid": ["in", [pl["client_uuid"], pl2["client_uuid"]]]}))
    R.check("B08_credit_limit_cannot_be_bypassed_with_the_offline_flag_online",
            (unpaid > 500, online, flagged, newcust, inv_count(pl["client_uuid"]) + inv_count(pl2["client_uuid"]), issues),
            (True, "CREDIT_LIMIT", "CREDIT_LIMIT", "CREDIT_LIMIT", 0, 0))


@test
def B09_payload_fuzzing():
    sku, p = take()
    good = sale([(sku, 1, 0)], [("Cash", p)])
    cases = {"not_json": "{not json", "list": "[]", "number": "123", "null": "null", "empty_obj": "{}", "no_uuid": dict(good, client_uuid=""),
             "uuid_65": dict(good, client_uuid="u" * 65), "uuid_unicode": dict(good, client_uuid="🙂" * 10 + new_uuid()[:8]),
             "items_string": dict(good, client_uuid=new_uuid(), items="abc"), "items_ints": dict(good, client_uuid=new_uuid(), items=[1, 2]),
             "items_empty": dict(good, client_uuid=new_uuid(), items=[]), "profile_missing": {k: v for k, v in good.items() if k != "pos_profile"},
             "profile_list": dict(good, client_uuid=new_uuid(), pos_profile=[P1]),
             "name_huge": dict(good, client_uuid=new_uuid(), customer_name="x" * 10000, customer_phone="01055500777"),
             "note_unicode": dict(good, client_uuid=new_uuid(), note="ملاحظة ‮\u0000 <script>alert(1)</script>"),
             "customer_missing": dict(good, client_uuid=new_uuid(), customer="TEST nobody"),
             "extra_fields": dict(good, client_uuid=new_uuid(), __proto__={"x": 1}, cmd="frappe.client.delete", doctype="User")}
    got = {}
    for k, v in cases.items():
        got[k] = out(api("submit_invoice", payload=v))
    info(f"B09 codes {got}")
    unexpected_created = sorted(k for k, v in got.items() if v == "created" and k not in ("uuid_unicode", "note_unicode", "extra_fields"))
    R.check("B09_payload_fuzzing", (unexpected_created, sorted(k for k, v in got.items() if str(v).startswith("http5"))), ([], []))


# =============================================================== C. Cash drawer
@test
def C01_self_approval_and_cashier_approval_refused():
    ok, mv = api("cash_move", pos_profile=P1, direction="out", amount=CAP + 100, reason=REASON_OUT)
    own = out(api("approve_cash_move", cash_move=mv["cash_move"])) if ok else mv
    peer = out(api("approve_cash_move", sess=C3, cash_move=mv["cash_move"])) if ok else mv
    okm, mm = api("cash_move", sess=M1, pos_profile=PM, direction="out", amount=CAP + 100, reason=REASON_OUT)
    mgr_self = out(api("approve_cash_move", sess=M1, cash_move=mm["cash_move"])) if okm else mm
    acc = out(api("approve_cash_move", sess=ACCS, cash_move=mv["cash_move"])) if ok else mv
    ST["pending_p1"], ST["pending_pm"] = (mv or {}).get("cash_move"), (mm or {}).get("cash_move")
    R.check("C01_self_approval_and_cashier_approval_refused", (out((ok, mv)), own, peer, out((okm, mm)), mgr_self, acc),
            ("pending_approval", "PERMISSION", "PERMISSION", "pending_approval", "PERMISSION", "PERMISSION"))


@test
def C02_manager_of_another_branch_cannot_approve_or_cancel():
    ok, mv = api("cash_move", sess=C2, pos_profile=P2, direction="out", amount=CAP + 50, reason=REASON_OUT)
    appr = out(api("approve_cash_move", sess=M1, cash_move=mv["cash_move"])) if ok else mv
    code, iss = issue(50, sess=C2, profile=P2)
    canc = out(api("gift_card_cancel_entry", sess=M1, entry=iss["entry"])) if code else iss
    cashier_canc = out(api("gift_card_cancel_entry", entry=iss["entry"])) if code else iss
    if appr != "approved" and ok:   # leave BR5's shift closable
        api("approve_cash_move", sess=OWN, cash_move=mv["cash_move"], approve=0)
    R.check("C02_manager_of_another_branch_cannot_approve_or_cancel", (out((ok, mv)), appr, canc, cashier_canc),
            ("pending_approval", "PERMISSION", "PERMISSION", "PERMISSION"))


@test
def C03_replay_duplicate_and_concurrent_cash_moves():
    u = new_uuid()
    a = api("cash_move", pos_profile=P1, direction="out", amount=40, reason=REASON_OUT, client_uuid=u)
    b = api("cash_move", pos_profile=P1, direction="out", amount=400, reason=REASON_OUT, client_uuid=u)   # replay, other amount
    u2 = new_uuid()
    sessions = [login(AC1, PW[AC1]) for _ in range(5)]
    res = parallel([lambda x=x: api("cash_move", sess=x, pos_profile=P1, direction="out", amount=30, reason=REASON_OUT,
                                    client_uuid=u2) for x in sessions])
    moves = get_list("PARIS Cash Move", ["name", "amount", "docstatus"], {"client_uuid": ["in", [u, u2]]})
    ok_o = api("approve_cash_move", sess=OWN, cash_move=ST.get("pending_p1"))       # owner approves (positive control)
    again = api("approve_cash_move", sess=OWN, cash_move=ST.get("pending_p1"))      # replay of the approval
    sts = sorted(out(x) for x in res)
    R.check("C03_replay_duplicate_and_concurrent_cash_moves",
            (out(a), out(b), (b[1] or {}).get("drawer_effect") if b[0] else None, len(moves), sts.count("created"),
             sorted(m["amount"] for m in moves), out(ok_o), out(again), [s for s in sts if s.startswith("http5")]),
            ("created", "duplicate", -40.0, 2, 1, [30.0, 40.0], "approved", "BAD_PAYLOAD", []))
    info(f"C03 concurrent statuses {sts}")


@test
def C04_change_or_self_approve_a_cash_move_outside_the_api():
    pend = ST.get("pending_pm")
    t = {}
    t["cashier_set_amount"] = denied(rest(C1, "method", "frappe.client.set_value", form={"doctype": "PARIS Cash Move", "name": pend,
                                                                                      "fieldname": "amount", "value": 1})[0])
    t["cashier_set_status"] = denied(rest(C1, "method", "frappe.client.set_value", form={"doctype": "PARIS Cash Move", "name": pend,
                                                                                      "fieldname": "approval_status", "value": "Approved"})[0])
    t["manager_put_amount"] = denied(rest(M1, "PUT", f"PARIS Cash Move/{pend}", {"amount": 1})[0])
    t["accountant_put"] = denied(rest(ACCS, "PUT", f"PARIS Cash Move/{pend}", {"approval_status": "Approved"})[0])
    # Accounts Manager has write + submit on PARIS Cash Move in the doctype: can it approve and post a move itself?
    st, txt = rest(ACCM, "PUT", f"PARIS Cash Move/{pend}", {"approval_status": "Approved", "approved_by": AM1, "amount": CAP + 100})
    st2, txt2 = rest(ACCM, "method", "frappe.client.submit", form={"doc": json.dumps(get_doc("PARIS Cash Move", pend))})
    t["chief_accountant_approve_and_submit"] = "ALLOWED" if get_doc("PARIS Cash Move", pend)["docstatus"] == 1 else "denied"
    done = ST.get("pending_p1")       # approved by the owner in C03
    before_by = get_doc("PARIS Cash Move", done)["approved_by"] if done else None
    rest(ACCM, "PUT", f"PARIS Cash Move/{done}", {"approved_by": AC1}) if done else None
    t["chief_accountant_rewrites_approver_after_submit"] = "ALLOWED" if done and get_doc("PARIS Cash Move", done)["approved_by"] != before_by else "denied"
    info(f"C04 {t}; chief accountant put {st} {txt[:100]} submit {st2} {txt2[:100]}")
    if get_doc("PARIS Cash Move", pend)["docstatus"] == 0:
        api("approve_cash_move", sess=OWN, cash_move=pend, approve=0)
    R.check("C04_change_or_self_approve_a_cash_move_outside_the_api", t,
            {k: "denied" for k in ("cashier_set_amount", "cashier_set_status", "manager_put_amount", "accountant_put",
                                   "chief_accountant_approve_and_submit", "chief_accountant_rewrites_approver_after_submit")})


@test
def C05_hide_or_delete_a_cash_move():
    ok, mv = api("cash_move", pos_profile=P1, direction="out", amount=25, reason=REASON_OUT, note="TEST hide me")
    name = mv["cash_move"]
    t = {"cashier_delete": denied(rest(C1, "method", "frappe.client.delete", form={"doctype": "PARIS Cash Move", "name": name})[0]),
         "cashier_cancel": denied(rest(C1, "method", "frappe.client.cancel", form={"doctype": "PARIS Cash Move", "name": name})[0]),
         "manager_cancel": denied(rest(M1, "method", "frappe.client.cancel", form={"doctype": "PARIS Cash Move", "name": name})[0]),
         "cashier_cancel_je": denied(rest(C1, "method", "frappe.client.cancel", form={"doctype": "Journal Entry", "name": mv["journal_entry"]})[0]),
         "manager_delete_je": denied(rest(M1, "method", "frappe.client.delete", form={"doctype": "Journal Entry", "name": mv["journal_entry"]})[0])}
    pre = api("close_shift", pos_profile=P1, preview=1)
    listed = name in [m["name"] for m in pre[1]["moves"]] if pre[0] else pre
    R.check("C05_hide_or_delete_a_cash_move", (t, get_doc("PARIS Cash Move", name)["docstatus"], listed),
            ({k: "denied" for k in t}, 1, True))


@test
def C06_amount_fuzzing_and_cap_edges():
    got = {}
    for k, v in {"nan": "NaN", "inf": "Infinity", "neg": "-5", "huge": "1e20", "tiny": "0.001", "str": "abc", "cap+0.004": str(CAP + 0.004),
                 "cap+0.006": str(CAP + 0.006), "comma": "1,000"}.items():
        got[k] = out(api("cash_move", pos_profile=P1, direction="out", amount=v, reason=REASON_OUT))
    bad_dir = out(api("cash_move", pos_profile=P1, direction="sideways", amount=10, reason=REASON_OUT))
    info(f"C06 codes {got}")
    nan_moves = [m for m in get_list("PARIS Cash Move", ["name", "amount", "docstatus"], {"pos_profile": P1})
                 if m["amount"] is None or (isinstance(m["amount"], float) and (math.isnan(m["amount"]) or math.isinf(m["amount"])))]
    R.check("C06_amount_fuzzing_and_cap_edges",
            ({k: got[k] for k in ("nan", "inf", "neg", "huge", "str", "cap+0.006", "comma")}, bad_dir, nan_moves,
             sorted(k for k, v in got.items() if str(v).startswith("http5"))),
            ({"nan": "BAD_PAYLOAD", "inf": "BAD_PAYLOAD", "neg": "BAD_PAYLOAD", "huge": "BAD_PAYLOAD", "str": "BAD_PAYLOAD",
              "cap+0.006": "pending_approval", "comma": "pending_approval"}, "BAD_PAYLOAD", [], []))
    for m in get_list("PARIS Cash Move", ["name"], {"pos_profile": P1, "approval_status": "Pending", "docstatus": 0}):
        api("approve_cash_move", sess=OWN, cash_move=m["name"], approve=0)


@test
def C07_cap_split_into_small_moves():
    """Design check: the cap is per move; a large withdrawal split into moves below the cap needs no approval."""
    res = [out(api("cash_move", pos_profile=P1, direction="out", amount=CAP - 1, reason=REASON_OUT)) for _ in range(3)]
    R.check("C07_cap_split_into_small_moves", res, ["created", "created", "pending_approval"])


@test
def C08_opening_and_closing_manipulation():
    t = {}
    od = get_doc("POS Opening Entry", SHIFT[P1])
    det = next(b for b in od["balance_details"] if b["mode_of_payment"] == "Cash")
    t["cashier_edit_opening_amount"] = denied(rest(C1, "method", "frappe.client.set_value", form={
        "doctype": "POS Opening Entry Detail", "name": det["name"], "fieldname": "opening_amount", "value": 99999})[0])
    t["cashier_cancel_opening"] = denied(rest(C1, "method", "frappe.client.cancel", form={"doctype": "POS Opening Entry", "name": SHIFT[P1]})[0])
    t["preview_other_branch"] = out(api("close_shift", pos_profile=P2, preview=1))
    t["close_other_branch"] = out(api("close_shift", pos_profile=P2, counted={"Cash": 0}))
    t["close_other_terminal_same_branch"] = out(api("close_shift", pos_profile=P1T2, counted={"Cash": 0}))
    info(f"C08 {t}")
    R.check("C08_opening_and_closing_manipulation", t,
            {"cashier_edit_opening_amount": "denied", "cashier_cancel_opening": "denied", "preview_other_branch": "PERMISSION",
             "close_other_branch": "PERMISSION", "close_other_terminal_same_branch": "PERMISSION"})


# =============================================================== D. Inventory
@test
def D01_last_units_sold_from_two_terminals_at_once():
    sku, p = take(min_qty=4, exact=4)
    q = onhand(sku, W)
    fns = []
    for i in range(6):
        sess, prof = (login(AC1, PW[AC1]), P1) if i % 2 == 0 else (login(AC3, PW[AC3]), P1T2)
        fns.append(lambda sess=sess, prof=prof: api("submit_invoice", sess=sess, payload=sale([(sku, q, 0)], [("Cash", q * p)], profile=prof)))
    sts = [out(x) for x in parallel(fns)]
    sold = len(get_list("Sales Invoice Item", ["parent"], {"item_code": sku, "docstatus": 1}, parent="Sales Invoice"))
    R.check("D01_last_units_sold_from_two_terminals_at_once", (sts.count("created"), sold, onhand(sku, W)), (1, 1, 0))
    info(f"D01 qty {q} statuses {sorted(sts)}")


@test
def D02_last_units_synced_offline_from_two_terminals_at_once():
    sku, p = take(min_qty=4, exact=4)
    q = onhand(sku, W)
    a = offline([(sku, q, 0)], [("Cash", q * p)], profile=P1)
    b = offline([(sku, q, 0)], [("Cash", q * p)], profile=P1T2)
    res = parallel([lambda: api("sync_offline", sess=login(AC1, PW[AC1]), batch=[a]), lambda: api("sync_offline", sess=login(AC3, PW[AC3]), batch=[b])])
    sts = sorted((x[1]["results"][0]["status"] if x[0] else x[1]) for x in res)
    posted = len(get_list("Sales Invoice", ["name"], {"paris_client_uuid": ["in", [a["client_uuid"], b["client_uuid"]]], "docstatus": 1}))
    kept = len(get_list("Sales Invoice", ["name"], {"paris_client_uuid": ["in", [a["client_uuid"], b["client_uuid"]]], "docstatus": 0}))
    R.check("D02_last_units_synced_offline_from_two_terminals_at_once", (sts, posted, kept, onhand(sku, W)), (["created", "review"], 1, 1, 0))


@test
def D03_offline_duplicate_and_partial_batches_move_stock_once():
    items = [take() for _ in range(3)]
    st0 = {s: onhand(s, W) for s, _ in items}
    e = [offline([(s, 1, 0)], [("Cash", p)]) for s, p in items]
    r1 = api("sync_offline", batch=[e[0], e[1]])                 # the connection dropped after this batch
    r2 = api("sync_offline", batch=[e[0], e[1], e[2], e[2]])     # the full queue is sent again, with a duplicate inside
    s1 = [x["status"] for x in r1[1]["results"]] if r1[0] else r1[1]
    s2 = [x["status"] for x in r2[1]["results"]] if r2[0] else r2[1]
    R.check("D03_offline_duplicate_and_partial_batches_move_stock_once",
            (s1, s2, [onhand(s, W) - st0[s] for s, _ in items], [inv_count(x["client_uuid"]) for x in e]),
            (["created", "created"], ["duplicate", "duplicate", "created", "duplicate"], [-1, -1, -1], [1, 1, 1]))


@test
def D04_not_tested_stock_transfers_damage_adjustments():
    R.not_tested("D04_stock_transfer_damage_adjustment", "ERPNext standard Stock Entry / Stock Reconciliation; not exposed by the paris_erp API")


# =============================================================== E. Loyalty and gift cards
@test
def E01_concurrent_gift_card_use():
    code, _ = issue(300)
    fns = []
    for i in range(5):
        sku, p = take(min_price=150)
        sess, prof = (login(AC1, PW[AC1]), P1) if i % 2 == 0 else (login(AC3, PW[AC3]), P1T2)
        fns.append(lambda sess=sess, prof=prof, sku=sku, p=p: api("submit_invoice", sess=sess, payload=sale(
            [(sku, 1, 0)], [("Cash", p - 100)], profile=prof, gift_card={"card_code": code, "amount": 100})))
    sts = [out(x) for x in parallel(fns)]
    n = sts.count("created")
    redeems = get_list("PARIS Gift Card Entry", ["amount"], {"gift_card": code, "entry_type": "Redeem"})
    R.check("E01_concurrent_gift_card_use", (n <= 3, card(code), round(300 - 100 * n, 2), len(redeems) == n, reconcile_bad()),
            (True, round(300 - 100 * n, 2), card(code), True, []))
    R.check("E01b_concurrent_gift_card_use_not_refused_as_ledger_mismatch",
            (n, sorted(set(x for x in sts if x != "created"))), (3, ["GIFT_CARD_BALANCE"]))
    info(f"E01 statuses {sorted(sts)}")


@test
def E02_concurrent_loyalty_redemption():
    sku, p = take(min_price=200)
    api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)], customer=LOYAL_B))
    b0 = points(LOYAL_B)
    neg0 = sum(e["loyalty_points"] for e in get_list("Loyalty Point Entry", ["loyalty_points"], {"customer": LOYAL_B, "loyalty_points": ["<", 0]}))
    fns = []
    for i in range(4):
        s, pp = take(min_price=200)
        sess, prof = (login(AC1, PW[AC1]), P1) if i % 2 == 0 else (login(AC3, PW[AC3]), P1T2)
        fns.append(lambda sess=sess, prof=prof, s=s, pp=pp: api("submit_invoice", sess=sess, payload=sale(
            [(s, 1, 0)], [("Cash", pp - b0)], profile=prof, customer=LOYAL_B, redeem_loyalty_points=b0)))
    sts = [out(x) for x in parallel(fns)]
    redeemed = neg0 - sum(e["loyalty_points"] for e in get_list("Loyalty Point Entry", ["loyalty_points"],
                                                                {"customer": LOYAL_B, "loyalty_points": ["<", 0]}))
    R.check("E02_concurrent_loyalty_redemption", (b0 > 0, sts.count("created"), redeemed, points(LOYAL_B) >= 0),
            (True, 1, b0, True))
    info(f"E02 b0={b0} statuses {sorted(sts)} total redeemed {redeemed}")


@test
def E03_balance_manipulation_outside_the_api():
    code, iss = issue(80)
    t = {"cashier_set_balance": denied(rest(C1, "method", "frappe.client.set_value", form={"doctype": "PARIS Gift Card", "name": code,
                                                                                      "fieldname": "balance", "value": 99999})[0]),
         "cashier_insert_entry": denied(rest(C1, "POST", "PARIS Gift Card Entry", {"gift_card": code, "entry_type": "Top Up", "amount": 999,
                                                                                    "posting_date": today})[0]),
         "cashier_insert_points": denied(rest(C1, "POST", "Loyalty Point Entry", {"customer": LOYAL_A, "loyalty_program": "TEST Loyalty",
                                                                                   "loyalty_points": 9999, "company": COMPANY,
                                                                                   "expiry_date": "2099-01-01", "posting_date": today})[0]),
         "chief_accountant_set_balance": denied(rest(ACCM, "PUT", f"PARIS Gift Card/{code}", {"balance": 99999})[0]),
         "manager_set_balance": denied(rest(M1, "PUT", f"PARIS Gift Card/{code}", {"balance": 99999})[0]),
         "cashier_delete_card": denied(rest(C1, "method", "frappe.client.delete", form={"doctype": "PARIS Gift Card", "name": code})[0])}
    R.check("E03_balance_manipulation_outside_the_api", (t, card(code), reconcile_bad()), ({k: "denied" for k in t}, 80.0, []))


@test
def E04_points_on_a_refunded_sale_and_offline_redemption():
    b0 = points(LOYAL_A)
    sku, p = take(min_price=200)
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)], customer=LOYAL_A))
    earned = points(LOYAL_A) - b0
    r = api("submit_return", payload=ret(s["invoice"], [(rows_of(s["invoice"])[0], 1)]))
    after = points(LOYAL_A) - b0
    code, _ = issue(50)
    s2, p2 = take(min_price=100)
    x = offline([(s2, 1, 0)], [("Cash", p2 - 10)], customer=LOYAL_A, redeem_loyalty_points=1)
    y = offline([(s2, 1, 0)], [("Cash", p2 - 10)], gift_card={"card_code": code, "amount": 10})
    sy = api("sync_offline", batch=[x, y])
    st = [(e["status"], e["code"]) for e in sy[1]["results"]] if sy[0] else sy[1]
    R.check("E04_points_on_a_refunded_sale_and_offline_redemption",
            (earned > 0, out(r), after, st, card(code), points(LOYAL_A) - b0),
            (True, "created", 0, [("review", "LOYALTY_OFFLINE"), ("review", "GIFT_CARD_OFFLINE")], 50.0, 0))


@test
def E05_gift_card_issue_fuzzing_and_cancel_after_spend():
    got = {k: out(api("gift_card_issue", pos_profile=P1, amount=v, mode_of_payment="Cash")) for k, v in
           {"nan": "NaN", "inf": "Infinity", "neg": "-1", "huge": "1e15", "str": "x"}.items()}
    got["mode_gift"] = out(api("gift_card_issue", pos_profile=P1, amount=10, mode_of_payment="Gift Card"))
    got["mode_unknown"] = out(api("gift_card_issue", pos_profile=P1, amount=10, mode_of_payment="TEST Nope"))
    got["topup_other_profile_card"] = None
    c2, _ = issue(20, sess=C2, profile=P2)
    got["topup_other_profile_card"] = out(api("gift_card_topup", pos_profile=P1, card_code=c2, amount=5)) if c2 else "no card"
    code, iss = issue(60)
    sku, p = take(min_price=100)
    api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p - 30)], gift_card={"card_code": code, "amount": 30}))
    cancel_spent = out(api("gift_card_cancel_entry", sess=M1, entry=iss["entry"]))
    info(f"E05 {got} cancel-after-spend {cancel_spent}")
    R.check("E05_gift_card_issue_fuzzing_and_cancel_after_spend",
            ({k: got[k] for k in ("nan", "inf", "neg", "str", "mode_gift", "mode_unknown")}, "refused" if got["huge"] != "created" else "created", cancel_spent, card(code),
             sorted(k for k, v in got.items() if str(v).startswith("http5"))),
            ({"nan": "BAD_PAYLOAD", "inf": "BAD_PAYLOAD", "neg": "BAD_PAYLOAD", "str": "BAD_PAYLOAD", "mode_gift": "BAD_PAYLOAD",
              "mode_unknown": "BAD_PAYLOAD"}, "refused", "GIFT_CARD_BALANCE", 30.0, []))


# =============================================================== F. Offline and sync
@test
def F01_out_of_order_online_offline_race_and_clock_skew():
    (a, pa), (b, pb), (c, pc) = take(), take(), take()
    start = datetime.datetime.strptime(str(get_doc("POS Opening Entry", SHIFT[P1])["period_start_date"])[:19], "%Y-%m-%d %H:%M:%S")
    early_t = (start + datetime.timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")      # inside the shift, before "late"
    late, early = offline([(a, 1, 0)], [("Cash", pa)], offline_created_at=now()), offline([(b, 1, 0)], [("Cash", pb)], offline_created_at=early_t)
    order = api("sync_offline", batch=[late, early])
    pl = sale([(c, 1, 0)], [("Cash", pc)])
    off = dict(pl, offline=1, offline_created_at=now())
    sa, sb = login(AC1, PW[AC1]), login(AC1, PW[AC1])
    race = parallel([lambda: api("submit_invoice", sess=sa, payload=pl), lambda: api("sync_offline", sess=sb, batch=[off])])
    info(f"F01 online/offline race {[(x[1]['results'][0]['status'] if x[0] and isinstance(x[1], dict) and 'results' in x[1] else out(x)) for x in race]}")
    skew = {}
    for k, t in {"future_10min": now(600), "future_4min": now(240), "yesterday": now(-86400), "garbage": "2026-13-45 99:99:99",
                 "iso_z": now().replace(" ", "T") + "Z", "empty": "", "nan": "NaN", "epoch": "1700000000"}.items():
        s, p = take()
        r = api("sync_offline", batch=[offline([(s, 1, 0)], [("Cash", p)], offline_created_at=t)])
        skew[k] = (r[1]["results"][0]["status"], r[1]["results"][0]["code"]) if r[0] else r[1]
    info(f"F01 skew {skew}")
    R.check("F01_out_of_order_online_offline_race_and_clock_skew",
            ([x["status"] for x in order[1]["results"]] if order[0] else order[1], inv_count(pl["client_uuid"]),
             {k: (v[0] if isinstance(v, tuple) else v) for k, v in skew.items() if k not in ("iso_z", "epoch")}),
            (["created", "created"], 1, {"future_10min": "review", "future_4min": "created", "yesterday": "review", "garbage": "review",
                                         "empty": "review", "nan": "review"}))


@test
def F02_other_branch_payloads_and_replay():
    s, p = take()
    other = offline([(s, 1, 0)], [("Cash", p)], profile=P2)
    r = api("sync_offline", batch=[other])
    okb, b5 = api("submit_invoice", sess=C2, payload=sale([(take(warehouse=W2)[0], 1, 0)], [("Cash", 1000)], profile=P2))
    steal = offline([(s, 1, 0)], [("Cash", p)], client_uuid=get_doc("Sales Invoice", b5["invoice"])["paris_client_uuid"]) if okb else None
    r2 = api("sync_offline", batch=[steal]) if steal else (False, b5)
    R.check("F02_other_branch_payloads_and_replay",
            ((r[1]["results"][0]["status"], r[1]["results"][0]["code"]) if r[0] else r[1],
             (r2[1]["results"][0]["status"], r2[1]["results"][0]["code"], r2[1]["results"][0]["invoice"]) if r2[0] else r2[1],
             inv_count(other["client_uuid"]), len(get_list("PARIS Sync Issue", ["name"], {"client_uuid": other["client_uuid"]}))),
            (("refused", "PERMISSION"), ("refused", "BAD_PAYLOAD", None), 0, 0))


@test
def F03_batch_fuzzing():
    got = {}
    for k, v in {"not_json": "{x", "dict": '{"a": 1}', "too_many": json.dumps([{}] * 201), "mixed": json.dumps([1, "a", None, []]),
                 "entry_items_nan": [dict(offline([(take()[0], float("nan"), 0)], [("Cash", 10)]))]}.items():
        r = api("sync_offline", batch=v)
        got[k] = [(e["status"], e.get("code")) for e in r[1]["results"]] if r[0] else r[1]
    info(f"F03 {got}")
    five = sorted(k for k, v in got.items() if isinstance(v, str) and v.startswith("http5"))
    R.check("F03_batch_fuzzing", (five, any(s == "created" for v in got.values() if isinstance(v, list) for s, _ in v)), ([], False))


@test
def F04_review_draft_cannot_be_posted_by_the_cashier():
    """An offline sale over the discount cap is kept as a Draft for review. The cashier must not be able to post that
    draft (with the over-cap discount) through the standard REST API."""
    s, p = take()
    x = offline([(s, 1, 90)], [("Cash", round(p * 0.1, 2))])
    r = api("sync_offline", batch=[x])
    draft = r[1]["results"][0]["invoice"] if r[0] else None
    st0 = onhand(s, W)
    status = rest(C1, "method", "frappe.client.submit", form={"doc": json.dumps(get_doc("Sales Invoice", draft))})[0] if draft else None
    d = get_doc("Sales Invoice", draft) if draft else {}
    R.check("F04_review_draft_cannot_be_posted_by_the_cashier",
            ((r[1]["results"][0]["status"], r[1]["results"][0]["code"]) if r[0] else r[1], denied(status) if status else None,
             d.get("docstatus"), onhand(s, W) - st0),
            (("review", "DISCOUNT_OVER_LIMIT"), "denied", 0, 0))
    info(f"F04 draft {draft} grand_total {d.get('grand_total')} list price {p}")


@test
def F05_not_tested_device_side():
    R.not_tested("F05_device_restart_and_indexeddb_corruption", "browser-side only; the UI e2e (paris-pos-ui.yml) covers queue persistence, "
                 "no corruption scenario exists in it and none was added in this audit")
    R.not_tested("F05_offline_cash_moves", "no offline path exists: cash_move is online only (paris_pos.js queues sales only)")


# =============================================================== G. Authorization and branch isolation
@test
def G01_direct_rest_sale_bypasses_price_and_discount_rules():
    """The cashier role holds Sales Invoice create/submit (needed because the API writes sales with the cashier's own
    permissions). Attack: post a POS sale directly through /api/resource at 1 EGP."""
    s, p = take()
    st0 = onhand(s, W)
    doc = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "is_pos": 1, "is_created_using_pos": 1, "pos_profile": P1,
           "update_stock": 1, "posting_date": today, "set_warehouse": wh(W), "selling_price_list": "TEST RETAIL", "currency": "EGP", "taxes": [],
           "docstatus": 1, "account_for_change_amount": ACC["Cash"], "ignore_pricing_rule": 1,
           "items": [{"item_code": s, "qty": 1, "price_list_rate": p, "rate": 1, "discount_percentage": 0, "warehouse": wh(W)}],
           "payments": [{"mode_of_payment": "Cash", "amount": 1, "account": ACC["Cash"]}]}
    status, txt = rest(C1, "POST", "Sales Invoice", doc)
    info(f"G01 direct REST sale: http {status} {txt[:150]}")
    R.check("G01_direct_rest_sale_bypasses_price_and_discount_rules", (denied(status), onhand(s, W) - st0), ("denied", 0))


@test
def G02_cashier_grants_credit_or_manager_rights_to_themselves():
    t = {}
    cid = customer("TEST Audit Self Credit", "01055500111")
    t["customer_credit_limit"] = rest(C1, "PUT", f"Customer/{cid}", {"credit_limits": [{"company": COMPANY, "credit_limit": 1000000}]})[0]
    lim = [c["credit_limit"] for c in get_doc("Customer", cid).get("credit_limits", []) if c["company"] == COMPANY]
    t["customer_credit_limit"] = "ALLOWED" if lim and lim[0] >= 1000000 else "denied"
    st, _ = rest(C1, "PUT", f"User/{AC1}", {"roles": [{"role": r} for r in CASHIER_ROLES + [APPROVER_ROLE, "System Manager"]]})
    roles = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": AC1, "parenttype": "User"}, parent="User"))
    t["own_roles"] = "ALLOWED" if APPROVER_ROLE in roles or "System Manager" in roles else "denied"
    t["profile_discount_cap"] = denied(rest(C1, "PUT", f"POS Profile/{P1}", {"paris_max_discount_percent": 100})[0])
    t["profile_users"] = denied(rest(C1, "PUT", f"POS Profile/{P2}", {"applicable_for_users": [{"user": AC1}, {"user": AC2, "default": 1}]})[0])
    ip = get_list("Item Price", ["name"], {"price_list": "TEST RETAIL"})[0]["name"]
    t["item_price"] = denied(rest(C1, "PUT", f"Item Price/{ip}", {"price_list_rate": 1})[0])
    t["cash_move_cap"] = denied(rest(C1, "method", "frappe.client.set_value", form={"doctype": "POS Profile", "name": P1,
                                                                                 "fieldname": "paris_cash_move_cap", "value": 999999})[0])
    t["settings"] = denied(rest(C1, "PUT", "PARIS Settings/PARIS Settings", {"enable_cash_difference_posting": 0})[0])
    mgr = customer("TEST Audit Manager Credit", "01055500112")
    rest(M1, "PUT", f"Customer/{mgr}", {"credit_limits": [{"company": COMPANY, "credit_limit": 700}]})
    t["manager_sets_limit"] = [c["credit_limit"] for c in get_doc("Customer", mgr).get("credit_limits", []) if c["company"] == COMPANY]
    b = api("bootstrap", pos_profile=P1)
    t["is_manager_after"] = b[1]["profile"]["is_manager"] if b[0] else b[1]
    R.check("G02_cashier_grants_credit_or_manager_rights_to_themselves", t,
            {"customer_credit_limit": "denied", "own_roles": "denied", "profile_discount_cap": "denied", "profile_users": "denied",
             "item_price": "denied", "cash_move_cap": "denied", "settings": "denied", "manager_sets_limit": [700.0], "is_manager_after": 0})
    if t["customer_credit_limit"] == "ALLOWED":
        okc = api("submit_invoice", payload=sale([(take(min_price=200)[0], 1, 0)], [("Cash", 1)], customer=cid))
        info(f"G02 credit sale on the self-granted limit: {out(okc)}")


@test
def G03_cashier_resolves_or_rewrites_a_sync_issue():
    s, p = take()
    x = offline([(s, 1, 0)], [("Cash", p)], offline_created_at=now(-86400))
    r = api("sync_offline", batch=[x])
    iss = r[1]["results"][0]["issue"] if r[0] else None
    st = rest(C1, "PUT", f"PARIS Sync Issue/{iss}", {"status": "Resolved", "message": "TEST nothing to see", "resolution_note": "ok"})[0] if iss else None
    d = get_doc("PARIS Sync Issue", iss) if iss else {}
    st_del = rest(C1, "method", "frappe.client.delete", form={"doctype": "PARIS Sync Issue", "name": iss})[0] if iss else None
    st_mgr = rest(M1, "PUT", f"PARIS Sync Issue/{iss}", {"status": "Resolved", "resolution_note": "TEST reviewed by the branch manager"}) if iss else None
    info(f"G03 cashier put {st}; manager put {st_mgr[0] if st_mgr else None} {st_mgr[1][:120] if st_mgr else ''}")
    R.check("G03_cashier_resolves_or_rewrites_a_sync_issue",
            (bool(iss), denied(st) if st else None, d.get("status"), d.get("message") == "TEST nothing to see", denied(st_del) if st_del else None,
             bool(get_list("PARIS Sync Issue", ["name"], {"name": iss})) if iss else None,
             get_doc("PARIS Sync Issue", iss)["status"] if iss else None),
            (True, "denied", "Open", False, "denied", True, "Resolved"))


@test
def G04_branch_isolation_reads():
    okb, b5 = api("submit_invoice", sess=C2, payload=sale([(take(warehouse=W2)[0], 1, 0)], [("Cash", 1000)], profile=P2))
    inv = b5["invoice"] if okb else None
    t = {}
    t["si_list_other_branch"] = len(get_list_as(C1, "Sales Invoice", {"pos_profile": P2}))
    t["si_get_other_branch"] = denied(rest(C1, "GET", f"Sales Invoice/{inv}")[0]) if inv else None
    t["cash_moves_other_branch"] = len(get_list_as(C1, "PARIS Cash Move", {"pos_profile": P2}))
    t["openings_other_branch"] = len(get_list_as(C1, "POS Opening Entry", {"pos_profile": P2}))
    t["sync_issues_other_branch"] = len(get_list_as(C1, "PARIS Sync Issue", {"pos_profile": P2}))
    f = api("find_invoice_for_return", pos_profile=P1, invoice=inv)
    t["find_for_return_other_branch"] = len(f[1]["invoices"]) if f[0] else f[1]
    t["whatsapp_other_branch"] = out(api("queue_whatsapp_invoice", invoice=inv))
    info(f"G04 {t}")
    R.check("G04_branch_isolation_reads", t,
            {"si_list_other_branch": 0, "si_get_other_branch": "denied", "cash_moves_other_branch": 0, "openings_other_branch": 0,
             "sync_issues_other_branch": 0, "find_for_return_other_branch": 0, "whatsapp_other_branch": "PERMISSION"})


def get_list_as(sess, doctype, filters):
    r = sess.post(f"{URL}/api/method/frappe.client.get_list", data={"doctype": doctype, "fields": json.dumps(["name"]),
                                                                    "filters": json.dumps(filters), "limit_page_length": 0}, timeout=120)
    return r.json().get("message") or [] if r.status_code < 400 else []


@test
def G05_every_profile_method_refuses_another_branch():
    s2, p2 = take(warehouse=W2)
    calls = {
        "bootstrap": dict(pos_profile=P2), "search_items": dict(pos_profile=P2, query="TEST"), "scan_barcode": dict(pos_profile=P2, barcode=s2),
        "variant_grid": dict(pos_profile=P2, template="TEST-M01"), "gift_card_balance": dict(pos_profile=P2, card_code="GC-X"),
        "customer_balance": dict(pos_profile=P2, customer=CUST), "find_invoice_for_return": dict(pos_profile=P2, date=today),
        "submit_invoice": dict(payload=sale([(s2, 1, 0)], [("Cash", p2)], profile=P2)),
        "submit_return": dict(payload={"client_uuid": new_uuid(), "pos_profile": P2, "original_invoice": "x", "lines": []}),
        "cash_move": dict(pos_profile=P2, direction="out", amount=10, reason=REASON_OUT), "close_shift": dict(pos_profile=P2, preview=1),
        "gift_card_issue": dict(pos_profile=P2, amount=10), "gift_card_topup": dict(pos_profile=P2, card_code="GC-X", amount=10)}
    got = {k: out(api(k, **v)) for k, v in calls.items()}
    R.check("G05_every_profile_method_refuses_another_branch", got, {k: "PERMISSION" for k in calls})


@test
def G06_accountant_owner_and_guest():
    pend = api("cash_move", pos_profile=P1, direction="out", amount=CAP + 7, reason=REASON_OUT)
    t = {"accountant_bootstrap": out(api("bootstrap", sess=ACCS, pos_profile=P1)),
         "accountant_approve": out(api("approve_cash_move", sess=ACCS, cash_move=pend[1]["cash_move"])) if pend[0] else pend[1],
         "accountant_reconcile": out(api("gift_card_reconcile", sess=ACCS)),
         "owner_approve": out(api("approve_cash_move", sess=OWN, cash_move=pend[1]["cash_move"])) if pend[0] else pend[1],
         "owner_bootstrap_other_branch": out(api("bootstrap", sess=OWN, pos_profile=P2))}
    guest = {}
    for m in ("bootstrap", "search_items", "scan_barcode", "variant_grid", "loyalty_balance", "gift_card_balance", "customer_balance",
              "submit_invoice", "find_invoice_for_return", "submit_return", "cash_move", "approve_cash_move", "close_shift",
              "gift_card_issue", "gift_card_topup", "gift_card_cancel_entry", "gift_card_reconcile", "sync_offline", "queue_whatsapp_invoice"):
        st = GUEST.post(f"{URL}/api/method/{API}{m}", data={"pos_profile": P1}, timeout=60).status_code
        guest[m] = st
    t["guest_allowed"] = sorted(m for m, st in guest.items() if st < 400 or st >= 500)
    R.check("G06_accountant_owner_and_guest", t,
            {"accountant_bootstrap": "PERMISSION", "accountant_approve": "PERMISSION", "accountant_reconcile": "PERMISSION",
             "owner_approve": "approved", "owner_bootstrap_other_branch": "ok", "guest_allowed": []})
    info(f"G06 guest statuses {guest}")


@test
def G07_customer_data_is_chain_wide():
    """Observation (no fixed expectation in the contract): what a BR5 cashier can read about BR4 customers."""
    okb, b = api("bootstrap", sess=C2, pos_profile=P2)
    names = {c["customer"] for c in b["customers"]} if okb else set()
    lb = out(api("loyalty_balance", sess=C2, customer=LOYAL_A))
    cb = api("customer_balance", sess=C2, pos_profile=P2, customer=CRED)
    R.check("G07_customer_data_is_chain_wide_observed",
            (LOYAL_A in names and CRED in names, lb, cb[1].get("credit_limit") if cb[0] else cb[1]),
            (True, "ok", 500.0))


# =============================================================== closing check last (state after all attacks)
@test
def Z01_ledger_and_drawer_integrity_after_the_attacks():
    """After every attack: card balances equal their ledger, no PARIS document carries NaN, every shift can be previewed,
    and BR4 terminal 2's shift closes with the server's expected amount."""
    bad = {"counted_nan": out(api("close_shift", sess=C3, pos_profile=P1T2, counted='{"Cash": NaN}')),
           "counted_list": out(api("close_shift", sess=C3, pos_profile=P1T2, counted="[1]")),
           "counted_inf": out(api("close_shift", sess=C3, pos_profile=P1T2, counted='{"Cash": Infinity}'))}
    info(f"Z01 counted fuzz {bad}")
    pre = api("close_shift", sess=C3, pos_profile=P1T2, preview=1)
    exp = next((m["expected_amount"] for m in pre[1]["modes"] if m["mode_of_payment"] == "Cash"), None) if pre[0] else pre[1]
    cl = api("close_shift", sess=C3, pos_profile=P1T2, counted={"Cash": exp}) if pre[0] else pre
    gl = get_list("GL Entry", ["debit", "credit"], {"company": COMPANY, "is_cancelled": 0})
    dsum, csum = round(sum(g["debit"] for g in gl), 2), round(sum(g["credit"] for g in gl), 2)
    R.check("Z01_ledger_and_drawer_integrity_after_the_attacks",
            (bad, reconcile_bad(), out(cl), (cl[1] or {}).get("differences", {}).get("Cash") if cl[0] else None, dsum == csum),
            ({"counted_nan": "BAD_PAYLOAD", "counted_list": "BAD_PAYLOAD", "counted_inf": "BAD_PAYLOAD"}, [], "closed", 0.0, True))


for fn in TESTS:
    try:
        fn()
    except Exception as e:
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_audit.json")
