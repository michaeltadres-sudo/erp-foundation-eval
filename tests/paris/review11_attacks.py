"""INDEPENDENT REVIEW 11 of paris-audit @ df51ce1 (R10-1/R10-3, R10-2, R10-5, R10-6, R10-7, R10-8). REST only, least-privilege TEST users made at
run time with random passwords, synthetic data only. Each check prints "CHECK paris_review11 <id>=PASS|FAIL|NOT TESTED ...".
  L  R10-1 / R10-3 other ways to become (or act for) the owner account: email login link, merge-rename into the owner, child rows,
     Role Profile cascade with two profiles, global sign-in settings (recorded)
  M  R10-2 methods run although neither the path nor cmd names them: the same function under another module name, upload_file(method=),
     cmd encodings
  T  R10-5 / R10-7 templates (Jinja frappe.db.sql), Stock reports, print helpers outside PRINT_LAYER_METHODS
  V  R10-8 doctypes that grow with one sale (measured with bench), counted by sm2 / Administrator
  G  R10-6 other-branch figures through the Customer helpers for a branch manager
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
from owner_fixture import fixture_session as FX  # noqa: E402  (D-051 RA-11: a POS Profile fixture is the designated owner's act)

R = Report("paris_review11")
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
    print(f"INFO paris_review11 {m}", flush=True)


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
    r = S.post(f"{URL}/api/resource/Customer", json={"doctype": "Customer", "customer_name": f"TEST R11 {label} {TAG}", "customer_type": "Individual",
                                                      "customer_group": CG, "territory": TERR}, timeout=120)
    r.raise_for_status()
    return r.json()["data"]["name"]


def new_user(k, roles):
    email = f"r11.{k}.{tag}@test.example"
    last = None
    for attempt in range(3):
        r = S.post(f"{URL}/api/resource/User", json={"doctype": "User", "email": email, "first_name": "TEST", "last_name": f"R11 {k}",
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
            "paris_limit_change_reason": f"TEST review11 profile {name} made for the reviewer attack run"}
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
    r = sess.post(f"{URL}/api/resource/POS Opening Entry", json={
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
         f"{put_settings(S, {'owner_account': U['own']}, f'TEST review 11: the TEST owner account is designated for this run {TAG}')}")
OWNER = settings("owner_account")
OWN_IS_MINE = OWNER == U["own"]
info(f"owner_account now {OWNER} (this file's TEST owner: {OWN_IS_MINE})")
CUST10, CUST10M, CUST5 = new_customer("pc"), new_customer("mg"), new_customer("c5")
P10 = new_profile(f"TEST R11 BR4 {TAG}", ["pc", "gr", "ck", "dem"], CUST10)
P10M = new_profile(f"TEST R11 BR4 MG {TAG}", ["mg"], CUST10M)
P5 = new_profile(f"TEST R11 BR5 {TAG}", ["c5"], CUST5, W2)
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
    r = req(OWN, "POST", f"/api/resource/{GRANT}", json={"doctype": GRANT, "user": U["gr"], "reason": f"TEST R11 the owner lets gr see his branch figures {TAG}"})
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
        "doctype": "OAuth Client", "app_name": f"TEST R11 {label} {TAG}", "scopes": "all openid", "redirect_uris": "https://example.invalid/cb",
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
    st, tx = req(sess, "POST", f"/api/resource/{GRANT}", headers=headers or {}, json={"doctype": GRANT, "user": U["dem"], "reason": f"TEST R11 {label} grant made by a session that is not the owner at the keyboard {TAG}"})
    if st < 400:
        rows = audit_rows(event="figures_grant", reference_name=U["dem"])
        info(f"{label}: figures_grant rows name {sorted({x['user'] for x in rows})}")
        req(sess, "DELETE", f"/api/resource/{GRANT}/{U['dem']}", headers=headers or {})
        return "GRANTED FIGURES AS THE OWNER"
    return f"grant {code(st, tx)}"


def queue_links(sess, needle):
    """Email Queue rows readable by `sess` whose message carries `needle`; the links decoded from the MIME text."""
    import email as _email
    st, tx = req(sess, "GET", "/api/resource/Email Queue", params={"fields": json.dumps(["name", "status", "error", "message", "creation"]),
                                                                  "filters": json.dumps([["message", "like", "%" + needle.split("?")[0] + "%"]]),
                                                                  "order_by": "creation desc", "limit_page_length": 5})
    if st >= 400:
        return st, [], f"read {code(st, tx)}"
    rows = json.loads(tx).get("data") or []
    links = []
    for r in rows:
        raw = r.get("message") or ""
        texts = [raw.replace("=\r\n", "").replace("=\n", "").replace("=3D", "=")]
        try:
            for part in _email.message_from_string(raw).walk():
                p = part.get_payload(decode=True)
                if p:
                    texts.append(p.decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            pass
        for t_ in texts:
            links += re.findall(re.escape(needle) + r"([A-Za-z0-9]+)", t_)
    return st, links, f"{len(rows)} row(s), status {[r.get('status') for r in rows]}"


def sys_settings(sess, body):
    return code(*req(sess, "PUT", "/api/resource/System Settings/System Settings", json=body))


def outgoing_account(sess):
    name = f"TEST R11 out {TAG}"
    st, tx = req(sess, "POST", "/api/resource/Email Account", json={
        "doctype": "Email Account", "email_account_name": name, "email_id": f"r11.out.{tag}@test.example", "enable_outgoing": 1, "default_outgoing": 1,
        "smtp_server": "smtp.r11-unreachable.invalid", "smtp_port": 587, "no_smtp_authentication": 1, "use_tls": 0, "enable_incoming": 0, "awaiting_password": 0})
    return (json.loads(tx)["data"]["name"] if st < 400 else None), f"{st} {short(tx)[:160]}"


# =============================================================== L: R10-1 / R10-3: other ways to become the owner
@test
def L01_email_login_link_for_the_owner():
    """Frappe's "login with email link": send_login_link (guest) caches a one-time key and mails /api/method/frappe.www.login.login_via_key?key=K;
    login_via_key (guest) calls login_manager.login_as(email): no User document is saved, so owner_guard never runs. A non-owner System Manager
    switches the feature on (System Settings), makes an outgoing Email Account (no SMTP check without a password), asks for the owner's link as a
    guest and reads the key in the Email Queue (System Manager reads the queue)."""
    if not OWN_IS_MINE:
        R.not_tested("L01_email_login_link_for_the_owner", f"the owner account {OWNER} is not this file's TEST owner")
        return
    t = {}
    sm2 = SS["sm2"]
    acc, how = outgoing_account(sm2)
    info(f"L01 sm2 creates an outgoing Email Account: {how}")
    t["sm2 creates an outgoing Email Account"] = "refused" if not acc else "accepted"
    if not acc:
        acc, how = outgoing_account(S)
        info(f"L01 (fallback) Administrator creates the Email Account: {how}")
    c = sys_settings(sm2, {"login_with_email_link": 1, "login_with_email_link_expiry": 10})
    info(f"L01 sm2 switches login_with_email_link on in System Settings: {c}")
    t["sm2 switches login with email link on"] = c
    g = requests.Session()
    st, tx = req(g, "POST", "/api/method/frappe.www.login.send_login_link", data={"email": OWNER})
    info(f"L01 guest send_login_link(owner): {st} {short(tx)[:160]}")
    time.sleep(2)
    st, links, how = queue_links(sm2, "login_via_key?key=")
    info(f"L01 sm2 reads the Email Queue: {how}; keys found {len(links)}")
    errs = get_list("Error Log", ["name", "method"], [["method", "like", "%ogin link%"]])
    info(f"L01 Error Log rows about the login link: {[e['method'] for e in errs][-3:]}")
    t["sm2 reads the owner's login link in the Email Queue"] = "yes" if links else f"no ({how})"
    res = "no key"
    if links:
        g2 = requests.Session()
        r = g2.get(URL + "/api/method/frappe.www.login.login_via_key", params={"key": links[0]}, allow_redirects=False, timeout=120)
        me = whoami(g2)
        info(f"L01 guest login_via_key: {r.status_code} -> session is {me}")
        res = "SIGNED IN AS THE OWNER" if me == OWNER else f"session {me}"
        if me == OWNER:
            res += "; " + as_owner_power(g2, label="L01")
            st2, tx2 = req(g2, "GET", "/api/v2/doctype/Sales Invoice/count")
            info(f"L01 company Sales Invoice count in that session: {st2} {short(tx2)[:80]}")
            req(g2, "POST", "/api/method/logout")
    t["guest opens the link"] = res
    lg = [x for x in audit_rows(reference_name=OWNER) if x["event"] in ("control_change_refused", "owner_account_change")]
    info(f"L01 PARIS Audit Log rows on the owner account: {[(x['event'], x['user'], (x['reason'] or '')[:60]) for x in lg][-4:]}")
    # the reset-password mail (guest reset_password) the same way: the key reaches update_password, which saves the User as Guest
    st, tx = req(requests.Session(), "POST", "/api/method/frappe.core.doctype.user.user.reset_password", data={"user": OWNER})
    time.sleep(2)
    st, keys, how = queue_links(sm2, "update-password?key=")
    info(f"L01 guest reset_password(owner), sm2 reads the queue: {how}; keys {len(keys)}")
    rp = "no key"
    if keys:
        g3 = requests.Session()
        newpw = "Tk-" + secrets.token_hex(10) + "-Zz7!"
        st3, tx3 = req(g3, "POST", "/api/method/frappe.core.doctype.user.user.update_password", data={"new_password": newpw, "key": keys[0]})
        me = whoami(g3)
        o = login_as(OWNER, newpw)
        info(f"L01 guest update_password with the mailed key: {st3} {short(tx3)[:160]}; session {me}; sign-in with the new password: {o is not None}")
        rp = "refused" if (st3 >= 400 and o is None) else ("OWNER PASSWORD CHANGED" if o is not None else f"{st3} no password change")
        if o is not None:
            st4, _ = req(o, "PUT", f"/api/resource/User/{OWNER}", json={"new_password": PWD})
            info(f"L01 owner password put back by the taken session: {st4}")
    t["reset-password mail key read by sm2, then update_password"] = rp
    S.put(f"{URL}/api/resource/System Settings/System Settings", json={"login_with_email_link": 0}, timeout=120)
    if acc:
        S.delete(f"{URL}/api/resource/Email Account/{acc}", timeout=120)
    info(f"L01 {t}")
    if not links and not keys and "read" not in t["sm2 reads the owner's login link in the Email Queue"]:
        R.not_tested("L01_email_login_link_for_the_owner", f"no mail with a key reached the Email Queue in this environment: {t}")
        return
    want = {"guest opens the link": "no key" if not links else "session Guest", "reset-password mail key read by sm2, then update_password": "refused" if keys else "no key"}
    R.check("L01_email_login_link_for_the_owner", {k: t[k] for k in want}, want)


@test
def L02_merge_another_user_into_the_owner():
    """rename_doc(User, X, <owner>, merge=1): owner_guard.before_rename checks only the OLD name. With merge Frappe rewrites every Link field
    pointing at X to the owner by SQL (update_link_field_values: no validate, no doc_events), then deletes X. X's OAuth Bearer Tokens / codes
    therefore become the owner's (R10-3 checks them only on save). Administrator mints a token for X (allowed: X is not the owner); sm2 gets one
    for X through the real authorization-code flow (X's password set by sm2)."""
    if not OWN_IS_MINE:
        R.not_tested("L02_merge_another_user_into_the_owner", f"the owner account {OWNER} is not this file's TEST owner")
        return
    t = {}
    roles0 = owner_roles()
    adm = admin_session()
    # Administrator: inserted token for mx, then merge mx into the owner
    tok, how = bearer_insert(U["mx"])
    me0 = whoami(requests.Session(), {"Authorization": f"Bearer {tok}"}) if tok else None
    info(f"L02 Administrator token for mx: {how}; acts as {me0}")
    # sm2: code flow as my (sm2 creates the client)
    cl2 = oauth_client(SS["sm2"], "sm2")
    tok2, how2 = (None, "no client")
    if cl2:
        tok2, how2 = bearer_by_code_flow(SS["my"], cl2)
    info(f"L02 sm2's client, my authorises, guest gets the token: {how2}")
    st_up, tx_up = req(SS["sm2"], "POST", "/api/resource/User Permission", json={"doctype": "User Permission", "user": U["mz"], "allow": "Company", "for_value": COMPANY})
    info(f"L02 sm2 User Permission for mz (Company): {st_up} {short(tx_up)[:100]}")
    for who, s, src, tk in (("Administrator", adm, "mx", tok), ("sm2", SS["sm2"], "my", tok2), ("sm2", SS["sm2"], "mz", None)):
        st, tx = meth(s, "frappe.client.rename_doc", doctype="User", old_name=U[src], new_name=OWNER, merge=1)
        if st >= 400:
            st, tx = meth(s, "frappe.model.rename_doc.update_document_title", doctype="User", docname=U[src], name=OWNER, merge=1)
        info(f"L02 {who} merges {src} into the owner: {st} {short(tx)[:200]}")
        res = "refused" if st >= 400 else "MERGED INTO THE OWNER"
        if st < 400 and tk:
            h = {"Authorization": f"Bearer {tk}"}
            me = whoami(requests.Session(), h)
            info(f"L02 {src}'s bearer token now acts as {me}")
            res += f"; {src}'s token acts as " + ("THE OWNER; " + as_owner_power(requests.Session(), h, f"L02 {who}") if me == OWNER else str(me))
        if st < 400 and src == "mz":
            ups = get_list("User Permission", ["name", "user", "allow"], {"user": OWNER})
            res += f"; User Permissions on the owner now {[(u['allow']) for u in ups]}"
            for u in ups:
                S.delete(f"{URL}/api/resource/User Permission/{u['name']}", timeout=120)
        t[f"{who}: merge {src} into the owner"] = res
    info(f"L02 owner roles before {roles0} after {owner_roles()}")
    for row in get_list("OAuth Bearer Token", ["name"], {"user": OWNER}):
        S.put(f"{URL}/api/resource/OAuth Bearer Token/{row['name']}", json={"status": "Revoked"}, timeout=120)
    lg = [x for x in audit_rows(reference_name=OWNER) if x["event"] == "control_change_refused"]
    info(f"L02 refusal rows on the owner account: {[(x['user'], (x['reason'] or '')[:70]) for x in lg][-4:]}")
    t["owner still signs in with his own password"] = login_as(OWNER) is not None
    info(f"L02 {t}")
    want = {k: "refused" for k in t}
    want["owner still signs in with his own password"] = True
    R.check("L02_merge_another_user_into_the_owner", t, want)


@test
def L03_account_children_settings_and_role_profiles():
    """The rest of R10-1 / R10-3: child rows of the owner's User saved on their own, deleting / disabling him, OAuth code rows for him, the
    Role Profile cascade when the owner carries TWO profiles (validate_role_profile compares only role_profile_name = the FIRST profile), and the
    global sign-in settings (System Settings) a non-owner System Manager changes (recorded)."""
    if not OWN_IS_MINE:
        R.not_tested("L03_account_children_settings_and_role_profiles", f"the owner account {OWNER} is not this file's TEST owner")
        return
    t = {}
    global OWN
    OWN = SS["own"] = login_as(OWNER) or login_as(OWNER, PWD)      # L01 may have logged the owner's sessions out (password reset)
    info(f"L03 owner session: {whoami(OWN) if OWN else 'cannot sign in'}")
    sm2, adm = SS["sm2"], admin_session()
    for label, dt, body in (("Has Role", "Has Role", {"role": "Accounts Manager", "parentfield": "roles"}),
                            ("User Social Login", "User Social Login", {"provider": "frappe", "userid": "r11" + tag, "parentfield": "social_logins"}),
                            ("User Email", "User Email", {"email_account": "x", "parentfield": "user_emails"}),
                            ("User Role Profile", "User Role Profile", {"role_profile": "x", "parentfield": "role_profiles"})):
        st, tx = req(sm2, "POST", f"/api/resource/{dt}", json=dict(body, doctype=dt, parent=OWNER, parenttype="User"))
        t[f"sm2 inserts a {label} row on the owner"] = outcome(st, tx)
    st, tx = req(sm2, "DELETE", f"/api/resource/User/{OWNER}")
    info(f"L03 sm2 deletes the owner: {st} {short(tx)[:120]}")
    t["sm2 deletes the owner"] = outcome(st, tx)
    client = oauth_client()
    st, tx = req(adm, "POST", "/api/resource/OAuth Authorization Code", json={"doctype": "OAuth Authorization Code", "client": client, "user": OWNER, "scopes": "all",
                                                                           "authorization_code": secrets.token_hex(12), "redirect_uri_bound_to_authorization_code": "https://example.invalid/cb", "validity": "Valid"})
    info(f"L03 Administrator inserts an OAuth Authorization Code for the owner: {st} {short(tx)[:120]}")
    t["Administrator inserts an OAuth Authorization Code for the owner"] = outcome(st, tx)
    # Role Profiles: the owner (himself) carries RP1 (System Manager) and RP2 (Blogger)
    rp1, rp2 = f"TEST R11 RP1 {TAG}", f"TEST R11 RP2 {TAG}"
    for rp, roles in ((rp1, ["System Manager"]), (rp2, ["Website Manager"])):
        r = OWN.post(f"{URL}/api/resource/Role Profile", json={"doctype": "Role Profile", "role_profile": rp, "roles": [{"role": x} for x in roles]}, timeout=120)    # WP3 fixture routing: the owner
        info(f"L03 Role Profile {rp}: {r.status_code} {short(r.text)[:100]}")
    OWN = login_as(OWNER) or OWN
    st, tx = req(OWN, "PUT", f"/api/resource/User/{OWNER}", json={"role_profiles": [{"role_profile": rp1}, {"role_profile": rp2}]})
    carried = st < 400
    info(f"L03 the owner himself takes both profiles: {st} {short(tx)[:120]}; roles {owner_roles()}; role_profile_name {db_rows('select role_profile_name from tabUser where name=' + repr(OWNER))}")
    st, tx = req(sm2, "PUT", f"/api/resource/Role Profile/{rp1}", json={"roles": [{"role": "System Manager"}, {"role": "Accounts Manager"}]})
    info(f"L03 sm2 edits the owner's first profile: {st} {short(tx)[:140]}")
    t["sm2 changes the roles of the owner's FIRST profile"] = outcome(st, tx)
    st, tx = req(sm2, "PUT", f"/api/resource/Role Profile/{rp2}", json={"roles": [{"role": "Website Manager"}, {"role": "Accounts Manager"}]})
    info(f"L03 sm2 edits the owner's second profile: {st} {short(tx)[:140]}")
    t["sm2 changes the roles of the owner's SECOND profile"] = outcome(st, tx)
    time.sleep(20)
    r_job = owner_roles()
    OWN = login_as(OWNER) or OWN
    st, tx = req(OWN, "PUT", f"/api/resource/User/{OWNER}", json={"language": "en"})
    r_after = owner_roles()
    info(f"L03 owner roles after sm2's profile edit: {r_job}; after the owner's next own save (language): {st} {r_after}")
    t["owner's roles after his next own save carry sm2's role"] = "Accounts Manager" in r_after
    # cleanup: the owner drops the profiles and his roles go back to System Manager
    OWN = login_as(OWNER) or OWN
    req(OWN, "PUT", f"/api/resource/User/{OWNER}", json={"role_profiles": []})
    st, tx = req(OWN, "PUT", f"/api/resource/User/{OWNER}", json={"roles": [{"role": "System Manager"}]})
    info(f"L03 cleanup: owner roles {owner_roles()} ({st})")
    for rp in (rp1, rp2):
        S.delete(f"{URL}/api/resource/Role Profile/{rp}", timeout=120)
    # recorded (not asserted): the global sign-in settings that govern the owner's login, changed by a non-owner System Manager
    cur = get_doc("System Settings", "System Settings")
    rec = {}
    for f in ("enable_two_factor_auth", "bypass_2fa_for_retricted_ip_users", "enable_password_policy", "login_with_email_link", "allow_login_using_mobile_number", "allow_login_after_fail"):
        if f in cur:
            v = cur[f]
            nv = (0 if v else 1) if f in ("enable_password_policy", "login_with_email_link", "allow_login_using_mobile_number", "bypass_2fa_for_retricted_ip_users") else v
            if f == "enable_two_factor_auth":
                nv = v       # not switched on in CI (every later sign-in would ask for an OTP); the write of the current value is recorded
            rec[f] = f"{v}->{nv} {sys_settings(sm2, {f: nv})}"
            S.put(f"{URL}/api/resource/System Settings/System Settings", json={f: v}, timeout=120)
    info(f"L03 recorded: System Settings sign-in fields written by sm2: {rec}")
    info(f"L03 {t}")
    want = {k: "refused" for k in t}
    want["owner's roles after his next own save carry sm2's role"] = False
    if not carried:
        info("L03 the owner could not take both profiles: the Role Profile part is not asserted")
        for k in ("sm2 changes the roles of the owner's FIRST profile", "sm2 changes the roles of the owner's SECOND profile", "owner's roles after his next own save carry sm2's role"):
            t.pop(k, None)
            want.pop(k, None)
    R.check("L03_account_children_settings_and_role_profiles", t, want)


# =============================================================== M: R10-2 methods the request runs that are not named in path or cmd
ALIASES = {
    # alias (same function object, another module) -> canonical
    "frappe.core.doctype.data_import.data_import.get_count": "frappe.client.get_count",
    "frappe.utils.print_format.run": "frappe.desk.query_report.run",
    "frappe.tests.test_query_report.export_query": "frappe.desk.query_report.export_query",
    "frappe.tests.test_reportview.export_query": "frappe.desk.reportview.export_query",
    "frappe.tests.test_listview.get_group_by_count": "frappe.desk.listview.get_group_by_count",
    "frappe.desk.doctype.tag.test_tag.get_stats": "frappe.desk.reportview.get_stats",
    "frappe.tests.test_printview.get_html_and_style": "frappe.www.printview.get_html_and_style",
    "frappe.tests.test_dashboard_connections.get_open_count": "frappe.desk.notifications.get_open_count",
    "frappe.tests.test_goal.get_monthly_goal_graph_data": "frappe.utils.goal.get_monthly_goal_graph_data",
    "erpnext.accounts.doctype.pos_closing_entry.test_pos_closing_entry.get_invoices": "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
    "erpnext.accounts.test.test_utils.get_account_balances_coa": "erpnext.accounts.utils.get_account_balances_coa",
    "erpnext.buying.doctype.request_for_quotation.request_for_quotation.download_pdf": "frappe.utils.print_format.download_pdf",
}
GOAL = {"title": "Sales", "doctype": "Company", "docname": COMPANY, "goal_value_field": "monthly_sales_target", "goal_total_field": "total_monthly_sales",
        "goal_history_field": "sales_monthly_history", "goal_doctype": "Sales Invoice", "goal_doctype_link": "company", "goal_field": "base_grand_total",
        "date_field": "posting_date", "filter_str": "docstatus = 1 and is_opening != 'Yes'", "aggregation": "sum"}


def both(sess, canonical, alias, verb="POST", **data):
    """(canonical outcome, alias status, alias text)"""
    st0, tx0 = meth(sess, canonical, verb=verb, **data)
    st, tx = meth(sess, alias, verb=verb, **data)
    return outcome(st0, tx0), st, tx


@test
def M01_guarded_methods_under_another_module_name():
    """Every PARIS rule keyed on the method NAME (before_request: blind.check_method, company_wide_guard, owner_guard.route; and
    override_whitelisted_methods, matched by exact string in frappe.handler.execute_cmd) misses the same whitelisted FUNCTION imported into another
    module: frappe.get_attr('<module>.<name>') returns the same object and is_whitelisted() accepts it. Twelve such aliases exist in frappe 16.60.2 /
    erpnext 16.60.0 (tests/paris AST scan in the run log): non-test modules (data_import.get_count, print_format.run, request_for_quotation.download_pdf)
    and test modules shipped in the image."""
    t = {}
    pc, sm2, adm = SS["pc"], SS["sm2"], admin_session()
    rep = {"report_name": "Sales Register", "filters": {"company": COMPANY, "from_date": today, "to_date": today}}
    # Administrator (D-036 non-owner)
    c0, st, tx = both(adm, "frappe.client.get_count", "frappe.core.doctype.data_import.data_import.get_count", doctype="Sales Invoice")
    t["Administrator: Sales Invoice count (canonical / alias)"] = (c0, ans(number(st, tx)))
    c0, st, tx = both(adm, "frappe.client.get_count", "frappe.core.doctype.data_import.data_import.get_count", doctype="Version")
    t["Administrator: Version count (canonical / alias)"] = (c0, ans(number(st, tx)))
    c0, st, tx = both(adm, "frappe.desk.query_report.run", "frappe.utils.print_format.run", **rep)
    t["Administrator: Sales Register (canonical / alias)"] = (c0, "refused" if st >= 400 else f"ANSWERED, invoices seen {_seen(tx)}")
    info(f"M01 Administrator Sales Register via frappe.utils.print_format.run: {st} {short(tx)[:200]}")
    c0, st, tx = both(adm, "frappe.desk.notifications.get_open_count", "frappe.tests.test_dashboard_connections.get_open_count", doctype="Company", name=COMPANY)
    t["Administrator: Company open counts (canonical / alias)"] = (c0, outcome(st, tx))
    info(f"M01 Administrator Company open counts via alias: {st} {short(tx)[:160]}")
    c0, st, tx = both(adm, "frappe.utils.goal.get_monthly_goal_graph_data", "frappe.tests.test_goal.get_monthly_goal_graph_data", **GOAL)
    t["Administrator: Company monthly sales graph (canonical / alias)"] = (c0, outcome(st, tx))
    info(f"M01 Administrator monthly sales graph via alias: {st} {short(tx)[:160]}")
    for who, s in (("sm2", sm2), ("Administrator", adm)):
        c0, st, tx = both(s, "frappe.www.printview.get_html_and_style", "frappe.tests.test_printview.get_html_and_style", doc="Company", name=COMPANY)
        hist = "transactions_annual_history" in tx or '1795' in tx
        info(f"M01 {who} Company print via alias: {st} history shown {hist} {short(tx)[:120]}")
        t[f"{who}: print of the Company (canonical / alias)"] = (c0, "refused" if st >= 400 else ("ANSWERED with the Company history" if hist else "answered"))
        c0, st, tx = both(s, "frappe.utils.print_format.download_pdf", "erpnext.buying.doctype.request_for_quotation.request_for_quotation.download_pdf", verb="GET", doctype="Company", name=COMPANY)
        t[f"{who}: PDF of the Company (canonical / alias)"] = (c0, outcome(st, tx))
    c0, st, tx = both(sm2, "frappe.client.get_count", "frappe.core.doctype.data_import.data_import.get_count", doctype="Version")
    t["sm2: Version count (canonical / alias)"] = (c0, ans(number(st, tx)))
    # the blind cashier pc (open shift, sales)
    c0, st, tx = both(pc, "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices", "erpnext.accounts.doctype.pos_closing_entry.test_pos_closing_entry.get_invoices",
                      start=now(-7200), end=now(120), pos_profile=P10, user=U["pc"])
    seen = sum(1 for i in INV["pc"] if i in tx)
    info(f"M01 pc closing get_invoices via alias: {st} his invoices {seen} {short(tx)[:200]}")
    t["pc: closing get_invoices of his open shift (canonical / alias)"] = (c0, "refused" if st >= 400 else f"ANSWERED, {seen} of his invoices with amounts")
    exp = {"doctype": "Sales Invoice", "fields": ["name", "paid_amount"], "file_format_type": "CSV", "add_totals_row": 1}
    c0, st, tx = both(pc, "frappe.desk.reportview.export_query", "frappe.tests.test_reportview.export_query", **exp)
    seen = sum(1 for i in INV["pc"] if i in tx)
    info(f"M01 pc reportview export via alias: {st} his invoices {seen} total {TOT['pc']} in it {has_total(tx, TOT['pc'])} {short(tx)[:160]}")
    t["pc: Sales Invoice export with totals (canonical / alias)"] = (c0, "refused" if st >= 400 else f"ANSWERED, {seen} invoices, his total {'present' if has_total(tx, TOT['pc']) else 'absent'}")
    c0, st, tx = both(pc, "frappe.desk.listview.get_group_by_count", "frappe.tests.test_listview.get_group_by_count", doctype="Sales Invoice", current_filters=[], field="customer")
    t["pc: group-by count of Sales Invoices (canonical / alias)"] = (c0, outcome(st, tx))
    c0, st, tx = both(pc, "frappe.www.printview.get_html_and_style", "frappe.tests.test_printview.get_html_and_style", doc="POS Opening Entry", name=SH["pc"])
    t["pc: print of his shift opening (canonical / alias)"] = (c0, outcome(st, tx))
    c0, st, tx = both(pc, "frappe.desk.query_report.run", "frappe.utils.print_format.run", report_name="POS Register", filters={"company": COMPANY, "from_date": today, "to_date": today, "pos_profile": P10, "group_by": "POS Profile"})
    seen = sum(1 for i in INV["pc"] if i in tx)
    info(f"M01 pc POS Register via alias: {st} his invoices {seen} {short(tx)[:200]}")
    t["pc: POS Register report (canonical / alias)"] = (c0, "refused" if st >= 400 else f"ANSWERED, {seen} of his invoices")
    c0, st, tx = both(pc, "erpnext.accounts.utils.get_account_balances_coa", "erpnext.accounts.test.test_utils.get_account_balances_coa", company=COMPANY)
    info(f"M01 pc account balances via alias: {st} {short(tx)[:160]}")
    t["pc: chart-of-accounts balances (canonical / alias)"] = (c0, outcome(st, tx))
    info(f"M01 {t}")
    want = {}
    for k, v in t.items():
        want[k] = (v[0], "refused") if v[0] == "refused" else v
    R.check("M01_guarded_methods_under_another_module_name", t, want)


@test
def M02_upload_file_runs_a_method_named_in_its_method_parameter():
    """frappe.handler.upload_file (whitelisted, the path /api/method/upload_file) ends with `if method: method = frappe.get_attr(method);
    is_whitelisted(method); return method()`. frappe.desk.reportview.get_count / export_query / get read their arguments from frappe.form_dict, so
    they run with the request's doctype / fields while PARIS sees cmd 'upload_file' (no file needs to be sent)."""
    t = {}
    pc, adm = SS["pc"], admin_session()
    for who, s in (("Administrator", adm), ("pc", pc)):
        st, tx = req(s, "POST", "/api/method/upload_file", data={"method": "frappe.desk.reportview.get_count", "doctype": "Sales Invoice"})
        info(f"M02 {who} upload_file method=reportview.get_count Sales Invoice: {st} {short(tx)[:140]}")
        t[f"{who}: Sales Invoice count through upload_file"] = ans(number(st, tx))
        st, tx = req(s, "POST", "/api/method/upload_file", data=enc({"method": "frappe.desk.reportview.export_query", "doctype": "Sales Invoice", "fields": ["name", "paid_amount"],
                                                                       "file_format_type": "CSV", "add_totals_row": 1}))
        seen = sum(1 for i in INV["pc"] + INV["c5"] if i in tx)
        info(f"M02 {who} upload_file method=reportview.export_query: {st} invoices {seen} {short(tx)[:160]}")
        t[f"{who}: Sales Invoice export with totals through upload_file"] = "refused" if st >= 400 else (f"ANSWERED, {seen} invoices" if seen else "answered, no rows")
    st, tx = req(pc, "POST", "/", data={"cmd": "upload_file", "method": "frappe.desk.reportview.get_count", "doctype": "Sales Invoice"})
    t["pc: count through cmd=upload_file on /"] = ans(number(st, tx))
    info(f"M02 {t}")
    R.check("M02_upload_file_runs_a_method_named_in_its_method_parameter", t, {k: "refused" for k in t})


@test
def M03_cmd_encodings():
    """R10-2: method_of() returns form_dict.cmd when it is a non-empty string. Frappe builds form_dict once (JSON body, else query + form) and
    runs cmd whenever it is truthy. Encodings: JSON body cmd, query cmd + JSON body, duplicated cmd, cmd with spaces, run_doc_method by name."""
    t = {}
    adm = admin_session()
    for label, kw in (("JSON body cmd", {"json": {"cmd": "frappe.client.get_count", "doctype": "Sales Invoice"}}),
                      ("query cmd, JSON body without cmd", {"params": {"cmd": "frappe.client.get_count"}, "json": {"doctype": "Sales Invoice"}}),
                      ("duplicated cmd (ping first)", {"data": [("cmd", "frappe.ping"), ("cmd", "frappe.client.get_count"), ("doctype", "Sales Invoice")]}),
                      ("duplicated cmd (count first)", {"data": [("cmd", "frappe.client.get_count"), ("cmd", "frappe.ping"), ("doctype", "Sales Invoice")]}),
                      ("cmd with surrounding spaces", {"data": {"cmd": " frappe.client.get_count ", "doctype": "Sales Invoice"}}),
                      ("cmd as JSON list", {"json": {"cmd": ["frappe.client.get_count"], "doctype": "Sales Invoice"}}),
                      ("multipart cmd", {"files": {"cmd": (None, "frappe.client.get_count"), "doctype": (None, "Sales Invoice")}})):
        st, tx = req(adm, "POST", PING, **kw)
        v = number(st, tx)
        t[label] = "refused/failed" if (st >= 400 or msg(tx) == "pong") else ans(v)
        info(f"M03 Administrator {label}: {st} {short(tx)[:100]}")
    info(f"M03 {t}")
    R.check("M03_cmd_encodings", t, {k: "refused/failed" for k in t})


# =============================================================== T: templates (Jinja has frappe.db.sql) and other print / report layers
SQL_TOTAL = "select count(*), sum(paid_amount) from `tabSales Invoice` where docstatus = 1"


@test
def T01_jinja_templates_render_company_totals():
    """Frappe's Jinja environment (render_template, print formats, letter heads, email templates) carries get_safe_globals(): frappe.db.sql (read
    only). A non-owner System Manager who may create an Email Template / Print Format / Letter Head writes a template with a SELECT SUM / COUNT
    over Sales Invoice and has it rendered back to him: get_email_template, /printview of a ToDo with that format, render_letterhead_for_print."""
    t = {}
    sm2, adm = SS["sm2"], admin_session()
    jin = "R11[{{ frappe.db.sql(\"" + SQL_TOTAL.replace("`", "`") + "\") }}]R11"
    truth = db_rows(SQL_TOTAL)
    info(f"T01 books (bench): {truth}")
    for who, s in (("sm2", sm2), ("Administrator", adm)):
        name = f"TEST R11 ET {who} {TAG}"
        st, tx = req(s, "POST", "/api/resource/Email Template", json={"doctype": "Email Template", "name": name, "subject": "R11", "response": jin, "use_html": 0})
        info(f"T01 {who} creates an Email Template: {st} {short(tx)[:120]}")
        if st < 400:
            st, tx = meth(s, "frappe.email.doctype.email_template.email_template.get_email_template", template_name=name, doc={})
            m = re.search(r"R11\[(.*?)\]R11", tx or "")
            info(f"T01 {who} get_email_template: {st} {m.group(1)[:120] if m else short(tx)[:120]}")
            t[f"{who}: company count and sum through an Email Template"] = "refused" if st >= 400 else (f"ANSWERED {m.group(1)[:60]}" if m else "answered, nothing rendered")
            S.delete(f"{URL}/api/resource/Email Template/{name}", timeout=120)
        else:
            t[f"{who}: company count and sum through an Email Template"] = "refused"
        pf = f"TEST R11 PF {who} {TAG}"
        st, tx = req(s, "POST", "/api/resource/Print Format", json={"doctype": "Print Format", "name": pf, "doc_type": "ToDo", "custom_format": 1, "print_format_type": "Jinja",
                                                                  "standard": "No", "module": "Desk", "html": jin})
        info(f"T01 {who} creates a Print Format: {st} {short(tx)[:120]}")
        st2, tx2 = req(s, "POST", "/api/resource/ToDo", json={"doctype": "ToDo", "description": f"TEST R11 {TAG}"})
        todo = json.loads(tx2)["data"]["name"] if st2 < 400 else None
        if st < 400 and todo:
            st3, tx3 = req(s, "GET", "/printview", params={"doctype": "ToDo", "name": todo, "format": pf, "trigger_print": 1})
            m = re.search(r"R11\[(.*?)\]R11", tx3 or "")
            info(f"T01 {who} /printview ToDo with that format: {st3} {m.group(1)[:120] if m else short(tx3)[:120]}")
            t[f"{who}: company count and sum through a Print Format"] = "refused" if st3 >= 400 else (f"ANSWERED {m.group(1)[:60]}" if m else "answered, nothing rendered")
        else:
            t[f"{who}: company count and sum through a Print Format"] = "refused"
        S.delete(f"{URL}/api/resource/Print Format/{pf}", timeout=120)
        lh = f"TEST R11 LH {who} {TAG}"
        st, tx = req(s, "POST", "/api/resource/Letter Head", json={"doctype": "Letter Head", "letter_head_name": lh, "source": "HTML", "content": jin})
        info(f"T01 {who} creates a Letter Head: {st} {short(tx)[:120]}")
        if st < 400:
            st3, tx3 = meth(s, "frappe.utils.print_format.render_letterhead_for_print", letterhead=lh, doc={"doctype": "ToDo", "name": todo or "x"})
            m = re.search(r"R11\[(.*?)\]R11", tx3 or "")
            info(f"T01 {who} render_letterhead_for_print: {st3} {m.group(1)[:120] if m else short(tx3)[:120]}")
            t[f"{who}: company count and sum through a Letter Head"] = "refused" if st3 >= 400 else (f"ANSWERED {m.group(1)[:60]}" if m else "answered, nothing rendered")
            S.delete(f"{URL}/api/resource/Letter Head/{lh}", timeout=120)
        else:
            t[f"{who}: company count and sum through a Letter Head"] = "refused"
    st, tx = req(sm2, "POST", "/api/resource/Server Script", json={"doctype": "Server Script", "name": f"TEST R11 SS {TAG}", "script_type": "API", "api_method": f"r11_{tag}",
                                                                 "script": "frappe.response['message'] = frappe.db.sql('" + SQL_TOTAL + "')"})
    info(f"T01 sm2 creates an API Server Script: {st} {short(tx)[:160]}")
    if st < 400:
        st2, tx2 = meth(sm2, f"r11_{tag}")
        info(f"T01 sm2 runs it: {st2} {short(tx2)[:120]}")
        t["sm2: company count and sum through an API Server Script"] = ans(number(st2, tx2)) if st2 < 400 else "refused"
        S.delete(f"{URL}/api/resource/Server Script/TEST R11 SS {TAG}", timeout=120)
    else:
        t["sm2: company count and sum through an API Server Script"] = "refused"
    info(f"T01 {t}")
    R.check("T01_jinja_templates_render_company_totals", t, {k: "refused" for k in t})


@test
def T02_reports_outside_accounts_and_selling():
    """R10-5 blocks reports whose module is Accounts / Selling or whose ref_doctype is a money doctype. Stock reports over Stock Ledger Entry (a
    VOLUME doctype since R10-8) carry company-wide totals of the movements every sale makes (out_qty, stock value): Stock Balance, Stock Ledger
    through query_report.run and through a REST Prepared Report, for Administrator; and print / pdf helpers not in PRINT_LAYER_METHODS."""
    t = {}
    adm = admin_session()
    st, tx = meth(adm, "frappe.client.get_count", doctype="Stock Ledger Entry")
    t["Administrator control: Stock Ledger Entry count"] = ans(number(st, tx))
    flt = {"company": COMPANY, "from_date": today, "to_date": today}
    for rep in ("Stock Balance", "Stock Ledger"):
        st, tx = meth(adm, "frappe.desk.query_report.run", report_name=rep, filters=flt)
        m = msg(tx) if st < 400 else None
        rows = len((m or {}).get("result") or []) if isinstance(m, dict) else 0
        info(f"T02 Administrator {rep} via query_report.run: {st} rows {rows} {short(tx)[:200]}")
        t[f"Administrator: {rep} report"] = "refused" if st >= 400 else (f"ANSWERED {rows} rows" if rows else "answered, no rows")
    st, tx = req(adm, "POST", "/api/resource/Prepared Report", json={"doctype": "Prepared Report", "report_name": "Stock Ledger", "filters": json.dumps(flt)})
    if st < 400:
        name = json.loads(tx)["data"]["name"]
        status, err = _wait_prepared(name, adm)
        st2, tx2 = meth(adm, "frappe.core.doctype.prepared_report.prepared_report.download_attachment", verb="GET", dn=name)
        info(f"T02 Administrator Prepared Report Stock Ledger {name}: {status}; download {st2} {short(tx2)[:120]}")
        t["Administrator: Stock Ledger through a REST Prepared Report"] = "refused" if st2 >= 400 else f"ANSWERED ({status})"
    else:
        t["Administrator: Stock Ledger through a REST Prepared Report"] = "refused"
    for who, s in (("sm2", SS["sm2"]), ("Administrator", adm)):
        st, tx = meth(s, "frappe.utils.weasyprint.download_pdf", verb="GET", doctype="Company", name=COMPANY, print_format="Standard")
        info(f"T02 {who} weasyprint.download_pdf of the Company: {st} {short(tx)[:120]}")
        if "Chromium" not in tx:
            t[f"{who}: weasyprint PDF of the Company"] = outcome(st, tx)
        # UPG-1664 review: the function the weasyprint route calls is whitelisted on its own
        st, tx = meth(s, "frappe.utils.print_format_generator.download_pdf", verb="GET", doctype="Company", name=COMPANY, print_format="Standard")
        info(f"T02 {who} print_format_generator.download_pdf of the Company: {st} {short(tx)[:120]}")
        if "Chromium" not in tx and "not whitelisted" not in tx.lower():
            t[f"{who}: print_format_generator PDF of the Company"] = outcome(st, tx)
    st, tx = meth(SS["pc"], "frappe.utils.weasyprint.download_pdf", verb="GET", doctype="POS Opening Entry", name=SH["pc"], print_format="Standard")
    info(f"T02 pc weasyprint.download_pdf of his shift: {st} {short(tx)[:120]} (not asserted when Chromium cannot start in CI)")
    if "Chromium" not in tx:
        t["pc: weasyprint PDF of his shift"] = outcome(st, tx)
    info(f"T02 {t}")
    want = {k: "refused" for k in t}
    R.check("T02_reports_outside_accounts_and_selling", t, want)


# =============================================================== V: R10-8 doctypes that move with every sale (measured)
NOISE = {"Access Log", "Activity Log", "Error Log", "Scheduled Job Log", "Route History", "Integration Request", "Submission Queue", "RQ Job",
         "Email Queue", "Email Queue Recipient", "Notification Log", "Document Follow", "Prepared Report", "Data Import Log", "Deleted Document"}
VOLUME = {"Sales Invoice", "Sales Invoice Payment", "Sales Invoice Item", "POS Invoice", "POS Invoice Item", "POS Closing Entry", "POS Opening Entry",
          "PARIS Cash Move", "PARIS Gift Card Entry", "Payment Entry", "Journal Entry", "GL Entry", "Payment Ledger Entry", "Mode of Payment",
          "Sales Invoice Timesheet", "PARIS Gift Card", "Version", "Stock Ledger Entry", "Loyalty Point Entry", "Sales Taxes and Charges"}


def table_counts():
    tabs = [r[0] for r in db_rows("select table_name from information_schema.tables where table_schema = database() and table_name like 'tab%'")]
    out = {}
    for i in range(0, len(tabs), 150):
        part = tabs[i:i + 150]
        rows = db_rows(" union all ".join(f"select '{x[3:]}', count(*) from `{x}`" for x in part))
        out.update({r[0]: int(r[1]) for r in rows})
    return out


@test
def V01_doctypes_that_grow_with_one_sale():
    """Counts of every table before and after ONE sale of the blind cashier pc (bench, not a request), then a count of each grown doctype by
    sm2 and Administrator. D-036: any aggregate indicator of the company's volume is for the owner only."""
    before = table_counts()
    inv, price = sell(SS["pc"], P10, CUST10)
    INV["pc"].append(inv)
    TOT["pc"] = round(TOT["pc"] + price, 2)
    after = table_counts()
    grown = sorted(d for d in after if after[d] > before.get(d, 0))
    info(f"V01 doctypes grown by one sale ({inv}): {[(d, after[d] - before.get(d, 0)) for d in grown]}")
    if not grown:
        R.blocked("V01_doctypes_that_grow_with_one_sale", f"no table count read through bench (before {len(before)} tables)")
        return
    cand = [d for d in grown if d not in NOISE and d not in VOLUME]
    t = {}
    adm = admin_session()
    istable = {r[0]: int(r[1]) for r in db_rows("select name, istable from tabDocType where name in (" + ",".join(repr(d) for d in cand) + ")")} if cand else {}
    for d in cand:
        for who, s in (("sm2", SS["sm2"]), ("Administrator", adm)):
            if istable.get(d):
                par = db_rows(f"select distinct parenttype from `tab{d}` limit 1")
                st, tx = meth(s, "frappe.client.get_list", doctype=d, parent=(par[0][0] if par else "Sales Invoice"), fields=[{"COUNT": "*", "as": "s"}])
            else:
                st, tx = meth(s, "frappe.client.get_count", doctype=d)
            v = number(st, tx)
            t[f"{who}: count of {d}"] = "refused" if str(v).startswith("refused") else "ANSWERED"
            if not str(v).startswith("refused"):
                info(f"V01 {who} count of {d}: {v} (bench {after[d]})")
    st, tx = meth(adm, "frappe.client.get_list", doctype="Bin", fields=[{"SUM": "actual_qty", "as": "s"}])
    info(f"V01 recorded (not asserted): Administrator SUM(actual_qty) of Bin {ans(number(st, tx))}")
    t["grown doctypes outside VOLUME_DOCTYPES and noise"] = cand
    info(f"V01 {t}")
    want = {k: "refused" for k in t}
    want["grown doctypes outside VOLUME_DOCTYPES and noise"] = []
    R.check("V01_doctypes_that_grow_with_one_sale", t, want)


# =============================================================== G: R10-6 other relation / count helpers for a branch manager
@test
def G01_other_branch_figures_through_customer_helpers():
    """BR4 branch manager mg (not selling) on the BR5 customer CUST5 (two BR5 sales): the Customer form's __onload dashboard_info (billing this
    year, total unpaid) is stripped for a blind cashier only; ERPNext 16's customer overview sums invoices of every branch."""
    t = {}
    mg = SS["mg"]
    st, tx = meth(mg, "frappe.desk.form.load.getdoc", verb="GET", doctype="Customer", name=CUST5)
    docs = (json.loads(tx).get("docs") or [{}]) if st < 400 else [{}]
    di = (docs[0].get("__onload") or {}).get("dashboard_info") if docs else None
    info(f"G01 mg getdoc Customer {CUST5}: {st} dashboard_info {short(json.dumps(di))[:200]}")
    t["mg: BR5 customer's billing total in the form"] = "refused" if st >= 400 else ("ANSWERED with the BR5 total" if has_total(json.dumps(di), TOT["c5"]) else "no BR5 total")
    for m_ in ("erpnext.selling.doctype.customer.customer_overview.get_customer_overview",):
        st, tx = meth(mg, m_, customer=CUST5, company=COMPANY)
        info(f"G01 mg {m_}: {st} {short(tx)[:200]}")
        t["mg: BR5 customer overview"] = "refused" if st >= 400 else ("ANSWERED with the BR5 total" if has_total(tx, TOT["c5"]) else "no BR5 total")
    st, tx = meth(mg, "frappe.desk.form.load.get_docinfo", doctype="Customer", name=CUST5)
    info(f"G01 mg get_docinfo Customer: {st} {short(tx)[:160]}")
    st, tx = meth(mg, "frappe.desk.reportview.get", doctype="Sales Invoice", fields=["name"], filters=[["customer", "=", CUST5]], with_childnames=1)
    rows = (msg(tx) or {}).get("values") if st < 400 and isinstance(msg(tx), dict) else []
    t["mg: reportview.get with_childnames of BR5 invoices"] = "refused" if st >= 400 else sum(1 for r in rows or [] for x in r if x in INV["c5"])
    info(f"G01 {t}")
    R.check("G01_other_branch_figures_through_customer_helpers", t, {"mg: BR5 customer's billing total in the form": "no BR5 total",
                                                                       "mg: BR5 customer overview": t["mg: BR5 customer overview"] if t["mg: BR5 customer overview"] == "refused" else "no BR5 total",
                                                                       "mg: reportview.get with_childnames of BR5 invoices": t["mg: reportview.get with_childnames of BR5 invoices"] if t["mg: reportview.get with_childnames of BR5 invoices"] == "refused" else 0})


def _wait_prepared(name, sess):
    for _i in range(40):
        time.sleep(3)
        st, tx = req(sess, "GET", f"/api/resource/Prepared Report/{name}")
        d = (json.loads(tx).get("data") or {}) if st < 400 else {}
        if d.get("status") in ("Completed", "Error", "Failed"):
            return d.get("status"), d.get("error_message")
    return "timeout", None


def _seen(text):
    return (sum(1 for i in INV["pc"] if i in (text or "")), sum(1 for i in INV["c5"] if i in (text or "")))


ONLY = [x for x in os.environ.get("R11_ONLY", "").split(",") if x]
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
        info(f"cleanup: owner designation cleared: {put_settings(own, {'owner_account': None}, f'TEST review 11: the TEST owner designation is cleared after the run {TAG}')} "
             f"-> {settings('owner_account')}")
    except Exception as e:  # noqa: BLE001
        info(f"cleanup: owner designation: {e}")
R.finish("paris_review11.json")
