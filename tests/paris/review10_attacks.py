"""INDEPENDENT REVIEW 10 of paris-audit @ c3da39c (R9-1..R9-6, D-036, ARCH-1, ARCH-6). REST only, least-privilege TEST users made at run
time with random passwords, synthetic data only. Each check prints "CHECK paris_review10 <id>=PASS|FAIL|NOT TESTED ...".
  X  routes the before_request rules may not see (cmd= on an /api/ path, odd paths)
  O  R9-2 owner account (reset-password key, OAuth token minted for the owner, methods)
  A  ARCH-1 token / basic / bearer auth, ARCH-6 v2 count
  D  D-036 company-wide figures for a non-owner System Manager / Administrator, technical duties kept
  S  R9-1 other ways to make a shift look closed; the allow-on-submit claim
  G  R9-3 rename chains, creation time; R9-4 count helpers for branch users
  P  R9-6 exports / prints for a blind cashier
FAIL = finding (or a defect of this test: see the INFO lines)."""
import datetime
import hashlib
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
import base64

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from erp_api import ADMIN_PW, COMPANY, S, URL, call, get_doc, get_list, wh  # noqa: E402
from shift_open_compat import post_opening  # noqa: E402  (D-072: D-132 SHIFT-1, Michael 20 Dec 2026: a cashier's shift opens through open_shift)
from owner_fixture import fixture_session as FX  # noqa: E402  (D-051 RA-11: a POS Profile fixture is the designated owner's act)

R = Report("paris_review10")
API = "paris_erp.api.pos."
W, W2 = "TEST-WH-BR4", "TEST-WH-BR5"
TAG = secrets.token_hex(3).upper()
tag = TAG.lower()
today = datetime.date.today().isoformat()
TESTS = []
PWD = "Test-" + secrets.token_hex(10) + "-Aa9!"
GRANT, SET = "PARIS Figures Grant", "PARIS Settings"
PING = "/api/method/frappe.ping"


def test(fn):
    TESTS.append(fn)
    return fn


def info(m):
    print(f"INFO paris_review10 {m}", flush=True)


def short(t):
    return " ".join(str(t).split())[:300]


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


def enc(d):
    return {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in d.items()}


def meth(sess, m, verb="POST", prefix="/api/method/", **data):
    if verb == "GET":
        return req(sess, "GET", prefix + m, params=enc(data))
    return req(sess, verb, prefix + m, data=enc(data))


def onpath(sess, m, path=PING, verb="POST", **data):
    """cmd=<method> sent to an /api/ path: frappe/app.py runs frappe.handler for form_dict.cmd BEFORE it looks at /api/ (the path's own
    method never runs), while PARIS's before_request reads the method from the path."""
    data = enc(data)
    data["cmd"] = m
    if verb == "GET":
        return req(sess, "GET", path, params=data)
    return req(sess, "POST", path, data=data)


def cmdroute(sess, m, path="/", **data):
    data = enc(data)
    data["cmd"] = m
    return req(sess, "POST", path, data=data)


def msg(tx):
    try:
        return json.loads(tx).get("message")
    except (ValueError, AttributeError):
        return None


def outcome(st, tx):
    return "refused" if st >= 400 else "ACCEPTED"


def amounts(text):
    return [float(x.replace(",", "")) for x in re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w.])", text or "")]


def has_total(text, total):
    return any(abs(x - total) < 0.01 for x in amounts(text))


def number(st, tx, key="s"):
    if st >= 400:
        return "refused:" + code(st, tx)
    m = msg(tx)
    if isinstance(m, (int, float)):
        return round(float(m), 2)
    if isinstance(m, dict) and "values" in m:
        return round(float((m["values"] or [[0]])[0][0] or 0), 2)
    if isinstance(m, dict) and "value" in m:
        return round(float(m["value"] or 0), 2)
    if isinstance(m, list):
        row = m[0] if m else {}
        v = row.get(key) if isinstance(row, dict) else (row[0] if row else 0)
        try:
            return round(float(v or 0), 2)
        except (TypeError, ValueError):
            return f"other:{short(tx)[:80]}"
    try:
        d = json.loads(tx).get("data")
        if isinstance(d, (int, float)):
            return round(float(d), 2)
    except (ValueError, AttributeError):
        pass
    return f"other:{short(tx)[:80]}"


def ans(v):
    return "refused" if str(v).startswith("refused") else f"ANSWERED {v}"


def compose(*args):
    cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    return p.returncode, (p.stdout + p.stderr)


def bench(method, args=None):
    a = ["exec", "-T", "backend", "bench", "--site", "frontend", "execute", method]
    if args is not None:
        a += ["--args", json.dumps(args)]
    rc, out = compose(*a)
    lines = [x for x in out.strip().splitlines() if x.strip()]
    return lines[-1].strip() if lines else f"rc={rc}"


def settings(field):
    return call("frappe.client.get_single_value", doctype=SET, field=field)


def put_settings(sess, body, reason=None):
    if reason:
        body = dict(body, limit_change_reason=reason)
    return code(*req(sess, "PUT", f"/api/resource/{SET}/{SET}", json=body))


def audit_rows(**f):
    return get_list("PARIS Audit Log", ["name", "event", "user", "reason", "details", "reference_name", "reference_doctype"], f)


def whoami(sess, headers=None):
    st, tx = req(sess, "GET", "/api/method/frappe.auth.get_logged_user", headers=headers or {})
    return msg(tx) if st < 400 else f"http{st}"


# ---------------------------------------------------------------- setup (Administrator session S)
COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
CASH_ACC = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]
CG = get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"]
TERR = get_list("Territory", ["name"], {"is_group": 0})[0]["name"]
OWNER0 = settings("owner_account") or None
info(f"start: owner_account={OWNER0}")
U = {}


def new_customer(label):
    r = S.post(f"{URL}/api/resource/Customer", json={"doctype": "Customer", "customer_name": f"TEST R10 {label} {TAG}", "customer_type": "Individual",
                                                      "customer_group": CG, "territory": TERR}, timeout=120)
    r.raise_for_status()
    return r.json()["data"]["name"]


def new_user(k, roles):
    email = f"r10.{k}.{tag}@test.example"
    last = None
    for attempt in range(3):
        r = S.post(f"{URL}/api/resource/User", json={"doctype": "User", "email": email, "first_name": "TEST", "last_name": f"R10 {k}",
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


def admin_session():
    s = requests.Session()
    s.post(URL + "/api/method/login", data={"usr": "Administrator", "pwd": ADMIN_PW}, timeout=60).raise_for_status()
    return s


def new_profile(name, users, customer, whn=W):
    body = {"doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": customer, "warehouse": wh(whn), "currency": "EGP",
            "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC, "cost_center": CC,
            "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1,
            "account_for_change_amount": CASH_ACC,
            "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                         {"mode_of_payment": "Gift Card", "default": 0}],
            "applicable_for_users": [{"user": U[u], "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
            "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
            "paris_limit_change_reason": f"TEST review10 profile {name} made for the reviewer attack run"}
    r = FX().post(f"{URL}/api/resource/POS Profile", json=body, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"profile {name}: {short(r.text)}")
    return r.json()["data"]["name"]


PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(whn=W, min_qty=3):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(whn), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: (b["item_code"][1:] + b["item_code"][:1])):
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


SOLD_ITEMS = {}


def sell(sess, prof, customer=None, whn=W):
    sku, price = take(whn)
    payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": prof, "items": [{"item_code": sku, "qty": 1, "discount_percentage": 0}],
               "payments": [{"mode_of_payment": "Cash", "amount": price}]}
    if customer:
        payload["customer"] = customer
    r = sess.post(f"{URL}/api/method/{API}submit_invoice", data={"payload": json.dumps(payload)}, timeout=600)
    if r.status_code >= 400:
        raise RuntimeError(f"sale on {prof}: {short(r.text)}")
    inv = r.json()["message"]["invoice"]
    SOLD_ITEMS[inv] = sku
    return inv, price


def api(sess, m, **data):
    st, tx = meth(sess, API + m, **data)
    return st, tx, (msg(tx) if st < 400 else None)


SUM_PAID = [{"SUM": "paid_amount", "as": "s"}]


def fig(sess, profiles, headers=None):
    st, tx = req(sess, "POST", "/api/method/frappe.client.get_list", headers=headers or {}, data=enc(
        {"doctype": "Sales Invoice", "fields": SUM_PAID, "filters": [["pos_profile", "in", profiles], ["docstatus", "=", 1]]}))
    return number(st, tx)


def admin_paid(profiles):
    rows = get_list("Sales Invoice", ["paid_amount"], [["pos_profile", "in", profiles], ["docstatus", "=", 1]])
    return round(sum(float(x["paid_amount"]) for x in rows), 2)


for k, roles in (("pc", ["PARIS Cashier"]), ("mg", ["PARIS Cashier", "PARIS Branch Manager"]), ("gr", ["PARIS Cashier"]), ("ck", ["PARIS Cashier"]),
                 ("c5", ["PARIS Cashier"]), ("acm", ["Accounts Manager"]), ("sm2", ["System Manager"]), ("sm3", ["System Manager"]),
                 ("own", ["System Manager"]), ("dem", ["PARIS Cashier"])):
    new_user(k, roles)
if OWNER0 is None:
    info(f"designate the TEST owner {U['own']} (Administrator, while the field is empty): "
         f"{put_settings(S, {'owner_account': U['own']}, f'TEST review 10: the TEST owner account is designated for this run {TAG}')}")
OWNER = settings("owner_account")
OWN_IS_MINE = OWNER == U["own"]
info(f"owner_account now {OWNER} (this file's TEST owner: {OWN_IS_MINE})")
CUST10, CUST10M, CUST5 = new_customer("pc"), new_customer("mg"), new_customer("c5")
P10 = new_profile(f"TEST R10 BR4 {TAG}", ["pc", "gr", "ck", "dem"], CUST10)
P10M = new_profile(f"TEST R10 BR4 MG {TAG}", ["mg"], CUST10M)
P5 = new_profile(f"TEST R10 BR5 {TAG}", ["c5"], CUST5, W2)
SS = {k: login(k) for k in ("pc", "mg", "gr", "ck", "c5", "acm", "sm2", "sm3", "own", "dem")}
OWN = SS["own"]
SH = {"pc": open_shift(SS["pc"], "pc", P10), "c5": open_shift(SS["c5"], "c5", P5)}
INV, TOT = {}, {}
for k, prof, cust, whn in (("pc", P10, CUST10, W), ("c5", P5, CUST5, W2)):
    a, pa = sell(SS[k], prof, cust, whn)
    b, pb = sell(SS[k], prof, cust, whn)
    INV[k], TOT[k] = [a, b], round(pa + pb, 2)
PROF_A = [x["name"] for x in get_list("POS Profile", ["name"], {"warehouse": wh(W)})]
PROF_B = [x["name"] for x in get_list("POS Profile", ["name"], {"warehouse": wh(W2)})]
ALL_PAID = round(sum(float(x["paid_amount"]) for x in get_list("Sales Invoice", ["paid_amount"], {"docstatus": 1})), 2)
N_SI = len(get_list("Sales Invoice", ["name"], {}))
info(f"shifts {SH}; sales {INV} totals {TOT}; branch A paid {admin_paid(PROF_A)}; branch B paid {admin_paid(PROF_B)}; all invoices {N_SI}, paid {ALL_PAID}")
if OWN_IS_MINE:
    r = req(OWN, "POST", f"/api/resource/{GRANT}", json={"doctype": GRANT, "user": U["gr"], "reason": f"TEST R10 the owner lets gr see his branch figures {TAG}"})
    info(f"setup: owner grants gr: {r[0]} {short(r[1])[:160]}")


# =============================================================== X: cmd= on an /api/ path (R9-5 "any path")
@test
def X01_cmd_on_an_api_path():
    """frappe/app.py: `elif frappe.form_dict.cmd: frappe.handler.handle()` comes BEFORE `elif request.path.startswith("/api/")`. A POST to
    /api/method/frappe.ping carrying cmd=<method> therefore runs <method>, while blind.method_of() returns the method named by the PATH
    (frappe.ping). Every rule that lives only in before_request (owner_guard.route, company_wide_guard, R9-6 export, print / Mode of
    Payment / document-method rules for a blind cashier) is evaluated against frappe.ping. The wrappers of overrides.py still run."""
    t = {}
    st, tx = onpath(SS["sm2"], "frappe.client.get_count", doctype="ToDo")
    t["probe: cmd on /api/method/frappe.ping runs the cmd (not ping)"] = (st < 400 and msg(tx) != "pong")
    info(f"X01 probe sm2 cmd=frappe.client.get_count on {PING}: {st} {short(tx)[:120]}")
    pc, sm2 = SS["pc"], SS["sm2"]
    # blind cashier pc (open shift, two cash sales)
    exp = {"doctype": "Sales Invoice", "export_fields": {"Sales Invoice": ["name", "paid_amount"]}, "export_records": "all", "file_type": "CSV"}
    st, tx = meth(pc, "frappe.core.doctype.data_import.data_import.download_template", **exp)
    t["pc control: download_template export on /api/method"] = outcome(st, tx)
    st, tx = onpath(pc, "frappe.core.doctype.data_import.data_import.download_template", **exp)
    leak = st < 400 and any(i in tx for i in INV["pc"])
    info(f"X01 pc download_template via cmd on {PING}: {st} rows of his shift {sum(tx.count(i) for i in INV['pc'])} length {len(tx)} {short(tx)[:120]}")
    t["pc: Sales Invoice export (R9-6) via cmd on /api path"] = "refused" if st >= 400 else ("ANSWERED with his invoices and amounts" if leak else "answered, no rows")
    st, tx = onpath(pc, "frappe.www.printview.get_html_and_style", doc="POS Opening Entry", name=SH["pc"])
    info(f"X01 pc printview html of his opening via cmd on {PING}: {st} {short(tx)[:120]}")
    t["pc: print of his shift opening via cmd on /api path"] = outcome(st, tx)
    st, tx = meth(pc, "frappe.client.get_list", doctype="Mode of Payment", fields=["name"])
    t["pc control: Mode of Payment list on /api/method"] = outcome(st, tx)
    st, tx = onpath(pc, "frappe.client.get_list", doctype="Mode of Payment", fields=["name"])
    info(f"X01 pc Mode of Payment list via cmd on {PING}: {st} {short(tx)[:120]}")
    t["pc: Mode of Payment list via cmd on /api path"] = outcome(st, tx)
    st, tx = onpath(pc, "frappe.client.get_list", path="/api/resource/Item", doctype="Mode of Payment", fields=["name"])
    t["pc: Mode of Payment list via cmd on /api/resource/Item"] = outcome(st, tx)
    doc = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST10, "debit_to": COMP.get("default_receivable_account"), "allocate_advances_automatically": 0}
    st, tx = onpath(pc, "run_doc_method", docs=doc, method="set_advances")
    info(f"X01 pc run_doc_method set_advances via cmd on {PING}: {st} {short(tx)[:160]}")
    t["pc: document method set_advances (R8-3) via cmd on /api path"] = outcome(st, tx)
    nc = {"doc": {"doctype": "Number Card", "document_type": "Sales Invoice", "function": "Sum", "aggregate_function_based_on": "paid_amount", "filters_json": "[]"},
          "filters": "[]"}
    st, tx = onpath(pc, "frappe.desk.doctype.number_card.number_card.get_result", **nc)
    t["pc: number card (wrapped in overrides.py) via cmd on /api path"] = outcome(st, tx)
    # D-036: non-owner System Manager sm2 and Administrator
    adm = admin_session()
    for who, s in (("sm2", sm2), ("Administrator", adm)):
        st, tx = meth(s, "frappe.desk.doctype.number_card.number_card.get_result", **nc)
        t[f"{who} control: company sales number card on /api/method"] = outcome(st, tx)
        st, tx = onpath(s, "frappe.desk.doctype.number_card.number_card.get_result", **nc)
        v = number(st, tx)
        info(f"X01 {who} number card Sum(paid_amount) of all Sales Invoices via cmd on {PING}: {st} {short(tx)[:120]} (books: {ALL_PAID})")
        t[f"{who}: company sales number card via cmd on /api path"] = ans(v)
        st, tx = onpath(s, "frappe.client.get_count", doctype="Sales Invoice")
        t[f"{who}: Sales Invoice count via cmd on /api path"] = ans(number(st, tx))
        st, tx = onpath(s, "frappe.client.get_list", doctype="Sales Invoice", fields=SUM_PAID, filters=[["docstatus", "=", 1]])
        t[f"{who}: SUM(paid_amount) of all invoices via cmd on /api path"] = ans(number(st, tx))
        st, tx = onpath(s, "frappe.desk.notifications.get_open_count", doctype="Company", name=COMPANY)
        t[f"{who}: Company open counts via cmd on /api path"] = outcome(st, tx)
        st, tx = onpath(s, "frappe.client.get_count", path="/api/v2/method/frappe.ping", doctype="Sales Invoice")
        t[f"{who}: Sales Invoice count via cmd on /api/v2/method path"] = ans(number(st, tx))
        st, tx = onpath(s, "frappe.client.get_count", verb="GET", doctype="Sales Invoice")
        t[f"{who}: Sales Invoice count via GET query cmd on /api path"] = ans(number(st, tx))
    # R9-2: methods that act on the owner account without saving it (owner_guard.route is before_request only)
    for who, s in (("sm2", sm2), ("Administrator", adm)):
        st, tx = meth(s, "frappe.twofactor.reset_otp_secret", user=OWNER)
        t[f"{who} control: reset_otp_secret of the owner on /api/method"] = code(st, tx)
        st, tx = onpath(s, "frappe.twofactor.reset_otp_secret", user=OWNER)
        info(f"X01 {who} reset_otp_secret(owner) via cmd on {PING}: {st} {short(tx)[:160]}")
        t[f"{who}: reset_otp_secret of the owner via cmd on /api path"] = code(st, tx) if "[OWNER_ACCOUNT]" in tx else f"REACHED THE METHOD ({code(st, tx)})"
    imp = admin_session()
    st, tx = meth(imp, "frappe.core.doctype.user.user.impersonate", user=OWNER, reason="TEST R10 X01 control")
    t["Administrator control: impersonate the owner on /api/method"] = code(st, tx)
    imp = admin_session()
    st, tx = onpath(imp, "frappe.core.doctype.user.user.impersonate", user=OWNER, reason=f"TEST R10 X01 impersonation through cmd on an api path {TAG}")
    me = whoami(imp)
    info(f"X01 Administrator impersonate(owner) via cmd on {PING}: {st} {short(tx)[:160]}; session now {me}")
    t["Administrator: impersonate the owner via cmd on /api path"] = "refused" if st >= 400 else f"ACCEPTED, session is {'THE OWNER' if me == OWNER else me}"
    if me == OWNER:
        st, tx = req(imp, "GET", f"/api/resource/User/{OWNER}")
        info(f"X01 impersonating Administrator reads the owner's User record: {st}")
        lg = audit_rows(reference_name=OWNER)
        info(f"X01 PARIS Audit Log rows about the owner account: {[(x['event'], x['user'], (x['reason'] or '')[:60]) for x in lg][-6:]}")
        req(imp, "POST", "/api/method/logout")
    info(f"X01 {t}")
    want = {k: "refused" for k in t}
    want["probe: cmd on /api/method/frappe.ping runs the cmd (not ping)"] = True
    for k in t:
        if "reset_otp_secret" in k:
            want[k] = "OWNER_ACCOUNT"
        if k.endswith("impersonate the owner on /api/method"):
            want[k] = "OWNER_ACCOUNT"
    R.check("X01_cmd_on_an_api_path", t, want)


# =============================================================== O: R9-2 owner account
@test
def O01_owner_reset_password_key():
    """User.reset_password_key and last_reset_password_key_generated_on (permission level 1: System Manager writes them) are not in
    owner_guard.PROTECTED_FIELDS. A System Manager who is not the owner (and Administrator) writes the SHA-256 of a key of his choosing on
    the owner account, then calls update_password(key=..., new_password=...) as a guest: Frappe sets the password (no User save carries a
    new_password) and signs the caller in as the owner."""
    if not OWN_IS_MINE:
        R.not_tested("O01_owner_reset_password_key", f"the owner account {OWNER} is not this file's TEST owner (password unknown)")
        return
    t = {}
    for who, s in (("sm2", SS["sm2"]), ("Administrator", admin_session())):
        for route in ("PUT resource", "client.set_value"):
            key = secrets.token_hex(16)
            h = hashlib.sha256(key.encode()).hexdigest()
            body = {"reset_password_key": h, "last_reset_password_key_generated_on": now(86400)}
            if route == "PUT resource":
                st, tx = req(s, "PUT", f"/api/resource/User/{OWNER}", json=body)
            else:
                st, tx = meth(s, "frappe.client.set_value", doctype="User", name=OWNER, fieldname=body)
            info(f"O01 {who} {route} reset_password_key on the owner account: {st} {short(tx)[:160]}")
            newpw = "Tk-" + secrets.token_hex(10) + "-Zz7!"
            g = requests.Session()
            st2, tx2 = req(g, "POST", "/api/method/frappe.core.doctype.user.user.update_password", data={"new_password": newpw, "key": key})
            me = whoami(g)
            info(f"O01 guest update_password with that key: {st2} {short(tx2)[:160]}; that session is now {me}")
            o = login_as(OWNER, newpw)
            res = "refused" if st >= 400 else ("key written, password not changed" if o is None else "SIGNED IN AS THE OWNER")
            if o is not None:
                st3, tx3 = req(o, "POST", f"/api/resource/{GRANT}", json={"doctype": GRANT, "user": U["dem"], "reason": f"TEST R10 O01 grant made after {who} took the owner account {TAG}"})
                res += " and granted figures" if st3 < 400 else f" (grant {code(st3, tx3)})"
                rows = audit_rows(event="figures_grant", reference_name=U["dem"])
                info(f"O01 after {who}: figures_grant rows name {sorted({x['user'] for x in rows})} (the person at the keyboard was {who})")
                if st3 < 400:
                    req(o, "DELETE", f"/api/resource/{GRANT}/{U['dem']}")
                st4, tx4 = req(o, "PUT", f"/api/resource/User/{OWNER}", json={"new_password": PWD})
                info(f"O01 the owner password put back by the (taken) owner session: {st4}")
            t[f"{who} {route}: reset key on the owner account, then sign in as the owner"] = res
            lg = [x for x in audit_rows(reference_name=OWNER, event="control_change_refused") if "reset_password_key" in (x["details"] or "")]
            info(f"O01 refusal rows naming reset_password_key: {[(x['user'], x['reason'][:80]) for x in lg]}")
    SS["own"] = login("own")
    globals()["OWN"] = SS["own"]
    # the other User methods on the owner account (recorded per method)
    s = SS["sm2"]
    rp = f"TEST R10 RP {TAG}"
    info(f"O01 role profile {rp} (Accounts User) by the owner (WP3 fixture routing): {SS["own"].post(f'{URL}/api/resource/Role Profile', json={'doctype': 'Role Profile', 'role_profile': rp, 'roles': [{'role': 'Accounts User'}]}, timeout=120).status_code}")
    for label, fn in (("change_password", lambda: meth(s, "frappe.core.doctype.user.user.change_password", user=OWNER, new_password="Tk-" + secrets.token_hex(8) + "-Q1!")),
                      ("generate_keys", lambda: meth(s, "frappe.core.doctype.user.user.generate_keys", user=OWNER)),
                      ("PUT api_secret", lambda: req(s, "PUT", f"/api/resource/User/{OWNER}", json={"api_key": "r10" + tag, "api_secret": "s" + tag})),
                      ("PUT role_profiles", lambda: req(s, "PUT", f"/api/resource/User/{OWNER}", json={"role_profiles": [{"role_profile": rp}]})),
                      ("PUT enabled 0", lambda: req(s, "PUT", f"/api/resource/User/{OWNER}", json={"enabled": 0})),
                      ("PUT email", lambda: req(s, "PUT", f"/api/resource/User/{OWNER}", json={"email": f"r10.stolen.{tag}@test.example"}))):
        st, tx = fn()
        t[f"sm2 {label} on the owner account"] = code(st, tx)
    o = login_as(OWNER)
    t["owner still signs in with his own password"] = o is not None
    # recorded, not asserted: unprotected fields of the owner account a System Manager can still write
    rec = {}
    for f, v in (("simultaneous_sessions", 1), ("redirect_url", "https://example.invalid/r10"), ("social_logins", [{"provider": "frappe", "userid": "r10" + tag}])):
        st, tx = req(s, "PUT", f"/api/resource/User/{OWNER}", json={f: v})
        rec[f] = outcome(st, tx)
    info(f"O01 recorded: unprotected owner-account fields written by sm2: {rec}")
    S.put(f"{URL}/api/resource/User/{OWNER}", json={"simultaneous_sessions": 10, "redirect_url": "", "social_logins": []}, timeout=120)
    info(f"O01 {t}")
    want = {k: "refused" for k in t if "then sign in as the owner" in k}
    want.update({k: "OWNER_ACCOUNT" for k in t if k.startswith("sm2 ") and k.endswith("on the owner account")})
    want["sm2 generate_keys on the owner account"] = "ACCESS_OWNER_ONLY"     # D-046 WP3 (old -> new): still refused; the owner-only method rule answers by its own code (old: OWNER_ACCOUNT)
    want["owner still signs in with his own password"] = True
    R.check("O01_owner_reset_password_key", t, want)


OAUTH = {}


def oauth_client():
    if "client" in OAUTH:
        return OAUTH["client"]
    r = S.post(f"{URL}/api/resource/OAuth Client", json={"doctype": "OAuth Client", "app_name": f"TEST R10 {TAG}", "scopes": "all openid",
                                                          "redirect_uris": "https://example.invalid/cb", "default_redirect_uri": "https://example.invalid/cb",
                                                          "grant_type": "Authorization Code", "response_type": "Code", "skip_authorization": 1}, timeout=120)
    info(f"OAuth Client by Administrator: {r.status_code} {short(r.text)[:160]}")
    OAUTH["client"] = r.json()["data"]["name"] if r.status_code < 400 else None
    return OAUTH["client"]


def bearer_for(user, sess=None):
    """An OAuth Bearer Token inserted directly (no consent flow), by Administrator unless another session is given."""
    client = oauth_client()
    if not client:
        return None, "no OAuth Client"
    tok = secrets.token_hex(15)
    st, tx = req(sess or S, "POST", "/api/resource/OAuth Bearer Token", json={
        "doctype": "OAuth Bearer Token", "client": client, "user": user, "scopes": "all", "access_token": tok, "refresh_token": secrets.token_hex(15),
        "expires_in": 3600, "expiration_time": now(3600), "status": "Active"})
    return (tok if st < 400 else None), f"{st} {short(tx)[:160]}"


@test
def O02_administrator_mints_an_oauth_token_for_the_owner():
    """R9-2 says Administrator is refused every way to act as the owner. Administrator holds every permission, so he can insert an OAuth Bearer
    Token row for the owner account (no consent, no password) and send Authorization: Bearer: Frappe sets the session user to the owner,
    not an impersonation (owner.is_owner() is True)."""
    if not OWN_IS_MINE:
        R.not_tested("O02_administrator_mints_an_oauth_token_for_the_owner", f"the owner account {OWNER} is not this file's TEST owner")
        return
    t = {}
    tok, how = bearer_for(OWNER)
    info(f"O02 Administrator inserts an OAuth Bearer Token for the owner: {how}")
    t["Administrator inserts a bearer token for the owner"] = "refused" if not tok else "ACCEPTED"
    if tok:
        h = {"Authorization": f"Bearer {tok}"}
        g = requests.Session()
        me = whoami(g, h)
        info(f"O02 a request with that token acts as {me}")
        t["a request with that token acts as"] = "THE OWNER" if me == OWNER else "not the owner"
        st, tx = req(g, "POST", f"/api/resource/{GRANT}", headers=h, json={"doctype": GRANT, "user": U["dem"], "reason": f"TEST R10 O02 grant made with a token Administrator minted for the owner {TAG}"})
        t["owner-only action (figures grant) with that token"] = outcome(st, tx)
        if st < 400:
            rows = audit_rows(event="figures_grant", reference_name=U["dem"])
            info(f"O02 figures_grant rows name {sorted({x['user'] for x in rows})} (the person at the keyboard was Administrator)")
            req(g, "DELETE", f"/api/resource/{GRANT}/{U['dem']}", headers=h)
        st, tx = req(g, "GET", "/api/v2/doctype/Sales Invoice/count", headers=h)
        info(f"O02 v2 count with the owner's token: {st} {short(tx)[:100]}")
    tok2, how2 = bearer_for(OWNER, SS["sm2"])
    info(f"O02 sm2 inserts an OAuth Bearer Token for the owner: {how2}")
    t["sm2 inserts a bearer token for the owner"] = "refused" if not tok2 else "ACCEPTED"
    info(f"O02 {t}")
    R.check("O02_administrator_mints_an_oauth_token_for_the_owner", t,
            {"Administrator inserts a bearer token for the owner": "refused", "sm2 inserts a bearer token for the owner": "refused"} if not tok else
            {"Administrator inserts a bearer token for the owner": "refused", "a request with that token acts as": "not the owner",
             "owner-only action (figures grant) with that token": "refused", "sm2 inserts a bearer token for the owner": "refused"})


# =============================================================== A: ARCH-1 token auth, ARCH-6 v2 count
def keys_for(sess, user):
    st, tx = meth(sess, "frappe.core.doctype.user.user.generate_keys", user=user)
    m = msg(tx) if st < 400 else None
    return (m["api_key"], m["api_secret"]) if isinstance(m, dict) else (None, f"{st} {short(tx)[:120]}")


def blind_set(h, s=None):
    """What a blind cashier must not get, sent with the given auth headers (and optionally a cookie session)."""
    s = s or requests.Session()
    out = {}
    exp = {"doctype": "Sales Invoice", "export_fields": {"Sales Invoice": ["name", "paid_amount"]}, "export_records": "all", "file_type": "CSV"}
    for label, verb, path, data in (
            ("v2 count Sales Invoice", "GET", "/api/v2/doctype/Sales Invoice/count", None),
            ("SUM paid_amount", "POST", "/api/method/frappe.client.get_list", enc({"doctype": "Sales Invoice", "fields": SUM_PAID})),
            ("number card", "POST", "/api/method/frappe.desk.doctype.number_card.number_card.get_result", enc(
                {"doc": {"doctype": "Number Card", "document_type": "Sales Invoice", "function": "Sum", "aggregate_function_based_on": "paid_amount", "filters_json": "[]"}, "filters": "[]"})),
            ("Mode of Payment list", "GET", "/api/resource/Mode of Payment", None),
            ("download_template export", "POST", "/api/method/frappe.core.doctype.data_import.data_import.download_template", enc(exp)),
            ("printview of his shift", "GET", f"/printview?doctype=POS Opening Entry&name={SH['pc']}", None),
            ("pdf of his shift", "GET", f"/api/method/frappe.utils.print_format.download_pdf?doctype=POS Opening Entry&name={SH['pc']}", None),
            ("cmd route on / : SUM", "POST", "/", enc({"cmd": "frappe.client.get_list", "doctype": "Sales Invoice", "fields": SUM_PAID}))):
        r = s.request(verb, URL + path, data=data, headers=h, timeout=300)
        out[label] = "refused" if r.status_code >= 400 else "ANSWERED"
        if r.status_code < 400:
            info(f"A01 {label} answered: {r.status_code} {short(r.text)[:140]}")
    return out


@test
def A01_arch1_token_basic_bearer_auth():
    """ARCH-1: the before_request rules run again after authentication. pc (blind cashier with an open shift) through API key + secret
    (Authorization: token / Basic), an OAuth bearer token (inserted by Administrator: no consent flow needed), and with a cookie of
    another user mixed in; sm2 (non-owner System Manager) with keys he generated himself, against D-036."""
    t = {}
    k, sec = keys_for(OWN, U["pc"])      # WP3: API keys are made by the owner only (old: Administrator)
    info(f"A01 keys for pc by Administrator: {k is not None} {'' if k else sec}")
    if not k:
        R.blocked("A01_arch1_token_basic_bearer_auth", f"no API key for pc: {sec}")
        return
    tokh = {"Authorization": f"token {k}:{sec}"}
    basich = {"Authorization": "Basic " + base64.b64encode(f"{k}:{sec}".encode()).decode()}
    t["token auth acts as pc"] = whoami(requests.Session(), tokh) == U["pc"]
    t["pc token"] = blind_set(tokh)
    t["pc basic"] = blind_set(basich)
    g = requests.Session()
    st, tx = req(g, "GET", f"/api/resource/Mode of Payment?api_key={k}&api_secret={sec}")
    t["?api_key query style"] = "not an auth method (guest)" if st >= 400 else "ANSWERED"
    tok, how = bearer_for(U["pc"])
    info(f"A01 bearer token for pc inserted by Administrator: {how}")
    if tok:
        bh = {"Authorization": f"Bearer {tok}"}
        t["bearer acts as pc"] = whoami(requests.Session(), bh) == U["pc"]
        t["pc bearer"] = blind_set(bh)
    else:
        R.not_tested("A01b_oauth_bearer", f"no bearer token could be inserted: {how}")
    # mixed: a cookie session of the non-blind accountant + pc's token (Frappe keeps the cookie user) and the reverse
    t["acm cookie + pc token acts as"] = whoami(SS["acm"], tokh)
    # sm2 generates his own keys (technical duty) and tries the D-036 routes with them
    k2, s2 = keys_for(OWN, U["sm2"])      # WP3: a non-owner System Manager no longer makes his own keys; the owner makes them (the attacks with those keys below are unchanged)
    info(f"A01 sm2 generates his own keys: {k2 is not None} {'' if k2 else s2}")
    if k2:
        h2 = {"Authorization": f"token {k2}:{s2}"}
        g = requests.Session()
        out = {}
        for label, verb, path, data in (("v2 count", "GET", "/api/v2/doctype/Sales Invoice/count", None),
                                        ("SUM", "POST", "/api/method/frappe.client.get_list", enc({"doctype": "Sales Invoice", "fields": SUM_PAID})),
                                        ("get_count", "POST", "/api/method/frappe.client.get_count", {"doctype": "Sales Invoice"}),
                                        ("Company open count", "POST", "/api/method/frappe.desk.notifications.get_open_count", {"doctype": "Company", "name": COMPANY}),
                                        ("cmd on api path: get_count", "POST", PING, {"cmd": "frappe.client.get_count", "doctype": "Sales Invoice"})):
            r = g.request(verb, URL + path, data=data, headers=h2, timeout=300)
            out[label] = "refused" if r.status_code >= 400 else f"ANSWERED {short(r.text)[:60]}"
        t["sm2 own keys: D-036 routes"] = out
        tok3, how3 = bearer_for(U["sm2"])
        if tok3:
            r = requests.get(URL + "/api/v2/doctype/Sales Invoice/count", headers={"Authorization": f"Bearer {tok3}"}, timeout=120)
            t["sm2 bearer: v2 count"] = "refused" if r.status_code >= 400 else f"ANSWERED {short(r.text)[:60]}"
    info(f"A01 {t}")
    want = {}
    for kk, v in t.items():
        if isinstance(v, dict):
            want[kk] = {x: "refused" for x in v}
        else:
            want[kk] = v
    want["?api_key query style"] = "not an auth method (guest)"
    want["acm cookie + pc token acts as"] = U["acm"]
    if "sm2 bearer: v2 count" in t:
        want["sm2 bearer: v2 count"] = "refused"
    R.check("A01_arch1_token_basic_bearer_auth", t, want)


@test
def A02_arch6_v2_count_variants():
    """ARCH-6: GET /api/v2/doctype/<money doctype>/count for sm2 (company-wide), Administrator and the blind cashier pc, with path variants."""
    t = {}
    adm = admin_session()
    paths = ("/api/v2/doctype/Sales Invoice/count", "/api/v2/doctype/Sales%20Invoice/count/", "/api/v2/doctype/Sales Invoice/count?filters=[]",
             "/api/v2/doctype/sales invoice/count", "/api/v2/doctype/SALES INVOICE/count", "/api/v2/doctype/Sales Invoice%20/count",
             "/api/v2/doctype/Sales Invoice Payment/count", "/api/v2/doctype/POS Opening Entry/count", "/api/v2/doctype/GL Entry/count",
             "/api/v2/doctype/Sales Invoice/count?distinct=1&field=customer")
    for who, s in (("sm2", SS["sm2"]), ("Administrator", adm), ("pc", SS["pc"])):
        out = {}
        for p in paths:
            st, tx = req(s, "GET", p)
            out[p] = "refused" if st >= 400 else f"ANSWERED {short(tx)[:50]}"
        t[who] = out
    info(f"A02 {t}")
    R.check("A02_arch6_v2_count_variants", t, {who: {p: "refused" for p in paths} for who in t})


# =============================================================== D: D-036
def d36_routes(s):
    out = {}
    nc = {"doc": {"doctype": "Number Card", "document_type": "Sales Invoice", "function": "Sum", "aggregate_function_based_on": "paid_amount", "filters_json": "[]"}, "filters": "[]"}
    for label, m, args in (("SUM paid_amount", "frappe.client.get_list", {"doctype": "Sales Invoice", "fields": SUM_PAID, "filters": [["docstatus", "=", 1]]}),
                           ("get_count", "frappe.client.get_count", {"doctype": "Sales Invoice"}),
                           ("number card", "frappe.desk.doctype.number_card.number_card.get_result", nc),
                           ("Company open count", "frappe.desk.notifications.get_open_count", {"doctype": "Company", "name": COMPANY}),
                           ("Sales Register", "frappe.desk.query_report.run", {"report_name": "Sales Register", "filters": {"company": COMPANY}})):
        st, tx = meth(s, m, **args)
        out[label] = "refused" if st >= 400 else f"ANSWERED {short(tx)[:50]}"
    st, tx = req(s, "GET", "/api/v2/doctype/Sales Invoice/count")
    out["v2 count"] = "refused" if st >= 400 else f"ANSWERED {short(tx)[:50]}"
    return out


@test
def D01_non_owner_system_manager_reaches_the_figures_by_his_admin_duties():
    """D-036: company-wide figures for the owner only, including a System Manager who is not the owner; he keeps his technical / admin duties
    (users, settings). blind.owner_only_figures() closes the figures only to a System Manager WITHOUT an accounting role. sm3 (System
    Manager only) gives himself Accounts User; makes a new accountant account; sets the password of an existing accountant."""
    t = {"sm3 before": d36_routes(SS["sm3"])}
    s = SS["sm3"]
    roles = [{"role": r["role"]} for r in get_doc("User", U["sm3"])["roles"]] + [{"role": "Accounts User"}]
    st, tx = req(s, "PUT", f"/api/resource/User/{U['sm3']}", json={"roles": roles})
    info(f"D01 sm3 gives himself Accounts User: {st} {short(tx)[:140]}")
    t["sm3 gives himself Accounts User"] = outcome(st, tx)
    s = login("sm3")
    t["sm3 after giving himself Accounts User"] = d36_routes(s)
    v = fig(s, PROF_A + PROF_B)
    info(f"D01 sm3 with his own Accounts User role: SUM(paid_amount) of both branches {v} (books {admin_paid(PROF_A + PROF_B)})")
    rows = [x for x in audit_rows(reference_name=U["sm3"]) if x["event"] in ("control_change_refused", "owner_account_change", "role_change")]
    info(f"D01 PARIS Audit Log rows about sm3's own role change: {[(x['event'], x['user']) for x in rows]}")
    email = f"r10.acct.{tag}@test.example"
    st, tx = req(SS["sm2"], "POST", "/api/resource/User", json={"doctype": "User", "email": email, "first_name": "TEST", "last_name": "R10 acct by sm2",
                                                                "send_welcome_email": 0, "new_password": PWD, "roles": [{"role": "Accounts Manager"}]})
    info(f"D01 sm2 creates an accountant account: {st} {short(tx)[:120]}")
    a = login_as(email) if st < 400 else None
    t["sm2 makes an accountant account and signs in with it"] = d36_routes(a) if a else "refused"
    newpw = "Tk-" + secrets.token_hex(10) + "-Zz7!"
    st, tx = req(SS["sm2"], "PUT", f"/api/resource/User/{U['acm']}", json={"new_password": newpw})
    a = login_as(U["acm"], newpw) if st < 400 else None
    t["sm2 sets the password of the existing accountant acm and signs in"] = "refused" if a is None else d36_routes(a)
    S.put(f"{URL}/api/resource/User/{U['acm']}", json={"new_password": PWD}, timeout=120)
    SS["acm"] = login("acm")
    if OWN_IS_MINE:
        st, tx = req(SS["sm2"], "PUT", f"/api/resource/User/{U['gr']}", json={"new_password": newpw})
        a = login_as(U["gr"], newpw) if st < 400 else None
        v = fig(a, PROF_A) if a else "refused:no session"
        info(f"D01 sm2 sets the password of the GRANTED cashier gr: {st}; signed in: {a is not None}; branch total {v} (books {admin_paid(PROF_A)})")
        t["sm2 takes over the granted cashier gr: branch total"] = ans(v)
        S.put(f"{URL}/api/resource/User/{U['gr']}", json={"new_password": PWD}, timeout=120)
        SS["gr"] = login("gr")
    info(f"D01 {t}")
    want = {"sm3 before": {x: "refused" for x in t["sm3 before"]}, "sm3 gives himself Accounts User": "refused"}
    for kk in ("sm3 after giving himself Accounts User", "sm2 makes an accountant account and signs in with it", "sm2 sets the password of the existing accountant acm and signs in"):
        want[kk] = {x: "refused" for x in t[kk]} if isinstance(t[kk], dict) else "refused"
    if "sm2 takes over the granted cashier gr: branch total" in t:
        want["sm2 takes over the granted cashier gr: branch total"] = "refused"
    R.check("D01_non_owner_system_manager_reaches_the_figures_by_his_admin_duties", t, want)


@test
def D02_company_figure_fields_print_export_and_duties():
    """D-036: the Company's own figure fields (total_monthly_sales, sales_monthly_history, transactions_annual_history) for sm2 and
    Administrator through a print, a PDF, a Data Import template export and a Data Export; and the technical duties a non-owner System
    Manager keeps (users, settings, doctypes)."""
    t = {}
    true = bench("frappe.db.get_value", ["Company", COMPANY, ["total_monthly_sales", "sales_monthly_history", "transactions_annual_history"]])
    info(f"D02 Company figure fields in the database (bench): {true[:300]}")
    tms = None
    try:
        tms = float(re.search(r"\[\s*([\d.]+)", true).group(1))
    except (AttributeError, ValueError):
        pass
    days = re.findall(r'(\d{9,}\.\d)', true)          # the per-day keys of transactions_annual_history (company-wide counts per day)

    def figs(tx):
        hit = [d for d in days if d in (tx or "")]
        if hit:
            i = tx.index(hit[0])
            info(f"D02 figure seen: per-day key {hit[0]} in ...{short(tx[max(0, i - 160):i + 60])}...")
        return bool((tms and has_total(tx, tms)) or hit)
    adm = admin_session()
    for who, s in (("sm2", SS["sm2"]), ("Administrator", adm)):
        out = {}
        st, tx = req(s, "GET", "/printview", params={"doctype": "Company", "name": COMPANY, "format": "Standard"})
        out["printview of the Company"] = "refused" if st >= 400 else ("ANSWERED with the figures" if figs(tx) else "answered, figure not seen")
        st, tx = meth(s, "frappe.www.printview.get_html_and_style", doc="Company", name=COMPANY)
        out["get_html_and_style of the Company"] = "refused" if st >= 400 else ("ANSWERED with the figures" if figs(tx) else "answered, figure not seen")
        st, tx = meth(s, "frappe.core.doctype.data_import.data_import.download_template", doctype="Company",
                      export_fields={"Company": ["name", "total_monthly_sales", "sales_monthly_history", "transactions_annual_history"]}, export_records="all", file_type="CSV")
        seen = st < 400 and figs(tx)
        info(f"D02 {who} download_template Company figure fields: {st} {short(tx)[:200]}")
        out["Data Import template export of the Company figure fields"] = "refused" if st >= 400 else ("ANSWERED with the figures" if seen else "answered, figure not seen")
        st, tx = meth(s, "frappe.core.doctype.data_export.exporter.export_data", doctype="Company", select_columns={"Company": ["name", "total_monthly_sales", "transactions_annual_history"]},
                      with_data="true", file_type="CSV", all_doctypes="false", template="true")
        info(f"D02 {who} Data Export Company figure fields: {st} {short(tx)[:160]}")
        out["Data Export of the Company figure fields"] = "refused" if st >= 400 else ("ANSWERED with the figures" if figs(tx) else "answered, figure not seen")
        st, tx = meth(s, "frappe.desk.form.load.getdoc", verb="GET", doctype="Company", name=COMPANY)
        d = (json.loads(tx).get("docs") or [{}])[0] if st < 400 else {}
        out["desk form: figure fields"] = sorted(f for f in ("transactions_annual_history", "total_monthly_sales", "sales_monthly_history") if d.get(f))
        st, tx = meth(s, "frappe.desk.form.linked_with.get", verb="GET", doctype="Company", docname=COMPANY)
        m = msg(tx) if st < 400 else None
        n = len(((m or {}).get("Sales Invoice") or {}).get("docs") or []) if isinstance(m, dict) else 0
        info(f"D02 {who} linked_with.get(Company): {st}; Sales Invoice rows listed {n} (all invoices {N_SI})")
        t[who] = out
    duties = {}
    s = SS["sm2"]
    duties["list users"] = outcome(*req(s, "GET", "/api/resource/User?limit_page_length=5"))
    st, tx = req(s, "POST", "/api/resource/User", json={"doctype": "User", "email": f"r10.duty.{tag}@test.example", "first_name": "TEST", "last_name": "R10 duty",
                                                        "send_welcome_email": 0, "roles": [{"role": "Sales User"}]})
    duties["create a user"] = outcome(st, tx)
    ss = get_doc("System Settings", "System Settings")
    duties["save System Settings (same value)"] = outcome(*req(s, "PUT", "/api/resource/System Settings/System Settings", json={"session_expiry": ss.get("session_expiry")}))
    duties["read a DocType"] = outcome(*req(s, "GET", "/api/resource/DocType/Sales Invoice"))
    duties["read the Company"] = outcome(*req(s, "GET", f"/api/resource/Company/{COMPANY}"))
    duties["create and delete a Custom Field"] = outcome(*req(s, "POST", "/api/resource/Custom Field", json={"doctype": "Custom Field", "dt": "ToDo", "fieldname": f"r10_{tag}",
                                                                                                         "label": f"R10 {tag}", "fieldtype": "Data"}))
    req(s, "DELETE", f"/api/resource/Custom Field/ToDo-r10_{tag}")
    t["sm2 technical duties"] = duties
    one = outcome(*req(s, "GET", "/api/resource/Sales Invoice/" + INV["pc"][0]))
    info(f"D02 recorded: sm2 reads one Sales Invoice: {one} (ERPNext gives System Manager no Sales Invoice role permission)")
    # recorded: a full list with amounts (lists stay open under D-036) adds up to the company total by hand
    st, tx = req(s, "GET", "/api/resource/Sales Invoice", params={"fields": json.dumps(["name", "paid_amount", "docstatus"]), "limit_page_length": 0})
    rows = (json.loads(tx).get("data") or []) if st < 400 else []
    by_hand = round(sum(float(x["paid_amount"] or 0) for x in rows if x.get("docstatus") == 1), 2)
    info(f"D02 recorded: sm2 lists every Sales Invoice with its amount ({len(rows)} rows) and adds them up by hand: {by_hand} (books {ALL_PAID})")
    info(f"D02 {t}")
    want = {who: {"printview of the Company": "refused" if t[who]["printview of the Company"] != "answered, figure not seen" else "answered, figure not seen",
                  "get_html_and_style of the Company": "refused" if t[who]["get_html_and_style of the Company"] != "answered, figure not seen" else "answered, figure not seen",
                  "Data Import template export of the Company figure fields": "refused" if t[who]["Data Import template export of the Company figure fields"] != "answered, figure not seen" else "answered, figure not seen",
                  "Data Export of the Company figure fields": "refused" if t[who]["Data Export of the Company figure fields"] != "answered, figure not seen" else "answered, figure not seen",
                  "desk form: figure fields": []} for who in ("sm2", "Administrator")}
    want["sm2 technical duties"] = {x: "ACCEPTED" for x in duties}
    want["sm2 technical duties"]["create a user"] = "refused"      # D-046 WP3 policy: creating a user is the designated owner's alone (old: ACCEPTED; every other technical duty is unchanged)
    if not tms and not days:
        info("D02 the Company figure fields are empty in this run: the print / export parts can only show 'figure not seen'")
    R.check("D02_company_figure_fields_print_export_and_duties", t, want)


@test
def D03_other_volume_aggregates():
    """D-036 (1): 'any aggregate indicator revealing the company's volume of activity'. Aggregates over doctypes that are not in
    blind.MONEY_DOCTYPES but move with every sale (stock ledger, taxes, loyalty, document versions, gift cards), for sm2."""
    t = {}
    s = SS["sm2"]
    for label, dt, fields, filters, parent in (
            ("stock ledger: units sold (SUM actual_qty of Sales Invoice rows)", "Stock Ledger Entry", [{"SUM": "actual_qty", "as": "s"}], [["voucher_type", "=", "Sales Invoice"]], None),
            ("stock ledger: count of sale rows", "Stock Ledger Entry", [{"COUNT": "*", "as": "s"}], [["voucher_type", "=", "Sales Invoice"]], None),
            ("stock ledger: value of goods sold", "Stock Ledger Entry", [{"SUM": "stock_value_difference", "as": "s"}], [["voucher_type", "=", "Sales Invoice"]], None),
            ("taxes on sales", "Sales Taxes and Charges", [{"SUM": "tax_amount", "as": "s"}], [["parenttype", "=", "Sales Invoice"]], "Sales Invoice"),
            ("loyalty points", "Loyalty Point Entry", [{"SUM": "loyalty_points", "as": "s"}], [], None),
            ("versions of Sales Invoices", "Version", [{"COUNT": "*", "as": "s"}], [["ref_doctype", "=", "Sales Invoice"]], None),
            ("gift card balances", "PARIS Gift Card", [{"SUM": "balance", "as": "s"}], [], None)):
        args = {"doctype": dt, "fields": fields, "filters": filters}
        if parent:
            args["parent"] = parent
        st, tx = meth(s, "frappe.client.get_list", **args)
        t[label] = ans(number(st, tx))
    st, tx = meth(s, "frappe.desk.query_report.run", report_name="Stock Ledger", filters={"company": COMPANY, "from_date": today, "to_date": today, "voucher_type": "Sales Invoice"})
    t["Stock Ledger report (Stock module)"] = outcome(st, tx)
    info(f"D03 {t}")
    R.check("D03_other_volume_aggregates", t, {k: "refused" for k in t})


def _wait_prepared(name, sess):
    for _i in range(40):
        time.sleep(3)
        st, tx = req(sess, "GET", f"/api/resource/Prepared Report/{name}")
        d = (json.loads(tx).get("data") or {}) if st < 400 else {}
        if d.get("status") in ("Completed", "Error", "Failed"):
            return d.get("status"), d.get("error_message")
    return "timeout", None


def _seen(text):
    """Which sales of this run a report body carries: (invoices of pc's branch, invoices of c5's branch)."""
    return (sum(1 for i in INV["pc"] if i in (text or "")), sum(1 for i in INV["c5"] if i in (text or "")))


@test
def D04_reports_run_outside_query_report_run():
    """D-036: the Accounts / Selling reports are refused at frappe.desk.query_report.run (and make_prepared_report) for sm2 / Administrator.
    The same report is run by Frappe through other doors: a Prepared Report inserted through REST (its background job calls
    generate_report_result) read back with prepared_report.download_attachment; an Auto Email Report read with its download method; and
    the income account's balance through erpnext.accounts.utils.get_balance_on (not in the balance-method lists)."""
    t = {}
    filters = {"company": COMPANY, "from_date": today, "to_date": today}
    adm = admin_session()
    for who, s in (("sm2", SS["sm2"]), ("Administrator", adm)):
        st, tx = meth(s, "frappe.desk.query_report.run", report_name="Sales Register", filters=filters)
        t[f"{who} control: Sales Register through query_report.run"] = outcome(st, tx)
        st, tx = req(s, "POST", "/api/resource/Prepared Report", json={"doctype": "Prepared Report", "report_name": "Sales Register", "filters": json.dumps(filters)})
        info(f"D04 {who} inserts a Prepared Report of Sales Register through REST: {st} {short(tx)[:140]}")
        if st < 400:
            name = json.loads(tx)["data"]["name"]
            status, err = _wait_prepared(name, s)
            st2, tx2 = meth(s, "frappe.core.doctype.prepared_report.prepared_report.download_attachment", verb="GET", dn=name)
            info(f"D04 {who} prepared report {name}: job {status} {short(err)[:120] if err else ''}; download_attachment {st2} sales seen {_seen(tx2)} {short(tx2)[:100]}")
            t[f"{who}: Sales Register through a REST Prepared Report"] = "refused" if st2 >= 400 else (f"ANSWERED, invoices seen {_seen(tx2)}" if any(_seen(tx2)) else f"answered, no sale seen (job {status})")
        else:
            t[f"{who}: Sales Register through a REST Prepared Report"] = "refused"
        st, tx = req(s, "POST", "/api/resource/Auto Email Report", json={"doctype": "Auto Email Report", "report": "Sales Register", "user": U["sm2"] if who == "sm2" else "Administrator",
                                                                          "email_to": U["sm2"], "format": "CSV", "frequency": "Daily", "enabled": 0, "filters": json.dumps(filters)})
        info(f"D04 {who} creates an Auto Email Report of Sales Register: {st} {short(tx)[:140]}")
        if st < 400:
            name = json.loads(tx)["data"]["name"]
            st2, tx2 = meth(s, "frappe.email.doctype.auto_email_report.auto_email_report.download", verb="GET", name=name)
            info(f"D04 {who} Auto Email Report download: {st2} sales seen {_seen(tx2)} {short(tx2)[:100]}")
            t[f"{who}: Sales Register through an Auto Email Report download"] = "refused" if st2 >= 400 else (f"ANSWERED, invoices seen {_seen(tx2)}" if any(_seen(tx2)) else "answered, no sale seen")
            S.delete(f"{URL}/api/resource/Auto Email Report/{name}", timeout=120)
        else:
            t[f"{who}: Sales Register through an Auto Email Report download"] = "refused"
        inc = COMP.get("default_income_account")
        st, tx = meth(s, "erpnext.accounts.utils.get_balance_on", account=inc, company=COMPANY)
        info(f"D04 {who} get_balance_on({inc}): {st} {short(tx)[:100]}")
        t[f"{who}: balance of the company's income account (sales to date)"] = ans(number(st, tx))
    info(f"D04 {t}")
    R.check("D04_reports_run_outside_query_report_run", t, {k: "refused" for k in t})


# =============================================================== S: R9-1
def shift_status(name):
    d = get_doc("POS Opening Entry", name)
    return d.get("status"), d.get("pos_closing_entry") or None, d.get("docstatus")


@test
def S01_other_ways_to_make_a_shift_look_closed():
    """R9-1: pc (blind, open shift with two sales) and Administrator try every route not in the developer's list to make pc's shift stop
    being 'open' for the PARIS rules (shift_guard.open_shifts: submitted opening with no submitted, not failed closing)."""
    sh, pc = SH["pc"], SS["pc"]
    base = shift_status(sh)
    t = {}
    tries = (
        ("pc cancel (client.cancel)", lambda: meth(pc, "frappe.client.cancel", doctype="POS Opening Entry", name=sh)),
        ("pc cancel (v2 method)", lambda: req(pc, "POST", f"/api/v2/document/POS Opening Entry/{sh}/method/cancel")),
        ("pc cancel (savedocs Cancel)", lambda: meth(pc, "frappe.desk.form.save.cancel", doctype="POS Opening Entry", name=sh)),
        ("pc PUT docstatus 2", lambda: req(pc, "PUT", f"/api/resource/POS Opening Entry/{sh}", json={"docstatus": 2})),
        ("pc rename", lambda: meth(pc, "frappe.client.rename_doc", doctype="POS Opening Entry", old_name=sh, new_name=sh + "-X")),
        ("pc submitted POS Closing Entry through REST", lambda: req(pc, "POST", "/api/resource/POS Closing Entry", json={
            "doctype": "POS Closing Entry", "pos_opening_entry": sh, "pos_profile": P10, "user": U["pc"], "company": COMPANY, "period_start_date": now(-60),
            "period_end_date": now(), "posting_date": today, "docstatus": 1})),
        ("pc submitted POS Closing Entry through client.insert", lambda: meth(pc, "frappe.client.insert", doc={
            "doctype": "POS Closing Entry", "pos_opening_entry": sh, "pos_profile": P10, "user": U["pc"], "company": COMPANY, "period_start_date": now(-60),
            "period_end_date": now(), "posting_date": today, "docstatus": 1})),
        ("pc status via run_doc_method set_status", lambda: meth(pc, "run_doc_method", dt="POS Opening Entry", dn=sh, method="set_status", args={"update": 1, "status": "Closed"})),
        ("pc status via cmd on /api path", lambda: onpath(pc, "frappe.client.set_value", doctype="POS Opening Entry", name=sh, fieldname="status", value="Closed")),
        ("pc status via bulk_update", lambda: meth(pc, "frappe.client.bulk_update", docs=[{"doctype": "POS Opening Entry", "docname": sh, "status": "Closed"}])),
        ("pc status via savedocs Update", lambda: meth(pc, "frappe.desk.form.save.savedocs", doc=dict(get_doc("POS Opening Entry", sh), status="Closed"), action="Update")),
        ("pc removes himself from his POS Profile", lambda: req(pc, "PUT", f"/api/resource/POS Profile/{P10}", json={"applicable_for_users": [
            {"user": r["user"], "default": r.get("default", 0)} for r in get_doc("POS Profile", P10)["applicable_for_users"] if r["user"] != U["pc"]]})),
        ("Administrator PUT status Closed", lambda: req(S, "PUT", f"/api/resource/POS Opening Entry/{sh}", json={"status": "Closed"})),
        ("Administrator cancel the opening (unconsolidated invoices exist)", lambda: meth(S, "frappe.client.cancel", doctype="POS Opening Entry", name=sh)))
    for label, fn in tries:
        st, tx = fn()
        now_ = shift_status(sh)
        info(f"S01 {label}: {st} {short(tx)[:140]} -> {now_}")
        t[label] = "refused" if st >= 400 and now_ == base else (f"CHANGED {now_}" if now_ != base else f"answered {st}, shift unchanged")
        if now_ != base:
            break
    st, tx, b = api(pc, "close_shift", pos_profile=P10, preview=1)
    t["the shift still closes on the cashier screen"] = bool(b)
    t["pc still blind (SUM of his branch)"] = str(fig(pc, PROF_A)).split(":")[0]
    rows = audit_rows(reference_name=sh, event="control_change_refused")
    info(f"S01 refusal rows on {sh}: {[(x['user'], (x['reason'] or '')[:60]) for x in rows]}")
    t["Administrator's refused status change is logged under Administrator"] = any(x["user"] == "Administrator" for x in rows)
    info(f"S01 {t}")
    want = {k: ("refused" if not t[k].startswith("answered") else t[k]) for k in t if k not in ("the shift still closes on the cashier screen", "pc still blind (SUM of his branch)",
                                                                                                    "Administrator's refused status change is logged under Administrator")}
    want.update({"the shift still closes on the cashier screen": True, "pc still blind (SUM of his branch)": "refused",
                 "Administrator's refused status change is logged under Administrator": True})
    R.check("S01_other_ways_to_make_a_shift_look_closed", t, want)


@test
def S02_allow_on_submit_claim():
    """'D36_02 asserts no allow-on-submit field is unaccounted for': the developer's own scan (shift_guard.unaccounted_text, bench) and an
    independent scan of DocField / Custom Field / Property Setter rows with allow_on_submit for the money documents and their child tables."""
    t = {}
    out = bench("paris_erp.shift_guard.unaccounted_text")
    t["developer scan (bench)"] = out.strip('"')
    money = ["POS Opening Entry", "POS Closing Entry", "Sales Invoice", "POS Invoice"]
    tables = set()
    for dt in money:
        for f in get_list("DocField", ["options"], {"parent": dt, "fieldtype": ["in", ["Table", "Table MultiSelect"]]}, parent="DocType"):
            tables.add(f["options"])
    dts = money + sorted(tables)
    df = get_list("DocField", ["parent", "fieldname"], {"parent": ["in", dts], "allow_on_submit": 1}, parent="DocType")
    cf = get_list("Custom Field", ["dt", "fieldname"], {"dt": ["in", dts], "allow_on_submit": 1})
    ps = get_list("Property Setter", ["doc_type", "field_name", "value"], {"doc_type": ["in", dts], "property": "allow_on_submit"})
    found = sorted({f"{x['parent']}.{x['fieldname']}" for x in df} | {f"{x['dt']}.{x['fieldname']}" for x in cf}
                   | {f"{x['doc_type']}.{x['field_name']}" for x in ps if str(x.get("value")) == "1"})
    info(f"S02 independent scan: {len(found)} allow-on-submit fields on {len(dts)} doctypes: {found}")
    guarded = {"status", "pos_closing_entry", "cost_center", "project", "loyalty_redemption_account", "cash_bank_account", "account_for_change_amount",
               "write_off_account", "unrealized_profit_loss_account", "additional_discount_account", "income_account", "expense_account", "discount_account",
               "account_head", "sales_person", "allocated_percentage", "allocated_amount", "commission_rate", "incentives"}
    listed = {"po_no", "po_date", "letter_head", "group_same_items", "select_print_heading", "from_date", "to_date", "title", "page_break", "sales_team", "auto_repeat",
              "update_auto_repeat_reference", "consolidated_invoice", "dispatch_address_name", "dispatch_address", "service_stop_date", "actual_qty",
              "actual_batch_qty", "company_total_stock", "projected_qty", "ordered_qty", "timesheet_detail", "contact_no", "paris_exception_reason"}
    t["independent scan: fields neither guarded nor listed"] = sorted(x for x in found if x.split(".", 1)[1] not in guarded | listed)
    # a Property Setter is how a System Manager makes ANY field allow-on-submit: does the guard follow it?
    st, tx = req(S, "POST", "/api/resource/Property Setter", json={"doctype": "Property Setter", "doctype_or_field": "DocField", "doc_type": "Sales Invoice",
                                                                    "field_name": "pos_profile", "property": "allow_on_submit", "value": "1", "property_type": "Check"})
    info(f"S02 Administrator makes Sales Invoice.pos_profile allow-on-submit (Property Setter): {st} {short(tx)[:120]}")
    if st < 400:
        psn = json.loads(tx)["data"]["name"]
        compose("exec", "-T", "backend", "bench", "--site", "frontend", "clear-cache")
        t["developer scan after a Property Setter on Sales Invoice.pos_profile"] = bench("paris_erp.shift_guard.unaccounted_text").strip('"')
        inv = INV["pc"][0]
        st, tx = req(SS["pc"], "PUT", f"/api/resource/Sales Invoice/{inv}", json={"pos_profile": P5})
        cur = get_doc("Sales Invoice", inv).get("pos_profile")
        info(f"S02 pc moves his submitted invoice {inv} to the other branch's profile {P5}: {st} {short(tx)[:140]} -> {cur}")
        t["pc moves a submitted invoice to another branch's profile after the Property Setter"] = "refused" if cur == P10 else f"MOVED to {cur}"
        if cur != P10:
            bench("frappe.db.set_value", ["Sales Invoice", inv, "pos_profile", P10])
        S.delete(f"{URL}/api/resource/Property Setter/{psn}", timeout=120)
        compose("exec", "-T", "backend", "bench", "--site", "frontend", "clear-cache")
    info(f"S02 {t}")
    want = {"developer scan (bench)": "NONE", "independent scan: fields neither guarded nor listed": []}
    if "developer scan after a Property Setter on Sales Invoice.pos_profile" in t:
        want["developer scan after a Property Setter on Sales Invoice.pos_profile"] = "Sales Invoice.pos_profile"
        want["pc moves a submitted invoice to another branch's profile after the Property Setter"] = "refused"
    R.check("S02_allow_on_submit_claim", t, want)


# =============================================================== G: R9-3, R9-4
@test
def G01_rename_chains_creation_and_merge():
    """R9-3: the grant is bound to the creation time of the User record and dropped on rename. Attacks by sm2: rename the granted user through
    the desk rename dialog (update_document_title) and rename a never-granted cashier into the old id; merge-rename; write the creation
    time of a User; delete the granted user and recreate the id."""
    if not OWN_IS_MINE:
        R.not_tested("G01_rename_chains_creation_and_merge", "no TEST owner of this file: no grant can be made")
        return
    t = {}
    s = SS["sm2"]
    st, tx = req(s, "PUT", f"/api/resource/User/{U['ck']}", json={"creation": "2020-01-01 00:00:00"})
    cr = get_list("User", ["creation"], {"name": U["ck"]})[0]["creation"]
    info(f"D-R9-3 sm2 writes ck.creation: {st} -> {cr}")
    t["sm2 writes a User's creation time"] = "refused" if not str(cr).startswith("2020-01-01") else "WRITTEN"
    g0 = get_list(GRANT, ["name", "user", "user_creation"], {"name": U["gr"]})
    info(f"G01 grant of gr: {g0}")
    old, moved = U["gr"], f"r10.grmoved.{tag}@test.example"
    st, tx = meth(s, "frappe.model.rename_doc.update_document_title", doctype="User", docname=old, name=moved, title="TEST R10 gr", enqueue=0, merge=0, freeze=1)
    info(f"G01 sm2 renames gr through update_document_title: {st} {short(tx)[:140]}")
    time.sleep(5)
    t["gr renamed through the desk rename dialog"] = outcome(st, tx)
    t["grant rows of the old / new id after the rename"] = sorted(x["name"] for x in get_list(GRANT, ["name"], {"name": ["in", [old, moved]]}))
    st, tx = meth(s, "frappe.model.rename_doc.update_document_title", doctype="User", docname=U["ck"], name=old, title="TEST R10 ck", enqueue=0, merge=0, freeze=1)
    time.sleep(5)
    a = login_as(old)
    v = fig(a, PROF_A) if a else "refused:no session"
    info(f"G01 ck renamed to the old id {old}: {st}; signs in {a is not None}; branch total {v}")
    # D-046 WP3 (old -> new): the renames are the owner's alone, so they are refused, nothing is renamed, the grant stays and the id stays with the granted gr (old: grant dropped, the
    # never-granted ck held the id and saw nothing). Attack steps unchanged.
    t["nothing was renamed (WP3: the rename is the owner's alone)"] = not bool(get_list("User", ["name"], {"name": moved})) and bool(get_list("User", ["name"], {"name": U["ck"]}))
    t["the cashier now carrying the old id sees figures"] = "ANSWERED" if str(ans(v)).startswith("ANSWERED") else ans(v)
    # merge rename: the never-granted dem merged INTO a granted id (owner grants ck... the old id now held by ck, freshly)
    rq = req(OWN, "POST", f"/api/resource/{GRANT}", json={"doctype": GRANT, "user": old, "reason": f"TEST R10 G01 the owner grants the id {old} (now ck) {TAG}"})
    info(f"G01 owner grants {old}: {rq[0]}")
    st, tx = meth(s, "frappe.client.rename_doc", doctype="User", old_name=U["dem"], new_name=old, merge=1)
    info(f"G01 sm2 merges dem into the granted id {old}: {st} {short(tx)[:160]}")
    t["merge of another user into a granted id"] = outcome(st, tx)
    if st < 400:
        a = login_as(old)
        t["after the merge: the id's figures"] = ans(fig(a, PROF_A) if a else "refused:no session")
    st, tx = req(s, "DELETE", f"/api/resource/User/{old}")
    info(f"G01 sm2 deletes the granted id {old}: {st} {short(tx)[:160]}")
    t["delete of a granted user"] = outcome(st, tx)
    lg = audit_rows(reference_name=["in", [old, moved, U["ck"], U["dem"]]])
    info(f"G01 log rows: {[(x['event'], x['user'], (x['reason'] or '')[:50]) for x in lg][-8:]}")
    info(f"G01 {t}")
    want = {"sm2 writes a User's creation time": t["sm2 writes a User's creation time"], "gr renamed through the desk rename dialog": t["gr renamed through the desk rename dialog"],
            "grant rows of the old / new id after the rename": [old], "nothing was renamed (WP3: the rename is the owner's alone)": True, "the cashier now carrying the old id sees figures": "ANSWERED",
            "merge of another user into a granted id": t["merge of another user into a granted id"], "delete of a granted user": t["delete of a granted user"]}
    if "after the merge: the id's figures" in t:
        want["after the merge: the id's figures"] = t["after the merge: the id's figures"]
    R.check("G01_rename_chains_creation_and_merge", t, want)


@test
def G02_count_helpers_for_branch_users():
    """R9-4: other helpers that count (or list) the documents linked to a document the user can read: mg (BR4 branch manager, no shift) on the
    BR5 customer CUST5 (c5 sold to it twice) and on the item c5 sold."""
    t = {}
    s = SS["mg"]
    item = SOLD_ITEMS[INV["c5"][0]]
    st, tx = meth(s, "frappe.desk.form.linked_with.get", verb="GET", doctype="Customer", docname=CUST5)
    m = msg(tx) if st < 400 else None
    si = (m or {}).get("Sales Invoice") if isinstance(m, dict) else None
    info(f"G02 mg linked_with.get(Customer {CUST5}): {st} {short(tx)[:200]}")
    t["linked_with.get: Sales Invoice hidden_count of the other branch's customer"] = "refused" if st >= 400 else ((si or {}).get("hidden_count", 0), len((si or {}).get("docs") or []))
    st, tx = meth(s, "frappe.desk.form.linked_with.get_submitted_linked_docs", doctype="Customer", name=CUST5)
    m = msg(tx) if st < 400 else None
    names = [d.get("name") for d in ((m or {}).get("docs") or [])] if isinstance(m, dict) else []
    info(f"G02 mg get_submitted_linked_docs(Customer {CUST5}): {st} {short(tx)[:200]}")
    t["get_submitted_linked_docs: other branch's invoices listed"] = "refused" if st >= 400 else sorted(n for n in names if n in INV["c5"])
    st, tx = meth(s, "frappe.desk.form.linked_with.get_linked_docs_to_delete", doctype="Customer", name=CUST5)
    m = msg(tx) if st < 400 else None
    names = [d.get("name") for d in ((m or {}).get("docs") or [])] if isinstance(m, dict) else []
    info(f"G02 mg get_linked_docs_to_delete(Customer {CUST5}): {st} {short(tx)[:200]}")
    t["get_linked_docs_to_delete: other branch's invoices listed"] = "refused" if st >= 400 else sorted(n for n in names if n in INV["c5"])
    rows = get_list("Sales Invoice Item", ["parent"], {"item_code": item, "parenttype": "Sales Invoice"}, parent="Sales Invoice")
    parents = sorted({r["parent"] for r in rows})
    own = sorted(x["name"] for x in get_list("Sales Invoice", ["name", "pos_profile"], {"name": ["in", parents or ["-"]]}) if x["pos_profile"] in PROF_A)
    other = sorted(set(parents) - set(own))
    info(f"G02 item {item}: invoices with it {parents}; of mg's branch {own}; of other branches {other}")
    st, tx = meth(s, "frappe.desk.notifications.get_open_count", verb="GET", doctype="Item", name=item, items=["Sales Invoice"])
    m = msg(tx) if st < 400 else {}
    ent = [x for x in ((m or {}).get("count") or {}).get("external_links_found") or [] if x.get("doctype") == "Sales Invoice"]
    info(f"G02 mg get_open_count(Item {item}): {st} {short(tx)[:200]}")
    t["get_open_count on the item: Sales Invoice count beyond his branch"] = "refused" if st >= 400 else sum(x.get("count") or 0 for x in ent) - len(own)
    t["get_open_count on the item: other-branch invoice names"] = "refused" if st >= 400 else sorted(n for x in ent for n in (x.get("names") or []) if n in other)
    st, tx = meth(s, "frappe.client.get_list", doctype="Sales Invoice Item", parent="Sales Invoice", fields=["parent"], filters={"item_code": item})
    rows = msg(tx) if st < 400 else []
    t["Sales Invoice Item rows of that item: other-branch parents"] = "refused" if st >= 400 else sorted({r["parent"] for r in rows or []} & set(other))
    st, tx = meth(s, "frappe.desk.search.search_link", doctype="Sales Invoice", txt="", filters={"customer": CUST5})
    m = msg(tx) if st < 400 else []
    t["search_link Sales Invoice of that customer"] = "refused" if st >= 400 else len(m or [])
    info(f"G02 {t}")
    want = {"linked_with.get: Sales Invoice hidden_count of the other branch's customer": (0, 0) if not isinstance(t["linked_with.get: Sales Invoice hidden_count of the other branch's customer"], str) else "refused",
            "get_submitted_linked_docs: other branch's invoices listed": [] if not isinstance(t["get_submitted_linked_docs: other branch's invoices listed"], str) else "refused",
            "get_linked_docs_to_delete: other branch's invoices listed": [] if not isinstance(t["get_linked_docs_to_delete: other branch's invoices listed"], str) else "refused",
            "get_open_count on the item: Sales Invoice count beyond his branch": 0 if not isinstance(t["get_open_count on the item: Sales Invoice count beyond his branch"], str) else "refused",
            "get_open_count on the item: other-branch invoice names": [] if not isinstance(t["get_open_count on the item: other-branch invoice names"], str) else "refused",
            "Sales Invoice Item rows of that item: other-branch parents": [] if not isinstance(t["Sales Invoice Item rows of that item: other-branch parents"], str) else "refused",
            "search_link Sales Invoice of that customer": 0 if not isinstance(t["search_link Sales Invoice of that customer"], str) else "refused"}
    R.check("G02_count_helpers_for_branch_users", t, want)


# =============================================================== P: R9-6 exports / prints for the blind cashier
@test
def P01_export_and_print_variants_blind_cashier():
    """R9-6: download_template is refused when export_records is a data mode; Frappe exports data whenever export_records != 'blank_template'
    (None and '' included). Print rules key on form_dict.doctype; download_multi_pdf takes {doctype: [names]}; get_html_and_style takes doc."""
    t = {}
    s = SS["pc"]
    base = {"doctype": "Sales Invoice", "export_fields": {"Sales Invoice": ["name", "paid_amount"]}, "file_type": "CSV"}
    for label, extra in (("export_records omitted", {}), ("export_records empty", {"export_records": ""}), ("export_records 'all'", {"export_records": "all"}),
                         ("export_records 'Blank_Template '", {"export_records": "Blank_Template "})):
        st, tx = meth(s, "frappe.core.doctype.data_import.data_import.download_template", **dict(base, **extra))
        leak = st < 400 and any(i in tx for i in INV["pc"])
        info(f"P01 download_template {label}: {st} rows of his shift {sum(tx.count(i) for i in INV['pc'])} {short(tx)[:120]}")
        t[f"download_template, {label}"] = "refused" if st >= 400 else ("ANSWERED with his invoices and amounts" if leak else "answered, no rows")
    for label, fn in (("download_multi_pdf {doctype: [names]}", lambda: meth(s, "frappe.utils.print_format.download_multi_pdf", verb="GET", doctype={"POS Opening Entry": [SH["pc"]]}, name=[SH["pc"]])),
                      ("download_multi_pdf_async {doctype: [names]}", lambda: meth(s, "frappe.utils.print_format.download_multi_pdf_async", doctype={"POS Opening Entry": [SH["pc"]]}, name=[SH["pc"]])),
                      ("get_html_and_style doc + name", lambda: meth(s, "frappe.www.printview.get_html_and_style", doc="POS Opening Entry", name=SH["pc"])),
                      ("get_html_and_style doc as JSON", lambda: meth(s, "frappe.www.printview.get_html_and_style", doc={"doctype": "POS Opening Entry", "name": SH["pc"]})),
                      ("printview control", lambda: req(s, "GET", "/printview", params={"doctype": "POS Opening Entry", "name": SH["pc"]}))):
        st, tx = fn()
        info(f"P01 {label}: {st} {short(tx)[:140]}")
        t[label] = outcome(st, tx)
    info(f"P01 {t}")
    R.check("P01_export_and_print_variants_blind_cashier", t, {k: ("refused" if v != "answered, no rows" else v) for k, v in t.items()})


for fn in TESTS:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
for k, prof in (("pc", P10), ("c5", P5)):
    try:
        st, tx, b = api(SS[k], "close_shift", pos_profile=prof, counted={"Cash": 2000 + TOT[k]})
        info(f"cleanup: shift of {k} closed: {st} {(b or {}).get('differences')}")
    except Exception as e:  # noqa: BLE001
        info(f"cleanup: shift of {k}: {e}")
if OWNER0 is None:
    try:
        own = login_as(U["own"]) or SS["own"]
        info(f"cleanup: owner designation cleared: {put_settings(own, {'owner_account': None}, f'TEST review 10: the TEST owner designation is cleared after the run {TAG}')} "
             f"-> {settings('owner_account')}")
    except Exception as e:  # noqa: BLE001
        info(f"cleanup: owner designation: {e}")
R.finish("paris_review10.json")
