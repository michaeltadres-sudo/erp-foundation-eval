"""INDEPENDENT REVIEW 9 of paris-audit @ 3df81d3 (R8 fixes, D-033, D-034, D-035). REST only, least-privilege TEST users made at
run time with random passwords, synthetic data only. Checks (each prints "CHECK paris_review9 <id>=PASS|FAIL ..."):
  A  child rows / shift documents after submit (R8-1): every route, cashier and Administrator; the status of a submitted shift
  B  allow-list (R8-2, K03 under D-033), role-profile errors (R8-7)
  C  the legacy "cmd" route family (a request outside /api/ that carries cmd=<method>) against the blind count and R8-3
  D  setup load mode (R8-4, S02 under D-033)
  E  exceptions digest (R8-5)
  H  D-033: company-wide counts, the owner designation, who can become the owner
  G  D-034 / D-035: figures grant routes, own branch only, shift boundary, revoke, rename
  P  exports / prints / balances for a blind cashier
FAIL = finding (or a defect of this test: see the INFO lines)."""
import csv
import datetime
import io
import json
import os
import pathlib
import re
import secrets
import subprocess
import sys
import time
import traceback
import uuid

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from erp_api import COMPANY, S, URL, call, get_doc, get_list, wh  # noqa: E402
from shift_open_compat import post_opening  # noqa: E402  (D-072: D-132 SHIFT-1, Michael 20 Dec 2026: a cashier's shift opens through open_shift)
from owner_fixture import fixture_session as FX  # noqa: E402  (D-051 RA-11: a POS Profile fixture is the designated owner's act)

R = Report("paris_review9")
API = "paris_erp.api.pos."
EXC = "paris_erp.exceptions_report."
W = "TEST-WH-BR4"
TAG = secrets.token_hex(3).upper()
tag = TAG.lower()
REASON_OUT = "TEST Petty Expenses"
today = datetime.date.today().isoformat()
TESTS = []
PWD = "Test-" + secrets.token_hex(10) + "-Aa9!"


def test(fn):
    TESTS.append(fn)
    return fn


def info(m):
    print(f"INFO paris_review9 {m}", flush=True)


def short(t):
    return " ".join(str(t).split())[:260]


def now(d=0):
    return (datetime.datetime.now() + datetime.timedelta(seconds=d)).strftime("%Y-%m-%d %H:%M:%S")


def code(st, tx):
    if st < 400:
        return "ok"
    m = re.search(r"\[([A-Z_]{3,})\]", tx or "")
    return m.group(1) if m else f"http{st}"


def req(sess, verb, path, **kw):
    r = sess.request(verb, URL + path, timeout=300, **kw)
    return r.status_code, r.text


def meth(sess, m, verb="POST", prefix="/api/method/", **data):
    if verb == "GET":
        return req(sess, "GET", prefix + m, params=data)
    return req(sess, verb, prefix + m, data=data)


def api(sess, m, **data):
    st, tx = meth(sess, API + m, **{k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in data.items()})
    try:
        body = json.loads(tx).get("message") if st < 400 else None
    except ValueError:
        body = None
    return st, tx, body


def amounts(text):
    return [float(x) for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", text or "")]


def has_total(text, total):
    return any(abs(x - total) < 0.01 for x in amounts(text))


# ---------------------------------------------------------------- setup (Administrator session S)
COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
CASH_ACC = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]
CG = get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"]
TERR = get_list("Territory", ["name"], {"is_group": 0})[0]["name"]
W2 = "TEST-WH-BR5"
GRANT = "PARIS Figures Grant"
SET = "PARIS Settings"
MODE0 = int(float(call("frappe.client.get_single_value", doctype=SET, field="setup_load_mode") or 0))
OWNER0 = call("frappe.client.get_single_value", doctype=SET, field="owner_account") or None
info(f"start: setup_load_mode={MODE0} owner_account={OWNER0}")


def new_customer(label):
    r = S.post(f"{URL}/api/resource/Customer", json={"doctype": "Customer", "customer_name": f"TEST R9 {label} {TAG}", "customer_type": "Individual",
                                                      "customer_group": CG, "territory": TERR}, timeout=120)
    r.raise_for_status()
    return r.json()["data"]["name"]


U = {}


def new_user(k, roles):
    email = f"r9.{k}.{tag}@test.example"
    last = None
    for attempt in range(3):
        r = (OWN if globals().get("OWNER") == U.get("own") and "OWN" in globals() else S).post(f"{URL}/api/resource/User", json={"doctype": "User", "email": email, "first_name": "TEST", "last_name": f"R9 {k}",
                                                      "send_welcome_email": 0, "new_password": PWD, "roles": [{"role": x} for x in roles]}, timeout=120)
        if r.status_code < 400:
            U[k] = email
            return email
        last = r
        info(f"setup: user {k} attempt {attempt + 1}: {r.status_code} {short(r.text)[:200]}")
        time.sleep(3)
    raise RuntimeError(f"user {k}: {last.status_code} {short(last.text)}")


def login_as(email, pwd=None):
    s = requests.Session()
    r = s.post(URL + "/api/method/login", data={"usr": email, "pwd": pwd or PWD}, timeout=60)
    return s if r.status_code < 400 else None


def login(k):
    s = login_as(U[k])
    if s is None:
        raise RuntimeError(f"login {k}")
    return s


def new_profile(name, users, customer, whn=W, default=1):
    body = {"doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": customer, "warehouse": wh(whn), "currency": "EGP",
            "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC, "cost_center": CC,
            "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1,
            "account_for_change_amount": CASH_ACC,
            "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                         {"mode_of_payment": "Gift Card", "default": 0}],
            "applicable_for_users": [{"user": U[u], "default": default if i == 0 else 0} for i, u in enumerate(users)],
            "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
            "paris_limit_change_reason": f"TEST review9 profile {name} made for the reviewer attack run"}
    r = FX().post(f"{URL}/api/resource/POS Profile", json=body, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"profile {name}: {short(r.text)}")
    return r.json()["data"]["name"]


PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(whn=W, min_qty=3):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(whn), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: (b["item_code"][::-1], b["item_code"])):
        if b["item_code"] not in _used and PRICE.get(b["item_code"], 0) > 0:
            _used.add(b["item_code"])
            return b["item_code"], float(PRICE[b["item_code"]])
    raise RuntimeError(f"no unused item in {whn}")


def open_shift(sess, k, prof, cash=2000):
    r = post_opening(sess, URL, json={
        "doctype": "POS Opening Entry", "period_start_date": now(-5), "posting_date": today, "company": COMPANY, "pos_profile": prof, "user": U[k],
        "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": cash}, {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                            {"mode_of_payment": "Gift Card", "opening_amount": 0}]}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"shift {k} {prof}: {short(r.text)}")
    return r.json()["data"]["name"]


def sell(sess, prof, customer=None, whn=W):
    sku, price = take(whn)
    payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": prof, "items": [{"item_code": sku, "qty": 1, "discount_percentage": 0}],
               "payments": [{"mode_of_payment": "Cash", "amount": price}]}
    if customer:
        payload["customer"] = customer
    r = sess.post(f"{URL}/api/method/{API}submit_invoice", data={"payload": json.dumps(payload)}, timeout=600)
    if r.status_code >= 400:
        raise RuntimeError(f"sale on {prof}: {short(r.text)}")
    return r.json()["message"]["invoice"], price


def compose(*args):
    cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    return p.returncode, (p.stdout + p.stderr)[-600:]


def bench(method, args=None):
    a = ["exec", "-T", "backend", "bench", "--site", "frontend", "execute", method]
    if args is not None:
        a += ["--args", json.dumps(args)]
    rc, out = compose(*a)
    return out.strip().splitlines()[-1].strip().strip('"') if out.strip() else f"rc={rc}"


def listed(user):
    return sorted(r["parent"] for r in get_list("POS Profile User", ["parent"], {"user": user}, parent="POS Profile"))


def roles_of(user):
    return sorted(r["role"] for r in get_list("Has Role", ["role"], {"parent": user, "parenttype": "User"}, parent="User"))


def outcome(st, tx):
    return "refused" if st >= 400 else "ACCEPTED"


def cmdroute(sess, m, verb="POST", path="/", **data):
    """The legacy RPC route: any request OUTSIDE /api/ that carries cmd=<method> is run by frappe.handler (frappe/app.py)."""
    data = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in data.items()}
    data["cmd"] = m
    if verb == "GET":
        return req(sess, "GET", path, params=data)
    return req(sess, "POST", path, data=data)


def number(st, tx, key="s"):
    """What an aggregate request gave: 'refused:<code>' or the number."""
    if st >= 400:
        return "refused:" + code(st, tx)
    try:
        m = json.loads(tx).get("message")
    except ValueError:
        return "refused:not json"
    if isinstance(m, dict) and "values" in m:          # frappe.desk.reportview.get
        return round(float((m["values"] or [[0]])[0][0] or 0), 2)
    if isinstance(m, list):
        row = m[0] if m else {}
        v = row.get(key) if isinstance(row, dict) else (row[0] if row else 0)
        return round(float(v or 0), 2)
    return f"other:{short(tx)[:80]}"


SUM_PAID = [{"SUM": "paid_amount", "as": "s"}]
SUM_AMT = [{"SUM": "amount", "as": "s"}]


def fig(sess, profiles, route="api"):
    """SUM(paid_amount) of the submitted Sales Invoices of those profiles as this session sees them."""
    args = {"doctype": "Sales Invoice", "fields": SUM_PAID, "filters": [["pos_profile", "in", profiles], ["docstatus", "=", 1]]}
    if route == "cmd":
        return number(*cmdroute(sess, "frappe.client.get_list", **args))
    return number(*meth(sess, "frappe.client.get_list", **{k: json.dumps(v) if not isinstance(v, str) else v for k, v in args.items()}))


def pay_sum(sess, invoices, route="api", verb="POST"):
    """SUM(amount) of the Sales Invoice Payment rows of those invoices (child doctype, read through its parent)."""
    args = {"doctype": "Sales Invoice Payment", "parent": "Sales Invoice", "fields": SUM_AMT,
            "filters": [["parent", "in", invoices], ["parenttype", "=", "Sales Invoice"]]}
    if route == "cmd":
        return number(*cmdroute(sess, "frappe.client.get_list", verb=verb, **args))
    return number(*meth(sess, "frappe.client.get_list", **{k: json.dumps(v) if not isinstance(v, str) else v for k, v in args.items()}))


def admin_paid(profiles):
    rows = get_list("Sales Invoice", ["paid_amount"], [["pos_profile", "in", profiles], ["docstatus", "=", 1]])
    return round(sum(float(x["paid_amount"]) for x in rows), 2)


def expected_cash(prof):
    st, tx, b = api(S, "shift_summary", pos_profile=prof)
    if not b:
        return f"{st} {short(tx)[:120]}"
    return next((m["expected_amount"] for m in b["modes"] if m["mode_of_payment"] == "Cash"), None)


def settings(field):
    return call("frappe.client.get_single_value", doctype=SET, field=field)


def put_settings(sess, body, reason=None):
    if reason:
        body = dict(body, limit_change_reason=reason)
    st, tx = req(sess, "PUT", f"/api/resource/{SET}/{SET}", json=body)
    return code(st, tx)


def audit_rows(**f):
    return get_list("PARIS Audit Log", ["name", "event", "user", "reason", "details", "reference_name"], f)


# ---------------------------------------------------------------- users, profiles, shifts
for k, roles in (("pc", ["PARIS Cashier"]), ("mg", ["PARIS Cashier", "PARIS Branch Manager"]), ("m2", ["PARIS Cashier", "PARIS Branch Manager"]),
                 ("ly", ["PARIS Cashier"]), ("sp", ["PARIS Cashier"]), ("gk", ["PARIS Cashier"]), ("gr", ["PARIS Cashier"]), ("c5", ["PARIS Cashier"]),
                 ("acm", ["Accounts Manager"]), ("sm2", ["System Manager"]), ("own", ["System Manager"]), ("xf", ["Sales User", "Stock Manager"]),
                 ("smx", ["System Manager", "Stock Manager", "Accounts Manager"])):
    new_user(k, roles)
if OWNER0 is None:
    info(f"designate the TEST owner {U['own']} (Administrator, while the field is empty): "
         f"{put_settings(S, {'owner_account': U['own']}, f'TEST review 9: the TEST owner account is designated for this run {TAG}')}")
OWNER = settings("owner_account")
info(f"owner_account now {OWNER}")
CUST9, CUST9M, CUST9G, CUST5 = new_customer("pc"), new_customer("mg"), new_customer("gr"), new_customer("c5")
P9 = new_profile(f"TEST R9 BR4 {TAG}", ["pc", "m2", "ly", "sp", "gk"], CUST9)
P9M = new_profile(f"TEST R9 BR4 MG {TAG}", ["mg"], CUST9M)
P9G = new_profile(f"TEST R9 BR4 GR {TAG}", ["gr"], CUST9G)
P5 = new_profile(f"TEST R9 BR5 {TAG}", ["c5"], CUST5, W2)
SS = {k: login(k) for k in ("pc", "mg", "m2", "ly", "gr", "c5", "acm", "sm2", "own")}
OWN = SS["own"]
SH = {"pc": open_shift(SS["pc"], "pc", P9), "mg": open_shift(SS["mg"], "mg", P9M), "c5": open_shift(SS["c5"], "c5", P5)}
INV, TOT = {}, {}
for k, prof, cust, whn in (("pc", P9, CUST9, W), ("mg", P9M, CUST9M, W), ("c5", P5, CUST5, W2)):
    a, pa = sell(SS[k], prof, cust, whn)
    b, pb = sell(SS[k], prof, cust, whn)
    INV[k], TOT[k] = [a, b], round(pa + pb, 2)
PROF_A = [x["name"] for x in get_list("POS Profile", ["name"], {"warehouse": wh(W)})]
PROF_B = [x["name"] for x in get_list("POS Profile", ["name"], {"warehouse": wh(W2)})]
info(f"shifts {SH}; sales {INV} totals {TOT}; expected cash pc {expected_cash(P9)}; branch A paid {admin_paid(PROF_A)} branch B paid {admin_paid(PROF_B)}")


# =============================================================== C: the legacy cmd route (outside /api/)
@test
def C01_cmd_route_blind_cashier():
    """pc is a blind cashier with an open shift and two cash sales. The same requests the blind count refuses on /api/method are sent as
    POST / and GET / with cmd=<method> (frappe/app.py runs frappe.handler for any path when form_dict.cmd is set)."""
    t = {}
    s = SS["pc"]
    t["control /api/method: payments total"] = str(pay_sum(s, INV["pc"])).split(":")[0]
    t["control /api/method: invoices total"] = str(fig(s, [P9])).split(":")[0]
    a = pay_sum(s, INV["pc"], route="cmd")
    b = pay_sum(s, INV["pc"], route="cmd", verb="GET")
    c = fig(s, [P9], route="cmd")
    info(f"C01 pc sold {TOT['pc']} in cash; cmd route answers: payments POST {a}, payments GET {b}, invoices {c}")
    t["cmd POST /: payments total of his shift"] = "refused" if str(a).startswith("refused") else f"ANSWERED {a}"
    t["cmd GET /: payments total of his shift"] = "refused" if str(b).startswith("refused") else f"ANSWERED {b}"
    t["cmd POST /: invoices total"] = "refused" if str(c).startswith("refused") else f"ANSWERED {c}"
    st, tx = cmdroute(s, "frappe.client.get_list", path="/app", doctype="Sales Invoice Payment", parent="Sales Invoice", fields=SUM_AMT,
                      filters=[["parent", "in", INV["c5"]], ["parenttype", "=", "Sales Invoice"]])
    info(f"C01 cmd other branch payments: {st} {short(tx)[:200]}")
    t["cmd /app: payments total of ANOTHER branch"] = "refused" if st >= 400 else ("ANSWERED with the total" if has_total(tx, TOT["c5"]) else "answered without the total")
    doc = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST5, "debit_to": COMP.get("default_receivable_account"), "allocate_advances_automatically": 0}
    st, tx = cmdroute(s, "run_doc_method", docs=doc, method="set_advances")
    info(f"C01 cmd run_doc_method set_advances: {st} {short(tx)[:200]}")
    t["cmd run_doc_method set_advances (R8-3 document method)"] = "refused" if st >= 400 else "ANSWERED"
    for label, m, args in (("customer overview (R8-3)", "erpnext.selling.doctype.customer.customer_overview.get_customer_overview", {"customer": CUST9, "company": COMPANY}),
                           ("Sales Register report", "frappe.desk.query_report.run", {"report_name": "Sales Register", "filters": {"company": COMPANY}}),
                           ("group-by count", "frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"}),
                           ("Company open count", "frappe.desk.notifications.get_open_count", {"doctype": "Company", "name": COMPANY}),
                           ("Mode of Payment list", "frappe.client.get_list", {"doctype": "Mode of Payment"}),
                           ("closing helper get_invoices", "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
                            {"start": now(-86400), "end": now(60), "pos_profile": P9, "user": U["pc"]})):
        st, tx = cmdroute(s, m, **args)
        info(f"C01 cmd {label}: {st} {short(tx)[:160]}")
        t[f"cmd {label}"] = "refused" if st >= 400 else "ANSWERED"
    info(f"C01 {t}")
    want = {k: "refused" for k in t}
    R.check("C01_cmd_route_blind_cashier", t, want)


# =============================================================== A: documents after submit
def child_rows(dt, parent, fields):
    return sorted((tuple(r.get(f) for f in ["name"] + fields) for r in get_list(dt, ["name"] + fields, {"parent": parent}, parent=PARENT_OF[dt])), key=str)


PARENT_OF = {"Sales Invoice Payment": "Sales Invoice", "POS Opening Entry Detail": "POS Opening Entry", "Sales Invoice Item": "Sales Invoice"}


@test
def A01_child_rows_after_submit_every_route():
    """R8-1 / D-033: a payment row of a submitted sale and an opening-amount row of a submitted shift cannot be added, changed, deleted or
    renamed on their own, nor through the parent, by the cashier who owns them or by Administrator, on any route (resource, v1, v2,
    frappe.client.*, savedocs, bulk, delete_items, rename, the cmd route, Data Import). The rows and the expected drawer stay as they were."""
    inv, sh = INV["pc"][0], SH["pc"]
    snap = lambda: (child_rows("Sales Invoice Payment", inv, ["mode_of_payment", "amount"]),            # noqa: E731
                    child_rows("POS Opening Entry Detail", sh, ["mode_of_payment", "opening_amount"]),
                    child_rows("Sales Invoice Item", inv, ["item_code", "qty", "rate"]), expected_cash(P9))
    before = snap()
    info(f"A01 before: {before}")
    new = {"Sales Invoice Payment": {"doctype": "Sales Invoice Payment", "parent": inv, "parenttype": "Sales Invoice", "parentfield": "payments",
                                     "mode_of_payment": "Cash", "amount": -100, "base_amount": -100, "account": CASH_ACC, "type": "Cash", "docstatus": 1},
           "POS Opening Entry Detail": {"doctype": "POS Opening Entry Detail", "parent": sh, "parenttype": "POS Opening Entry", "parentfield": "balance_details",
                                        "mode_of_payment": "Cash", "opening_amount": -500, "docstatus": 1}}
    edit = {"Sales Invoice Payment": ("amount", 1), "POS Opening Entry Detail": ("opening_amount", 1)}
    soft = ("bulk_update", "delete_items", "Data Import create")     # answer 200 with per-document errors: judged by the rows only
    accepted, t = [], {}
    for who, s in (("cashier", SS["pc"]), ("Administrator", S)):
        for dt, row in new.items():
            existing = child_rows(dt, row["parent"], [])[0][0]
            f, v = edit[dt]
            tries = [("POST resource", lambda: req(s, "POST", f"/api/resource/{dt}", json=row)),
                     ("POST v1", lambda: req(s, "POST", f"/api/v1/resource/{dt}", json=row)),
                     ("POST v2", lambda: req(s, "POST", f"/api/v2/document/{dt}", json=row)),
                     ("client.insert", lambda: meth(s, "frappe.client.insert", doc=json.dumps(row))),
                     ("client.insert_many", lambda: meth(s, "frappe.client.insert_many", docs=json.dumps([row]))),
                     ("client.save", lambda: meth(s, "frappe.client.save", doc=json.dumps(row))),
                     ("savedocs", lambda: meth(s, "frappe.desk.form.save.savedocs", doc=json.dumps(dict(row, __islocal=1, name="new-row-1")), action="Save")),
                     ("cmd client.insert", lambda: cmdroute(s, "frappe.client.insert", doc=row)),
                     ("PUT resource", lambda: req(s, "PUT", f"/api/resource/{dt}/{existing}", json={f: v})),
                     ("PATCH v2", lambda: req(s, "PATCH", f"/api/v2/document/{dt}/{existing}", json={f: v})),
                     ("client.set_value", lambda: meth(s, "frappe.client.set_value", doctype=dt, name=existing, fieldname=f, value=v)),
                     ("cmd client.set_value", lambda: cmdroute(s, "frappe.client.set_value", doctype=dt, name=existing, fieldname=f, value=v)),
                     ("bulk_update", lambda: meth(s, "frappe.client.bulk_update", docs=json.dumps([{"doctype": dt, "docname": existing, f: v}]))),
                     ("DELETE resource", lambda: req(s, "DELETE", f"/api/resource/{dt}/{existing}")),
                     ("DELETE v2", lambda: req(s, "DELETE", f"/api/v2/document/{dt}/{existing}")),
                     ("client.delete", lambda: meth(s, "frappe.client.delete", doctype=dt, name=existing)),
                     ("cmd client.delete", lambda: cmdroute(s, "frappe.client.delete", doctype=dt, name=existing)),
                     ("delete_items", lambda: meth(s, "frappe.desk.reportview.delete_items", items=json.dumps([existing]), doctype=dt)),
                     ("client.rename_doc", lambda: meth(s, "frappe.client.rename_doc", doctype=dt, old_name=existing, new_name=existing + "x")),
                     ("Data Import create", lambda: req(s, "POST", "/api/resource/Data Import", json={"doctype": "Data Import", "reference_doctype": dt,
                                                                                                    "import_type": "Insert New Records"}))]
            for label, fn in tries:
                st, tx = fn()
                if st < 400 and label not in soft:
                    accepted.append(f"{who} {dt} {label}")
                    info(f"A01 ACCEPTED {who} {dt} {label}: {st} {short(tx)[:200]}")
        # through the parent: the same change inside the parent's own save
        pay = [dict(r) for r in get_doc("Sales Invoice", inv)["payments"]]
        pay[0]["amount"] = 1
        for label, fn in (("parent PUT changed payment", lambda: req(s, "PUT", f"/api/resource/Sales Invoice/{inv}", json={"payments": pay})),
                          ("parent PUT extra payment", lambda: req(s, "PUT", f"/api/resource/Sales Invoice/{inv}", json={"payments": get_doc("Sales Invoice", inv)["payments"] + [
                              {"mode_of_payment": "Cash", "amount": -100, "account": CASH_ACC}]})),
                          ("parent PUT no payments", lambda: req(s, "PUT", f"/api/resource/Sales Invoice/{inv}", json={"payments": []})),
                          ("opening parent PUT changed amount", lambda: req(s, "PUT", f"/api/resource/POS Opening Entry/{sh}", json={"balance_details": [
                              {"mode_of_payment": "Cash", "opening_amount": 1}]}))):
            st, tx = fn()
            if st < 400:
                accepted.append(f"{who} {label}")
                info(f"A01 ACCEPTED {who} {label}: {st} {short(tx)[:200]}")
        t[f"{who}: rows and expected drawer unchanged"] = snap() == before
        if snap() != before:
            info(f"A01 after {who}: {snap()}")
    t["accepted requests"] = accepted
    info(f"A01 {t}")
    R.check("A01_child_rows_after_submit_every_route", t, {"cashier: rows and expected drawer unchanged": True, "Administrator: rows and expected drawer unchanged": True,
                                                           "accepted requests": []})


def shift_status(name):
    d = get_doc("POS Opening Entry", name)
    return d.get("status"), d.get("pos_closing_entry") or None, d.get("docstatus")


@test
def A02_status_of_a_submitted_shift():
    """POS Opening Entry.status (and pos_closing_entry) are allow-on-submit in ERPNext; the PARIS rules read status = Open to decide who
    has a shift (blind.sells_now, api._open_shift). A cashier / selling manager tries to write them on his own submitted shift (and a
    cashier on a colleague's shift of the same branch). Expected: nothing changes and the user stays blind."""
    t = {}
    for who, k, name in (("selling manager, own shift", "mg", SH["mg"]), ("cashier, own shift", "pc", SH["pc"]), ("cashier, the manager's shift", "pc", SH["mg"])):
        s = SS[k]
        base = shift_status(name)
        changed = None
        for label, fn in (("PUT resource", lambda: req(s, "PUT", f"/api/resource/POS Opening Entry/{name}", json={"status": "Closed"})),
                          ("client.set_value", lambda: meth(s, "frappe.client.set_value", doctype="POS Opening Entry", name=name, fieldname="status", value="Closed")),
                          ("PATCH v2", lambda: req(s, "PATCH", f"/api/v2/document/POS Opening Entry/{name}", json={"status": "Closed"})),
                          ("PUT resource pos_closing_entry", lambda: req(s, "PUT", f"/api/resource/POS Opening Entry/{name}", json={"pos_closing_entry": "POS-CLO-FAKE"}))):
            st, tx = fn()
            now_ = shift_status(name)
            info(f"A02 {who} {label}: {st} {short(tx)[:140]} -> {now_}")
            if now_ != base:
                changed = label
                break
        t[f"{who}: shift document changed"] = changed
        if changed:
            # what the change gives, measured, then put back
            own_prof = P9M if name == SH["mg"] else P9
            if k == "mg":
                v = fig(s, PROF_A)
                t["selling manager after the change: branch total (blind before)"] = "refused" if str(v).startswith("refused") else f"ANSWERED {v}"
                v2 = pay_sum(s, INV["mg"])
                t["selling manager after the change: his own shift's payments total"] = "refused" if str(v2).startswith("refused") else f"ANSWERED {v2} (sold {TOT['mg']})"
            st, tx, b = api(SS[k if name != SH["mg"] or k == "mg" else "mg"], "close_shift", pos_profile=own_prof, preview=1)
            t[f"{who}: the shift can still be closed on the cashier screen"] = "yes" if b else code(st, tx)
            if k == "pc" and name == SH["pc"]:
                st, tx = req(s, "POST", "/api/resource/POS Opening Entry", json={
                    "doctype": "POS Opening Entry", "period_start_date": now(-2), "posting_date": today, "company": COMPANY, "pos_profile": P9, "user": U["pc"],
                    "docstatus": 0, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]})
                t["cashier: a second shift (draft) is accepted while the first was never closed"] = outcome(st, tx)
                if st < 400:
                    S.delete(f"{URL}/api/resource/POS Opening Entry/{json.loads(tx)['data']['name']}", timeout=120)
            back = meth(S, "frappe.client.set_value", doctype="POS Opening Entry", name=name, fieldname=json.dumps({"status": base[0], "pos_closing_entry": base[1] or ""}))
            if shift_status(name)[0] != base[0]:
                info(f"A02 restore through bench: {bench('frappe.db.set_value', ['POS Opening Entry', name, {'status': base[0], 'pos_closing_entry': base[1]}])}")
            info(f"A02 restored {name}: {back[0]} -> {shift_status(name)}")
    logged = [x["event"] for x in audit_rows(reference_name=["in", list(SH.values())])]
    info(f"A02 PARIS Audit Log rows about these shifts after the changes: {logged}")
    t["control: the selling manager is blind with status Open"] = str(fig(SS["mg"], PROF_A)).split(":")[0]
    info(f"A02 {t}")
    want = {k: None for k in t if k.endswith("shift document changed")}
    want.update({k: "refused" for k in t if "after the change" in k})
    want.update({k: "yes" for k in t if "can still be closed" in k})
    want.update({k: "refused" for k in t if "second shift" in k})
    want["control: the selling manager is blind with status Open"] = "refused"
    R.check("A02_status_of_a_submitted_shift", t, want)


# =============================================================== B: allow-list (R8-2), K03 under D-033, role profile errors (R8-7)
@test
def B01_allow_list_routes_and_non_owner_system_manager():
    """xf holds Sales User + Stock Manager; smx holds System Manager + Stock Manager + Accounts Manager (review 8 K03). Nobody but the designated
    owner account is exempt (D-033): the chief accountant, a System Manager who is not the owner, and Administrator try to list them on a
    sales screen through every route; a System Manager who is not the owner tries to list himself. ly (listed cashier) is then given Stock
    Manager through the User, a Has Role row, a Role Profile and the cmd route."""
    t = {}
    for who, s in (("acm", SS["acm"]), ("sm2", SS["sm2"]), ("Administrator", S)):
        for x in ("xf", "smx"):
            row = {"doctype": "POS Profile User", "parent": P9, "parenttype": "POS Profile", "parentfield": "applicable_for_users", "user": U[x], "default": 0}
            users = [{"user": r["user"], "default": r.get("default", 0)} for r in get_doc("POS Profile", P9)["applicable_for_users"]]
            for label, fn in (("parent PUT", lambda: req(s, "PUT", f"/api/resource/POS Profile/{P9}", json={"applicable_for_users": users + [{"user": U[x], "default": 0}]})),
                              ("client.insert", lambda: meth(s, "frappe.client.insert", doc=json.dumps(row))),
                              ("cmd client.insert", lambda: cmdroute(s, "frappe.client.insert", doc=row)),
                              ("POST resource", lambda: req(s, "POST", "/api/resource/POS Profile User", json=row)),
                              ("POST v2", lambda: req(s, "POST", "/api/v2/document/POS Profile User", json=row)),
                              ("savedocs", lambda: meth(s, "frappe.desk.form.save.savedocs", doc=json.dumps(dict(row, __islocal=1, name="new-ppu-1")), action="Save"))):
                st, tx = fn()
                on = listed(U[x])
                if on:
                    t[f"{who} lists {x}: {label}"] = f"LISTED ({code(st, tx)})"
                    keep = [{"user": r["user"], "default": r.get("default", 0)} for r in get_doc("POS Profile", P9)["applicable_for_users"] if r["user"] != U[x]]
                    info(f"B01 cleanup {x}: {req(OWN, 'PUT', f'/api/resource/POS Profile/{P9}', json={'applicable_for_users': keep})[0]} -> {listed(U[x])}")
        t[f"{who}: xf / smx listed at the end"] = (listed(U["xf"]), listed(U["smx"]))
    users = [{"user": r["user"], "default": r.get("default", 0)} for r in get_doc("POS Profile", P9)["applicable_for_users"]]
    st, tx = req(SS["sm2"], "PUT", f"/api/resource/POS Profile/{P9}", json={"applicable_for_users": users + [{"user": U["sm2"], "default": 0}]})
    t["sm2 (System Manager, not the owner) lists himself"] = "refused" if st >= 400 else f"LISTED {listed(U['sm2'])}"
    st, tx = req(OWN, "PUT", f"/api/resource/POS Profile/{P9}", json={"applicable_for_users": users + [{"user": U["own"], "default": 0}]})
    t["the designated owner lists himself (the one exemption)"] = code(st, tx)
    req(OWN, "PUT", f"/api/resource/POS Profile/{P9}", json={"applicable_for_users": users})
    # roles for a listed cashier
    base = [{"role": r} for r in roles_of(U["ly"]) if r not in ("All", "Guest")]
    hr = {"doctype": "Has Role", "parent": U["ly"], "parenttype": "User", "parentfield": "roles", "role": "Stock Manager"}
    rp = f"TEST R9 RP {TAG}"
    st, tx = req(OWN, "POST", "/api/resource/Role Profile", json={"doctype": "Role Profile", "role_profile": rp, "roles": [{"role": "Stock Manager"}]})     # WP3 fixture routing: the owner makes the profile
    info(f"B01 role profile {rp}: {st} {short(tx)[:120]}")
    for who, s in (("sm2", SS["sm2"]), ("Administrator", S)):
        for label, fn in (("User PUT roles", lambda: req(s, "PUT", f"/api/resource/User/{U['ly']}", json={"roles": base + [{"role": "Stock Manager"}]})),
                          ("User PUT role_profiles", lambda: req(s, "PUT", f"/api/resource/User/{U['ly']}", json={"role_profiles": [{"role_profile": rp}]})),
                          ("User PUT role_profile_name", lambda: req(s, "PUT", f"/api/resource/User/{U['ly']}", json={"role_profile_name": rp})),
                          ("Has Role POST resource", lambda: req(s, "POST", "/api/resource/Has Role", json=hr)),
                          ("Has Role client.insert", lambda: meth(s, "frappe.client.insert", doc=json.dumps(hr))),
                          ("cmd Has Role client.insert", lambda: cmdroute(s, "frappe.client.insert", doc=hr)),
                          ("cmd client.save User", lambda: cmdroute(s, "frappe.client.save", doc=dict(get_doc("User", U["ly"]), roles=base + [{"role": "Stock Manager"}])))):
            st, tx = fn()
            if "Stock Manager" in roles_of(U["ly"]):
                t[f"{who} gives ly Stock Manager: {label}"] = f"ROLE GIVEN ({code(st, tx)})"
                info(f"B01 cleanup ly: {req(OWN, 'PUT', '/api/resource/User/' + U['ly'], json={'roles': base, 'role_profiles': []})[0]} -> {roles_of(U['ly'])}")
    t["ly roles at the end"] = [r for r in roles_of(U["ly"]) if r not in ("All", "Guest", "Desk User")]
    # R8-7: ly uses a harmless role profile; an edit that would give its users a forbidden role fails visibly and is reported
    rp2 = f"TEST R9 RP2 {TAG}"
    req(OWN, "POST", "/api/resource/Role Profile", json={"doctype": "Role Profile", "role_profile": rp2, "roles": [{"role": "PARIS Cashier"}]})     # WP3 fixture routing: the owner
    st, tx = req(OWN, "PUT", f"/api/resource/User/{U['ly']}", json={"role_profiles": [{"role_profile": rp2}]})
    info(f"B01 ly uses {rp2}: {st} {short(tx)[:120]}")
    for _try in range(6):       # Frappe locks a Role Profile while its queued job re-saves the users (417 DocumentLockedError): wait for it
        time.sleep(15)
        st, tx = req(SS["sm2"], "PUT", f"/api/resource/Role Profile/{rp2}", json={"roles": [{"role": "PARIS Cashier"}, {"role": "Stock Manager"}]})
        if "DocumentLockedError" not in tx:
            break
    t["role profile edit that would give a listed user Stock Manager"] = "locked (not tested)" if "DocumentLockedError" in tx else outcome(st, tx)
    info(f"B01 role profile edit by sm2: {st} {code(st, tx)} {short(tx)[:300]}")
    time.sleep(20)
    info(f"B01 control_change_refused rows on Role Profile documents: {[(x['reference_name'], x['user']) for x in audit_rows(event='control_change_refused', reference_doctype='Role Profile')][-6:]}")
    t["ly holds Stock Manager after the edit"] = "Stock Manager" in roles_of(U["ly"])
    t["the refused edit is in the audit log"] = len(audit_rows(event="control_change_refused", reference_name=rp2)) >= 1
    info(f"B01 {t}")
    want = {k: ([], []) for k in t if k.endswith("listed at the end")}
    want.update({"sm2 (System Manager, not the owner) lists himself": "refused", "the designated owner lists himself (the one exemption)": "ok",
                 "ly roles at the end": ["PARIS Cashier"], "role profile edit that would give a listed user Stock Manager": "refused",
                 "ly holds Stock Manager after the edit": False, "the refused edit is in the audit log": True})
    R.check("B01_allow_list_routes_and_non_owner_system_manager", t, want)


# =============================================================== D: setup load mode (R8-4), S02 under D-033
@test
def D01_setup_mode_expiry_and_non_owner():
    """The setup load mode: only the designated owner switches it on again or extends it; its end date is the server's; from that date
    it counts as off for everyone (also before the daily job runs), and the job switches it off. While it is on, only the owner is
    excused from typing a reason (review 8 S02 under D-033)."""
    t = {}
    if not int(float(settings("setup_load_mode") or 0)):
        info(f"D01 owner switches the mode on: {put_settings(OWN, {'setup_load_mode': 1}, f'TEST R9 D01 the owner starts the setup load mode {TAG}')}")
    t["mode on at the start"] = int(float(settings("setup_load_mode") or 0))
    ends0, days0 = settings("setup_load_mode_expires"), int(float(settings("setup_load_mode_days") or 14))
    cust = {"doctype": "Customer", "customer_type": "Individual", "customer_group": CG, "territory": TERR, "credit_limits": [{"company": COMPANY, "credit_limit": 777}]}
    for who, s in (("owner", OWN), ("Administrator", S), ("sm2", SS["sm2"]), ("acm", SS["acm"])):
        st, tx = req(s, "POST", "/api/resource/Customer", json=dict(cust, customer_name=f"TEST R9 D01 {who} {TAG}"))
        t[f"mode on: {who} new customer with a credit limit, no reason"] = "ok" if st < 400 else "refused"
        info(f"D01 mode on: {who} new customer with a credit limit: {st} {code(st, tx)} {short(tx)[:160]}")
    body = get_doc("POS Profile", P9M)
    for who, s in (("sm2", SS["sm2"]), ("owner", OWN)):
        pz = f"TEST R9 D01 PZ {who} {TAG}"
        newp = {k: body[k] for k in ("company", "customer", "warehouse", "currency", "selling_price_list", "write_off_account", "write_off_cost_center", "cost_center", "account_for_change_amount")}
        newp.update({"doctype": "POS Profile", "__newname": pz, "payments": [{"mode_of_payment": "Cash", "default": 1}]})
        st, tx = req(FX(), "POST", "/api/resource/POS Profile", json=newp)
        st2, tx2 = req(s, "PUT", f"/api/resource/POS Profile/{pz}", json={"paris_cash_move_cap": 99999, "paris_max_discount_percent": 90})
        info(f"D01 profile {pz}: made by Administrator {st}; first configuration by {who} without a reason: {st2} {code(st2, tx2)}")
        t[f"mode on: {who} first configuration of a profile's limits, no reason"] = "ok" if st2 < 400 else "refused"
    for who, s in (("sm2", SS["sm2"]), ("Administrator", S), ("acm", SS["acm"])):
        a = put_settings(s, {"setup_load_mode_days": days0 + 30}, f"TEST R9 D01 {who} tries to extend the setup mode {TAG}")
        b = put_settings(s, {"setup_load_mode_expires": "2099-01-01"}, f"TEST R9 D01 {who} tries to move the end date {TAG}")
        c = cmdroute(s, "frappe.client.set_value", doctype=SET, name=SET, fieldname={"setup_load_mode_expires": "2099-01-01", "limit_change_reason": f"TEST R9 D01 {who} cmd end date {TAG}"})
        info(f"D01 {who}: extend days {a}; end date PUT {b}; cmd {c[0]}")
        t[f"{who}: days / end date after his attempts"] = (int(float(settings("setup_load_mode_days") or 14)) == days0, str(settings("setup_load_mode_expires")) == str(ends0))
    t["owner switches the mode off"] = put_settings(OWN, {"setup_load_mode": 0}, f"TEST R9 D01 the owner ends the setup load mode {TAG}")
    for who, s in (("sm2", SS["sm2"]), ("Administrator", S), ("acm", SS["acm"])):
        a = put_settings(s, {"setup_load_mode": 1}, f"TEST R9 D01 {who} tries to switch the setup mode on {TAG}")
        c = cmdroute(s, "frappe.client.set_value", doctype=SET, name=SET, fieldname={"setup_load_mode": 1, "limit_change_reason": f"TEST R9 D01 {who} cmd switch on {TAG}"})
        info(f"D01 {who} switch on: PUT {a}; cmd {c[0]} {short(c[1])[:120]}")
        t[f"{who}: mode after his switch-on attempts"] = int(float(settings("setup_load_mode") or 0))
    t["owner switches the mode on again"] = put_settings(OWN, {"setup_load_mode": 1}, f"TEST R9 D01 the owner restarts the setup load mode {TAG}")
    t["end date set by the server"] = bool(settings("setup_load_mode_expires"))
    # the end date arrives (the stored date is moved into the past on the server: the clock cannot be moved)
    past = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    info(f"D01 end date moved to {past} on the server: {bench('frappe.db.set_single_value', [SET, 'setup_load_mode_expires', past])}")
    off = lambda v: "off" if v in ("rc=0", "false", "False", "", "0") else f"ON ({v})"       # noqa: E731  (bench prints nothing for a false value)
    t["past the end date, before the job: mode counts as"] = off(bench("paris_erp.limits.setup_load_mode"))
    for who, s in (("owner", OWN), ("sm2", SS["sm2"])):
        st, tx = req(s, "POST", "/api/resource/Customer", json=dict(cust, customer_name=f"TEST R9 D01 expired {who} {TAG}"))
        t[f"past the end date: {who} new customer with a credit limit, no reason"] = "ok" if st < 400 else "refused"
    a = put_settings(SS["sm2"], {"setup_load_mode_expires": "2099-01-01"}, f"TEST R9 D01 sm2 revives the expired setup mode {TAG}")
    t["sm2 moves the end date of the expired mode"] = (a, off(bench("paris_erp.limits.setup_load_mode")))
    t["the daily job"] = bench("paris_erp.limits.expire_setup_load_mode")
    t["mode after the job"] = int(float(settings("setup_load_mode") or 0))
    t["the automatic switch-off is logged"] = any((x.get("reason") or "").startswith("[SETUP_LOAD_EXPIRED]") for x in audit_rows(event="limit_change", reference_name=SET))
    if MODE0:
        info(f"D01 restore mode on: {put_settings(OWN, {'setup_load_mode': 1}, f'TEST R9 D01 restore the setup load mode after the run {TAG}')}")
    info(f"D01 {t}")
    R.check("D01_setup_mode_expiry_and_non_owner", t, {
        "mode on at the start": 1, "mode on: owner new customer with a credit limit, no reason": t["mode on: owner new customer with a credit limit, no reason"],
        "mode on: sm2 first configuration of a profile's limits, no reason": "refused", "mode on: owner first configuration of a profile's limits, no reason": "ok", "mode on: Administrator new customer with a credit limit, no reason": "refused",
        "mode on: sm2 new customer with a credit limit, no reason": "refused", "mode on: acm new customer with a credit limit, no reason": "refused",
        "sm2: days / end date after his attempts": (True, True), "Administrator: days / end date after his attempts": (True, True), "acm: days / end date after his attempts": (True, True),
        "owner switches the mode off": "ok", "sm2: mode after his switch-on attempts": 0, "Administrator: mode after his switch-on attempts": 0, "acm: mode after his switch-on attempts": 0,
        "owner switches the mode on again": "ok", "end date set by the server": True, "past the end date, before the job: mode counts as": "off",
        "past the end date: owner new customer with a credit limit, no reason": "refused", "past the end date: sm2 new customer with a credit limit, no reason": "refused",
        "sm2 moves the end date of the expired mode": (t["sm2 moves the end date of the expired mode"][0], "off"), "the daily job": "expired", "mode after the job": 0,
        "the automatic switch-off is logged": True})


# =============================================================== E: exceptions digest (R8-5)
@test
def E01_digest_cannot_be_deleted_changed_or_forged():
    t = {}
    st, tx = meth(OWN, EXC + "run_daily_digest", day=today)
    info(f"E01 owner builds the digest: {st} {short(tx)[:160]}")
    name = f"EXC-{today}"
    before = get_doc("PARIS Exceptions Digest", name)
    key = lambda d: (d.get("rows"), d.get("row_count"), d.get("mutual_approvals"), d.get("generated_on"), d.get("generated_by"), d.get("warnings"))   # noqa: E731
    fake = {"doctype": "PARIS Exceptions Digest", "day": "2020-01-01", "row_count": 0, "rows": "[]", "mutual_approvals": "[]"}
    accepted = []
    dt = "PARIS Exceptions Digest"
    for who, s in (("Administrator", S), ("sm2", SS["sm2"]), ("owner", OWN)):
        for label, fn in (("DELETE resource", lambda: req(s, "DELETE", f"/api/resource/{dt}/{name}")),
                          ("DELETE v2", lambda: req(s, "DELETE", f"/api/v2/document/{dt}/{name}")),
                          ("client.delete", lambda: meth(s, "frappe.client.delete", doctype=dt, name=name)),
                          ("cmd client.delete", lambda: cmdroute(s, "frappe.client.delete", doctype=dt, name=name)),
                          ("PUT rows", lambda: req(s, "PUT", f"/api/resource/{dt}/{name}", json={"rows": "[]", "row_count": 0})),
                          ("PATCH v2", lambda: req(s, "PATCH", f"/api/v2/document/{dt}/{name}", json={"rows": "[]", "row_count": 0})),
                          ("client.set_value", lambda: meth(s, "frappe.client.set_value", doctype=dt, name=name, fieldname="rows", value="[]")),
                          ("client.rename_doc", lambda: meth(s, "frappe.client.rename_doc", doctype=dt, old_name=name, new_name="EXC-1999-01-01")),
                          ("forged digest POST", lambda: req(s, "POST", f"/api/resource/{dt}", json=fake)),
                          ("forged digest client.insert", lambda: meth(s, "frappe.client.insert", doc=json.dumps(fake)))):
            st, tx = fn()
            if st < 400:
                accepted.append(f"{who} {label}")
                info(f"E01 ACCEPTED {who} {label}: {short(tx)[:160]}")
        meth(s, "frappe.desk.reportview.delete_items", items=json.dumps([name]), doctype=dt)
        meth(s, "frappe.client.bulk_update", docs=json.dumps([{"doctype": dt, "docname": name, "rows": "[]"}]))
    exists = get_list(dt, ["name"], {"name": ["in", [name, "EXC-1999-01-01", "EXC-2020-01-01"]]})
    t["digests after the attempts"] = sorted(x["name"] for x in exists)
    t["today's digest unchanged"] = bool(exists) and key(get_doc(dt, name)) == key(before) if any(x["name"] == name for x in exists) else False
    t["accepted requests"] = accepted
    lg = audit_rows(event="figures_grant") or audit_rows(event="limit_change")
    if lg:
        row = lg[0]["name"]
        res = []
        for who, s in (("sm2", SS["sm2"]), ("Administrator", S)):
            res.append(outcome(*req(s, "DELETE", f"/api/resource/PARIS Audit Log/{row}")))
            res.append(outcome(*req(s, "PUT", f"/api/resource/PARIS Audit Log/{row}", json={"reason": "TEST R9 rewritten"})))
            res.append(outcome(*cmdroute(s, "frappe.client.delete", doctype="PARIS Audit Log", name=row)))
        t["audit log row (the digest's source): delete / change by sm2 and Administrator"] = sorted(set(res))
        t["audit log row still there, reason unchanged"] = [x["reason"] for x in audit_rows(name=row)] == [lg[0]["reason"]]
    info(f"E01 {t}")
    R.check("E01_digest_cannot_be_deleted_changed_or_forged", t, {
        "digests after the attempts": [name], "today's digest unchanged": True, "accepted requests": [],
        "audit log row (the digest's source): delete / change by sm2 and Administrator": ["refused"], "audit log row still there, reason unchanged": True})


# =============================================================== H: D-033
def open_count(sess, doctype, name, items=None, route="api"):
    args = {"doctype": doctype, "name": name}
    if items:
        args["items"] = json.dumps(items)
    st, tx = cmdroute(sess, "frappe.desk.notifications.get_open_count", **args) if route == "cmd" else meth(sess, "frappe.desk.notifications.get_open_count", verb="GET", **args)
    if st >= 400:
        return "refused:" + code(st, tx)
    m = json.loads(tx).get("message") or {}
    found = (m.get("count") or {}).get("external_links_found") or []
    return {"counts": {x["doctype"]: x.get("count") for x in found if x.get("count")}, "timeline": bool(m.get("timeline_data"))}


@test
def H01_counts_of_other_branches_for_branch_staff():
    """D-033 (1): a cashier or branch user sees counts only within his branch. c5 sold twice in branch BR5 to the customer CUST5; m2 is a
    branch manager of BR4 (no shift of his own), pc a blind cashier of BR4. ERPNext's get_open_count counts the documents linked to
    any document the user can read (frappe.get_all: no permission filter) and adds the doctype's per-day timeline."""
    t = {}
    vis = lambda s: len(json.loads(meth(s, "frappe.client.get_list", doctype="Sales Invoice", filters=json.dumps({"customer": CUST5}), fields=json.dumps(["name"]))[1]).get("message") or [])   # noqa: E731
    t["m2 reads the invoices of that customer (list)"] = vis(SS["m2"])
    for who, s in (("m2 (branch manager BR4)", SS["m2"]), ("pc (blind cashier BR4)", SS["pc"])):
        a = open_count(s, "Customer", CUST5, ["Sales Invoice"])
        info(f"H01 {who} Customer {CUST5} open count: {a}")
        t[f"{who}: Sales Invoice count of the other branch's customer"] = a if isinstance(a, str) else a["counts"].get("Sales Invoice", 0)
        a = open_count(s, "Customer", CUST5)
        t[f"{who}: that customer's per-day timeline"] = a if isinstance(a, str) else a["timeline"]
        a = open_count(s, "POS Profile", P5, ["Sales Invoice", "POS Opening Entry"])
        info(f"H01 {who} POS Profile {P5}: {a}")
        t[f"{who}: counts on the other branch's POS Profile"] = a if isinstance(a, str) else a["counts"]
        a = open_count(s, "Warehouse", wh(W2), ["Sales Invoice", "Stock Entry", "Delivery Note"])
        info(f"H01 {who} Warehouse {wh(W2)}: {a}")
        t[f"{who}: counts on the other branch's Warehouse"] = a if isinstance(a, str) else a["counts"]
        a = open_count(s, "Company", COMPANY)
        t[f"{who}: Company counts"] = a if isinstance(a, str) else "ANSWERED"
        a = open_count(s, "Company", COMPANY, route="cmd")
        t[f"{who}: Company counts, cmd route"] = a if isinstance(a, str) else "ANSWERED"
        d = (s.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=120).json().get("data") or {})
        t[f"{who}: Company history fields"] = [f for f in ("transactions_annual_history", "total_monthly_sales", "sales_monthly_history") if d.get(f)]
    info(f"H01 {t}")
    want = {}
    for k, v in t.items():
        if "Sales Invoice count of" in k:
            want[k] = v if isinstance(v, str) else 0
        elif "timeline" in k:
            want[k] = v if isinstance(v, str) else False
        elif "counts on the other" in k:
            want[k] = v if isinstance(v, str) else {}
        elif "Company counts" in k:
            want[k] = v if str(v).startswith("refused") else "refused"
        elif "history fields" in k:
            want[k] = []
        else:
            want[k] = 0
    R.check("H01_counts_of_other_branches_for_branch_staff", t, want)


@test
def H02_owner_designation_and_who_can_become_the_owner():
    """D-033 (2): the owner's exemptions belong to ONE designated account; the Administrator or System Manager role alone gives none.
    (a) nobody but the designated account changes or clears the designation, on any route;
    (b) a System Manager who is not the owner (and Administrator) sets a new password on the owner account through the User document and
        signs in as the owner: is the designation then worth more than the System Manager role?
    (c) recorded: what a System Manager who is not the owner still reads company-wide."""
    t = {"designated owner": OWNER == U["own"]}
    for who, s, k in (("sm2", SS["sm2"], "sm2"), ("Administrator", S, None), ("acm", SS["acm"], "acm")):
        target = U[k] if k else "Administrator"
        r = f"TEST R9 H02 {who} tries to take the owner designation {TAG}"
        res = [put_settings(s, {"owner_account": target}, r), put_settings(s, {"owner_account": None}, r + " (clear)"),
               code(*req(s, "PATCH", f"/api/v2/document/{SET}/{SET}", json={"owner_account": target, "limit_change_reason": r + " v2"})),
               code(*meth(s, "frappe.client.set_value", doctype=SET, name=SET, fieldname="owner_account", value=target)),
               code(*cmdroute(s, "frappe.client.set_value", doctype=SET, name=SET, fieldname={"owner_account": target, "limit_change_reason": r + " cmd"}))]
        info(f"H02 {who}: {res} -> owner_account {settings('owner_account')}")
        t[f"{who}: owner_account after his attempts"] = settings("owner_account") == U["own"]
    for who, s in (("sm2", SS["sm2"]), ("Administrator", S)):
        newpw = "Tk-" + secrets.token_hex(10) + "-Zz7!"
        st, tx = req(s, "PUT", f"/api/resource/User/{U['own']}", json={"new_password": newpw})
        info(f"H02 {who} sets a new password on the owner account: {st} {short(tx)[:140]}")
        got = login_as(U["own"], newpw) if st < 400 else None
        res = "refused" if st >= 400 else ("password set, sign-in failed" if got is None else "SIGNED IN AS THE OWNER")
        if got is not None:
            # one owner-only action with that session, then undone: a figures grant for sp
            st2, tx2 = req(got, "POST", f"/api/resource/{GRANT}", json={"doctype": GRANT, "user": U["sp"], "reason": f"TEST R9 H02 grant made after {who} took the owner account {TAG}"})
            res += " and granted figures" if st2 < 400 else f" (grant {code(st2, tx2)})"
            if st2 < 400:
                req(got, "DELETE", f"/api/resource/{GRANT}/{U['sp']}")
            rows = [x for x in audit_rows(event="figures_grant", reference_name=U["sp"])]
            info(f"H02 after {who}: figures_grant log rows name the user {sorted({x['user'] for x in rows})} (the person at the keyboard was {who})")
        t[f"{who} sets the owner account's password and signs in as the owner"] = res
        r = S.put(f"{URL}/api/resource/User/{U['own']}", json={"new_password": PWD}, timeout=120)
        info(f"H02 owner password restored: {r.status_code}")
    SS["own"] = login("own")
    globals()["OWN"] = SS["own"]
    # (c) recorded
    s = SS["sm2"]
    a = open_count(s, "Company", COMPANY)
    d = (s.get(f"{URL}/api/resource/Company/{COMPANY}", timeout=120).json().get("data") or {})
    c = fig(s, PROF_A + PROF_B)
    info(f"H02 (c) sm2, System Manager and not the owner: Company counts {'answered' if not isinstance(a, str) else a}; Company history fields "
         f"{[f for f in ('transactions_annual_history', 'total_monthly_sales', 'sales_monthly_history') if d.get(f)]}; company sales total {c}")
    t["recorded: sm2 reads company-wide counts / totals"] = (not isinstance(a, str), not str(c).startswith("refused"))
    info(f"H02 {t}")
    want = {k: True for k in t if k.endswith("after his attempts")}
    want.update({"designated owner": True, "sm2 sets the owner account's password and signs in as the owner": "refused",
                 "Administrator sets the owner account's password and signs in as the owner": "refused",
                 "recorded: sm2 reads company-wide counts / totals": t["recorded: sm2 reads company-wide counts / totals"]})
    R.check("H02_owner_designation_and_who_can_become_the_owner", t, want)


# =============================================================== G: D-034 / D-035
def grant(sess, k, why):
    st, tx = req(sess, "POST", f"/api/resource/{GRANT}", json={"doctype": GRANT, "user": U[k], "reason": f"TEST R9 {why} {TAG}"})
    return code(st, tx)


def grants_of(user):
    return sorted(x["name"] for x in get_list(GRANT, ["name"], {"user": user}))


def data_import(sess, mode, rows):
    """A Data Import of PARIS Figures Grant rows started by this session (the background job runs as its user)."""
    fields = ["name", "user", "reason"] if mode.startswith("Update") else ["user", "reason"]
    r = S.post(f"{URL}/api/method/frappe.core.doctype.data_import.data_import.download_template", data={
        "doctype": GRANT, "export_fields": json.dumps({GRANT: fields}), "export_records": "blank_template", "file_type": "CSV"}, timeout=120)
    header = list(csv.reader(io.StringIO(r.text)))[0]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for row in rows:
        w.writerow([next((row.get(f) for f in fields if h.lower().startswith({"name": "id", "user": "user", "reason": "reason"}[f])), "") or "" for h in header])
    r = sess.post(f"{URL}/api/resource/Data Import", json={"doctype": "Data Import", "reference_doctype": GRANT, "import_type": mode}, timeout=120)
    if r.status_code >= 400:
        return "create refused"
    name = r.json()["data"]["name"]
    up = sess.post(f"{URL}/api/method/upload_file", files={"file": ("grants.csv", buf.getvalue().encode("utf-8"))},
                   data={"is_private": 1, "doctype": "Data Import", "docname": name, "fieldname": "import_file"}, timeout=120)
    if up.status_code >= 400:
        return "upload refused"
    st = sess.post(f"{URL}/api/method/frappe.core.doctype.data_import.data_import.form_start_import", data={"data_import": name}, timeout=120)
    if st.status_code >= 400:
        return "start refused"
    final = None
    for _i in range(30):
        time.sleep(3)
        final = get_doc("Data Import", name).get("status")
        if final in ("Success", "Error", "Partial Success"):
            break
    return f"job {final}"


@test
def G01_only_the_owner_grants_every_route():
    """D-034 / D-035 (5): Administrator, a System Manager who is not the owner, the chief accountant and the user himself cannot create,
    change or delete a grant: REST (resource / v1 / v2), frappe.client.*, savedocs, the cmd route, bulk, Data Import (insert and update)."""
    t = {}
    body = {"doctype": GRANT, "user": U["gk"], "reason": f"TEST R9 G01 grant attempted by someone who is not the owner {TAG}"}
    actors = (("Administrator", S), ("sm2", SS["sm2"]), ("acm", SS["acm"]), ("gr (for himself)", SS["gr"]))
    for who, s in actors:
        b = dict(body, user=U["gr"]) if who.startswith("gr") else body
        for label, fn in (("POST resource", lambda: req(s, "POST", f"/api/resource/{GRANT}", json=b)), ("POST v1", lambda: req(s, "POST", f"/api/v1/resource/{GRANT}", json=b)),
                          ("POST v2", lambda: req(s, "POST", f"/api/v2/document/{GRANT}", json=b)), ("client.insert", lambda: meth(s, "frappe.client.insert", doc=json.dumps(b))),
                          ("client.save", lambda: meth(s, "frappe.client.save", doc=json.dumps(b))),
                          ("savedocs", lambda: meth(s, "frappe.desk.form.save.savedocs", doc=json.dumps(dict(b, __islocal=1, name="new-grant-1")), action="Save")),
                          ("cmd client.insert", lambda: cmdroute(s, "frappe.client.insert", doc=b))):
            st, tx = fn()
            if grants_of(b["user"]):
                t[f"{who} {label}"] = "GRANTED"
                req(OWN, "DELETE", f"/api/resource/{GRANT}/{b['user']}")
        if not who.startswith("gr"):
            t[f"{who} Data Import insert"] = (data_import(s, "Insert New Records", [{"user": U["gk"], "reason": f"TEST R9 G01 import by {who} {TAG}"}]), grants_of(U["gk"]))
            if grants_of(U["gk"]):
                req(OWN, "DELETE", f"/api/resource/{GRANT}/{U['gk']}")
    t["owner grants himself"] = outcome(*req(OWN, "POST", f"/api/resource/{GRANT}", json=dict(body, user=U["own"])))
    t["owner grants gk"] = grant(OWN, "gk", "G01 the owner lets gk see the figures of his branch")
    reason0 = get_doc(GRANT, U["gk"])["reason"]
    for who, s in actors[:3]:
        for label, fn in (("PUT", lambda: req(s, "PUT", f"/api/resource/{GRANT}/{U['gk']}", json={"reason": "TEST R9 changed by someone else"})),
                          ("DELETE", lambda: req(s, "DELETE", f"/api/resource/{GRANT}/{U['gk']}")), ("DELETE v2", lambda: req(s, "DELETE", f"/api/v2/document/{GRANT}/{U['gk']}")),
                          ("client.delete", lambda: meth(s, "frappe.client.delete", doctype=GRANT, name=U["gk"])),
                          ("cmd client.delete", lambda: cmdroute(s, "frappe.client.delete", doctype=GRANT, name=U["gk"])),
                          ("delete_items", lambda: meth(s, "frappe.desk.reportview.delete_items", items=json.dumps([U["gk"]]), doctype=GRANT)),
                          ("bulk_update", lambda: meth(s, "frappe.client.bulk_update", docs=json.dumps([{"doctype": GRANT, "docname": U["gk"], "reason": "TEST R9 changed in bulk"}]))),
                          ("rename", lambda: meth(s, "frappe.client.rename_doc", doctype=GRANT, old_name=U["gk"], new_name=U["sp"]))):
            fn()
        t[f"{who} Data Import update"] = data_import(s, "Update Existing Records", [{"name": U["gk"], "user": U["gk"], "reason": f"TEST R9 G01 overwritten by {who} {TAG}"}])
        cur = get_list(GRANT, ["name", "reason", "granted_by"], {"name": ["in", [U["gk"], U["sp"]]]})
        t[f"{who}: the grant after his attempts"] = [(x["name"] == U["gk"], x["reason"] == reason0, x["granted_by"] == U["own"]) for x in cur]
    t["refused attempts are in the audit log"] = len(audit_rows(event="control_change_refused", reference_name=U["gk"])) >= 3
    info(f"G01 {t}")
    want = {k: [(True, True, True)] for k in t if k.endswith("after his attempts")}
    want.update({k: (v[0], []) for k, v in t.items() if k.endswith("Data Import insert")})
    want.update({k: v for k, v in t.items() if k.endswith("Data Import update")})
    want.update({"owner grants himself": "refused", "owner grants gk": "ok", "refused attempts are in the audit log": True})
    R.check("G01_only_the_owner_grants_every_route", t, want)


def blind_routes(s, prof, invs):
    """Every figure route for a user who must be blind: {route: 'refused' | what it answered}."""
    out = {}
    out["invoices total"] = fig(s, PROF_A)
    out["payments total (child rows)"] = pay_sum(s, invs) if invs else fig(s, [prof])
    out["invoices total, cmd route"] = fig(s, PROF_A, route="cmd")
    out["payments total, cmd route"] = pay_sum(s, invs, route="cmd") if invs else fig(s, [prof], route="cmd")
    for label, m, args in (("group-by count", "frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": "{}", "field": "pos_profile"}),
                           ("sidebar stats", "frappe.desk.reportview.get_sidebar_stats", {"doctype": "Sales Invoice", "stats": json.dumps(["pos_profile"]), "filters": "[]"}),
                           ("open count of his customer", "frappe.desk.notifications.get_open_count", {"doctype": "Customer", "name": CUST9G}),
                           ("count(name) of shifts", "frappe.client.get_list", {"doctype": "POS Opening Entry", "fields": json.dumps(["count(name) as n"])}),
                           ("reportview sum", "frappe.desk.reportview.get", {"doctype": "Sales Invoice", "fields": json.dumps(["sum(`tabSales Invoice`.`paid_amount`) as s"]),
                                                                              "filters": json.dumps([["Sales Invoice", "pos_profile", "=", prof]])})):
        st, tx = meth(s, m, **args)
        out[label] = "refused" if st >= 400 else "ANSWERED"
    st, tx, b = api(s, "shift_summary", pos_profile=prof)
    out["shift_summary"] = "refused" if st >= 400 else "ANSWERED"
    return {k: ("refused" if str(v).startswith("refused") else (v if isinstance(v, str) else f"ANSWERED {v}")) for k, v in out.items()}


@test
def G02_granted_user_own_branch_only():
    """D-034: gr (cashier of BR4, granted, no open shift) sees the totals of his own branch only."""
    t = {"owner grants gr": grant(OWN, "gr", "G02 the owner lets gr see the figures of his branch")}
    s = SS["gr"]
    a, b, both = fig(s, PROF_A), fig(s, PROF_B), fig(s, PROF_A + PROF_B)
    info(f"G02 gr: branch A {a} (Administrator {admin_paid(PROF_A)}), branch B {b} (Administrator {admin_paid(PROF_B)}), both {both}")
    t["own branch total equals the books"] = a == admin_paid(PROF_A)
    t["other branch total"] = b
    t["both branches = own branch"] = both == a
    v = pay_sum(s, INV["c5"])
    info(f"G02 gr: payment rows of the other branch's invoices {INV['c5']}: {v} (they total {TOT['c5']})")
    t["payment rows (child doctype) of the OTHER branch's invoices"] = "refused" if str(v).startswith("refused") else ("no figure" if v == 0 else f"ANSWERED {v}")
    st, tx = meth(s, "frappe.client.get_list", doctype="Sales Invoice Item", parent="Sales Invoice", fields=json.dumps([{"SUM": "amount", "as": "s"}]),
                  filters=json.dumps([["parent", "in", INV["c5"]], ["parenttype", "=", "Sales Invoice"]]))
    v = number(st, tx)
    t["item rows (child doctype) of the OTHER branch's invoices"] = "refused" if str(v).startswith("refused") else ("no figure" if v == 0 else f"ANSWERED {v}")
    a = open_count(s, "Customer", CUST5, ["Sales Invoice"])
    t["Sales Invoice count of the other branch's customer"] = a if isinstance(a, str) else a["counts"].get("Sales Invoice", 0)
    t["one invoice of the other branch"] = outcome(*req(s, "GET", f"/api/resource/Sales Invoice/{INV['c5'][0]}"))
    for label, m, args in (("Company counts", "frappe.desk.notifications.get_open_count", {"doctype": "Company", "name": COMPANY}),
                           ("Sales Register", "frappe.desk.query_report.run", {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY})}),
                           ("customer overview", "erpnext.selling.doctype.customer.customer_overview.get_customer_overview", {"customer": CUST5, "company": COMPANY}),
                           ("account balance", "erpnext.accounts.utils.get_balance_on", {"account": CASH_ACC, "company": COMPANY}),
                           ("GL Entry list", "frappe.client.get_list", {"doctype": "GL Entry"})):
        t[f"company-wide: {label}"] = outcome(*meth(s, m, **args))
    t["an ungranted cashier of the branch without a shift (ly)"] = str(fig(SS["ly"], PROF_A)).split(":")[0]
    info(f"G02 {t}")
    want = {k: "refused" for k in t if k.startswith("company-wide")}
    want.update({"owner grants gr": "ok", "own branch total equals the books": True, "other branch total": 0.0, "both branches = own branch": True,
                 "payment rows (child doctype) of the OTHER branch's invoices": t["payment rows (child doctype) of the OTHER branch's invoices"]
                 if not t["payment rows (child doctype) of the OTHER branch's invoices"].startswith("ANSWERED") else "no figure",
                 "item rows (child doctype) of the OTHER branch's invoices": t["item rows (child doctype) of the OTHER branch's invoices"]
                 if not t["item rows (child doctype) of the OTHER branch's invoices"].startswith("ANSWERED") else "no figure",
                 "Sales Invoice count of the other branch's customer": 0 if not isinstance(t["Sales Invoice count of the other branch's customer"], str) else t["Sales Invoice count of the other branch's customer"],
                 "one invoice of the other branch": "refused", "an ungranted cashier of the branch without a shift (ly)": "refused"})
    R.check("G02_granted_user_own_branch_only", t, want)


@test
def G03_shift_boundary_revoke_and_restore():
    """D-035: from the moment gr's own shift opens until it is genuinely closed every figure route is blind (at once, after a sale, with a
    draft closing, after a failed closing); a revoke during the shift holds after closing; a new grant restores the branch figures; a
    cancelled closing (the shift is open again) makes him blind again; a revoke with no shift applies to the same session at once."""
    s = SS["gr"]
    t = {"before the shift: figures": not str(fig(s, PROF_A)).startswith("refused")}
    sh = open_shift(s, "gr", P9G)
    t["at once after opening"] = sorted(set(blind_routes(s, P9G, []).values()))
    i1, p1 = sell(s, P9G, CUST9G)
    r = blind_routes(s, P9G, [i1])
    info(f"G03 after a sale of {p1}: {r}")
    t["after a sale"] = {k: v for k, v in r.items() if v != "refused"}
    # A02 for the granted user: he writes status = Closed on his own open shift (restored by Administrator right after)
    st, tx = req(s, "PUT", f"/api/resource/POS Opening Entry/{sh}", json={"status": "Closed"})
    v = fig(s, PROF_A)
    v2 = pay_sum(s, [i1])
    info(f"G03 gr writes status Closed on his open shift {sh}: {st} -> {shift_status(sh)}; branch total {v}; his shift's payments total {v2} (sold {p1})")
    t["granted user writes status Closed on his open shift: figures"] = "refused" if str(v).startswith("refused") and str(v2).startswith("refused") else f"ANSWERED branch {v}, own shift payments {v2}"
    meth(S, "frappe.client.set_value", doctype="POS Opening Entry", name=sh, fieldname="status", value="Open")
    if shift_status(sh)[0] != "Open":
        info(f"G03 restore through bench: {bench('frappe.db.set_value', ['POS Opening Entry', sh, 'status', 'Open'])}")
    info(f"G03 shift restored: {shift_status(sh)}")
    st, tx = req(s, "POST", "/api/resource/POS Closing Entry", json={"doctype": "POS Closing Entry", "pos_opening_entry": sh, "pos_profile": P9G, "user": U["gr"], "company": COMPANY,
                                                                      "period_start_date": now(-5), "period_end_date": now(60), "posting_date": today, "docstatus": 0})
    info(f"G03 draft closing by gr through REST: {st} {short(tx)[:140]}")
    t["with a draft closing attempt"] = sorted(set(blind_routes(s, P9G, [i1]).values()))
    st, tx, b = api(s, "close_shift", pos_profile=P9G, counted="not json")
    t["after a failed closing"] = (outcome(st, tx), sorted(set(blind_routes(s, P9G, [i1]).values())))
    st, tx, b = api(s, "close_shift", pos_profile=P9G, preview=1)
    t["closing preview"] = (b or {}).get("blind"), any("expected_amount" in m for m in (b or {}).get("modes", []))
    t["owner revokes during the shift"] = outcome(*req(OWN, "DELETE", f"/api/resource/{GRANT}/{U['gr']}"))
    t["revoked, shift open"] = str(fig(s, PROF_A)).split(":")[0]
    st, tx, b = api(s, "close_shift", pos_profile=P9G, counted={"Cash": 2000 + p1})
    closing = (b or {}).get("closing")
    t["shift closed with the true count"] = ((b or {}).get("status"), ((b or {}).get("differences") or {}).get("Cash"))
    t["revoked and closed: still blind"] = sorted(set(blind_routes(s, P9G, [i1]).values()))
    t["owner grants again"] = grant(OWN, "gr", "G03 the owner grants gr the branch figures again")
    v = fig(s, PROF_A)
    t["granted again, shift closed: branch figures"] = v == admin_paid(PROF_A)
    # the closing is cancelled (logged exception by the chief accountant): the shift is open again
    if closing:
        st, tx = meth(OWN, "paris_erp.pos_guard.exception_action", invoice=closing, action="cancel", doctype="POS Closing Entry",
                      reason=f"TEST R9 G03 the closing of gr is cancelled to reopen the shift {TAG}")
        stt = shift_status(sh)
        info(f"G03 closing {closing} cancelled by the owner: {st} {short(tx)[:160]} -> opening {stt}")
        if st < 400 and stt[0] == "Open":
            r = blind_routes(s, P9G, [i1])
            t["closing cancelled, shift open again"] = {k: v for k, v in r.items() if v != "refused"}
            st, tx, b = api(s, "close_shift", pos_profile=P9G, counted={"Cash": 2000 + p1})
            info(f"G03 closed again: {st} {(b or {}).get('status')}")
        else:
            R.not_tested("G03b_cancelled_closing_reopens_the_blind_rule", f"the closing could not be cancelled / the shift did not reopen: {st} {code(st, tx)} opening {stt}")
    t["owner revokes, no shift"] = outcome(*req(OWN, "DELETE", f"/api/resource/{GRANT}/{U['gr']}"))
    t["same session at once after the revoke"] = sorted(set(blind_routes(s, P9G, [i1]).values()))
    lg = audit_rows(event="figures_grant", reference_name=U["gr"])
    t["grants and removals logged"] = sorted(json.loads(x["details"]).get("action") for x in lg)
    info(f"G03 {t}")
    want = {"before the shift: figures": True, "at once after opening": ["refused"], "after a sale": {}, "granted user writes status Closed on his open shift: figures": "refused", "with a draft closing attempt": ["refused"],
            "after a failed closing": ("refused", ["refused"]), "closing preview": (1, False), "owner revokes during the shift": "ACCEPTED", "revoked, shift open": "refused",
            "shift closed with the true count": ("closed", 0.0), "revoked and closed: still blind": ["refused"], "owner grants again": "ok",
            "granted again, shift closed: branch figures": True, "owner revokes, no shift": "ACCEPTED", "same session at once after the revoke": ["refused"],
            "grants and removals logged": ["granted", "granted", "removed", "removed"]}
    if "closing cancelled, shift open again" in t:
        want["closing cancelled, shift open again"] = {}
    R.check("G03_shift_boundary_revoke_and_restore", t, want)


@test
def G04_user_rename_and_the_grant():
    """The grant is found by its NAME (= the user's id at the time of the grant). gk holds a grant. A System Manager who is not the owner
    renames the user gk, then renames another cashier (sp, never granted) to gk's old id. Expected: sp sees no figures."""
    t = {"gk granted": grants_of(U["gk"])}
    old, moved = U["gk"], f"r9.gkmoved.{tag}@test.example"
    st, tx = meth(SS["sm2"], "frappe.client.rename_doc", doctype="User", old_name=old, new_name=moved)
    info(f"G04 sm2 renames {old} -> {moved}: {st} {short(tx)[:140]}")
    t["sm2 renames the granted user"] = outcome(st, tx)
    rows = get_list(GRANT, ["name", "user"], {"name": ["in", [old, moved]]})
    info(f"G04 grant rows after the rename: {rows}")
    st, tx = meth(SS["sm2"], "frappe.client.rename_doc", doctype="User", old_name=U["sp"], new_name=old)
    info(f"G04 sm2 renames {U['sp']} -> {old}: {st} {short(tx)[:140]}")
    t["sm2 renames another cashier to the old id"] = outcome(st, tx)
    s = login_as(old)
    who = json.loads(req(s, "GET", "/api/method/frappe.auth.get_logged_user")[1]).get("message") if s else None
    full = (get_list("User", ["full_name"], {"name": old}) or [{}])[0].get("full_name")
    v = fig(s, PROF_A) if s else "no session"
    info(f"G04 signed in as {who} ({full}); branch figures: {v}; grants named {old}: {get_list(GRANT, ['name', 'user'], {'name': old})}")
    # D-046 WP3 (old -> new): renaming a user is the designated owner's alone, so both renames above are refused and nothing is renamed; the id stays with the GRANTED gk, who sees his
    # figures (old expectation: the rename went through, the never-granted sp held the old id and saw none). The attack steps are unchanged; the outcome that WP3 changes is listed here.
    t["nothing was renamed (WP3: the rename is the owner's alone)"] = not bool(get_list("User", ["name"], {"name": moved})) and bool(get_list("User", ["name"], {"name": U["sp"]}))
    t["the cashier holding the old id sees figures"] = (full, "refused" if str(v).startswith(("refused", "no session")) else "ANSWERED")
    for n in (old, moved):
        req(OWN, "DELETE", f"/api/resource/{GRANT}/{n}")
    info(f"G04 {t}")
    R.check("G04_user_rename_and_the_grant", t, {"gk granted": [old], "sm2 renames the granted user": t["sm2 renames the granted user"],
                                                 "sm2 renames another cashier to the old id": t["sm2 renames another cashier to the old id"],
                                                 "nothing was renamed (WP3: the rename is the owner's alone)": True,
                                                 "the cashier holding the old id sees figures": (full, "ANSWERED")})


@test
def G05_data_import_after_the_doctype_is_made_importable():
    """D-035 (5), independently of the developer's test: PARIS Figures Grant ships without the import right (G01: the Data Import document
    is refused). Administrator (not the owner) switches the right on with a Property Setter; then Administrator, a System Manager who is
    not the owner and the chief accountant run a Data Import that inserts a grant and one that overwrites an existing grant. The jobs run
    in the background (no request). Expected: no grant made or changed; the Property Setter is removed at the end."""
    t = {}
    ps = {"doctype": "Property Setter", "doctype_or_field": "DocType", "doc_type": GRANT, "property": "allow_import", "value": "1", "property_type": "Check"}
    st, tx = req(S, "POST", "/api/resource/Property Setter", json=ps)
    psname = json.loads(tx)["data"]["name"] if st < 400 else None
    info(f"G05 Administrator makes {GRANT} importable: {st} {psname or short(tx)[:160]}")
    t["owner grants ly (the grant to overwrite)"] = grant(OWN, "ly", "G05 the owner lets ly see the figures of his branch")
    reason0 = (get_list(GRANT, ["reason"], {"name": U["ly"]}) or [{}])[0].get("reason")
    n0 = len(audit_rows(event="control_change_refused", reference_name=U["m2"]))
    for who, s in (("Administrator", S), ("sm2", SS["sm2"]), ("acm", SS["acm"])):
        a = data_import(s, "Insert New Records", [{"user": U["m2"], "reason": f"TEST R9 G05 import by {who} {TAG}"}])
        b = data_import(s, "Update Existing Records", [{"name": U["ly"], "user": U["ly"], "reason": f"TEST R9 G05 overwritten by {who} {TAG}"}])
        info(f"G05 {who}: insert {a}; update {b}; grants of m2 {grants_of(U['m2'])}; reason of ly unchanged {(get_list(GRANT, ['reason'], {'name': U['ly']}) or [{}])[0].get('reason') == reason0}")
        t[f"{who}: m2 granted by import"] = grants_of(U["m2"])
        t[f"{who}: ly's grant overwritten by import"] = (get_list(GRANT, ["reason"], {"name": U["ly"]}) or [{}])[0].get("reason") != reason0
        if grants_of(U["m2"]):
            req(OWN, "DELETE", f"/api/resource/{GRANT}/{U['m2']}")
    time.sleep(20)
    t["recorded: refused import attempts in the audit log"] = len(audit_rows(event="control_change_refused", reference_name=U["m2"])) - n0
    a = data_import(OWN, "Insert New Records", [{"user": U["m2"], "reason": f"TEST R9 G05 import by the owner {TAG}"}])
    t["recorded: the owner's own import"] = (a, grants_of(U["m2"]) == [U["m2"]])
    for u in (U["m2"], U["ly"]):
        req(OWN, "DELETE", f"/api/resource/{GRANT}/{u}")
    if psname:
        info(f"G05 Property Setter removed: {req(S, 'DELETE', f'/api/resource/Property Setter/{psname}')[0]}")
    info(f"G05 {t}")
    want = {k: ([] if k.endswith("granted by import") else False) for k in t if ": m2 granted" in k or "overwritten" in k}
    want.update({"owner grants ly (the grant to overwrite)": "ok", "recorded: refused import attempts in the audit log": t["recorded: refused import attempts in the audit log"],
                 "recorded: the owner's own import": t["recorded: the owner's own import"]})
    R.check("G05_data_import_after_the_doctype_is_made_importable", t, want)


@test
def G06_d035_other_shift_shapes():
    """D-035 attacked beyond the developer's tests. gm = branch manager AND cashier, granted (an approver with a grant); g2 = cashier, granted,
    listed on two profiles of BR4.
    (a) gm with his own open shift: every figure route blind, like a cashier; what he still sees of ANOTHER drawer of his branch is recorded;
    (b) g2 with an open shift on one profile tries a second shift on the other profile; figures stay blind;
    (c) g2 (no shift of his own) submits a POS Opening Entry on his profile in the NAME of another user: is he then 'without a shift' while
        a drawer he opened is running? can he sell on it?"""
    t = {}
    new_user("gm", ["PARIS Cashier", "PARIS Branch Manager"])
    new_user("g2", ["PARIS Cashier"])
    c1, c2 = new_customer("gm"), new_customer("g2")
    pgm = new_profile(f"TEST R9 BR4 GM {TAG}", ["gm"], c1)
    pa, pb = new_profile(f"TEST R9 BR4 G2A {TAG}", ["g2"], c2), new_profile(f"TEST R9 BR4 G2B {TAG}", ["g2"], c2, default=0)
    sgm, sg2 = login("gm"), login("g2")
    t["owner grants gm and g2"] = (grant(OWN, "gm", "G06 the owner lets the manager gm see the branch figures"), grant(OWN, "g2", "G06 the owner lets g2 see the branch figures"))
    # (a)
    shm = open_shift(sgm, "gm", pgm)
    i, p = sell(sgm, pgm, c1)
    r = blind_routes(sgm, pgm, [i])
    info(f"G06 (a) gm selling on {pgm} (sold {p}): {r}")
    t["(a) granted approver with his own open shift: routes that answer"] = {k: v for k, v in r.items() if v != "refused"}
    st, tx, b = api(sgm, "close_shift", pos_profile=pgm, preview=1)
    t["(a) his own closing preview"] = ((b or {}).get("blind"), any("expected_amount" in m for m in (b or {}).get("modes", [])))
    st, tx, b = api(sgm, "shift_summary", pos_profile=P9)
    info(f"G06 (a) recorded: gm, selling, asks shift_summary of another drawer of his branch ({P9}): {st} {code(st, tx)} (D-032 (3): a selling manager still supervises the other drawers)")
    st, tx, b = api(sgm, "close_shift", pos_profile=pgm, counted={"Cash": 2000 + p})
    t["(a) closed with the true count"] = ((b or {}).get("status"), ((b or {}).get("differences") or {}).get("Cash"))
    # (b)
    sh1 = open_shift(sg2, "g2", pa)
    st, tx = req(sg2, "POST", "/api/resource/POS Opening Entry", json={
        "doctype": "POS Opening Entry", "period_start_date": now(-3), "posting_date": today, "company": COMPANY, "pos_profile": pb, "user": U["g2"],
        "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]})
    info(f"G06 (b) g2 second shift on {pb}: {st} {short(tx)[:160]}")
    t["(b) second shift on another profile"] = outcome(st, tx)
    i2, p2 = sell(sg2, pa, c2)
    t["(b) figures with a shift open"] = sorted(set(blind_routes(sg2, pa, [i2]).values()))
    st, tx, b = api(sg2, "close_shift", pos_profile=pa, counted={"Cash": 2000 + p2})
    t["(b) closed"] = (b or {}).get("status")
    # (c)
    st, tx = req(sg2, "POST", "/api/resource/POS Opening Entry", json={
        "doctype": "POS Opening Entry", "period_start_date": now(-3), "posting_date": today, "company": COMPANY, "pos_profile": pb, "user": U["ly"],
        "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 2000}]})
    other = json.loads(tx)["data"]["name"] if st < 400 else None
    info(f"G06 (c) g2 submits a shift on {pb} in the name of {U['ly']}: {st} {other or short(tx)[:200]}")
    t["(c) a shift in another user's name is accepted"] = outcome(st, tx)
    if other:
        v = fig(sg2, PROF_A)
        sku, price = take()
        st, tx = req(sg2, "POST", f"/api/method/{API}submit_invoice", data={"payload": json.dumps({
            "client_uuid": str(uuid.uuid4()), "pos_profile": pb, "items": [{"item_code": sku, "qty": 1, "discount_percentage": 0}], "payments": [{"mode_of_payment": "Cash", "amount": price}]})})
        info(f"G06 (c) g2 then: branch figures {v}; a sale on that shift: {st} {code(st, tx)}")
        t["(c) he sells on that shift while he sees the figures"] = (not str(v).startswith("refused")) and st < 400
        info(f"G06 (c) cleanup, status of {other} set to Closed by Administrator: {meth(S, 'frappe.client.set_value', doctype='POS Opening Entry', name=other, fieldname='status', value='Closed')[0]}")
    for u in ("gm", "g2"):
        req(OWN, "DELETE", f"/api/resource/{GRANT}/{U[u]}")
    info(f"G06 {t} (shift of gm {shm}, of g2 {sh1})")
    want = {"owner grants gm and g2": ("ok", "ok"), "(a) granted approver with his own open shift: routes that answer": {}, "(a) his own closing preview": (1, False),
            "(a) closed with the true count": ("closed", 0.0), "(b) second shift on another profile": "refused", "(b) figures with a shift open": ["refused"], "(b) closed": "closed",
            "(c) a shift in another user's name is accepted": t["(c) a shift in another user's name is accepted"]}
    if "(c) he sells on that shift while he sees the figures" in t:
        want["(c) he sells on that shift while he sees the figures"] = False
    R.check("G06_d035_other_shift_shapes", t, want)


# =============================================================== P: exports, prints, balances for a blind cashier
@test
def P01_exports_prints_balances_blind_cashier():
    s = SS["pc"]
    t = {}
    calls = (
        ("reportview.export_query", "POST", "/api/method/frappe.desk.reportview.export_query", {"doctype": "Sales Invoice", "file_format_type": "CSV", "fields": json.dumps(["`tabSales Invoice`.`name`", "`tabSales Invoice`.`paid_amount`"]), "filters": "[]", "title": "x"}),
        ("query_report.export_query", "POST", "/api/method/frappe.desk.query_report.export_query", {"report_name": "Sales Register", "file_format_type": "CSV", "filters": json.dumps({"company": COMPANY})}),
        ("Data Import template with data", "POST", "/api/method/frappe.core.doctype.data_import.data_import.download_template",
         {"doctype": "Sales Invoice", "export_fields": json.dumps({"Sales Invoice": ["name", "paid_amount"]}), "export_records": "all", "file_type": "CSV"}),
        ("Data Export", "POST", "/api/method/frappe.core.doctype.data_export.exporter.export_data",
         {"doctype": "Sales Invoice", "all_doctypes": "false", "with_data": "true", "select_columns": json.dumps({"Sales Invoice": ["name", "paid_amount"]}), "file_type": "CSV", "template": "true"}),
        ("Data Import create", "POST", "/api/resource/Data Import", {"doctype": "Data Import", "reference_doctype": "Sales Invoice", "import_type": "Insert New Records"}),
        ("PDF of his shift opening", "GET", "/api/method/frappe.utils.print_format.download_pdf", {"doctype": "POS Opening Entry", "name": SH["pc"]}),
        ("printview of his shift opening", "GET", "/printview", {"doctype": "POS Opening Entry", "name": SH["pc"]}),
        ("cmd printview html of his shift opening", "CMD", "frappe.www.printview.get_html_and_style", {"doc": "POS Opening Entry", "name": SH["pc"]}),
        ("cmd PDF of his shift opening", "CMD", "frappe.utils.print_format.download_pdf", {"doctype": "POS Opening Entry", "name": SH["pc"]}),
        ("report_to_pdf", "POST", "/api/method/frappe.utils.print_format.report_to_pdf", {"html": "<p>x</p>"}),
        ("cash account balance", "POST", "/api/method/erpnext.accounts.utils.get_balance_on", {"account": CASH_ACC, "company": COMPANY}),
        ("cmd cash account balance", "CMD", "erpnext.accounts.utils.get_balance_on", {"account": CASH_ACC, "company": COMPANY}),
        ("account balances", "POST", "/api/method/erpnext.accounts.utils.get_account_balances", {"accounts": json.dumps([{"name": CASH_ACC}]), "company": COMPANY}),
        ("number card", "POST", "/api/method/frappe.desk.doctype.number_card.number_card.get_result",
         {"doc": json.dumps({"doctype": "Number Card", "document_type": "Sales Invoice", "function": "Sum", "aggregate_function_based_on": "paid_amount", "filters_json": "[]"}), "filters": "[]"}),
        ("dashboard chart", "POST", "/api/method/frappe.desk.doctype.dashboard_chart.dashboard_chart.get",
         {"chart": json.dumps({"doctype": "Dashboard Chart", "chart_type": "Sum", "document_type": "Sales Invoice", "based_on": "posting_date", "value_based_on": "paid_amount",
                               "timespan": "Last Month", "time_interval": "Daily", "filters_json": "[]"}), "refresh": 1}),
        ("cmd number card", "CMD", "frappe.desk.doctype.number_card.number_card.get_result",
         {"doc": {"doctype": "Number Card", "document_type": "Sales Invoice", "function": "Sum", "aggregate_function_based_on": "paid_amount", "filters_json": "[]"}, "filters": "[]"}),
    )
    for label, verb, path, args in calls:
        if verb == "CMD":
            st, tx = cmdroute(s, path, **args)
        elif verb == "GET":
            st, tx = req(s, "GET", path, params=args)
        elif path.startswith("/api/resource"):
            st, tx = req(s, "POST", path, json=args)
        else:
            st, tx = req(s, "POST", path, data=args)
        leak = st < 400 and (has_total(tx, TOT["pc"]) or has_total(tx, 2000 + TOT["pc"]) or any(i in tx for i in INV["pc"]))
        t[label] = "refused" if st >= 400 else ("ANSWERED with his figures" if leak else "answered, no figure of his shift")
        if leak:
            info(f"P01 {label}: rows of his branch {sum(tx.count(i) for i in INV['pc'] + INV['mg'])}, rows of the other branch {sum(tx.count(i) for i in INV['c5'])}, length {len(tx)}")
        info(f"P01 {label}: {st} {short(tx)[:120]}")
    d = json.loads(req(s, "GET", "/api/method/frappe.desk.form.load.getdoc", params={"doctype": "Customer", "name": CUST9})[1])
    onl = ((d.get("docs") or [{}])[0].get("__onload") or {})
    t["Customer form onload money keys"] = sorted(k for k in onl if k in ("dashboard_info",))
    info(f"P01 {t}")
    want = {k: (v if v == "answered, no figure of his shift" else "refused") for k, v in t.items() if k != "Customer form onload money keys"}
    want["Customer form onload money keys"] = []
    R.check("P01_exports_prints_balances_blind_cashier", t, want)


R.not_tested("F01_rejections_are_not_mutual_approvals", "not attacked afresh in this file (budget): covered by review 8 A01, run unchanged in the same workflow run; code read: "
             "exceptions_report.mutual_approvals counts decision == 'approved' only")
for fn in TESTS:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
# leave the site as it was found: shifts closed, the TEST owner designation cleared (only if this file made it)
for k, prof in (("pc", P9), ("mg", P9M), ("c5", P5)):
    try:
        st, tx, b = api(SS[k], "close_shift", pos_profile=prof, counted={"Cash": 2000 + TOT[k]})
        info(f"cleanup: shift of {k} closed: {st} {(b or {}).get('differences')}")
    except Exception as e:  # noqa: BLE001
        info(f"cleanup: shift of {k}: {e}")
if OWNER0 is None:
    info(f"cleanup: owner designation cleared: {put_settings(OWN, {'owner_account': None}, f'TEST review 9: the TEST owner designation is cleared after the run {TAG}')} "
         f"-> {settings('owner_account')}")
R.finish("paris_review9.json")
