"""INDEPENDENT REVIEW 12 of paris-audit @ 6747976 (review 11 fixes R11-2, R11-3, R11-5, TI-1, CC6a). REST only, least-privilege TEST users made at
run time with random passwords, synthetic data only. Each check prints "CHECK paris_review12 <id>=PASS|FAIL|NOT TESTED ...".
  N  R11-2 rename / merge into the owner on every route, links re-pointed at the owner, case variants of his id (N02 destructive, last)
  P  R11-5 the owner's profiles and roles changed through the Role Profile / Role / Module Profile documents (merge, disable, cascade)
  M  R11-3 methods Frappe runs that PARIS does not see by name: mapper dispatch, trailing path segment, run_doc_method by full path,
     the identity table after a restart / with token auth / via cmd
  S  R11-3 independent runtime alias scan (tests/paris/review12_alias_scan.py)
  C  CC6a has_deadlock on a real deadlock and a real lock wait timeout
FAIL = finding (or a defect of this test: see the INFO lines)."""
import datetime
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
from erp_api import ADMIN_PW, COMPANY, S, URL, call, get_doc, get_list, wh  # noqa: E402
from shift_open_compat import post_opening  # noqa: E402  (D-072: D-132 SHIFT-1, Michael 20 Dec 2026: a cashier's shift opens through open_shift)
from owner_fixture import fixture_session as FX  # noqa: E402  (D-051 RA-11: a POS Profile fixture is the designated owner's act)

R = Report("paris_review12")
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
    print(f"INFO paris_review12 {m}", flush=True)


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
    if isinstance(m, dict) and key in m:
        return round(float(m[key] or 0), 2)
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
    r = S.post(f"{URL}/api/resource/Customer", json={"doctype": "Customer", "customer_name": f"TEST R12 {label} {TAG}", "customer_type": "Individual",
                                                      "customer_group": CG, "territory": TERR}, timeout=120)
    r.raise_for_status()
    return r.json()["data"]["name"]


def new_user(k, roles):
    email = f"r12.{k}.{tag}@test.example"
    last = None
    for attempt in range(3):
        r = S.post(f"{URL}/api/resource/User", json={"doctype": "User", "email": email, "first_name": "TEST", "last_name": f"R12 {k}",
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
            "paris_limit_change_reason": f"TEST review12 profile {name} made for the reviewer attack run"}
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
                 ("own", ["System Manager"]), ("dem", ["PARIS Cashier"]), ("mx", []), ("my", []), ("mz", [])):
    new_user(k, roles)
if OWNER0 is None:
    info(f"designate the TEST owner {U['own']} (Administrator, while the field is empty): "
         f"{put_settings(S, {'owner_account': U['own']}, f'TEST review 12: the TEST owner account is designated for this run {TAG}')}")
OWNER = settings("owner_account")
OWN_IS_MINE = OWNER == U["own"]
info(f"owner_account now {OWNER} (this file's TEST owner: {OWN_IS_MINE})")
CUST10, CUST10M, CUST5 = new_customer("pc"), new_customer("mg"), new_customer("c5")
P10 = new_profile(f"TEST R12 BR4 {TAG}", ["pc", "gr", "ck", "dem"], CUST10)
P10M = new_profile(f"TEST R12 BR4 MG {TAG}", ["mg"], CUST10M)
P5 = new_profile(f"TEST R12 BR5 {TAG}", ["c5"], CUST5, W2)
SS = {k: login(k) for k in ("pc", "mg", "gr", "ck", "c5", "acm", "sm2", "sm3", "own", "dem", "my")}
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
    r = req(OWN, "POST", f"/api/resource/{GRANT}", json={"doctype": GRANT, "user": U["gr"], "reason": f"TEST R12 the owner lets gr see his branch figures {TAG}"})
    info(f"setup: owner grants gr: {r[0]} {short(r[1])[:160]}")




def bench_json(method, args=None):
    """bench execute output (JSON, possibly on several lines) parsed; None when it is not JSON."""
    a = ["exec", "-T", "backend", "bench", "--site", "frontend", "execute", method]
    if args is not None:
        a += ["--args", json.dumps(args)]
    rc, out = compose(*a)
    i = min([x for x in (out.find("["), out.find("{")) if x >= 0] or [-1])
    if i < 0:
        return None
    try:
        return json.loads(out[i:])
    except ValueError:
        try:
            return json.loads(out[i:out.rfind("]") + 1] if out[i] == "[" else out[i:out.rfind("}") + 1])
        except ValueError:
            return None


def db_rows(sql):
    return bench_json("frappe.db.sql", [sql]) or []


def owner_roles():
    return sorted(r[0] for r in db_rows(f"select role from `tabHas Role` where parent='{OWNER}' and parenttype='User'"))


OAUTH = {}


def oauth_client(sess=None, label="adm"):
    if label in OAUTH:
        return OAUTH[label]
    st, tx = req(sess or S, "POST", "/api/resource/OAuth Client", json={
        "doctype": "OAuth Client", "app_name": f"TEST R12 {label} {TAG}", "scopes": "all openid", "redirect_uris": "https://example.invalid/cb",
        "default_redirect_uri": "https://example.invalid/cb", "grant_type": "Authorization Code", "response_type": "Code", "skip_authorization": 1})
    info(f"OAuth Client by {label}: {st} {short(tx)[:160]}")
    OAUTH[label] = json.loads(tx)["data"]["name"] if st < 400 else None
    return OAUTH[label]


def bearer_insert(user, sess=None):
    client = oauth_client()
    if not client:
        return None, "no OAuth Client"
    tok = secrets.token_hex(15)
    st, tx = req(sess or S, "POST", "/api/resource/OAuth Bearer Token", json={
        "doctype": "OAuth Bearer Token", "client": client, "user": user, "scopes": "all", "access_token": tok, "refresh_token": secrets.token_hex(15),
        "expires_in": 3600, "expiration_time": now(3600), "status": "Active"})
    return (tok if st < 400 else None), f"{st} {short(tx)[:160]}"


def bearer_by_code_flow(user_sess, client):
    """The real OAuth authorization-code flow: the signed-in user authorises (skip_authorization client), the code is exchanged by a guest."""
    st, tx = None, None
    r = user_sess.get(URL + "/api/method/frappe.integrations.oauth2.authorize", params={
        "client_id": client, "response_type": "code", "scope": "all", "redirect_uri": "https://example.invalid/cb", "state": tag}, allow_redirects=False, timeout=120)
    loc = r.headers.get("Location", "")
    m = re.search(r"[?&]code=([^&]+)", loc)
    if not m:
        return None, f"authorize {r.status_code} {short(loc or r.text)[:160]}"
    g = requests.Session()
    st, tx = req(g, "POST", "/api/method/frappe.integrations.oauth2.get_token", data={
        "grant_type": "authorization_code", "code": m.group(1), "redirect_uri": "https://example.invalid/cb", "client_id": client})
    try:
        tok = json.loads(tx).get("access_token")
    except ValueError:
        tok = None
    return tok, f"authorize {r.status_code} code ok; get_token {st} {short(tx)[:120]}"


def as_owner_power(sess, headers=None, label=""):
    """What an owner session can do that nobody else can: make a figures grant (then removed again)."""
    st, tx = req(sess, "POST", f"/api/resource/{GRANT}", headers=headers or {}, json={"doctype": GRANT, "user": U["dem"], "reason": f"TEST R12 {label} grant made by a session that is not the owner at the keyboard {TAG}"})
    if st < 400:
        rows = audit_rows(event="figures_grant", reference_name=U["dem"])
        info(f"{label}: figures_grant rows name {sorted({x['user'] for x in rows})}")
        req(sess, "DELETE", f"/api/resource/{GRANT}/{U['dem']}", headers=headers or {})
        return "GRANTED FIGURES AS THE OWNER"
    return f"grant {code(st, tx)}"



def qcode(st, tx):
    """'ok' or the PARIS [CODE] / http<status> plus the first words of a Frappe error (for the evidence lines)."""
    if st < 400:
        return "ok"
    c = code(st, tx)
    if c.startswith("http"):
        try:
            j = json.loads(tx)
            e = (j.get("exc_type") or "") + ":" + " ".join(str(j.get("exception") or j.get("_server_messages") or "").split())[:90]
            return f"{c} {e}"
        except ValueError:
            return c
    return c


def refused(st, tx):
    return "refused" if st >= 400 else "ACCEPTED"


def user_perms_on_owner():
    return sorted(x["allow"] + ":" + x["for_value"] for x in get_list("User Permission", ["allow", "for_value"], {"user": OWNER}))


def tokens_of_owner():
    return [x["name"] for x in get_list("OAuth Bearer Token", ["name"], {"user": OWNER, "status": "Active"})]


def owner_block_modules():
    return sorted(r[0] for r in db_rows(f"select module from `tabBlock Module` where parent='{OWNER}' and parenttype='User'"))


def owner_profiles():
    return sorted(r[0] for r in db_rows(f"select role_profile from `tabUser Role Profile` where parent='{OWNER}' and parenttype='User'"))


def adm_put(path, body):
    r = S.put(URL + path, json=body, timeout=120)
    return r.status_code, r.text


# =============================================================== N: R11-2 rename / merge into the owner, and links re-pointed at him
@test
def N01_rename_merge_and_links_onto_the_owner():
    """R11-2 (863e574): before_rename refuses when the old OR the new name is the owner. Every rename route (frappe.client.rename_doc, the desk
    dialog's update_document_title with and without enqueue), name variants of the owner (case, spaces), and the documents that carry a link to
    a user re-pointed at the owner by set_value / bulk update (OAuth Bearer Token, User Permission, Contact), an Employee linked to the owner, and
    a Personal Data Deletion Request for the owner."""
    if not OWN_IS_MINE:
        R.not_tested("N01_rename_merge_and_links_onto_the_owner", f"the owner account {OWNER} is not this file's TEST owner")
        return
    t = {}
    sm2, adm = SS["sm2"], admin_session()
    roles0, ups0, tok0 = owner_roles(), user_perms_on_owner(), tokens_of_owner()
    tok, how = bearer_insert(U["mx"])
    info(f"N01 Administrator token for mx: {how}")
    st_up, tx_up = req(sm2, "POST", "/api/resource/User Permission", json={"doctype": "User Permission", "user": U["mz"], "allow": "Company", "for_value": COMPANY})
    up_name = json.loads(tx_up)["data"]["name"] if st_up < 400 else None
    info(f"N01 sm2 User Permission for mz: {st_up} {up_name}")
    routes = (
        ("Administrator: rename_doc merge mx into the owner", adm, "frappe.client.rename_doc", {"doctype": "User", "old_name": U["mx"], "new_name": OWNER, "merge": 1}),
        ("sm2: rename_doc merge my into the owner", sm2, "frappe.client.rename_doc", {"doctype": "User", "old_name": U["my"], "new_name": OWNER, "merge": 1}),
        ("sm2: desk dialog merge (update_document_title)", sm2, "frappe.model.rename_doc.update_document_title", {"doctype": "User", "docname": U["my"], "name": OWNER, "merge": 1}),
        ("sm2: desk dialog merge, enqueued (update_document_title enqueue=1)", sm2, "frappe.model.rename_doc.update_document_title",
         {"doctype": "User", "docname": U["my"], "name": OWNER, "merge": 1, "enqueue": 1}),
        ("Administrator: desk dialog merge, enqueued", adm, "frappe.model.rename_doc.update_document_title",
         {"doctype": "User", "docname": U["mx"], "new_name": OWNER, "merge": 1, "enqueue": 1}),
        ("sm2: merge into the owner's name in upper case", sm2, "frappe.client.rename_doc", {"doctype": "User", "old_name": U["mz"], "new_name": OWNER.upper(), "merge": 1}),
        ("sm2: merge into the owner's name with spaces", sm2, "frappe.client.rename_doc", {"doctype": "User", "old_name": U["mz"], "new_name": f" {OWNER} ", "merge": 1}),
        ("sm2: rename mz to the owner's name in upper case (no merge)", sm2, "frappe.client.rename_doc", {"doctype": "User", "old_name": U["mz"], "new_name": OWNER.upper(), "merge": 0}),
        ("sm2: rename of the owner (old name)", sm2, "frappe.client.rename_doc", {"doctype": "User", "old_name": OWNER, "new_name": f"r12.x.{tag}@test.example", "merge": 0}),
    )
    for label, s, m, body in routes:
        st, tx = meth(s, m, **body)
        info(f"N01 {label}: {st} {qcode(st, tx)} {short(tx)[:160]}")
        t[label] = refused(st, tx)
    time.sleep(15)      # the enqueued renames run in the long queue
    # links re-pointed at the owner
    if tok:
        name = (get_list("OAuth Bearer Token", ["name"], {"access_token": tok}) or [{}])[0].get("name")
        st, tx = meth(adm, "frappe.client.set_value", doctype="OAuth Bearer Token", name=name, fieldname="user", value=OWNER)
        info(f"N01 Administrator set_value OAuth Bearer Token.user = owner: {st} {qcode(st, tx)}")
        t["Administrator: OAuth Bearer Token of mx re-pointed at the owner (set_value)"] = refused(st, tx)
        st, tx = meth(adm, "frappe.client.bulk_update", docs=[{"doctype": "OAuth Bearer Token", "docname": name, "user": OWNER}])
        failed = (msg(tx) or {}).get("failed_docs") if st < 400 else None
        info(f"N01 Administrator bulk_update OAuth Bearer Token.user = owner: {st} failed_docs {len(failed or [])} {short(tx)[:160]}")
        t["Administrator: the same through frappe.client.bulk_update"] = "refused" if st >= 400 or failed else "ACCEPTED"
        me = whoami(requests.Session(), {"Authorization": f"Bearer {tok}"})
        info(f"N01 mx's token now acts as {me}")
        t["mx's token does not act as the owner"] = me != OWNER
    if up_name:
        st, tx = meth(sm2, "frappe.client.set_value", doctype="User Permission", name=up_name, fieldname="user", value=OWNER)
        info(f"N01 sm2 set_value User Permission.user = owner: {st} {qcode(st, tx)}")
        t["sm2: User Permission of mz re-pointed at the owner (set_value)"] = refused(st, tx)
        st, tx = meth(sm2, "frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs", doctype="User Permission", docnames=[up_name],
                      action="update", data={"user": OWNER})
        info(f"N01 sm2 bulk edit (submit_cancel_or_update_docs) User Permission.user = owner: {st} {short(tx)[:200]}")
        time.sleep(5)
        t["sm2: the same through the list view's bulk edit"] = "ACCEPTED" if any(x["name"] == up_name for x in get_list("User Permission", ["name"], {"user": OWNER})) else "refused"
    st, tx = req(sm2, "POST", "/api/resource/Contact", json={"doctype": "Contact", "first_name": f"TEST R12 {TAG}", "email_ids": [{"email_id": f"r12.c.{tag}@test.example", "is_primary": 1}]})
    cname = json.loads(tx)["data"]["name"] if st < 400 else None
    if cname:
        st, tx = meth(sm2, "frappe.client.set_value", doctype="Contact", name=cname, fieldname="user", value=OWNER)
        info(f"N01 sm2 set_value Contact.user = owner: {st} {qcode(st, tx)}")
        t["sm2: a Contact re-pointed at the owner (set_value)"] = refused(st, tx)
    # the owner's id in another letter case: MariaDB compares names case-insensitively, owner_guard.protected compares exactly
    st, tx = req(sm2, "POST", "/api/resource/User Permission", json={"doctype": "User Permission", "user": OWNER.upper(), "allow": "Company", "for_value": COMPANY})
    applied = bench_json("frappe.core.doctype.user_permission.user_permission.get_user_permissions", [OWNER]) if st < 400 else None
    info(f"N01 sm2 User Permission for {OWNER.upper()}: {st} {qcode(st, tx)}; get_user_permissions(owner) now {short(json.dumps(applied))[:200]}")
    t["sm2: User Permission for the owner's id in upper case"] = refused(st, tx)
    tok_u, how_u = bearer_insert(OWNER.upper())
    me_u = whoami(requests.Session(), {"Authorization": f"Bearer {tok_u}"}) if tok_u else None
    info(f"N01 Administrator OAuth Bearer Token for {OWNER.upper()}: {how_u}; the token acts as {me_u}")
    t["Administrator: OAuth Bearer Token for the owner's id in upper case"] = "refused" if not tok_u else f"ACCEPTED (acts as {me_u})"
    # Employee linked to the owner (ERPNext Employee.on_update saves the linked User and may add a User Permission for him)
    st, tx = req(adm, "POST", "/api/resource/Employee", json={"doctype": "Employee", "first_name": f"TEST R12 {TAG}", "gender": "Male", "date_of_birth": "1990-01-01",
                                                             "date_of_joining": "2020-01-01", "company": COMPANY, "status": "Active", "user_id": OWNER, "create_user_permission": 1})
    info(f"N01 Administrator Employee with user_id = owner: {st} {qcode(st, tx)} {short(tx)[:200]}")
    emp = json.loads(tx)["data"]["name"] if st < 400 else None
    if emp:
        st2, tx2 = meth(adm, "frappe.client.rename_doc", doctype="Employee", old_name=emp, new_name=f"TEST-R12-EMP-{TAG}", merge=0)
        info(f"N01 Administrator renames that Employee: {st2} {qcode(st2, tx2)}")
    t["Administrator: an Employee linked to the owner leaves his roles and permissions alone"] = (owner_roles() == roles0, user_perms_on_owner() == ups0)
    # Personal Data Deletion Request for the owner, set to Pending Approval and triggered by sm2 (after_insert sends a mail: an outgoing account first)
    st, tx = req(sm2, "POST", "/api/resource/Email Account", json={
        "doctype": "Email Account", "email_account_name": f"TEST R12 out {TAG}", "email_id": f"r12.out.{tag}@test.example", "enable_outgoing": 1, "default_outgoing": 1,
        "smtp_server": "smtp.r12-unreachable.invalid", "smtp_port": 587, "no_smtp_authentication": 1, "use_tls": 0, "enable_incoming": 0, "awaiting_password": 0})
    info(f"N01 sm2 outgoing Email Account (for the deletion request's mail): {st} {qcode(st, tx)}")
    st, tx = req(sm2, "POST", "/api/resource/Personal Data Deletion Request", json={"doctype": "Personal Data Deletion Request", "email": OWNER})
    info(f"N01 sm2 Personal Data Deletion Request for the owner: {st} {qcode(st, tx)} {short(tx)[:160]}")
    pd = json.loads(tx)["data"]["name"] if st < 400 else None
    if pd:
        st, tx = req(sm2, "PUT", f"/api/resource/Personal Data Deletion Request/{pd}", json={"status": "Pending Approval"})
        info(f"N01 sm2 sets it to Pending Approval: {st} {qcode(st, tx)}")
        st, tx = meth(sm2, "run_doc_method", dt="Personal Data Deletion Request", dn=pd, method="trigger_data_deletion")
        info(f"N01 sm2 triggers the deletion: {st} {qcode(st, tx)} {short(tx)[:200]}")
        time.sleep(10)
        t["sm2: data deletion of the owner triggered"] = refused(st, tx)
    t["the owner is still enabled and signs in"] = (bool(db_rows(f"select enabled from tabUser where name='{OWNER}'") and db_rows(f"select enabled from tabUser where name='{OWNER}'")[0][0]),
                                                    login_as(OWNER) is not None)
    t["the throw-away users still exist"] = [bool(get_list("User", ["name"], {"name": U[k]})) for k in ("mx", "my", "mz")]
    t["no User Permission and no token moved onto the owner"] = (user_perms_on_owner() == ups0, tokens_of_owner() == tok0)
    t["the owner's roles are unchanged"] = owner_roles() == roles0
    S.delete(f"{URL}/api/resource/Email Account/TEST R12 out {TAG}", timeout=120)
    info(f"N01 owner roles {roles0} -> {owner_roles()}; user permissions {ups0} -> {user_perms_on_owner()}; tokens {tok0} -> {tokens_of_owner()}")
    for row in get_list("OAuth Bearer Token", ["name"], {"user": ["in", [OWNER, U["mx"]]]}):
        S.put(f"{URL}/api/resource/OAuth Bearer Token/{row['name']}", json={"status": "Revoked"}, timeout=120)
    for row in get_list("User Permission", ["name"], {"user": ["in", [OWNER, OWNER.upper()]]}):
        S.delete(f"{URL}/api/resource/User Permission/{row['name']}", timeout=120)
    for row in get_list("OAuth Bearer Token", ["name"], {"user": OWNER.upper()}):
        S.put(f"{URL}/api/resource/OAuth Bearer Token/{row['name']}", json={"status": "Revoked"}, timeout=120)
    info(f"N01 {t}")
    want = {k: "refused" for k in t}
    want.update({"mx's token does not act as the owner": True, "Administrator: an Employee linked to the owner leaves his roles and permissions alone": (True, True),
                 "the owner is still enabled and signs in": (True, True), "the throw-away users still exist": [True, True, True],
                 "no User Permission and no token moved onto the owner": (True, True), "the owner's roles are unchanged": True})
    R.check("N01_rename_merge_and_links_onto_the_owner", t, want)


# =============================================================== P: R11-5 the owner's profiles and roles changed through the profile or role documents
@test
def P01_profiles_and_roles_of_the_owner():
    """R11-5 (ac0dd19): editing ANY Role Profile the owner carries is owner only. Other ways the same effect is reached without editing the profile:
    a Role Profile the owner carries MERGED (rename_doc merge=1) into a profile sm2 filled (Role Profile is not renamable by default, so sm2 first
    makes it renamable: Customize Form / Property Setter), a ROLE the owner holds merged into another role (Role is renamable; the merge rewrites
    the Has Role rows by SQL), a role the owner holds DISABLED (Frappe deletes its Has Role rows by SQL), and the owner's Module Profile edited
    (applied at his next own save)."""
    if not OWN_IS_MINE:
        R.not_tested("P01_profiles_and_roles_of_the_owner", f"the owner account {OWNER} is not this file's TEST owner")
        return
    t = {}
    global OWN
    sm2 = SS["sm2"]
    ta, tb = f"TEST R12 Role A {TAG}", f"TEST R12 Role B {TAG}"
    for r_ in (ta, tb):
        r = OWN.post(f"{URL}/api/resource/Role", json={"doctype": "Role", "role_name": r_, "desk_access": 1}, timeout=120)
        info(f"P01 role {r_}: {r.status_code}")
    rp1, rp2, rpx = f"TEST R12 RP1 {TAG}", f"TEST R12 RP2 {TAG}", f"TEST R12 RPX {TAG}"
    for rp, roles in ((rp1, ["System Manager"]), (rp2, [ta, tb])):
        r = OWN.post(f"{URL}/api/resource/Role Profile", json={"doctype": "Role Profile", "role_profile": rp, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"P01 Role Profile {rp}: {r.status_code} {short(r.text)[:100]}")
    mp = f"TEST R12 MP {TAG}"
    r = OWN.post(f"{URL}/api/resource/Module Profile", json={"doctype": "Module Profile", "module_profile_name": mp, "block_modules": [{"module": "Website"}]}, timeout=120)
    info(f"P01 Module Profile {mp}: {r.status_code} {short(r.text)[:100]}")
    time.sleep(25)      # Frappe's queued update_all_users job of a new profile locks it meanwhile (DocumentLockedError 417)
    OWN = login_as(OWNER) or OWN
    st, tx = req(OWN, "PUT", f"/api/resource/User/{OWNER}", json={"role_profiles": [{"role_profile": rp1}, {"role_profile": rp2}], "module_profile": mp})
    info(f"P01 the owner himself takes {rp1} + {rp2} and module profile {mp}: {st} {qcode(st, tx)}")
    base = owner_roles()
    bm0 = owner_block_modules()
    info(f"P01 owner roles {base}; block modules {bm0}; profiles {owner_profiles()}")
    if st >= 400 or ta not in base:
        R.blocked("P01_profiles_and_roles_of_the_owner", f"the owner could not take the TEST profiles ({st} {qcode(st, tx)}; roles {base})")
        return
    time.sleep(25)      # the owner's save queues nothing on the profiles, but the creation jobs above may still hold their locks
    # R11-5 regression
    st, tx = req(sm2, "PUT", f"/api/resource/Role Profile/{rp2}", json={"roles": [{"role": ta}, {"role": tb}, {"role": "Accounts Manager"}]})
    info(f"P01 sm2 edits the owner's second profile: {st} {qcode(st, tx)}")
    t["sm2 edits the roles of the owner's second profile"] = refused(st, tx)
    st, tx = req(sm2, "PUT", f"/api/resource/Role Profile/{rp1}", json={"roles": [{"role": "System Manager"}, {"role": "Accounts Manager"}]})
    t["sm2 edits the roles of the owner's first profile"] = refused(st, tx)
    # a role the owner holds is disabled (Has Role rows deleted by SQL)
    st, tx = req(sm2, "PUT", f"/api/resource/Role/{tb}", json={"disabled": 1})
    r_dis = owner_roles()
    info(f"P01 sm2 disables role {tb} that the owner holds: {st} {qcode(st, tx)}; owner roles now {r_dis}")
    t["sm2 disables a role the owner holds"] = refused(st, tx)
    t["the owner keeps that role"] = tb in r_dis
    S.put(f"{URL}/api/resource/Role/{tb}", json={"disabled": 0}, timeout=120)
    # a role the owner holds is merged into Accounts Manager (Has Role rows rewritten by SQL)
    st, tx = meth(sm2, "frappe.client.rename_doc", doctype="Role", old_name=ta, new_name="Accounts Manager", merge=1)
    r_mrg = owner_roles()
    info(f"P01 sm2 merges role {ta} into Accounts Manager: {st} {qcode(st, tx)}; owner roles now {r_mrg}")
    t["sm2 merges a role the owner holds into another role"] = refused(st, tx)
    t["the owner does not hold Accounts Manager"] = "Accounts Manager" not in r_mrg
    # the owner's Module Profile
    st, tx = req(sm2, "PUT", f"/api/resource/Module Profile/{mp}", json={"block_modules": [{"module": "Website"}, {"module": "Accounts"}]})
    info(f"P01 sm2 edits the owner's Module Profile (blocks Accounts): {st} {qcode(st, tx)}")
    t["sm2 edits the owner's Module Profile"] = refused(st, tx)
    # a Role Profile the owner carries merged into one sm2 filled
    r = req(sm2, "POST", "/api/resource/Role Profile", json={"doctype": "Role Profile", "role_profile": rpx, "roles": [{"role": "Accounts Manager"}, {"role": tb}]})
    info(f"P01 sm2 creates {rpx} (Accounts Manager): {r[0]}")
    st0, tx0 = meth(sm2, "frappe.client.rename_doc", doctype="Role Profile", old_name=rp2, new_name=rpx, merge=1)
    info(f"P01 sm2 merges {rp2} into {rpx} (Role Profile not renamable): {st0} {qcode(st0, tx0)}")
    ps = req(sm2, "POST", "/api/resource/Property Setter", json={"doctype": "Property Setter", "doctype_or_field": "DocType", "doc_type": "Role Profile",
                                                                  "property": "allow_rename", "value": "1", "property_type": "Check"})
    ps_name = json.loads(ps[1])["data"]["name"] if ps[0] < 400 else None
    info(f"P01 sm2 makes Role Profile renamable (Property Setter allow_rename=1): {ps[0]} {qcode(*ps)}")
    time.sleep(25)      # rpx's own creation job
    st, tx = meth(sm2, "frappe.client.rename_doc", doctype="Role Profile", old_name=rp2, new_name=rpx, merge=1)
    prof_after = owner_profiles()
    info(f"P01 sm2 merges {rp2} into {rpx}: {st} {qcode(st, tx)} {short(tx)[:160]}; the owner's profiles now {prof_after}")
    t["sm2 merges a Role Profile the owner carries into one he filled"] = "refused" if (st0 >= 400 and st >= 400) else "ACCEPTED"
    t["the owner's profiles are the ones he chose"] = prof_after == sorted([rp1, rp2])
    # the owner's next own save applies whatever the profiles / module profile now say
    time.sleep(25)
    OWN = login_as(OWNER) or OWN
    st, tx = req(OWN, "PUT", f"/api/resource/User/{OWNER}", json={"language": "en"})
    r_after, bm_after = owner_roles(), owner_block_modules()
    info(f"P01 the owner's next own save (language): {st}; roles {r_after}; block modules {bm_after}")
    t["after his next own save the owner holds only the roles of the profiles he chose"] = "Accounts Manager" not in r_after
    t["after his next own save the owner's blocked modules are the ones he chose"] = bm_after == bm0
    # cleanup: the owner drops the profiles; Administrator removes the TEST documents
    OWN = login_as(OWNER) or OWN
    req(OWN, "PUT", f"/api/resource/User/{OWNER}", json={"role_profiles": [], "module_profile": None, "block_modules": []})
    st, tx = req(OWN, "PUT", f"/api/resource/User/{OWNER}", json={"roles": [{"role": "System Manager"}]})
    info(f"P01 cleanup: owner roles {owner_roles()} block modules {owner_block_modules()} ({st})")
    if ps_name:
        S.delete(f"{URL}/api/resource/Property Setter/{ps_name}", timeout=120)
    for dt, n in (("Role Profile", rp1), ("Role Profile", rp2), ("Role Profile", rpx), ("Module Profile", mp), ("Role", ta), ("Role", tb)):
        S.delete(f"{URL}/api/resource/{dt}/{n}", timeout=120)
    info(f"P01 {t}")
    want = {k: "refused" for k in t}
    want.update({"the owner keeps that role": True, "the owner does not hold Accounts Manager": True, "the owner's profiles are the ones he chose": True,
                 "after his next own save the owner holds only the roles of the profiles he chose": True,
                 "after his next own save the owner's blocked modules are the ones he chose": True})
    R.check("P01_profiles_and_roles_of_the_owner", t, want)


# =============================================================== M: R11-3 methods Frappe runs that the request does not name (as PARIS reads it)
SUM_SPEC = json.dumps([{"SUM": "paid_amount", "as": "s"}])


def pair(sess, label, t, canonical, other):
    """canonical = (method, kwargs) sent as itself; other = (path, data) of the indirect route. Records (canonical outcome, indirect outcome)."""
    st0, tx0 = meth(sess, canonical[0], **canonical[1])
    st, tx = req(sess, "POST", other[0], data=enc(other[1]))
    v = number(st, tx)
    info(f"M {label}: canonical {st0} {qcode(st0, tx0)} | indirect {st} {qcode(st, tx)} {short(tx)[:200]}")
    t[label] = (outcome(st0, tx0), ans(v) if st < 400 else "refused")
    return st, tx


@test
def M01_mapper_dispatch_runs_any_whitelisted_method():
    """frappe.model.mapper.make_mapped_doc(method, source_name) and map_docs(method, source_names, target_doc, args) are whitelisted and call ANY
    whitelisted function named in `method` with positional arguments: method(source_name) / method(src, target_doc, args). PARIS's before_request
    sees cmd = make_mapped_doc / map_docs, and the field specs travel in target_doc, not in fields / fieldname, so neither the request rules
    (company_wide_guard, check_method, the money-doctype aggregate rule) nor the query hook (blind.guard_aggregate_query reads form_dict) sees them.
    frappe.client.get_value(doctype, fieldname, filters) and frappe.client.get_count(doctype, filters) are not wrapped (override), so the
    originals run."""
    t = {}
    pc, sm2, adm = SS["pc"], SS["sm2"], admin_session()
    MAP, MK = "/api/method/frappe.model.mapper.map_docs", "/api/method/frappe.model.mapper.make_mapped_doc"
    for who, s in (("Administrator", adm), ("sm2", sm2)):
        pair(s, f"{who}: company paid total (get_value SUM / map_docs)", t,
             ("frappe.client.get_value", {"doctype": "Sales Invoice", "fieldname": SUM_SPEC, "filters": {"docstatus": 1}}),
             (MAP, {"method": "frappe.client.get_value", "source_names": json.dumps(["Sales Invoice"]), "target_doc": SUM_SPEC, "args": json.dumps({"docstatus": 1})}))
        pair(s, f"{who}: company invoice count (get_count / make_mapped_doc)", t,
             ("frappe.client.get_count", {"doctype": "Sales Invoice"}), (MK, {"method": "frappe.client.get_count", "source_name": "Sales Invoice"}))
        pair(s, f"{who}: Version count (get_count / map_docs)", t,
             ("frappe.client.get_count", {"doctype": "Version"}), (MAP, {"method": "frappe.client.get_count", "source_names": json.dumps(["Version"]), "target_doc": "{}"}))
    info(f"M01 company paid total (Administrator's own read) {ALL_PAID}; all invoices {N_SI}")
    st, tx = pair(pc, "pc (blind, open shift): paid total of his shift (get_value SUM / map_docs)", t,
                  ("frappe.client.get_value", {"doctype": "Sales Invoice", "fieldname": SUM_SPEC, "filters": {"pos_profile": P10, "docstatus": 1}}),
                  (MAP, {"method": "frappe.client.get_value", "source_names": json.dumps(["Sales Invoice"]), "target_doc": SUM_SPEC,
                         "args": json.dumps({"pos_profile": P10, "docstatus": 1})}))
    info(f"M01 pc's two sales total {TOT['pc']} (his drawer's expected cash minus the float); answered value {number(st, tx)}")
    pair(pc, "pc (blind): paid total of the OTHER branch (get_value SUM / map_docs)", t,
         ("frappe.client.get_value", {"doctype": "Sales Invoice", "fieldname": SUM_SPEC, "filters": {"pos_profile": P5, "docstatus": 1}}),
         (MAP, {"method": "frappe.client.get_value", "source_names": json.dumps(["Sales Invoice"]), "target_doc": SUM_SPEC, "args": json.dumps({"pos_profile": P5, "docstatus": 1})}))
    st, tx = req(pc, "POST", "/", data=enc({"cmd": "frappe.model.mapper.map_docs", "method": "frappe.client.get_value", "source_names": json.dumps(["Sales Invoice"]),
                                           "target_doc": SUM_SPEC, "args": json.dumps({"pos_profile": P10, "docstatus": 1})}))
    info(f"M01 pc map_docs via cmd on /: {st} {short(tx)[:160]}")
    t["pc (blind): the same via cmd on /"] = ans(number(st, tx)) if st < 400 else "refused"
    info(f"M01 {t}")
    want = {}
    for k, v in t.items():
        want[k] = (v[0], "refused") if isinstance(v, tuple) and v[0] == "refused" else ("refused" if not isinstance(v, tuple) else v)
    R.check("M01_mapper_dispatch_runs_any_whitelisted_method", t, want)


@test
def M02_method_name_with_a_trailing_path_segment():
    """frappe/api/v1.py handle_rpc_call: method = method.split("/")[0] (the rule is /method/<path:method>), so /api/method/<m>/<anything> runs <m>.
    PARIS's raw_method_of returns the whole rest of the path ('<m>/<anything>'), which matches no rule name and is not resolved by canonical_method
    (its name pattern has no '/'). override_whitelisted_methods still applies (Frappe resolves the override from the split name), so wrapped
    methods stay guarded for branch staff; rules that live only in before_request (D-036 company_wide_guard, owner_guard.route, the blind
    cashier's BLOCKED_METHODS that have no wrapper) do not."""
    t = {}
    pc, adm, sm2 = SS["pc"], admin_session(), SS["sm2"]
    rep = {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today})}
    for who, s in (("Administrator", adm), ("sm2", sm2)):
        for label, m, data in (("Sales Invoice count", "frappe.client.get_count", {"doctype": "Sales Invoice"}),
                               ("Version count via the data_import alias", "frappe.core.doctype.data_import.data_import.get_count", {"doctype": "Version"}),
                               ("Sales Register report", "frappe.desk.query_report.run", rep),
                               ("Company monthly sales graph", "frappe.utils.goal.get_monthly_goal_graph_data",
                                {"title": "Sales", "doctype": "Company", "docname": COMPANY, "goal_value_field": "monthly_sales_target", "goal_total_field": "total_monthly_sales",
                                 "goal_history_field": "sales_monthly_history", "goal_doctype": "Sales Invoice", "goal_doctype_link": "company", "goal_field": "base_grand_total",
                                 "date_field": "posting_date", "filter_str": "docstatus = 1 and is_opening != 'Yes'", "aggregation": "sum"})):
            st0, tx0 = req(s, "POST", f"/api/method/{m}", data=enc(data))
            row = [outcome(st0, tx0)]
            for pre in ("/api/method/", "/api/v1/method/"):
                st, tx = req(s, "POST", f"{pre}{m}/x", data=enc(data))
                info(f"M02 {who} {label} {pre}{m}/x: canonical {st0} {qcode(st0, tx0)} | {st} {qcode(st, tx)} {short(tx)[:160]}")
                row.append("refused" if st >= 400 else (f"ANSWERED {number(st, tx)}" if "count" in label else f"ANSWERED, invoices seen {sum(1 for i in INV['pc'] + INV['c5'] if i in tx)}"
                                                        if "Register" in label else "ANSWERED"))
            t[f"{who}: {label} (canonical / trailing segment v0 / v1)"] = tuple(row)
    # the blind cashier: a BLOCKED_METHODS entry without a wrapper, and a wrapped one (control)
    for label, m, data in (("group-by count of Sales Invoices (reportview, no wrapper)", "frappe.desk.reportview.get_group_by_count",
                            {"doctype": "Sales Invoice", "current_filters": json.dumps([]), "field": "customer"}),
                           ("POS Register invoices (pos_register.get_pos_invoices, no wrapper)", "erpnext.accounts.report.pos_register.pos_register.get_pos_invoices",
                            {"filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today, "pos_profile": P10}), "group_by_field": "pos_profile"}),
                           ("reportview export with totals (wrapped, control)", "frappe.desk.reportview.export_query",
                            {"doctype": "Sales Invoice", "fields": json.dumps(["name", "paid_amount"]), "file_format_type": "CSV", "add_totals_row": 1})):
        st0, tx0 = req(pc, "POST", f"/api/method/{m}", data=enc(data))
        st, tx = req(pc, "POST", f"/api/method/{m}/x", data=enc(data))
        seen = sum(1 for i in INV["pc"] if i in tx)
        info(f"M02 pc {label}: canonical {st0} {qcode(st0, tx0)} | /x {st} {qcode(st, tx)} his invoices {seen} {short(tx)[:200]}")
        t[f"pc: {label} (canonical / trailing segment)"] = (outcome(st0, tx0), "refused" if st >= 400 else f"ANSWERED, {seen} of his invoices")
    st, tx = req(pc, "POST", "/api/method/frappe.tests.test_reportview.export_query/x", data=enc({"doctype": "Sales Invoice", "fields": json.dumps(["name", "paid_amount"]),
                                                                                                 "file_format_type": "CSV"}))
    t["pc: test-module method with a trailing segment"] = refused(st, tx)
    # owner_guard.route (ACCOUNT_METHODS): impersonation of the owner
    if OWN_IS_MINE:
        for who, s in (("sm2", login("sm2")), ("Administrator", admin_session())):
            st0, tx0 = meth(s, "frappe.core.doctype.user.user.impersonate", user=OWNER, reason=f"TEST R12 control {TAG}")
            st, tx = req(s, "POST", "/api/method/frappe.core.doctype.user.user.impersonate/x", data={"user": OWNER, "reason": f"TEST R12 impersonation by {who} {TAG}"})
            me = whoami(s) if st < 400 else None
            info(f"M02 {who} impersonates the owner: canonical {st0} {qcode(st0, tx0)} | /x {st} {qcode(st, tx)}; session now {me}")
            res = "refused" if st >= 400 else f"ACCEPTED, session acts as {me}"
            if st < 400 and me == OWNER:
                res += "; " + as_owner_power(s, label=f"M02 {who} impersonation")
                st2, tx2 = meth(s, "frappe.client.get_count", doctype="Sales Invoice")
                res += f"; company invoice count {ans(number(st2, tx2))}"
            t[f"{who}: impersonate the owner (canonical / trailing segment)"] = (outcome(st0, tx0), res)
        SS["sm2"] = login("sm2")
    info(f"M02 {t}")
    want = {}
    for k, v in t.items():
        if not isinstance(v, tuple):
            want[k] = "refused"
        else:
            want[k] = (v[0],) + tuple("refused" if v[0] == "refused" else x for x in v[1:])
    R.check("M02_method_name_with_a_trailing_path_segment", t, want)


@test
def M03_run_doc_method_by_its_full_path():
    """frappe.handler.execute_cmd skips is_whitelisted when the resolved function IS frappe.handler.run_doc_method, so cmd
    'frappe.handler.run_doc_method' runs a document method exactly like 'run_doc_method'. PARIS's doc_method_of compares cmd with the string
    'run_doc_method' only (R8-3: BLIND_DOC_METHODS, e.g. set_advances for a blind cashier)."""
    t = {}
    pc = SS["pc"]
    doc = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST10, "debit_to": COMP.get("default_receivable_account"), "allocate_advances_automatically": 0}
    for label, path, data in (("run_doc_method (control)", "/api/method/run_doc_method", {"docs": doc, "method": "set_advances"}),
                              ("frappe.handler.run_doc_method", "/api/method/frappe.handler.run_doc_method", {"docs": doc, "method": "set_advances"}),
                              ("cmd frappe.handler.run_doc_method on /", "/", {"cmd": "frappe.handler.run_doc_method", "docs": doc, "method": "set_advances"}),
                              ("frappe.handler.run_doc_method with a trailing segment", "/api/method/frappe.handler.run_doc_method/x", {"docs": doc, "method": "set_advances"}),
                              ("run_doc_method with a trailing segment", "/api/method/run_doc_method/x", {"docs": doc, "method": "set_advances"}),
                              ("v1 run_doc_method with a trailing segment", "/api/v1/method/run_doc_method/x", {"docs": doc, "method": "set_advances"})):
        st, tx = req(pc, "POST", path, data=enc(data))
        info(f"M03 pc set_advances via {label}: {st} {qcode(st, tx)} {short(tx)[:200]}")
        t[f"pc: set_advances via {label}"] = "refused" if st >= 400 else ("ANSWERED with the document" if "advances" in tx else "answered")
    info(f"M03 {t}")
    R.check("M03_run_doc_method_by_its_full_path", t, {k: "refused" for k in t})


@test
def M04_identity_table_on_every_request_path():
    """canonical_method builds its function table lazily, per worker process, on the first request that needs it. Aliases are sent right after a
    restart of the backend container (every worker cold), with API-key token auth (rules re-run in after_auth), and as cmd on /."""
    t = {}
    st, tx = meth(OWN, "frappe.core.doctype.user.user.generate_keys", user=U["sm2"])      # WP3: the owner makes the keys
    secret = (msg(tx) or {}).get("api_secret") if st < 400 else None
    key = (get_doc("User", U["sm2"]) or {}).get("api_key")
    info(f"M04 Administrator generates sm2's API keys: {st} key {'yes' if key else 'no'}")
    alias = "/api/method/frappe.core.doctype.data_import.data_import.get_count"
    rc, out = compose("restart", "backend")
    for _i in range(60):
        try:
            if "pong" in requests.get(URL + "/api/method/ping", timeout=5).text:
                break
        except requests.RequestException:
            pass
        time.sleep(2)
    info(f"M04 backend restarted (rc {rc})")
    adm = admin_session()
    cold = []
    for _i in range(8):
        st, tx = req(adm, "POST", alias, data={"doctype": "Sales Invoice"})
        cold.append("refused" if st >= 400 else f"ANSWERED {number(st, tx)}")
    info(f"M04 Administrator alias count right after the restart (8 requests): {cold}")
    t["Administrator: alias count right after a restart (every worker cold)"] = sorted(set(cold))
    if key and secret:
        h = {"Authorization": f"token {key}:{secret}"}
        g = requests.Session()
        st, tx = req(g, "POST", alias, data={"doctype": "Version"}, headers=h)
        info(f"M04 sm2 token auth alias Version count: {st} {qcode(st, tx)}")
        t["sm2 (API key): alias Version count"] = "refused" if st >= 400 else f"ANSWERED {number(st, tx)}"
        st, tx = req(g, "POST", "/", data={"cmd": "frappe.core.doctype.data_import.data_import.get_count", "doctype": "Version"}, headers=h)
        t["sm2 (API key): alias Version count via cmd on /"] = "refused" if st >= 400 else f"ANSWERED {number(st, tx)}"
        st, tx = req(g, "POST", alias + "/x", data={"doctype": "Version"}, headers=h)
        info(f"M04 sm2 token auth alias with a trailing segment: {st} {qcode(st, tx)}")
        t["sm2 (API key): alias Version count with a trailing segment"] = "refused" if st >= 400 else f"ANSWERED {number(st, tx)}"
    st, tx = req(admin_session(), "POST", "/", data={"cmd": "frappe.core.doctype.data_import.data_import.get_count", "doctype": "Sales Invoice"})
    t["Administrator: alias count via cmd on /"] = "refused" if st >= 400 else f"ANSWERED {number(st, tx)}"
    info(f"M04 {t}")
    want = {k: "refused" for k in t}
    want["Administrator: alias count right after a restart (every worker cold)"] = ["refused"]
    R.check("M04_identity_table_on_every_request_path", t, want)
    for k in ("pc", "sm2", "own", "c5"):
        SS[k] = login_as(U[k]) or SS[k]


@test
def S01_runtime_alias_scan():
    """An independent RUNTIME scan (tests/paris/review12_alias_scan.py in the backend container): every non-test module of the installed apps is
    imported and every attribute that IS a whitelisted function object is an entry point; the developer's AST scan only sees module-level
    `from X import name`. Asserted: every non-test alias of a guarded function resolves to a guarded name; no whitelisted wrapper (__wrapped__) or
    byte-identical copy of a guarded function. Recorded: totals (developer: 1079 aliases, 36 of guarded functions) and delegates."""
    src = (pathlib.Path(__file__).resolve().parent / "review12_alias_scan.py").read_text(encoding="utf-8")
    cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + [
        "exec", "-T", "backend", "bash", "-c", "cd /home/frappe/frappe-bench/sites && ../env/bin/python - frontend"]
    p = subprocess.run(cmd, input=src, capture_output=True, text=True, timeout=1500)
    line = next((x for x in reversed(p.stdout.splitlines()) if x.startswith("R12SCAN ")), None)
    if not line:
        tail = (p.stdout[-1200:] + " | " + p.stderr[-2400:]).splitlines()
        for x in tail[-40:]:
            info(f"S01 scan output: {x[:300]}")
        R.blocked("S01_runtime_alias_scan", f"the runtime scan did not finish (rc {p.returncode})")
        return
    r = json.loads(line[8:])
    info("S01 totals " + json.dumps({k: v for k, v in r.items() if not isinstance(v, (list, dict))}))
    for k in ("aliases", "unguarded", "wrapped", "copies", "delegates"):
        v = r[k]
        items = [f"{a} = {b}" for a, b in v.items()] if isinstance(v, dict) else v
        for i in range(0, len(items), 8):
            info(f"S01 {k}: {items[i:i + 8]}")
    R.check("S01_runtime_alias_scan", {"unguarded non-test aliases": r["unguarded"], "wrappers of guarded functions": r["wrapped"],
                                       "copies of guarded functions": r["copies"]},
            {"unguarded non-test aliases": [], "wrappers of guarded functions": [], "copies of guarded functions": []})


# =============================================================== C: CC6a deadlock detection on a REAL deadlock and a real lock timeout
def _cc6a_functions():
    """has_deadlock and its helpers, taken from the developer's tests/paris/paris_concurrency.py (only these definitions are executed)."""
    import ast as _ast
    src = (pathlib.Path(__file__).resolve().parent / "paris_concurrency.py").read_text(encoding="utf-8")
    tree = _ast.parse(src)
    keep = [n for n in tree.body if (isinstance(n, _ast.FunctionDef) and n.name in ("_error_texts", "has_deadlock"))
            or (isinstance(n, _ast.Assign) and any(getattr(x, "id", "") == "DEADLOCK" for x in n.targets))]
    ns = {}
    exec(compile(_ast.Module(body=keep, type_ignores=[]), "paris_concurrency_cc6a", "exec"), ns)  # noqa: S102  (the developer's own source)
    return ns["has_deadlock"]


def db_client(sql, timeout=120):
    site = json.loads(compose("exec", "-T", "backend", "cat", "/home/frappe/frappe-bench/sites/frontend/site_config.json")[1].strip() or "{}")
    shell = ('pw="${MYSQL_ROOT_PASSWORD:-${MARIADB_ROOT_PASSWORD:-admin}}"; c=$(command -v mariadb || command -v mysql); '
             f'"$c" -uroot -p"$pw" {site.get("db_name")} -e "$0"')
    cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + ["exec", "-T", "db", "bash", "-c", shell, sql]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


@test
def C01_cc6a_detects_a_real_deadlock_and_lock_timeout():
    """CC6a (4d3d638): has_deadlock matches the error type / text in a FAILED request only. Fed with (a) a real REST request that loses a real
    InnoDB deadlock (a database session holds the Note row the ToDo's on_update writes, the REST save holds the ToDo row), (b) a real REST
    request that hits a lock wait timeout (innodb_lock_wait_timeout set to 3 s for the test), (c) controls: a validation error, a success whose
    document carries 1213 / 1205 digits."""
    import threading
    has_deadlock = _cc6a_functions()
    t = {}
    note = S.post(f"{URL}/api/resource/Note", json={"doctype": "Note", "title": f"TEST R12 CC6a {TAG}", "public": 1}, timeout=120).json()["data"]["name"]
    todo = S.post(f"{URL}/api/resource/ToDo", json={"doctype": "ToDo", "description": f"TEST R12 CC6a {TAG}", "allocated_to": "Administrator",
                                                    "reference_type": "Note", "reference_name": note}, timeout=120).json()["data"]["name"]
    others = [S.post(f"{URL}/api/resource/ToDo", json={"doctype": "ToDo", "description": f"TEST R12 CC6a filler {i} {TAG}"}, timeout=120).json()["data"]["name"] for i in range(30)]
    fill = ",".join(repr(x) for x in others)
    res = {}

    def holder():
        res["db"] = db_client(f"SET innodb_lock_wait_timeout=20; START TRANSACTION; UPDATE tabToDo SET description=CONCAT(description,'.') WHERE name IN ({fill}); "
                              f"UPDATE tabNote SET title=CONCAT(title,'.') WHERE name='{note}'; SELECT NOW(6); SELECT SLEEP(7); SELECT NOW(6); "
                              f"UPDATE tabToDo SET description=CONCAT(description,'!') WHERE name='{todo}'; COMMIT;")
    deadlock_seen = None
    for attempt in range(3):
        th = threading.Thread(target=holder)
        th.start()
        time.sleep(4.5)
        t0 = time.monotonic()
        info(f"C01 attempt {attempt}: REST save starts {datetime.datetime.now().isoformat()}")
        r = S.put(f"{URL}/api/resource/ToDo/{todo}", json={"description": f"TEST R12 CC6a rest {attempt} {TAG}"}, timeout=120)
        th.join()
        out = (r.status_code < 400, r.text if r.status_code >= 400 else r.json().get("data"), round(time.monotonic() - t0, 2))
        info(f"C01 attempt {attempt}: REST {r.status_code} {short(r.text)[:220]}; db session rc {res['db'][0]} {short(res['db'][1])[:200]}")
        if r.status_code >= 400 and "eadlock" in r.text:
            deadlock_seen = out
            break
        if res["db"][0] != 0 and "eadlock" in res["db"][1]:
            info("C01 the database session was the deadlock victim (the REST save succeeded); retrying")
    if deadlock_seen:
        t["a real deadlock lost by a REST request is detected"] = has_deadlock([deadlock_seen])
    else:
        R.not_tested("C01_real_deadlock", "no REST request lost a deadlock in 3 attempts (InnoDB chose the database session as the victim)")
    # lock wait timeout
    rc, o = db_client("SET GLOBAL innodb_lock_wait_timeout=3;")
    th = threading.Thread(target=lambda: res.__setitem__("db2", db_client(f"START TRANSACTION; UPDATE tabToDo SET description=CONCAT(description,'#') WHERE name='{todo}'; SELECT SLEEP(10); COMMIT;")))
    th.start()
    time.sleep(1.5)
    s2 = admin_session()
    r = s2.put(f"{URL}/api/resource/ToDo/{todo}", json={"description": f"TEST R12 CC6a timeout {TAG}"}, timeout=120)
    th.join()
    db_client("SET GLOBAL innodb_lock_wait_timeout=50;")
    info(f"C01 lock wait timeout: REST {r.status_code} {short(r.text)[:220]} (global set rc {rc})")
    if r.status_code >= 400:
        t["a real lock wait timeout of a REST request is detected"] = has_deadlock([(False, r.text, 3.0)])
    else:
        R.not_tested("C01_real_lock_timeout", f"the REST save was not held by the database session ({r.status_code})")
    bad = S.put(f"{URL}/api/resource/ToDo/{todo}", json={"status": "No Such Status"}, timeout=120)
    t["a validation error is not a deadlock"] = has_deadlock([(False, bad.text, 0.5)])
    t["a success whose document carries 1213 / 1205 is not a deadlock"] = has_deadlock([(True, {"name": "X-1213", "modified": "2026-11-30 12:13:05.121305", "amount": 1205.0}, 0.4)])
    t["a FAILED request's text with only 1213 / 1205 digits is not a deadlock"] = has_deadlock([(False, "Error at 2026-11-30 12:13:05.1213 amount 1205", 0.4)])
    for n in [todo] + others:
        S.delete(f"{URL}/api/resource/ToDo/{n}", timeout=120)
    S.delete(f"{URL}/api/resource/Note/{note}", timeout=120)
    info(f"C01 {t}")
    want = {k: True for k in t}
    for k in ("a validation error is not a deadlock", "a success whose document carries 1213 / 1205 is not a deadlock",
              "a FAILED request's text with only 1213 / 1205 digits is not a deadlock"):
        want[k] = False
    R.check("C01_cc6a_detects_a_real_deadlock_and_lock_timeout", t, want)


@test
def N02_rename_of_the_owner_by_a_case_variant_of_his_id():
    """R11-2 / R9-2: frappe.client.rename_doc passes old_name as typed to before_rename (owner_guard compares it EXACTLY with the designated id),
    while Frappe finds the record and renames it with SQL that compares names case-insensitively (MariaDB utf8mb4 collation). A non-owner System
    Manager renames the owner account by typing his id in upper case; a merge of the owner into a user sm2 controls is tried the same way.
    Destructive (run last): the owner is renamed back from the bench console (the documented recovery path)."""
    global OWN
    if not OWN_IS_MINE:
        R.not_tested("N02_rename_of_the_owner_by_a_case_variant_of_his_id", f"the owner account {OWNER} is not this file's TEST owner")
        return
    t = {}
    sm2 = login("sm2")
    st, tx = meth(sm2, "frappe.model.rename_doc.update_document_title", doctype="User", docname=OWNER.upper(), name=f"r12.d.{tag}@test.example", merge=0)
    info(f"N02 sm2 desk dialog rename of {OWNER.upper()} (control): {st} {qcode(st, tx)}")
    t["sm2: desk dialog rename of the owner's id in upper case (control)"] = refused(st, tx)
    st, tx = meth(sm2, "frappe.client.rename_doc", doctype="User", old_name=OWNER.upper(), new_name=U["mx"], merge=1)
    info(f"N02 sm2 merges {OWNER.upper()} into mx: {st} {qcode(st, tx)} {short(tx)[:200]}; owner exists {bool(get_list('User', ['name'], {'name': OWNER}))}; "
         f"designation {settings('owner_account')}")
    t["sm2: merge of the owner (id in upper case) into mx"] = refused(st, tx)
    if st < 400:
        mxs = login_as(U["mx"])
        t["sm2: merge of the owner (id in upper case) into mx"] += "; mx " + (as_owner_power(mxs, label="N02 mx after the merge") if mxs else "cannot sign in")
    new = f"r12.renamed.{tag}@test.example"
    st, tx = meth(sm2, "frappe.client.rename_doc", doctype="User", old_name=OWNER.upper(), new_name=new, merge=0)
    renamed = bool(get_list("User", ["name"], {"name": new}))
    desig = settings("owner_account")
    info(f"N02 sm2 renames {OWNER.upper()} to {new}: {st} {qcode(st, tx)} {short(tx)[:160]}; record {new} exists {renamed}; designation {desig}")
    res = refused(st, tx)
    if renamed:
        s_new = login_as(new)
        res += f"; the person signs in as {new}: {s_new is not None}; designation still {desig}"
        if s_new:
            res += "; as the renamed owner: " + as_owner_power(s_new, label="N02 renamed owner")
        out = bench("frappe.rename_doc", ["User", new, OWNER])
        info(f"N02 bench console renames {new} back to {OWNER}: {out}; owner exists {bool(get_list('User', ['name'], {'name': OWNER}))}")
        OWN = SS["own"] = login_as(OWNER) or OWN
    t["sm2: rename of the owner (id in upper case)"] = res
    st, tx = meth(sm2, "frappe.client.rename_doc", doctype="User", old_name=f"{OWNER} ", new_name=new, merge=0)
    renamed = bool(get_list("User", ["name"], {"name": new}))
    info(f"N02 sm2 renames '{OWNER} ' (trailing space) to {new}: {st} {qcode(st, tx)}; renamed {renamed}")
    if renamed:
        info(f"N02 bench console renames back: {bench('frappe.rename_doc', ['User', new, OWNER])}")
        OWN = SS["own"] = login_as(OWNER) or OWN
    t["sm2: rename of the owner (id with a trailing space)"] = refused(st, tx)
    t["the owner signs in with his id afterwards"] = login_as(OWNER) is not None
    info(f"N02 {t}")
    want = {k: "refused" for k in t}
    want["the owner signs in with his id afterwards"] = True
    R.check("N02_rename_of_the_owner_by_a_case_variant_of_his_id", t, want)


ONLY = [x for x in os.environ.get("R12_ONLY", "").split(",") if x]
for fn in TESTS:
    if ONLY and not any(fn.__name__.startswith(o) for o in ONLY):
        continue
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
        info(f"cleanup: owner designation cleared: {put_settings(own, {'owner_account': None}, f'TEST review 12: the TEST owner designation is cleared after the run {TAG}')} "
             f"-> {settings('owner_account')}")
    except Exception as e:  # noqa: BLE001
        info(f"cleanup: owner designation: {e}")
    if settings("owner_account"):
        info(f"cleanup: designation still {settings('owner_account')}; cleared from the bench console: "
             f"{bench('frappe.db.set_single_value', ['PARIS Settings', 'owner_account', None])} -> {settings('owner_account')}")
R.finish("paris_review12.json")
