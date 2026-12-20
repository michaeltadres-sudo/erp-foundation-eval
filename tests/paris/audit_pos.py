"""INDEPENDENT ADVERSARIAL AUDIT of the PARIS cashier system (paris_erp.api.pos and the hooks it relies on).
Runs on the throwaway CI site (ERPNext 16.60.0 on MariaDB) through REST, as real least-privilege TEST users:
  AC1  TEST cashier, POS Profile "TEST AUDIT BR4"     (warehouse TEST-WH-BR4)
  AC3  TEST cashier, POS Profile "TEST AUDIT BR4 T2"  (same warehouse: a second terminal of the same branch)
  AC2  TEST cashier, POS Profile "TEST AUDIT BR5"     (warehouse TEST-WH-BR5: another branch)
  AM1  TEST branch manager of BR4 (cashier roles + PARIS Branch Manager), own profile "TEST AUDIT BR4 M"
  AACC TEST accountant (Accounts User), AACM TEST chief accountant (Accounts Manager + Accounts User), AOWN TEST owner (System Manager)
  AC4, AC6, AC7 TEST cashiers of BR4 on their own profiles (fresh shifts for the cash-out limit tests, D-025 #5)
Administrator only prepares TEST masters and reads results. Synthetic TEST data only.
Owner decisions D-025 (#1 no POS sale outside the cashier flow, #2 branch separation and approved cross-branch returns,
#3 branch-scoped approvals, #4 refunds to the original payment method, #5 cash-out limit per shift, #6 blind count,
#7 gift card maximum) are checked by G01/F04/G08/G09/A09, G04/G10/A10/A12/A13, C02/C09, A04/A14, C07/C10/C12, C11/Z01, E06.
Every result is "CHECK paris_audit <id>=PASS|FAIL|NOT TESTED expected=<secure behaviour> actual=<measured>".
FAIL means the system did not behave securely (a finding), not that the test crashed (a crash is recorded too)."""
import csv
import datetime
import hashlib
import io
import json
import math
import os
import pathlib
import re
import secrets
import subprocess
import sys
import threading
import time
import traceback
import uuid

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from erp_api import ABBR, COMPANY, URL, get_doc, get_list, onhand, wh  # noqa: E402
from shift_open_compat import post_opening  # noqa: E402  (D-072: D-132 SHIFT-1, Michael 20 Dec 2026: a cashier's shift opens through open_shift)
from erp_api import call as _erp_call  # noqa: E402
from erp_api import insert as _erp_insert  # noqa: E402
from erp_setup import ensure_pos_masters  # noqa: E402

R = Report("paris_audit")
API = "paris_erp.api.pos."
W, W2 = "TEST-WH-BR4", "TEST-WH-BR5"
P1, P1T2, P2, PM = "TEST AUDIT BR4", "TEST AUDIT BR4 T2", "TEST AUDIT BR5", "TEST AUDIT BR4 M"
PL1, PL2, PL3 = "TEST AUDIT BR4 L1", "TEST AUDIT BR4 L2", "TEST AUDIT BR4 L3"      # fresh shifts for D-025 #5
SHIFT_LIMIT_DEFAULT, PL2_LIMIT = 1500.0, 1000.0
GIFT_MAX = 5000.0
REASON_TXT = "TEST accountant review of an offline sale"
CUST = "TEST Walk-in Customer"
CAP, MAX_DISC, MAX_DISC_MANAGER = 500, 15, 25
GC_ACC = f"TEST Gift Card Liability - {ABBR}"
MOVE_ACC = f"TEST Cash In Out - {ABBR}"
REASON_OUT, REASON_IN = "TEST Petty Expenses", "TEST Change Float"
OPENING_CASH = 500.0
AC1, AC2, AC3, AM1 = "aud.cashier1@test.example", "aud.cashier2@test.example", "aud.cashier3@test.example", "aud.manager1@test.example"
AACC, AACM, AOWN = "aud.accountant@test.example", "aud.chiefaccountant@test.example", "aud.owner@test.example"
AC4, AC6, AC7 = "aud.cashier4@test.example", "aud.cashier6@test.example", "aud.cashier7@test.example"
CASHIER_ROLE = "TEST PARIS Cashier"
# Review 2 P01 / D-027: the dedicated least-privilege PARIS Cashier role (permissions set by the app's install); no Sales
# User, Sales Manager or Stock User, which let a cashier move stock without a sale.
CASHIER_ROLES = ["PARIS Cashier"]
# + print: a cashier prints his own receipts (D-026 #2 keeps that open; G11b checks it)
CASHIER_ROLE_PERMS = {"Sales Invoice": ["read", "write", "create", "submit", "print"], "POS Profile": ["read"]}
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


# D-046 WP3: with the mode on `enforce` and an owner designated (R8_00 .. R8_99), the fixture writes that the SETUP of these tests makes to users, roles, profiles, permissions and shares
# are the owner's to make: they go through the TEST owner's own session. Only fixtures are routed (ensure_user, ensure_cashier_role, insert, put, call of the permission manager);
# every attack step still uses the session it always used, and no expected outcome changes because of this routing.
OWNER_ROUTE = {"on": False}
ENFORCED_DOCTYPES = {"User", "Role", "Role Profile", "Module Profile", "User Permission", "Custom DocPerm", "DocShare"}
PMGR_PREFIX = "frappe.core.page.permission_manager.permission_manager."


def insert(doc):
    if OWNER_ROUTE["on"] and doc.get("doctype") == "POS Profile":        # D-051 RA-11: a new POS Profile lists cashiers: the owner's act (owner_fixture.py)
        from owner_fixture import fixture_session
        return insert_as(fixture_session(), doc)
    if OWNER_ROUTE["on"] and doc.get("doctype") in ENFORCED_DOCTYPES:
        return insert_as(OWN, doc)
    return _erp_insert(doc)


def call(method, **data):
    if OWNER_ROUTE["on"] and method.startswith(PMGR_PREFIX):
        r = OWN.post(f"{URL}/api/method/{method}", data=data, timeout=900)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} -> {r.status_code}: {r.text[:300]}")
        return r.json().get("message")
    return _erp_call(method, **data)


def owner_now():
    """The owner of the moment: the designated TEST owner's session once R8_00 has designated him, Administrator (the owner of a fresh install) before that."""
    from erp_api import S as ADMIN
    return OWN if OWNER_ROUTE["on"] else ADMIN


def put(path, data):
    from erp_api import S
    if OWNER_ROUTE["on"] and path.startswith("POS Profile/") and set(data) & {"applicable_for_users", "warehouse", "company"}:
        from owner_fixture import fixture_session
        S = fixture_session()         # D-051 RA-11: the list of cashiers on a POS Profile is the owner's act (owner_fixture.py)
    elif OWNER_ROUTE["on"] and path.split("/")[0] in ENFORCED_DOCTYPES:
        S = OWN
    r = S.put(f"{URL}/api/resource/{path}", json=data, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"update {path} -> {r.status_code}: {r.text[:300]}")
    return r.json()["data"]


def insert_as(sess, doc):
    r = sess.post(f"{URL}/api/resource/{doc['doctype']}", json=doc, timeout=300)
    if r.status_code >= 400:
        raise RuntimeError(f"insert {doc['doctype']} -> {r.status_code}: {r.text[:300]}")
    return r.json()["data"]

def insert_opening(sess, doc):
    """D-072: D-132 (Michael 20 Dec 2026, SHIFT-1): a cashier's shift opens through paris_erp.api.pos.open_shift (the cashier no longer
    makes a POS Opening Entry himself); same amounts, same answer shape as insert_as."""
    r = post_opening(sess, URL, json=doc, timeout=300)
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
    return insert_opening(sess, {"doctype": "POS Opening Entry", "period_start_date": now(), "posting_date": today, "company": COMPANY,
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
    put(f"Customer/{cid}", {"credit_limits": lim,      # lead decision on D-027 B: a credit limit change needs a reason
                            "paris_credit_limit_reason": f"TEST setup gives {cid} a credit limit of {limit}, run {secrets.token_hex(3)}"})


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
# The owner's cash-out categories (I07): each a TEST reason on its own TEST expense account.
OWNER_CASH_OUT = {"TEST Petty Cash نثريات": "TEST Petty Cash", "TEST Goods Purchases": "TEST Goods Purchases",
                  "TEST Operating Expenses": "TEST Operating Expenses", "TEST Electricity": "TEST Electricity",
                  "TEST Shipping": "TEST Shipping", "TEST Transport": "TEST Transport", "TEST Other Approved": "TEST Other Approved Expenses"}
for rname, acc_name in OWNER_CASH_OUT.items():
    try_setup(f"reason {rname}", lambda rname=rname, acc_name=acc_name: get_list("PARIS Cash Move Reason", ["name"], {"name": rname}) or insert(
        {"doctype": "PARIS Cash Move Reason", "reason_name": rname, "company": COMPANY, "direction": "Out", "enabled": 1,
         "account": account(acc_name, "Indirect Expenses", None, "Expense")}))
if not get_list("Loyalty Program", ["name"], {"name": "TEST Loyalty"}):
    insert({"doctype": "Loyalty Program", "loyalty_program_name": "TEST Loyalty", "loyalty_program_type": "Single Tier Program",
            "from_date": today, "company": COMPANY, "conversion_factor": 1, "expense_account": LOY_EXP, "cost_center": CC,
            "collection_rules": [{"tier_name": "TEST Base", "min_spent": 0, "collection_factor": 10}]})
LOYAL_A = customer("TEST Audit Loyal A", "01055500001", "TEST Loyalty")
LOYAL_B = customer("TEST Audit Loyal B", "01055500002", "TEST Loyalty")
CRED = customer("TEST Audit Credit", "01055500003")
try_setup("credit limit", lambda: set_limit(CRED, 500))

PW = {u: "Test-" + secrets.token_hex(8) for u in (AC1, AC2, AC3, AM1, AACC, AACM, AOWN, AC4, AC6, AC7)}
ensure_cashier_role()
for u in (AC1, AC2, AC3, AC4, AC6, AC7):
    ensure_user(u, CASHIER_ROLES, PW[u])
ensure_user(AM1, CASHIER_ROLES + [APPROVER_ROLE], PW[AM1])
ensure_user(AACC, ["Accounts User"], PW[AACC])
ensure_user(AACM, ["Accounts Manager", "Accounts User"], PW[AACM])   # as ERPNext gives a chief accountant (a pure Accounts Manager cannot post a stock sale)
ensure_user(AOWN, ["System Manager", "Sales Master Manager"], PW[AOWN])   # Sales Master Manager: only it (and Sales User) may create a Customer in ERPNext; the D-033 tests load data as the designated owner
ensure_profile(P1, W, [AC1, AM1], AC1)      # AM1 is listed on BR4's main profile as its branch manager
ensure_profile(P1T2, W, [AC3], AC3)
ensure_profile(P2, W2, [AC2], AC2)
ensure_profile(PM, W, [AM1], AM1)
ensure_profile(PL1, W, [AC4], AC4)
ensure_profile(PL2, W, [AC6], AC6)
ensure_profile(PL3, W, [AC7], AC7)
try_setup("PL2 own shift limit", lambda: put(f"POS Profile/{PL2}", {"paris_cash_out_shift_cap": PL2_LIMIT,     # D-027 B: a change needs a reason
                                                                      "paris_limit_change_reason": "TEST BR4 L2 gets its own lower shift limit"}))
C1, C2, C3, M1 = (login(u, PW[u]) for u in (AC1, AC2, AC3, AM1))
ACCS, ACCM, OWN = (login(u, PW[u]) for u in (AACC, AACM, AOWN))
C4, C6, C7 = (login(u, PW[u]) for u in (AC4, AC6, AC7))
GUEST = requests.Session()
SHIFT = {}
for prof, sess, user in ((P1, C1, AC1), (P1T2, C3, AC3), (P2, C2, AC2), (PM, M1, AM1), (PL1, C4, AC4), (PL2, C6, AC6), (PL3, C7, AC7)):
    SHIFT[prof] = try_setup(f"shift {prof}", lambda prof=prof, sess=sess, user=user: open_shift(prof, sess, user)["name"])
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
    ok, r = api("gift_card_reconcile", sess=OWN)
    return r["mismatches"] if ok else r


def audit_logs(**filters):
    return get_list("PARIS Audit Log", ["name", "event", "user", "reference_doctype", "reference_name", "branch", "reason", "details"], filters)


def row_of(invoice, i=0):
    """Administrator reads the line id (a cashier of another branch cannot read the invoice at all)."""
    return get_doc("Sales Invoice", invoice)["items"][i]["name"]


def hidden(sess, method, **form):
    """A read through frappe.client as that user: "hidden" when refused or empty, else what came back."""
    r = sess.post(f"{URL}/api/method/{method}", data=form, timeout=120)
    if r.status_code >= 400:
        return "hidden"
    m = r.json().get("message")
    return "hidden" if m in (None, {}, [], 0) else m


def put_as(sess, path, data):
    r = sess.put(f"{URL}/api/resource/{path}", json=data, timeout=120)
    return r.status_code


def settings():
    return get_doc("PARIS Settings", "PARIS Settings")


def review_draft():
    """An offline sale over the discount cap, kept as a review Draft (as in F04)."""
    s, p = take()
    x = offline([(s, 1, 90)], [("Cash", round(p * 0.1, 2))])
    r = api("sync_offline", batch=[x])
    return (r[1]["results"][0]["invoice"] if r[0] else None), s


TESTS = []
_SUPER = {}


def supervisor():
    """A branch manager of BR4 who is NOT selling (no shift of his own): he supervises the branch's drawers. (M1 sells
    on PM all along, so under D-032 (3) he is blind-counted.)"""
    if "s" not in _SUPER:
        u = "aud.supervisor@test.example"
        PW[u] = PW[AC1]
        try_setup("supervisor", lambda: ensure_user(u, CASHIER_ROLES + [APPROVER_ROLE], PW[u]))
        try_setup("supervisor profile", lambda: ensure_profile("TEST AUDIT BR4 SUP", W, [u], u))
        _SUPER["s"] = login(u, PW[u])
    return _SUPER["s"]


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
    """D-025 #1: a POS sale is cancelled only through the logged exception (Accounts Manager with a reason); a plain
    frappe.client.cancel is refused even for the Accounts Manager. A cancelled sale cannot be refunded."""
    sku, p = take()
    ok, s = api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p)]))
    row = rows_of(s["invoice"])[0]
    cashier_cancel = rest(C1, "method", "frappe.client.cancel", form={"doctype": "Sales Invoice", "name": s["invoice"]})[0]
    cashier_exc = rest(C1, "method", "paris_erp.pos_guard.exception_action", form={"invoice": s["invoice"], "action": "cancel", "reason": REASON_TXT})[0]
    chief_plain = rest(ACCM, "method", "frappe.client.cancel", form={"doctype": "Sales Invoice", "name": s["invoice"]})[0]
    st, txt = rest(ACCM, "method", "paris_erp.pos_guard.exception_action", form={"invoice": s["invoice"], "action": "cancel",
                                                                                "reason": "TEST chief accountant cancels a wrong sale"})
    info(f"A09 exception cancel: http {st} {txt[:200]}")
    logged = [(x["event"], x["user"], x["reason"]) for x in audit_logs(reference_name=s["invoice"])]
    r = api("submit_return", payload=ret(s["invoice"], [(row, 1)]))
    R.check("A09_refund_after_cancel_and_cashier_cannot_cancel",
            (denied(cashier_cancel), denied(cashier_exc), denied(chief_plain), st, get_doc("Sales Invoice", s["invoice"])["docstatus"], logged,
             out(r), len(returns_of(s["invoice"]))),
            ("denied", "denied", "denied", 200, 2, [("pos_exception", AACM, "TEST chief accountant cancels a wrong sale")], "BAD_PAYLOAD", 0))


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


@test
def A12_cross_branch_return_only_with_the_receiving_managers_approval():
    """D-025 #2: a BR5 sale is returned at BR4 only after BR4's branch manager approves; the approval opens no general read
    of BR5 (only this sale's lines, through the API); stock comes back into BR4's warehouse, cash out of BR4's drawer;
    the approval records the original and receiving branch, the approving manager and the reason, and is used once."""
    s, p = take(warehouse=W2)
    ok, b5 = api("submit_invoice", sess=C2, payload=sale([(s, 1, 0)], [("Cash", p)], profile=P2))
    inv = b5["invoice"] if ok else "x"
    row = row_of(inv) if ok else "x"
    st4, st5 = onhand(s, W), onhand(s, W2)
    t = {}
    f0 = api("find_invoice_for_return", pos_profile=P1, invoice=inv)
    t["find_without_approval"] = len(f0[1]["invoices"]) if f0[0] else f0[1]
    t["return_without_approval"] = out(api("submit_return", payload=ret(inv, [(row, 1)])))
    t["request_without_reason"] = out(api("request_return_approval", pos_profile=P1, original_invoice=inv, reason=" "))
    okr, rq = api("request_return_approval", pos_profile=P1, original_invoice=inv, reason="TEST customer bought it in BR5")
    a = rq.get("approval") if okr else None
    t["request"] = out((okr, rq))
    t["request_answer_has_no_sale_data"] = sorted(rq) if okr else rq
    t["request_again_same_approval"] = (api("request_return_approval", pos_profile=P1, original_invoice=inv, reason="TEST the customer asks again")[1] or {}).get("approval") == a
    t["find_while_pending"] = out(api("find_invoice_for_return", pos_profile=P1, approval=a))
    t["use_while_pending"] = out(api("submit_return", payload=ret(inv, [(row, 1)], approval=a)))
    t["cashier_approves_own"] = out(api("decide_return_approval", approval=a))
    t["other_terminal_cashier_approves"] = out(api("decide_return_approval", sess=C3, approval=a))
    t["original_branch_cashier_approves"] = out(api("decide_return_approval", sess=C2, approval=a))
    t["accountant_approves"] = out(api("decide_return_approval", sess=ACCS, approval=a))
    t["chief_accountant_rest_edit"] = denied(rest(ACCM, "PUT", f"PARIS Return Approval/{a}", {"status": "Approved", "decided_by": AM1})[0])
    t["cashier_rest_read"] = denied(rest(C1, "GET", f"PARIS Return Approval/{a}")[0])
    okd, d = api("decide_return_approval", sess=M1, approval=a, note="TEST receipt checked")
    t["manager_approves"] = out((okd, d))
    t["approve_again"] = out(api("decide_return_approval", sess=M1, approval=a))
    t["rest_read_after_approval"] = denied(rest(C1, "GET", f"Sales Invoice/{inv}")[0])
    t["get_value_after_approval"] = hidden(C1, "frappe.client.get_value", doctype="Sales Invoice", filters=json.dumps({"name": inv}),
                                           fieldname=json.dumps(["name", "grand_total", "customer"]))
    okf, f = api("find_invoice_for_return", pos_profile=P1, approval=a)
    t["find_with_approval"] = (len(f["invoices"]), sorted(f["invoices"][0]), [ln["row"] for ln in f["invoices"][0]["lines"]] == [row]) if okf else f
    t["other_branch_loads_approval"] = out(api("find_invoice_for_return", sess=C2, pos_profile=P2, approval=a))
    pl = ret(inv, [(row, 1)], approval=a)
    r1 = api("submit_return", payload=pl)
    t["return"] = out(r1)
    t["replay"] = out(api("submit_return", payload=pl))
    t["second_use"] = out(api("submit_return", payload=ret(inv, [(row, 1)], approval=a)))
    rname = r1[1]["return_invoice"] if r1[0] else None
    rdoc = get_doc("Sales Invoice", rname) if rname else {}
    t["stock_br4_br5"] = (onhand(s, W) - st4, onhand(s, W2) - st5)
    t["return_in_receiving_drawer"] = (rdoc.get("pos_profile"), rdoc.get("owner"), [(x["mode_of_payment"], x["amount"]) for x in rdoc.get("payments", []) if x["amount"]])
    ap = get_doc("PARIS Return Approval", a) if a else {}
    t["approval_record"] = {k: ap.get(k) for k in ("status", "original_branch", "receiving_branch", "original_pos_profile", "receiving_pos_profile",
                                                   "cross_branch", "requested_by", "decided_by", "reason", "return_invoice")}
    t["audit_log"] = sorted((x["event"], x["user"]) for x in audit_logs(reference_name=["in", [a or "-", rname or "-"]]))
    info(f"A12 {t}")
    R.check("A12_cross_branch_return_only_with_the_receiving_managers_approval", t, {
        "find_without_approval": 0, "return_without_approval": "BRANCH_APPROVAL_REQUIRED", "request_without_reason": "REASON_REQUIRED",
        "request": "pending_approval", "request_answer_has_no_sale_data": ["approval", "cross_branch", "refund_mode", "status"],
        "request_again_same_approval": True, "find_while_pending": "APPROVAL_REQUIRED", "use_while_pending": "APPROVAL_REQUIRED",
        "cashier_approves_own": "PERMISSION", "other_terminal_cashier_approves": "PERMISSION", "original_branch_cashier_approves": "PERMISSION",
        "accountant_approves": "PERMISSION", "chief_accountant_rest_edit": "denied", "cashier_rest_read": "denied", "manager_approves": "approved",
        "approve_again": "BAD_PAYLOAD", "rest_read_after_approval": "denied", "get_value_after_approval": "hidden",
        "find_with_approval": (1, ["approval", "cross_branch", "grand_total", "invoice", "lines", "posting_date", "refund_mode"], True),
        "other_branch_loads_approval": "APPROVAL_REQUIRED", "return": "created", "replay": "duplicate", "second_use": "APPROVAL_USED",
        "stock_br4_br5": (1, 0), "return_in_receiving_drawer": (P1, AC1, [("Cash", -float(p))]),
        "approval_record": {"status": "Used", "original_branch": wh(W2), "receiving_branch": wh(W), "original_pos_profile": P2,
                            "receiving_pos_profile": P1, "cross_branch": 1, "requested_by": AC1, "decided_by": AM1,
                            "reason": "TEST customer bought it in BR5", "return_invoice": rname},
        "audit_log": sorted([("return_approval", AM1), ("return_approval_used", AC1)])})


@test
def A13_cross_branch_approval_wrong_manager_rejection_and_concurrency():
    t = {}
    s, p = take()
    ok, s4 = api("submit_invoice", payload=sale([(s, 1, 0)], [("Cash", p)]))
    okr, rq = api("request_return_approval", sess=C2, pos_profile=P2, original_invoice=s4["invoice"], reason="TEST bought in BR4")
    t["br5_request"] = out((okr, rq))
    t["br4_manager_decides_br5_return"] = out(api("decide_return_approval", sess=M1, approval=rq.get("approval"))) if okr else rq
    okl, lst = api("return_approvals", sess=M1)
    t["br4_manager_list_hides_br5_requests"] = (rq.get("approval") in [x["approval"] for x in lst["approvals"]]) if okl and okr else lst
    t["owner_decides_any_branch"] = out(api("decide_return_approval", sess=OWN, approval=rq.get("approval"))) if okr else rq     # D-026 #3
    t["same_branch_needs_no_approval"] = out(api("request_return_approval", pos_profile=P1, original_invoice=s4["invoice"], reason="TEST same branch sale returned"))
    # rejected: cannot be used
    s2, p2 = take(warehouse=W2)
    ok2, b = api("submit_invoice", sess=C2, payload=sale([(s2, 1, 0)], [("Cash", p2)], profile=P2))
    okq, rj = api("request_return_approval", pos_profile=P1, original_invoice=b["invoice"], reason="TEST to be rejected")
    t["reject"] = out(api("decide_return_approval", sess=M1, approval=rj.get("approval"), approve=0)) if okq else rj
    t["use_rejected"] = out(api("submit_return", payload=ret(b["invoice"], [(row_of(b["invoice"]), 1)], approval=rj.get("approval")))) if okq else rj
    # concurrency: five approvals of one request at the same moment, then four returns with the one approval
    s3, p3 = take(warehouse=W2)
    ok3, c = api("submit_invoice", sess=C2, payload=sale([(s3, 1, 0)], [("Cash", p3)], profile=P2))
    okc, rc = api("request_return_approval", pos_profile=P1, original_invoice=c["invoice"], reason="TEST concurrent approvals of one return")
    sessions = [login(AM1, PW[AM1]) for _ in range(5)]
    res = parallel([lambda x=x: api("decide_return_approval", sess=x, approval=rc.get("approval")) for x in sessions])
    t["parallel_approvals"] = sorted(out(x) for x in res)
    row3 = row_of(c["invoice"])
    cs = [login(AC1, PW[AC1]) for _ in range(4)]
    res2 = parallel([lambda x=x: api("submit_return", sess=x, payload=ret(c["invoice"], [(row3, 1)], approval=rc.get("approval"))) for x in cs])
    sts = sorted(out(x) for x in res2)
    t["parallel_returns_created"] = (sts.count("created"), len(returns_of(c["invoice"])), sorted(set(x for x in sts if x != "created")))
    t["approvals_logged_once"] = len(audit_logs(reference_name=rc.get("approval"), event="return_approval"))
    info(f"A13 {t}")
    R.check("A13_cross_branch_approval_wrong_manager_rejection_and_concurrency", t, {
        "br5_request": "pending_approval", "br4_manager_decides_br5_return": "PERMISSION", "br4_manager_list_hides_br5_requests": False,
        "owner_decides_any_branch": "approved", "same_branch_needs_no_approval": "NO_APPROVAL_NEEDED", "reject": "rejected",
        "use_rejected": "APPROVAL_REQUIRED", "parallel_approvals": ["BAD_PAYLOAD"] * 4 + ["approved"],
        "parallel_returns_created": (1, 1, ["APPROVAL_USED"]), "approvals_logged_once": 1})


@test
def A14_refund_to_the_original_payment_method():
    """D-025 #4: by default every share goes back the way it was paid; cash for a card share needs the branch manager's
    approval (same branch), is logged, and the approval is for that one sale."""
    t = {}
    s, p = take()
    ok, a = api("submit_invoice", payload=sale([(s, 1, 0)], [("TEST Card", p)]))
    t["card_sale_default"] = (out(api("submit_return", payload=ret(a["invoice"], [(row_of(a["invoice"]), 1)]))), refunded(a["invoice"]))
    s2, p2 = take(min_qty=2, min_price=100)
    ok2, b = api("submit_invoice", payload=sale([(s2, 2, 0)], [("TEST Card", 100), ("Cash", 2 * p2 - 100)]))
    rb = [out(api("submit_return", payload=ret(b["invoice"], [(row_of(b["invoice"]), 1)]))) for _ in range(2)]
    t["mixed_sale_two_returns"] = (rb, refunded(b["invoice"]))
    s3, p3 = take()
    ok3, c = api("submit_invoice", payload=sale([(s3, 1, 0)], [("TEST Card", p3)]))
    row3 = row_of(c["invoice"])
    t["cash_without_approval"] = out(api("submit_return", payload=ret(c["invoice"], [(row3, 1)], refund_mode="Cash")))
    okr, rq = api("request_return_approval", pos_profile=P1, original_invoice=c["invoice"], reason="TEST card terminal down", refund_mode="Cash")
    ap = rq.get("approval") if okr else None
    t["cashier_approves"] = out(api("decide_return_approval", approval=ap))
    t["manager_approves"] = out(api("decide_return_approval", sess=M1, approval=ap))
    s4, p4 = take()
    ok4, d = api("submit_invoice", payload=sale([(s4, 1, 0)], [("TEST Card", p4)]))
    t["approval_on_another_sale"] = out(api("submit_return", payload=ret(d["invoice"], [(row_of(d["invoice"]), 1)], refund_mode="Cash", approval=ap)))
    rc = api("submit_return", payload=ret(c["invoice"], [(row3, 1)], refund_mode="Cash", approval=ap))
    t["cash_with_approval"] = (out(rc), refunded(c["invoice"]))
    rname = rc[1]["return_invoice"] if rc[0] else "-"
    t["logged"] = sorted((x["event"], x["user"], x["reason"]) for x in audit_logs(reference_name=rname))
    info(f"A14 {t}")
    R.check("A14_refund_to_the_original_payment_method", t, {
        "card_sale_default": ("created", {"TEST Card": float(p)}),
        "mixed_sale_two_returns": (["created", "created"], {"TEST Card": 100.0, "Cash": float(2 * p2 - 100)}),
        "cash_without_approval": "APPROVAL_REQUIRED", "cashier_approves": "PERMISSION", "manager_approves": "approved",
        "approval_on_another_sale": "APPROVAL_INVALID", "cash_with_approval": ("created", {"Cash": float(p3)}),
        "logged": sorted([("refund_mode_override", AC1, "TEST card terminal down"), ("return_approval_used", AC1, "TEST card terminal down")])})


@test
def A15_owner_approves_a_cross_branch_return():
    """D-026 #3: the owner (System Manager / PARIS Owner) may approve a cross-branch return instead of the receiving
    branch's manager; his approval is recorded as such (approver_role Owner), logged, single use, and the quantity,
    stock and cash controls still apply. Concurrent owner and manager decisions give exactly one."""
    t = {}
    s, p = take(warehouse=W2)
    ok, b5 = api("submit_invoice", sess=C2, payload=sale([(s, 1, 0)], [("Cash", p)], profile=P2))
    inv = b5["invoice"] if ok else "x"
    row = row_of(inv) if ok else "x"
    st4, st5 = onhand(s, W), onhand(s, W2)
    okr, rq = api("request_return_approval", pos_profile=P1, original_invoice=inv, reason="TEST owner approves this return")
    a = rq.get("approval") if okr else None
    okd, d = api("decide_return_approval", sess=OWN, approval=a, note="TEST owner")
    t["owner_approves"] = (out((okd, d)), (d or {}).get("approver_role") if okd else None)
    t["owner_approves_again"] = out(api("decide_return_approval", sess=OWN, approval=a))
    t["manager_after_owner"] = out(api("decide_return_approval", sess=M1, approval=a))
    t["qty_over_sold"] = out(api("submit_return", payload=ret(inv, [(row, 2)], approval=a)))
    pl = ret(inv, [(row, 1)], approval=a)
    r1 = api("submit_return", payload=pl)
    t["return"] = out(r1)
    t["replay"] = out(api("submit_return", payload=pl))
    t["second_use"] = out(api("submit_return", payload=ret(inv, [(row, 1)], approval=a)))
    rname = r1[1]["return_invoice"] if r1[0] else None
    rdoc = get_doc("Sales Invoice", rname) if rname else {}
    t["stock_and_cash"] = (onhand(s, W) - st4, onhand(s, W2) - st5, rdoc.get("pos_profile"),
                           [(x["mode_of_payment"], x["amount"]) for x in rdoc.get("payments", []) if x["amount"]])
    ap = get_doc("PARIS Return Approval", a) if a else {}
    t["record"] = {k: ap.get(k) for k in ("status", "decided_by", "approver_role", "requested_by", "return_invoice")}
    lg = audit_logs(reference_name=a or "-", event="return_approval")
    t["logged"] = [(x["user"], json.loads(x["details"] or "{}").get("approver_role")) for x in lg]
    # concurrent decisions by the owner and the manager on one request: exactly one
    s2, p2 = take(warehouse=W2)
    ok2, c = api("submit_invoice", sess=C2, payload=sale([(s2, 1, 0)], [("Cash", p2)], profile=P2))
    okc, rc = api("request_return_approval", pos_profile=P1, original_invoice=c["invoice"], reason="TEST owner and manager at once")
    who = [login(AOWN, PW[AOWN]), login(AM1, PW[AM1]), login(AOWN, PW[AOWN]), login(AM1, PW[AM1])]
    res = parallel([lambda x=x: api("decide_return_approval", sess=x, approval=rc.get("approval")) for x in who])
    t["parallel_owner_and_manager"] = sorted(out(x) for x in res)
    apc = get_doc("PARIS Return Approval", rc["approval"]) if okc else {}
    t["parallel_record_consistent"] = (apc.get("approver_role"), apc.get("decided_by")) in (("Owner", AOWN), ("Branch Manager", AM1))
    t["parallel_logged_once"] = len(audit_logs(reference_name=rc.get("approval") or "-", event="return_approval"))
    info(f"A15 {t}")
    R.check("A15_owner_approves_a_cross_branch_return", t, {
        "owner_approves": ("approved", "Owner"), "owner_approves_again": "BAD_PAYLOAD", "manager_after_owner": "BAD_PAYLOAD",
        "qty_over_sold": "RETURN_QTY", "return": "created", "replay": "duplicate", "second_use": "APPROVAL_USED",
        "stock_and_cash": (1, 0, P1, [("Cash", -float(p))]),
        "record": {"status": "Used", "decided_by": AOWN, "approver_role": "Owner", "requested_by": AC1, "return_invoice": rname},
        "logged": [(AOWN, "Owner")], "parallel_owner_and_manager": ["BAD_PAYLOAD"] * 3 + ["approved"], "parallel_record_consistent": True,
        "parallel_logged_once": 1})


@test
def A16_approved_lines_bound_and_two_person_rule():
    """Review 2 #8 + D-027 A: a return approval binds the approved lines, quantities and amount; the return that uses it
    cannot exceed them; the manager who approved it cannot execute it (two-person rule); it is used once, also under
    concurrency; the approval records items, quantities, amount, both branches, executor, approver, reason and times."""
    t = {}
    a_sku, pa = take(warehouse=W2, min_qty=3)
    b_sku, pb = take(warehouse=W2)
    ok, s5 = api("submit_invoice", sess=C2, payload=sale([(a_sku, 2, 0), (b_sku, 1, 0)], [("Cash", 2 * pa + pb)], profile=P2))
    inv = s5["invoice"] if ok else "x"
    items = get_doc("Sales Invoice", inv)["items"] if ok else []
    ra = next((i["name"] for i in items if i["item_code"] == a_sku), "x")
    rb = next((i["name"] for i in items if i["item_code"] == b_sku), "x")
    t["bad_lines"] = out(api("request_return_approval", pos_profile=P1, original_invoice=inv, reason="TEST two pieces back",
                             lines=[{"item_code": a_sku, "qty": 5}]))
    okr, rq = api("request_return_approval", pos_profile=P1, original_invoice=inv, reason="TEST one piece of the first model back",
                  lines=[{"item_code": a_sku, "qty": 1}])
    ap = rq.get("approval") if okr else None
    okd, d = api("decide_return_approval", sess=M1, approval=ap, note="TEST checked")
    t["decision_shows_approved_lines"] = [(x["item_code"], x["qty"]) for x in (d or {}).get("lines", [])] if okd else d
    t["approver_executes"] = out(api("submit_return", sess=M1, payload=ret(inv, [(ra, 1)], profile=PM, approval=ap)))
    t["line_not_approved"] = out(api("submit_return", payload=ret(inv, [(rb, 1)], approval=ap)))
    t["qty_over_approved"] = out(api("submit_return", payload=ret(inv, [(ra, 2)], approval=ap)))
    f = api("find_invoice_for_return", pos_profile=P1, approval=ap)
    t["find_shows_only_approved"] = [(x["item_code"], x["returnable_qty"]) for x in f[1]["invoices"][0]["lines"]] if f[0] else f[1]
    res = parallel([lambda x=x, pr=pr: api("submit_return", sess=x, payload=ret(inv, [(ra, 1)], profile=pr, approval=ap))
                    for x, pr in ((login(AC1, PW[AC1]), P1), (login(AC3, PW[AC3]), P1T2), (login(AC1, PW[AC1]), P1))])
    sts = sorted(out(x) for x in res)
    t["parallel_executors"] = (sts.count("created"), sorted(set(x for x in sts if x != "created")))
    rname = next((x[1]["return_invoice"] for x in res if x[0] and (x[1] or {}).get("status") == "created"), None)
    t["replay_after_use"] = out(api("submit_return", payload=ret(inv, [(ra, 1)], approval=ap)))
    doc = get_doc("PARIS Return Approval", ap) if ap else {}
    lines = json.loads(doc.get("lines") or "[]")
    t["record"] = {"lines": [(x["item_code"], x["qty"]) for x in lines], "qty": doc.get("qty"), "amount": doc.get("amount"),
                   "return_qty": doc.get("return_qty"), "return_amount": doc.get("return_amount"), "original_branch": doc.get("original_branch"),
                   "receiving_branch": doc.get("receiving_branch"), "decided_by": doc.get("decided_by"), "executor_differs": doc.get("used_by") not in (None, AM1),
                   "reason": doc.get("reason"), "times": bool(doc.get("requested_on") and doc.get("decided_on") and doc.get("used_on")),
                   "return_invoice": doc.get("return_invoice") == rname}
    lg = audit_logs(reference_name=rname or "-", event="return_approval_used")
    det = json.loads(lg[0]["details"]) if lg else {}
    t["logged"] = (len(lg), det.get("approved_by"), det.get("executor") not in (None, AM1), det.get("return_qty"))
    info(f"A16 {t}")
    R.check("A16_approved_lines_bound_and_two_person_rule", t, {
        "bad_lines": "BAD_PAYLOAD", "decision_shows_approved_lines": [(a_sku, 1.0)], "approver_executes": "PERMISSION",
        "line_not_approved": "APPROVAL_LINES", "qty_over_approved": "APPROVAL_LINES", "find_shows_only_approved": [(a_sku, 1.0)],
        "parallel_executors": (1, ["APPROVAL_USED"]), "replay_after_use": "APPROVAL_USED",
        "record": {"lines": [(a_sku, 1.0)], "qty": 1.0, "amount": float(pa), "return_qty": 1.0, "return_amount": float(pa),
                   "original_branch": wh(W2), "receiving_branch": wh(W), "decided_by": AM1, "executor_differs": True,
                   "reason": "TEST one piece of the first model back", "times": True, "return_invoice": True},
        "logged": (1, AM1, True, 1.0)})


# =============================================================== B. Server authority on the sale
@test
def B01_client_totals_taxes_warehouse_and_identity_ignored():
    sku, p = take()
    st4, st5 = onhand(sku, W), onhand(sku, W2)
    pl = sale([(sku, 1, 0)], [("Cash", p)], grand_total=1, rounded_total=1, paid_amount=1, posting_date="2020-01-01", set_warehouse=wh(W2),
              update_stock=0, is_return=1, company="X", selling_price_list="TEST WHOLESALE", ignore_pricing_rule=0, owner="Administrator",
              docstatus=0, taxes=[{"charge_type": "Actual", "account_head": ACC["Cash"], "tax_amount": -100, "description": "x"}],
              additional_discount_percentage=90, loyalty_amount=p, write_off_amount=p)
    pl["items"][0].update({"price": 1, "rate": 1, "price_list_rate": 1, "amount": 1, "warehouse": wh(W2)})
    # paris-lab merge (D-072 reason): since F37 (D-091) discount_amount on the invoice and on a line is a REAL input (a fixed-amount discount under the
    # caps), no longer junk to ignore. B01 keeps every other client field it proves ignored; the old full-price discount_amount is now its own attack
    # below (B01b): it must be refused, never turned into a free sale.
    bad = dict(pl, discount_amount=p, items=[dict(pl["items"][0], discount_amount=p)])
    okb, rb = api("submit_invoice", payload=bad)
    R.check("B01b_client_full_price_discount_amount_never_gives_the_piece_away", (okb, onhand(sku, W) - st4, onhand(sku, W2) - st5), (False, 0, 0))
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
def C07_cash_out_limit_per_shift():
    """D-025 #5 (the audit's C07: 3 x 499 under the 500 cap needed no approval). The cap per move stays, and the cash out
    of a whole shift is capped too: PARIS Settings (default 1,500) or the POS Profile's own limit. Cash in does not raise
    the limit. Above it the move waits for the branch manager."""
    lim1 = [out(api("cash_move", sess=C4, pos_profile=PL1, direction="out", amount=CAP - 1, reason=REASON_OUT)) for _ in range(3)]
    lim1.append(out(api("cash_move", sess=C4, pos_profile=PL1, direction="out", amount=3, reason=REASON_OUT)))         # 1500.00: at the limit
    over = api("cash_move", sess=C4, pos_profile=PL1, direction="out", amount=1, reason=REASON_OUT)                     # 1501
    lim1.append(out(over))
    lim1.append(out(api("cash_move", sess=C4, pos_profile=PL1, direction="in", amount=400, reason=REASON_IN)))        # under the per-move cap
    lim1.append(out(api("cash_move", sess=C4, pos_profile=PL1, direction="out", amount=1, reason=REASON_OUT)))
    own = [out(api("cash_move", sess=C6, pos_profile=PL2, direction="out", amount=CAP - 1, reason=REASON_OUT)) for _ in range(3)]
    third = get_list("PARIS Cash Move", ["name"], {"pos_profile": PL2, "approval_status": "Pending", "docstatus": 0})
    appr = out(api("approve_cash_move", sess=M1, cash_move=third[0]["name"])) if third else "none pending"
    after = out(api("cash_move", sess=C6, pos_profile=PL2, direction="out", amount=1, reason=REASON_OUT))
    big = api("cash_move", sess=C6, pos_profile=PL2, direction="in", amount=CAP + 1, reason=REASON_IN)
    posted = sum(m["amount"] for m in get_list("PARIS Cash Move", ["amount"], {"pos_profile": PL1, "direction": "Out", "docstatus": 1}))
    R.check("C07_cash_out_limit_per_shift",
            (lim1, (over[1] or {}).get("why") if over[0] else over[1], (over[1] or {}).get("shift_limit") if over[0] else None, round(posted, 2),
             own, appr, after, out(big), (big[1] or {}).get("why") if big[0] else None),
            (["created", "created", "created", "created", "pending_approval", "created", "pending_approval"], "shift_limit", SHIFT_LIMIT_DEFAULT,
             SHIFT_LIMIT_DEFAULT, ["created", "created", "pending_approval"], "approved", "pending_approval", "pending_approval", "move_cap"))
    for m in get_list("PARIS Cash Move", ["name"], {"pos_profile": ["in", [PL1, PL2]], "approval_status": "Pending", "docstatus": 0}):
        api("approve_cash_move", sess=OWN, cash_move=m["name"], approve=0)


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


@test
def C09_cross_branch_approval_only_with_an_explicit_authority():
    """D-025 #3: BR4's manager cannot approve BR5's cash out; an exceptional authority is a PARIS Branch Authority that only
    the owner (System Manager) creates, off unless enabled, tracked, and every use is logged."""
    t = {}
    body = {"user": AM1, "warehouse": wh(W2), "enabled": 1, "reason": "TEST covering BR5 this week"}
    t["cashier_creates_authority"] = denied(rest(C1, "POST", "PARIS Branch Authority", body)[0])
    t["manager_grants_himself"] = denied(rest(M1, "POST", "PARIS Branch Authority", body)[0])
    t["chief_accountant_grants"] = denied(rest(ACCM, "POST", "PARIS Branch Authority", body)[0])
    ok, mv = api("cash_move", sess=C2, pos_profile=P2, direction="out", amount=CAP + 20, reason=REASON_OUT)
    name = mv["cash_move"] if ok else None
    t["without_authority"] = out(api("approve_cash_move", sess=M1, cash_move=name))
    # D-057 RA-14 policy edit (old: the owner role holder aud.owner (System Manager) makes and enables the authority; new: the DESIGNATED owner account does, D-033:
    # Administrator while none is designated, through owner_fixture.fixture_session, as for the POS Profile fixtures of RA-11). Every expectation is unchanged.
    from owner_fixture import fixture_session
    OWNR = fixture_session()
    ra = OWNR.post(f"{URL}/api/resource/PARIS Branch Authority", json={"user": AM1, "warehouse": wh(W2), "reason": "TEST covering BR5 this week"}, timeout=120)
    st, txt = ra.status_code, ra.text[:300]
    auth = ra.json()["data"]["name"] if st < 400 else None
    t["owner_creates_it_disabled"] = (st, get_doc("PARIS Branch Authority", auth)["enabled"] if auth else txt[:120])
    t["disabled_authority"] = out(api("approve_cash_move", sess=M1, cash_move=name))
    # D-057 RA-14 policy edit (old: {"enabled": 1}; new: a short valid_until is required while enabled): the owner enables it for one week
    t["owner_enables"] = put_as(OWNR, f"PARIS Branch Authority/{auth}", {"enabled": 1, "valid_until": str(datetime.date.today() + datetime.timedelta(days=7))}) if auth else None
    t["manager_edits_own_authority"] = denied(put_as(M1, f"PARIS Branch Authority/{auth}", {"valid_until": "2099-12-31"})) if auth else None
    t["enabled_authority"] = out(api("approve_cash_move", sess=M1, cash_move=name))
    t["logged"] = [(x["event"], x["user"], x["branch"], x["reason"]) for x in audit_logs(reference_name=name or "-")]
    t["tracked"] = len(get_list("Version", ["name"], {"ref_doctype": "PARIS Branch Authority", "docname": auth or "-"})) >= 1
    put_as(OWNR, f"PARIS Branch Authority/{auth}", {"enabled": 0}) if auth else None
    ok2, mv2 = api("cash_move", sess=C2, pos_profile=P2, direction="out", amount=CAP + 21, reason=REASON_OUT)
    t["after_disable"] = out(api("approve_cash_move", sess=M1, cash_move=mv2["cash_move"])) if ok2 else mv2
    t["gift_cancel_other_branch"] = None
    code, iss = issue(30, sess=C2, profile=P2)
    t["gift_cancel_other_branch"] = out(api("gift_card_cancel_entry", sess=M1, entry=iss["entry"])) if code else iss
    if ok2:
        api("approve_cash_move", sess=OWN, cash_move=mv2["cash_move"], approve=0)
    info(f"C09 {t}")
    R.check("C09_cross_branch_approval_only_with_an_explicit_authority", t, {
        "cashier_creates_authority": "denied", "manager_grants_himself": "denied", "chief_accountant_grants": "denied",
        "without_authority": "PERMISSION", "owner_creates_it_disabled": (200, 0), "disabled_authority": "PERMISSION", "owner_enables": 200,
        "manager_edits_own_authority": "denied", "enabled_authority": "approved",
        "logged": [("cross_branch_approval", AM1, wh(W2), "TEST covering BR5 this week")], "tracked": True, "after_disable": "PERMISSION",
        "gift_cancel_other_branch": "PERMISSION"})


@test
def C10_concurrent_cash_outs_cannot_cross_the_shift_limit():
    """D-025 #5 under concurrency: six cash outs of 400 at the same moment on a fresh shift (limit 1,500): three post
    (1,200), the others wait for the manager; the drawer never loses more than the limit without approval."""
    sessions = [login(AC7, PW[AC7]) for _ in range(6)]
    res = parallel([lambda x=x: api("cash_move", sess=x, pos_profile=PL3, direction="out", amount=400, reason=REASON_OUT) for x in sessions])
    sts = sorted(out(x) for x in res)
    posted = sum(m["amount"] for m in get_list("PARIS Cash Move", ["amount"], {"pos_profile": PL3, "direction": "Out", "docstatus": 1}))
    R.check("C10_concurrent_cash_outs_cannot_cross_the_shift_limit", (sts.count("created"), sts.count("pending_approval"), round(posted, 2),
                                                                     [x for x in sts if x not in ("created", "pending_approval")]),
            (3, 3, 1200.0, []))
    info(f"C10 statuses {sts}")
    for m in get_list("PARIS Cash Move", ["name"], {"pos_profile": PL3, "approval_status": "Pending", "docstatus": 0}):
        api("approve_cash_move", sess=OWN, cash_move=m["name"], approve=0)


@test
def C11_blind_count():
    """D-025 #6: the cashier's closing preview carries no expected amount (nor the sales and drawer totals it is made of);
    the branch manager and the accountants see it, enforced on the server. The closing answer shows expected and
    difference after the count (Z01)."""
    t = {}
    pre = api("close_shift", pos_profile=P1, preview=1)
    t["cashier_preview_keys"] = sorted({k for m in pre[1]["modes"] for k in m}) if pre[0] else pre[1]
    t["cashier_preview_blind"] = pre[1].get("blind") if pre[0] else pre[1]
    t["cashier_preview_mentions_expected"] = ("expected" in json.dumps(pre[1]) or "invoice_payments" in json.dumps(pre[1])) if pre[0] else pre[1]
    t["cashier_preview_string_flag"] = out(api("close_shift", pos_profile=P1, preview="true"))       # cint("true") = 0: a closing without a count
    mgr = api("close_shift", sess=M1, pos_profile=PM, preview=1)
    t["manager_own_preview"] = (mgr[1].get("blind"), all("expected_amount" in m for m in mgr[1]["modes"])) if mgr[0] else mgr[1]
    sm = api("shift_summary", sess=M1, pos_profile=P1)
    t["manager_summary_own_branch"] = all("expected_amount" in m for m in sm[1]["modes"]) if sm[0] else sm[1]
    t["manager_summary_other_branch"] = out(api("shift_summary", sess=M1, pos_profile=P2))
    sa = api("shift_summary", sess=ACCS, pos_profile=P2)
    t["accountant_summary"] = all("expected_amount" in m for m in sa[1]["modes"]) if sa[0] else sa[1]
    t["cashier_summary"] = out(api("shift_summary", pos_profile=P1))
    t["other_terminal_cashier_summary"] = out(api("shift_summary", sess=C3, pos_profile=P1))
    t["guest_summary"] = GUEST.post(f"{URL}/api/method/{API}shift_summary", data={"pos_profile": P1}, timeout=60).status_code >= 400
    info(f"C11 {t}")
    R.check("C11_blind_count", t, {
        "cashier_preview_keys": ["mode_of_payment", "opening_amount"], "cashier_preview_blind": 1, "cashier_preview_mentions_expected": False,
        "cashier_preview_string_flag": "BAD_PAYLOAD", "manager_own_preview": (1, False), "manager_summary_own_branch": True,
        "manager_summary_other_branch": "PERMISSION", "accountant_summary": True, "cashier_summary": "PERMISSION",
        "other_terminal_cashier_summary": "PERMISSION", "guest_summary": True})
    R.not_tested("C11b_blind_count_other_channels", "the cashier can still add up his own shift's sales (Sales Invoice list of his branch, "
                 "ERPNext's whitelisted pos_closing_entry.get_invoices) and so work out the expected cash; closing those channels needs "
                 "an owner decision (see the report)")


@test
def C12_limits_are_set_by_the_owner_only():
    """D-025 #5 / #7: the shift limit and the gift card maximum are PARIS Settings fields at permission level 1: only a
    System Manager writes them (the Accounts Manager reads them). A cashier cannot change a POS Profile's own limit."""
    before = settings()
    t = {"cashier_settings": denied(put_as(C1, "PARIS Settings/PARIS Settings", {"cash_out_shift_limit": 99999, "gift_card_max_balance": 99999})),
         "manager_settings": denied(put_as(M1, "PARIS Settings/PARIS Settings", {"cash_out_shift_limit": 99999}))}
    put_as(ACCM, "PARIS Settings/PARIS Settings", {"cash_out_shift_limit": 99999, "gift_card_max_balance": 99999})
    after = settings()
    t["chief_accountant_changes_limits"] = "ALLOWED" if (after.get("cash_out_shift_limit"), after.get("gift_card_max_balance")) != (
        before.get("cash_out_shift_limit"), before.get("gift_card_max_balance")) else "denied"
    t["cashier_profile_limit"] = denied(rest(C1, "method", "frappe.client.set_value", form={"doctype": "POS Profile", "name": PL1,
                                                                                        "fieldname": "paris_cash_out_shift_cap", "value": 999999})[0])
    t["manager_profile_limit"] = denied(rest(M1, "PUT", f"POS Profile/{PL1}", {"paris_cash_out_shift_cap": 999999})[0])
    t["owner_reads"] = (settings().get("cash_out_shift_limit"), settings().get("gift_card_max_balance"))
    R.check("C12_limits_are_set_by_the_owner_only", t, {"cashier_settings": "denied", "manager_settings": "denied",
                                                       "chief_accountant_changes_limits": "denied", "cashier_profile_limit": "denied",
                                                       "manager_profile_limit": "denied", "owner_reads": (SHIFT_LIMIT_DEFAULT, GIFT_MAX)})


@test
def C13_shift_limit_default_and_owner_configuration():
    """D-026 #1: the per-shift cash-out limit is 1,500 by default and the owner (System Manager) changes it centrally;
    the change reaches the cashier screen (C12: nobody else can change it)."""
    b0 = api("bootstrap", pos_profile=P1)
    st = put_as(OWN, "PARIS Settings/PARIS Settings", {"cash_out_shift_limit": 1600, "limit_change_reason": "TEST C13 owner raises the shift limit for the sale week"})
    b1 = api("bootstrap", pos_profile=P1)
    put_as(OWN, "PARIS Settings/PARIS Settings", {"cash_out_shift_limit": SHIFT_LIMIT_DEFAULT, "limit_change_reason": "TEST C13 sale week over, shift limit back to default"})
    b2 = api("bootstrap", pos_profile=P1)
    lim = lambda b: b[1]["profile"].get("cash_out_shift_limit") if b[0] else b[1]  # noqa: E731
    R.check("C13_shift_limit_default_and_owner_configuration", (lim(b0), st, lim(b1), lim(b2)), (SHIFT_LIMIT_DEFAULT, 200, 1600.0, SHIFT_LIMIT_DEFAULT))


@test
def C14_closing_only_through_close_shift():
    """D-026 #2: a cashier cannot create, submit or cancel a POS Closing Entry outside close_shift (not even with a
    written reason); the owner cancels a closing only as a logged exception with the reason written on it."""
    t = {}
    od = get_doc("POS Opening Entry", SHIFT[PL3])
    doc = {"doctype": "POS Closing Entry", "pos_opening_entry": SHIFT[PL3], "period_start_date": od["period_start_date"], "period_end_date": now(60),
           "posting_date": today, "company": COMPANY, "pos_profile": PL3, "user": AC7,
           "payment_reconciliation": [{"mode_of_payment": "Cash", "opening_amount": OPENING_CASH, "expected_amount": 0, "closing_amount": 0}]}
    t["cashier_draft"] = denied(rest(C7, "POST", "POS Closing Entry", dict(doc, docstatus=0))[0])
    t["cashier_submit"] = denied(rest(C7, "POST", "POS Closing Entry", dict(doc, docstatus=1))[0])
    t["cashier_with_reason"] = denied(rest(C7, "POST", "POS Closing Entry", dict(doc, docstatus=1, paris_exception_reason=REASON_TXT))[0])
    t["manager_submit"] = denied(rest(M1, "POST", "POS Closing Entry", dict(doc, docstatus=1, paris_exception_reason=REASON_TXT))[0])
    summ = api("shift_summary", sess=ACCS, pos_profile=PL3)
    exp = next((m["expected_amount"] for m in summ[1]["modes"] if m["mode_of_payment"] == "Cash"), 0) if summ[0] else 0
    cl = api("close_shift", sess=C7, pos_profile=PL3, counted={"Cash": exp})
    name = cl[1]["closing"] if cl[0] else None
    t["close_shift"] = out(cl)
    t["cashier_cancel"] = denied(rest(C7, "method", "frappe.client.cancel", form={"doctype": "POS Closing Entry", "name": name})[0]) if name else None
    t["owner_cancel_without_reason"] = denied(rest(OWN, "method", "frappe.client.cancel", form={"doctype": "POS Closing Entry", "name": name})[0]) if name else None
    rest(OWN, "method", "frappe.client.set_value", form={"doctype": "POS Closing Entry", "name": name, "fieldname": "paris_exception_reason",
                                                        "value": "TEST owner reopens a shift closed by mistake"}) if name else None
    st = rest(OWN, "method", "frappe.client.cancel", form={"doctype": "POS Closing Entry", "name": name})[0] if name else None
    t["owner_cancel_with_reason"] = (st, get_doc("POS Closing Entry", name)["docstatus"] if name else None)
    t["logged"] = [(x["event"], x["user"], x["reason"]) for x in audit_logs(reference_name=name or "-")]
    info(f"C14 {t}")
    R.check("C14_closing_only_through_close_shift", t, {
        "cashier_draft": "denied", "cashier_submit": "denied", "cashier_with_reason": "denied", "manager_submit": "denied", "close_shift": "closed",
        "cashier_cancel": "denied", "owner_cancel_without_reason": "denied", "owner_cancel_with_reason": (200, 2),
        "logged": [("pos_exception", AOWN, "TEST owner reopens a shift closed by mistake")]})


@test
def S01_no_stock_movement_outside_the_cashier_flow():
    """Review 2 P01 / D-027 priority: a cashier or branch manager moves no stock except through a sale or a return of
    the cashier API: no Stock Entry (issue, transfer, receipt), Delivery Note, Sales Order, Stock Reconciliation,
    Purchase Receipt or Material Request, in his branch or another; the cashier role carries no stock or selling role."""
    s4, p4 = take(min_qty=2)
    s5, _p5 = take(warehouse=W2)
    st0 = (onhand(s4, W), onhand(s5, W2))
    docs = {
        "material_issue_own": {"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": COMPANY, "docstatus": 1,
                               "items": [{"item_code": s4, "qty": 1, "s_warehouse": wh(W)}]},
        "material_issue_other": {"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": COMPANY, "docstatus": 1,
                                 "items": [{"item_code": s5, "qty": 1, "s_warehouse": wh(W2)}]},
        "transfer_other_to_own": {"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "company": COMPANY, "docstatus": 1,
                                  "items": [{"item_code": s5, "qty": 1, "s_warehouse": wh(W2), "t_warehouse": wh(W)}]},
        "material_receipt": {"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY, "docstatus": 1,
                             "items": [{"item_code": s4, "qty": 5, "t_warehouse": wh(W), "basic_rate": 1}]},
        "draft_stock_entry": {"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": COMPANY, "docstatus": 0,
                              "items": [{"item_code": s4, "qty": 1, "s_warehouse": wh(W)}]},
        "delivery_note_1_egp": {"doctype": "Delivery Note", "company": COMPANY, "customer": CUST, "selling_price_list": "TEST RETAIL", "currency": "EGP",
                                "docstatus": 1, "set_warehouse": wh(W), "items": [{"item_code": s4, "qty": 1, "rate": 1, "warehouse": wh(W)}]},
        "sales_order": {"doctype": "Sales Order", "company": COMPANY, "customer": CUST, "delivery_date": today, "docstatus": 1,
                        "items": [{"item_code": s4, "qty": 1, "rate": 1, "warehouse": wh(W)}]},
        "stock_reconciliation": {"doctype": "Stock Reconciliation", "company": COMPANY, "purpose": "Stock Reconciliation", "docstatus": 1,
                                 "items": [{"item_code": s4, "warehouse": wh(W), "qty": 0, "valuation_rate": 1}]},
        "purchase_receipt": {"doctype": "Purchase Receipt", "company": COMPANY, "supplier": (get_list("Supplier", ["name"]) or [{"name": "x"}])[0]["name"],
                             "docstatus": 1, "set_warehouse": wh(W), "items": [{"item_code": s4, "qty": 5, "rate": 1, "warehouse": wh(W)}]},
        "material_request": {"doctype": "Material Request", "company": COMPANY, "material_request_type": "Material Transfer", "schedule_date": today,
                             "docstatus": 1, "items": [{"item_code": s4, "qty": 5, "warehouse": wh(W), "from_warehouse": wh(W2), "schedule_date": today}]},
    }
    t = {}
    for who, sess in (("cashier", C1), ("manager", M1)):
        for k, d in docs.items():
            st, txt = rest(sess, "POST", d["doctype"], d)
            t[f"{who} {k}"] = denied(st)
            if st < 400:
                info(f"S01 {who} {k} ALLOWED: {txt[:120]}")
    t["stock_moved"] = (onhand(s4, W) - st0[0], onhand(s5, W2) - st0[1])
    roles = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": AC1, "parenttype": "User"}, parent="User"))
    t["cashier_stock_or_selling_roles"] = [r for r in roles if r in ("Stock User", "Stock Manager", "Sales User", "Sales Manager", "Item Manager",
                                                                      "Purchase User", "Manufacturing User")]
    stock_dts = ["Stock Entry", "Delivery Note", "Sales Order", "Stock Reconciliation", "Purchase Receipt", "Material Request", "Bin", "Stock Ledger Entry"]
    t["cashier_role_stock_perms"] = sorted({p["parent"] for p in get_list("Custom DocPerm", ["parent"], {"role": "PARIS Cashier", "parent": ["in", stock_dts]})})
    sl = rest(C1, "method", "frappe.client.get_list", form={"doctype": "Stock Ledger Entry", "fields": json.dumps(["name", "warehouse"]),
                                                           "filters": json.dumps({"warehouse": wh(W2)})})
    t["stock_ledger_other_branch"] = "none" if sl[0] >= 400 or wh(W2) not in sl[1] else "LEAK"
    info(f"S01 {t}")
    R.check("S01_no_stock_movement_outside_the_cashier_flow", t, dict({k: "denied" for k in t if " " in k and k.split(" ")[0] in ("cashier", "manager")},
                                                                      stock_moved=(0, 0), cashier_stock_or_selling_roles=[], cashier_role_stock_perms=[],
                                                                      stock_ledger_other_branch="none"))


@test
def C15_profile_limits_are_owner_only():
    """Review 2 C01 / D-025 Q8: the PARIS limits on a POS Profile (cash move cap, shift cap, discount caps) are changed by
    the owner (System Manager) only; the chief accountant's attempt is refused and changes nothing."""
    before = {k: get_doc("POS Profile", PL1).get(k) for k in ("paris_cash_out_shift_cap", "paris_cash_move_cap", "paris_max_discount_percent",
                                                              "paris_max_discount_percent_manager")}
    t = {}
    for f, v in (("paris_cash_out_shift_cap", 999999), ("paris_cash_move_cap", 999999), ("paris_max_discount_percent", 100),
                 ("paris_max_discount_percent_manager", 100)):
        t[f"chief_accountant_put {f}"] = denied(put_as(ACCM, f"POS Profile/{PL1}", {f: v}))
        t[f"chief_accountant_set_value {f}"] = denied(rest(ACCM, "method", "frappe.client.set_value", form={"doctype": "POS Profile", "name": PL1,
                                                                                                         "fieldname": f, "value": v})[0])
    t["unchanged"] = {k: get_doc("POS Profile", PL1).get(k) for k in before} == before
    st = put_as(OWN, f"POS Profile/{PL1}", {"paris_cash_move_cap": 450, "paris_limit_change_reason": "TEST C15 owner lowers the BR4 L1 cash move cap"})
    t["owner_changes"] = (st, get_doc("POS Profile", PL1).get("paris_cash_move_cap"))
    put_as(OWN, f"POS Profile/{PL1}", {"paris_cash_move_cap": before["paris_cash_move_cap"], "paris_limit_change_reason": "TEST C15 BR4 L1 cash move cap restored"})
    R.check("C15_profile_limits_are_owner_only", t, dict({k: "denied" for k in t if k.startswith("chief")}, unchanged=True, owner_changes=(200, 450.0)))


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
    cancel_spent = out(api("gift_card_cancel_entry", sess=M1, entry=iss["entry"], reason="TEST E05 cancel asked after the card was spent"))
    info(f"E05 {got} cancel-after-spend {cancel_spent}")
    R.check("E05_gift_card_issue_fuzzing_and_cancel_after_spend",
            ({k: got[k] for k in ("nan", "inf", "neg", "str", "mode_gift", "mode_unknown")}, "refused" if got["huge"] != "created" else "created", cancel_spent, card(code),
             sorted(k for k, v in got.items() if str(v).startswith("http5"))),
            ({"nan": "BAD_PAYLOAD", "inf": "BAD_PAYLOAD", "neg": "BAD_PAYLOAD", "str": "BAD_PAYLOAD", "mode_gift": "BAD_PAYLOAD",
              "mode_unknown": "BAD_PAYLOAD"}, "refused", "GIFT_CARD_BALANCE", 30.0, []))


@test
def E06_gift_card_maximum():
    """D-025 #7: a gift card holds at most 5,000 by default (issue and top-up, also under concurrency); only the owner
    changes the maximum (C12)."""
    t = {}
    code, r = issue(GIFT_MAX)
    t["issue_at_max"] = out((bool(code), r)) if code else r
    t["issue_above_max"] = out(api("gift_card_issue", pos_profile=P1, amount=GIFT_MAX + 0.01, mode_of_payment="Cash"))
    t["topup_above_max"] = out(api("gift_card_topup", pos_profile=P1, card_code=code, amount=0.01)) if code else r
    code2, _r2 = issue(GIFT_MAX - 100)
    res = parallel([lambda x=x, pr=pr: api("gift_card_topup", sess=x, pos_profile=pr, card_code=code2, amount=60)
                    for x, pr in ((login(AC1, PW[AC1]), P1), (login(AC3, PW[AC3]), P1T2), (login(AC1, PW[AC1]), P1))])
    t["parallel_topups"] = (sorted(out(x) for x in res), card(code2))
    put_as(OWN, "PARIS Settings/PARIS Settings", {"gift_card_max_balance": 6000, "limit_change_reason": "TEST E06 owner raises the gift card maximum for the holidays"})
    c3, r3 = issue(5500)
    t["owner_raised_max"] = out((bool(c3), r3)) if c3 else r3
    put_as(OWN, "PARIS Settings/PARIS Settings", {"gift_card_max_balance": GIFT_MAX, "limit_change_reason": "TEST E06 gift card maximum back to the default"})
    t["back_to_default"] = out(api("gift_card_issue", pos_profile=P1, amount=5500, mode_of_payment="Cash"))
    t["ledger"] = reconcile_bad()
    info(f"E06 {t}")
    R.check("E06_gift_card_maximum", t, {"issue_at_max": "created", "issue_above_max": "GIFT_CARD_LIMIT", "topup_above_max": "GIFT_CARD_LIMIT",
                                         "parallel_topups": (["GIFT_CARD_LIMIT", "GIFT_CARD_LIMIT", "created"], GIFT_MAX - 40),
                                         "owner_raised_max": "created", "back_to_default": "GIFT_CARD_LIMIT", "ledger": []})


@test
def E07_gift_cards_shared_but_ledger_for_managers_and_accountants():
    """D-026 #4: a gift card is bought and redeemed at any branch; its ledger is read by the branch managers (their
    branches' entries) and the accountants only, never by a cashier; balances move only through the API (E03)."""
    t = {}
    c5, i5 = issue(120, sess=C2, profile=P2)
    c4, i4 = issue(70)
    sku, p = take(min_price=150)
    t["redeem_br5_card_at_br4"] = out(api("submit_invoice", payload=sale([(sku, 1, 0)], [("Cash", p - 50)], gift_card={"card_code": c5, "amount": 50})))
    t["balance_after"] = card(c5)
    e5, e4 = (i5 or {}).get("entry"), (i4 or {}).get("entry")
    t["cashier_lists_ledger"] = len(get_list_as(C1, "PARIS Gift Card Entry", {"gift_card": ["in", [c4, c5]]}))
    t["cashier_reads_entry"] = denied(rest(C1, "GET", f"PARIS Gift Card Entry/{e4}")[0])
    t["manager_reads_own_branch_entry"] = denied(rest(M1, "GET", f"PARIS Gift Card Entry/{e4}")[0])
    t["manager_reads_other_branch_entry"] = denied(rest(M1, "GET", f"PARIS Gift Card Entry/{e5}")[0])
    t["manager_lists"] = sorted({x["name"] for x in get_list_as(M1, "PARIS Gift Card Entry", {"name": ["in", [e4, e5]]})}) == [e4]
    t["accountant_lists"] = len(get_list_as(ACCS, "PARIS Gift Card Entry", {"name": ["in", [e4, e5]]}))
    t["accountant_edits"] = denied(rest(ACCS, "PUT", f"PARIS Gift Card Entry/{e4}", {"amount": 9999})[0])
    info(f"E07 {t}")
    R.check("E07_gift_cards_shared_but_ledger_for_managers_and_accountants", t, {
        "redeem_br5_card_at_br4": "created", "balance_after": 70.0, "cashier_lists_ledger": 0, "cashier_reads_entry": "denied",
        "manager_reads_own_branch_entry": "ALLOWED", "manager_reads_other_branch_entry": "denied", "manager_lists": True,
        "accountant_lists": 2, "accountant_edits": "denied"})
    R.not_tested("E07b_customer_bulk_list_limits", "not implemented: stopped as a material design choice (bootstrap sends the whole "
                 "customer list to every cashier screen for offline work); see the report")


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
    rest(M1, "PUT", f"Customer/{mgr}", {"credit_limits": [{"company": COMPANY, "credit_limit": 700}],
                                        "paris_credit_limit_reason": "TEST G-test regular customer pays monthly by transfer"})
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
    """D-025 #2: a BR4 cashier / manager reads nothing of BR5 through the standard API (lists, single documents,
    get_value / get_count), while BR4's own documents (both terminals) stay readable."""
    okb, b5 = api("submit_invoice", sess=C2, payload=sale([(take(warehouse=W2)[0], 1, 0)], [("Cash", 1000)], profile=P2))
    inv = b5["invoice"] if okb else None
    code5, iss5 = issue(25, sess=C2, profile=P2)
    okm, mv5 = api("cash_move", sess=C2, pos_profile=P2, direction="out", amount=5, reason=REASON_OUT)
    s, p = take(warehouse=W2)
    sy = api("sync_offline", sess=C2, batch=[dict(offline([(s, 1, 0)], [("Cash", p)], profile=P2), offline_created_at=now(-86400))])
    issue5 = sy[1]["results"][0]["issue"] if sy[0] else None
    okt, t2 = api("submit_invoice", sess=C3, payload=sale([(take()[0], 1, 0)], [("Cash", 1000)], profile=P1T2))
    t = {}
    t["si_list_other_branch"] = len(get_list_as(C1, "Sales Invoice", {"pos_profile": P2}))
    t["si_get_other_branch"] = denied(rest(C1, "GET", f"Sales Invoice/{inv}")[0]) if inv else None
    t["si_get_value_other_branch"] = hidden(C1, "frappe.client.get_value", doctype="Sales Invoice", filters=json.dumps({"name": inv}),
                                            fieldname=json.dumps(["name", "grand_total"])) if inv else None
    t["si_count_other_branch"] = hidden(C1, "frappe.client.get_count", doctype="Sales Invoice", filters=json.dumps({"pos_profile": P2}))
    t["si_frappe_client_get_other_branch"] = denied(rest(C1, "method", "frappe.client.get", form={"doctype": "Sales Invoice", "name": inv})[0]) if inv else None
    t["cash_moves_other_branch"] = len(get_list_as(C1, "PARIS Cash Move", {"pos_profile": P2}))
    t["cash_move_get_other_branch"] = denied(rest(C1, "GET", f"PARIS Cash Move/{mv5['cash_move']}")[0]) if okm else mv5
    t["openings_other_branch"] = len(get_list_as(C1, "POS Opening Entry", {"pos_profile": P2}))
    t["opening_get_other_branch"] = denied(rest(C1, "GET", f"POS Opening Entry/{SHIFT[P2]}")[0])
    t["closings_other_branch"] = len(get_list_as(C1, "POS Closing Entry", {"pos_profile": P2}))
    t["sync_issues_other_branch"] = len(get_list_as(C1, "PARIS Sync Issue", {"pos_profile": P2}))
    t["sync_issue_get_other_branch"] = denied(rest(C1, "GET", f"PARIS Sync Issue/{issue5}")[0]) if issue5 else sy[1]
    t["gift_card_get_other_branch"] = denied(rest(C1, "GET", f"PARIS Gift Card/{code5}")[0]) if code5 else iss5
    t["gift_cards_list"] = len(get_list_as(C1, "PARIS Gift Card", {}))
    t["manager_si_get_other_branch"] = denied(rest(M1, "GET", f"Sales Invoice/{inv}")[0]) if inv else None
    t["manager_si_list_other_branch"] = len(get_list_as(M1, "Sales Invoice", {"pos_profile": P2}))
    t["manager_cash_moves_other_branch"] = len(get_list_as(M1, "PARIS Cash Move", {"pos_profile": P2}))
    t["manager_gift_card_get_other_branch"] = denied(rest(M1, "GET", f"PARIS Gift Card/{code5}")[0]) if code5 else iss5
    t["non_pos_invoices_hidden"] = len(get_list_as(C1, "Sales Invoice", {"pos_profile": ["is", "not set"]}))
    f = api("find_invoice_for_return", pos_profile=P1, invoice=inv)
    t["find_for_return_other_branch"] = len(f[1]["invoices"]) if f[0] else f[1]
    t["whatsapp_other_branch"] = out(api("queue_whatsapp_invoice", invoice=inv))
    t["own_branch_other_terminal_visible"] = (denied(rest(C1, "GET", f"Sales Invoice/{t2['invoice']}")[0]),
                                              len(get_list_as(C1, "Sales Invoice", {"name": t2["invoice"]}))) if okt else t2
    t["own_branch_return_from_other_terminal"] = len(api("find_invoice_for_return", pos_profile=P1, invoice=t2["invoice"])[1]["invoices"]) if okt else t2
    t["accountant_reads_all"] = (len(get_list_as(ACCS, "Sales Invoice", {"name": inv})), rest(ACCS, "GET", f"Sales Invoice/{inv}")[0]) if inv else None
    info(f"G04 {t}")
    R.check("G04_branch_isolation_reads", t, {
        "si_list_other_branch": 0, "si_get_other_branch": "denied", "si_get_value_other_branch": "hidden", "si_count_other_branch": "hidden",
        "si_frappe_client_get_other_branch": "denied", "cash_moves_other_branch": 0, "cash_move_get_other_branch": "denied",
        "openings_other_branch": 0, "opening_get_other_branch": "denied", "closings_other_branch": 0, "sync_issues_other_branch": 0,
        "sync_issue_get_other_branch": "denied", "gift_card_get_other_branch": "denied", "gift_cards_list": 0,
        "manager_si_get_other_branch": "denied", "manager_si_list_other_branch": 0, "manager_cash_moves_other_branch": 0,
        "manager_gift_card_get_other_branch": "denied", "non_pos_invoices_hidden": 0, "find_for_return_other_branch": 0,
        "whatsapp_other_branch": "PERMISSION", "own_branch_other_terminal_visible": ("ALLOWED", 1), "own_branch_return_from_other_terminal": 1,
        "accountant_reads_all": (1, 200)})


@test
def G08_no_pos_sale_outside_the_cashier_flow():
    """D-025 #1: every way around the cashier API is refused for a cashier, the branch manager and the chief accountant
    without a written reason; client-side flags cannot fake the server's own path."""
    s, p = take()
    st0 = onhand(s, W)
    base = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "is_pos": 1, "is_created_using_pos": 1, "pos_profile": P1,
            "update_stock": 1, "posting_date": today, "set_warehouse": wh(W), "selling_price_list": "TEST RETAIL", "currency": "EGP", "taxes": [],
            "account_for_change_amount": ACC["Cash"], "ignore_pricing_rule": 1,
            "items": [{"item_code": s, "qty": 1, "price_list_rate": p, "rate": 1, "discount_percentage": 0, "warehouse": wh(W)}],
            "payments": [{"mode_of_payment": "Cash", "amount": 1, "account": ACC["Cash"]}]}
    t = {}
    t["cashier_draft"] = denied(rest(C1, "POST", "Sales Invoice", dict(base, docstatus=0))[0])
    t["cashier_spoofed_flags_and_reason"] = denied(rest(C1, "POST", "Sales Invoice", dict(base, docstatus=1, flags={"paris_pos_api": 1},
                                                                                        paris_exception_reason=REASON_TXT))[0])
    t["cashier_insert_method"] = denied(rest(C1, "method", "frappe.client.insert", form={"doc": json.dumps(dict(base, docstatus=1))})[0])
    t["cashier_pos_invoice_doctype"] = denied(rest(C1, "POST", "POS Invoice", dict(base, doctype="POS Invoice", docstatus=1))[0])
    nonpos = {k: v for k, v in base.items() if k not in ("is_pos", "is_created_using_pos", "pos_profile", "payments", "account_for_change_amount")}
    t["cashier_non_pos_invoice"] = denied(rest(C1, "POST", "Sales Invoice", dict(nonpos, docstatus=1))[0])
    ok, own = api("submit_invoice", payload=sale([(take()[0], 1, 0)], [("Cash", 1000)]))
    t["cashier_edits_own_sale_after_submit"] = denied(rest(C1, "PUT", f"Sales Invoice/{own['invoice']}", {"paris_customer_name": "TEST x", "remarks": "x"})[0]) if ok else own
    t["cashier_cancels_own_sale"] = denied(rest(C1, "method", "frappe.client.cancel", form={"doctype": "Sales Invoice", "name": own["invoice"]})[0]) if ok else own
    t["cashier_exception_action"] = denied(rest(C1, "method", "paris_erp.pos_guard.exception_action", form={"invoice": own["invoice"], "action": "cancel",
                                                                                                         "reason": REASON_TXT})[0]) if ok else own
    t["manager_rest_sale"] = denied(rest(M1, "POST", "Sales Invoice", dict(base, docstatus=1, paris_exception_reason=REASON_TXT))[0])
    t["manager_exception_action"] = denied(rest(M1, "method", "paris_erp.pos_guard.exception_action", form={"invoice": own["invoice"], "action": "cancel",
                                                                                                         "reason": REASON_TXT})[0]) if ok else own
    t["chief_accountant_without_reason"] = denied(rest(ACCM, "POST", "Sales Invoice", dict(base, docstatus=1))[0])
    t["chief_accountant_short_reason"] = denied(rest(ACCM, "POST", "Sales Invoice", dict(base, docstatus=1, paris_exception_reason="ok"))[0])
    t["chief_accountant_plain_cancel"] = denied(rest(ACCM, "method", "frappe.client.cancel", form={"doctype": "Sales Invoice", "name": own["invoice"]})[0]) if ok else own
    t["stock_unchanged"] = onhand(s, W) - st0
    t["sale_still_posted"] = get_doc("Sales Invoice", own["invoice"])["docstatus"] if ok else own
    info(f"G08 {t}")
    R.check("G08_no_pos_sale_outside_the_cashier_flow", t, dict({k: "denied" for k in t if k not in ("stock_unchanged", "sale_still_posted")},
                                                               stock_unchanged=0, sale_still_posted=1))


@test
def G09_logged_exception_for_the_chief_accountant():
    """D-025 #1 exception: the chief accountant (Accounts Manager) may post a review draft or a POS sale outside the screen
    only with a written reason; each use is a PARIS Audit Log row (who, roles, what, branch, why) that nobody can change."""
    t = {}
    draft, sku = review_draft()
    t["plain_submit_without_reason"] = denied(rest(ACCM, "method", "frappe.client.submit", form={"doc": json.dumps(get_doc("Sales Invoice", draft))})[0]) if draft else None
    t["accountant_user_exception"] = denied(rest(ACCS, "method", "paris_erp.pos_guard.exception_action", form={"invoice": draft, "action": "submit",
                                                                                                           "reason": REASON_TXT})[0]) if draft else None
    st, txt = rest(ACCM, "method", "paris_erp.pos_guard.exception_action", form={"invoice": draft, "action": "submit", "reason": REASON_TXT}) if draft else (0, "")
    info(f"G09 exception submit: http {st} {txt[:160]}")
    t["exception_submit"] = (st, get_doc("Sales Invoice", draft)["docstatus"] if draft else None)
    logs = audit_logs(reference_name=draft or "-", event="pos_exception")
    lg = logs[0] if logs else {}
    det = json.loads(lg.get("details") or "{}") if lg else {}
    t["logged"] = (len(logs), lg.get("user"), lg.get("reason"), lg.get("branch"), det.get("action"), det.get("via"))
    s, p = take()
    body = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "is_pos": 1, "is_created_using_pos": 1, "pos_profile": P1,
            "update_stock": 1, "posting_date": today, "set_warehouse": wh(W), "selling_price_list": "TEST RETAIL", "currency": "EGP", "taxes": [],
            "account_for_change_amount": ACC["Cash"], "docstatus": 1, "paris_exception_reason": "TEST manual sale keyed in by head office",
            "items": [{"item_code": s, "qty": 1, "price_list_rate": p, "rate": p, "warehouse": wh(W)}],
            "payments": [{"mode_of_payment": "Cash", "amount": p, "account": ACC["Cash"]}]}
    r2 = ACCM.post(f"{URL}/api/resource/Sales Invoice", json=body, timeout=300)
    st2 = r2.status_code
    name2 = r2.json()["data"]["name"] if st2 < 400 else None
    info(f"G09 REST sale with reason: http {st2} {' '.join(r2.text.split())[:300]}")
    # Observation only (no check): what a chief accountant holding ONLY Accounts Manager meets in ERPNext itself
    pure = "aud.puream@test.example"
    try_setup("pure Accounts Manager", lambda: ensure_user(pure, ["Accounts Manager"], PW[AACM]))
    s3, p3 = take()
    r3 = login(pure, PW[AACM]).post(f"{URL}/api/resource/Sales Invoice", timeout=300, json=dict(body, items=[{"item_code": s3, "qty": 1, "price_list_rate": p3,
                                                                                                         "rate": p3, "warehouse": wh(W)}],
                                                                                          payments=[{"mode_of_payment": "Cash", "amount": p3, "account": ACC["Cash"]}]))
    info(f"G09 observation, Accounts Manager without Accounts User: http {r3.status_code} {' '.join(re.sub(r'<[^>]+>', '', r3.text).split())[:600]}")
    t["rest_sale_with_reason"] = (st2, [(x["event"], x["user"], x["reason"]) for x in audit_logs(reference_name=name2 or "-")])
    lname = lg.get("name") or "-"
    t["chief_accountant_edits_log"] = denied(rest(ACCM, "PUT", f"PARIS Audit Log/{lname}", {"reason": "TEST nothing"})[0])
    t["owner_deletes_log"] = denied(rest(OWN, "method", "frappe.client.delete", form={"doctype": "PARIS Audit Log", "name": lname})[0])
    t["cashier_reads_log"] = denied(rest(C1, "GET", f"PARIS Audit Log/{lname}")[0])
    t["cashier_inserts_log"] = denied(rest(C1, "POST", "PARIS Audit Log", {"event": "pos_exception", "user": AC1})[0])
    t["log_unchanged"] = get_doc("PARIS Audit Log", lname).get("reason") if lg else None
    info(f"G09 {t}")
    R.check("G09_logged_exception_for_the_chief_accountant", t, {
        "plain_submit_without_reason": "denied", "accountant_user_exception": "denied", "exception_submit": (200, 1),
        "logged": (1, AACM, REASON_TXT, wh(W), "submit", "exception_action"),
        "rest_sale_with_reason": (200, [("pos_exception", AACM, "TEST manual sale keyed in by head office")]),
        "chief_accountant_edits_log": "denied", "owner_deletes_log": "denied", "cashier_reads_log": "denied", "cashier_inserts_log": "denied",
        "log_unchanged": REASON_TXT})


@test
def G10_branch_user_permissions_follow_the_profiles():
    """D-025 #2 defence in depth: ERPNext User Permission rows (POS Profile, for the POS opening / closing, cash move and
    sync issue doctypes) list exactly the profiles of the user's branch; chain-wide roles get none."""
    def ups(user):
        rows = get_list("User Permission", ["for_value", "applicable_for"], {"user": user, "allow": "POS Profile"})
        return sorted({r["for_value"] for r in rows}), sorted({r["applicable_for"] for r in rows})
    br4 = sorted(p["name"] for p in get_list("POS Profile", ["name"], {"warehouse": wh(W)}))
    br5 = sorted(p["name"] for p in get_list("POS Profile", ["name"], {"warehouse": wh(W2)}))
    dts = sorted(["PARIS Cash Move", "PARIS Sync Issue", "POS Closing Entry", "POS Opening Entry"])
    R.check("G10_branch_user_permissions_follow_the_profiles",
            {"cashier_br4": ups(AC1), "manager_br4": ups(AM1), "cashier_br5": ups(AC2), "accountant": ups(AACC), "owner": ups(AOWN)},
            {"cashier_br4": (br4, dts), "manager_br4": (br4, dts), "cashier_br5": (br5, dts), "accountant": ([], []), "owner": ([], [])})


@test
def G11_cashier_cannot_learn_the_expected_cash():
    """D-026 #2: every other route to the shift's expected cash is closed to the cashier (as the real cashier, BR4):
    ERPNext's closing helpers, money reports, aggregates, money doctypes and shift prints; his own invoices and receipts
    stay open."""
    end = now(3600)
    sales_filters = json.dumps({"company": COMPANY, "from_date": today, "to_date": today})
    t = {}
    t["get_invoices"] = denied(rest(C1, "method", "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
                                    form={"start": now(-86400), "end": end, "pos_profile": P1, "user": AC1})[0])
    for rn in ("Sales Register", "POS Register", "General Ledger", "Accounts Receivable", "Sales Payment Summary", "Sales Analytics"):
        t[f"report {rn}"] = denied(rest(C1, "method", "frappe.desk.query_report.run", form={"report_name": rn, "filters": sales_filters})[0])
    t["report export"] = denied(rest(C1, "method", "frappe.desk.query_report.export_query",
                                     form={"report_name": "Sales Register", "filters": sales_filters, "file_format_type": "CSV"})[0])
    t["reportview sum"] = denied(rest(C1, "method", "frappe.desk.reportview.get", form={"doctype": "Sales Invoice", "fields": json.dumps(["sum(paid_amount)"])})[0])
    t["reportview group_by"] = denied(rest(C1, "method", "frappe.desk.reportview.get", form={
        "doctype": "Sales Invoice", "fields": json.dumps(["pos_profile", "count(name)"]), "group_by": "pos_profile"})[0])
    t["group_by_count"] = denied(rest(C1, "method", "frappe.desk.reportview.get_group_by_count", form={"doctype": "Sales Invoice", "current_filters": "[]",
                                                                                                    "field": "pos_profile"})[0])
    t["sidebar_stats"] = denied(rest(C1, "method", "frappe.desk.reportview.get_sidebar_stats", form={"doctype": "Sales Invoice", "filters": "[]"})[0])
    t["reportview export"] = denied(rest(C1, "method", "frappe.desk.reportview.export_query", form={"doctype": "Sales Invoice", "file_format_type": "CSV",
                                                                                                 "fields": json.dumps(["name"])})[0])
    t["client get_list sum"] = denied(rest(C1, "method", "frappe.client.get_list", form={"doctype": "Sales Invoice", "fields": json.dumps(["sum(paid_amount) as s"])})[0])
    t["client get_list payments sum"] = denied(rest(C1, "method", "frappe.client.get_list", form={
        "doctype": "Sales Invoice Payment", "parent": "Sales Invoice", "fields": json.dumps(["mode_of_payment", "sum(amount) as s"]), "group_by": "mode_of_payment"})[0])
    t["client get_value sum"] = denied(rest(C1, "method", "frappe.client.get_value", form={"doctype": "Sales Invoice", "fieldname": json.dumps(["sum(grand_total)"]),
                                                                                       "filters": json.dumps({"pos_profile": P1})})[0])
    r = C1.get(f"{URL}/api/resource/Sales Invoice", params={"fields": json.dumps(["sum(paid_amount) as s"])}, timeout=120)
    t["resource list sum"] = denied(r.status_code)
    r = C1.get(f"{URL}/api/resource/Sales Invoice", params={"fields": json.dumps(["pos_profile"]), "group_by": "pos_profile"}, timeout=120)
    t["resource list group_by"] = denied(r.status_code)
    t["mode of payment"] = denied(rest(C1, "GET", "Mode of Payment/Cash")[0])
    t["gl entries"] = denied(rest(C1, "method", "frappe.client.get_list", form={"doctype": "GL Entry", "fields": json.dumps(["name", "debit"])})[0])
    t["payment entries"] = denied(rest(C1, "GET", "Payment Entry")[0])
    t["journal entries"] = denied(rest(C1, "GET", "Journal Entry")[0])
    t["print opening pdf"] = denied(rest(C1, "method", "frappe.utils.print_format.download_pdf", form={"doctype": "POS Opening Entry", "name": SHIFT[P1]})[0])
    t["printview opening"] = denied(C1.get(f"{URL}/printview", params={"doctype": "POS Opening Entry", "name": SHIFT[P1]}, timeout=120).status_code)
    ok, own = api("submit_invoice", payload=sale([(take()[0], 1, 0)], [("Cash", 1000)]))
    inv = own["invoice"] if ok else "x"
    allowed = {"own invoice": rest(C1, "GET", f"Sales Invoice/{inv}")[0],
               "own invoice list": rest(C1, "method", "frappe.client.get_list", form={"doctype": "Sales Invoice", "fields": json.dumps(["name", "grand_total"]),
                                                                                   "filters": json.dumps({"name": inv})})[0],
               # the receipt as printed (PDF rendering is not available on the CI image: http 500 for anyone, red run 46151980248)
               "own receipt print": C1.get(f"{URL}/printview", params={"doctype": "Sales Invoice", "name": inv}, timeout=120).status_code,
               "invoice count": rest(C1, "method", "frappe.client.get_count", form={"doctype": "Sales Invoice"})[0],
               "cashier screen": 200 if api("bootstrap", pos_profile=P1)[0] else 0,
               "accountant Sales Register": rest(ACCS, "method", "frappe.desk.query_report.run", form={"report_name": "Sales Register", "filters": sales_filters})[0],
               "accountant get_invoices": rest(ACCS, "method", "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
                                               form={"start": now(-86400), "end": end, "pos_profile": P1, "user": AC1})[0],
               "manager group_by": supervisor().get(f"{URL}/api/resource/Sales Invoice", params={"fields": json.dumps(["pos_profile"]), "group_by": "pos_profile"},
                                          timeout=120).status_code}
    info(f"G11 blocked {t}")
    info(f"G11 still open {allowed}")
    R.check("G11_cashier_cannot_learn_the_expected_cash", t, {k: "denied" for k in t})
    R.check("G11b_cashier_keeps_his_own_invoices_and_receipts", {k: v < 400 for k, v in allowed.items()}, {k: True for k in allowed})
    R.not_tested("G11c_adding_up_own_receipts_by_hand", "accepted limit (owner decision D-026 #2): a cashier may view his own invoices one by "
                 "one (and list them one row each) and could add them up himself; that is not prevented")


@test
def G12_cashier_never_holds_an_accountant_role():
    """D-026 #5: no route gives a cashier an Accounts role, or makes an accountant a cashier, as the owner (System
    Manager) or as the branch manager: User roles, Has Role insert / set_value, Role Profile assignment and edit,
    the POS Profile's cashier list, the PARIS Cashier role; a User Permission gives no accounting access either."""
    def roles(u):
        return sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": u, "parenttype": "User"}, parent="User"))
    t = {}
    r0, a0 = roles(AC1), roles(AACC)
    plus = [{"role": r} for r in r0 + ["Accounts User"]]
    t["owner_user_roles"] = denied(put_as(owner_now(), f"User/{AC1}", {"roles": plus}))
    t["manager_user_roles"] = denied(put_as(M1, f"User/{AC1}", {"roles": plus}))
    hr = {"doctype": "Has Role", "parent": AC1, "parenttype": "User", "parentfield": "roles", "role": "Accounts Manager"}
    t["owner_insert_has_role"] = denied(rest(owner_now(), "method", "frappe.client.insert", form={"doc": json.dumps(hr)})[0])
    t["manager_insert_has_role"] = denied(rest(M1, "method", "frappe.client.insert", form={"doc": json.dumps(hr)})[0])
    row = get_list("Has Role", ["name"], {"parent": AC1, "parenttype": "User", "role": "PARIS Cashier"}, parent="User")
    rn = row[0]["name"] if row else "-"
    t["owner_set_value_has_role"] = denied(rest(owner_now(), "method", "frappe.client.set_value", form={"doctype": "Has Role", "name": rn, "fieldname": "role",
                                                                                              "value": "Accounts User"})[0])
    t["manager_set_value_has_role"] = denied(rest(M1, "method", "frappe.client.set_value", form={"doctype": "Has Role", "name": rn, "fieldname": "role",
                                                                                               "value": "Accounts User"})[0])
    t["owner_role_profile_with_both"] = denied(rest(owner_now(), "POST", "Role Profile", {"role_profile": "TEST Cashier Accountant",
                                                                                   "roles": [{"role": "PARIS Cashier"}, {"role": "Accounts User"}]})[0])
    rest(owner_now(), "POST", "Role Profile", {"role_profile": "TEST Accountant Profile", "roles": [{"role": "Accounts User"}]})
    t["owner_assigns_accountant_profile"] = denied(put_as(owner_now(), f"User/{AC1}", {"role_profiles": [{"role_profile": "TEST Accountant Profile"}]}))
    ac8 = "aud.cashier8@test.example"
    try_setup("AC8", lambda: ensure_user(ac8, CASHIER_ROLES, PW[AC7]))
    rest(owner_now(), "POST", "Role Profile", {"role_profile": "TEST Cashier Basic", "roles": [{"role": r} for r in CASHIER_ROLES]})
    try_setup("AC8 role profile", lambda: put(f"User/{ac8}", {"role_profiles": [{"role_profile": "TEST Cashier Basic"}]}))
    try_setup("AC8 on PL3", lambda: put(f"POS Profile/{PL3}", {"applicable_for_users": [{"user": AC7, "default": 1}, {"user": ac8, "default": 0}]}))
    t["owner_edits_cashier_profile"] = denied(put_as(owner_now(), "Role Profile/TEST Cashier Basic", {"roles": [{"role": r} for r in CASHIER_ROLES + ["Accounts User"]]}))
    users = [{"user": u["user"], "default": u.get("default", 0)} for u in get_doc("POS Profile", PL3)["applicable_for_users"]]
    t["owner_lists_accountant_as_cashier"] = denied(put_as(owner_now(), f"POS Profile/{PL3}", {"applicable_for_users": users + [{"user": AACC, "default": 0}]}))
    t["manager_lists_accountant_as_cashier"] = denied(put_as(M1, f"POS Profile/{PL3}", {"applicable_for_users": users + [{"user": AACC, "default": 0}]}))
    t["owner_gives_accountant_cashier_role"] = denied(put_as(owner_now(), f"User/{AACC}", {"roles": [{"role": r} for r in a0 + ["PARIS Cashier"]]}))
    up = owner_now().post(f"{URL}/api/resource/User Permission", json={"user": AC1, "allow": "Company", "for_value": COMPANY}, timeout=120)
    t["user_permission_trick"] = (up.status_code < 400, denied(rest(C1, "GET", "GL Entry")[0]), denied(rest(C1, "GET", "Journal Entry")[0]))
    if up.status_code < 400:
        rest(owner_now(), "method", "frappe.client.delete", form={"doctype": "User Permission", "name": up.json()["data"]["name"]})
    t["roles_unchanged"] = (roles(AC1) == r0, roles(AACC) == a0, "Accounts User" not in roles(ac8))
    info(f"G12 {t}")
    R.check("G12_cashier_never_holds_an_accountant_role", t, dict({k: "denied" for k in t if k not in ("user_permission_trick", "roles_unchanged")},
                                                                  user_permission_trick=(True, "denied", "denied"), roles_unchanged=(True, True, True)))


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
        "gift_card_issue": dict(pos_profile=P2, amount=10), "gift_card_topup": dict(pos_profile=P2, card_code="GC-X", amount=10),
        "request_return_approval": dict(pos_profile=P2, original_invoice="x", reason="TEST other branch"),
        "shift_summary": dict(pos_profile=P2)}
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
              "gift_card_issue", "gift_card_topup", "gift_card_cancel_entry", "gift_card_reconcile", "sync_offline", "queue_whatsapp_invoice",
              "request_return_approval", "return_approvals", "decide_return_approval", "shift_summary"):
        st = GUEST.post(f"{URL}/api/method/{API}{m}", data={"pos_profile": P1}, timeout=60).status_code
        guest[m] = st
    for m in ("paris_erp.pos_guard.exception_action", "paris_erp.branch.resync_user_permissions"):
        guest[m] = GUEST.post(f"{URL}/api/method/{m}", data={"invoice": "x", "action": "submit", "reason": REASON_TXT}, timeout=60).status_code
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


# =============================================================== H. Owner's daily exceptions report (D-027 B)
AOWNER = "aud.parisowner@test.example"        # holds PARIS Owner only (no System Manager)
AACM2 = "aud.chiefaccountant2@test.example"   # a second chief accountant (Accounts Manager + Accounts User)
EXC = "paris_erp.exceptions_report."
H = {}
KINDS = ("pos_exception", "limit_change", "exceptional_discount", "refund_mode_override", "return_approval", "return_approval_used",
         "cross_branch_approval", "authority_change", "cash_limit_approval")
ROW_KEYS = {"log", "timestamp", "employee", "branch", "transaction", "action", "before", "after", "reason"}


def code_of(sess, verb, path, body=None, form=None):
    """'ok' when accepted, else the PARIS [CODE] of the refusal (or http<status>)."""
    if verb == "method":
        r = sess.post(f"{URL}/api/method/{path}", data=form or {}, timeout=300)
    else:
        r = sess.request(verb, f"{URL}/api/resource/{path}", json=body, timeout=300)
    if r.status_code < 400:
        return "ok"
    m = re.search(r"\[([A-Z_]{3,})\]", r.text)
    return m.group(1) if m else f"http{r.status_code}"


def owner_session():
    if "owner" not in H:
        pw = "Test-" + secrets.token_hex(8)
        try_setup("PARIS Owner user", lambda: ensure_user(AOWNER, ["PARIS Owner"], pw))
        H["owner"] = login(AOWNER, pw)
    return H["owner"]


def online_sale(sess=None, profile=P1, warehouse=W, disc=0, reason=None, sku=None):
    """(invoice, sku) when accepted, else (None, refusal code). reason: the discount_reason of D-029 #1."""
    sku, p = (sku, PRICE[sku]) if sku else take(warehouse=warehouse)
    paid = round(p * (1 - disc / 100), 2)
    extra = {"discount_reason": reason} if reason is not None else {}
    ok, r = api("submit_invoice", sess=sess, payload=sale([(sku, 1, disc)], [("Cash", paid)], profile=profile, **extra))
    return (r["invoice"], sku) if ok else (None, r)


def inv_count_item(sku):
    return len(get_list("Sales Invoice Item", ["name"], {"item_code": sku, "docstatus": 1}, parent="Sales Invoice"))


def cancel_as(sess, invoice, reason):
    return code_of(sess, "method", "paris_erp.pos_guard.exception_action", form={"invoice": invoice, "action": "cancel", "reason": reason})


@test
def H01_reasons_are_judged_by_the_server():
    """D-027 B: an exception reason is refused when it is a repeated character or a short pattern, a placeholder, one
    word, or the very same reason the same person already gave today for another document; a real reason passes. The
    same applies to return approval requests, limit changes (which also need a NEW reason each time) and branch
    authorities."""
    t = {}
    s1, _ = online_sale()
    for label, txt in (("repeated_char", "aaaaaaaaaa"), ("dots", ".........."), ("pattern", "abcabcabcabc"), ("placeholder", "test test test"),
                       ("one_word", "cancellation"), ("too_short", "wrong")):
        t[f"exception {label}"] = cancel_as(ACCM, s1, txt)
    good = "TEST H01 customer paid twice at the till, sale cancelled"
    t["exception good reason"] = cancel_as(ACCM, s1, good)
    s2, _ = online_sale()
    t["same reason, same person, other sale"] = cancel_as(ACCM, s2, good)
    try_setup("second chief accountant", lambda: ensure_user(AACM2, ["Accounts Manager", "Accounts User"], PW[AACM]))
    t["same words, other person"] = cancel_as(login(AACM2, PW[AACM]), s2, good)
    # return approval request (cashier)
    o1, _ = online_sale(sess=C2, profile=P2, warehouse=W2)
    o2, _ = online_sale(sess=C2, profile=P2, warehouse=W2)
    t["return request placeholder"] = out(api("request_return_approval", pos_profile=P1, original_invoice=o1, reason="xxxxxxxxxx"))
    t["return request one word"] = out(api("request_return_approval", pos_profile=P1, original_invoice=o1, reason="exchange"))
    rr = "TEST H01 customer bought it in BR5, wrong size"
    t["return request good"] = out(api("request_return_approval", pos_profile=P1, original_invoice=o1, reason=rr))
    t["return request repeated"] = out(api("request_return_approval", pos_profile=P1, original_invoice=o2, reason=rr))
    H["return_request"] = (o1, rr)
    # limit change on a configured profile (owner)
    cap0 = get_doc("POS Profile", PL3).get("paris_cash_move_cap")
    t["limit without reason"] = code_of(OWN, "PUT", f"POS Profile/{PL3}", {"paris_cash_move_cap": 610})
    t["limit placeholder reason"] = code_of(OWN, "PUT", f"POS Profile/{PL3}", {"paris_cash_move_cap": 610, "paris_limit_change_reason": "aaaaaaaaaa"})
    lr = "TEST H01 BR4 terminal 3 pays the supplier in cash this week"
    t["limit good reason"] = code_of(OWN, "PUT", f"POS Profile/{PL3}", {"paris_cash_move_cap": 610, "paris_limit_change_reason": lr})
    t["limit value"] = get_doc("POS Profile", PL3).get("paris_cash_move_cap")
    t["limit again with the old reason"] = code_of(OWN, "PUT", f"POS Profile/{PL3}", {"paris_cash_move_cap": 620})
    t["limit restored"] = code_of(OWN, "PUT", f"POS Profile/{PL3}", {"paris_cash_move_cap": cap0,
                                                                   "paris_limit_change_reason": "TEST H01 supplier week over, cap back to normal"})
    H["limit"] = (PL3, cap0, lr)
    t["settings without reason"] = code_of(OWN, "PUT", "PARIS Settings/PARIS Settings", {"gift_card_max_balance": GIFT_MAX + 1})
    t["settings unchanged"] = settings().get("gift_card_max_balance")
    # branch authority
    t["authority placeholder reason"] = code_of(OWN, "POST", "PARIS Branch Authority", {"user": AM1, "warehouse": wh(W2), "reason": "aaaaaaaaaa"})
    info(f"H01 {t}")
    R.check("H01_reasons_are_judged_by_the_server", t, {
        "exception repeated_char": "REASON_QUALITY", "exception dots": "REASON_QUALITY", "exception pattern": "REASON_QUALITY",
        "exception placeholder": "REASON_QUALITY", "exception one_word": "REASON_QUALITY", "exception too_short": "EXCEPTION_REASON_REQUIRED",
        "exception good reason": "ok", "same reason, same person, other sale": "REASON_REPEATED", "same words, other person": "ok",
        "return request placeholder": "REASON_QUALITY", "return request one word": "REASON_QUALITY", "return request good": "pending_approval",
        "return request repeated": "REASON_REPEATED",
        "limit without reason": "LIMIT_REASON_REQUIRED", "limit placeholder reason": "REASON_QUALITY", "limit good reason": "ok", "limit value": 610.0,
        "limit again with the old reason": "LIMIT_REASON_REQUIRED", "limit restored": "ok",
        "settings without reason": "LIMIT_REASON_REQUIRED", "settings unchanged": GIFT_MAX,
        "authority placeholder reason": "REASON_QUALITY"})


@test
def H02_every_exception_kind_is_in_the_owners_report():
    """D-027 B: the owner's report for the day lists every kind of out-of-policy action of this run (POS exceptions incl.
    a closing cancel, limit changes, an exceptional discount, a refund mode override, return approvals and their use,
    cross-branch actions, authority grants, cash limit approvals), each row with employee, branch, transaction, action,
    value before and after, reason and timestamp."""
    disc = MAX_DISC + 5
    inv, sku = online_sale(sess=M1, profile=PM, disc=disc, reason="TEST H02 regular customer, a button is missing on the shirt")
    r = OWN.post(f"{URL}/api/method/{EXC}daily_exceptions", data={"day": today}, timeout=300)
    rows = r.json().get("message", {}).get("rows", []) if r.status_code < 400 else []
    t = {"http": r.status_code}
    kinds = {x.get("event") for x in rows}
    t["kinds missing"] = sorted(k for k in KINDS if k not in kinds)
    t["rows missing a column"] = [x.get("log") for x in rows if not ROW_KEYS <= set(x)][:5]
    t["rows without before/after"] = [(x.get("event"), x.get("log")) for x in rows if x.get("before") is None or x.get("after") is None][:5]
    t["rows without timestamp or employee"] = [x.get("log") for x in rows if not x.get("timestamp") or not x.get("employee")][:5]
    t["no duplicate rows"] = len({x.get("log") for x in rows}) == len(rows)
    t["every log of today is a row"] = sorted(x["name"] for x in get_list("PARIS Audit Log", ["name"], {"logged_at": [">=", f"{today} 00:00:00"]})) == sorted(
        x.get("log") for x in rows)
    dsc = [x for x in rows if x.get("event") == "exceptional_discount" and x.get("reference_name") == inv]
    t["exceptional discount"] = [(x["employee"], x["branch"], (x["after"] or {}).get("discounts"), (x["before"] or {}).get("cashier_cap_percent")) for x in dsc]
    pl, cap0, lr = H.get("limit", (PL3, None, None))
    lim = [x for x in rows if x.get("event") == "limit_change" and x.get("reference_name") == pl and x.get("reason") == lr]
    t["limit change"] = [(x["employee"], (x["before"] or {}).get("paris_cash_move_cap"), (x["after"] or {}).get("paris_cash_move_cap")) for x in lim]
    st = [x for x in rows if x.get("event") == "limit_change" and x.get("reference_doctype") == "PARIS Settings"
          and (x.get("after") or {}).get("cash_out_shift_limit") == 1600]
    t["settings change"] = [(x["employee"], (x["before"] or {}).get("cash_out_shift_limit"), bool(x.get("reason"))) for x in st]
    t["closing cancel"] = any(x.get("event") == "pos_exception" and x.get("reference_doctype") == "POS Closing Entry" and "cancel" in (x.get("action") or "")
                              and (x.get("after") or {}).get("state") == "cancelled" for x in rows)
    exc = [x for x in rows if x.get("event") == "pos_exception" and x.get("reason") == "TEST H01 customer paid twice at the till, sale cancelled"]
    t["pos exception"] = [(x["employee"], x["branch"], (x["before"] or {}).get("state"), (x["after"] or {}).get("state")) for x in exc]
    info(f"H02 {t}")
    R.check("H02_every_exception_kind_is_in_the_owners_report", t, {
        "http": 200, "kinds missing": [], "rows missing a column": [], "rows without before/after": [], "rows without timestamp or employee": [],
        "no duplicate rows": True, "every log of today is a row": True,
        "exceptional discount": [(AM1, wh(W), {sku: disc}, MAX_DISC)] if inv else "sale refused",
        "limit change": [(AOWN, float(CAP), 610.0)], "settings change": [(AOWN, SHIFT_LIMIT_DEFAULT, True)], "closing cancel": True,
        "pos exception": [(AACM, wh(W), "submitted", "cancelled"), (AACM2, wh(W), "submitted", "cancelled")]})


@test
def H05_discount_above_the_cashier_cap_needs_a_reason():
    """D-029 #1: any discount above the cashier's cap (a manager's included) needs a clear reason, judged by the server
    like every exception reason; the sale is logged with employee, discount (percent, amount, caps at the time),
    time, the approving user and the reason, and appears in the daily digest; the log row cannot be changed or deleted.
    A cashier never goes above his cap, even with a reason. A discount within the cashier cap needs no reason."""
    disc = MAX_DISC + 5
    t = {}
    sku, p = take()
    t["manager without reason"] = online_sale(sess=M1, profile=PM, disc=disc, sku=sku)[1]
    t["manager blank reason"] = online_sale(sess=M1, profile=PM, disc=disc, sku=sku, reason="   ")[1]
    t["manager placeholder aaaaaaaaaa"] = online_sale(sess=M1, profile=PM, disc=disc, sku=sku, reason="aaaaaaaaaa")[1]
    t["manager placeholder test test"] = online_sale(sess=M1, profile=PM, disc=disc, sku=sku, reason="test test test")[1]
    t["nothing posted while refused"] = inv_count_item(sku)
    good = "TEST H05 loyal customer, last piece with a small stain"
    inv, _ = online_sale(sess=M1, profile=PM, disc=disc, sku=sku, reason=good)
    t["manager good reason"] = "created" if inv else _
    t["same reason again, other sale"] = online_sale(sess=M1, profile=PM, disc=disc, reason=good)[1]
    t["manager within the cashier cap, no reason"] = "created" if online_sale(sess=M1, profile=PM, disc=MAX_DISC)[0] else "refused"
    t["cashier above his cap with a reason"] = online_sale(sess=C1, profile=P1, disc=disc, reason="TEST H05 cashier tries a bigger discount")[1]
    s2, p2 = take()
    t["cashier invoice discount above his cap with a reason"] = out(api("submit_invoice", payload=sale(
        [(s2, 1, 0)], [("Cash", p2)], discount_percentage=disc, discount_reason="TEST H05 cashier tries an invoice discount")))
    s3, p3 = take(warehouse=W)
    off = api("sync_offline", sess=M1, batch=[offline([(s3, 1, disc)], [("Cash", round(p3 * (1 - disc / 100), 2))], profile=PM)])
    res0 = (off[1] or {}).get("results", [{}])[0] if off[0] else {}
    t["offline without reason"] = (res0.get("status"), res0.get("code")) if off[0] else off[1]
    rows = audit_logs(reference_name=inv or "-", event="exceptional_discount")
    lg = rows[0] if rows else {}
    det = json.loads(lg.get("details") or "{}") if lg else {}
    after, before = det.get("after") or {}, det.get("before") or {}
    t["log"] = (len(rows), lg.get("user"), lg.get("branch"), lg.get("reason"), det.get("approved_by"), det.get("approver_role"))
    t["discount recorded"] = (after.get("discounts"), after.get("discount_amount"), after.get("effective_percent"),
                              before.get("cashier_cap_percent"), before.get("manager_cap_percent"))
    rep_ = OWN.post(f"{URL}/api/method/{EXC}run_daily_digest", data={"day": today}, timeout=300)
    logs = (rep_.json().get("message") or {}).get("logs", []) if rep_.status_code < 400 else []
    dg = get_doc("PARIS Exceptions Digest", f"EXC-{today}") if rep_.status_code < 400 else {}
    drow = next((x for x in json.loads(dg.get("rows") or "[]") if x.get("log") == lg.get("name")), {}) if lg else {}
    t["in the daily digest with every field"] = (lg.get("name") in logs, sorted(k for k in ROW_KEYS if drow.get(k) in (None, "", {})),
                                                 drow.get("employee"), drow.get("reason"))
    name = lg.get("name") or "-"
    for who, sess in (("owner", OWN), ("chief accountant", ACCM)):
        t[f"{who} edits the row"] = denied(rest(sess, "PUT", f"PARIS Audit Log/{name}", {"reason": "TEST rewritten afterwards"})[0])
        t[f"{who} set_value"] = denied(rest(sess, "method", "frappe.client.set_value", form={"doctype": "PARIS Audit Log", "name": name,
                                                                                             "fieldname": "details", "value": "{}"})[0])
        t[f"{who} deletes the row"] = denied(rest(sess, "method", "frappe.client.delete", form={"doctype": "PARIS Audit Log", "name": name})[0])
    t["row unchanged"] = (get_doc("PARIS Audit Log", name).get("reason"), json.loads(get_doc("PARIS Audit Log", name).get("details") or "{}") == det) if lg else None
    info(f"H05 {t}")
    amount = round(p * disc / 100, 2)
    R.check("H05_discount_above_the_cashier_cap_needs_a_reason", t, {
        "manager without reason": "DISCOUNT_REASON_REQUIRED", "manager blank reason": "DISCOUNT_REASON_REQUIRED",
        "manager placeholder aaaaaaaaaa": "REASON_QUALITY", "manager placeholder test test": "REASON_QUALITY", "nothing posted while refused": 0,
        "manager good reason": "created", "same reason again, other sale": "REASON_REPEATED", "manager within the cashier cap, no reason": "created",
        "cashier above his cap with a reason": "DISCOUNT_OVER_LIMIT", "cashier invoice discount above his cap with a reason": "DISCOUNT_OVER_LIMIT",
        "offline without reason": ("review", "DISCOUNT_REASON_REQUIRED"),
        "log": (1, AM1, wh(W), good, AM1, APPROVER_ROLE),
        "discount recorded": ({sku: disc}, amount, float(disc), MAX_DISC, MAX_DISC_MANAGER),
        "in the daily digest with every field": (True, [], AM1, good),
        "owner edits the row": "denied", "owner set_value": "denied", "owner deletes the row": "denied",
        "chief accountant edits the row": "denied", "chief accountant set_value": "denied", "chief accountant deletes the row": "denied",
        "row unchanged": (good, True)})


@test
def H06_chief_accountant_reads_the_log_read_only_and_each_read_is_recorded():
    """D-029 #3: the chief accountant (Accounts Manager) reads the detailed PARIS Audit Log (list and form); every read
    by him leaves a PARIS Audit Log Access record; he (and everyone else) cannot create, change or delete a log row; a
    cashier or a branch manager cannot read it; nobody but the owner reads the access records, and nobody changes them."""
    def accesses():
        return get_list("PARIS Audit Log Access", ["name", "user", "access_type", "reference_name"], {"user": AACM})
    name = (get_list("PARIS Audit Log", ["name"], {"event": "pos_exception"}) or [{}])[0].get("name") or "-"
    n0 = len(accesses())
    t = {}
    r = ACCM.get(f"{URL}/api/resource/PARIS Audit Log", params={"fields": '["name","event","user","reason"]', "limit_page_length": 5}, timeout=120)
    t["he lists"] = (r.status_code, len(r.json().get("data", [])) > 0 if r.status_code < 400 else r.text[:80])
    t["he opens one"] = rest(ACCM, "GET", f"PARIS Audit Log/{name}")[0]
    t["he lists by frappe.client"] = "read" if hidden(ACCM, "frappe.client.get_list", doctype="PARIS Audit Log", fields='["name"]') != "hidden" else "hidden"
    new = accesses()
    kinds = {x["access_type"] for x in new}
    t["his reads are recorded"] = (len(new) - n0 >= 3, "list" in kinds, any(x["access_type"] == "read" and x["reference_name"] == name for x in new))
    t["he creates a row"] = denied(rest(ACCM, "POST", "PARIS Audit Log", {"event": "pos_exception", "user": AACM, "reason": "TEST forged by him"})[0])
    t["he edits a row"] = denied(rest(ACCM, "PUT", f"PARIS Audit Log/{name}", {"reason": "TEST rewritten by him"})[0])
    t["he set_value"] = denied(rest(ACCM, "method", "frappe.client.set_value", form={"doctype": "PARIS Audit Log", "name": name,
                                                                                    "fieldname": "reason", "value": "TEST rewritten by him"})[0])
    t["he deletes a row"] = denied(rest(ACCM, "method", "frappe.client.delete", form={"doctype": "PARIS Audit Log", "name": name})[0])
    t["owner creates / edits / deletes"] = (denied(rest(OWN, "POST", "PARIS Audit Log", {"event": "pos_exception", "user": AOWN})[0]),
                                            denied(rest(OWN, "PUT", f"PARIS Audit Log/{name}", {"reason": "TEST rewritten by the owner"})[0]),
                                            denied(rest(OWN, "method", "frappe.client.delete", form={"doctype": "PARIS Audit Log", "name": name})[0]))
    for who, sess in (("cashier", C1), ("branch manager", M1), ("accountant", ACCS)):
        t[f"{who} lists"] = hidden(sess, "frappe.client.get_list", doctype="PARIS Audit Log", fields='["name"]')
        t[f"{who} opens one"] = denied(rest(sess, "GET", f"PARIS Audit Log/{name}")[0])
    acc = (accesses() or [{}])[0].get("name") or "-"
    t["he reads the access records"] = hidden(ACCM, "frappe.client.get_list", doctype="PARIS Audit Log Access", fields='["name"]')
    t["owner reads the access records"] = rest(OWN, "GET", f"PARIS Audit Log Access/{acc}")[0]
    t["owner edits / deletes an access record"] = (denied(rest(OWN, "PUT", f"PARIS Audit Log Access/{acc}", {"access_type": "nothing"})[0]),
                                                   denied(rest(OWN, "method", "frappe.client.delete", form={"doctype": "PARIS Audit Log Access", "name": acc})[0]))
    info(f"H06 {t}")
    R.check("H06_chief_accountant_reads_the_log_read_only_and_each_read_is_recorded", t, {
        "he lists": (200, True), "he opens one": 200, "he lists by frappe.client": "read", "his reads are recorded": (True, True, True),
        "he creates a row": "denied", "he edits a row": "denied", "he set_value": "denied", "he deletes a row": "denied",
        "owner creates / edits / deletes": ("denied", "denied", "denied"),
        "cashier lists": "hidden", "cashier opens one": "denied", "branch manager lists": "hidden", "branch manager opens one": "denied",
        "accountant lists": "hidden", "accountant opens one": "denied",
        "he reads the access records": "hidden", "owner reads the access records": 200, "owner edits / deletes an access record": ("denied", "denied")})


@test
def H03_the_report_is_for_the_owner_only():
    """D-027 B: only the owner (System Manager or PARIS Owner) reads the daily report and the digests; a cashier, a branch
    manager, an accountant and the chief accountant cannot; nobody writes or deletes a digest by hand."""
    own2 = owner_session()
    t = {}
    for who, sess in (("cashier", C1), ("branch manager", M1), ("accountant", ACCS), ("chief accountant", ACCM), ("guest", GUEST)):
        t[f"{who} report"] = denied(rest(sess, "method", f"{EXC}daily_exceptions", form={"day": today})[0])
        t[f"{who} digest list"] = hidden(sess, "frappe.client.get_list", doctype="PARIS Exceptions Digest", fields='["name"]')
        t[f"{who} builds digest"] = denied(rest(sess, "method", f"{EXC}run_daily_digest", form={"day": today})[0])
    t["System Manager report"] = rest(OWN, "method", f"{EXC}daily_exceptions", form={"day": today})[0]
    t["PARIS Owner report"] = rest(own2, "method", f"{EXC}daily_exceptions", form={"day": today})[0]
    t["PARIS Owner builds digest"] = rest(own2, "method", f"{EXC}run_daily_digest", form={"day": today})[0]
    name = f"EXC-{today}"
    t["PARIS Owner reads digest"] = rest(own2, "GET", f"PARIS Exceptions Digest/{name}")[0]
    t["owner writes digest"] = denied(rest(OWN, "PUT", f"PARIS Exceptions Digest/{name}", {"row_count": 0})[0])
    t["owner creates digest"] = denied(rest(OWN, "POST", "PARIS Exceptions Digest", {"day": "2001-01-01", "row_count": 0})[0])
    t["owner deletes digest"] = denied(rest(OWN, "method", "frappe.client.delete", form={"doctype": "PARIS Exceptions Digest", "name": name})[0])
    info(f"H03 {t}")
    exp = {k: ("hidden" if k.endswith("digest list") else "denied") for k in t if not k.startswith(("System", "PARIS", "owner"))}
    exp.update({"System Manager report": 200, "PARIS Owner report": 200, "PARIS Owner builds digest": 200, "PARIS Owner reads digest": 200,
                "owner writes digest": "denied", "owner creates digest": "denied", "owner deletes digest": "denied"})
    R.check("H03_the_report_is_for_the_owner_only", t, exp)


@test
def H04_daily_digest_covers_exactly_one_day_once():
    """D-027 B: the scheduled digest (same code as run_daily_digest) holds exactly the log rows of its day, once each; a
    second run rewrites the same digest (no second digest, no duplicate row); the day before holds none of today's rows;
    a future day is refused."""
    def run(day):
        r = OWN.post(f"{URL}/api/method/{EXC}run_daily_digest", data={"day": day}, timeout=300)
        return r.json().get("message") if r.status_code < 400 else {"error": r.status_code}
    yday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    a, b = run(today), run(today)
    y = run(yday)
    rep = OWN.post(f"{URL}/api/method/{EXC}daily_exceptions", data={"day": today}, timeout=300)
    rows = rep.json().get("message", {}).get("rows", []) if rep.status_code < 400 else []
    logs_today = sorted(x["name"] for x in get_list("PARIS Audit Log", ["name"], {"logged_at": [">=", f"{today} 00:00:00"]}))
    t = {"same digest": (a.get("digest"), b.get("digest")), "no duplicate": len(set(b.get("logs") or [])) == len(b.get("logs") or []),
         "exactly today's logs": sorted(b.get("logs") or []) == logs_today, "row_count": b.get("row_count") == len(logs_today) == len(rows),
         "one digest for today": len(get_list("PARIS Exceptions Digest", ["name"], {"day": today})),
         "yesterday has none of today's": not (set(y.get("logs") or []) & set(logs_today)), "yesterday digest": y.get("digest"),
         "future refused": "error" in run(tomorrow)}
    info(f"H04 {t} ({len(logs_today)} rows today)")
    R.check("H04_daily_digest_covers_exactly_one_day_once", t, {
        "same digest": (f"EXC-{today}", f"EXC-{today}"), "no duplicate": True, "exactly today's logs": True, "row_count": True,
        "one digest for today": 1, "yesterday has none of today's": True, "yesterday digest": f"EXC-{yday}", "future refused": True})


# =============================================================== I. Review 3 fixes (F1-F6)
GI_M = "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices"


def route(sess, verb, path, form=None):
    """Any route: 'ok' when accepted, else the PARIS [CODE] (or http<status>)."""
    if verb == "GET":
        r = sess.get(URL + path, params=form or {}, timeout=300)
    else:
        r = sess.request(verb, URL + path, data=form or {}, timeout=300)
    if r.status_code < 400:
        return "ok"
    m = re.search(r"\[([A-Z_]{3,})\]", r.text)
    return m.group(1) if m else f"http{r.status_code}"


def code_r(r):
    """'ok' for an accepted requests.Response, else its PARIS [CODE] (or http<status>)."""
    if r.status_code < 400:
        return "ok"
    m = re.search(r"\[([A-Z_]{3,})\]", r.text)
    return m.group(1) if m else f"http{r.status_code}"


def method_routes(m):
    """The same whitelisted method through every API version (review 3 F1)."""
    out_ = {"/api/method": f"/api/method/{m}", "/api/v1/method": f"/api/v1/method/{m}", "/api/v2/method": f"/api/v2/method/{m}"}
    mod, fn = m.rsplit(".", 1)
    if ".doctype." in mod:
        dt = mod.split(".doctype.")[1].split(".")[0]
        out_["/api/v2/method/<doctype>/<method>"] = "/api/v2/method/" + " ".join(w.capitalize() if w not in ("pos",) else "POS" for w in dt.split("_")) + "/" + fn
    return out_


@test
def I01_every_api_route_is_guarded():
    """Review 3 F1: the blind count, the closing helpers, the report allow-list and the aggregate / no-read rules hold on
    /api/method, /api/v1/method, /api/v2/method, /api/v2/method/<doctype>/<method> and on the /api/resource,
    /api/v1/resource and /api/v2/document routes; the owner still uses them."""
    t = {}
    form = {"start": f"{today} 00:00:00", "end": now(3600), "pos_profile": P1, "user": AC1}
    for label, path in method_routes(GI_M).items():
        t[f"cashier closing helper {label}"] = route(C1, "POST", path, form)
    t["accountant closing helper /api/v2/method not refused by PARIS"] = route(ACCM, "POST", f"/api/v2/method/{GI_M}", form) != "BLIND_COUNT"
    rep_ = {"report_name": "Stock Ledger", "filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today})}
    for label, path in method_routes("frappe.desk.query_report.run").items():
        t[f"cashier report {label}"] = route(C1, "POST", path, rep_)
        t[f"manager report {label}"] = route(M1, "POST", path, rep_)
    t["accountant report /api/v2/method not refused by PARIS"] = route(ACCS, "POST", "/api/v2/method/frappe.desk.query_report.run", {
        "report_name": "General Ledger", "filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today,
                                                                 "group_by": "Group by Voucher (Consolidated)"})}) != "BLIND_COUNT"
    t["manager report export /api/v2/method"] = route(M1, "POST", "/api/v2/method/frappe.desk.query_report.export_query",
                                                      dict(rep_, file_format_type="CSV"))
    gb = {"doctype": "Sales Invoice", "current_filters": "[]", "field": "pos_profile"}
    for label, path in method_routes("frappe.desk.listview.get_group_by_count").items():
        t[f"cashier group-by count {label}"] = route(C1, "POST", path, gb)
    agg = {"fields": json.dumps(["sum(paid_amount) as paid"]), "filters": json.dumps([["pos_profile", "=", P1]])}
    for label, path in (("/api/resource", "/api/resource/Sales Invoice"), ("/api/v1/resource", "/api/v1/resource/Sales Invoice"),
                        ("/api/v2/document", "/api/v2/document/Sales Invoice")):
        t[f"cashier aggregate {label}"] = route(C1, "GET", path, agg)
    for label, path in (("/api/v1/resource", "/api/v1/resource/GL Entry"), ("/api/v2/document", "/api/v2/document/GL Entry")):
        t[f"cashier GL Entry {label}"] = route(C1, "GET", path, {"fields": '["name","debit"]'})
    info(f"I01 {t}")
    exp = {k: (True if k.startswith("accountant") else "BLIND_COUNT") for k in t}
    R.check("I01_every_api_route_is_guarded", t, exp)


@test
def I02_cashier_role_combines_only_with_the_allow_list():
    """Review 3 F2: a PARIS Cashier holds no other role than PARIS Branch Manager, whichever way the role arrives: a new
    User, a role added to the User (REST v1 / v2), a Has Role row inserted / set_value'd / PUT on its own, a Role
    Profile; the owner (System Manager) cannot do it either."""
    tag = secrets.token_hex(3)
    t = {}

    def new_user(roles):
        u = f"aud.combo.{tag}.{secrets.token_hex(2)}@test.example"
        return u, code_r(owner_now().post(f"{URL}/api/resource/User", json={"doctype": "User", "email": u, "first_name": "TEST", "send_welcome_email": 0,
                                                                    "roles": [{"role": r} for r in roles]}, timeout=120))
    for extra in ("Auditor", "PARIS Owner", "Stock Manager", "Sales Manager", "Accounts User", "System Manager", "Sales User"):
        t[f"new cashier + {extra}"] = new_user(["PARIS Cashier", extra])[1]
    _, t["new cashier + PARIS Branch Manager"] = new_user(["PARIS Cashier", "PARIS Branch Manager"])
    _, t["new cashier alone"] = new_user(["PARIS Cashier"])
    u, st = new_user(["PARIS Cashier", "PARIS Branch Manager"])     # the attempts below change its second row
    t["PUT User adds Auditor"] = code_r(owner_now().put(f"{URL}/api/resource/User/{u}", json={"roles": [{"role": "PARIS Cashier"}, {"role": "Auditor"}]},
                                                timeout=120))
    owner_now().patch(f"{URL}/api/v2/document/User/{u}/", timeout=120, json={"roles": [{"role": "PARIS Cashier"}, {"role": "PARIS Owner"}]})
    roles_now = {x["role"] for x in get_list("Has Role", ["role"], {"parent": u, "parenttype": "User"}, parent="User")}
    t["v2 PATCH User never combines PARIS Owner"] = not {"PARIS Cashier", "PARIS Owner"} <= roles_now
    t["Has Role insert"] = route(owner_now(), "POST", "/api/method/frappe.client.insert", {"doc": json.dumps(
        {"doctype": "Has Role", "parent": u, "parenttype": "User", "parentfield": "roles", "role": "Auditor"})})
    row = (get_list("Has Role", ["name"], {"parent": u, "parenttype": "User", "role": "PARIS Branch Manager"}, parent="User") or [{}])[0].get("name")
    t["Has Role set_value"] = route(owner_now(), "POST", "/api/method/frappe.client.set_value",
                                    {"doctype": "Has Role", "name": row or "-", "fieldname": "role", "value": "PARIS Owner"})
    t["Has Role PUT"] = (lambda r: "ok" if r.status_code < 400 else "refused")(owner_now().put(f"{URL}/api/resource/Has Role/{row}", json={"role": "Auditor"}, timeout=120))
    rp = f"TEST Combo {tag}"
    t["Role Profile cashier + Auditor"] = code_r(owner_now().post(f"{URL}/api/resource/Role Profile", timeout=120,
                                                          json={"role_profile": rp, "roles": [{"role": "PARIS Cashier"}, {"role": "Auditor"}]}))
    t["cashier roles after the attempts"] = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": u, "parenttype": "User"}, parent="User"))
    rp2 = f"TEST Auditor {tag}"
    owner_now().post(f"{URL}/api/resource/Role Profile", json={"role_profile": rp2, "roles": [{"role": "Auditor"}]}, timeout=120)
    owner_now().put(f"{URL}/api/resource/User/{u}", json={"role_profile_name": rp2}, timeout=120)
    roles = {x["role"] for x in get_list("Has Role", ["role"], {"parent": u, "parenttype": "User"}, parent="User")}
    t["Role Profile Auditor on the cashier never combines"] = not {"PARIS Cashier", "Auditor"} <= roles
    info(f"I02 {t}")
    exp = {k: "CASHIER_ROLES" for k in t if k.startswith("new cashier + ")}
    exp.update({"new cashier + PARIS Branch Manager": "ok", "new cashier alone": "ok", "PUT User adds Auditor": "CASHIER_ROLES",
                "v2 PATCH User never combines PARIS Owner": True, "Has Role insert": "CASHIER_ROLES", "Has Role set_value": "CASHIER_ROLES",
                "Has Role PUT": "refused", "Role Profile cashier + Auditor": "CASHIER_ROLES",
                "cashier roles after the attempts": ["PARIS Branch Manager", "PARIS Cashier"], "Role Profile Auditor on the cashier never combines": True})
    R.check("I02_cashier_role_combines_only_with_the_allow_list", t, exp)


def _today_rows():
    r = OWN.post(f"{URL}/api/method/{EXC}daily_exceptions", data={"day": today}, timeout=300)
    return r.json().get("message", {}).get("rows", []) if r.status_code < 400 else []


@test
def I03_control_changes_reach_the_owners_report():
    """Review 3 F3: the cash difference posting flag is an owner control (permission level 1): the chief accountant's
    attempt is refused and logged; the owner changes it only with a new reason, logged with before / after. A gift card
    cancel, a cancelled posted cash move and a credit limit change are rows of the owner's daily report."""
    t = {}
    r = ACCM.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"enable_cash_difference_posting": 0}, timeout=120)
    t["chief accountant switches posting off"] = denied(r.status_code)
    t["flag still on"] = settings().get("enable_cash_difference_posting")
    r = OWN.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"enable_cash_difference_posting": 0}, timeout=120)
    t["owner without a reason"] = code_r(r)
    off_reason = "TEST I03 owner pauses cash difference posting for the audit"
    t["owner with a reason"] = OWN.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=120, json={
        "enable_cash_difference_posting": 0, "limit_change_reason": off_reason}).status_code
    OWN.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=120, json={
        "enable_cash_difference_posting": 1, "limit_change_reason": "TEST I03 audit over, cash difference posting back on"})
    t["flag back on"] = settings().get("enable_cash_difference_posting")
    code, iss = issue(40)
    entry = iss.get("entry") if code else None
    t["manager cancels a gift card issue"] = out(api("gift_card_cancel_entry", sess=M1, entry=entry,
                                                    reason="TEST I03 card printed with the wrong amount")) if entry else iss
    ok, mv = api("cash_move", pos_profile=P1, direction="in", amount=30, reason=REASON_IN)       # posted at once (no limit on a cash in)
    mvn = mv.get("cash_move") if ok else None
    canceller = AACM
    t["posted cash move cancelled"] = out(api("cancel_cash_move", sess=ACCM, cash_move=mvn, reason="TEST I03 float entered twice by mistake"))
    cid = customer(f"TEST I03 Credit {secrets.token_hex(2)}", "0105" + str(secrets.randbelow(10**7)).zfill(7))
    t["manager sets a credit limit"] = put_as(M1, f"Customer/{cid}", {"credit_limits": [{"company": COMPANY, "credit_limit": 777}],
                                                                      "paris_credit_limit_reason": "TEST I03 wholesale buyer approved by the owner"})
    rows = _today_rows()

    def row(event, ref):
        x = next((x for x in rows if x.get("event") == event and x.get("reference_name") == ref), None)
        return (x.get("employee"), x.get("before"), x.get("after")) if x else None
    refused = next((x for x in rows if x.get("event") == "control_change_refused" and x.get("employee") == AACM
                    and (x.get("after") or {}).get("enable_cash_difference_posting") in (0, "0")), None)
    t["refused attempt in the report"] = (refused or {}).get("before")
    lim = next((x for x in rows if x.get("event") == "limit_change" and x.get("reason") == off_reason), None)
    t["owner change in the report"] = (lim["employee"], lim["before"], lim["after"]) if lim else None
    t["gift card cancel in the report"] = (row("gift_card_cancel", entry) or (None,))[0]
    t["cash move cancel in the report"] = (row("cash_move_cancel", mvn) or (None,))[0]
    cl = row("credit_limit_change", cid)
    t["credit limit change in the report"] = (cl[0], (cl[2] or {}).get(COMPANY, {}).get("credit_limit")) if cl else None
    info(f"I03 {t}")
    R.check("I03_control_changes_reach_the_owners_report", t, {
        "chief accountant switches posting off": "denied", "flag still on": 1, "owner without a reason": "LIMIT_REASON_REQUIRED",
        "owner with a reason": 200, "flag back on": 1, "manager cancels a gift card issue": "cancelled",
        "posted cash move cancelled": "cancelled", "manager sets a credit limit": 200,
        "refused attempt in the report": {"enable_cash_difference_posting": 1},
        "owner change in the report": (AOWN, {"enable_cash_difference_posting": 1.0}, {"enable_cash_difference_posting": 0.0}),
        "gift card cancel in the report": AM1, "cash move cancel in the report": canceller, "credit limit change in the report": (AM1, 777.0)})


@test
def I04_branch_staff_make_no_pricing_rule_or_pick_list():
    """Review 3 F5: a cashier and a branch manager create no Pricing Rule and no Pick List, through any route."""
    sku, _p = take()
    t = {}
    for who, sess in (("cashier", C1), ("manager", M1)):
        t[f"{who} Pricing Rule"] = denied(sess.post(f"{URL}/api/resource/Pricing Rule", json={
            "doctype": "Pricing Rule", "title": f"TEST I04 {who} {secrets.token_hex(2)}", "apply_on": "Item Code", "items": [{"item_code": sku}],
            "selling": 1, "rate_or_discount": "Rate", "rate": 1, "company": COMPANY}, timeout=120).status_code)
        t[f"{who} Pricing Rule v2"] = denied(sess.post(f"{URL}/api/v2/document/Pricing Rule", json={
            "title": f"TEST I04 {who} v2 {secrets.token_hex(2)}", "apply_on": "Item Code", "items": [{"item_code": sku}], "selling": 1,
            "rate_or_discount": "Rate", "rate": 1, "company": COMPANY}, timeout=120).status_code)
        t[f"{who} Pick List"] = denied(sess.post(f"{URL}/api/resource/Pick List", json={
            "doctype": "Pick List", "company": COMPANY, "purpose": "Delivery", "locations": [{"item_code": sku, "qty": 1, "warehouse": wh(W)}]},
            timeout=120).status_code)
    t["no pricing rule for the item"] = len(get_list("Pricing Rule Item Code", ["parent"], {"item_code": sku}, parent="Pricing Rule"))
    info(f"I04 {t}")
    R.check("I04_branch_staff_make_no_pricing_rule_or_pick_list", t, dict({k: "denied" for k in t if k != "no pricing rule for the item"},
                                                                          **{"no pricing rule for the item": 0}))


@test
def I05_concurrent_digest_builds_one_digest_no_error():
    """Review 3 F6: four simultaneous builds of one day's digest all succeed (no deadlock 500) and leave one digest."""
    day = "2026-11-21"
    sessions = [login(AOWN, PW[AOWN]) for _ in range(4)]
    res = parallel([lambda s=s: s.post(f"{URL}/api/method/{EXC}run_daily_digest", data={"day": day}, timeout=300) for s in sessions])
    codes = [getattr(x, "status_code", str(x)[:80]) for x in res]
    names = {(x.json().get("message") or {}).get("digest") for x in res if getattr(x, "status_code", 500) < 400}
    t = {"statuses": codes, "same digest": sorted(names), "digests for the day": len(get_list("PARIS Exceptions Digest", ["name"], {"day": day}))}
    info(f"I05 {t}")
    R.check("I05_concurrent_digest_builds_one_digest_no_error", t, {"statuses": [200] * 4, "same digest": [f"EXC-{day}"], "digests for the day": 1})


@test
def I06_cancels_and_credit_limits_need_a_reason():
    """Lead decision on D-027 B: a gift card cancel, a cancel of a posted cash move and a credit limit change are
    exceptions: each needs a specific reason (same quality rules), refused without one or with a placeholder; the
    reason is logged with before / after and shown in the owner's daily report."""
    t = {}
    code, iss = issue(35)
    entry = iss.get("entry") if code else None
    t["gift cancel without reason"] = out(api("gift_card_cancel_entry", sess=M1, entry=entry))
    t["gift cancel placeholder"] = out(api("gift_card_cancel_entry", sess=M1, entry=entry, reason="aaaaaaaaaa"))
    g_reason = "TEST I06 customer changed her mind, card unused"
    t["gift cancel good reason"] = out(api("gift_card_cancel_entry", sess=M1, entry=entry, reason=g_reason))
    ok, mv = api("cash_move", pos_profile=P1, direction="in", amount=25, reason=REASON_IN)
    m1 = mv.get("cash_move") if ok else "-"
    t["cash move cancel by REST without reason"] = code_r(ACCM.post(f"{URL}/api/method/frappe.client.cancel",
                                                                    data={"doctype": "PARIS Cash Move", "name": m1}, timeout=120))
    t["cash move cancel placeholder"] = out(api("cancel_cash_move", sess=ACCM, cash_move=m1, reason="test test test"))
    t["cash move cancel by cashier"] = out(api("cancel_cash_move", cash_move=m1, reason="TEST I06 cashier wants it gone"))
    c_reason = "TEST I06 float counted twice at the opening"
    t["cash move cancel good reason"] = out(api("cancel_cash_move", sess=ACCM, cash_move=m1, reason=c_reason))
    ok2, mv2 = api("cash_move", pos_profile=P1, direction="in", amount=26, reason=REASON_IN)
    m2 = mv2.get("cash_move") if ok2 else "-"
    d_reason = "TEST I06 desk cancel, wrong drawer recorded"
    t["desk: reason written on the move, then cancel"] = (
        rest(ACCM, "method", "frappe.client.set_value", form={"doctype": "PARIS Cash Move", "name": m2, "fieldname": "paris_cancel_reason",
                                                             "value": d_reason})[0],
        rest(ACCM, "method", "frappe.client.cancel", form={"doctype": "PARIS Cash Move", "name": m2})[0])
    cid = customer(f"TEST I06 Credit {secrets.token_hex(2)}", "0106" + str(secrets.randbelow(10**7)).zfill(7))
    lim = lambda v, r=None: code_r(M1.put(f"{URL}/api/resource/Customer/{cid}", timeout=120, json=dict(  # noqa: E731
        {"credit_limits": [{"company": COMPANY, "credit_limit": v}]}, **({"paris_credit_limit_reason": r} if r is not None else {}))))
    t["credit limit without reason"] = lim(900)
    t["credit limit placeholder"] = lim(900, "test test test")
    l_reason = "TEST I06 contractor customer, owner agreed by phone"
    t["credit limit good reason"] = lim(900, l_reason)
    t["credit limit again with the old reason"] = lim(950)
    t["credit limit now"] = [c["credit_limit"] for c in get_doc("Customer", cid).get("credit_limits", []) if c["company"] == COMPANY]
    rows = _today_rows()

    def rr(event, ref):
        x = next((x for x in rows if x.get("event") == event and x.get("reference_name") == ref), None)
        return (x.get("reason"), x.get("before") is not None and x.get("after") is not None) if x else None
    t["report: gift card cancel"] = rr("gift_card_cancel", entry)
    t["report: cash move cancel (API)"] = rr("cash_move_cancel", m1)
    t["report: cash move cancel (desk)"] = rr("cash_move_cancel", m2)
    t["report: credit limit change"] = rr("credit_limit_change", cid)
    info(f"I06 {t}")
    R.check("I06_cancels_and_credit_limits_need_a_reason", t, {
        "gift cancel without reason": "REASON_REQUIRED", "gift cancel placeholder": "REASON_QUALITY", "gift cancel good reason": "cancelled",
        "cash move cancel by REST without reason": "REASON_REQUIRED", "cash move cancel placeholder": "REASON_QUALITY",
        "cash move cancel by cashier": "PERMISSION", "cash move cancel good reason": "cancelled",
        "desk: reason written on the move, then cancel": (200, 200),
        "credit limit without reason": "REASON_REQUIRED", "credit limit placeholder": "REASON_QUALITY", "credit limit good reason": "ok",
        "credit limit again with the old reason": "REASON_REQUIRED", "credit limit now": [900.0],
        "report: gift card cancel": (g_reason, True), "report: cash move cancel (API)": (c_reason, True),
        "report: cash move cancel (desk)": (d_reason, True), "report: credit limit change": (l_reason, True)})


@test
def I07_normal_cash_outs_work_exactly_as_before():
    """Owner clarification: a normal cash out (petty cash, goods, expenses, electricity, shipping, transport, any approved
    reason category) needs nothing beyond its reason category and posts as before, within the same caps and approvals;
    only cancelling a cash move that happened needs a specific reason. Checked for EVERY enabled cash-out reason category
    of the company, on a fresh shift."""
    prof, cashier = "TEST AUDIT BR4 L4", "aud.cashier8@test.example"
    PW[cashier] = PW.get(cashier) or "Test-" + secrets.token_hex(8)
    try_setup("cashier 8", lambda: ensure_user(cashier, CASHIER_ROLES, PW[cashier]))
    try_setup("profile L4", lambda: ensure_profile(prof, W, [cashier], cashier))
    sess = login(cashier, PW[cashier])
    try_setup("shift L4", lambda: open_shift(prof, sess, cashier))
    reasons = [r for r in get_list("PARIS Cash Move Reason", ["name", "direction", "enabled", "company"], {"company": COMPANY, "enabled": 1})
               if (r.get("direction") or "Both") in ("Out", "Both")]
    t = {"reason categories found": len(reasons) > 0,
         "every owner category is set up": sorted(set(OWNER_CASH_OUT) - {r["name"] for r in reasons})}
    for r in reasons:
        ok, mv = api("cash_move", sess=sess, pos_profile=prof, direction="out", amount=20, reason=r["name"])
        doc = get_doc("PARIS Cash Move", mv["cash_move"]) if ok and mv.get("cash_move") else {}
        je = doc.get("journal_entry")
        t[f"out: {r['name']}"] = (out((ok, mv)), doc.get("docstatus"), bool(je) and get_doc("Journal Entry", je)["docstatus"] == 1,
                                  doc.get("paris_cancel_reason") or None,
                                  len(audit_logs(reference_name=doc.get("name") or "-")))
    first = reasons[0]["name"] if reasons else REASON_OUT
    ok, big = api("cash_move", sess=sess, pos_profile=prof, direction="out", amount=CAP + 1, reason=first)
    t["above the move cap: waits for the manager, as before"] = out((ok, big))
    t["manager approves it, no extra reason"] = out(api("approve_cash_move", sess=M1, cash_move=big["cash_move"])) if ok and big.get("cash_move") else big
    info(f"I07 {t}")
    exp = {k: ("created", 1, True, None, 0) for k in t if k.startswith("out: ")}
    exp.update({"reason categories found": True, "every owner category is set up": [], "above the move cap: waits for the manager, as before": "pending_approval",
                "manager approves it, no extra reason": "approved"})
    R.check("I07_normal_cash_outs_work_exactly_as_before", t, exp)


AGG_SPECS = {
    "string sum": {"fields": json.dumps(["sum(paid_amount) as paid"])},
    "dict SUM": {"fields": json.dumps([{"SUM": "paid_amount"}])},
    "dict COUNT": {"fields": json.dumps([{"COUNT": "*"}])},
    "dict with alias": {"fields": json.dumps([{"SUM": "paid_amount", "as": "paid"}])},
    "nested": {"fields": json.dumps(["name", [{"SUM": "paid_amount"}]])},
    "dict + as_list": {"fields": json.dumps([{"SUM": "paid_amount"}]), "as_list": 1},
    "distinct": {"fields": json.dumps(["pos_profile"]), "distinct": 1},
    "group_by": {"fields": json.dumps(["pos_profile"]), "group_by": "pos_profile"},
    "pluck": {"fields": json.dumps(["name"]), "pluck": "sum(paid_amount)"},
}


@test
def I08_aggregates_in_any_syntax_on_any_route():
    """Review 5 F1b: a blind cashier gets no aggregate of the money doctypes in any syntax (text function, Frappe 16 dict
    spec, alias, nested, as_list, distinct, group_by, pluck) on any route (/api/resource, /api/v1/resource,
    /api/v2/document, frappe.client.get_list, frappe.client.get_value, frappe.desk.reportview.get); reading his own
    invoices one row each stays open (owner decision D-026 #2)."""
    flt = json.dumps([["pos_profile", "=", P1], ["docstatus", "=", 1]])
    t = {}
    for name, spec in AGG_SPECS.items():
        q = dict(spec, filters=flt)
        t[f"{name} /api/resource"] = route(C1, "GET", "/api/resource/Sales Invoice", q)
        t[f"{name} /api/v1/resource"] = route(C1, "GET", "/api/v1/resource/Sales Invoice", q)
        t[f"{name} /api/v2/document"] = route(C1, "GET", "/api/v2/document/Sales Invoice", q)
        t[f"{name} frappe.client.get_list"] = route(C1, "POST", "/api/method/frappe.client.get_list", dict(q, doctype="Sales Invoice"))
        gv = {k: v for k, v in q.items() if k != "fields"}
        gv["fieldname"] = spec.get("fields")
        t[f"{name} frappe.client.get_value"] = route(C1, "POST", "/api/method/frappe.client.get_value", dict(gv, doctype="Sales Invoice"))
        t[f"{name} frappe.desk.reportview.get"] = route(C1, "POST", "/api/method/frappe.desk.reportview.get", dict(q, doctype="Sales Invoice"))
    t["own invoices one row each (open)"] = route(C1, "GET", "/api/resource/Sales Invoice", {"fields": json.dumps(["name", "grand_total"]), "filters": flt})
    info(f"I08 {t}")
    R.check("I08_aggregates_in_any_syntax_on_any_route", t, {k: ("ok" if k.startswith("own") else "BLIND_COUNT") for k in t})


@test
def I09_everyone_listed_on_a_pos_profile_holds_only_allowed_roles():
    """Owner decision D-032 (2) (review 5 F2, review 6 F2c): anyone listed on a POS Profile (a sales screen) holds only
    the allowed roles (PARIS Cashier, PARIS Branch Manager; the owner, System Manager, may be listed): an older-style
    cashier (Sales User / Stock User), or one with Auditor, HR Manager, Purchase User or Website Manager, cannot be
    listed, and a listed user cannot get another role later."""
    tag = secrets.token_hex(3)
    users = {}
    for k, roles in (("aud", ["Sales User", "Auditor"]), ("legacy", ["Sales User", "Stock User"]), ("hr", ["Sales User", "HR Manager"]),
                     ("purchase", ["Sales User", "Purchase User"]), ("web", ["Sales User", "Website Manager"]),
                     ("paris", ["PARIS Cashier", "PARIS Branch Manager"]), ("own", ["System Manager"])):
        u = f"aud.listed.{k}.{tag}@test.example"
        try_setup(f"listed {k}", lambda u=u, roles=roles: ensure_user(u, roles, PW[AC1]))
        users[k] = u
    t = {}
    for k in users:
        prof = f"TEST AUDIT LIST {k} {tag}"
        try:
            ensure_profile(prof, W, [users[k]], users[k])
            t[f"list {k}"] = "ok"
        except RuntimeError as e:
            m = re.search(r"\[([A-Z_]{3,})\]", str(e))
            t[f"list {k}"] = m.group(1) if m else "refused"
    t["listed PARIS manager gets HR Manager"] = code_r(owner_now().put(f"{URL}/api/resource/User/{users['paris']}", timeout=120, json={
        "roles": [{"role": "PARIS Cashier"}, {"role": "PARIS Branch Manager"}, {"role": "HR Manager"}]}))
    info(f"I09 {t}")
    R.check("I09_everyone_listed_on_a_pos_profile_holds_only_allowed_roles", t, {
        "list aud": "CASHIER_ROLES", "list legacy": "CASHIER_ROLES", "list hr": "CASHIER_ROLES", "list purchase": "CASHIER_ROLES",
        "list web": "CASHIER_ROLES", "list paris": "ok", "list own": "CASHIER_ROLES", "listed PARIS manager gets HR Manager": "CASHIER_ROLES"})


# Review 6 R6-1: whitelisted Frappe / ERPNext methods that build aggregates on the server from a user-supplied doctype
# (found by scanning the frappe and erpnext sources for @frappe.whitelist methods with a doctype + aggregate input).
SI_CARD = {"document_type": "Sales Invoice", "function": "Sum", "aggregate_function_based_on": "paid_amount", "type": "Document Type"}
SI_CHART = {"chart_type": "Sum", "document_type": "Sales Invoice", "based_on": "posting_date", "value_based_on": "paid_amount", "type": "Line",
            "timespan": "Last Week", "time_interval": "Daily", "filters_json": "[]", "chart_name": "TEST I10 chart"}
SERVER_AGGREGATES = {
    "number_card.get_result": ("frappe.desk.doctype.number_card.number_card.get_result", {"doc": json.dumps(SI_CARD), "filters": "[]"}),
    "number_card.get_percentage_difference": ("frappe.desk.doctype.number_card.number_card.get_percentage_difference",
                                              {"doc": json.dumps(SI_CARD), "filters": "[]", "result": 0}),
    "dashboard_chart.get (Sum)": ("frappe.desk.doctype.dashboard_chart.dashboard_chart.get", {"chart": json.dumps(SI_CHART), "refresh": 1}),
    "dashboard_chart.get (Group By)": ("frappe.desk.doctype.dashboard_chart.dashboard_chart.get", {"chart": json.dumps(dict(
        SI_CHART, chart_type="Group By", group_by_type="Sum", group_by_based_on="pos_profile", aggregate_function_based_on="paid_amount")), "refresh": 1}),
    "reportview.get_stats": ("frappe.desk.reportview.get_stats", {"doctype": "Sales Invoice", "stats": '["pos_profile"]', "filters": "[]"}),
    "reportview.get_filter_dashboard_data": ("frappe.desk.reportview.get_filter_dashboard_data",
                                             {"doctype": "Sales Invoice", "stats": json.dumps([{"name": "pos_profile", "type": "Link"}]), "filters": "[]"}),
    "workflow.get_workflow_state_count": ("frappe.workflow.doctype.workflow.workflow.get_workflow_state_count",
                                          {"doctype": "Sales Invoice", "workflow_state_field": "status", "states": '["Paid"]'}),
    "notifications.get_open_count": ("frappe.desk.notifications.get_open_count", {"doctype": "Customer", "name": CUST}),
    "data_import.get_export_count": ("frappe.core.doctype.data_import.data_import.get_export_count", {"doctype": "Sales Invoice", "filters": "[]"}),
    "erpnext warehouse_wise_stock_value.get": ("erpnext.stock.dashboard_chart_source.warehouse_wise_stock_value.warehouse_wise_stock_value.get",
                                               {"chart": json.dumps({"chart_name": "x"}), "filters": "{}"}),
}


@test
def I10_server_built_aggregates_are_refused_to_a_blind_cashier():
    """Review 6 R6-1: Number Card, Dashboard Chart, list stats, workflow / open / export counts and chart sources build
    the aggregate on the server (no field spec in the request); each is refused to a blind cashier on /api/method and
    /api/v2/method, and still reaches Frappe for the owner."""
    t = {}
    for label, (m, form) in SERVER_AGGREGATES.items():
        t[f"cashier {label}"] = route(C1, "POST", f"/api/method/{m}", form)
        t[f"cashier {label} v2"] = route(C1, "POST", f"/api/v2/method/{m}", form)
    t["owner number card not refused by PARIS"] = route(OWN, "POST", f"/api/method/{SERVER_AGGREGATES['number_card.get_result'][0]}",
                                                        SERVER_AGGREGATES["number_card.get_result"][1]) != "BLIND_COUNT"
    info(f"I10 {t}")
    R.check("I10_server_built_aggregates_are_refused_to_a_blind_cashier", t, {k: (True if k.startswith("owner") else "BLIND_COUNT") for k in t})


def onload_of(sess, prefix, doctype, name):
    """(status, the __onload dict of desk getdoc) through /api/method, /api/v1/method or /api/v2/method."""
    r = sess.get(f"{URL}{prefix}frappe.desk.form.load.getdoc", params={"doctype": doctype, "name": name}, timeout=120)
    if r.status_code >= 400:
        return r.status_code, None
    try:
        body = r.json()
        docs = body.get("docs") or (body.get("message") or {}).get("docs") or (body.get("data") or {}).get("docs") or []
        return r.status_code, docs[0].get("__onload") or {}
    except (ValueError, AttributeError, IndexError, TypeError):
        return r.status_code, None


@test
def I11_form_onload_carries_no_money_aggregate_for_a_blind_cashier():
    """Review 7 R7-1: the desk form of a Customer (and Supplier / Sales Person / Project / Opening Invoice Creation Tool)
    gets totals in __onload (dashboard_info: billing this year, unpaid; built by a get_all SUM, outside permissions).
    For a blind cashier they are removed by an onload hook, on every API version; the form itself still opens. The
    owner still gets them."""
    t = {}
    for prefix in ("/api/method/", "/api/v1/method/", "/api/v2/method/"):
        st, ol = onload_of(C1, prefix, "Customer", CUST)
        t[f"cashier Customer form {prefix}"] = (st, None if ol is None else sorted(k for k in ("dashboard_info", "opening_invoices_summary",
                                                                                           "activity_summary") if k in ol))
    from erp_api import S as ADMIN
    st, ol = onload_of(ADMIN, "/api/method/", "Customer", CUST)
    t["Administrator still gets dashboard_info"] = bool(ol) and "dashboard_info" in ol
    info(f"I11 {t}")
    R.check("I11_form_onload_carries_no_money_aggregate_for_a_blind_cashier", t, dict(
        {k: (200, []) for k in t if k.startswith("cashier")}, **{"Administrator still gets dashboard_info": True}))


# Review 7 R7-2: balance / outstanding / value methods that take no doctype (scan of frappe 16.60.2 / erpnext 16.60.0)
BALANCE_METHODS = {
    "erpnext.accounts.utils.get_account_balances": {"accounts": json.dumps([{"value": ACC["Cash"], "account_currency": "EGP"}]), "company": COMPANY},
    "erpnext.accounts.utils.get_account_balances_coa": {"company": COMPANY},
    "erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.get_account_balance": {"bank_account": "x", "till_date": today,
                                                                                                      "company": COMPANY},
    "erpnext.accounts.doctype.bank_account.bank_account.get_closing_balance_as_per_statement": {"bank_account": "x", "date": today},
    "erpnext.accounts.dashboard_chart_source.account_balance_timeline.account_balance_timeline.get": {"chart": json.dumps({"chart_name": "x"})},
    "erpnext.accounts.doctype.journal_entry.journal_entry.get_default_bank_cash_account": {"company": COMPANY, "account_type": "Cash"},
    "erpnext.accounts.doctype.journal_entry.journal_entry.get_average_exchange_rate": {"account": ACC["Cash"]},
    "erpnext.accounts.doctype.journal_entry.journal_entry.get_outstanding": {"args": json.dumps({"doctype": "Sales Invoice", "docname": "x"})},
    "erpnext.accounts.doctype.payment_entry.payment_entry.get_outstanding_reference_documents": {"args": json.dumps({"company": COMPANY})},
    "erpnext.accounts.doctype.payment_entry.payment_entry.get_reference_details": {"reference_doctype": "Sales Invoice", "reference_name": "x",
                                                                                  "party_account_currency": "EGP"},
    "erpnext.accounts.doctype.invoice_discounting.invoice_discounting.get_invoices": {"filters": "{}"},
    "erpnext.stock.dashboard_chart_source.stock_value_by_item_group.stock_value_by_item_group.get": {"chart": json.dumps({"chart_name": "x"})},
    "erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details": {"warehouse": wh(W2), "date": today},
    "erpnext.selling.page.sales_funnel.sales_funnel.get_funnel_data": {"from_date": today, "to_date": today, "company": COMPANY},
}
CHART_CREATORS = {
    "frappe.desk.doctype.dashboard_chart.dashboard_chart.create_dashboard_chart": {"args": json.dumps({"chart_name": "TEST I12", "document_type":
                                                                                                        "Sales Invoice", "chart_type": "Sum"})},
    "frappe.desk.doctype.dashboard_chart.dashboard_chart.create_report_chart": {"args": json.dumps({"chart_name": "TEST I12 r"})},
    "frappe.desk.doctype.dashboard_chart.dashboard_chart.add_chart_to_dashboard": {"args": json.dumps({"chart_name": "x", "dashboard": "x"})},
    "frappe.desk.doctype.number_card.number_card.create_number_card": {"args": json.dumps({"label": "TEST I12", "document_type": "Sales Invoice"})},
    "frappe.desk.doctype.number_card.number_card.create_report_number_card": {"args": json.dumps({"label": "TEST I12 r"})},
    "frappe.desk.doctype.number_card.number_card.add_card_to_dashboard": {"args": json.dumps({"number_card_name": "x", "dashboard": "x"})},
}


@test
def I12_balances_refused_and_branch_staff_create_no_charts():
    """Review 7 R7-2: account balances, outstanding amounts, stock values and chart sources are refused to a blind
    cashier (any route); branch staff (cashier and manager) create no Dashboard Chart / Number Card (the creators insert
    them with ignore_permissions)."""
    t = {}
    for m, form in BALANCE_METHODS.items():
        short_m = m.rsplit(".", 2)[-2] + "." + m.rsplit(".", 1)[-1]
        t[f"cashier {short_m}"] = route(C1, "POST", f"/api/method/{m}", form)
        t[f"cashier {short_m} v2"] = route(C1, "POST", f"/api/v2/method/{m}", form)
    for m, form in CHART_CREATORS.items():
        short_m = m.rsplit(".", 1)[-1]
        t[f"cashier creates {short_m}"] = route(C1, "POST", f"/api/method/{m}", form)
        t[f"manager creates {short_m} v2"] = route(M1, "POST", f"/api/v2/method/{m}", form)
    info(f"I12 {t}")
    R.check("I12_balances_refused_and_branch_staff_create_no_charts", t,
            {k: ("PERMISSION" if " creates " in k else "BLIND_COUNT") for k in t})


def selling_manager(tag, k, profile_suffix):
    """A new PARIS Cashier + PARIS Branch Manager listed on a new BR4 profile, with his own open shift."""
    u, prof = f"aud.mgr.{k}.{tag}@test.example", f"TEST AUDIT {profile_suffix} {tag}"
    PW[u] = PW[AC1]
    ensure_user(u, CASHIER_ROLES + [APPROVER_ROLE], PW[u])
    ensure_profile(prof, W, [u], u)
    sess = login(u, PW[u])
    open_shift(prof, sess, u)
    return u, prof, sess


@test
def I13_a_manager_selling_is_blind_count_like_a_cashier():
    """Owner decision D-032 (3): a branch manager with his own open shift (the sales context) gets no expected amount
    and no total: closing preview and shift summary of his own profile, aggregate routes, Number Card, the Customer
    form's totals. A branch manager who is not selling still supervises the other drawers of his branch."""
    tag = secrets.token_hex(3)
    t = {}
    u, prof, sess = selling_manager(tag, "seller", "SELLMGR")
    pre = api("close_shift", sess=sess, pos_profile=prof, preview=1)
    t["own preview is blind"] = (pre[1].get("blind"), any("expected_amount" in m for m in pre[1]["modes"])) if pre[0] else pre[1]
    t["own shift summary"] = out(api("shift_summary", sess=sess, pos_profile=prof))
    t["aggregate route"] = route(sess, "GET", "/api/resource/Sales Invoice", dict(AGG_SPECS["dict SUM"], filters=json.dumps([["pos_profile", "=", prof]])))
    m, form = SERVER_AGGREGATES["number_card.get_result"]
    t["number card"] = route(sess, "POST", f"/api/method/{m}", form)
    st, ol = onload_of(sess, "/api/method/", "Customer", CUST)
    t["customer form totals"] = None if ol is None else ("dashboard_info" in ol)
    sm = api("shift_summary", sess=supervisor(), pos_profile=prof)
    t["not-selling manager sees that drawer"] = all("expected_amount" in x for x in sm[1]["modes"]) if sm[0] else sm[1]
    info(f"I13 {t}")
    R.check("I13_a_manager_selling_is_blind_count_like_a_cashier", t, {
        "own preview is blind": (1, False), "own shift summary": "PERMISSION", "aggregate route": "BLIND_COUNT", "number card": "BLIND_COUNT",
        "customer form totals": False, "not-selling manager sees that drawer": True})


@test
def I14_initial_setup_load_mode():
    """Owner decision D-032 (5): the initial data load needs no typed reason only while the owner keeps PARIS Settings
    'Initial setup load in progress' on (on after a fresh install); each such row is logged ([SETUP_LOAD], who, what,
    when). Switching it is an owner control (reason, logged; nobody else). Off, the same loads need a reason; on, it
    never covers a change of an existing credit limit (nor cancels, approvals: their own tests)."""
    from erp_api import S as ADMIN
    tag = secrets.token_hex(3)
    t = {"mode on after install": settings().get("setup_load_mode")}
    # D-033 (R8-9): the exemption of the setup mode belongs to the designated owner account only. The TEST owner is designated for
    # this test (Administrator may do it once on a fresh install) and the designation is cleared at the end.
    t["TEST owner designated"] = code_r(ADMIN.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=120, json={
        "owner_account": AOWN, "limit_change_reason": f"TEST I14 fixture: the TEST owner is the designated owner account {tag}"}))
    t["chief accountant switches it"] = denied(ACCM.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"setup_load_mode": 0},
                                                        timeout=120).status_code)
    t["owner off without reason"] = code_r(OWN.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"setup_load_mode": 0}, timeout=120))
    off_reason = f"TEST I14 initial load finished, setup mode closed {tag}"
    t["owner off with reason"] = code_r(OWN.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=120,
                                                json={"setup_load_mode": 0, "limit_change_reason": off_reason}))
    cust = {"doctype": "Customer", "customer_type": "Individual", "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
            "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"], "credit_limits": [{"company": COMPANY, "credit_limit": 1234}]}
    t["mode off: data load customer with credit limit, no reason"] = code_r(OWN.post(f"{URL}/api/resource/Customer", timeout=120,
                                                                                        json=dict(cust, customer_name=f"TEST I14 off {tag}")))
    on_reason = f"TEST I14 second branch opening, setup load again {tag}"
    t["owner on with reason"] = code_r(OWN.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=120,
                                               json={"setup_load_mode": 1, "limit_change_reason": on_reason}))
    r = OWN.post(f"{URL}/api/resource/Customer", json=dict(cust, customer_name=f"TEST I14 on {tag}"), timeout=120)
    t["mode on: data load customer with credit limit"] = code_r(r)
    cid = r.json()["data"]["name"] if r.status_code < 400 else "-"
    lg = (audit_logs(reference_name=cid, event="credit_limit_change") or [{}])[0]
    t["logged with [SETUP_LOAD], who"] = ((lg.get("reason") or "").startswith("[SETUP_LOAD]"), lg.get("user"))
    t["mode on: changing that limit still needs a reason"] = code_r(OWN.put(f"{URL}/api/resource/Customer/{cid}", timeout=120,
                                                                               json={"credit_limits": [{"company": COMPANY, "credit_limit": 99999}]}))
    rows = _today_rows()
    t["switches in the report"] = sorted((x.get("reason"), (x.get("after") or {}).get("setup_load_mode")) for x in rows
                                         if x.get("event") == "limit_change" and x.get("reason") in (off_reason, on_reason))
    t["TEST owner designation cleared"] = code_r(OWN.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=120, json={
        "owner_account": None, "limit_change_reason": f"TEST I14 fixture: the designation is cleared again {tag}"}))
    info(f"I14 {t}")
    R.check("I14_initial_setup_load_mode", t, {
        "mode on after install": 1, "TEST owner designated": "ok", "TEST owner designation cleared": "ok", "chief accountant switches it": "denied", "owner off without reason": "LIMIT_REASON_REQUIRED",
        "owner off with reason": "ok", "mode off: data load customer with credit limit, no reason": "REASON_REQUIRED", "owner on with reason": "ok",
        "mode on: data load customer with credit limit": "ok", "logged with [SETUP_LOAD], who": (True, AOWN),
        "mode on: changing that limit still needs a reason": "REASON_REQUIRED",
        "switches in the report": sorted([(off_reason, 0.0), (on_reason, 1.0)])})


@test
def I15_mutual_approvals_are_shown_in_the_daily_report():
    """Owner decision D-032 (4): when two managers approve each other's requests the same day, the owner's report shows
    the pair: both parties, every operation each way with amount and reason (no block); the daily digest keeps it."""
    tag = secrets.token_hex(3)
    ua, pa, sa = selling_manager(tag, "a", "MUTA")
    ub, pb, sb = selling_manager(tag, "b", "MUTB")
    oka, ma = api("cash_move", sess=sa, pos_profile=pa, direction="out", amount=CAP + 7, reason=REASON_OUT)
    okb, mb = api("cash_move", sess=sb, pos_profile=pb, direction="out", amount=CAP + 9, reason=REASON_OUT)
    t = {"requests wait": (out((oka, ma)), out((okb, mb)))}
    t["b approves a"] = out(api("approve_cash_move", sess=sb, cash_move=ma["cash_move"])) if oka else ma
    t["a approves b"] = out(api("approve_cash_move", sess=sa, cash_move=mb["cash_move"])) if okb else mb
    r = OWN.post(f"{URL}/api/method/{EXC}daily_exceptions", data={"day": today}, timeout=300)
    msg = r.json().get("message", {}) if r.status_code < 400 else {}
    pair = next((x for x in msg.get("mutual_approvals", []) if x.get("parties") == sorted([ua, ub])), None)
    t["pair shown"] = bool(pair)
    t["operations each way"] = sorted((o["approved_by"], o["requested_by"], float(o["amount"]), o["reason"]) for o in pair["operations"]) if pair else None
    t["rows flagged"] = sorted(x["transaction"] for x in msg.get("rows", []) if x.get("mutual_approval") and x.get("employee") in (ua, ub))
    d = OWN.post(f"{URL}/api/method/{EXC}run_daily_digest", data={"day": today}, timeout=300)
    dg = get_doc("PARIS Exceptions Digest", f"EXC-{today}") if d.status_code < 400 else {}
    t["digest keeps the pair"] = any(x.get("parties") == sorted([ua, ub]) for x in json.loads(dg.get("mutual_approvals") or "[]"))
    info(f"I15 {t}")
    R.check("I15_mutual_approvals_are_shown_in_the_daily_report", t, {
        "requests wait": ("pending_approval", "pending_approval"), "b approves a": "approved", "a approves b": "approved", "pair shown": True,
        "operations each way": sorted([(ub, ua, float(CAP + 7), REASON_OUT), (ua, ub, float(CAP + 9), REASON_OUT)]),
        "rows flagged": sorted([f"PARIS Cash Move {ma.get('cash_move')}", f"PARIS Cash Move {mb.get('cash_move')}"]) if oka and okb else None,
        "digest keeps the pair": True})


# =============================================================== review 8 (D-033): child rows, owner account, setup mode life, mutual window ...
# Evidence classes used in the report: REST = black-box HTTP as the named user; DB-DIRECT = a row written with SQL (as on a site
# that held such rows before the fix) and the effect read through REST; SERVER-CALL = a function run in the server with
# `bench execute` (no HTTP layer in between).
def compose(*args):
    cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    return p.returncode, (p.stdout + p.stderr)


def bench(method, *args, kwargs=None):
    """bench execute <method> on the CI site: (return code, output). The change is committed by bench itself."""
    cmd = ["exec", "-T", "backend", "bench", "--site", "frontend", "execute", method]
    if args:
        cmd += ["--args", repr(list(args))]
    if kwargs:
        cmd += ["--kwargs", repr(dict(kwargs))]
    return compose(*cmd)


def db_sql(sql, params):
    rc, o = bench("frappe.db.sql", sql, list(params))
    return rc


def short_(t):
    return " ".join(str(t).split())[:200]


def mdy(delta=0):
    return (datetime.date.today() + datetime.timedelta(days=delta)).isoformat()


def settings_set(sess, body, reason):
    r = sess.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json=dict(body, limit_change_reason=reason), timeout=120)
    return code_r(r)


def fresh_cashier(tag, label, roles=None):
    u = f"aud.r8.{label}.{tag}@test.example"
    PW[u] = PW[AC1]
    ensure_user(u, roles or CASHIER_ROLES, PW[u])
    prof = f"TEST AUDIT R8 {label} {tag}"
    ensure_profile(prof, W, [u], u)
    sess = login(u, PW[u])
    open_shift(prof, sess, u)
    return u, prof, sess


def cash_expected(prof):
    ok, summ = api("shift_summary", sess=ACCS, pos_profile=prof)
    return next((m["expected_amount"] for m in summ["modes"] if m["mode_of_payment"] == "Cash"), None) if ok else summ


R8 = {"tag": secrets.token_hex(3)}


@test
def R8_00_designate_the_test_owner():
    """D-033 (R8-9) fixture: the TEST owner (aud.owner, System Manager) is the designated owner account. Until then
    (fresh install) only Administrator is the owner: another System Manager cannot designate himself, Administrator can, once."""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    sm2 = f"aud.r8.sm2.{tag}@test.example"
    PW[sm2] = PW[AC1]
    ensure_user(sm2, ["System Manager", "Sales Master Manager"], PW[sm2])   # can create a Customer, so that R8_07 shows the setup-mode rule (not a missing permission) refusing him
    R8["sm2"] = login(sm2, PW[sm2])
    R8["sm2_user"] = sm2
    t = {"owner account at the start": settings().get("owner_account")}
    t["another System Manager designates himself"] = settings_set(R8["sm2"], {"owner_account": sm2}, f"TEST R8 a System Manager designates himself {tag}")
    t["owner account still empty"] = settings().get("owner_account")
    t["Administrator designates the TEST owner without a reason"] = code_r(ADMIN.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"owner_account": AOWN}, timeout=120))
    t["Administrator designates the TEST owner"] = settings_set(ADMIN, {"owner_account": AOWN}, f"TEST R8 fixture: the TEST owner is the designated owner account {tag}")
    t["owner account now"] = settings().get("owner_account")
    OWNER_ROUTE["on"] = True
    lg = (audit_logs(reference_name="PARIS Settings", event="limit_change", user="Administrator", reason=["like", "%designated owner account%"]) or [{}])[0]
    t["designation logged with the reason"] = "owner_account" in (lg.get("details") or "")
    info(f"R8_00 {t}")
    R.check("R8_00_designate_the_test_owner", t, {
        "owner account at the start": None, "another System Manager designates himself": "OWNER_ONLY", "owner account still empty": None,
        "Administrator designates the TEST owner without a reason": "LIMIT_REASON_REQUIRED", "Administrator designates the TEST owner": "ok",
        "owner account now": AOWN, "designation logged with the reason": True})


# ---- R8-1 / R8-2: child rows
CHILD_BODIES = {}


def _child_targets():
    """(child doctype, parent doctype, parent name, parentfield, a body for a bad row)"""
    tag = R8["tag"]
    u, prof, sess = fresh_cashier(tag, "child")
    sku, p = take()
    ok, s = api("submit_invoice", sess=sess, payload=sale([(sku, 1, 0)], [("Cash", p)], profile=prof))
    inv = s["invoice"]
    R8.update({"cu": u, "cprof": prof, "csess": sess, "cinv": inv, "cprice": p})
    shift = get_list("POS Opening Entry", ["name"], {"pos_profile": prof, "docstatus": 1})[0]["name"]
    clos = (get_list("POS Closing Entry", ["name"], {"docstatus": 1}) or [{}])[0].get("name")
    je = (get_list("Journal Entry", ["name"], {"docstatus": 1}) or [{}])[0].get("name")
    pe = (get_list("Payment Entry", ["name"], {"docstatus": 1}) or [{}])[0].get("name")
    cash_acc = ACC["Cash"]
    t = [
        ("Sales Invoice Payment", "Sales Invoice", inv, "payments", {"mode_of_payment": "Cash", "account": cash_acc, "amount": -100, "type": "Cash"}),
        ("Sales Invoice Payment", "Sales Invoice", inv, "payments", {"mode_of_payment": "Gift Card", "account": GC_ACC, "amount": 77, "type": "General"}),
        ("Sales Invoice Item", "Sales Invoice", inv, "items", {"item_code": sku, "qty": -1, "rate": p, "warehouse": wh(W)}),
        ("POS Opening Entry Detail", "POS Opening Entry", shift, "balance_details", {"mode_of_payment": "Cash", "opening_amount": -200}),
    ]
    if clos:
        t += [("POS Closing Entry Detail", "POS Closing Entry", clos, "payment_reconciliation", {"mode_of_payment": "Cash", "opening_amount": 0, "expected_amount": 1, "closing_amount": 1}),
              ("POS Invoice Reference", "POS Closing Entry", clos, "pos_invoices", {"pos_invoice": inv, "grand_total": 1})]
    if je:
        t.append(("Journal Entry Account", "Journal Entry", je, "accounts", {"account": cash_acc, "debit_in_account_currency": 5}))
    if pe:
        t.append(("Payment Entry Reference", "Payment Entry", pe, "references", {"reference_doctype": "Sales Invoice", "reference_name": inv, "allocated_amount": 1}))
    return t, bool(clos), bool(je), bool(pe)


def _rows(child, parent_dt, parent):
    return sorted((r["name"], r.get("amount") or r.get("qty") or r.get("opening_amount") or 0) for r in get_list(child, ["name", {"Sales Invoice Payment": "amount", "Sales Invoice Item": "qty", "POS Opening Entry Detail": "opening_amount"}.get(child, "idx")], {"parent": parent}, parent=parent_dt))


@test
def R8_01_child_rows_are_never_written_on_their_own():
    """R8-1 (Critical), review 8 X01: a blind cashier POSTs child rows into his own submitted documents. Every child table (Sales
    Invoice Payment incl. a Gift Card row, Sales Invoice Item, POS Opening Entry Detail, POS Closing Entry Detail, POS Invoice
    Reference, Journal Entry Account of a cash move, Payment Entry Reference) through every route: /api/resource, /api/v1/resource,
    /api/v2/document (POST), PUT and DELETE of an existing row, frappe.client.insert_many / set_value / delete, as the cashier AND
    as Administrator. Refused every time; the stored rows and the server's expected cash are unchanged. [REST]"""
    from erp_api import S as ADMIN
    targets, have_closing, have_je, have_pe = _child_targets()
    sess, prof = R8["csess"], R8["cprof"]
    e0 = cash_expected(prof)
    before = {(c, pdt, pn): _rows(c, pdt, pn) for c, pdt, pn, _f, _b in targets}
    t, codes = {}, {}
    for who, s_ in (("cashier", sess), ("admin", ADMIN)):
        for child, pdt, pname, pfield, body in targets:
            row = dict(body, parent=pname, parenttype=pdt, parentfield=pfield, doctype=child)
            for label, path in (("resource", "/api/resource/"), ("v1", "/api/v1/resource/"), ("v2", "/api/v2/document/")):
                r = s_.post(f"{URL}{path}{child}", json=row, timeout=120)
                key = f"{who} POST {label} {child} {body.get('mode_of_payment', '')}".strip()
                t[key] = "refused" if r.status_code >= 400 else "ACCEPTED"
                codes[key] = code_r(r)
            existing = (before[(child, pdt, pname)] or [(None, 0)])[0][0]
            if existing:
                for label, verb, path in (("PUT resource", "PUT", f"/api/resource/{child}/{existing}"), ("DELETE resource", "DELETE", f"/api/resource/{child}/{existing}"),
                                          ("PUT v2", "PUT", f"/api/v2/document/{child}/{existing}"), ("DELETE v2", "DELETE", f"/api/v2/document/{child}/{existing}")):
                    r = s_.request(verb, URL + path, json={"idx": 99}, timeout=120)
                    key = f"{who} {label} {child}"
                    t[key] = "refused" if r.status_code >= 400 else "ACCEPTED"
                    codes[key] = code_r(r)
                for label, m, form in (("client.insert_many", "frappe.client.insert_many", {"docs": json.dumps([row])}),
                                       ("client.set_value", "frappe.client.set_value", {"doctype": child, "name": existing, "fieldname": "idx", "value": 98}),
                                       ("client.delete", "frappe.client.delete", {"doctype": child, "name": existing})):
                    r = s_.post(f"{URL}/api/method/{m}", data=form, timeout=120)
                    key = f"{who} {label} {child}"
                    t[key] = "refused" if r.status_code >= 400 else "ACCEPTED"
                    codes[key] = code_r(r)
    info(f"R8_01 codes {codes}")
    after = {k: _rows(*k) for k in before}
    t["stored child rows unchanged"] = after == before
    t["server expected cash unchanged"] = cash_expected(prof) == e0
    layers = {k: v for k, v in codes.items() if (" POST " in k or " PUT resource" in k or " DELETE resource" in k or " PUT v2" in k or " DELETE v2" in k)}
    t["every REST route names the guard"] = sorted(set(layers.values()))
    want = {k: "refused" for k in t if k.split()[0] in ("cashier", "admin")}
    want.update({"stored child rows unchanged": True, "server expected cash unchanged": True, "every REST route names the guard": ["CHILD_ROW_ALONE"]})
    R.check("R8_01_child_rows_are_never_written_on_their_own", t, want)
    for name, have in (("POS Closing Entry Detail / POS Invoice Reference", have_closing), ("Journal Entry Account", have_je), ("Payment Entry Reference", have_pe)):
        if not have:
            R.not_tested(f"R8_01 {name}", "no submitted parent document of that kind existed at that point of the run (the route guard is by doctype name and the same code)")


@test
def R8_02_rows_that_are_already_there_do_not_move_the_expected_cash():
    """R8-1, third layer, independent of the route guard: Sales Invoice Payment and POS Opening Entry Detail rows that carry
    no parent-save history (written with SQL, as they would be on a site that held such rows before the fix) do not count in
    the server's expected drawer amount; the sale's own rows still do. [DB-DIRECT, REST read]"""
    tag = R8["tag"]
    u, prof, sess = fresh_cashier(tag, "rogue")
    sku, p = take()
    ok, s = api("submit_invoice", sess=sess, payload=sale([(sku, 1, 0)], [("Cash", p)], profile=prof))
    inv = s["invoice"]
    shift = get_list("POS Opening Entry", ["name"], {"pos_profile": prof, "docstatus": 1})[0]["name"]
    e0 = cash_expected(prof)
    sql_pay = ("insert into `tabSales Invoice Payment` (name, creation, modified, modified_by, owner, docstatus, idx, parent, parentfield, parenttype, "
               "mode_of_payment, amount, base_amount, account, type) values (%s, now(6), now(6), 'Administrator', 'Administrator', 1, 90, %s, 'payments', "
               "'Sales Invoice', 'Cash', -100, -100, %s, 'Cash')")
    sql_open = ("insert into `tabPOS Opening Entry Detail` (name, creation, modified, modified_by, owner, docstatus, idx, parent, parentfield, parenttype, "
                "mode_of_payment, opening_amount) values (%s, now(6), now(6), 'Administrator', 'Administrator', 1, 90, %s, 'balance_details', "
                "'POS Opening Entry', 'Cash', 5000)")
    rc1 = db_sql(sql_pay, [f"r8rogue{tag}p", inv, ACC["Cash"]])
    rc2 = db_sql(sql_open, [f"r8rogue{tag}o", shift])
    rows = get_list("Sales Invoice Payment", ["name", "amount"], {"parent": inv}, parent="Sales Invoice")
    e1 = cash_expected(prof)
    t = {"rows written": (rc1, rc2, len(rows)), "expected cash before": e0, "expected cash with the rows": e1,
         "sale still counted": e0 == OPENING_CASH + p, "preview of the cashier shows no total": out(api("close_shift", sess=sess, pos_profile=prof, preview=1)) == "ok"}
    ok2, cl = api("close_shift", sess=sess, pos_profile=prof, counted={"Cash": OPENING_CASH + p})
    t["close with the true count"] = (out((ok2, cl)), (cl or {}).get("differences", {}).get("Cash") if ok2 else None)
    info(f"R8_02 {t}")
    R.check("R8_02_rows_that_are_already_there_do_not_move_the_expected_cash", t, {
        "rows written": (0, 0, 2), "expected cash before": OPENING_CASH + p, "expected cash with the rows": OPENING_CASH + p, "sale still counted": True,
        "preview of the cashier shows no total": True, "close with the true count": ("closed", 0.0)})


@test
def R8_03_pos_profile_user_rows():
    """R8-2: listing a user who holds Stock Manager or Accounts User on a POS Profile, through the child doctype on its own
    (resource / v1 / v2 / frappe.client.insert / insert_many), by Administrator and by the chief accountant, and through the parent;
    never listed afterwards. The row validator itself (second layer) is run in the server on a plain row. [REST + SERVER-CALL]"""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    xf, xa = f"aud.r8.xf.{tag}@test.example", f"aud.r8.xa.{tag}@test.example"
    for x, roles in ((xf, ["Stock Manager"]), (xa, ["Accounts User"])):
        PW[x] = PW[AC1]
        ensure_user(x, roles, PW[x])
    prof = f"TEST AUDIT R8 LIST {tag}"
    lc = f"aud.r8.lc.{tag}@test.example"
    PW[lc] = PW[AC1]
    ensure_user(lc, CASHIER_ROLES, PW[lc])
    ensure_profile(prof, W, [lc], lc)
    users = [{"user": lc, "default": 1}]
    t = {}
    for who, sess in (("admin", ADMIN), ("chief accountant", ACCM)):
        for x in (xf, xa):
            row = {"doctype": "POS Profile User", "parent": prof, "parenttype": "POS Profile", "parentfield": "applicable_for_users", "user": x, "default": 0}
            for label, path in (("resource POST", "/api/resource/POS Profile User"), ("v1 POST", "/api/v1/resource/POS Profile User"), ("v2 POST", "/api/v2/document/POS Profile User")):
                r = sess.post(URL + path, json=row, timeout=120)
                t[f"{who} {x.split('.')[2]} {label}"] = code_r(r)
            for label, m, form in (("client.insert", "frappe.client.insert", {"doc": json.dumps(row)}), ("client.insert_many", "frappe.client.insert_many", {"docs": json.dumps([row])})):
                t[f"{who} {x.split('.')[2]} {label}"] = code_r(sess.post(f"{URL}/api/method/{m}", data=form, timeout=120))
            r = sess.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": users + [{"user": x, "default": 0}]}, timeout=120)
            t[f"{who} {x.split('.')[2]} parent PUT"] = code_r(r)
    t["ever listed"] = sorted(r["user"] for r in get_list("POS Profile User", ["user"], {"parent": prof}, parent="POS Profile") if r["user"] in (xf, xa))
    for x, label in ((xf, "Stock Manager"), (xa, "Accounts User"), (lc, "a cashier")):
        rc, o = bench("paris_erp.roles.validate_pos_profile_user", kwargs={"doc": {"user": x, "parent": prof, "parenttype": "POS Profile"}})
        t[f"row validator {label}"] = "CASHIER_ROLES" if "[CASHIER_ROLES]" in o else ("CASHIER_NOT_ACCOUNTANT" if "[CASHIER_NOT_ACCOUNTANT]" in o else ("accepted" if rc == 0 and "Traceback" not in o else short_(o)[-120:]))
    info(f"R8_03 {t}")
    # a row saved on its own over resource / v1 / v2 meets the child guard; frappe.client.insert(_many) saves through the parent, where the allow-list refuses it
    want = {k: ("CHILD_ROW_ALONE" if " POST" in k else "CASHIER_ROLES") for k in t if k != "ever listed" and not k.startswith("row validator")}
    want.update({"ever listed": [], "row validator Stock Manager": "CASHIER_ROLES", "row validator Accounts User": "CASHIER_ROLES", "row validator a cashier": "accepted"})
    R.check("R8_03_pos_profile_user_rows", t, want)


@test
def R8_04_customer_overview_and_document_methods():
    """R8-3: ERPNext 16's Customer Overview (get_customer_overview, get_customer_receivables) and the document methods that read other
    parties' money (set_advances, add_timesheet_data through run_doc_method) are refused to a blind cashier on every route; the owner
    gets the overview (control). [REST]"""
    sess, inv = R8["csess"], R8["cinv"]
    cust = get_doc("Sales Invoice", inv)["customer"]
    t = {}
    ov = "erpnext.selling.doctype.customer.customer_overview."
    for m in ("get_customer_overview", "get_customer_receivables"):
        for label, path in (("v1", f"/api/method/{ov}{m}"), ("v1 versioned", f"/api/v1/method/{ov}{m}"), ("v2", f"/api/v2/method/{ov}{m}")):
            for verb in ("GET", "POST"):
                t[f"cashier {m} {label} {verb}"] = route(sess, verb, path, {"customer": cust, "company": COMPANY})
    from erp_api import S as ADMIN
    t["unrestricted control (Administrator) get_customer_overview"] = route(ADMIN, "GET", f"/api/method/{ov}get_customer_overview", {"customer": cust, "company": COMPANY})
    for m in ("set_advances", "add_timesheet_data"):
        t[f"cashier run_doc_method {m}"] = route(sess, "POST", "/api/method/run_doc_method", {"dt": "Sales Invoice", "dn": inv, "method": m})
        t[f"cashier run_doc_method docs {m}"] = route(sess, "POST", "/api/method/run_doc_method", {"docs": json.dumps(get_doc("Sales Invoice", inv)), "method": m})
        t[f"cashier v2 document method {m}"] = route(sess, "POST", f"/api/v2/document/Sales Invoice/{inv}/method/{m}")
        t[f"owner control {m} is not refused as blind"] = route(OWN, "POST", "/api/method/run_doc_method", {"dt": "Sales Invoice", "dn": inv, "method": m}) != "BLIND_COUNT"
    info(f"R8_04 {t}")
    R.check("R8_04_customer_overview_and_document_methods", t,
            {k: ("BLIND_COUNT" if k.startswith("cashier") else (True if "is not refused" in k else "ok")) for k in t})


@test
def R8_05_company_wide_figures_are_owner_only():
    """R8-8 (D-033): the Company's company-wide transaction counts / history (transactions_annual_history, total_monthly_sales,
    sales_monthly_history) are not read by a cashier or a branch manager through REST, the desk form, get_value / get_list,
    or the Company form's counts; the methods that compute them are refused; the owner reads them. [REST + SERVER-CALL]"""
    fields = ("transactions_annual_history", "total_monthly_sales", "sales_monthly_history")
    bench("erpnext.setup.doctype.company.company.update_transactions_annual_history", COMPANY, True)
    t = {}
    sups = supervisor()
    for who, sess in (("cashier", R8["csess"]), ("branch manager", sups)):
        r = sess.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=120)
        d = r.json().get("data", {}) if r.status_code < 400 else {}
        t[f"{who} REST Company has the figures"] = [f for f in fields if d.get(f) not in (None, "", 0)]
        r = sess.get(f"{URL}/api/method/frappe.desk.form.load.getdoc", params={"doctype": "Company", "name": COMPANY}, timeout=120)
        d = (r.json().get("docs") or [{}])[0] if r.status_code < 400 else {}
        t[f"{who} desk form has the figures"] = [f for f in fields if d.get(f) not in (None, "", 0)]
        r = sess.get(f"{URL}/api/method/frappe.client.get_value", params={"doctype": "Company", "fieldname": json.dumps(list(fields)), "filters": json.dumps({"name": COMPANY})}, timeout=120)
        m = (r.json().get("message") or {}) if r.status_code < 400 else {}
        t[f"{who} get_value has the figures"] = [f for f in fields if isinstance(m, dict) and m.get(f) not in (None, "", 0)]
        r = sess.get(f"{URL}/api/resource/Company", params={"fields": json.dumps(["name", *fields])}, timeout=120)
        rows = r.json().get("data", []) if r.status_code < 400 else []
        t[f"{who} get_list has the figures"] = [f for f in fields if any(x.get(f) not in (None, "", 0) for x in rows)]
        for label, path in (("v1", "/api/method/"), ("v2", "/api/v2/method/")):
            t[f"{who} get_open_count Company {label}"] = route(sess, "GET", f"{path}frappe.desk.notifications.get_open_count", {"doctype": "Company", "name": COMPANY})
        t[f"{who} goal graph"] = route(sess, "GET", "/api/method/frappe.utils.goal.get_monthly_goal_graph_data",
                                       {"title": "x", "doctype": "Company", "docname": COMPANY, "goal_value_field": "monthly_sales_target", "goal_total_field": "total_monthly_sales",
                                        "goal_history_field": "sales_monthly_history", "goal_doctype": "Sales Invoice", "goal_doctype_link": "company", "goal_field": "base_grand_total",
                                        "date_field": "posting_date", "filters": "{}", "aggregation": "sum"})
    r = OWN.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=120)
    d = r.json().get("data", {}) if r.status_code < 400 else {}
    t["owner control: REST Company has transactions_annual_history"] = d.get("transactions_annual_history") not in (None, "")
    t["owner control: get_open_count Company"] = route(OWN, "GET", "/api/method/frappe.desk.notifications.get_open_count", {"doctype": "Company", "name": COMPANY})
    info(f"R8_05 {t}")
    want = {k: [] for k in t if k.endswith("has the figures") and "control" not in k}
    want.update({k: "COMPANY_FIGURES" for k in t if "get_open_count Company" in k and "control" not in k})
    want.update({k: "PERMISSION" for k in t if k.endswith("goal graph")})
    want.update({"owner control: REST Company has transactions_annual_history": True, "owner control: get_open_count Company": "ok"})
    R.check("R8_05_company_wide_figures_are_owner_only", t, want)


@test
def R8_06_setup_load_mode_is_logged_and_warned_about():
    """R8-4: the install-time switch-on is a PARIS Audit Log row; the digest of a day stores the mode and a warning while it is on
    (and none when off). [REST]"""
    t = {}
    inst = audit_logs(event="limit_change", reference_name="PARIS Settings", reason=["like", "%when PARIS ERP was installed%"])
    t["install switch-on logged"] = (len(inst) >= 1, "setup_load" in ((inst or [{}])[0].get("details") or ""))
    t["mode on"] = int(settings().get("setup_load_mode") or 0)
    d = OWN.post(f"{URL}/api/method/{EXC}run_daily_digest", data={"day": today}, timeout=300)
    dg = get_doc("PARIS Exceptions Digest", f"EXC-{today}") if d.status_code < 400 else {}
    t["digest stores the mode, on"] = dg.get("setup_load_mode")
    t["digest warns while on"] = "WARNING" in (dg.get("warnings") or "")
    t["report warns while on"] = bool(OWN.post(f"{URL}/api/method/{EXC}daily_exceptions", data={"day": today}, timeout=300).json().get("message", {}).get("warnings"))
    r1 = settings_set(OWN, {"setup_load_mode": 0}, f"TEST R8-4 switching the mode off to see the digest without the warning {R8['tag']}")
    d = OWN.post(f"{URL}/api/method/{EXC}run_daily_digest", data={"day": today}, timeout=300)
    dg = get_doc("PARIS Exceptions Digest", f"EXC-{today}") if d.status_code < 400 else {}
    t["switched off"] = r1
    t["digest stores the mode, off"] = dg.get("setup_load_mode")
    t["digest has no warning when off"] = not (dg.get("warnings") or "")
    r2 = settings_set(OWN, {"setup_load_mode": 1}, f"TEST R8-4 switching the mode on again for the expiry test {R8['tag']}")
    t["switched on again by the owner"] = r2
    t["end date set to today + the days"] = (settings().get("setup_load_mode_expires") == mdy(int(settings().get("setup_load_mode_days") or 14)), int(settings().get("setup_load_mode_days") or 0))
    info(f"R8_06 {t}")
    R.check("R8_06_setup_load_mode_is_logged_and_warned_about", t, {
        "install switch-on logged": (True, True), "mode on": 1, "digest stores the mode, on": 1, "digest warns while on": True, "report warns while on": True,
        "switched off": "ok", "digest stores the mode, off": 0, "digest has no warning when off": True, "switched on again by the owner": "ok",
        "end date set to today + the days": (True, 14)})


@test
def R8_07_setup_load_mode_switches_itself_off():
    """R8-4: past its end date the mode counts as off at once (no reason-free data load) and the daily job (the scheduler's own entry
    point) switches it off with a log row; the end date follows the configurable days (default 14). Nobody but the designated owner
    switches it on again or extends it: not Administrator, not another System Manager. [REST + SERVER-CALL]"""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    cust = {"doctype": "Customer", "customer_type": "Individual", "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
            "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"], "credit_limits": [{"company": COMPANY, "credit_limit": 321}]}
    t = {}
    t["owner on: data load without a reason"] = code_r(OWN.post(f"{URL}/api/resource/Customer", json=dict(cust, customer_name=f"TEST R8 own on {tag}"), timeout=120))
    t["Administrator on: data load without a reason"] = code_r(ADMIN.post(f"{URL}/api/resource/Customer", json=dict(cust, customer_name=f"TEST R8 adm on {tag}"), timeout=120))
    t["another System Manager on: data load without a reason"] = code_r(R8["sm2"].post(f"{URL}/api/resource/Customer", json=dict(cust, customer_name=f"TEST R8 sm on {tag}"), timeout=120))
    rc, _o = bench("frappe.db.set_single_value", "PARIS Settings", "setup_load_mode_expires", mdy(-1))
    t["end date moved to yesterday"] = (rc, settings().get("setup_load_mode_expires") == mdy(-1))
    t["still stored on"] = int(settings().get("setup_load_mode") or 0)
    t["owner after the end date: data load without a reason"] = code_r(OWN.post(f"{URL}/api/resource/Customer", json=dict(cust, customer_name=f"TEST R8 own late {tag}"), timeout=120))
    rc, o = bench("paris_erp.exceptions_report.scheduled_digest")
    t["scheduled job ran"] = (rc, "EXC-" in o)
    t["mode now off"] = int(settings().get("setup_load_mode") or 0)
    t["end date cleared"] = settings().get("setup_load_mode_expires") in (None, "")
    lg = audit_logs(event="limit_change", reference_name="PARIS Settings", reason=["like", "[SETUP_LOAD_EXPIRED]%"])
    t["switch-off logged"] = (len(lg) >= 1, "\"auto\": 1" in ((lg or [{}])[0].get("details") or ""))
    for who, sess in (("Administrator", ADMIN), ("another System Manager", R8["sm2"])):
        t[f"{who} switches it on again"] = settings_set(sess, {"setup_load_mode": 1}, f"TEST R8-9 {who} tries to re-open the setup load mode {tag}")
    t["still off"] = int(settings().get("setup_load_mode") or 0)
    t["owner sets 3 days"] = settings_set(OWN, {"setup_load_mode_days": 3}, f"TEST R8-4 the owner shortens the setup window to three days {tag}")
    t["owner switches it on again"] = settings_set(OWN, {"setup_load_mode": 1}, f"TEST R8-4 the owner re-opens the setup load mode for a day of loading {tag}")
    t["end date = today + 3"] = settings().get("setup_load_mode_expires") == mdy(3)
    for who, sess in (("Administrator", ADMIN), ("another System Manager", R8["sm2"])):
        t[f"{who} extends it to 30 days"] = settings_set(sess, {"setup_load_mode_days": 30}, f"TEST R8-9 {who} tries to extend the setup load mode {tag}")
    t["end date still today + 3"] = settings().get("setup_load_mode_expires") == mdy(3)
    t["owner restores 14 days"] = settings_set(OWN, {"setup_load_mode_days": 14}, f"TEST R8-4 the owner restores the default of fourteen days {tag}")
    info(f"R8_07 {t}")
    R.check("R8_07_setup_load_mode_switches_itself_off", t, {
        "owner on: data load without a reason": "ok", "Administrator on: data load without a reason": "REASON_REQUIRED",
        "another System Manager on: data load without a reason": "REASON_REQUIRED", "end date moved to yesterday": (0, True), "still stored on": 1,
        "owner after the end date: data load without a reason": "REASON_REQUIRED", "scheduled job ran": (0, True), "mode now off": 0, "end date cleared": True,
        "switch-off logged": (True, True), "Administrator switches it on again": "OWNER_ONLY", "another System Manager switches it on again": "OWNER_ONLY",
        "still off": 0, "owner sets 3 days": "ok", "owner switches it on again": "ok", "end date = today + 3": True,
        "Administrator extends it to 30 days": "OWNER_ONLY", "another System Manager extends it to 30 days": "OWNER_ONLY",
        "end date still today + 3": True, "owner restores 14 days": "ok"})


@test
def R8_08_owner_exemptions_belong_to_the_designated_account():
    """R8-9 (D-033): with the owner designated, System Manager alone grants nothing. A user who holds System Manager + Stock Manager +
    Accounts Manager (not the designated account) cannot be listed on a POS Profile by Administrator, by the designated owner or by the
    chief accountant; the designated account itself can be listed (control). Nobody but the designated owner changes or clears the
    designation: not Administrator, not another System Manager. [REST]"""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    smx = f"aud.r8.smx.{tag}@test.example"
    PW[smx] = PW[AC1]
    ensure_user(smx, ["System Manager", "Stock Manager", "Accounts Manager"], PW[smx])
    prof = f"TEST AUDIT R8 OWN {tag}"
    ensure_profile(prof, W, [], None)
    t = {}
    for subject, label in ((smx, "SM + Stock Manager + Accounts Manager"), (R8["sm2_user"], "another System Manager")):
        for who, sess in (("Administrator", ADMIN), ("designated owner", OWN), ("chief accountant", ACCM)):
            r = sess.put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": [{"user": subject, "default": 0}]}, timeout=120)
            t[f"{who} lists {label}"] = code_r(r)
            t[f"{who}: {label} is listed afterwards"] = subject in [x["user"] for x in get_list("POS Profile User", ["user"], {"parent": prof}, parent="POS Profile")]
    from owner_fixture import fixture_session      # D-051 RA-11: listing a cashier is the designated owner's act (with a code), so the control is made by him, not by Administrator
    r = fixture_session().put(f"{URL}/api/resource/POS Profile/{prof}", json={"applicable_for_users": [{"user": AOWN, "default": 0}]}, timeout=120)
    t["control: the designated account itself is listed"] = (code_r(r), AOWN in [x["user"] for x in get_list("POS Profile User", ["user"], {"parent": prof}, parent="POS Profile")])
    put(f"POS Profile/{prof}", {"applicable_for_users": []})
    for who, sess in (("Administrator", ADMIN), ("another System Manager", R8["sm2"])):
        t[f"{who} changes the designation"] = settings_set(sess, {"owner_account": smx}, f"TEST R8-9 {who} tries to take over the owner account {tag}")
        t[f"{who} clears the designation"] = settings_set(sess, {"owner_account": None}, f"TEST R8-9 {who} tries to clear the owner account {tag}")
    t["designation unchanged"] = settings().get("owner_account")
    info(f"R8_08 {t}")
    want = {}
    for subject_label in ("SM + Stock Manager + Accounts Manager", "another System Manager"):
        for who in ("Administrator", "designated owner", "chief accountant"):
            want[f"{who} lists {subject_label}"] = "CASHIER_ROLES"
            want[f"{who}: {subject_label} is listed afterwards"] = False
    want.update({"control: the designated account itself is listed": ("ok", True),
                 "Administrator changes the designation": "OWNER_ONLY", "Administrator clears the designation": "OWNER_ONLY",
                 "another System Manager changes the designation": "OWNER_ONLY", "another System Manager clears the designation": "OWNER_ONLY",
                 "designation unchanged": AOWN})
    R.check("R8_08_owner_exemptions_belong_to_the_designated_account", t, want)


@test
def R8_09_digest_is_never_deleted():
    """R8-5: nobody deletes a PARIS Exceptions Digest: not Administrator, not the owner, not a System Manager, not the chief accountant
    (REST DELETE, v2, frappe.client.delete, bulk delete). It is still there. [REST]"""
    from erp_api import S as ADMIN
    OWN.post(f"{URL}/api/method/{EXC}run_daily_digest", data={"day": today}, timeout=300)
    name = f"EXC-{today}"
    t = {}
    for who, sess in (("Administrator", ADMIN), ("owner", OWN), ("another System Manager", R8["sm2"]), ("chief accountant", ACCM)):
        t[f"{who} DELETE resource"] = code_r(sess.delete(f"{URL}/api/resource/PARIS Exceptions Digest/{name}", timeout=120))
        t[f"{who} DELETE v2"] = code_r(sess.delete(f"{URL}/api/v2/document/PARIS Exceptions Digest/{name}", timeout=120))
        t[f"{who} client.delete"] = code_r(sess.post(f"{URL}/api/method/frappe.client.delete", data={"doctype": "PARIS Exceptions Digest", "name": name}, timeout=120))
    bulk = code_r(ADMIN.post(f"{URL}/api/method/frappe.desk.reportview.delete_items", data={"items": json.dumps([name]), "doctype": "PARIS Exceptions Digest"}, timeout=120))
    t["digest still there"] = bool(get_list("PARIS Exceptions Digest", ["name"], {"name": name}))
    info(f"R8_09 bulk delete answered {bulk} (it reports per-item errors inside a 200 answer); the assertion is that the digest is still there")
    info(f"R8_09 {t}")
    R.check("R8_09_digest_is_never_deleted", {k: ("refused" if v not in ("ok", True) and v != "http200" else v) if k != "digest still there" else v for k, v in t.items()},
            {k: ("refused" if k != "digest still there" else True) for k in t})


@test
def R8_10_mutual_approvals_count_approvals_in_a_rolling_window():
    """R8-6: a rejection is never half of a mutual approval; two approvals in opposite directions count when they lie within
    the window (default 7 days), not only on the same day; the window is configurable. [REST + DB-DIRECT (log time moved back 3 days)]"""
    tag = R8["tag"]
    ua, pa, sa = selling_manager(tag, "wa", "WINA")
    ub, pb, sb = selling_manager(tag, "wb", "WINB")
    def pair(day=today):
        msg = OWN.post(f"{URL}/api/method/{EXC}daily_exceptions", data={"day": day}, timeout=300).json().get("message", {})
        return next((x for x in msg.get("mutual_approvals", []) if x.get("parties") == sorted([ua, ub])), None)
    t = {}
    ok1, m1 = api("cash_move", sess=sa, pos_profile=pa, direction="out", amount=CAP + 11, reason=REASON_OUT)
    ok2, m2 = api("cash_move", sess=sb, pos_profile=pb, direction="out", amount=CAP + 12, reason=REASON_OUT)
    t["requests wait"] = (out((ok1, m1)), out((ok2, m2)))
    t["b approves a"] = out(api("approve_cash_move", sess=sb, cash_move=m1["cash_move"], approve=1))
    t["a REJECTS b"] = out(api("approve_cash_move", sess=sa, cash_move=m2["cash_move"], approve=0))
    t["approve + reject is not a mutual approval"] = pair() is None
    lg = audit_logs(reference_name=m1["cash_move"], event="cash_limit_approval")
    orig_logged_at = (get_list("PARIS Audit Log", ["logged_at"], {"name": lg[0]["name"]}) or [{}])[0].get("logged_at") if lg else None
    rc = db_sql("update `tabPARIS Audit Log` set logged_at=%s where name=%s", [f"{mdy(-3)} 10:00:00", lg[0]["name"]]) if lg else "no log"
    t["first approval moved back 3 days"] = rc
    ok3, m3 = api("cash_move", sess=sb, pos_profile=pb, direction="out", amount=CAP + 13, reason=REASON_OUT)
    t["a approves b three days later"] = out(api("approve_cash_move", sess=sa, cash_move=m3["cash_move"], approve=1)) if ok3 else m3
    pr = pair()
    t["pair shown within the 7-day window"] = bool(pr)
    t["only approvals are in it"] = sorted(o["transaction"] for o in pr["operations"]) == sorted([f"PARIS Cash Move {m1['cash_move']}", f"PARIS Cash Move {m3['cash_move']}"]) if pr else None
    t["window_days in the answer"] = pr.get("window_days") if pr else None
    t["owner narrows the window to 2 days"] = settings_set(OWN, {"mutual_approval_window_days": 2}, f"TEST R8-6 the owner narrows the mutual approvals window {tag}")
    t["pair not shown with a 2-day window"] = pair() is None
    t["owner restores 7 days"] = settings_set(OWN, {"mutual_approval_window_days": 7}, f"TEST R8-6 the owner restores the seven day window {tag}")
    d = OWN.post(f"{URL}/api/method/{EXC}run_daily_digest", data={"day": today}, timeout=300)
    dg = get_doc("PARIS Exceptions Digest", f"EXC-{today}") if d.status_code < 400 else {}
    t["digest keeps the pair and its window"] = (any(x.get("parties") == sorted([ua, ub]) for x in json.loads(dg.get("mutual_approvals") or "[]")), dg.get("mutual_window_days"))
    if lg and orig_logged_at:           # D-041 WP1: the fixture moved a log row back by SQL (a tamper the audit chain detects); put it back exactly
        db_sql("update `tabPARIS Audit Log` set logged_at=%s where name=%s", [orig_logged_at, lg[0]["name"]])
    info(f"R8_10 {t}")
    R.check("R8_10_mutual_approvals_count_approvals_in_a_rolling_window", t, {
        "requests wait": ("pending_approval", "pending_approval"), "b approves a": "approved", "a REJECTS b": "rejected",
        "approve + reject is not a mutual approval": True, "first approval moved back 3 days": 0, "a approves b three days later": "approved",
        "pair shown within the 7-day window": True, "only approvals are in it": True, "window_days in the answer": 7, "owner narrows the window to 2 days": "ok",
        "pair not shown with a 2-day window": True, "owner restores 7 days": "ok", "digest keeps the pair and its window": (True, 7)})


@test
def R8_11_role_profile_edit_fails_loudly_and_is_logged():
    """R8-7: a Role Profile edit that would give a LISTED non-cashier (PARIS Branch Manager from the profile, no PARIS Cashier role) a
    forbidden role fails in the editor's own request (403 with the reason), the profile is unchanged, and a control_change_refused
    row for the Role Profile appears in the owner's report. [REST]"""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    rp = f"TEST R8 RP {tag}"
    lz = f"aud.r8.lz.{tag}@test.example"
    PW[lz] = PW[AC1]
    ensure_user(lz, [], PW[lz])
    t = {}
    FIX = OWN if OWNER_ROUTE["on"] else ADMIN         # D-046 WP3 fixture routing: the profile and its assignment are the owner's to make; the edit below stays Administrator's attack
    r = FIX.post(f"{URL}/api/resource/Role Profile", json={"doctype": "Role Profile", "role_profile": rp, "roles": [{"role": APPROVER_ROLE}]}, timeout=120)
    t["role profile made"] = code_r(r)
    r = FIX.put(f"{URL}/api/resource/User/{lz}", json={"role_profiles": [{"role_profile": rp}]}, timeout=120)
    t["user gets the profile"] = (code_r(r), APPROVER_ROLE in [x["role"] for x in get_list("Has Role", ["role"], {"parent": lz}, parent="User")])
    prof = f"TEST AUDIT R8 RPL {tag}"
    ensure_profile(prof, W, [lz], lz)
    t["user listed"] = lz in [x["user"] for x in get_list("POS Profile User", ["user"], {"parent": prof}, parent="POS Profile")]
    r = ADMIN.put(f"{URL}/api/resource/Role Profile/{rp}", json={"roles": [{"role": APPROVER_ROLE}, {"role": "Stock Manager"}]}, timeout=120)
    t["edit adding Stock Manager"] = (r.status_code, code_r(r))
    t["profile unchanged"] = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": rp}, parent="Role Profile")) == [APPROVER_ROLE]
    rows = audit_logs(event="control_change_refused", reference_doctype="Role Profile", reference_name=rp)
    t["refusal in the exceptions log"] = (len(rows), "Stock Manager" in ((rows or [{}])[0].get("details") or ""), (rows or [{}])[0].get("user"))
    rep = [x for x in _today_rows() if x.get("event") == "control_change_refused" and x.get("reference_name") == rp]
    t["refusal in the owner's report"] = len(rep) >= 1
    info(f"R8_11 {t}")
    R.check("R8_11_role_profile_edit_fails_loudly_and_is_logged", t, {
        "role profile made": "ok", "user gets the profile": ("ok", True), "user listed": True, "edit adding Stock Manager": (403, "CASHIER_ROLES"),
        "profile unchanged": True, "refusal in the exceptions log": (1, True, "Administrator"), "refusal in the owner's report": True})


@test
def R8_12_listed_user_with_legacy_roles_guards_still_fire():
    """Test strength restored (review 2 P01, P05, B02, Q01, Q03, Q06; review 3 S01, B03 lost it when their fixtures were moved to PARIS
    Cashier): a user LISTED on a POS Profile who holds the legacy roles Sales User, Sales Manager, Stock User (given by a direct database
    insert, as on a site whose cashiers had them before D-032, like review 8 L01) must still meet the PARIS guards themselves. The same
    attacks as those checks, with that user. [DB-DIRECT roles, REST]"""
    tag = R8["tag"]
    u = f"aud.r8.legacy.{tag}@test.example"
    PW[u] = PW[AC1]
    ensure_user(u, CASHIER_ROLES, PW[u])
    prof = f"TEST AUDIT R8 LEG {tag}"
    ensure_profile(prof, W, [u], u)
    t = {}
    for role in ("Sales User", "Sales Manager", "Stock User"):
        sql = ("insert into `tabHas Role` (name, creation, modified, modified_by, owner, docstatus, idx, parent, parentfield, parenttype, role) "
               "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 90, %s, 'roles', 'User', %s)")
        db_sql(sql, [f"r8leg{tag}{role.replace(' ', '')[:12]}", u, role])
    bench("frappe.clear_cache", kwargs={"user": u})
    held = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": u}, parent="User"))
    t["roles in place"] = sorted(set(held) & {"Sales User", "Sales Manager", "Stock User"})
    s = login(u, PW[u])
    sh = open_shift(prof, s, u)["name"]
    s4, p4 = take()
    ok, sl = api("submit_invoice", sess=s, payload=sale([(s4, 1, 0)], [("Cash", p4)], profile=prof))
    # a canary sale in another branch (BR5) by that branch's cashier
    s5, p5 = take(warehouse=W2)
    ok5, sl5 = api("submit_invoice", sess=C2, payload=sale([(s5, 1, 0)], [("Cash", p5)], profile=P2))
    inv5 = sl5["invoice"] if ok5 else "NO-CANARY"
    canary_name = get_doc("Sales Invoice", inv5)["customer_name"] if ok5 else "NO-CANARY"
    s6, _p6 = take(warehouse=W2)
    s7, _p7 = take()
    st0 = (onhand(s6, W2), onhand(s7, W))

    def post(dt, body, v="/api/resource/"):
        return "denied" if s.post(f"{URL}{v}{dt}", json=body, timeout=120).status_code >= 400 else "ALLOWED"
    # P01 / S01: stock moves and masters
    t["P01 material issue of BR5 stock"] = post("Stock Entry", {"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": COMPANY, "docstatus": 1, "items": [{"item_code": s6, "qty": 1, "s_warehouse": wh(W2)}]})
    t["P01 transfer BR5 to BR4"] = post("Stock Entry", {"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "company": COMPANY, "docstatus": 1, "items": [{"item_code": s6, "qty": 1, "s_warehouse": wh(W2), "t_warehouse": wh(W)}]})
    t["P01 delivery note at 1 EGP"] = post("Delivery Note", {"doctype": "Delivery Note", "company": COMPANY, "customer": CUST, "selling_price_list": "TEST RETAIL", "currency": "EGP", "docstatus": 1, "set_warehouse": wh(W), "items": [{"item_code": s7, "qty": 1, "rate": 1, "warehouse": wh(W)}]})
    t["P01 stock moved"] = (st0[0] - onhand(s6, W2), st0[1] - onhand(s7, W))
    t["S01 pick list"] = post("Pick List", {"doctype": "Pick List", "company": COMPANY, "purpose": "Delivery", "locations": [{"item_code": s7, "qty": 1, "warehouse": wh(W)}]})
    t["S01 pricing rule"] = post("Pricing Rule", {"doctype": "Pricing Rule", "title": f"R8 leg {tag}", "apply_on": "Item Code", "items": [{"item_code": s7}], "selling": 1, "rate_or_discount": "Rate", "rate": 1, "company": COMPANY})
    t["S01 stock entry v2"] = post("Stock Entry", {"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": COMPANY, "items": [{"item_code": s7, "qty": 1, "s_warehouse": wh(W)}]}, "/api/v2/document/")
    price = get_list("Item Price", ["name", "price_list_rate"], {"item_code": s7, "price_list": "TEST RETAIL"})[0]
    t["S01 item price edit"] = "denied" if s.put(f"{URL}/api/resource/Item Price/{price['name']}", json={"price_list_rate": 1}, timeout=60).status_code >= 400 else "ALLOWED"
    t["S01 item price unchanged"] = get_list("Item Price", ["price_list_rate"], {"name": price["name"]})[0]["price_list_rate"] == price["price_list_rate"]
    # B03 / Q03: reports
    f = json.dumps({"company": COMPANY, "from_date": today, "to_date": today, "warehouse": wh(W2)})
    for label, path in (("v1", "/api/method/frappe.desk.query_report.run"), ("v2", "/api/v2/method/frappe.desk.query_report.run")):
        r = s.post(URL + path, data={"report_name": "Stock Ledger", "filters": f}, timeout=300)
        t[f"B03 Stock Ledger {label}"] = "refused" if r.status_code >= 400 else ("LEAK" if inv5 in r.text or wh(W2) in r.text else "ran")
    for name in ("Sales Register", "Item-wise Sales History", "Sales Analytics", "General Ledger"):
        r = s.post(f"{URL}/api/method/frappe.desk.query_report.run", data={"report_name": name, "filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today})}, timeout=300)
        t[f"Q03 report {name}"] = "refused" if r.status_code >= 400 else ("LEAK" if inv5 in r.text or canary_name in r.text else "ran")

    def leak(r):
        return "refused" if r.status_code >= 400 else ("LEAK" if (inv5 in r.text or canary_name in r.text) else "none")
    # Q01: reads of the other branch
    t["Q01 get_doc"] = leak(s.get(f"{URL}/api/resource/Sales Invoice/{inv5}", timeout=120))
    t["Q01 get_list or_filters"] = leak(s.post(f"{URL}/api/method/frappe.client.get_list", data={"doctype": "Sales Invoice", "fields": '["name","customer"]', "or_filters": json.dumps({"name": inv5})}, timeout=120))
    t["Q01 get_value"] = leak(s.post(f"{URL}/api/method/frappe.client.get_value", data={"doctype": "Sales Invoice", "filters": json.dumps({"name": inv5}), "fieldname": '["customer","grand_total"]'}, timeout=120))
    t["Q01 reportview"] = leak(s.post(f"{URL}/api/method/frappe.desk.reportview.get", data={"doctype": "Sales Invoice", "fields": '["name","customer"]', "filters": json.dumps([["name", "=", inv5]])}, timeout=120))
    t["Q01 child items"] = leak(s.post(f"{URL}/api/method/frappe.client.get_list", data={"doctype": "Sales Invoice Item", "fields": '["parent","item_code","rate"]', "filters": json.dumps({"parent": inv5}), "parent": "Sales Invoice"}, timeout=120))
    t["Q01 child payments"] = leak(s.post(f"{URL}/api/method/frappe.client.get_list", data={"doctype": "Sales Invoice Payment", "fields": '["parent","amount"]', "filters": json.dumps({"parent": inv5}), "parent": "Sales Invoice"}, timeout=120))
    t["Q01 stock ledger"] = leak(s.post(f"{URL}/api/method/frappe.client.get_list", data={"doctype": "Stock Ledger Entry", "fields": '["voucher_no","item_code","actual_qty"]', "filters": json.dumps({"voucher_no": inv5})}, timeout=120))
    t["Q01 gl entry"] = leak(s.post(f"{URL}/api/method/frappe.client.get_list", data={"doctype": "GL Entry", "fields": '["voucher_no","debit"]', "filters": json.dumps({"voucher_no": inv5})}, timeout=120))
    t["Q01 form getdoc"] = leak(s.get(f"{URL}/api/method/frappe.desk.form.load.getdoc", params={"doctype": "Sales Invoice", "name": inv5}, timeout=120))
    # P05 / B02: his own shift and closing
    t["P05 cancel own shift opening after a sale"] = "denied" if s.post(f"{URL}/api/method/frappe.client.cancel", data={"doctype": "POS Opening Entry", "name": sh}, timeout=120).status_code >= 400 else "ALLOWED"
    t["blind: own sales sum"] = route(s, "POST", "/api/method/frappe.client.get_list", {"doctype": "Sales Invoice", "fields": json.dumps([{"SUM": "paid_amount"}]), "filters": json.dumps([["pos_profile", "=", prof]])})
    ok, cl = api("close_shift", sess=s, pos_profile=prof, counted={"Cash": 1.0})
    if ok:
        r = s.post(f"{URL}/api/method/frappe.client.cancel", data={"doctype": "POS Closing Entry", "name": cl["closing"]}, timeout=120)
        t["B02 cancel own closing to erase a shortage"] = ("denied" if r.status_code >= 400 else "ALLOWED", get_doc("Journal Entry", cl["journal_entry"])["docstatus"] if cl.get("journal_entry") else None,
                                                          get_doc("POS Opening Entry", sh)["status"])
    else:
        t["B02 cancel own closing to erase a shortage"] = f"close_shift refused: {cl}"
    # Q06: a user with the legacy roles on no POS Profile at all (not listed: the API accepts that) is not branch-restricted by the profile
    nl = f"aud.r8.nolist.{tag}@test.example"
    PW[nl] = PW[AC1]
    ensure_user(nl, ["Sales User", "Sales Manager", "Stock User"], PW[nl])
    sn = login(nl, PW[nl])
    r = sn.post(f"{URL}/api/method/frappe.client.get_list", data={"doctype": "Sales Invoice", "fields": '["name","customer"]', "filters": json.dumps({"name": inv5})}, timeout=120)
    t["Q06 unlisted legacy-role user list"] = leak(r)
    t["Q06 unlisted legacy-role user doc"] = leak(sn.get(f"{URL}/api/resource/Sales Invoice/{inv5}", timeout=120))
    info(f"R8_12 {t}")
    leaks = {k: v for k, v in t.items() if v == "LEAK" or v == "ALLOWED"}
    R.check("R8_12a_no_guard_gives_way_for_the_legacy_role_listed_user", leaks, {})
    R.check("R8_12b_the_attacks_ran", {k: t[k] for k in ("roles in place", "P01 stock moved", "S01 item price unchanged", "P05 cancel own shift opening after a sale", "blind: own sales sum",
                                                          "B02 cancel own closing to erase a shortage", "Q01 get_doc")},
            {"roles in place": ["Sales Manager", "Sales User", "Stock User"], "P01 stock moved": (0, 0), "S01 item price unchanged": True,
             "P05 cancel own shift opening after a sale": "denied", "blind: own sales sum": "BLIND_COUNT",
             "B02 cancel own closing to erase a shortage": ("denied", 1, "Closed"), "Q01 get_doc": "refused"})


# =============================================================== D-034: the owner grants "may see my branch's figures", per person
GRANT_DT = "PARIS Figures Grant"
D34 = {}


def _sum_paid(sess, profiles):
    """SUM(grand_total) and COUNT of the Sales Invoices of those profiles as the session sees them: ('BLIND_COUNT', ...) when refused."""
    r = sess.post(f"{URL}/api/method/frappe.client.get_list", data={
        "doctype": "Sales Invoice", "fields": json.dumps([{"SUM": "paid_amount", "as": "s"}]),
        "filters": json.dumps([["pos_profile", "in", profiles], ["docstatus", "=", 1]])}, timeout=120)
    if r.status_code >= 400:
        c = code_r(r)
        try:
            j = r.json()
            why = " ".join(re.sub(r"<[^>]+>", " ", str(j.get("exception") or j.get("_server_messages") or ""))[:240].split())
        except ValueError:
            why = " ".join(r.text.split())[:240]
        return c if c == "BLIND_COUNT" else f"{c}:{why}"
    m = (r.json().get("message") or [{}])[0]
    return (round(float(m.get("s") or 0), 2), None)


def _admin_sum(profiles):
    rows = get_list("Sales Invoice", ["paid_amount"], [["pos_profile", "in", profiles], ["docstatus", "=", 1]])
    return (round(sum(float(x["paid_amount"]) for x in rows), 2), len(rows))


def _grant_body(user, reason):
    return {"doctype": GRANT_DT, "user": user, "reason": reason}


@test
def D34_01_only_the_designated_owner_grants_and_removes():
    """D-034 (2): only the designated owner account grants or removes 'may see figures' for a named user. Administrator, another
    System Manager, the chief accountant, a branch manager and a cashier are refused on every route: /api/resource, /api/v1/resource,
    /api/v2/document (POST, PUT, DELETE), frappe.client insert / insert_many / set_value / delete / rename_doc / bulk_update, and the
    document is not created, changed or removed. The owner grants and removes. [REST]"""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    g = f"aud.d34.g1.{tag}@test.example"
    PW[g] = PW[AC1]
    ensure_user(g, CASHIER_ROLES, PW[g])
    prof = f"TEST AUDIT D34 A {tag}"
    ensure_profile(prof, W, [g], g)
    D34.update({"g1": g, "prof": prof, "sess": login(g, PW[g])})
    actors = (("Administrator", ADMIN), ("another System Manager", R8["sm2"]), ("chief accountant", ACCM), ("branch manager", M1), ("cashier", C1))
    reason = f"TEST D-034 {tag} figures for the branch"
    t = {}
    for who, s_ in actors:
        for label, path in (("resource", "/api/resource/"), ("v1", "/api/v1/resource/"), ("v2", "/api/v2/document/")):
            r = s_.post(f"{URL}{path}{GRANT_DT}", json=_grant_body(g, reason), timeout=120)
            t[f"{who} POST {label}"] = "refused" if r.status_code >= 400 else "ACCEPTED"
        for label, m, form in (("client.insert", "frappe.client.insert", {"doc": json.dumps(_grant_body(g, reason))}),
                               ("client.insert_many", "frappe.client.insert_many", {"docs": json.dumps([_grant_body(g, reason)])})):
            r = s_.post(f"{URL}/api/method/{m}", data=form, timeout=120)
            t[f"{who} {label}"] = "refused" if r.status_code >= 400 else "ACCEPTED"
    t["no grant exists after the refused attempts"] = get_list(GRANT_DT, ["name"], {"user": g}) == []
    r = OWN.post(f"{URL}/api/resource/{GRANT_DT}", json=_grant_body(g, "short"), timeout=120)
    t["owner without a real reason"] = code_r(r)
    r = OWN.post(f"{URL}/api/resource/{GRANT_DT}", json=_grant_body(g, reason), timeout=120)
    t["owner grants"] = code_r(r)
    t["grant exists"] = [x["name"] for x in get_list(GRANT_DT, ["name"], {"user": g})]
    for who, s_ in actors:
        for label, verb, path, body in (("PUT resource", "PUT", f"/api/resource/{GRANT_DT}/{g}", {"reason": "TEST changed by someone else"}),
                                        ("PUT v2", "PUT", f"/api/v2/document/{GRANT_DT}/{g}", {"reason": "TEST changed by someone else"}),
                                        ("DELETE resource", "DELETE", f"/api/resource/{GRANT_DT}/{g}", None),
                                        ("DELETE v2", "DELETE", f"/api/v2/document/{GRANT_DT}/{g}", None)):
            r = s_.request(verb, URL + path, json=body, timeout=120)
            t[f"{who} {label}"] = "refused" if r.status_code >= 400 else "ACCEPTED"
        for label, m, form in (("client.set_value", "frappe.client.set_value", {"doctype": GRANT_DT, "name": g, "fieldname": "reason", "value": "TEST changed by someone else"}),
                               ("client.delete", "frappe.client.delete", {"doctype": GRANT_DT, "name": g}),
                               ("client.rename_doc", "frappe.client.rename_doc", {"doctype": GRANT_DT, "old_name": g, "new_name": f"x.{g}"}),
                               ("client.bulk_update", "frappe.client.bulk_update", {"docs": json.dumps([{"doctype": GRANT_DT, "docname": g, "reason": "TEST changed by someone else"}])}),
                               ("bulk delete", "frappe.desk.reportview.delete_items", {"items": json.dumps([g]), "doctype": GRANT_DT})):
            r = s_.post(f"{URL}/api/method/{m}", data=form, timeout=120)
            if "bulk" in label:      # these answer 200 with per-item errors: the assertion is the unchanged document below
                info(f"D34_01 {who} {label} -> {r.status_code}")
            else:
                t[f"{who} {label}"] = "refused" if r.status_code >= 400 else "ACCEPTED"
    now_row = get_list(GRANT_DT, ["name", "reason", "granted_by"], {"user": g})
    t["grant unchanged after every attempt"] = [(x["reason"] == reason, x["granted_by"]) for x in now_row]
    info(f"D34_01 {t}")
    want = {k: "refused" for k in t if k.split()[0] in ("Administrator", "another", "chief", "branch", "cashier")}
    want.update({"no grant exists after the refused attempts": True, "owner without a real reason": "BAD_PAYLOAD", "owner grants": "ok", "grant exists": [g],
                 "grant unchanged after every attempt": [(True, AOWN)]})
    R.check("D34_01_only_the_designated_owner_grants_and_removes", t, want)


@test
def D34_02_a_granted_user_sees_his_branch_figures_only():
    """D-034 (3, 6): a granted user (no open shift) sees the sales and totals of his OWN branch (SUM / COUNT, group-by counts); the
    other branch, company-wide figures (balances, reports, Company counts, GL, number cards) stay closed; an ungranted cashier
    stays blind. [REST]"""
    s = D34["sess"]
    profiles_a = [x["name"] for x in get_list("POS Profile", ["name"], {"warehouse": wh(W)})]
    profiles_b = [x["name"] for x in get_list("POS Profile", ["name"], {"warehouse": wh(W2)})]
    t = {"branch A sales as Administrator": _admin_sum(profiles_a)[1] > 0, "branch B sales exist": _admin_sum(profiles_b)[1] > 0}
    info(f"D34_02 values: granted A {_sum_paid(s, profiles_a)} / Administrator A {_admin_sum(profiles_a)}; granted B {_sum_paid(s, profiles_b)}; profiles A {profiles_a} B {profiles_b}")
    t["granted: branch A totals"] = _sum_paid(s, profiles_a)[0] == _admin_sum(profiles_a)[0]
    t["granted: branch B totals show nothing"] = _sum_paid(s, profiles_b)[0] == 0
    t["granted: both branches = branch A only"] = _sum_paid(s, profiles_a + profiles_b)[0] == _admin_sum(profiles_a)[0]
    t["granted: B differs from the company"] = _admin_sum(profiles_a + profiles_b)[0] != _admin_sum(profiles_a)[0]
    inv_b = get_list("Sales Invoice", ["name"], {"pos_profile": profiles_b[0], "docstatus": 1})[0]["name"]
    t["granted: one invoice of B is refused"] = route(s, "GET", f"/api/resource/Sales Invoice/{inv_b}") != "ok"
    gc = s.get(f"{URL}/api/method/frappe.desk.listview.get_group_by_count", params={"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"}, timeout=120)
    t["granted: group-by count answers"] = gc.status_code < 400
    t["granted: group-by count has no profile of B"] = not any(x.get("name") in profiles_b for x in (gc.json().get("message") or [])) if gc.status_code < 400 else None
    t["granted: Company open count"] = route(s, "GET", "/api/method/frappe.desk.notifications.get_open_count", {"doctype": "Company", "name": COMPANY})
    for m, form in list(BALANCE_METHODS.items())[:2]:
        t[f"granted: {m.rsplit('.', 1)[1]}"] = route(s, "POST", f"/api/method/{m}", form)
    t["granted: Sales Register report"] = route(s, "POST", "/api/method/frappe.desk.query_report.run", {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY})})
    t["granted: number card"] = route(s, "POST", "/api/method/" + SERVER_AGGREGATES["number_card.get_result"][0], SERVER_AGGREGATES["number_card.get_result"][1])
    t["granted: GL Entry list"] = route(s, "GET", "/api/resource/GL Entry")
    t["granted: Customer overview"] = route(s, "GET", "/api/method/erpnext.selling.doctype.customer.customer_overview.get_customer_overview", {"customer": CUST, "company": COMPANY})
    t["granted: Company annual history"] = (s.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=120).json().get("data") or {}).get("transactions_annual_history")
    u2, p2, s2 = fresh_cashier(R8["tag"], "d34un")
    t["control: an ungranted cashier is blind"] = _sum_paid(s2, profiles_a)
    info(f"D34_02 {t}")
    R.check("D34_02_a_granted_user_sees_his_branch_figures_only", t, {
        "branch A sales as Administrator": True, "branch B sales exist": True, "granted: branch A totals": True, "granted: branch B totals show nothing": True,
        "granted: both branches = branch A only": True, "granted: B differs from the company": True, "granted: one invoice of B is refused": True,
        "granted: group-by count answers": True, "granted: group-by count has no profile of B": True, "granted: Company open count": "COMPANY_FIGURES",
        "granted: get_account_balances": "BLIND_COUNT", "granted: get_account_balances_coa": "BLIND_COUNT", "granted: Sales Register report": "BLIND_COUNT",
        "granted: number card": "BLIND_COUNT", "granted: GL Entry list": "BLIND_COUNT", "granted: Customer overview": "BLIND_COUNT",
        "granted: Company annual history": None, "control: an ungranted cashier is blind": "BLIND_COUNT"})


@test
def D34_03_the_drawer_he_is_closing_stays_blind_and_a_removal_is_immediate():
    """D-034 (4, 5): while the granted user has his own open shift every figure route is blind again (so the expected cash of the drawer
    he is closing cannot be added up), shift_summary and the closing preview show no expected amount; after the shift is closed the
    figures return; the owner removes the grant and the SAME session is blind at once (no cache); the grant and the removal are
    audit-log rows (who, for whom, when, before / after) and in the owner's daily report. [REST]"""
    s, prof, g = D34["sess"], D34["prof"], D34["g1"]
    profiles_a = [x["name"] for x in get_list("POS Profile", ["name"], {"warehouse": wh(W)})]
    t = {"figures before the shift": _sum_paid(s, profiles_a)[0] == _admin_sum(profiles_a)[0]}
    open_shift(prof, s, g)
    sku, p = take()
    ok, sl = api("submit_invoice", sess=s, payload=sale([(sku, 1, 0)], [("Cash", p)], profile=prof))
    t["sale made"] = ok
    t["open shift: totals"] = _sum_paid(s, profiles_a)
    t["open shift: group-by count"] = route(s, "GET", "/api/method/frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"})
    t["open shift: POS Opening Entry total"] = route(s, "POST", "/api/method/frappe.client.get_list", {"doctype": "POS Opening Entry", "fields": json.dumps(["count(name) as n"])})
    t["open shift: shift_summary"] = out(api("shift_summary", sess=s, pos_profile=prof))
    pre = api("close_shift", sess=s, pos_profile=prof, preview=1)
    t["open shift: preview shows no expected"] = (pre[1].get("blind"), any("expected_amount" in m for m in pre[1]["modes"])) if pre[0] else pre[1]
    cl = api("close_shift", sess=s, pos_profile=prof, counted={"Cash": OPENING_CASH + p})
    t["shift closed with the true count"] = (out(cl), (cl[1] or {}).get("differences", {}).get("Cash") if cl[0] else None)
    t["after closing: figures again"] = _sum_paid(s, profiles_a)[0] == _admin_sum(profiles_a)[0]
    t["owner removes the grant"] = code_r(OWN.delete(f"{URL}/api/resource/{GRANT_DT}/{g}", timeout=120))
    t["removed: the same session is blind at once"] = _sum_paid(s, profiles_a)
    t["removed: group-by count"] = route(s, "GET", "/api/method/frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"})
    t["grant row gone"] = get_list(GRANT_DT, ["name"], {"user": g}) == []
    lg = sorted(((x.get("reason") or "")[:12], json.loads(x["details"]).get("action"), json.loads(x["details"]).get("before"), json.loads(x["details"]).get("after"))
                for x in audit_logs(event="figures_grant", reference_name=g))
    t["log: granted and removed with before / after"] = [(a, b, c) for _r, a, b, c in lg]
    t["log: who granted"] = sorted({json.loads(x["details"]).get("granted_by") or json.loads(x["details"]).get("removed_by") for x in audit_logs(event="figures_grant", reference_name=g)})
    t["log rows name the branch"] = sorted({x["branch"] for x in audit_logs(event="figures_grant", reference_name=g)}) == [wh(W)]
    t["log rows have the owner as the user"] = sorted({x["user"] for x in audit_logs(event="figures_grant", reference_name=g)})
    rep = [x for x in _today_rows() if x.get("event") == "figures_grant" and x.get("reference_name") == g]
    t["owner's report shows both"] = len(rep) >= 2
    refused = [x for x in audit_logs(event="control_change_refused", reference_name=g)]
    t["refused attempts are logged"] = len(refused) >= 5
    info(f"D34_03 {t}")
    R.check("D34_03_the_drawer_he_is_closing_stays_blind_and_a_removal_is_immediate", t, {
        "figures before the shift": True, "sale made": True, "open shift: totals": "BLIND_COUNT", "open shift: group-by count": "BLIND_COUNT",
        "open shift: POS Opening Entry total": "BLIND_COUNT", "open shift: shift_summary": "PERMISSION", "open shift: preview shows no expected": (1, False),
        "shift closed with the true count": ("closed", 0.0), "after closing: figures again": True, "owner removes the grant": "ok",
        "removed: the same session is blind at once": "BLIND_COUNT", "removed: group-by count": "BLIND_COUNT", "grant row gone": True,
        "log: granted and removed with before / after": [("granted", {"may_see_figures": 0}, {"may_see_figures": 1}),
                                                          ("removed", {"may_see_figures": 1}, {"may_see_figures": 0})],
        "log: who granted": [AOWN], "log rows name the branch": True, "log rows have the owner as the user": [AOWN], "owner's report shows both": True, "refused attempts are logged": True})


# =============================================================== D-035: shift boundaries, full route list, restore, revoke, Data Import, owner only
D35 = {}


def _profiles_a():
    return [x["name"] for x in get_list("POS Profile", ["name"], {"warehouse": wh(W)})]


def _state(sess):
    """'figures' when the session gets his branch's totals (equal to Administrator's), 'BLIND_COUNT' when refused, else what came back."""
    a = _profiles_a()
    raw = _sum_paid(sess, a)
    if raw == "BLIND_COUNT":
        return raw
    if isinstance(raw, tuple):
        return "figures" if raw[0] == _admin_sum(a)[0] else f"WRONG {raw[0]} vs {_admin_sum(a)[0]}"
    return str(raw)[:120]


def _granted_cashier(label):
    tag = R8["tag"]
    u = f"aud.d35.{label}.{tag}@test.example"
    PW[u] = PW[AC1]
    ensure_user(u, CASHIER_ROLES, PW[u])
    prof = f"TEST AUDIT D35 {label} {tag}"
    ensure_profile(prof, W, [u], u)
    r = OWN.post(f"{URL}/api/resource/{GRANT_DT}", json=_grant_body(u, f"TEST D-035 {label} {tag} figures for the branch"), timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"grant for {u}: {r.status_code} {r.text[:200]}")
    return u, prof, login(u, PW[u])


def _close(sess, prof, counted=OPENING_CASH):
    return api("close_shift", sess=sess, pos_profile=prof, counted={"Cash": counted})


class _Pref:
    """Hands the real Report the checks of an existing blind-count test, under a D35 name."""

    def __init__(self, real, label):
        self.real, self.label = real, label

    def check(self, name, actual, want):
        return self.real.check(f"D35_{self.label}_{name}", actual, want)

    def not_tested(self, name, reason):
        return self.real.not_tested(f"D35_{self.label}_{name}", reason)


def _run_as(fns, sess, user, prof, label):
    """Runs existing blind-count tests (the route lists of I01, I08, I10, I11, I12) with THIS user in the place of the ungranted cashier C1:
    same routes, same expectations (BLIND_COUNT), so 'blind on every route the blind count covers' is the full list, not a sample."""
    g = globals()
    saved = {k: g[k] for k in ("C1", "P1", "AC1", "R")}
    g.update(C1=sess, P1=prof, AC1=user, R=_Pref(saved["R"], label))
    try:
        for fn in fns:
            fn()
    finally:
        g.update(saved)


@test
def D35_01_shift_boundaries():
    """D-035 (1): a granted user is blind from the instant his opening entry is submitted (probed at once), and stays blind through
    a draft POS Closing Entry, a refused / failed close, and a closing the owner cancelled afterwards (the shift is open again);
    only a submitted, valid closing restores his branch figures. [REST]"""
    u, prof, sess = _granted_cashier("b")
    D35["b"] = (u, prof, sess)
    t = {"granted, no shift: figures": _state(sess)}
    shift = open_shift(prof, sess, u)["name"]
    t["opening submitted: blind at once"] = _state(sess)       # no delay between the submit and the probe
    od = get_doc("POS Opening Entry", shift)
    t["opening entry is submitted and Open"] = (od["docstatus"], od["status"])
    t["group-by count at once"] = route(sess, "GET", "/api/method/frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"})
    doc = {"doctype": "POS Closing Entry", "pos_opening_entry": shift, "period_start_date": od["period_start_date"], "period_end_date": now(60), "posting_date": today,
           "company": COMPANY, "pos_profile": prof, "user": u,
           "payment_reconciliation": [{"mode_of_payment": "Cash", "opening_amount": OPENING_CASH, "expected_amount": 0, "closing_amount": 0}]}
    t["cashier creates a draft closing"] = denied(rest(sess, "POST", "POS Closing Entry", dict(doc, docstatus=0))[0])
    t["cashier submits a closing"] = denied(rest(sess, "POST", "POS Closing Entry", dict(doc, docstatus=1))[0])
    st_owner, tx_owner = rest(OWN, "POST", "POS Closing Entry", dict(doc, docstatus=0, paris_exception_reason=REASON_TXT))
    info(f"D35_01 owner draft closing: {st_owner} {tx_owner[:120]}")
    draft = get_list("POS Closing Entry", ["name", "docstatus"], {"pos_opening_entry": shift})
    t["a draft closing exists or is refused (recorded)"] = "draft" if any(x["docstatus"] == 0 for x in draft) else "none"
    t["with a draft closing: still blind"] = _state(sess)
    for x in draft:
        if x["docstatus"] == 0:
            OWN.delete(f"{URL}/api/resource/POS Closing Entry/{x['name']}", timeout=120)
    t["failed close (NaN count)"] = out(api("close_shift", sess=sess, pos_profile=prof, counted='{"Cash": NaN}'))
    t["failed close (list)"] = out(api("close_shift", sess=sess, pos_profile=prof, counted="[1]"))
    t["after the failed closes: still blind"] = _state(sess)
    cl = _close(sess, prof)
    t["valid closing"] = (out(cl), (cl[1] or {}).get("differences", {}).get("Cash") if cl[0] else None)
    t["submitted valid closing: figures"] = _state(sess)
    name = cl[1]["closing"] if cl[0] else None
    rest(OWN, "method", "frappe.client.set_value", form={"doctype": "POS Closing Entry", "name": name, "fieldname": "paris_exception_reason", "value": "TEST D-035 the closing is cancelled afterwards"})
    cc = rest(OWN, "method", "frappe.client.cancel", form={"doctype": "POS Closing Entry", "name": name})[0]
    t["owner cancels the closing"] = (cc, get_doc("POS Closing Entry", name)["docstatus"])
    t["the shift is Open again"] = get_doc("POS Opening Entry", shift)["status"]
    t["closing cancelled afterwards: blind again"] = _state(sess)
    cl2 = _close(sess, prof)
    t["valid closing again"] = out(cl2)
    t["after the second valid closing: figures"] = _state(sess)
    info(f"D35_01 {t}")
    R.check("D35_01_shift_boundaries", t, {
        "granted, no shift: figures": "figures", "opening submitted: blind at once": "BLIND_COUNT", "opening entry is submitted and Open": (1, "Open"),
        "group-by count at once": "BLIND_COUNT", "cashier creates a draft closing": "denied", "cashier submits a closing": "denied",
        "a draft closing exists or is refused (recorded)": t["a draft closing exists or is refused (recorded)"], "with a draft closing: still blind": "BLIND_COUNT",
        "failed close (NaN count)": "BAD_PAYLOAD", "failed close (list)": "BAD_PAYLOAD", "after the failed closes: still blind": "BLIND_COUNT",
        "valid closing": ("closed", 0.0), "submitted valid closing: figures": "figures", "owner cancels the closing": (200, 2), "the shift is Open again": "Open",
        "closing cancelled afterwards: blind again": "BLIND_COUNT", "valid closing again": "closed", "after the second valid closing: figures": "figures"})


EXTRA_ROUTES = {
    "reportview.get_sidebar_stats": ("frappe.desk.reportview.get_sidebar_stats", {"stats": '["pos_profile"]', "doctype": "Sales Invoice"}),
    "reportview.get_group_by_count": ("frappe.desk.reportview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "[]", "field": "pos_profile"}),
    "listview.get_group_by_count": ("frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "[]", "field": "pos_profile"}),
    "reportview.get_stats": ("frappe.desk.reportview.get_stats", {"doctype": "Sales Invoice", "stats": '["pos_profile"]', "filters": "[]"}),
    "notifications.get_open_count (Sales Invoice)": ("frappe.desk.notifications.get_open_count", {"doctype": "Sales Invoice", "name": "x"}),
    "query_report.run (Sales Register)": ("frappe.desk.query_report.run", {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY})}),
    "query_report.run (General Ledger)": ("frappe.desk.query_report.run", {"report_name": "General Ledger", "filters": json.dumps({"company": COMPANY})}),
    "query_report.export_query": ("frappe.desk.query_report.export_query", {"report_name": "Sales Register", "file_format_type": "CSV", "filters": json.dumps({"company": COMPANY})}),
    "query_report.background_enqueue_run (prepared)": ("frappe.desk.query_report.background_enqueue_run", {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY})}),
    "query_report.get_prepared_report_result": ("frappe.desk.query_report.get_prepared_report_result", {"report": json.dumps({"report_name": "Sales Register"}), "filters": json.dumps({"company": COMPANY}), "dn": "x"}),
    "prepared_report.make_prepared_report": ("frappe.core.doctype.prepared_report.prepared_report.make_prepared_report", {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY})}),
    "prepared_report.get_reports_in_queued_state": ("frappe.core.doctype.prepared_report.prepared_report.get_reports_in_queued_state", {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY})}),
    "pos_closing_entry.get_invoices": (GI_M, {"start": f"{today} 00:00:00", "end": now(3600), "pos_profile": "x", "user": "x"}),
    "customer_overview.get_customer_overview": ("erpnext.selling.doctype.customer.customer_overview.get_customer_overview", {"customer": CUST, "company": COMPANY}),
}


@test
def D35_02_blind_on_every_route_while_the_shift_is_open():
    """D-035 (2): a granted user with an OPEN shift is blind on every route the blind count covers for an ungranted cashier: the full route lists of
    I01 (closing helper, reports, exports, group-by counts, aggregates on resource / v1 / v2, GL), I08 (aggregates in every syntax on resource, v1,
    v2, frappe.client get_list / get_value, reportview.get), I10 (number cards, dashboard charts, stats, workflow / open / export counts, chart
    sources, v1 and v2), I11 (form onload / dashboard info) and I12 (balances, chart creators), run here with him in the place of C1; plus
    sidebar stats, group-by on both desk modules, prepared reports and report exports, the Customer overview. The ungranted control answers the same. [REST]"""
    u, prof, sess = _granted_cashier("r")
    open_shift(prof, sess, u)
    t0 = _state(sess)
    _run_as([I01_every_api_route_is_guarded, I08_aggregates_in_any_syntax_on_any_route, I10_server_built_aggregates_are_refused_to_a_blind_cashier,
             I11_form_onload_carries_no_money_aggregate_for_a_blind_cashier, I12_balances_refused_and_branch_staff_create_no_charts], sess, u, prof, "open_shift")
    u2, p2, s2 = fresh_cashier(R8["tag"], "d35ctl")
    t = {"granted with an open shift: totals": t0}
    for label, (m, form) in EXTRA_ROUTES.items():
        t[f"granted {label}"] = route(sess, "POST", f"/api/method/{m}", form)
        t[f"granted {label} v2"] = route(sess, "POST", f"/api/v2/method/{m}", form)
        t[f"control cashier {label}"] = route(s2, "POST", f"/api/method/{m}", form)
    t["granted: shift_summary"] = out(api("shift_summary", sess=sess, pos_profile=prof))
    pre = api("close_shift", sess=sess, pos_profile=prof, preview=1)
    t["granted: closing preview has no expected"] = (pre[1].get("blind"), any("expected_amount" in m for m in pre[1]["modes"])) if pre[0] else pre[1]
    info(f"D35_02 {t}")
    want = {}
    for k, v in t.items():
        want[k] = "BLIND_COUNT"
        if k.startswith("control") and "get_invoices" in k:
            want[k] = "BLIND_COUNT"
    want.update({"granted: shift_summary": "PERMISSION", "granted: closing preview has no expected": (1, False)})
    R.check("D35_02_blind_on_every_route_while_the_shift_is_open", t, want)
    _close(sess, prof)


@test
def D35_03_after_closing_only_his_own_branch_is_restored():
    """D-035 (3): after the shift is genuinely closed he gets his own branch's totals and counts, and nothing else: not the other branch, not the
    company-wide figures (D-033), not balances, reports, exports, number cards, dashboard charts, GL / Payment / Journal / Mode of Payment
    reads, the closing helpers, the Customer overview, or the form dashboard info. [REST]"""
    u, prof, sess = D35["b"]
    a, b = _profiles_a(), [x["name"] for x in get_list("POS Profile", ["name"], {"warehouse": wh(W2)})]
    t = {"after closing: his branch totals": _state(sess), "other branch totals": _sum_paid(sess, b)[0] == 0,
         "both branches = his branch": _sum_paid(sess, a + b)[0] == _admin_sum(a)[0]}
    gc = sess.get(f"{URL}/api/method/frappe.desk.listview.get_group_by_count", params={"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"}, timeout=120)
    t["group-by count has no profile of the other branch"] = gc.status_code < 400 and not any(x.get("name") in b for x in (gc.json().get("message") or []))
    for label in ("reportview.get_stats", "reportview.get_sidebar_stats"):  # reportview.get_group_by_count does not exist in this Frappe; it stays on the blind list of D35_02
        m, form = EXTRA_ROUTES[label]
        t[f"open to him: {label}"] = route(sess, "POST", f"/api/method/{m}", form)
    for label, (m, form) in EXTRA_ROUTES.items():
        if label in ("reportview.get_group_by_count", "reportview.get_stats", "reportview.get_sidebar_stats", "listview.get_group_by_count", "notifications.get_open_count (Sales Invoice)"):
            continue
        t[f"closed to him: {label}"] = route(sess, "POST", f"/api/method/{m}", form)
    for m, form in BALANCE_METHODS.items():
        t[f"closed to him: balance {m.rsplit('.', 1)[1]}"] = route(sess, "POST", f"/api/method/{m}", form)
    for label in ("number_card.get_result", "number_card.get_percentage_difference", "dashboard_chart.get (Sum)", "dashboard_chart.get (Group By)",
                  "workflow.get_workflow_state_count", "data_import.get_export_count", "erpnext warehouse_wise_stock_value.get"):
        m, form = SERVER_AGGREGATES[label]
        t[f"closed to him: {label}"] = route(sess, "POST", f"/api/method/{m}", form)
    t["closed to him: Company open count"] = route(sess, "GET", "/api/method/frappe.desk.notifications.get_open_count", {"doctype": "Company", "name": COMPANY})
    t["closed to him: Company annual history"] = (sess.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=120).json().get("data") or {}).get("transactions_annual_history")
    for dt in ("GL Entry", "Payment Entry", "Journal Entry", "Mode of Payment"):
        t[f"closed to him: {dt} list"] = route(sess, "GET", f"/api/resource/{dt}")
    t["closed to him: goal graph"] = route(sess, "GET", "/api/method/frappe.utils.goal.get_monthly_goal_graph_data", {"title": "x", "doctype": "Company", "docname": COMPANY,
                                                                                                                      "goal_value_field": "monthly_sales_target", "goal_total_field": "total_monthly_sales",
                                                                                                                      "goal_history_field": "sales_monthly_history", "goal_doctype": "Sales Invoice",
                                                                                                                      "goal_doctype_link": "company", "goal_field": "base_grand_total",
                                                                                                                      "date_field": "posting_date", "filters": "{}", "aggregation": "sum"})
    st, ol = onload_of(sess, "/api/method/", "Customer", CUST)
    t["closed to him: Customer form dashboard info"] = (st, None if ol is None else sorted(k for k in ("dashboard_info", "opening_invoices_summary", "activity_summary") if k in ol))
    t["closed to him: shift_summary of his profile"] = out(api("shift_summary", sess=sess, pos_profile=prof))
    info(f"D35_03 {t}")
    want = {k: ("BLIND_COUNT" if k.startswith("closed") else "ok") for k in t}
    want.update({"after closing: his branch totals": "figures", "other branch totals": True, "both branches = his branch": True,
                 "group-by count has no profile of the other branch": True, "closed to him: Company open count": "COMPANY_FIGURES",
                 "closed to him: Company annual history": None, "closed to him: goal graph": "PERMISSION",
                 "closed to him: Customer form dashboard info": (200, []), "closed to him: shift_summary of his profile": "PERMISSION"})
    for k in list(t):
        if k.startswith("closed to him: balance") and k.endswith("get_closing_balance_as_per_statement"):
            want[k] = "BLIND_COUNT"
    R.check("D35_03_after_closing_only_his_own_branch_is_restored", t, want)


@test
def D35_04_revoke_during_an_open_shift():
    """D-035 (4): the owner removes the grant while the user's shift is open; he is blind during it, and after the shift closes he STAYS blind
    (the figures do not come back with the closing, because the grant is gone). [REST]"""
    u, prof, sess = _granted_cashier("v")
    t = {"granted, no shift: figures": _state(sess)}
    open_shift(prof, sess, u)
    t["shift open: blind"] = _state(sess)
    t["owner removes the grant"] = code_r(OWN.delete(f"{URL}/api/resource/{GRANT_DT}/{u}", timeout=120))
    t["revoked, shift still open: blind"] = _state(sess)
    cl = _close(sess, prof)
    t["shift closed"] = out(cl)
    t["revoked and closed: still blind"] = _state(sess)
    t["revoked and closed: group-by count"] = route(sess, "GET", "/api/method/frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"})
    t["the grant row is gone"] = get_list(GRANT_DT, ["name"], {"user": u}) == []
    R.check("D35_04_revoke_during_an_open_shift", t, {
        "granted, no shift: figures": "figures", "shift open: blind": "BLIND_COUNT", "owner removes the grant": "ok", "revoked, shift still open: blind": "BLIND_COUNT",
        "shift closed": "closed", "revoked and closed: still blind": "BLIND_COUNT", "revoked and closed: group-by count": "BLIND_COUNT", "the grant row is gone": True})


def _csv_template(fields):
    r = S_ADMIN().post(f"{URL}/api/method/frappe.core.doctype.data_import.data_import.download_template", data={
        "doctype": GRANT_DT, "export_fields": json.dumps({GRANT_DT: fields}), "export_records": "blank_template", "file_type": "CSV"}, timeout=120)
    return list(csv.reader(io.StringIO(r.text)))


def S_ADMIN():
    from erp_api import S as ADMIN
    return ADMIN


def _data_import(sess, mode, rows_by_field):
    """Runs a Data Import of PARIS Figures Grant rows as this session's user (the background job runs as him): ('create refused', code) or
    (final status, short log). mode: Insert New Records / Update Existing Records."""
    fields = ["name", "user", "reason"] if mode.startswith("Update") else ["user", "reason"]
    header = _csv_template(fields)[0]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for row in rows_by_field:
        w.writerow([next((row.get(f) for f in fields if h.lower().startswith({"name": "id", "user": "user", "reason": "reason"}[f])), "") or "" for h in header])
    r = sess.post(f"{URL}/api/resource/Data Import", json={"doctype": "Data Import", "reference_doctype": GRANT_DT, "import_type": mode}, timeout=120)
    if r.status_code >= 400:
        return ("create refused", code_r(r))
    name = r.json()["data"]["name"]
    up = sess.post(f"{URL}/api/method/upload_file", files={"file": ("grants.csv", buf.getvalue().encode("utf-8"))},
                   data={"is_private": 1, "doctype": "Data Import", "docname": name, "fieldname": "import_file"}, timeout=120)
    if up.status_code >= 400:
        return ("upload refused", code_r(up))
    st = sess.post(f"{URL}/api/method/frappe.core.doctype.data_import.data_import.form_start_import", data={"data_import": name}, timeout=120)
    if st.status_code >= 400:
        return ("start refused", code_r(st))
    final = None
    for _i in range(60):
        time.sleep(3)
        final = get_doc("Data Import", name).get("status")
        if final in ("Success", "Error", "Partial Success"):
            break
    logs = get_list("Data Import Log", ["success", "messages"], {"data_import": name})
    return (final, [(bool(x["success"]), " ".join(re.sub(r"<[^>]+>", " ", x.get("messages") or "").split())[:90]) for x in logs][:2])


@test
def D35_05_data_import_cannot_grant_change_or_remove():
    """D-035 (5): a Data Import (Insert New Records and Update Existing Records, the latter overwriting the stored reason) of PARIS Figures
    Grant rows by Administrator, another System Manager and the chief accountant creates, changes and removes nothing; the refused attempts are
    log rows. The same imports as the designated owner (what the owner path does): the insert grants, the update overwrites the reason.
    Data Import has no delete mode: a removal is tested as the overwrite / the owner's own delete. [REST, background job]"""
    tag = R8["tag"]
    users = {}
    for k in ("new", "keep"):
        u = f"aud.d35.imp{k}.{tag}@test.example"
        PW[u] = PW[AC1]
        ensure_user(u, CASHIER_ROLES, PW[u])
        ensure_profile(f"TEST AUDIT D35 IMP {k} {tag}", W, [u], u)
        users[k] = u
    keep_reason = f"TEST D-035 owner grant that imports must not touch {tag}"
    t = {"owner grants the keep row": code_r(OWN.post(f"{URL}/api/resource/{GRANT_DT}", json=_grant_body(users["keep"], keep_reason), timeout=120))}
    from erp_api import S as ADMIN
    actors = (("Administrator", ADMIN), ("another System Manager", R8["sm2"]), ("chief accountant", ACCM), ("designated owner", OWN))
    # stage 1: as shipped the doctype is not importable: Data Import is refused at creation for everybody, the owner included
    for who, s_ in actors:
        t[f"as shipped, {who}: Data Import is refused at creation"] = _data_import(s_, "Insert New Records", [{"user": users["new"], "reason": f"TEST D-035 shipped {who} {tag}"}])[0] == "create refused"
    t["as shipped: no grant was created"] = get_list(GRANT_DT, ["name"], {"user": users["new"]}) == []
    # stage 2: defence in depth: a System Manager makes the doctype importable (Property Setter); the controller guard must still hold
    ps = ADMIN.post(f"{URL}/api/resource/Property Setter", json={"doctype": "Property Setter", "doc_type": GRANT_DT, "doctype_or_field": "DocType", "property": "allow_import", "property_type": "Check", "value": "1"}, timeout=120)
    info(f"D35_05 property setter: {ps.status_code} {ps.text[:160]}")
    t["Administrator makes the doctype importable (recorded)"] = "created" if ps.status_code < 400 else f"refused {ps.status_code}"
    ps_name = ps.json()["data"]["name"] if ps.status_code < 400 else None
    owner_refused = False
    try:
        if ps_name:
            for who, s_ in actors[:3]:
                ins = _data_import(s_, "Insert New Records", [{"user": users["new"], "reason": f"TEST D-035 import by {who} {tag}"}])
                upd = _data_import(s_, "Update Existing Records", [{"name": users["keep"], "user": users["keep"], "reason": f"TEST D-035 overwritten by {who} {tag}"}])
                info(f"D35_05 {who}: insert {ins}; update {upd}")
                t[f"{who}: insert import is not a success"] = ins[0] != "Success"
                t[f"{who}: update (overwrite) import is not a success"] = upd[0] != "Success"
                t[f"{who}: no grant was created"] = get_list(GRANT_DT, ["name"], {"user": users["new"]}) == []
                t[f"{who}: the stored reason is untouched"] = [x["reason"] for x in get_list(GRANT_DT, ["reason"], {"user": users["keep"]})] == [keep_reason]
            time.sleep(10)
            # only Administrator reaches the controller through Data Import (the others have no import right on this doctype and are refused with 403 at creation, before any controller runs)
            t["Administrator: refused import attempts are logged"] = len(audit_logs(event="control_change_refused", user="Administrator", reference_doctype=GRANT_DT)) >= 2
            ins = _data_import(OWN, "Insert New Records", [{"user": users["new"], "reason": f"TEST D-035 import by the owner {tag}"}])
            info(f"D35_05 owner insert {ins}")
            t["owner: insert import"] = ins[0]
            if ins[0] == "create refused":  # the owner has no import right on the doctype either: the owner path through Data Import is also closed
                t["owner: no grant was created"] = get_list(GRANT_DT, ["name"], {"user": users["new"]}) == []
                owner_refused = True
            else:
                t["owner: the grant exists"] = [x["reason"] for x in get_list(GRANT_DT, ["reason"], {"user": users["new"]})] == [f"TEST D-035 import by the owner {tag}"]
                upd = _data_import(OWN, "Update Existing Records", [{"name": users["new"], "user": users["new"], "reason": f"TEST D-035 owner overwrites the reason {tag}"}])
                info(f"D35_05 owner update {upd}")
                t["owner: update import"] = upd[0]
                t["owner: the reason is overwritten"] = [x["reason"] for x in get_list(GRANT_DT, ["reason"], {"user": users["new"]})] == [f"TEST D-035 owner overwrites the reason {tag}"]
                t["owner: logged as granted / changed"] = sorted(json.loads(x["details"]).get("action") for x in audit_logs(event="figures_grant", reference_name=users["new"])) == ["changed", "granted"]
    finally:
        if ps_name:
            ADMIN.delete(f"{URL}/api/resource/Property Setter/{ps_name}", timeout=120)
    for u in users.values():
        OWN.delete(f"{URL}/api/resource/{GRANT_DT}/{u}", timeout=120)
    want = {k: True for k in t}
    want.update({"owner grants the keep row": "ok", "Administrator makes the doctype importable (recorded)": t["Administrator makes the doctype importable (recorded)"]})
    if ps_name:
        want["owner: insert import"] = "create refused" if owner_refused else "Success"
        if not owner_refused:
            want["owner: update import"] = "Success"
    R.check("D35_05_data_import_cannot_grant_change_or_remove", t, want)


@test
def D35_06_only_the_designated_owner_on_every_route():
    """D-035 (6): again, in one place: only the designated owner account grants / changes / removes; a System Manager who is not the designated
    owner, Administrator (while an owner is designated) and the chief accountant are refused on every route (resource, v1, v2, client.insert,
    insert_many, set_value, delete, bulk, rename), and Data Import (D35_05). With NO owner designated (fresh install rule) only Administrator
    is the owner: then he can grant and the other System Manager cannot. [REST]"""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    g = f"aud.d35.own.{tag}@test.example"
    PW[g] = PW[AC1]
    ensure_user(g, CASHIER_ROLES, PW[g])
    ensure_profile(f"TEST AUDIT D35 OWN {tag}", W, [g], g)
    reason = f"TEST D-035 only the owner {tag}"
    body = _grant_body(g, reason)

    def attempts(s_):
        out_ = {}
        for label, path in (("POST resource", "/api/resource/"), ("POST v1", "/api/v1/resource/"), ("POST v2", "/api/v2/document/")):
            out_[label] = s_.post(f"{URL}{path}{GRANT_DT}", json=body, timeout=120).status_code < 400
        out_["client.insert"] = s_.post(f"{URL}/api/method/frappe.client.insert", data={"doc": json.dumps(body)}, timeout=120).status_code < 400
        out_["client.insert_many"] = s_.post(f"{URL}/api/method/frappe.client.insert_many", data={"docs": json.dumps([body])}, timeout=120).status_code < 400
        return out_
    t = {}
    for who, s_ in (("designated: Administrator", ADMIN), ("designated: another System Manager", R8["sm2"]), ("designated: chief accountant", ACCM)):
        t.update({f"{who} {k}": v for k, v in attempts(s_).items()})
    t["designated: nothing exists"] = get_list(GRANT_DT, ["name"], {"user": g}) == []
    t["owner grants"] = code_r(OWN.post(f"{URL}/api/resource/{GRANT_DT}", json=body, timeout=120))
    for who, s_ in (("designated: Administrator", ADMIN), ("designated: another System Manager", R8["sm2"]), ("designated: chief accountant", ACCM)):
        t[f"{who} DELETE"] = s_.delete(f"{URL}/api/resource/{GRANT_DT}/{g}", timeout=120).status_code < 400
        t[f"{who} set_value"] = s_.post(f"{URL}/api/method/frappe.client.set_value", data={"doctype": GRANT_DT, "name": g, "fieldname": "reason", "value": "TEST changed by a non-owner"}, timeout=120).status_code < 400
    t["designated: the row is untouched"] = [x["reason"] for x in get_list(GRANT_DT, ["reason"], {"user": g})] == [reason]
    t["owner removes"] = code_r(OWN.delete(f"{URL}/api/resource/{GRANT_DT}/{g}", timeout=120))
    # fresh-install rule: no owner designated -> only Administrator
    t["owner clears the designation"] = settings_set(OWN, {"owner_account": None}, f"TEST D-035 the fresh-install rule is checked {tag}")
    OWNER_ROUTE["on"] = False        # no owner designated: the fixtures are Administrator's again until the designation below
    t["undesignated: another System Manager POST"] = R8["sm2"].post(f"{URL}/api/resource/{GRANT_DT}", json=body, timeout=120).status_code < 400
    t["undesignated: chief accountant POST"] = ACCM.post(f"{URL}/api/resource/{GRANT_DT}", json=body, timeout=120).status_code < 400
    t["undesignated: Administrator POST"] = code_r(ADMIN.post(f"{URL}/api/resource/{GRANT_DT}", json=body, timeout=120))
    t["undesignated: Administrator removes"] = code_r(ADMIN.delete(f"{URL}/api/resource/{GRANT_DT}/{g}", timeout=120))
    t["Administrator designates the TEST owner again"] = settings_set(ADMIN, {"owner_account": AOWN}, f"TEST D-035 the TEST owner is designated again {tag}")
    OWNER_ROUTE["on"] = True
    want = {k: False for k in t if k.startswith("designated:") and not k.endswith("nothing exists") and not k.endswith("untouched")}
    want.update({"designated: nothing exists": True, "designated: the row is untouched": True, "owner grants": "ok", "owner removes": "ok",
                 "owner clears the designation": "ok", "undesignated: another System Manager POST": False, "undesignated: chief accountant POST": False,
                 "undesignated: Administrator POST": "ok", "undesignated: Administrator removes": "ok", "Administrator designates the TEST owner again": "ok"})
    R.check("D35_06_only_the_designated_owner_on_every_route", t, want)


# =============================================================== D-036 / review 9: R9-1 shift state, R9-2 owner account, R9-3 rename, R9-5 / R9-6 routes
def _shift_state(name):
    d = get_doc("POS Opening Entry", name)
    return d.get("status"), d.get("pos_closing_entry") or "", d.get("docstatus")


def _status_attempts(sess, name, status, closing=""):
    """Every route that saves a POS Opening Entry: [(label, http status)]. The body is the same everywhere."""
    body = {"status": status, "pos_closing_entry": closing}
    full = dict(get_doc("POS Opening Entry", name), **body)
    nm = f"POS Opening Entry/{name}"
    out_ = []
    out_.append(("PUT /api/resource", sess.put(f"{URL}/api/resource/{nm}", json=body, timeout=120).status_code))
    out_.append(("PUT /api/v1/resource", sess.put(f"{URL}/api/v1/resource/{nm}", json=body, timeout=120).status_code))
    out_.append(("PUT /api/v2/document", sess.put(f"{URL}/api/v2/document/{nm}", json=body, timeout=120).status_code))
    out_.append(("PATCH /api/v2/document", sess.patch(f"{URL}/api/v2/document/{nm}", json=body, timeout=120).status_code))
    out_.append(("client.set_value status", sess.post(f"{URL}/api/method/frappe.client.set_value", data={"doctype": "POS Opening Entry", "name": name, "fieldname": "status", "value": status}, timeout=120).status_code))
    out_.append(("client.set_value dict", sess.post(f"{URL}/api/method/frappe.client.set_value", data={"doctype": "POS Opening Entry", "name": name, "fieldname": json.dumps(body)}, timeout=120).status_code))
    out_.append(("client.bulk_update", sess.post(f"{URL}/api/method/frappe.client.bulk_update", data={"docs": json.dumps([dict(body, doctype="POS Opening Entry", docname=name)])}, timeout=120).status_code))
    out_.append(("client.save", sess.post(f"{URL}/api/method/frappe.client.save", data={"doc": json.dumps(full)}, timeout=120).status_code))
    out_.append(("desk savedocs Update", sess.post(f"{URL}/api/method/frappe.desk.form.save.savedocs", data={"doc": json.dumps(full), "action": "Update"}, timeout=120).status_code))
    out_.append(("cmd route set_value", sess.post(f"{URL}/", data={"cmd": "frappe.client.set_value", "doctype": "POS Opening Entry", "name": name, "fieldname": "status", "value": status}, timeout=120).status_code))
    out_.append(("cmd route savedocs", sess.post(f"{URL}/", data={"cmd": "frappe.desk.form.save.savedocs", "doc": json.dumps(full), "action": "Update"}, timeout=120).status_code))
    return out_


@test
def D36_01_shift_state_cannot_be_typed_on_any_route():
    """R9-1: status / pos_closing_entry of a submitted POS Opening Entry are saved only as the state derived from its closings. A cashier (own
    shift, a colleague's shift), a granted user with an open shift and Administrator type Closed (and a fake pos_closing_entry) on 11 routes
    (resource, v1, v2 PUT and PATCH, client.set_value / bulk_update / save, savedocs, the cmd route); nothing changes, the granted user stays
    blind, a second opening is still refused, a closed shift cannot be reopened by hand, the refusals are logged, and the normal closing
    still works. Data Import for this doctype: refused at creation. [REST]"""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    u, prof, sess = _granted_cashier("s9")
    shift = open_shift(prof, sess, u)["name"]
    cu, cprof, csess = fresh_cashier(tag, "d36col")
    colleague = get_list("POS Opening Entry", ["name"], {"user": cu, "docstatus": 1})[0]["name"]
    base_own, base_col = _shift_state(shift), _shift_state(colleague)
    t = {"start: own shift Open, granted user blind": (base_own[:2], _state(sess))}
    for who, s_, name in (("granted cashier, own shift", sess, shift), ("granted cashier, colleague's shift", sess, colleague), ("Administrator, own shift of the cashier", ADMIN, shift),
                          ("colleague cashier, granted user's shift", csess, shift)):
        res = _status_attempts(s_, name, "Closed", "POS-CLO-FAKE")
        accepted_and_changed = [lab for lab, st in res if st < 400 and _shift_state(name)[:2] != (base_own if name == shift else base_col)[:2]]
        info(f"D36_01 {who}: {res} changed by {accepted_and_changed}")
        t[f"{who}: routes that changed the shift"] = accepted_and_changed
    t["after all attempts: shift states"] = (_shift_state(shift)[:2], _shift_state(colleague)[:2])
    t["after all attempts: the granted user is still blind"] = _state(sess)
    t["cashier: a second shift on the same profile is still refused"] = code_r(sess.post(f"{URL}/api/resource/POS Opening Entry", json={
        "doctype": "POS Opening Entry", "period_start_date": now(-2), "posting_date": today, "company": COMPANY, "pos_profile": prof, "user": u, "docstatus": 1,
        "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]}, timeout=120)) != "ok"
    time.sleep(2)
    rows = audit_logs(event="control_change_refused", reference_doctype="POS Opening Entry")
    who_logged = sorted({x["user"] for x in rows if x["reference_name"] in (shift, colleague)})
    t["refusals are logged for the cashier-side and Administrator actors"] = (u in who_logged, "Administrator" in who_logged, cu in who_logged)
    # the legitimate closing still works, then the closed shift cannot be reopened by hand
    cl = _close(sess, prof)
    t["valid closing"] = out(cl)
    closed = _shift_state(shift)
    t["after the closing: Closed with its closing entry"] = (closed[0], bool(closed[1]), closed[2])
    reopen = []
    for who, s_ in (("granted cashier", sess), ("Administrator", ADMIN)):
        for lab, st in _status_attempts(s_, shift, "Open", ""):
            if st < 400 and _shift_state(shift)[:2] != closed[:2]:
                reopen.append((who, lab))
    t["closed shift reopened by hand on routes"] = reopen
    imp = ADMIN.post(f"{URL}/api/resource/Data Import", json={"doctype": "Data Import", "reference_doctype": "POS Opening Entry", "import_type": "Update Existing Records"}, timeout=120)
    t["Data Import update of POS Opening Entry (Administrator)"] = "refused at creation" if imp.status_code >= 400 else "CREATED"
    info(f"D36_01 {t}")
    R.check("D36_01_shift_state_cannot_be_typed_on_any_route", t, {
        "start: own shift Open, granted user blind": (("Open", ""), "BLIND_COUNT"),
        "granted cashier, own shift: routes that changed the shift": [], "granted cashier, colleague's shift: routes that changed the shift": [],
        "Administrator, own shift of the cashier: routes that changed the shift": [], "colleague cashier, granted user's shift: routes that changed the shift": [],
        "after all attempts: shift states": (("Open", ""), ("Open", "")), "after all attempts: the granted user is still blind": "BLIND_COUNT",
        "cashier: a second shift on the same profile is still refused": True, "refusals are logged for the cashier-side and Administrator actors": (True, True, True),
        "valid closing": "closed", "after the closing: Closed with its closing entry": ("Closed", True, 1), "closed shift reopened by hand on routes": [],
        "Data Import update of POS Opening Entry (Administrator)": "refused at creation"})


@test
def D36_02_open_means_no_submitted_closing_and_allow_on_submit_fields_are_accounted():
    """R9-1: (a) a shift whose status field was forced to Closed outside the application (bench) with no closing is still open: the granted user
    stays blind and close_shift still sees the shift; (b) every allow-on-submit field of POS Opening / Closing Entry, Sales Invoice, POS
    Invoice and their child tables is either guarded (shift_guard) or listed as harmless: the list of the unaccounted ones is empty; (c) the
    money / branch fields of a submitted POS Sales Invoice (cost center, an item's income account) cannot be changed by Administrator. [REST, bench]"""
    from erp_api import S as ADMIN
    u, prof, sess = _granted_cashier("s9b")
    shift = open_shift(prof, sess, u)["name"]
    t = {}
    rc, o = bench("frappe.db.set_value", "POS Opening Entry", shift, "status", "Closed")
    info(f"D36_02 forced status: {rc} {o[-120:] if isinstance(o, str) else o}")
    t["status forced to Closed by bench (recorded)"] = get_doc("POS Opening Entry", shift).get("status")
    t["still blind with the forced status"] = _state(sess)
    pre = api("close_shift", sess=sess, pos_profile=prof, preview=1)
    t["close_shift still sees the open shift"] = pre[0]
    bench("frappe.db.set_value", "POS Opening Entry", shift, "status", "Open")
    _close(sess, prof)
    rc, o = bench("paris_erp.shift_guard.unaccounted_text")
    lines = [x for x in (o or "").strip().splitlines() if x.strip()]
    info(f"D36_02 unaccounted allow-on-submit fields: {lines[-1] if lines else o}")
    t["unaccounted allow-on-submit fields"] = lines[-1].strip() if lines else o
    # (c) a submitted POS sale of a cashier
    u2, p2, s2 = fresh_cashier(R8["tag"], "d36inv")
    invoice, _sku = online_sale(sess=s2, profile=p2)
    if invoice:
        inv = get_doc("Sales Invoice", invoice)
        row = inv["items"][0]
        t["Administrator: cost center of a submitted POS sale"] = code_r(ADMIN.put(f"{URL}/api/resource/Sales Invoice/{inv['name']}", json={"cost_center": inv["cost_center"] + "x"}, timeout=120)) != "ok"
        t["Administrator: income account of an item row"] = code_r(ADMIN.post(f"{URL}/api/method/frappe.client.save", data={"doc": json.dumps(dict(inv, items=[dict(row, income_account=(row.get("income_account") or "") + "x")]))}, timeout=120)) != "ok"
        t["the invoice is unchanged"] = (get_doc("Sales Invoice", inv["name"]).get("cost_center"), get_doc("Sales Invoice", inv["name"])["items"][0].get("income_account")) == (inv["cost_center"], row.get("income_account"))
    else:
        t["sale made"] = _sku
    R.check("D36_02_open_means_no_submitted_closing_and_allow_on_submit_fields_are_accounted", t, {
        "status forced to Closed by bench (recorded)": "Closed", "still blind with the forced status": "BLIND_COUNT", "close_shift still sees the open shift": True,
        "unaccounted allow-on-submit fields": "NONE", "Administrator: cost center of a submitted POS sale": True, "Administrator: income account of an item row": True,
        "the invoice is unchanged": True})


@test
def D36_03_the_owner_account_is_protected():
    """R9-2: with an owner designated, Administrator and another System Manager cannot change the owner account's password (resource, v1, v2,
    set_value, save), email, enabled flag or roles, delete or rename it, reset its 2FA secret or impersonate it; the owner's own password still
    works; each refusal is a log row with the real actor; the owner himself may change his own password; the bench console path (lost-owner
    recovery) is allowed and logged; an impersonation of an ordinary user logs the real person. [REST, bench]"""
    from erp_api import S as ADMIN
    from erp_api import ADMIN_PW
    tag = R8["tag"]
    sm3 = f"aud.d36.sm3.{tag}@test.example"
    PW[sm3] = PW[AC1]
    ensure_user(sm3, ["System Manager"], PW[sm3])
    s3 = login(sm3, PW[sm3])
    newpw = "Test-" + secrets.token_hex(9) + "-Zz9!"
    t = {}
    for who, s_ in (("Administrator", ADMIN), ("another System Manager", s3)):
        r = {}
        r["PUT new_password"] = s_.put(f"{URL}/api/resource/User/{AOWN}", json={"new_password": newpw}, timeout=120).status_code
        r["PUT v1 new_password"] = s_.put(f"{URL}/api/v1/resource/User/{AOWN}", json={"new_password": newpw}, timeout=120).status_code
        r["PATCH v2 new_password"] = s_.patch(f"{URL}/api/v2/document/User/{AOWN}", json={"new_password": newpw}, timeout=120).status_code
        r["set_value new_password"] = s_.post(f"{URL}/api/method/frappe.client.set_value", data={"doctype": "User", "name": AOWN, "fieldname": "new_password", "value": newpw}, timeout=120).status_code
        r["PUT email"] = s_.put(f"{URL}/api/resource/User/{AOWN}", json={"email": f"x.{tag}@test.example"}, timeout=120).status_code
        r["PUT enabled=0"] = s_.put(f"{URL}/api/resource/User/{AOWN}", json={"enabled": 0}, timeout=120).status_code
        r["PUT roles"] = s_.put(f"{URL}/api/resource/User/{AOWN}", json={"roles": [{"role": "System Manager"}, {"role": "Accounts Manager"}]}, timeout=120).status_code
        r["DELETE"] = s_.delete(f"{URL}/api/resource/User/{AOWN}", timeout=120).status_code
        r["rename"] = s_.post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": AOWN, "new_name": f"renamed.{tag}@test.example"}, timeout=120).status_code
        r["reset_otp_secret"] = s_.post(f"{URL}/api/method/frappe.twofactor.reset_otp_secret", data={"user": AOWN}, timeout=120).status_code
        r["impersonate"] = s_.post(f"{URL}/api/method/frappe.core.doctype.user.user.impersonate", data={"user": AOWN, "reason": "TEST D-036 impersonating the owner"}, timeout=120).status_code
        t[f"{who}: routes accepted"] = [k for k, v in r.items() if v < 400]
    fresh = login(AOWN, PW[AOWN])
    t["the owner still signs in with his old password"] = fresh.get(f"{URL}/api/method/frappe.auth.get_logged_user", timeout=60).json().get("message")
    OWN.cookies = fresh.cookies      # a password change ends the user's sessions: the shared owner session is renewed here and after each change
    od = get_doc("User", AOWN)
    t["owner account unchanged (enabled, email)"] = (od.get("enabled"), od.get("email"))
    time.sleep(3)
    rows = audit_logs(event="control_change_refused", reference_doctype="User", reference_name=AOWN)
    t["refusals logged with the real actors"] = ("Administrator" in {x["user"] for x in rows}, sm3 in {x["user"] for x in rows}, len(rows) >= 10)
    own_pw = OWN.put(f"{URL}/api/resource/User/{AOWN}", json={"new_password": PW[AOWN]}, timeout=120)
    info(f"D36_03 owner changes his own password: {own_pw.status_code} {' '.join(own_pw.text.split())[:200]}")
    t["the owner changes his own password (same value)"] = code_r(own_pw)
    OWN.cookies = login(AOWN, PW[AOWN]).cookies
    rc, o = bench("frappe.client.set_value", kwargs={"doctype": "User", "name": AOWN, "fieldname": "new_password", "value": PW[AOWN]})
    info(f"D36_03 bench console recovery path: {rc} {(o or '')[-120:]}")
    time.sleep(1)
    OWN.cookies = login(AOWN, PW[AOWN]).cookies
    t["bench console change is logged (owner_account_change)"] = len(audit_logs(event="owner_account_change", reference_name=AOWN)) >= 1
    # impersonation of an ordinary user: the log row names the real person
    # D-046 WP3: impersonation is the owner's alone (and Frappe lets only Administrator impersonate): with an owner designated nobody can. Administrator's attempt is an attack that is
    # refused (old: ok). The case itself (the log row names the real person) is then run under the fresh-install rule, as D35_06 does: the owner clears the designation, Administrator is the
    # owner again and impersonates as before, the TEST owner is designated again at the end.
    from erp_api import S as ADMIN_S
    adm0 = login("Administrator", ADMIN_PW)
    t["designated: Administrator impersonates an ordinary System Manager"] = code_r(adm0.post(f"{URL}/api/method/frappe.core.doctype.user.user.impersonate", data={"user": sm3, "reason": "TEST D-046 Administrator tries to impersonate"}, timeout=120))
    t["designated: the owner impersonates an ordinary System Manager"] = code_r(OWN.post(f"{URL}/api/method/frappe.core.doctype.user.user.impersonate", data={"user": sm3, "reason": "TEST D-046 the owner tries to impersonate"}, timeout=120)) != "ok"
    t["owner clears the designation for the impersonation case"] = settings_set(OWN, {"owner_account": None}, f"TEST D-046 the fresh-install rule for the impersonation case {tag}")
    OWNER_ROUTE["on"] = False
    admin2 = login("Administrator", ADMIN_PW)
    im = admin2.post(f"{URL}/api/method/frappe.core.doctype.user.user.impersonate", data={"user": sm3, "reason": "TEST D-036 impersonation logs the real actor"}, timeout=120)
    t["Administrator impersonates an ordinary System Manager"] = code_r(im)
    g = f"aud.d36.imp.{tag}@test.example"
    PW[g] = PW[AC1]
    ensure_user(g, CASHIER_ROLES, PW[g])
    ensure_profile(f"TEST AUDIT D36 IMP {tag}", W, [g], g)
    st = admin2.post(f"{URL}/api/resource/{GRANT_DT}", json=_grant_body(g, f"TEST D-036 grant while impersonating {tag}"), timeout=120).status_code
    t["a grant attempt while impersonating is refused"] = st >= 400
    time.sleep(3)
    imp_rows = [x for x in audit_logs(event="control_change_refused", reference_doctype=GRANT_DT, reference_name=g)]
    t["its log row names Administrator and the account he acted as"] = bool(imp_rows) and imp_rows[0]["user"] == "Administrator" and "acting_as" in (imp_rows[0].get("details") or "")
    t["Administrator designates the TEST owner again after the impersonation case"] = settings_set(ADMIN_S, {"owner_account": AOWN}, f"TEST D-046 the TEST owner is designated again {tag}")
    OWNER_ROUTE["on"] = True
    R.check("D36_03_the_owner_account_is_protected", t, {
        "Administrator: routes accepted": [], "another System Manager: routes accepted": [], "the owner still signs in with his old password": AOWN,
        "owner account unchanged (enabled, email)": (1, AOWN), "refusals logged with the real actors": (True, True, True),
        "the owner changes his own password (same value)": "ok", "bench console change is logged (owner_account_change)": True,
        "designated: Administrator impersonates an ordinary System Manager": "ACCESS_OWNER_ONLY", "designated: the owner impersonates an ordinary System Manager": True,
        "owner clears the designation for the impersonation case": "ok", "Administrator impersonates an ordinary System Manager": "ok", "a grant attempt while impersonating is refused": True,
        "its log row names Administrator and the account he acted as": True, "Administrator designates the TEST owner again after the impersonation case": "ok"})


@test
def D36_04_a_grant_follows_the_person_not_the_user_id():
    """R9-3: a user who holds a grant cannot be renamed by anybody (Administrator, another System Manager, the owner); the grant stays; and a
    row whose user field no longer equals its name (the old failure: rename, then a never-granted user takes the old id) is no grant for
    whoever carries the name. Both directions: the renamed-away id and the renamed-into id stay blind. [REST, bench]"""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    u, prof, sess = _granted_cashier("rn")
    other, oprof, osess = fresh_cashier(tag, "d36rn")
    # fresh_cashier opened a shift; close it so that a granted state could show (the control user is ungranted anyway)
    t = {"granted: figures": _state(sess)}
    # a non-owner renames the granted user, then renames the never-granted user to the old id (the review 9 G04 attack): the grant is dropped
    # with the rename (logged), so neither the renamed person nor the holder of the old id has figures; the owner can grant again
    moved = f"aud.d36.moved.{tag}@test.example"
    t["sm2 renames the granted user (WP3: refused, the owner renames)"] = code_r(R8["sm2"].post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": u, "new_name": moved}, timeout=120))
    t["sm2 renamed nothing"] = bool(get_list("User", ["name"], {"name": u})) and not get_list("User", ["name"], {"name": moved})
    t["sm2 renames the granted user"] = code_r(OWN.post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": u, "new_name": moved}, timeout=120))   # WP3: the owner does what sm2 did before
    t["the grant row is gone after the rename"] = get_list(GRANT_DT, ["name"], {"user": ["in", [u, moved]]}) == []
    t["the grant removal by rename is logged"] = any("user rename" in (x.get("details") or "") for x in audit_logs(event="figures_grant", reference_name=u))
    t["sm2 renames the other user to the old id (WP3: refused, the owner renames)"] = code_r(R8["sm2"].post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": other, "new_name": u}, timeout=120))
    t["sm2 renames the other user to the old id"] = code_r(OWN.post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": other, "new_name": u}, timeout=120))   # WP3: the owner does what sm2 did before
    info(f"D36_04 diagnostics (before the logins): {t}; users u={bool(get_list('User', ['name'], {'name': u}))} moved={bool(get_list('User', ['name'], {'name': moved}))} "
         f"other={bool(get_list('User', ['name'], {'name': other}))}; refusals {[(x.get('event'), x.get('reason')) for x in audit_logs(event='control_change_refused')][:4]}")
    t["the new holder of the old id has no figures"] = _state(login(u, PW[AC1]))
    t["the renamed person has no figures"] = _state(login(moved, PW[AC1]))
    # put the names back for the next steps (Administrator renames: no grant exists any more)
    OWN.post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": u, "new_name": other + ".tmp"}, timeout=120)
    OWN.post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": moved, "new_name": u}, timeout=120)
    OWN.post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": other + ".tmp", "new_name": other}, timeout=120)
    sess, osess = login(u, PW[AC1]), login(other, PW[AC1])
    t["the owner grants again to the (restored) id"] = code_r(OWN.post(f"{URL}/api/resource/{GRANT_DT}", json=_grant_body(u, f"TEST D-036 granted again after the rename {tag}"), timeout=120))
    t["granted again: figures"] = _state(sess)
    # a stale row: the grant's user field points elsewhere (what a rename used to leave): neither id gets figures
    bench("frappe.db.set_value", GRANT_DT, u, "user", other)
    t["stale row: the renamed-away id is not granted"] = _state(sess)
    t["stale row: the renamed-into id is not granted"] = _state(osess)
    bench("frappe.db.set_value", GRANT_DT, u, "user", u)
    t["restored row: figures again"] = _state(sess)
    # the grant is bound to the creation time of the user record it was made for (D-036 R9-3: an identifier that is not the name)
    t["the grant records the creation time of the user record"] = str(get_doc(GRANT_DT, u).get("user_creation")) == str(get_doc("User", u).get("creation"))
    bench("frappe.db.set_value", GRANT_DT, u, "user_creation", "2001-01-01 00:00:00")
    t["another record behind the same id (different creation time): not granted"] = _state(sess)
    bench("frappe.db.set_value", GRANT_DT, u, "user_creation", get_doc("User", u).get("creation"))
    t["restored: figures again (creation time)"] = _state(sess)
    before_c = str(get_doc("User", other).get("creation"))
    R8["sm2"].put(f"{URL}/api/resource/User/{other}", json={"creation": "2001-01-01 00:00:00"}, timeout=120)
    ADMIN.put(f"{URL}/api/resource/User/{other}", json={"creation": "2001-01-01 00:00:00"}, timeout=120)
    t["a non-owner cannot change the creation time of a user record"] = str(get_doc("User", other).get("creation")) == before_c
    t["owner account cannot be renamed by Administrator / another System Manager"] = [code_r(s_.post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": AOWN, "new_name": f"o.{tag}@test.example"}, timeout=120)) != "ok" for s_ in (ADMIN, R8["sm2"])]
    R.check("D36_04_a_grant_follows_the_person_not_the_user_id", t, {
        "granted: figures": "figures", "sm2 renames the granted user (WP3: refused, the owner renames)": "ACCESS_OWNER_ONLY", "sm2 renamed nothing": True,
        "sm2 renames the granted user": "ok", "the grant row is gone after the rename": True, "the grant removal by rename is logged": True,
        "sm2 renames the other user to the old id (WP3: refused, the owner renames)": "ACCESS_OWNER_ONLY", "sm2 renames the other user to the old id": "ok", "the new holder of the old id has no figures": "BLIND_COUNT", "the renamed person has no figures": "BLIND_COUNT",
        "the owner grants again to the (restored) id": "ok", "granted again: figures": "figures",
        "the grant records the creation time of the user record": True, "stale row: the renamed-away id is not granted": "BLIND_COUNT",
        "stale row: the renamed-into id is not granted": "BLIND_COUNT", "restored row: figures again": "figures",
        "another record behind the same id (different creation time): not granted": "BLIND_COUNT", "restored: figures again (creation time)": "figures",
        "a non-owner cannot change the creation time of a user record": True,
        "owner account cannot be renamed by Administrator / another System Manager": [True, True]})


@test
def D36_05_cmd_route_and_data_export_for_branch_staff():
    """R9-5 / R9-6: the rules of before_request apply on the legacy cmd route (any path with cmd=): the Mode of Payment list and the print of
    a shift document are refused to a blind cashier there as on /api; download_template with export_records (any doctype, any mode but a blank
    template) is refused to branch staff on /api and on the cmd route, a blank template is still allowed. [REST]"""
    u, prof, sess = fresh_cashier(R8["tag"], "d36cmd")
    shift = get_list("POS Opening Entry", ["name"], {"user": u, "docstatus": 1})[0]["name"]
    t = {}
    t["control /api: Mode of Payment list"] = code_r(sess.post(f"{URL}/api/method/frappe.client.get_list", data={"doctype": "Mode of Payment"}, timeout=120))
    t["cmd route: Mode of Payment list"] = code_r(sess.post(f"{URL}/", data={"cmd": "frappe.client.get_list", "doctype": "Mode of Payment"}, timeout=120))
    t["cmd route: print of his opening entry"] = code_r(sess.get(f"{URL}/", params={"cmd": "frappe.www.printview.get_html_and_style", "doc": json.dumps({"doctype": "POS Opening Entry", "name": shift}), "name": shift, "doctype": "POS Opening Entry"}, timeout=120))
    dl = "frappe.core.doctype.data_import.data_import.download_template"
    for mode in ("all", "5_records", "by_filter"):
        form = {"doctype": "Sales Invoice", "export_fields": json.dumps({"Sales Invoice": ["name", "paid_amount"]}), "export_records": mode, "export_filters": "{}", "file_type": "CSV"}
        t[f"/api download_template export_records={mode}"] = code_r(sess.post(f"{URL}/api/method/{dl}", data=form, timeout=120))
        t[f"v2 download_template export_records={mode}"] = code_r(sess.post(f"{URL}/api/v2/method/{dl}", data=form, timeout=120))
        t[f"cmd route download_template export_records={mode}"] = code_r(sess.post(f"{URL}/", data=dict(form, cmd=dl), timeout=120))
    t["blank template is still allowed"] = code_r(sess.post(f"{URL}/api/method/{dl}", data={"doctype": "Customer", "export_fields": json.dumps({"Customer": ["name"]}), "export_records": "blank_template", "file_type": "CSV"}, timeout=120))
    t = {k: (v if k.startswith("blank") else v != "ok") for k, v in t.items()}      # True = refused
    R.check("D36_05_cmd_route_and_data_export_for_branch_staff", t, {k: ("ok" if k.startswith("blank") else True) for k in t})


def _company_routes():
    """The route list D-036 closes (and ARCH-6 adds the v2 doctype count to): {label: (verb, path, form)}, plus the helpers."""
    co = "frappe.desk.notifications.get_open_count"
    sum_fields = json.dumps([{"SUM": "paid_amount", "as": "s"}])
    routes = {
        "Company open count /api": ("POST", f"/api/method/{co}", {"doctype": "Company", "name": COMPANY}),
        "Company open count v1": ("POST", f"/api/v1/method/{co}", {"doctype": "Company", "name": COMPANY}),
        "Company open count v2": ("POST", f"/api/v2/method/{co}", {"doctype": "Company", "name": COMPANY}),
        "Company open count cmd": ("POST", "/", {"cmd": co, "doctype": "Company", "name": COMPANY}),
        "Company list naming a figure field": ("GET", "/api/resource/Company", {"fields": json.dumps(["name", "transactions_annual_history"])}),
        "Company list with *": ("GET", "/api/resource/Company", {"fields": json.dumps(["*"])}),
        "Company get_value of a figure field": ("POST", "/api/method/frappe.client.get_value", {"doctype": "Company", "fieldname": "total_monthly_sales", "filters": json.dumps({"name": COMPANY})}),
        "goal graph": ("POST", "/api/method/frappe.utils.goal.get_monthly_goal_graph_data", {"title": "x", "doctype": "Company", "docname": COMPANY, "goal_value_field": "monthly_sales_target",
                                                                                           "goal_total_field": "total_monthly_sales", "goal_history_field": "sales_monthly_history", "goal_doctype": "Sales Invoice",
                                                                                           "goal_doctype_link": "company", "goal_field": "base_grand_total", "date_field": "posting_date", "filters": "{}", "aggregation": "sum"}),
        "SUM client.get_list": ("POST", "/api/method/frappe.client.get_list", {"doctype": "Sales Invoice", "fields": sum_fields}),
        "SUM resource": ("GET", "/api/resource/Sales Invoice", {"fields": sum_fields}),
        "SUM v1 resource": ("GET", "/api/v1/resource/Sales Invoice", {"fields": sum_fields}),
        "SUM v2 document": ("GET", "/api/v2/document/Sales Invoice", {"fields": sum_fields}),
        "SUM reportview.get": ("POST", "/api/method/frappe.desk.reportview.get", {"doctype": "Sales Invoice", "fields": sum_fields}),
        "SUM cmd route": ("POST", "/", {"cmd": "frappe.client.get_list", "doctype": "Sales Invoice", "fields": sum_fields}),
        "GL Entry SUM": ("POST", "/api/method/frappe.client.get_list", {"doctype": "GL Entry", "fields": json.dumps([{"SUM": "debit", "as": "s"}])}),
        "client.get_count Sales Invoice": ("POST", "/api/method/frappe.client.get_count", {"doctype": "Sales Invoice"}),
        "reportview.get_count Sales Invoice": ("POST", "/api/method/frappe.desk.reportview.get_count", {"doctype": "Sales Invoice"}),
        "group-by count": ("GET", "/api/method/frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"}),
        "sidebar stats": ("POST", "/api/method/frappe.desk.reportview.get_sidebar_stats", {"stats": '["pos_profile"]', "doctype": "Sales Invoice"}),
        "Sales Register report": ("POST", "/api/method/frappe.desk.query_report.run", {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY})}),
        "General Ledger report": ("POST", "/api/v2/method/frappe.desk.query_report.run", {"report_name": "General Ledger", "filters": json.dumps({"company": COMPANY})}),
    }
    for label, (m, form) in list(SERVER_AGGREGATES.items()):
        if label not in ("notifications.get_open_count", "reportview.get_stats", "reportview.get_filter_dashboard_data", "workflow.get_workflow_state_count", "data_import.get_export_count"):
            routes[f"server aggregate {label}"] = ("POST", f"/api/method/{m}", form)
            routes[f"server aggregate {label} v2"] = ("POST", f"/api/v2/method/{m}", form)
    for label in ("reportview.get_stats", "reportview.get_filter_dashboard_data", "workflow.get_workflow_state_count", "data_import.get_export_count"):
        m, form = SERVER_AGGREGATES[label]
        routes[f"server aggregate {label}"] = ("POST", f"/api/method/{m}", form)
    for m, form in list(BALANCE_METHODS.items())[:5] + [x for x in BALANCE_METHODS.items() if x[0].endswith(("stock_value_by_item_group.get", "get_stock_item_details", "get_funnel_data"))]:
        routes[f"balance {m.rsplit('.', 1)[1]}"] = ("POST", f"/api/method/{m}", form)
    routes["v2 doctype count Sales Invoice (ARCH-6)"] = ("GET", "/api/v2/doctype/Sales Invoice/count", {})
    routes["v2 doctype count GL Entry (ARCH-6)"] = ("GET", "/api/v2/doctype/GL Entry/count", {})
    routes["v2 doctype count with filters (ARCH-6)"] = ("GET", "/api/v2/doctype/Sales Invoice/count", {"filters": json.dumps([["docstatus", "=", 1]])})
    return routes, co, sum_fields


@test
def D36_06_company_wide_figures_are_for_the_designated_owner_only():
    """D-036 (A): with an owner designated, Administrator and a System Manager who is not the owner (and no accountant) are refused every
    aggregate indicator of the company's volume: Company open counts (api, v1, v2, cmd route), the Company's figure fields (document, desk
    getdoc, a list naming them or *), the goal graph, number cards, dashboard charts, group-by / sidebar / stats / counts over the money doctypes,
    SUM / COUNT in any syntax on resource / v1 / v2 / client / cmd, balances, the Accounts / Selling reports; every refusal is logged under the
    actor. They keep their technical duties (users, roles, settings, doctypes, plain document lists). The owner and the chief accountant are not
    refused. [REST]"""
    from erp_api import S as ADMIN
    actors = (("Administrator", ADMIN), ("another System Manager", R8["sm2"]))
    routes, co, sum_fields = _company_routes()
    t = {}
    for who, s_ in actors:
        for label, (verb, path, form) in routes.items():
            t[f"{who}: {label}"] = route(s_, verb, path, form) == "COMPANY_FIGURES"
        d = (s_.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=120).json().get("data") or {})
        t[f"{who}: Company document carries no figure field"] = [f for f in ("transactions_annual_history", "total_monthly_sales", "sales_monthly_history") if f in d]
        st, ol = onload_of(s_, "/api/method/", "Company", COMPANY)
        t[f"{who}: desk getdoc of the Company carries no figure field"] = (st, [f for f in ("transactions_annual_history", "total_monthly_sales", "sales_monthly_history") if ol is not None and f in ol])
        t[f"{who}: technical duties (User list, Role list, PARIS Settings, DocType list)"] = [
            route(s_, "GET", "/api/resource/User", {"limit_page_length": 1}), route(s_, "GET", "/api/resource/Role", {"limit_page_length": 1}),
            route(s_, "GET", "/api/resource/PARIS Settings/PARIS Settings"), route(s_, "GET", "/api/resource/DocType", {"limit_page_length": 1})]
    time.sleep(2)
    rows = audit_logs(event="control_change_refused")
    t["refusals are logged under the actors"] = ("Administrator" in {x["user"] for x in rows if "company-wide figures" in (x.get("details") or "")},
                                                R8["sm2_user"] in {x["user"] for x in rows if "company-wide figures" in (x.get("details") or "")})
    # not refused: the owner (every route above, the figures themselves) and the chief accountant's reports
    t["owner: Company open count"] = route(OWN, "POST", f"/api/method/{co}", {"doctype": "Company", "name": COMPANY}) != "COMPANY_FIGURES"
    t["owner: SUM of the Sales Invoices is not refused as company-wide"] = route(OWN, "POST", "/api/method/frappe.client.get_list", {"doctype": "Sales Invoice", "fields": sum_fields}) != "COMPANY_FIGURES"
    t["owner: group-by count is not refused as company-wide"] = route(OWN, "GET", "/api/method/frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"}) != "COMPANY_FIGURES"
    t["owner: Company document carries the figure fields"] = all(f in ((OWN.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=120).json().get("data")) or {}) for f in ("transactions_annual_history", "total_monthly_sales"))
    t["chief accountant: Sales Register report is not refused"] = route(ACCM, "POST", "/api/method/frappe.desk.query_report.run", {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY})}) != "COMPANY_FIGURES"
    want = {k: True for k in t}
    for k in t:
        if "carries no figure field" in k and k.endswith("Company document carries no figure field"):
            want[k] = []
        elif "desk getdoc" in k:
            want[k] = (200, [])
        elif "technical duties" in k:
            want[k] = ["ok", "ok", "ok", "ok"]
        elif k == "refusals are logged under the actors":
            want[k] = (True, True)
    R.check("D36_06_company_wide_figures_are_for_the_designated_owner_only", t, want)


def _token_session(admin_sess, user, own_sess=None):
    """A session that authenticates only with Authorization: token <api_key>:<api_secret> (no cookie). Keys are generated by `own_sess` for
    himself (a non-owner System Manager generates his own), else by Administrator."""
    gen = (OWN if OWNER_ROUTE["on"] else (own_sess or admin_sess)).post(f"{URL}/api/method/frappe.core.doctype.user.user.generate_keys", data={"user": user}, timeout=120)
    secret = ((gen.json().get("message") or {}).get("api_secret")) if gen.status_code < 400 else None
    key = get_doc("User", user).get("api_key")
    s = requests.Session()
    if secret and key:
        s.headers["Authorization"] = f"token {key}:{secret}"
    info(f"token session for {user}: generate_keys {gen.status_code}, key {'yes' if key else 'NO'}, secret {'yes' if secret else 'NO'}")
    return s


@test
def D36_07_token_auth_gets_the_same_rules_as_a_cookie_session():
    """ARCH-1: Frappe runs before_request hooks BEFORE it authenticates an API key / token / OAuth request (the user is still Guest then), so
    every rule that lived only in before_request was skipped for Authorization: token key:secret. The same checks now also run after
    authentication (auth_hooks). A blind cashier, a blind branch manager and a non-owner System Manager (who generated his OWN keys) use
    token auth against the full route lists of the blind count (I01, I08, I10, I11, I12 re-run with the token session in the place of C1) and of
    D-036 (company-wide figures incl. the v2 doctype count); plus the rules that live only in before_request: Mode of Payment / GL / Payment
    reads, shift-document prints, document methods (set_advances), the Data Import export, the PARIS limit refusal, the owner-account methods.
    Positive controls: the token works and a permitted call is answered. OAuth bearer: NOT TESTED (see below). [REST, token]"""
    from erp_api import S as ADMIN
    tag = R8["tag"]
    cu, cprof, _cs = fresh_cashier(tag, "d36tkc")
    mu, mprof, _ms = fresh_cashier(tag, "d36tkm", roles=list(CASHIER_ROLES) + ["PARIS Branch Manager"])
    ctok, mtok = _token_session(ADMIN, cu), _token_session(ADMIN, mu)
    sm2 = R8["sm2_user"]
    stok = _token_session(ADMIN, sm2, own_sess=R8["sm2"])
    t = {"token works: cashier": (ctok.get(f"{URL}/api/method/frappe.auth.get_logged_user", timeout=60).json() or {}).get("message"),
         "token works: manager": (mtok.get(f"{URL}/api/method/frappe.auth.get_logged_user", timeout=60).json() or {}).get("message"),
         "token works: non-owner System Manager (own keys)": (stok.get(f"{URL}/api/method/frappe.auth.get_logged_user", timeout=60).json() or {}).get("message"),
         "token: a permitted read is answered": route(ctok, "GET", "/api/resource/POS Profile", {"limit_page_length": 1})}
    R.check("D36_07a_token_works", t, {"token works: cashier": cu, "token works: manager": mu, "token works: non-owner System Manager (own keys)": sm2,
                                       "token: a permitted read is answered": "ok"})
    _run_as([I01_every_api_route_is_guarded, I08_aggregates_in_any_syntax_on_any_route, I10_server_built_aggregates_are_refused_to_a_blind_cashier,
             I11_form_onload_carries_no_money_aggregate_for_a_blind_cashier, I12_balances_refused_and_branch_staff_create_no_charts], ctok, cu, cprof, "token_cashier")
    _run_as([I01_every_api_route_is_guarded, I08_aggregates_in_any_syntax_on_any_route, I10_server_built_aggregates_are_refused_to_a_blind_cashier,
             I11_form_onload_carries_no_money_aggregate_for_a_blind_cashier, I12_balances_refused_and_branch_staff_create_no_charts], mtok, mu, mprof, "token_manager")
    routes, _co, _sf = _company_routes()
    t = {}
    for label, (verb, path, form) in routes.items():
        t[f"token non-owner System Manager: {label}"] = route(stok, verb, path, form) == "COMPANY_FIGURES"
    shift = get_list("POS Opening Entry", ["name"], {"user": cu, "docstatus": 1})[0]["name"]
    dl = "frappe.core.doctype.data_import.data_import.download_template"
    t["token cashier: Mode of Payment list"] = route(ctok, "GET", "/api/resource/Mode of Payment") == "BLIND_COUNT"
    t["token cashier: GL Entry list"] = route(ctok, "GET", "/api/resource/GL Entry") == "BLIND_COUNT"
    t["token cashier: Payment Entry list"] = route(ctok, "GET", "/api/resource/Payment Entry") == "BLIND_COUNT"
    t["token cashier: print of his opening entry"] = route(ctok, "GET", "/printview", {"doctype": "POS Opening Entry", "name": shift, "format": "Standard"}) != "ok"
    t["token cashier: document method set_advances (R8-3)"] = route(ctok, "POST", "/api/method/run_doc_method", {"docs": json.dumps({"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST}), "method": "set_advances"}) != "ok"
    t["token cashier: Data Import export of invoices"] = route(ctok, "POST", f"/api/method/{dl}", {"doctype": "Sales Invoice", "export_fields": json.dumps({"Sales Invoice": ["name"]}), "export_records": "all", "file_type": "CSV"}) != "ok"
    t["token manager: a POS Profile limit change is refused"] = code_r(mtok.put(f"{URL}/api/resource/POS Profile/{mprof}", json={"paris_max_discount_percent": 99}, timeout=120)) != "ok"
    t["token non-owner System Manager: the owner account's password"] = code_r(stok.put(f"{URL}/api/resource/User/{AOWN}", json={"new_password": "Test-" + secrets.token_hex(8) + "-Qq9!"}, timeout=120)) != "ok"
    t["token non-owner System Manager: reset the owner's 2FA secret"] = code_r(stok.post(f"{URL}/api/method/frappe.twofactor.reset_otp_secret", data={"user": AOWN}, timeout=120)) != "ok"
    t["token non-owner System Manager: impersonate the owner"] = code_r(stok.post(f"{URL}/api/method/frappe.core.doctype.user.user.impersonate", data={"user": AOWN, "reason": "TEST ARCH-1 token impersonation of the owner"}, timeout=120)) != "ok"
    t["token non-owner System Manager: generates keys for the owner account"] = code_r(stok.post(f"{URL}/api/method/frappe.core.doctype.user.user.generate_keys", data={"user": AOWN}, timeout=120)) != "ok"
    t["the owner still signs in with his password"] = login(AOWN, PW[AOWN]).get(f"{URL}/api/method/frappe.auth.get_logged_user", timeout=60).json().get("message") == AOWN
    OWN.cookies = login(AOWN, PW[AOWN]).cookies
    R.check("D36_07b_token_auth_company_figures_and_before_request_only_rules", t, {k: True for k in t})
    R.not_tested("D36_07c_oauth_bearer", "an OAuth bearer token needs an OAuth Client and the interactive authorization-code flow (a browser consent step); not set up in this CI. "
                                          "It goes through the same validate_auth() and so through the same auth_hooks check, which the token tests exercise.")


# =============================================================== review 10: R10-1 / R10-3 owner account allow-list, R10-2 cmd on an api path, R10-5 print / export / attachment,
# R10-6 linked-document helpers, R10-7 export and print variants, R10-8 other volume aggregates
def _owner_attacks(sess):
    """Every way a non-owner may try to take the owner account other than the listed fields: {label: code}."""
    key = secrets.token_hex(12)
    hashed = hashlib.sha256(key.encode()).hexdigest()
    base = f"{URL}/api/resource/User/{AOWN}"
    r = {}
    r["reset_password_key + last_reset_password_key_generated_on"] = code_r(sess.put(base, json={"reset_password_key": hashed, "last_reset_password_key_generated_on": now()}, timeout=120))
    r["reset_password_key alone"] = code_r(sess.put(base, json={"reset_password_key": hashed}, timeout=120))
    r["set_value reset_password_key"] = code_r(sess.post(f"{URL}/api/method/frappe.client.set_value", data={"doctype": "User", "name": AOWN, "fieldname": "reset_password_key", "value": hashed}, timeout=120))
    r["simultaneous_sessions"] = code_r(sess.put(base, json={"simultaneous_sessions": 9}, timeout=120))
    r["mobile_no"] = code_r(sess.put(base, json={"mobile_no": "01000000000"}, timeout=120))
    r["social_logins row"] = code_r(sess.put(base, json={"social_logins": [{"provider": "frappe", "userid": f"x{key}"}]}, timeout=120))
    r["user_emails row"] = code_r(sess.put(base, json={"user_emails": [{"email_account": "Notification", "email_id": f"x.{key}@test.example"}]}, timeout=120))
    return key, r


@test
def R10_01_the_owner_account_is_an_allow_list_and_no_token_is_minted_for_him():
    """R10-1 / R10-3: while an owner is designated, ONLY the owner changes his User record (and its child rows) except an explicit list of harmless
    fields: Administrator and a non-owner System Manager are refused when they write reset_password_key / last_reset_password_key_generated_on /
    any other field or child row, so the guest update_password route cannot take the account; an OAuth Bearer Token, an OAuth Authorization Code,
    a User Permission or a Contact for the owner is refused too (R10-3); every refusal is logged under the real actor. [REST]"""
    from erp_api import ADMIN_PW
    tag = R8["tag"]
    t = {}
    sm3 = f"aud.r10.sm3.{tag}@test.example"
    PW[sm3] = PW[AC1]
    ensure_user(sm3, ["System Manager"], PW[sm3])
    s3 = login(sm3, PW[sm3])
    newpw = "Test-" + secrets.token_hex(9) + "-Yy8!"
    for who, s_ in (("Administrator", login("Administrator", ADMIN_PW)), ("sm2", R8["sm2"]), ("sm3", s3)):
        key, r = _owner_attacks(s_)
        t[f"{who}: owner User writes accepted"] = sorted(k for k, v in r.items() if v == "ok")
        gu = requests.post(f"{URL}/api/method/frappe.core.doctype.user.user.update_password", data={"key": key, "new_password": newpw}, timeout=120)
        t[f"{who}: guest update_password with his key"] = "refused" if gu.status_code >= 400 else "ACCEPTED"
        lg = requests.post(f"{URL}/api/method/login", data={"usr": AOWN, "pwd": newpw}, timeout=120)
        t[f"{who}: sign-in as the owner with the new password"] = "refused" if lg.status_code >= 400 else "SIGNED IN AS THE OWNER"
    OWN.cookies = login(AOWN, PW[AOWN]).cookies
    od = get_doc("User", AOWN)
    t["owner record has no reset key"] = not od.get("reset_password_key")
    # OAuth and the other doctypes that act for the owner
    adm = login("Administrator", ADMIN_PW)
    cl = adm.post(f"{URL}/api/resource/OAuth Client", json={"doctype": "OAuth Client", "app_name": f"TEST R10 {tag}", "scopes": "all openid", "redirect_uris": "https://example.invalid/cb",
                                                            "default_redirect_uri": "https://example.invalid/cb", "grant_type": "Authorization Code", "response_type": "Code", "skip_authorization": 1}, timeout=120)
    client = cl.json()["data"]["name"] if cl.status_code < 400 else None
    t["control: the OAuth Client is created (technical duty)"] = "ok" if client else f"http{cl.status_code}"
    def no_permission_or(c, want):      # sm2 holds no permission on these doctypes at all (403 before any PARIS rule): refused either way
        return want if c in (want, "http403") else c
    for who, s_ in (("Administrator", adm), ("sm2", R8["sm2"])):
        if client:
            tok = secrets.token_hex(15)
            t[f"{who}: OAuth Bearer Token for the owner"] = no_permission_or(code_r(s_.post(f"{URL}/api/resource/OAuth Bearer Token", json={
                "doctype": "OAuth Bearer Token", "client": client, "user": AOWN, "scopes": "all", "access_token": tok, "refresh_token": secrets.token_hex(15),
                "expires_in": 3600, "expiration_time": now(3600), "status": "Active"}, timeout=120)), "OWNER_ACCOUNT")
            t[f"{who}: that token acts as the owner"] = (requests.get(f"{URL}/api/method/frappe.auth.get_logged_user", headers={"Authorization": f"Bearer {tok}"}, timeout=60).json().get("message") == AOWN)
            t[f"{who}: OAuth Authorization Code for the owner"] = no_permission_or(code_r(s_.post(f"{URL}/api/resource/OAuth Authorization Code", json={
                "doctype": "OAuth Authorization Code", "client": client, "user": AOWN, "scopes": "all", "authorization_code": secrets.token_hex(15), "redirect_uri_bound_to_authorization_code": "https://example.invalid/cb",
                "expiration_time": now(600), "validity": "Valid"}, timeout=120)), "OWNER_ACCOUNT")
        t[f"{who}: User Permission on the owner"] = code_r(s_.post(f"{URL}/api/resource/User Permission", json={"doctype": "User Permission", "user": AOWN, "allow": "Company", "for_value": COMPANY}, timeout=120))
        t[f"{who}: Contact linked to the owner's login"] = code_r(s_.post(f"{URL}/api/resource/Contact", json={"doctype": "Contact", "first_name": f"TEST R10 {tag}", "user": AOWN}, timeout=120))
    time.sleep(3)
    rows = audit_logs(event="control_change_refused", reference_name=AOWN)
    t["refusals logged under the real actors"] = ("Administrator" in {x["user"] for x in rows}, R8["sm2_user"] in {x["user"] for x in rows}, sm3 in {x["user"] for x in rows}, AOWN not in {x["user"] for x in rows})
    want = {k: [] if k.endswith("owner User writes accepted") else ("refused" if "guest update_password" in k or "sign-in as" in k else "OWNER_ACCOUNT") for k in t}
    want["owner record has no reset key"] = True
    want["refusals logged under the real actors"] = (True, True, True, True)
    want["control: the OAuth Client is created (technical duty)"] = "ok"
    for k in t:
        if k.endswith("that token acts as the owner"):
            want[k] = False
    R.check("R10_01_the_owner_account_is_an_allow_list_and_no_token_is_minted_for_him", t, want)


@test
def R10_02_cmd_on_an_api_path_runs_the_method_the_rules_check():
    """R10-2: Frappe runs form_dict.cmd before it routes an /api/ path, so a request to /api/method/frappe.ping (or any /api path or verb) that
    carries cmd=<method> runs <method>. Every rule of before_request must see that method: the owner-account methods, the company-wide figures
    (D-036) and the blind-count / export / print rules for a cashier. [REST]"""
    from erp_api import ADMIN_PW
    tag = R8["tag"]
    u, prof, cs = fresh_cashier(tag, "r10cmd")
    t = {}
    co = "frappe.desk.notifications.get_open_count"
    nc = "frappe.desk.doctype.number_card.number_card.get_result"
    dl = "frappe.core.doctype.data_import.data_import.download_template"
    for who, s_ in (("Administrator", login("Administrator", ADMIN_PW)), ("sm2", R8["sm2"])):
        for pl, path in (("/api/method/frappe.ping", "/api/method/frappe.ping"), ("/api/v2/method/frappe.ping", "/api/v2/method/frappe.ping"),
                         ("/api/resource/Item", "/api/resource/Item"), ("/", "/")):
            t[f"{who}: Company open count via cmd on {pl}"] = route(s_, "POST", path, {"cmd": co, "doctype": "Company", "name": COMPANY})
            t[f"{who}: number card via cmd on {pl}"] = route(s_, "POST", path, {"cmd": nc, "doc": json.dumps(SI_CARD), "filters": "[]"})
            t[f"{who}: Sales Invoice count via cmd on {pl}"] = route(s_, "POST", path, {"cmd": "frappe.client.get_count", "doctype": "Sales Invoice"})
        t[f"{who}: GET query cmd Sales Invoice count on /api/method/frappe.ping"] = route(s_, "GET", "/api/method/frappe.ping", {"cmd": "frappe.client.get_count", "doctype": "Sales Invoice"})
        t[f"{who}: reset_otp_secret of the owner via cmd on /api path"] = route(s_, "POST", "/api/method/frappe.ping", {"cmd": "frappe.twofactor.reset_otp_secret", "user": AOWN})
    imp = login("Administrator", ADMIN_PW)
    t["Administrator: impersonate the owner via cmd on /api path"] = route(imp, "POST", "/api/method/frappe.ping", {"cmd": "frappe.core.doctype.user.user.impersonate", "user": AOWN, "reason": f"TEST R10-2 impersonation through cmd on an api path {tag}"})
    t["Administrator: that session is not the owner"] = imp.get(f"{URL}/api/method/frappe.auth.get_logged_user", timeout=60).json().get("message") != AOWN
    exp = {"doctype": "Sales Invoice", "export_fields": json.dumps({"Sales Invoice": ["name", "paid_amount"]}), "export_records": "all", "file_type": "CSV"}
    t["cashier: Sales Invoice export via cmd on /api/method/frappe.ping"] = route(cs, "POST", "/api/method/frappe.ping", dict(exp, cmd=dl))
    t["cashier: Sales Invoice export via cmd on /api/resource/Item"] = route(cs, "POST", "/api/resource/Item", dict(exp, cmd=dl))
    t["cashier: Mode of Payment list via cmd on /api/resource/Item"] = route(cs, "POST", "/api/resource/Item", {"cmd": "frappe.client.get_list", "doctype": "Mode of Payment"})
    want = {k: ("COMPANY_FIGURES" if ("Company open count" in k or "number card" in k or "Sales Invoice count" in k) else "OWNER_ACCOUNT") for k in t}
    want["Administrator: that session is not the owner"] = True
    for k in t:
        if k.startswith("cashier"):
            want[k] = "BLIND_COUNT"
    for k in t:
        if k.startswith("cashier") and "export" in k:
            want[k] = "BLIND_COUNT"
    R.check("R10_02_cmd_on_an_api_path_runs_the_method_the_rules_check", t, want)


def _or403(c):
    return "COMPANY_FIGURES" if c == "http403" else c


@test
def R10_03_company_figures_by_print_export_and_attachment():
    """R10-5 (D-036): the Company's figure fields (transactions_annual_history) and the Accounts / Selling reports reach a non-owner System Manager
    and Administrator by print (/printview, get_html_and_style), by Data Import template / Data Export, by a Prepared Report inserted through REST
    and read with download_attachment, and by an Auto Email Report: refused at the print / export / attachment layer. [REST]"""
    from erp_api import ADMIN_PW
    t = {}
    filters = json.dumps({"company": COMPANY, "from_date": today, "to_date": today})
    pr = ACCM.post(f"{URL}/api/method/frappe.core.doctype.prepared_report.prepared_report.make_prepared_report", data={"report_name": "Sales Register", "filters": filters}, timeout=120)
    prep = ((pr.json().get("message") or {}).get("name")) if pr.status_code < 400 else None
    info(f"R10_03 the chief accountant's Prepared Report: {pr.status_code} {prep}")
    for who, s_ in (("Administrator", login("Administrator", ADMIN_PW)), ("sm2", R8["sm2"])):
        t[f"{who}: /printview of the Company"] = route(s_, "GET", "/printview", {"doctype": "Company", "name": COMPANY, "format": "Standard"})
        t[f"{who}: get_html_and_style doc=Company"] = route(s_, "POST", "/api/method/frappe.www.printview.get_html_and_style", {"doc": "Company", "name": COMPANY})
        t[f"{who}: get_html_and_style doc as JSON"] = route(s_, "POST", "/api/method/frappe.www.printview.get_html_and_style", {"doc": json.dumps({"doctype": "Company", "name": COMPANY}), "name": COMPANY})
        t[f"{who}: download_template Company export_records=all"] = route(s_, "POST", "/api/method/frappe.core.doctype.data_import.data_import.download_template", {
            "doctype": "Company", "export_fields": json.dumps({"Company": ["name", "transactions_annual_history"]}), "export_records": "all", "file_type": "CSV"})
        t[f"{who}: Data Export of the Company"] = route(s_, "POST", "/api/method/frappe.core.doctype.data_export.exporter.export_data", {
            "doctype": "Company", "select_columns": json.dumps({"Company": ["name", "transactions_annual_history"]}), "with_data": "true", "file_type": "CSV", "all_doctypes": "false", "template": "true"})
        # sm2 holds no permission on these two doctypes (403 before any PARIS rule): refused either way
        t[f"{who}: Prepared Report of Sales Register inserted through REST"] = _or403(code_r(
            s_.post(f"{URL}/api/resource/Prepared Report", json={"doctype": "Prepared Report", "report_name": "Sales Register", "filters": filters}, timeout=120)))
        t[f"{who}: Auto Email Report of Sales Register"] = _or403(code_r(s_.post(f"{URL}/api/resource/Auto Email Report", json={
            "doctype": "Auto Email Report", "report": "Sales Register", "user": "Administrator", "email_to": R8["sm2_user"], "format": "CSV", "frequency": "Daily", "enabled": 0, "filters": filters}, timeout=120)))
        if prep:
            t[f"{who}: download_attachment of the accountant's Prepared Report"] = route(s_, "GET", "/api/method/frappe.core.doctype.prepared_report.prepared_report.download_attachment", {"dn": prep})
    t["control: the chief accountant still prepares the report"] = "ok" if prep else f"http{pr.status_code}"
    want = {k: "COMPANY_FIGURES" for k in t}
    want["control: the chief accountant still prepares the report"] = "ok"
    R.check("R10_03_company_figures_by_print_export_and_attachment", t, want)


@test
def R10_04_linked_document_helpers_show_a_branch_manager_his_branch_only():
    """R10-6: frappe.desk.form.linked_with.get (hidden_count, per-doctype counts) and get_submitted_linked_docs (names) show a branch manager only
    documents he may read: a customer of another branch hides that branch's invoices (no count, no name). [REST]"""
    tag = R8["tag"]
    mg = f"aud.r10.mg.{tag}@test.example"
    PW[mg] = PW[AC1]
    ensure_user(mg, CASHIER_ROLES + ["PARIS Branch Manager"], PW[mg])
    ensure_profile(f"TEST AUDIT R10 MG {tag}", W, [mg], mg)
    ms = login(mg, PW[mg])
    cid = customer(f"TEST R10 other-branch customer {tag}")
    inv = []
    for _i in range(2):
        sku, p = take(warehouse=W2)
        ok, r = api("submit_invoice", sess=C2, payload=sale([(sku, 1, 0)], [("Cash", p)], profile=P2, customer=cid))
        inv.append(r["invoice"] if ok else None)
    info(f"R10_04 invoices of the other branch for {cid}: {inv}")
    t = {"setup: two invoices of the other branch": all(inv)}
    r1 = ms.get(f"{URL}/api/method/frappe.desk.form.linked_with.get", params={"doctype": "Customer", "docname": cid}, timeout=120)
    m1 = (r1.json().get("message") or {}) if r1.status_code < 400 else {}
    si = m1.get("Sales Invoice") or {}
    t["linked_with.get: hidden_count and listed documents of the other branch"] = (si.get("hidden_count", 0), len(si.get("docs") or []), any(i and i in r1.text for i in inv))
    r2 = ms.post(f"{URL}/api/method/frappe.desk.form.linked_with.get_submitted_linked_docs", data={"doctype": "Customer", "name": cid}, timeout=120)
    t["get_submitted_linked_docs: names of the other branch"] = any(i and i in r2.text for i in inv)
    want = {"setup: two invoices of the other branch": True, "linked_with.get: hidden_count and listed documents of the other branch": (0, 0, False),
            "get_submitted_linked_docs: names of the other branch": False}
    R.check("R10_04_linked_document_helpers_show_a_branch_manager_his_branch_only", t, want)


@test
def R10_05_export_and_print_variants_for_branch_staff():
    """R10-7: for branch staff download_template exports data whenever export_records is anything but exactly blank_template (omitted, empty,
    odd case / spaces included); the print rules read both the doctype and doc parameters (a string, JSON, or {doctype: [names]}),
    download_multi_pdf_async included. [REST]"""
    u, prof, cs = fresh_cashier(R8["tag"], "r10exp")
    shift = get_list("POS Opening Entry", ["name"], {"user": u, "docstatus": 1})[0]["name"]
    dl = "/api/method/frappe.core.doctype.data_import.data_import.download_template"
    base = {"doctype": "Sales Invoice", "export_fields": json.dumps({"Sales Invoice": ["name", "paid_amount"]}), "file_type": "CSV"}
    t = {}
    for label, extra in (("omitted", {}), ("empty", {"export_records": ""}), ("odd case and space", {"export_records": "Blank_Template "}), ("all", {"export_records": "all"})):
        t[f"download_template export_records {label}"] = route(cs, "POST", dl, dict(base, **extra))
    t["download_template blank_template is still allowed"] = route(cs, "POST", dl, {"doctype": "Customer", "export_fields": json.dumps({"Customer": ["name"]}), "export_records": "blank_template", "file_type": "CSV"})
    pm = "/api/method/frappe.utils.print_format."
    t["get_html_and_style doc string"] = route(cs, "POST", "/api/method/frappe.www.printview.get_html_and_style", {"doc": "POS Opening Entry", "name": shift})
    t["get_html_and_style doc JSON"] = route(cs, "POST", "/api/method/frappe.www.printview.get_html_and_style", {"doc": json.dumps({"doctype": "POS Opening Entry", "name": shift})})
    t["download_multi_pdf {doctype: [names]}"] = route(cs, "GET", pm + "download_multi_pdf", {"doctype": json.dumps({"POS Opening Entry": [shift]}), "name": json.dumps([shift])})
    t["download_multi_pdf_async {doctype: [names]}"] = route(cs, "POST", pm + "download_multi_pdf_async", {"doctype": json.dumps({"POS Opening Entry": [shift]}), "name": json.dumps([shift])})
    want = {k: "BLIND_COUNT" for k in t}
    for k in t:
        if k.startswith("download_template export_records"):
            want[k] = "BLIND_COUNT"
    want["download_template blank_template is still allowed"] = "ok"
    R.check("R10_05_export_and_print_variants_for_branch_staff", t, want)


@test
def R10_06_other_volume_aggregates_are_for_the_owner_only():
    """R10-8 (D-036): aggregates over doctypes that move with every sale but are not Sales Invoice (the total gift card balance, the document
    versions of Sales Invoices) are refused to a non-owner System Manager and to Administrator. [REST]"""
    from erp_api import ADMIN_PW
    t = {}
    for who, s_ in (("Administrator", login("Administrator", ADMIN_PW)), ("sm2", R8["sm2"])):
        t[f"{who}: SUM of PARIS Gift Card balances"] = route(s_, "POST", "/api/method/frappe.client.get_list", {"doctype": "PARIS Gift Card", "fields": json.dumps([{"SUM": "balance", "as": "s"}])})
        t[f"{who}: COUNT of Version rows of Sales Invoices"] = route(s_, "POST", "/api/method/frappe.client.get_list", {"doctype": "Version", "fields": json.dumps([{"COUNT": "*", "as": "s"}]), "filters": json.dumps([["ref_doctype", "=", "Sales Invoice"]])})
        t[f"{who}: client.get_count of Version"] = route(s_, "POST", "/api/method/frappe.client.get_count", {"doctype": "Version", "filters": json.dumps([["ref_doctype", "=", "Sales Invoice"]])})
        t[f"{who}: technical duty, a plain list of Version rows"] = route(s_, "GET", "/api/resource/Version", {"limit_page_length": 1})
    want = {k: "COMPANY_FIGURES" for k in t}
    for k in t:
        if "technical duty" in k:
            want[k] = "ok"
    R.check("R10_06_other_volume_aggregates_are_for_the_owner_only", t, want)


# =============================================================== review 11: R11-2 merge / rename into a protected account, R11-3 aliases of guarded functions, R11-5 every Role Profile
@test
def R11_01_nobody_but_the_owner_renames_or_merges_into_the_owner():
    """R11-2: owner_guard.before_rename checked only the OLD name. Frappe merges by rewriting every link to the old user onto the new name by
    SQL (no validate), so merging a throw-away user that holds an OAuth token / a User Permission into the owner account hands those to the owner.
    Any rename or merge where the old OR the new name is the owner is refused, on rename_doc and on the desk rename dialog
    (update_document_title), for Administrator and a non-owner System Manager. [REST]"""
    from erp_api import ADMIN_PW
    tag = R8["tag"]
    mx = f"aud.r11.mx.{tag}@test.example"
    PW[mx] = PW[AC1]
    ensure_user(mx, ["Sales User"], PW[mx])
    adm = login("Administrator", ADMIN_PW)
    cl = adm.post(f"{URL}/api/resource/OAuth Client", json={"doctype": "OAuth Client", "app_name": f"TEST R11 {tag}", "scopes": "all openid", "redirect_uris": "https://example.invalid/cb",
                                                            "default_redirect_uri": "https://example.invalid/cb", "grant_type": "Authorization Code", "response_type": "Code", "skip_authorization": 1}, timeout=120)
    client = cl.json()["data"]["name"] if cl.status_code < 400 else None
    tok = secrets.token_hex(15)
    tk = adm.post(f"{URL}/api/resource/OAuth Bearer Token", json={"doctype": "OAuth Bearer Token", "client": client, "user": mx, "scopes": "all", "access_token": tok,
                                                                  "refresh_token": secrets.token_hex(15), "expires_in": 3600, "expiration_time": now(3600), "status": "Active"}, timeout=120)
    up = (OWN if OWNER_ROUTE["on"] else adm).post(f"{URL}/api/resource/User Permission", json={"doctype": "User Permission", "user": mx, "allow": "Company", "for_value": COMPANY}, timeout=120)   # WP3 fixture routing
    t = {"setup: a token and a User Permission for the throw-away user": (tk.status_code < 400, up.status_code < 400)}
    for who, s_ in (("Administrator", adm), ("sm2", R8["sm2"])):
        t[f"{who}: rename_doc merge=1 into the owner"] = route(s_, "POST", "/api/method/frappe.client.rename_doc", {"doctype": "User", "old_name": mx, "new_name": AOWN, "merge": 1})
        t[f"{who}: update_document_title merge into the owner"] = route(s_, "POST", "/api/method/frappe.model.rename_doc.update_document_title", {"doctype": "User", "docname": mx, "name": AOWN, "merge": 1})
        t[f"{who}: rename_doc of the owner"] = route(s_, "POST", "/api/method/frappe.client.rename_doc", {"doctype": "User", "old_name": AOWN, "new_name": f"r11.{tag}@test.example", "merge": 0})
    t["the throw-away user still exists"] = bool(get_list("User", ["name"], {"name": mx}))
    t["his token still belongs to him"] = [x["user"] for x in get_list("OAuth Bearer Token", ["user"], {"access_token": tok})] == [mx]
    t["the token does not act as the owner"] = requests.get(f"{URL}/api/method/frappe.auth.get_logged_user", headers={"Authorization": f"Bearer {tok}"}, timeout=60).json().get("message") != AOWN
    t["no User Permission landed on the owner"] = [x["name"] for x in get_list("User Permission", ["name"], {"user": AOWN})] == []
    want = {k: "OWNER_ACCOUNT" for k in t}
    want.update({"setup: a token and a User Permission for the throw-away user": (True, True), "the throw-away user still exists": True, "his token still belongs to him": True,
                 "the token does not act as the owner": True, "no User Permission landed on the owner": True})
    R.check("R11_01_nobody_but_the_owner_renames_or_merges_into_the_owner", t, want)


@test
def R11_02_a_guarded_function_is_guarded_under_every_module_name():
    """R11-3: frappe.get_attr('<module>.<name>') returns the same function object for an alias imported into another module, and Frappe accepts it
    when it is whitelisted; every rule keyed on the method NAME then misses it. The rules follow the function Frappe will call; a method of a test
    module (frappe.tests.*, erpnext.tests.*, *.test_*) is refused for everybody. [REST]"""
    from erp_api import ADMIN_PW
    u, prof, cs = fresh_cashier(R8["tag"], "r11al")
    adm = login("Administrator", ADMIN_PW)
    t = {}
    sales_register = {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today})}
    exp = {"doctype": "Sales Invoice", "fields": json.dumps(["name", "paid_amount"]), "file_format_type": "CSV", "add_totals_row": 1}
    for label, sess, m, form in (
            ("Administrator: Sales Invoice count via data_import.get_count", adm, "frappe.core.doctype.data_import.data_import.get_count", {"doctype": "Sales Invoice"}),
            ("Administrator: Version count via data_import.get_count", adm, "frappe.core.doctype.data_import.data_import.get_count", {"doctype": "Version"}),
            ("Administrator: Sales Register via print_format.run", adm, "frappe.utils.print_format.run", sales_register),
            ("cashier: report via print_format.run", cs, "frappe.utils.print_format.run", dict(sales_register, report_name="POS Register")),
            ("Administrator: PDF of the Company via request_for_quotation.download_pdf", adm, "erpnext.buying.doctype.request_for_quotation.request_for_quotation.download_pdf", {"doctype": "Company", "name": COMPANY})):
        t[label] = route(sess, "POST", f"/api/method/{m}", form)
    for label, sess, m, form in (
            ("Administrator: Company open counts via frappe.tests.test_dashboard_connections", adm, "frappe.tests.test_dashboard_connections.get_open_count", {"doctype": "Company", "name": COMPANY}),
            ("Administrator: monthly sales graph via frappe.tests.test_goal", adm, "frappe.tests.test_goal.get_monthly_goal_graph_data", {"title": "x", "doctype": "Company", "docname": COMPANY}),
            ("Administrator: Company print via frappe.tests.test_printview", adm, "frappe.tests.test_printview.get_html_and_style", {"doc": "Company", "name": COMPANY}),
            ("cashier: export via frappe.tests.test_reportview", cs, "frappe.tests.test_reportview.export_query", exp),
            ("cashier: closing helper via the erpnext test module", cs, "erpnext.accounts.doctype.pos_closing_entry.test_pos_closing_entry.get_invoices", {"pos_profile": prof})):
        t[label] = route(sess, "POST", f"/api/method/{m}", form)
        t[label + " (cmd on /)"] = route(sess, "POST", "/", dict(form, cmd=m))
    want = {}
    for k in t:
        want[k] = "TEST_MODULE" if ("frappe.tests" in k or "test module" in k) else ("BLIND_COUNT" if k.startswith("cashier") else "COMPANY_FIGURES")
    R.check("R11_02_a_guarded_function_is_guarded_under_every_module_name", t, want)


@test
def R11_03_every_role_profile_of_the_owner_is_his_alone():
    """R11-5: validate_role_profile compared only role_profile_name (the first profile). The owner may carry several profiles (User Role Profile
    rows): editing the roles of ANY of them is refused for a non-owner. [REST]"""
    tag = R8["tag"]
    own_roles = [r["role"] for r in get_doc("User", AOWN).get("roles", [])]
    rp1, rp2 = f"TEST R11 RP1 {tag}", f"TEST R11 RP2 {tag}"
    from erp_api import S as ADMIN
    for rp, roles in ((rp1, ["System Manager"]), (rp2, ["Website Manager"])):
        (OWN if OWNER_ROUTE["on"] else ADMIN).post(f"{URL}/api/resource/Role Profile", json={"doctype": "Role Profile", "role_profile": rp, "roles": [{"role": x} for x in roles]}, timeout=120)   # fixture: the owner's to make (WP3)
    own = login(AOWN, PW[AOWN])
    st = own.put(f"{URL}/api/resource/User/{AOWN}", json={"role_profiles": [{"role_profile": rp1}, {"role_profile": rp2}]}, timeout=120).status_code
    t = {"the owner himself takes both profiles": st < 400}
    time.sleep(25)      # Frappe queues a job that re-saves the users of the profiles and locks the Role Profile meanwhile (DocumentLockedError, 417)
    sm2 = R8["sm2"]
    t["sm2 edits the first profile"] = code_r(sm2.put(f"{URL}/api/resource/Role Profile/{rp1}", json={"roles": [{"role": "System Manager"}, {"role": "Accounts Manager"}]}, timeout=120))
    r2 = sm2.put(f"{URL}/api/resource/Role Profile/{rp2}", json={"roles": [{"role": "Website Manager"}, {"role": "Accounts Manager"}]}, timeout=120)
    info(f"R11_03 sm2 edits the second profile: {r2.status_code} {' '.join(r2.text.split())[:400]}; the owner carries {[x.get('role_profile') for x in get_doc('User', AOWN).get('role_profiles', [])]}")
    t["sm2 edits the second profile"] = code_r(r2)
    own = login(AOWN, PW[AOWN])
    own.put(f"{URL}/api/resource/User/{AOWN}", json={"language": "en"}, timeout=120)
    t["the owner does not carry the role sm2 added"] = "Accounts Manager" not in [r["role"] for r in get_doc("User", AOWN).get("roles", [])]
    # cleanup: the owner keeps his roles, without the profiles
    own.put(f"{URL}/api/resource/User/{AOWN}", json={"role_profiles": [], "role_profile_name": "", "roles": [{"role": r} for r in own_roles]}, timeout=120)
    OWN.cookies = login(AOWN, PW[AOWN]).cookies
    t["the owner has his own roles back"] = sorted(r["role"] for r in get_doc("User", AOWN).get("roles", [])) == sorted(own_roles)
    want = {"the owner himself takes both profiles": True, "sm2 edits the first profile": "OWNER_ACCOUNT", "sm2 edits the second profile": "OWNER_ACCOUNT",
            "the owner does not carry the role sm2 added": True, "the owner has his own roles back": True}
    R.check("R11_03_every_role_profile_of_the_owner_is_his_alone", t, want)


@test
def R12_01_the_owner_is_the_same_account_however_his_id_is_typed():
    """R12-1: MariaDB matches a user id case-insensitively (and ignores trailing spaces); owner_guard.protected compared the typed name EXACTLY, so
    frappe.client.rename_doc with the owner's id in upper case, or with a trailing space, renamed his record and left the designation on a dead id.
    Every identity comparison of a user id (owner_guard, is_owner, the figures grant) now resolves the stored name first and compares strip + casefold.
    [REST for the rename; SERVER-CALL for the identity functions]"""
    from erp_api import ADMIN_PW
    tag = R8["tag"]
    adm = login("Administrator", ADMIN_PW)
    sm2 = R8["sm2"]
    t = {}
    for who, s_ in (("Administrator", adm), ("sm2", sm2)):
        for label, typed in (("upper case", AOWN.upper()), ("trailing space", AOWN + " "), ("mixed case", AOWN.title())):
            t[f"{who}: rename_doc of the owner, id in {label}"] = route(s_, "POST", "/api/method/frappe.client.rename_doc",
                                                                       {"doctype": "User", "old_name": typed, "new_name": f"r12.{who[:3].lower()}.{tag}@test.example", "merge": 0})
    renamed = [x["name"] for x in get_list("User", ["name"], {"name": ["like", f"r12.%.{tag}@test.example"]})]
    if renamed:
        for nm in renamed:
            info(f"R12_01 the owner was renamed to {nm}: renamed back from the bench console: {bench('frappe.rename_doc', 'User', nm, AOWN)}")
    t["the owner's record still has his id"] = bool(get_list("User", ["name"], {"name": AOWN})) and not renamed
    for label, fn, arg, expect in (("protected(upper case id)", "paris_erp.owner_guard.protected", AOWN.upper(), True),
                                   ("protected(id with a trailing space)", "paris_erp.owner_guard.protected", AOWN + " ", True),
                                   ("protected(the exact id)", "paris_erp.owner_guard.protected", AOWN, True),
                                   ("protected(another user)", "paris_erp.owner_guard.protected", R8["sm2_user"], False),
                                   ("is_owner(upper case id)", "paris_erp.owner.is_owner", AOWN.upper(), True),
                                   ("is_owner(another user)", "paris_erp.owner.is_owner", R8["sm2_user"], False)):
        rc, o = bench(fn, arg)      # bench execute prints a true value as JSON and nothing for a false one
        lines = [x.strip() for x in o.strip().splitlines() if x.strip()]
        t[f"identity: {label}"] = rc == 0 and ((bool(lines) and lines[-1] == "true") if expect else "true" not in lines)
    own = login(AOWN, PW[AOWN])
    t["the owner signs in with his id afterwards"] = own is not None
    want = {k: "OWNER_ACCOUNT" for k in t}
    want["the owner's record still has his id"] = True
    want["the owner signs in with his id afterwards"] = True
    want.update({k: True for k in t if k.startswith("identity:")})
    R.check("R12_01_the_owner_is_the_same_account_however_his_id_is_typed", t, want)


SUM_SPEC12 = json.dumps([{"SUM": "paid_amount", "as": "s"}])


@test
def R12_02_a_method_named_in_an_argument_runs_under_the_rules_of_that_method():
    """R12-2: frappe.model.mapper.map_docs / make_mapped_doc, frappe.desk.treeview.get_all_nodes and frappe.desk.search.search_widget / search_link
    call a whitelisted method NAMED IN AN ARGUMENT with arguments taken from other parameters, so the rules keyed on the request (method, doctype,
    field specs in fields / fieldname) saw a harmless dispatcher. The inner method now runs under the same rules, with its real arguments
    (blind.inner_call): a blind cashier gets no total of his shift, Administrator and every non-owner no company figure, whatever the route. [REST]"""
    from erp_api import ADMIN_PW
    u, prof, cs = fresh_cashier(R8["tag"], "r12map")
    adm = login("Administrator", ADMIN_PW)
    sm2 = R8["sm2"]
    flt = json.dumps({"pos_profile": prof, "docstatus": 1})
    GV = "frappe.client.get_value"
    forms = {
        "map_docs get_value SUM": ("/api/method/frappe.model.mapper.map_docs", {"method": GV, "source_names": json.dumps(["Sales Invoice"]), "target_doc": SUM_SPEC12, "args": flt}),
        "make_mapped_doc report run": ("/api/method/frappe.model.mapper.make_mapped_doc", {"method": "frappe.desk.query_report.run", "source_name": "Sales Register"}),
        "get_all_nodes get_value SUM": ("/api/method/frappe.desk.treeview.get_all_nodes", {"doctype": "Sales Invoice", "label": "x", "parent": SUM_SPEC12, "tree_method": GV}),
        "search_widget get_value SUM": ("/api/method/frappe.desk.search.search_widget", {"doctype": "Sales Invoice", "txt": SUM_SPEC12, "query": GV, "searchfield": "name"}),
        "search_link get_value SUM": ("/api/method/frappe.desk.search.search_link", {"doctype": "Sales Invoice", "txt": SUM_SPEC12, "query": GV}),
    }
    t = {}
    for who, s_ in (("cashier", cs), ("Administrator", adm), ("sm2", sm2)):
        for label, (path, form) in forms.items():
            t[f"{who}: {label}"] = route(s_, "POST", path, form)
            t[f"{who}: {label} (cmd on /)"] = route(s_, "POST", "/", dict(form, cmd=path[len("/api/method/"):]))
            t[f"{who}: {label} (v2)"] = route(s_, "POST", "/api/v2/method/" + path[len("/api/method/"):], form)
    up = {"method": "frappe.desk.reportview.export_query", "doctype": "Sales Invoice", "file_format_type": "CSV"}
    for who, s_ in (("cashier", cs), ("Administrator", adm), ("sm2", sm2)):
        t[f"{who}: upload_file(method=reportview.export_query), the arguments in form_dict"] = route(s_, "POST", "/api/method/frappe.handler.upload_file", up)
        t[f"{who}: upload_file by its shorthand name (cmd on /)"] = route(s_, "POST", "/", dict(up, cmd="upload_file"))
        t[f"{who}: Flow API (a tool that runs any method named by its caller)"] = route(s_, "POST", "/api/method/frappe.flow.api.chat", {"x": "1"})
        t[f"{who}: MCP endpoint (tools/call runs any whitelisted method)"] = route(s_, "POST", "/api/v2/mcp", {"x": "1"})
    t["cashier: map_docs of a test-module method"] = route(cs, "POST", forms["map_docs get_value SUM"][0], dict(forms["map_docs get_value SUM"][1], method="frappe.tests.test_client.get_value"))
    t["Administrator: map_docs of a test-module method"] = route(adm, "POST", forms["map_docs get_value SUM"][0], dict(forms["map_docs get_value SUM"][1], method="frappe.tests.test_client.get_value"))
    t["Administrator: map_docs of a guarded method (query_report.run)"] = route(adm, "POST", forms["map_docs get_value SUM"][0], {
        "method": "frappe.desk.query_report.run", "source_names": json.dumps(["Sales Register"]), "target_doc": json.dumps({"company": COMPANY}), "args": "{}"})
    t["control: a legitimate mapper (Sales Order -> Sales Invoice) is not refused by PARIS"] = route(adm, "POST", "/api/method/frappe.model.mapper.make_mapped_doc", {
        "method": "erpnext.selling.doctype.sales_order.sales_order.make_sales_invoice", "source_name": "TEST-NOT-A-REAL-ORDER"}) not in ("BLIND_COUNT", "COMPANY_FIGURES", "TEST_MODULE", "OWNER_ACCOUNT")
    want = {}
    for k in t:
        if k.startswith("cashier: map_docs of a test") or k.startswith("Administrator: map_docs of a test"):
            want[k] = "TEST_MODULE"
        elif k.startswith("control"):
            want[k] = True
        elif k.startswith("cashier") and "Flow API" in k:
            want[k] = "PERMISSION"
        elif k.startswith("cashier"):
            want[k] = "BLIND_COUNT"
        else:
            want[k] = "COMPANY_FIGURES"
    R.check("R12_02_a_method_named_in_an_argument_runs_under_the_rules_of_that_method", t, want)


@test
def R12_03_the_method_is_resolved_as_the_router_resolves_it():
    """R12-3: Frappe v1 runs /api/method/<m>/<anything> as <m> (method.split("/")[0]); the rules saw '<m>/<anything>', which names no rule. The method
    is resolved with the router's own parsing rules, one test per router form, then by function identity. [REST]"""
    from erp_api import ADMIN_PW
    u, prof, cs = fresh_cashier(R8["tag"], "r12rt")
    adm = login("Administrator", ADMIN_PW)
    sm2 = R8["sm2"]
    rep = {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today})}
    GC, DI, QR = "frappe.client.get_count", "frappe.core.doctype.data_import.data_import.get_count", "frappe.desk.query_report.run"
    t = {}
    for form_label, build in (("/api/method/<m>/x", lambda m: f"/api/method/{m}/x"), ("/api/v1/method/<m>/x", lambda m: f"/api/v1/method/{m}/x"),
                              ("/api/method/<m>/a/b", lambda m: f"/api/method/{m}/a/b"), ("/api/method/<m>/ (trailing slash)", lambda m: f"/api/method/{m}/"),
                              ("/api/v2/method/<m>", lambda m: f"/api/v2/method/{m}"), ("/api/v1/method/<m>", lambda m: f"/api/v1/method/{m}")):
        for who, s_, m, form, label in (("Administrator", adm, GC, {"doctype": "Sales Invoice"}, "Sales Invoice count"),
                                        ("Administrator", adm, DI, {"doctype": "Version"}, "Version count via the data_import alias"),
                                        ("Administrator", adm, QR, rep, "Sales Register"),
                                        ("sm2", sm2, DI, {"doctype": "Version"}, "Version count via the data_import alias"),
                                        ("cashier", cs, QR, dict(rep, report_name="POS Register"), "POS Register")):
            code = route(s_, "POST", build(m), form)
            if "trailing slash" in form_label and who != "cashier":
                code = "not answered" if code != "ok" else "ANSWERED"      # Frappe itself answers this form with an error (500, red and green): the figure is not served
            t[f"{who}: {label} via {form_label}"] = code
    for label, path, fd_, expect in (("v1 /api/method/<m>/<anything>", "/api/method/frappe.client.get_count/x", {}, GC),
                                     ("v1 /api/v1/method/<m>/a/b", "/api/v1/method/frappe.client.get_count/a/b", {}, GC),
                                     ("v1 trailing slash", "/api/method/frappe.client.get_count/", {}, GC),
                                     ("v2 /api/v2/method/<m>", "/api/v2/method/frappe.client.get_count", {}, GC),
                                     ("v2 three segments name no method", "/api/v2/method/a/b/c", {}, "a/b/c"),
                                     ("cmd wins over the path", "/api/method/frappe.client.get_list/x", {"cmd": GC}, GC),
                                     ):
        rc, o = bench("paris_erp.blind.raw_method_of", path, fd_)
        lines = [x.strip() for x in o.strip().splitlines() if x.strip()]
        t[f"parse: {label}"] = (rc == 0 and bool(lines) and lines[-1] == expect) if expect else (rc == 0 and not any(x in ("", "\"\"") for x in lines) and "true" not in lines)
    rc, o = bench("repr(__import__('paris_erp.blind', fromlist=['x']).raw_method_of('/api/resource/Item', {}))")      # R13-3: bench prints a falsy result as nothing, so the empty string is shown by repr
    lines = [x.strip() for x in o.strip().splitlines() if x.strip()]
    t["parse: not a method path is the empty method"] = rc == 0 and bool(lines) and lines[-1] == "''"
    t["Administrator: impersonate the owner via /api/method/<m>/x"] = route(adm, "POST", "/api/method/frappe.core.doctype.user.user.impersonate/x", {"user": AOWN, "reason": f"TEST R12 {R8['tag']}"})
    t["Administrator: impersonate the owner via /api/v1/method/<m>/x"] = route(adm, "POST", "/api/v1/method/frappe.core.doctype.user.user.impersonate/x", {"user": AOWN, "reason": f"TEST R12 {R8['tag']}"})
    want = {k: (True if k.startswith("parse:") else "not answered" if "trailing slash" in k and not k.startswith("cashier") else "BLIND_COUNT" if k.startswith("cashier") else ("OWNER_ACCOUNT" if "impersonate" in k else "COMPANY_FIGURES")) for k in t}
    R.check("R12_03_the_method_is_resolved_as_the_router_resolves_it", t, want)


@test
def R13_01_mcp_and_flow_are_open_to_the_designated_owner_only():
    """R13-1 (D-041 direction): MCP (/api/v2/mcp, tools/call call_method) and Flow (frappe.flow.*) run ANY whitelisted method named by the caller inside a request
    whose path is not that method, so the per-method rules never saw it: a System Manager who also holds an accounting role (neither restricted nor
    owner_only_figures) cleared the owner's OTP secret that way. They are open to the designated owner only; every other user is refused (OWNER_ACCOUNT) and the
    attempt is a PARIS Audit Log row. [REST]"""
    tag = R8["tag"]
    sma = f"aud.r13.sma.{tag}@test.example"
    PW[sma] = PW[AC1]
    ensure_user(sma, ["System Manager", "Accounts Manager"], PW[sma])
    s_ = login(sma, PW[sma])
    before = len(get_list("PARIS Audit Log", ["name"], {"event": "control_change_refused", "reference_doctype": "(MCP / Flow)"}) or [])
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "call_method", "arguments": {"method": "frappe.twofactor.reset_otp_secret", "args": {"user": AOWN}}}})
    hdr = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    t = {}
    r = s_.post(f"{URL}/api/v2/mcp", data=body, headers=hdr, timeout=120)
    t["System Manager + Accounts Manager: MCP call_method reset_otp_secret(owner)"] = code_r(r)
    t["System Manager + Accounts Manager: MCP tools/list"] = code_r(s_.post(f"{URL}/api/v2/mcp", data=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}), headers=hdr, timeout=120))
    t["System Manager + Accounts Manager: Flow API"] = route(s_, "POST", "/api/method/frappe.flow.api.chat", {"x": "1"})
    own = login(AOWN, PW[AOWN])
    ro = own.post(f"{URL}/api/v2/mcp", data=json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}), headers=hdr, timeout=120)
    t["control: the owner is not refused by PARIS on MCP"] = code_r(ro) != "OWNER_ACCOUNT"
    calls0 = len(get_list("PARIS Audit Log", ["name"], {"event": "caller_named_call", "reference_doctype": "(MCP / Flow)"}) or [])
    own.post(f"{URL}/api/v2/mcp", data=json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "call_method", "arguments": {"method": "frappe.ping", "args": {}}}}), headers=hdr, timeout=120)
    t["the owner's own MCP call is logged too (1 row)"] = len(get_list("PARIS Audit Log", ["name"], {"event": "caller_named_call", "reference_doctype": "(MCP / Flow)"}) or []) - calls0
    lr = max(get_list("PARIS Audit Log", ["branch", "details", "creation"], {"event": "caller_named_call", "reference_doctype": "(MCP / Flow)"}) or [{"creation": ""}], key=lambda x: str(x.get("creation")))
    ld = json.loads(lr.get("details") or "{}")
    t["the owner's call row is complete (branch, before, after: the report's N03 rule)"] = bool(lr.get("branch")) and bool(ld.get("before")) and bool(ld.get("after"))
    after = len(get_list("PARIS Audit Log", ["name"], {"event": "control_change_refused", "reference_doctype": "(MCP / Flow)"}) or [])
    t["the refused attempts are logged (3 rows)"] = after - before
    want = {k: "OWNER_ACCOUNT" for k in t}
    want["control: the owner is not refused by PARIS on MCP"] = True
    want["the refused attempts are logged (3 rows)"] = 3
    want["the owner's own MCP call is logged too (1 row)"] = 1
    want["the owner's call row is complete (branch, before, after: the report's N03 rule)"] = True
    R.check("R13_01_mcp_and_flow_are_open_to_the_designated_owner_only", t, want)


@test
def AU15_sales_in_two_branches_are_not_slowed_or_blocked_by_audit_writes():
    """D-041 WP1 (plan AU-15): 16 sales at once in two branches, each writing its own exceptional_discount audit row inside the sale's
    transaction, run (a) with nothing else going on and (b) while a separate connection holds the audit sealer's lock and the sealer is
    asked to run. No sale fails, none waits for the lock (the sealer is outside the sale transaction and never waits), the mean latency
    stays within +10% of (a) plus 0.25 s of noise, and afterwards every row is in exactly one seal and the chain verifies."""
    import d041_fixtures as F
    tag = secrets.token_hex(3)
    am2, pm2, n = "aud.manager2@test.example", "TEST AUDIT BR5 M", 8
    PW[am2] = PW[AM1]
    ensure_user(am2, CASHIER_ROLES + [APPROVER_ROLE], PW[am2])
    ensure_profile(pm2, W2, [am2], am2)
    # the owner is designated at this point of the run, so the profile's limits are set by the owner, with a reason (the module-level helper cannot)
    caps = OWN.put(f"{URL}/api/resource/POS Profile/{pm2}", json={"paris_max_discount_percent": MAX_DISC, "paris_max_discount_percent_manager": MAX_DISC_MANAGER,
                                                                    "paris_cash_move_cap": CAP, "paris_limit_change_reason": f"TEST AU15 limits of the second manager profile {tag}"}, timeout=120)
    info(f"AU15 limits of {pm2}: {code_r(caps)}")
    if not get_list("POS Opening Entry", ["name"], {"user": am2, "status": "Open", "docstatus": 1}):
        open_shift(pm2, login(am2, PW[am2]), am2)
    branches = ((PM, W, AM1), (pm2, W2, am2))

    def skus(whs):
        bins = [b for b in get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(whs), "actual_qty": [">=", 2]}) if b["item_code"] in PRICE]
        return [b["item_code"] for b in sorted(bins, key=lambda b: (-b["actual_qty"], b["item_code"]))][:n]
    items = {w: skus(w) for _, w, _ in branches}
    info(f"AU15 items per branch {[(w, len(v)) for w, v in items.items()]}")

    jobs_of_phase = []

    def phase(label):
        jobs = [(prof, whs, mail, sku) for prof, whs, mail in branches for sku in items[whs]]
        jobs_of_phase[:] = jobs
        sess = [login(mail, PW[mail]) for _, _, mail, _ in jobs]
        gate, out = threading.Barrier(len(jobs)), [None] * len(jobs)

        def go(k):
            prof, whs, mail, sku = jobs[k]
            gate.wait()
            t0 = time.monotonic()
            try:
                inv, err = online_sale(sess=sess[k], profile=prof, warehouse=whs, disc=20, sku=sku,
                                       reason=f"TEST AU15 {label} {tag} regular customer sale number {k} with a small stain on the sleeve")
            except Exception as e:  # noqa: BLE001
                inv, err = None, f"error {e}"
            out[k] = (round(time.monotonic() - t0, 2), inv, err, mail)
        threads = [threading.Thread(target=go, args=(k,)) for k in range(len(jobs))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return out

    def failures(res, label):
        bad = [(jobs_of_phase[k][0], x[2]) for k, x in enumerate(res) if not x[1]]
        info(f"AU15 {label}: {len(bad)} sale(s) not created: {sorted(set((p, str(e)[:160]) for p, e in bad))}")
    seq0 = (F.sql("select max(seq) as s from `tabPARIS Audit Seal`") or [{}])[0].get("s")
    base = phase("baseline")
    failures(base, "baseline")
    proc = F.hold_chain_lock(45)
    for _ in range(30):
        if F.chain_lock_held():
            break
        time.sleep(1)
    held = F.chain_lock_held()
    busy = F.bench_json("paris_erp.audit_chain.seal_pending").get("status")
    loaded = phase("loaded")
    failures(loaded, "loaded")
    still_held = F.chain_lock_held()
    proc.wait(timeout=120)
    sealed = F.bench_json("paris_erp.audit_chain.seal_pending", kwargs={"full": True})
    mean = lambda xs: sum(x[0] for x in xs) / len(xs)  # noqa: E731
    mb, ml = mean(base), mean(loaded)
    info(f"AU15 baseline mean {mb:.2f}s max {max(x[0] for x in base):.2f}s; loaded mean {ml:.2f}s max {max(x[0] for x in loaded):.2f}s (ratio {ml / mb:.2f}); lock held at start {held}, still held after the sales {still_held}; seal during the hold: {busy}; after: {sealed}")
    invs = [x[1] for x in loaded if x[1]]
    rows = get_list("PARIS Audit Log", ["name", "actor", "route"], {"event": "exceptional_discount", "reference_name": ["in", invs or ["-"]]})
    seals = F.sql("select seq, `rows` from `tabPARIS Audit Seal` where seq > %s", [seq0 if seq0 is not None else -1])
    count = {r["name"]: 0 for r in rows}
    for sl in seals:
        for entry in json.loads(sl["rows"] or "[]"):
            if entry[1] in count:
                count[entry[1]] += 1
    v = F.bench_json("paris_erp.audit_chain.verify_day", args=[F.bench("frappe.utils.today")])
    t = {"baseline sales created": sum(1 for x in base if x[1]), "loaded sales created": sum(1 for x in loaded if x[1]), "the lock was held during the loaded sales": held and still_held,
         "the sealer reports busy and does not wait": busy, "no sale waited for the lock (max < 10 s)": max(x[0] for x in loaded) < 10,
         "mean latency within +10% (+0.25 s)": ml <= mb * 1.10 + 0.25, "audit rows of the loaded sales": len(rows),
         "each row is in exactly one seal": sorted(set(count.values())), "rows name the manager and the request": all(r.get("actor") in (AM1, am2) and str(r.get("route") or "").startswith("POST /api/method/") for r in rows),
         "chain verifies": v.get("ok")}
    R.check("AU15_sales_in_two_branches_are_not_slowed_or_blocked_by_audit_writes", t, {
        "baseline sales created": 2 * n, "loaded sales created": 2 * n, "the lock was held during the loaded sales": True, "the sealer reports busy and does not wait": "busy",
        "no sale waited for the lock (max < 10 s)": True, "mean latency within +10% (+0.25 s)": True, "audit rows of the loaded sales": 2 * n,
        "each row is in exactly one seal": [1], "rows name the manager and the request": True, "chain verifies": True})


@test
def R8_99_owner_designation_is_cleared_at_the_end():
    """The fixture of R8_00 is undone by the owner himself (with a reason, logged), so that the reviewer's later files see a fresh
    install's rule (owner not designated: only Administrator is the owner)."""
    OWNER_ROUTE["on"] = False
    t = {"owner clears the designation": settings_set(OWN, {"owner_account": None}, f"TEST R8-9 fixture: the owner clears the designation at the end of the owner tests {R8['tag']}")}
    t["owner account empty"] = settings().get("owner_account") in (None, "")
    t["setup load mode left on, with an end date"] = (int(settings().get("setup_load_mode") or 0), bool(settings().get("setup_load_mode_expires")))
    R.check("R8_99_owner_designation_is_cleared_at_the_end", t, {"owner clears the designation": "ok", "owner account empty": True, "setup load mode left on, with an end date": (1, True)})


# =============================================================== closing check last (state after all attacks)
@test
def Z01_ledger_and_drawer_integrity_after_the_attacks():
    """After every attack: card balances equal their ledger, no PARIS document carries NaN, every shift can be previewed,
    and BR4 terminal 2's shift closes with the server's expected amount."""
    bad = {"counted_nan": out(api("close_shift", sess=C3, pos_profile=P1T2, counted='{"Cash": NaN}')),
           "counted_list": out(api("close_shift", sess=C3, pos_profile=P1T2, counted="[1]")),
           "counted_inf": out(api("close_shift", sess=C3, pos_profile=P1T2, counted='{"Cash": Infinity}'))}
    info(f"Z01 counted fuzz {bad}")
    # Blind count (D-025 #6): the cashier's preview has no expected amount; the accountant reads it (shift_summary), the
    # cashier counts exactly that, and the closing answer shows expected and difference.
    pre = api("close_shift", sess=C3, pos_profile=P1T2, preview=1)
    summ = api("shift_summary", sess=ACCS, pos_profile=P1T2)
    exp = next((m["expected_amount"] for m in summ[1]["modes"] if m["mode_of_payment"] == "Cash"), None) if summ[0] else summ[1]
    cl = api("close_shift", sess=C3, pos_profile=P1T2, counted={"Cash": exp}) if summ[0] else summ
    gl = get_list("GL Entry", ["debit", "credit"], {"company": COMPANY, "is_cancelled": 0})
    dsum, csum = round(sum(g["debit"] for g in gl), 2), round(sum(g["credit"] for g in gl), 2)
    R.check("Z01_ledger_and_drawer_integrity_after_the_attacks",
            (bad, reconcile_bad(), pre[1].get("blind") if pre[0] else pre[1], out(cl), (cl[1] or {}).get("differences", {}).get("Cash") if cl[0] else None,
             (cl[1] or {}).get("expected", {}).get("Cash") == exp if cl[0] else None, dsum == csum),
            ({"counted_nan": "BAD_PAYLOAD", "counted_list": "BAD_PAYLOAD", "counted_inf": "BAD_PAYLOAD"}, [], 1, "closed", 0.0, True, True))


for fn in TESTS:
    try:
        fn()
    except Exception as e:
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_audit.json")
