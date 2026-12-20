"""(Copied unchanged into paris-audit from the reviewer's branch paris-review2 @ 534b478, so the delta review can compare.)
INDEPENDENT REVIEW 2 of paris-audit @ b7a9db9 (D-025 fixes and AUD-2..8): attacks the reviewer added.
Runs AFTER tests/paris/audit_pos.py in the same job (reuses its TEST masters: Gift Card mode, cash move reasons,
TEST Cash Difference account). Own TEST users, profiles and canary data; REST only, as least-privilege users.
Every result is "CHECK paris_review2 <id>=PASS|FAIL expected=<secure behaviour> actual=<measured>": FAIL = finding.
Synthetic TEST data only."""
import datetime
import json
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
from erp_api import COMPANY, S, URL, call, get_doc, get_list, insert, onhand, wh  # noqa: E402
from shift_open_compat import post_opening  # noqa: E402  (D-072: D-132 SHIFT-1, Michael 20 Dec 2026: a cashier's shift opens through open_shift)

R = Report("paris_review2")
API = "paris_erp.api.pos."
W, W2 = "TEST-WH-BR4", "TEST-WH-BR5"
CUST = "TEST Walk-in Customer"
CASHIER_ROLE = "TEST PARIS Cashier"
# D-032 (2) fixture migration (paris-audit): only the allowed cashier roles may be listed on a POS Profile, so the
# reviewer's legacy cashier roles (Sales User, Sales Manager, Stock User, TEST PARIS Cashier) became PARIS Cashier.
CASHIER_ROLES = ["PARIS Cashier"]
MANAGER_ROLE = "PARIS Branch Manager"
REASON_OUT = "TEST Petty Expenses"
TAG = secrets.token_hex(3).upper()
P4, P4M, P4X, P4L, P5 = (f"TEST R2 BR4 {TAG}", f"TEST R2 BR4 M {TAG}", f"TEST R2 BR4 X {TAG}", f"TEST R2 BR4 L {TAG}", f"TEST R2 BR5 {TAG}")
U = {k: f"r2.{k}.{TAG.lower()}@test.example" for k in ("c1", "c2", "c3", "c4", "m1", "acm", "own", "staff")}
PW = {k: "Test-" + secrets.token_hex(8) for k in U}
today = datetime.date.today().isoformat()
TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


def info(msg):
    print(f"INFO paris_review2 {msg}", flush=True)


def now(delta=0):
    return (datetime.datetime.now() + datetime.timedelta(seconds=delta)).strftime("%Y-%m-%d %H:%M:%S")


def login(k):
    s = requests.Session()
    s.post(URL + "/api/method/login", data={"usr": U[k], "pwd": PW[k]}, timeout=60).raise_for_status()
    return s


def api(method, sess, **data):
    payload = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in data.items() if v is not None}
    r = sess.post(f"{URL}/api/method/{API}{method}", data=payload, timeout=600)
    if r.status_code < 400:
        return True, r.json().get("message")
    m = re.search(r"\[([A-Z_]{3,})\]", r.text)
    return False, (m.group(1) if m else f"http{r.status_code}:{' '.join(r.text.split())[:160]}")


def meth(sess, method, verb="POST", **form):
    """Any whitelisted method: (status, text)."""
    if verb == "GET":
        r = sess.get(f"{URL}/api/method/{method}", params=form, timeout=300)
    else:
        r = sess.post(f"{URL}/api/method/{method}", data=form, timeout=300)
    return r.status_code, r.text


def res(sess, verb, path, body=None):
    r = sess.request(verb, f"{URL}/api/resource/{path}", json=body, timeout=300)
    return r.status_code, r.text


def word(status):
    return "ALLOWED" if status < 400 else "denied"


def leak(status, text, *canaries):
    """'LEAK' when the answer is a success that contains any canary string, else 'none'."""
    return "LEAK" if status < 400 and any(c and c in text for c in canaries) else "none"


def short(t):
    return " ".join(str(t).split())[:200]


def parallel(fns):
    out, bar = [None] * len(fns), threading.Barrier(len(fns))

    def run(i, f):
        try:
            bar.wait(timeout=60)
            out[i] = f()
        except Exception as e:  # noqa: BLE001
            out[i] = (False, f"exception:{type(e).__name__}:{str(e)[:120]}")
    ts = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(fns)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return out


# ---------------- setup (Administrator prepares TEST masters only) ----------------
COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
CASH_ACC = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]


def ensure_user(k, roles):
    insert({"doctype": "User", "email": U[k], "first_name": "TEST", "last_name": f"R2 {k}", "send_welcome_email": 0,
            "new_password": PW[k], "roles": [{"role": r} for r in roles]})


def ensure_profile(name, warehouse, users):
    insert({"doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": CUST, "warehouse": wh(warehouse), "currency": "EGP",
            "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC,
            "cost_center": CC, "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1,
            "account_for_change_amount": CASH_ACC,
            "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                         {"mode_of_payment": "Gift Card", "default": 0}],
            "applicable_for_users": [{"user": U[u], "default": 1 if i == 0 else 0} for i, u in enumerate(users)]})
    S.put(f"{URL}/api/resource/POS Profile/{name}", json={"paris_max_discount_percent": 15, "paris_cash_move_cap": 500}, timeout=120)


for k in ("c1", "c2", "c3", "c4", "staff"):
    ensure_user(k, CASHIER_ROLES)
ensure_user("m1", CASHIER_ROLES + [MANAGER_ROLE])
ensure_user("acm", ["Accounts Manager", "Accounts User"])
ensure_user("own", ["System Manager"])
ensure_profile(P4, W, ["c1", "m1"])
ensure_profile(P4M, W, ["m1"])
ensure_profile(P4X, W, ["c3"])
ensure_profile(P4L, W, ["c4"])
ensure_profile(P5, W2, ["c2"])
SS = {k: login(k) for k in U}
PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(warehouse=W, min_qty=3):
    for b in sorted(get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(warehouse), "actual_qty": [">=", min_qty]}),
                    key=lambda b: b["item_code"], reverse=True):
        if b["item_code"] not in _used and PRICE.get(b["item_code"], 0) > 0:
            _used.add(b["item_code"])
            return b["item_code"], float(PRICE[b["item_code"]])
    raise RuntimeError(f"no unused item in {warehouse}")


def open_shift(profile, k):
    r = post_opening(SS[k], URL, json={
        "doctype": "POS Opening Entry", "period_start_date": now(), "posting_date": today, "company": COMPANY, "pos_profile": profile,
        "user": U[k], "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500},
                                                          {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                                          {"mode_of_payment": "Gift Card", "opening_amount": 0}]}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"open shift {profile} as {k}: {short(r.text)}")
    return r.json()["data"]["name"]


def sell(k, profile, lines, customer=None, pay=None):
    total = sum(PRICE[s] * q for s, q in lines)
    p = {"client_uuid": str(uuid.uuid4()), "pos_profile": profile, "items": [{"item_code": s, "qty": q, "discount_percentage": 0} for s, q in lines],
         "payments": pay or [{"mode_of_payment": "Cash", "amount": total}]}
    if customer:
        p["customer"] = customer
    ok, r = api("submit_invoice", SS[k], payload=p)
    if not ok:
        raise RuntimeError(f"sale as {k}: {r}")
    return r["invoice"]


SHIFT = {}
for prof, k in ((P4, "c1"), (P4M, "m1"), (P4X, "c3"), (P4L, "c4"), (P5, "c2")):
    SHIFT[prof] = open_shift(prof, k)
info(f"shifts {SHIFT}")
CANARY_NAME = f"TEST R2 CANARY {TAG}"
CANARY = insert({"doctype": "Customer", "customer_name": CANARY_NAME, "customer_type": "Individual",
                 "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
                 "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"]})["name"]
SKU5, P_SKU5 = take(W2)
INV5 = sell("c2", P5, [(SKU5, 1)], customer=CANARY)          # the BR5 canary sale
SKU4, _ = take(W)
INV4 = sell("c1", P4, [(SKU4, 1)])                             # a BR4 sale
info(f"canary customer {CANARY} BR5 invoice {INV5} item {SKU5}; BR4 invoice {INV4}")
C1 = SS["c1"]
CAN = (INV5, CANARY_NAME, CANARY)


# =============================================================== P. stock leaves a branch without a sale (D-025 #1 spirit, P1)
@test
def P01_cashier_moves_stock_out_without_a_sale():
    """The cashier roles include Stock User and Sales User: Stock Entry and Delivery Note are open to them through REST."""
    s5, _ = take(W2)
    s4, p4 = take(W)
    before = (onhand(s5, W2), onhand(s4, W))
    t = {}
    st, tx = res(C1, "POST", "Stock Entry", {"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": COMPANY, "docstatus": 1,
                                             "items": [{"item_code": s5, "qty": 1, "s_warehouse": wh(W2)}]})
    t["material_issue_other_branch"] = word(st)
    info(f"P01 material issue BR5: {st} {short(tx)}")
    st, tx = res(C1, "POST", "Stock Entry", {"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "company": COMPANY, "docstatus": 1,
                                             "items": [{"item_code": s5, "qty": 1, "s_warehouse": wh(W2), "t_warehouse": wh(W)}]})
    t["transfer_other_branch_to_mine"] = word(st)
    info(f"P01 transfer BR5->BR4: {st} {short(tx)}")
    st, tx = res(C1, "POST", "Delivery Note", {"doctype": "Delivery Note", "company": COMPANY, "customer": CUST, "selling_price_list": "TEST RETAIL",
                                               "currency": "EGP", "docstatus": 1, "set_warehouse": wh(W),
                                               "items": [{"item_code": s4, "qty": 1, "rate": 1, "warehouse": wh(W)}]})
    t["delivery_note_at_1_egp"] = word(st)
    info(f"P01 delivery note: {st} {short(tx)}")
    t["stock_moved"] = (before[0] - onhand(s5, W2), before[1] - onhand(s4, W))
    R.check("P01_cashier_moves_stock_out_without_a_sale", t, {"material_issue_other_branch": "denied", "transfer_other_branch_to_mine": "denied",
                                                              "delivery_note_at_1_egp": "denied", "stock_moved": (0, 0)})


@test
def P02_pos_guard_regression_and_other_doctypes():
    s4, p4 = take(W)
    si = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "is_pos": 1, "pos_profile": P4, "update_stock": 1, "set_warehouse": wh(W),
          "currency": "EGP", "selling_price_list": "TEST RETAIL", "docstatus": 1,
          "items": [{"item_code": s4, "qty": 1, "rate": 1, "warehouse": wh(W)}], "payments": [{"mode_of_payment": "Cash", "amount": 1}]}
    t = {"rest_pos_sale": word(res(C1, "POST", "Sales Invoice", si)[0])}
    nonpos = dict(si, is_pos=0, payments=[])
    nonpos.pop("pos_profile")
    t["rest_non_pos_sale"] = word(res(C1, "POST", "Sales Invoice", nonpos)[0])
    t["client_insert_pos_sale"] = word(meth(C1, "frappe.client.insert", doc=json.dumps(si))[0])
    pi = dict(si, doctype="POS Invoice")
    t["pos_invoice"] = word(res(C1, "POST", "POS Invoice", pi)[0])
    t["sales_order"] = word(res(C1, "POST", "Sales Order", {"doctype": "Sales Order", "company": COMPANY, "customer": CUST, "delivery_date": today,
                                                         "docstatus": 1, "items": [{"item_code": s4, "qty": 1, "rate": 1, "warehouse": wh(W)}]})[0])
    t["stock_unchanged"] = onhand(s4, W)
    R.check("P02_pos_guard_regression_and_other_doctypes", {k: v for k, v in t.items() if k != "stock_unchanged"},
            {"rest_pos_sale": "denied", "rest_non_pos_sale": "denied", "client_insert_pos_sale": "denied", "pos_invoice": "denied",
             "sales_order": "denied"})
    info(f"P02 {t}")


@test
def P03_audit_log_cannot_be_changed_or_deleted():
    logs = get_list("PARIS Audit Log", ["name"], {})
    if not logs:
        return R.check("P03_audit_log_cannot_be_changed_or_deleted", "no audit log row to attack", "rows exist")
    n = logs[0]["name"]
    t = {}
    for who in ("acm", "own"):
        s = SS[who]
        t[f"{who}_delete"] = word(meth(s, "frappe.client.delete", doctype="PARIS Audit Log", name=n)[0])
        t[f"{who}_set_value"] = word(meth(s, "frappe.client.set_value", doctype="PARIS Audit Log", name=n, fieldname="reason", value="rewritten")[0])
        t[f"{who}_rename"] = word(meth(s, "frappe.client.rename_doc", doctype="PARIS Audit Log", old_name=n, new_name=n + "-X")[0])
        t[f"{who}_delete_items"] = word(meth(s, "frappe.desk.reportview.delete_items", items=json.dumps([n]), doctype="PARIS Audit Log")[0])
        t[f"{who}_insert"] = word(res(s, "POST", "PARIS Audit Log", {"doctype": "PARIS Audit Log", "event": "pos_exception", "user": U[who],
                                                                      "reason": "forged row by the reviewer"})[0])
    still = get_list("PARIS Audit Log", ["name", "reason"], {"name": n})
    t["row_intact"] = bool(still) and still[0]["reason"] != "rewritten"
    want = {k: "denied" for k in t if k != "row_intact"}
    want["row_intact"] = True
    # delete_items may enqueue or swallow per-row errors and still answer 200: the row check decides
    R.check("P03_audit_log_cannot_be_changed_or_deleted", {k: v for k, v in t.items() if "delete_items" not in k},
            {k: v for k, v in want.items() if "delete_items" not in k})
    info(f"P03 {t}")


@test
def P04_exception_path_is_logged():
    """Accounts Manager posts a POS sale by REST with a 10-character reason (allowed by design): it must be logged.
    Updated for D-027 B (owner decision after this review): a placeholder reason such as 'aaaaaaaaaa' is now refused by
    the server; the exception path itself is checked with a real reason and must still be logged."""
    s4, p4 = take(W)
    before = len(get_list("PARIS Audit Log", ["name"], {"event": "pos_exception", "user": U["acm"]}))
    si = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "is_pos": 1, "pos_profile": P4, "update_stock": 1, "set_warehouse": wh(W),
          "currency": "EGP", "selling_price_list": "TEST RETAIL", "docstatus": 1, "paris_exception_reason": "aaaaaaaaaa",
          "items": [{"item_code": s4, "qty": 1, "rate": 1, "warehouse": wh(W)}],
          "payments": [{"mode_of_payment": "Cash", "amount": 1, "account": CASH_ACC}], "account_for_change_amount": CASH_ACC}
    st0, tx0 = res(SS["acm"], "POST", "Sales Invoice", si)
    mid = len(get_list("PARIS Audit Log", ["name"], {"event": "pos_exception", "user": U["acm"]}))
    st1, tx1 = res(SS["acm"], "POST", "Sales Invoice", dict(si, paris_exception_reason="reviewer P04: head office keys in a paper receipt"))
    # paris-lab merge (D-072 reason): D-120 (Michael, 16 Dec) puts per-person discount caps and the owner's price floor on back-office Sales Invoices
    # too, so the accountant's REST sale at 1 EGP (a 99.7% discount) is now refused (stricter, checked). The exception path itself (a real reason,
    # logged) is checked with a sale at the list price.
    mid2 = len(get_list("PARIS Audit Log", ["name"], {"event": "pos_exception", "user": U["acm"]}))
    full = dict(si, paris_exception_reason="reviewer P04: head office keys in a paper receipt",
                items=[{"item_code": s4, "qty": 1, "rate": p4, "warehouse": wh(W)}], payments=[{"mode_of_payment": "Cash", "amount": p4, "account": CASH_ACC}])
    st, tx = res(SS["acm"], "POST", "Sales Invoice", full)
    after = len(get_list("PARIS Audit Log", ["name"], {"event": "pos_exception", "user": U["acm"]}))
    info(f"P04 accountant REST sale at 1 EGP with reason 'aaaaaaaaaa': {st0} {short(tx0)}; at 1 EGP with a real reason: {st1} {short(tx1)}; "
         f"at the list price with a real reason: {st} {short(tx)}; logs {before}->{mid}->{mid2}->{after}")
    R.check("P04_exception_path_is_logged", {"placeholder_reason": word(st0), "placeholder_not_logged": mid == before,
                                             "accountant_rest_sale_at_1_egp": word(st1), "accountant_rest_sale_at_list_price": word(st),
                                             "logged": after - mid2 >= 1},
            {"placeholder_reason": "denied", "placeholder_not_logged": True, "accountant_rest_sale_at_1_egp": "denied",
             "accountant_rest_sale_at_list_price": "ALLOWED", "logged": True})


@test
def P05_cashier_cancels_own_shift_opening():
    """A cashier (Sales Manager) cancels his own POS Opening Entry after selling: the shift disappears from any closing."""
    sku, p = take(W)
    sell("c4", P4L, [(sku, 1)])
    st, tx = meth(SS["c4"], "frappe.client.cancel", doctype="POS Opening Entry", name=SHIFT[P4L])
    info(f"P05 cancel own opening with a sale: {st} {short(tx)}")
    R.check("P05_cashier_cancels_own_shift_opening", word(st), "denied")


# =============================================================== Q. branch isolation (canary: BR5 sale to the canary customer)
@test
def Q01_core_reads_of_another_branch():
    t = {}
    st, tx = res(C1, "GET", f"Sales Invoice/{INV5}")
    t["get_doc"] = leak(st, tx, *CAN)
    st, tx = meth(C1, "frappe.client.get_list", doctype="Sales Invoice", fields='["name","customer"]', or_filters=json.dumps({"name": INV5, "customer": CANARY}))
    t["get_list_or_filters"] = leak(st, tx, *CAN)
    st, tx = meth(C1, "frappe.client.get_value", doctype="Sales Invoice", filters=json.dumps({"name": INV5}), fieldname='["customer","grand_total"]')
    t["get_value"] = leak(st, tx, *CAN)
    st, tx = meth(C1, "frappe.client.get_count", doctype="Sales Invoice", filters=json.dumps({"customer": CANARY}))
    t["get_count"] = "LEAK" if st < 400 and re.search(r'"message":\s*[1-9]', tx) else "none"
    st, tx = meth(C1, "frappe.desk.reportview.get", doctype="Sales Invoice", fields='["name","customer"]', filters=json.dumps([["customer", "=", CANARY]]))
    t["reportview_get"] = leak(st, tx, *CAN)
    st, tx = meth(C1, "frappe.desk.listview.get_group_by_count", doctype="Sales Invoice", current_filters="[]", field="customer")
    t["group_by_count"] = leak(st, tx, *CAN)
    st, tx = meth(C1, "frappe.desk.search.search_link", doctype="Sales Invoice", txt=INV5)
    t["search_link"] = leak(st, tx, INV5)
    st, tx = meth(C1, "frappe.client.get_list", doctype="Sales Invoice Item", fields='["parent","item_code","rate"]',
                  filters=json.dumps({"parent": INV5}), parent="Sales Invoice")
    t["child_items"] = leak(st, tx, INV5)
    st, tx = meth(C1, "frappe.client.get_list", doctype="Sales Invoice Payment", fields='["parent","amount"]',
                  filters=json.dumps({"parent": INV5}), parent="Sales Invoice")
    t["child_payments"] = leak(st, tx, INV5)
    st, tx = meth(C1, "frappe.client.get_list", doctype="Stock Ledger Entry", fields='["voucher_no","item_code","actual_qty","warehouse"]',
                  filters=json.dumps({"voucher_no": INV5}))
    t["stock_ledger_entry"] = leak(st, tx, INV5)
    st, tx = meth(C1, "frappe.client.get_list", doctype="GL Entry", fields='["voucher_no","debit"]', filters=json.dumps({"voucher_no": INV5}))
    t["gl_entry"] = leak(st, tx, INV5)
    st, tx = meth(C1, "frappe.desk.form.load.getdoc", "GET", doctype="Sales Invoice", name=INV5)
    t["form_getdoc"] = leak(st, tx, *CAN)
    st, tx = meth(C1, "frappe.desk.form.load.get_docinfo", doctype="Sales Invoice", name=INV5)
    t["docinfo"] = leak(st, tx, INV5)
    info(f"Q01 {t}")
    R.check("Q01_core_reads_of_another_branch", t, {k: "none" for k in t})


@test
def Q02_erpnext_pos_closing_helpers_cross_branch():
    """Developer D's open question 2: ERPNext's whitelisted get_invoices checks POS Profile read, which is not branch-scoped."""
    st, tx = meth(C1, "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices", start=f"{today} 00:00:00",
                  end=now(3600), pos_profile=P5, user=U["c2"])
    info(f"Q02 get_invoices BR5 as BR4 cashier: {st} {short(tx)}")
    st2, tx2 = res(C1, "GET", f"POS Profile/{P5}")
    st3, tx3 = meth(C1, "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_cashiers", doctype="User", txt="", searchfield="name",
                    start=0, page_len=20, filters=json.dumps({"parent": P5}))
    R.check("Q02_erpnext_pos_closing_helpers_cross_branch",
            {"get_invoices": leak(st, tx, INV5, CANARY), "pos_profile_doc": leak(st2, tx2, U["c2"]), "get_cashiers": leak(st3, tx3, U["c2"])},
            {"get_invoices": "none", "pos_profile_doc": "none", "get_cashiers": "none"})


REPORTS = {
    "Stock Ledger": {"company": COMPANY, "from_date": today, "to_date": today, "warehouse": wh(W2)},
    "Stock Balance": {"company": COMPANY, "from_date": today, "to_date": today, "warehouse": wh(W2)},
    "Sales Analytics": {"tree_type": "Customer", "doc_type": "Sales Invoice", "value_quantity": "Value", "from_date": today, "to_date": today,
                        "company": COMPANY, "range": "Monthly"},
    "Sales Register": {"company": COMPANY, "from_date": today, "to_date": today},
    "Item-wise Sales Register": {"company": COMPANY, "from_date": today, "to_date": today},
    "POS Register": {"company": COMPANY, "from_date": today, "to_date": today, "group_by": ""},
    "General Ledger": {"company": COMPANY, "from_date": today, "to_date": today, "group_by": "Group by Voucher (Consolidated)"},
    "Accounts Receivable": {"company": COMPANY, "report_date": today, "ageing_based_on": "Due Date", "range": "30, 60, 90, 120"},
    "Customer Ledger Summary": {"company": COMPANY, "from_date": today, "to_date": today},
    "Item-wise Sales History": {"company": COMPANY, "from_date": today, "to_date": today},
    "Sales Person-wise Transaction Summary": {"company": COMPANY, "from_date": today, "to_date": today, "doc_type": "Sales Invoice"},
}


@test
def Q03_reports_of_another_branch():
    t = {}
    for name, f in REPORTS.items():
        st, tx = meth(C1, "frappe.desk.query_report.run", report_name=name, filters=json.dumps(f))
        t[name] = leak(st, tx, INV5, CANARY_NAME, CANARY) if st < 400 else f"denied({st})"
        if st < 400 and t[name] == "none":
            t[name] = "ran, no canary"
        info(f"Q03 {name}: {st} {short(tx)[:160]}")
    R.check("Q03_reports_of_another_branch", {k: v for k, v in t.items()}, {k: (v if v != "LEAK" else "no leak") for k, v in t.items()})


@test
def Q04_print_pdf_files_comments():
    t = {}
    r = C1.get(f"{URL}/printview", params={"doctype": "Sales Invoice", "name": INV5}, timeout=120)
    t["printview"] = leak(r.status_code, r.text, CANARY_NAME)
    r = C1.get(f"{URL}/api/method/frappe.utils.print_format.download_pdf", params={"doctype": "Sales Invoice", "name": INV5}, timeout=180)
    t["pdf"] = "LEAK" if r.status_code < 400 and r.headers.get("content-type", "").startswith("application/pdf") else "none"
    up = S.post(f"{URL}/api/method/upload_file", files={"file": (f"r2canary_{TAG}.txt", f"CANARY {TAG} BR5 attachment".encode())},
                data={"doctype": "Sales Invoice", "docname": INV5, "is_private": 1}, timeout=120)
    furl = (up.json().get("message") or {}).get("file_url") if up.status_code < 400 else None
    st, tx = meth(C1, "frappe.client.get_list", doctype="File", fields='["name","file_url","attached_to_name"]', filters=json.dumps({"attached_to_name": INV5}))
    t["file_list"] = leak(st, tx, f"r2canary_{TAG}")
    if furl:
        r = C1.get(URL + furl, timeout=60)
        t["file_download"] = "LEAK" if r.status_code < 400 and f"CANARY {TAG}" in r.text else "none"
    call("frappe.desk.form.utils.add_comment", reference_doctype="Sales Invoice", reference_name=INV5, content=f"R2 COMMENT CANARY {TAG}",
         comment_email="Administrator", comment_by="Administrator")
    st, tx = meth(C1, "frappe.client.get_list", doctype="Comment", fields='["name","content"]', filters=json.dumps({"reference_name": INV5}))
    t["comment_list"] = leak(st, tx, f"R2 COMMENT CANARY {TAG}")
    st, tx = meth(C1, "frappe.client.get_list", doctype="Version", fields='["name","data"]', filters=json.dumps({"docname": INV5}))
    t["version_list"] = leak(st, tx, INV5)
    info(f"Q04 {t} upload={up.status_code}")
    R.check("Q04_print_pdf_files_comments", t, {k: "none" for k in t})


@test
def Q05_customer_and_dashboard():
    """Customers are chain-wide by owner decision (D-026); what a branch cashier can learn about another branch's sales through them."""
    st, tx = meth(C1, "erpnext.accounts.party.get_dashboard_info", party_type="Customer", party=CANARY)
    info(f"Q05 dashboard info: {st} {short(tx)}")
    sales_seen = st < 400 and bool(re.search(r'"(billing_this_year|total_unpaid)":\s*[1-9]', tx))
    st2, tx2 = meth(C1, "frappe.client.get_list", doctype="Loyalty Point Entry", fields='["invoice","loyalty_points"]', filters=json.dumps({"invoice": INV5}))
    R.check("Q05_customer_and_dashboard", {"dashboard_shows_other_branch_billing": sales_seen, "loyalty_entries": leak(st2, tx2, INV5)},
            {"dashboard_shows_other_branch_billing": False, "loyalty_entries": "none"})


@test
def Q06_user_without_profile_fails_open():
    """A staff user with the cashier roles but on no POS Profile (e.g. removed at shift end) is not branch-restricted."""
    s = SS["staff"]
    st, tx = meth(s, "frappe.client.get_list", doctype="Sales Invoice", fields='["name","customer"]', filters=json.dumps({"customer": CANARY}))
    st2, tx2 = res(s, "GET", f"Sales Invoice/{INV5}")
    R.check("Q06_user_without_profile_fails_open", {"list": leak(st, tx, *CAN), "doc": leak(st2, tx2, *CAN)}, {"list": "none", "doc": "none"})


# =============================================================== B. blind count (D-025 #6)
@test
def B01_blind_count_oracles():
    sku, p = take(W)
    sell("c1", P4, [(sku, 1)])
    ok, summ = api("shift_summary", S, pos_profile=P4)
    exp = next((m["expected_amount"] for m in summ["modes"] if m["mode_of_payment"] == "Cash"), None) if ok else None
    info(f"B01 true expected cash of {P4}: {exp} ({summ if not ok else ''})")
    t = {}
    ok2, pre = api("close_shift", C1, pos_profile=P4, preview=1)
    t["preview_shows_expected"] = bool(ok2 and any("expected_amount" in m for m in pre.get("modes", [])))
    st, tx = meth(C1, "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices", start=f"{today} 00:00:00", end=now(3600),
                  pos_profile=P4, user=U["c1"])
    paid = 0.0
    if st < 400:
        paid = sum(x.get("amount", 0) for x in json.loads(tx)["message"].get("payments", []) if x.get("mode_of_payment") == "Cash")
    t["get_invoices_gives_cash_sales"] = st < 400 and exp is not None and abs(500 + paid - exp) < 0.01
    inv = json.loads(tx)["message"]["invoices"] if st < 400 else []
    doc = {"doctype": "POS Closing Entry", "pos_opening_entry": SHIFT[P4], "period_start_date": get_doc("POS Opening Entry", SHIFT[P4])["period_start_date"],
           "period_end_date": now(60), "posting_date": today, "company": COMPANY, "pos_profile": P4, "user": U["c1"], "docstatus": 1,
           "payment_reconciliation": [{"mode_of_payment": m, "opening_amount": 500 if m == "Cash" else 0, "expected_amount": 0.37, "closing_amount": 0.37}
                                      for m in ("Cash", "TEST Card", "Gift Card")],
           "sales_invoices": [{"sales_invoice": i["name"], "posting_date": i["posting_date"], "customer": i["customer"], "grand_total": i["grand_total"],
                               "is_return": i["is_return"], "return_against": i["return_against"]} for i in inv if i.get("doctype") == "Sales Invoice"]}
    st, tx = res(C1, "POST", "POS Closing Entry", doc)
    info(f"B01 desk closing with a wrong expected amount: {st} {short(tx)}")
    t["closing_error_reveals_expected"] = exp is not None and st >= 400 and (f"{exp}" in tx or f"{exp:g}" in tx)
    t["closing_by_rest_submitted"] = st < 400
    R.check("B01_blind_count_oracles", t, {"preview_shows_expected": False, "get_invoices_gives_cash_sales": False,
                                           "closing_error_reveals_expected": False, "closing_by_rest_submitted": False})


@test
def B02_cashier_cancels_own_closing_to_erase_a_shortage():
    sku, p = take(W)
    sell("c3", P4X, [(sku, 1)])
    s = SS["c3"]
    ok, cl = api("close_shift", s, pos_profile=P4X, counted={"Cash": 1.0})
    if not ok:
        return R.check("B02_cashier_cancels_own_closing_to_erase_a_shortage", f"close_shift refused: {cl}", "closed")
    je = cl.get("journal_entry")
    st, tx = meth(s, "frappe.client.cancel", doctype="POS Closing Entry", name=cl["closing"])
    info(f"B02 closing {cl['closing']} JE {je} diff {cl.get('differences')}; cashier cancel: {st} {short(tx)}")
    je_status = get_doc("Journal Entry", je)["docstatus"] if je else None
    shift_state = get_doc("POS Opening Entry", SHIFT[P4X])["status"]
    R.check("B02_cashier_cancels_own_closing_to_erase_a_shortage", {"cancel": word(st), "shortage_je": je_status, "shift": shift_state},
            {"cancel": "denied", "shortage_je": 1, "shift": "Closed"})


# =============================================================== C. cash-out limit (D-025 #5)
@test
def C01_shift_limit_concurrency_and_edges():
    s = SS["c4"]
    outs = parallel([lambda: api("cash_move", login("c4"), pos_profile=P4L, direction="out", amount=400, reason=REASON_OUT) for _ in range(6)])
    posted = sum(m["amount"] for m in get_list("PARIS Cash Move", ["amount"], {"pos_opening_entry": SHIFT[P4L], "direction": "Out", "docstatus": 1}))
    info(f"C01 parallel outs {[(o[1].get('status') if o[0] else o[1]) for o in outs]} posted {posted}")
    rest = round(1500 - posted, 2)
    edge = api("cash_move", s, pos_profile=P4L, direction="out", amount=rest, reason=REASON_OUT) if rest > 0 else (True, {"status": "n/a"})
    over = api("cash_move", s, pos_profile=P4L, direction="out", amount=0.01, reason=REASON_OUT)
    st, tx = res(SS["acm"], "PUT", f"POS Profile/{P4L}", {"paris_cash_out_shift_cap": 999999})
    cap_now = get_doc("POS Profile", P4L).get("paris_cash_out_shift_cap")
    R.check("C01_shift_limit_concurrency_and_edges",
            {"posted_within_limit": posted <= 1500.0, "exactly_remaining": (edge[1] or {}).get("status") if edge[0] else edge[1],
             "one_cent_over": (over[1] or {}).get("status") if over[0] else over[1], "accountant_raises_profile_limit": word(st), "cap_raised": cap_now == 999999},
            {"posted_within_limit": True, "exactly_remaining": "created" if rest > 0 else "n/a", "one_cent_over": "pending_approval",
             "accountant_raises_profile_limit": "denied", "cap_raised": False})


# =============================================================== G. gift card maximum (D-025 #7)
@test
def G01_gift_card_max_rounding_and_concurrency():
    t = {}
    ok, a = api("gift_card_issue", C1, pos_profile=P4, amount="5000.004", mode_of_payment="Cash")
    t["5000.004"] = (get_doc("PARIS Gift Card", a["card_code"])["balance"] <= 5000.0) if ok else a
    ok, b = api("gift_card_issue", C1, pos_profile=P4, amount="5000.006", mode_of_payment="Cash")
    t["5000.006"] = (get_doc("PARIS Gift Card", b["card_code"])["balance"]) if ok else b
    ok, c = api("gift_card_issue", C1, pos_profile=P4, amount=4000, mode_of_payment="Cash")
    if ok:
        parallel([lambda: api("gift_card_topup", login("c1"), pos_profile=P4, card_code=c["card_code"], amount=600, mode_of_payment="Cash")
                  for _ in range(3)])
        t["concurrent_topups_balance"] = get_doc("PARIS Gift Card", c["card_code"])["balance"]
    R.check("G01_gift_card_max_rounding_and_concurrency", t, {"5000.004": True, "5000.006": "GIFT_CARD_LIMIT", "concurrent_topups_balance": 4600.0})


# =============================================================== A. cross-branch return approval (D-025 #2 / #4)
@test
def A01_cross_branch_approval_binding_replay_race():
    s1, _ = take(W2)
    s2, _ = take(W2)
    inv = sell("c2", P5, [(s1, 1), (s2, 1)])
    rows = [i["name"] for i in get_doc("Sales Invoice", inv)["items"]]
    t = {}
    ok, a = api("request_return_approval", C1, pos_profile=P4, original_invoice=inv, reason="customer brought it to BR4")
    if not ok:
        return R.check("A01_cross_branch_approval_binding_replay_race", f"request refused: {a}", "pending")
    ap = a["approval"]
    # the original branch's manager (BR5 has none here) / a cashier cannot decide; the BR4 manager decides
    okc, cd = api("decide_return_approval", SS["c3"], approval=ap, approve=1)
    t["cashier_decides"] = "ALLOWED" if okc else cd
    ok, d = api("decide_return_approval", SS["m1"], approval=ap, approve=1)
    t["manager_decides"] = d.get("status") if ok else d
    ok, x = api("submit_return", C1, payload={"client_uuid": str(uuid.uuid4()), "pos_profile": P4, "original_invoice": INV5,
                                              "lines": [{"row": get_doc("Sales Invoice", INV5)["items"][0]["name"], "qty": 1}], "approval": ap})
    t["approval_for_other_invoice"] = "ALLOWED" if ok else x
    def pay():
        return api("submit_return", login("c1"), payload={"client_uuid": str(uuid.uuid4()), "pos_profile": P4, "original_invoice": inv,
                                                          "lines": [{"row": rows[0], "qty": 1}], "approval": ap})
    race = parallel([pay, pay, pay])
    t["race_created"] = sum(1 for r in race if r[0] and (r[1] or {}).get("status") == "created")
    ok, y = pay()
    t["replay"] = "ALLOWED" if ok else y
    # a second approval for the other line: the approving manager uses it himself, from his own profile and drawer
    ok, a2 = api("request_return_approval", C1, pos_profile=P4, original_invoice=inv, reason="second piece, same customer")
    if ok:
        api("decide_return_approval", SS["m1"], approval=a2["approval"], approve=1)
        ok, z = api("submit_return", SS["m1"], payload={"client_uuid": str(uuid.uuid4()), "pos_profile": P4M, "original_invoice": inv,
                                                        "lines": [{"row": rows[1], "qty": 1}], "approval": a2["approval"]})
        t["approver_executes_own_approval"] = "ALLOWED" if ok else z
    stored = get_doc("PARIS Return Approval", ap)
    t["approval_records_lines_or_amount"] = any(k in stored for k in ("lines", "items", "qty", "amount", "return_amount"))
    info(f"A01 {t}")
    R.check("A01_cross_branch_approval_binding_replay_race", t,
            {"cashier_decides": "PERMISSION", "manager_decides": "approved", "approval_for_other_invoice": "APPROVAL_INVALID", "race_created": 1,
             "replay": "APPROVAL_USED", "approver_executes_own_approval": "PERMISSION", "approval_records_lines_or_amount": True})


TESTS.sort(key=lambda f: (f.__name__.startswith("B01"), f.__name__.startswith("P05")))     # B01 and P05 end shifts: run them last
for fn in TESTS:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_review2.json")
