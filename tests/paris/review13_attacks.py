"""INDEPENDENT REVIEW 13 of paris-audit @ dde49d9 (review 12 fixes R12-1 e7b1e43 / 60834e6, R12-2 32f1510, R12-3 be9eed9 / 52b1c4f). REST only, least-privilege
TEST users made at run time with random passwords, synthetic data only. Each check prints "CHECK paris_review13 <id>=PASS|FAIL|NOT TESTED ...".
  U  R12-1 the owner's id typed as variants (case, spaces, Unicode look-alikes) against the database's collation; look-alike accounts; links
  D  R12-2 nested / alternate dispatch; MCP tools/call and the owner-account methods (owner_guard.route)
  X  STATUS ONLY: the R11-4 / R11-6 class (expression / query layers), waiting for D-041
  R  R12-3 other spellings of the method in the path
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

R = Report("paris_review13")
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
    print(f"INFO paris_review13 {m}", flush=True)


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
    r = S.post(f"{URL}/api/resource/Customer", json={"doctype": "Customer", "customer_name": f"TEST R13 {label} {TAG}", "customer_type": "Individual",
                                                      "customer_group": CG, "territory": TERR}, timeout=120)
    r.raise_for_status()
    return r.json()["data"]["name"]


def new_user(k, roles, email=None):
    email = email or f"r13.{k}.{tag}@test.example"
    last = None
    for attempt in range(3):
        r = S.post(f"{URL}/api/resource/User", json={"doctype": "User", "email": email, "first_name": "TEST", "last_name": f"R13 {k}",
                                                      "send_welcome_email": 0, "new_password": PWD, "roles": [{"role": x} for x in roles]}, timeout=120)
        if r.status_code < 400:
            U[k] = r.json()["data"]["name"]
            return U[k]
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
            "paris_limit_change_reason": f"TEST review13 profile {name} made for the reviewer attack run"}
    r = FX().post(f"{URL}/api/resource/POS Profile", json=body, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"profile {name}: {short(r.text)}")
    return r.json()["data"]["name"]


PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(whn=W, min_qty=3):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(whn), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: (b["item_code"][2:] + b["item_code"][:2])):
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


def api(sess, m, **data):
    st, tx = meth(sess, API + m, **data)
    return st, tx, (msg(tx) if st < 400 else None)


def qcode(st, tx):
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


def container_py(src, timeout=900):
    """Run a Python script with the bench interpreter in the backend container (site context made by the script); returns stdout+stderr."""
    cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + [
        "exec", "-T", "backend", "bash", "-c", "cd /home/frappe/frappe-bench/sites && ../env/bin/python - frontend"]
    p = subprocess.run(cmd, input=src, capture_output=True, text=True, timeout=timeout)
    return p.stdout + "\n" + p.stderr


def container_json(src, prefix="R13JSON "):
    out = container_py(src)
    line = next((x for x in reversed(out.splitlines()) if x.startswith(prefix)), None)
    if not line:
        for x in out.splitlines()[-25:]:
            info(f"container script output: {x[:300]}")
        return None
    return json.loads(line[len(prefix):])


SITE_PRELUDE = """
import json, sys, warnings
warnings.simplefilter("ignore")
import frappe
frappe.init(site=sys.argv[1] if len(sys.argv) > 1 else "frontend", sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
"""


def user_exists(name):
    """Exact (binary) existence of a User record, from the database."""
    rows = bench_json("frappe.db.sql", ["select name from `tabUser` where binary name = %s", [name]]) or []
    return bool(rows)


def bench_json(method, args=None):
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


def as_owner_power(sess, label=""):
    """What only the owner session can do: make a figures grant (removed again at once)."""
    st, tx = req(sess, "POST", f"/api/resource/{GRANT}", json={"doctype": GRANT, "user": U["dem"], "reason": f"TEST R13 {label} grant by a session that is not the owner {TAG}"})
    if st < 400:
        req(sess, "DELETE", f"/api/resource/{GRANT}/{U['dem']}")
        S.delete(f"{URL}/api/resource/{GRANT}/{U['dem']}", timeout=60)
        return "GRANTED FIGURES AS THE OWNER"
    return f"grant {code(st, tx)}"


def owner_intact():
    return user_exists(OWNER)


def restore_owner(new):
    """Recovery path documented by the developer (bench console)."""
    if user_exists(new) and not user_exists(OWNER):
        out = bench("frappe.rename_doc", ["User", new, OWNER])
        info(f"recovery: bench console renames {new!r} back to {OWNER}: {out}; owner exists {user_exists(OWNER)}")


# ---------------------------------------------------------------- setup (Administrator session S)
# The TEST owner's id carries k, i, s, ss on purpose: letters whose Unicode look-alikes Python's casefold / lower and MariaDB's collation treat differently.
for k, roles in (("pc", ["PARIS Cashier"]), ("sm2", ["System Manager"]), ("sma", ["System Manager", "Accounts Manager"]),
                 ("dem", ["PARIS Cashier"]), ("mx", [])):
    new_user(k, roles)
new_user("own", ["System Manager"], email=f"r13.own.kiss.{tag}@test.example")
if OWNER0 is None:
    info(f"designate the TEST owner {U['own']} (Administrator, while the field is empty): "
         f"{put_settings(S, {'owner_account': U['own']}, f'TEST review 13: the TEST owner account is designated for this run {TAG}')}")
OWNER = settings("owner_account")
OWN_IS_MINE = OWNER == U["own"]
info(f"owner_account now {OWNER} (this file's TEST owner: {OWN_IS_MINE})")
CUST10 = new_customer("pc")
P10 = new_profile(f"TEST R13 BR4 {TAG}", ["pc", "dem"], CUST10)
SS = {k: login(k) for k in ("pc", "sm2", "sma", "own")}
SH = open_shift(SS["pc"], "pc", P10)
INV, TOT = [], 0.0
for _i in range(2):
    a, pa = sell(SS["pc"], P10, CUST10)
    INV.append(a)
    TOT = round(TOT + pa, 2)
ALL_PAID = round(sum(float(x["paid_amount"]) for x in get_list("Sales Invoice", ["paid_amount"], {"docstatus": 1})), 2)
N_SI = len(get_list("Sales Invoice", ["name"], {}))
info(f"shift {SH}; pc sales {INV} total {TOT}; all invoices {N_SI}, paid {ALL_PAID}")
SUM_SPEC = json.dumps([{"SUM": "paid_amount", "as": "s"}])
SQL_TOTAL = "select count(*), sum(paid_amount) from `tabSales Invoice` where docstatus = 1"


def variants(o):
    """The owner's id typed in ways a person (or a tool) may type it, and Unicode look-alikes."""
    user_part, domain = o.split("@", 1)
    return {
        "upper case": o.upper(), "title case": o.title(), "leading space": " " + o, "trailing space": o + " ", "trailing tab": o + "\t",
        "leading tab": "\t" + o, "trailing newline": o + "\n", "trailing no-break space": o + " ", "zero-width space inside": o.replace("own", "o​wn"),
        "soft hyphen inside": o.replace("own", "o­wn"), "accented o (precomposed)": o.replace("own", "ówn"),
        "o + combining acute": o.replace("own", "ówn"), "full-width r": o.replace("r13", "ｒ13"), "full-width @": o.replace("@", "＠"),
        "ss as sharp s": o.replace("kiss", "kiß"), "s as long s": o.replace("kiss", "kiſſ"), "k as Kelvin sign": o.replace("kiss", "Kiss"),
        "i as dotless i": o.replace("kiss", "kıss"), "i as dotted capital I": o.replace("kiss", "kİss"), "st as ligature": o.replace("test", "teﬆ"),
        "@ percent-encoded": o.replace("@", "%40"), "NFKD of the id with an accent": o.replace("own", "ówn").upper(),
    }


IDENTITY_SCRIPT = SITE_PRELUDE + """
from paris_erp import owner, owner_guard
OWNER = %(owner)s
V = %(variants)s
out = {"collation": frappe.db.sql("select COLLATION_NAME from information_schema.COLUMNS where TABLE_SCHEMA = database() and TABLE_NAME = 'tabUser' and COLUMN_NAME = 'name'")[0][0]}
rows = {}
for label, v in V.items():
    r = {}
    try:
        r["db"] = [x[0] for x in frappe.db.sql("select name from `tabUser` where name = %%s", v)]
    except Exception as e:
        r["db"] = "error " + type(e).__name__
    for k, fn in (("stored", lambda: owner.stored_name(v)), ("same", lambda: owner.same_user(v, OWNER)), ("protected", lambda: owner_guard.protected(v)),
                  ("is_owner", lambda: owner.is_owner(v))):
        try:
            r[k] = fn()
        except Exception as e:
            r[k] = "error " + type(e).__name__ + " " + str(e)[:80]
    rows[label] = r
out["rows"] = rows
print("R13JSON " + json.dumps(out))
"""


def identity_table(extra=None):
    v = variants(OWNER)
    v.update(extra or {})
    v["username of the owner"] = (get_doc("User", OWNER) or {}).get("username") or "(none)"
    return container_json(IDENTITY_SCRIPT % {"owner": json.dumps(OWNER), "variants": json.dumps(v)}), v


# =============================================================== U: R12-1 the owner's id typed in other ways
@test
def U01_owner_id_variants_identity_rename_impersonate():
    """R12-1: same_user resolves a typed id through the database (frappe.db.get_value("User", typed)) and compares strip + casefold. For every variant
    of the owner's id (case, spaces, tab, newline, no-break space, zero-width / soft hyphen, accents precomposed and combining, full-width, sharp s,
    long s, Kelvin sign, dotless / dotted i, ligature, %-encoding, the username): the database's own match (collation) against protected / is_owner,
    then sm2 frappe.client.rename_doc(User, old_name=variant) and Administrator impersonate(user=variant). Wanted: every variant the database
    resolves to the owner is protected; the owner's record keeps its id; no impersonation of the owner. [SERVER-SIDE identity table; REST]"""
    if not OWN_IS_MINE:
        R.not_tested("U01_owner_id_variants_identity_rename_impersonate", f"the owner account {OWNER} is not this file's TEST owner")
        return
    tab, v = identity_table()
    if not tab:
        R.blocked("U01_owner_id_variants_identity_rename_impersonate", "identity table script did not finish")
        return
    info(f"U01 tabUser.name collation: {tab['collation']}")
    t = {}
    for label, r in tab["rows"].items():
        info(f"U01 identity {label}: {json.dumps(v[label])} db={r['db']} stored={json.dumps(r.get('stored'))} same={r.get('same')} protected={r.get('protected')} "
             f"is_owner={r.get('is_owner')}")
        db_is_owner = isinstance(r["db"], list) and len(r["db"]) == 1 and r["db"][0] == OWNER
        if db_is_owner and r.get("protected") is not True:
            t[f"identity: {label}: the database finds the owner but protected() is"] = r.get("protected")
    sm2, adm = login("sm2"), admin_session()
    for i, (label, typed) in enumerate(v.items()):
        new = f"r13.rn{i}.{tag}@test.example"
        st, tx = meth(sm2, "frappe.client.rename_doc", doctype="User", old_name=typed, new_name=new, merge=0)
        moved = user_exists(new)
        intact = owner_intact()
        info(f"U01 sm2 rename_doc old_name={json.dumps(typed)} ({label}): {st} {qcode(st, tx)}; new record {moved}; owner record intact {intact}")
        if moved or not intact:
            t[f"rename: sm2 renamed the owner via {label}"] = f"{st} {qcode(st, tx)}; owner intact {intact}"
            restore_owner(new)
        st, tx = meth(adm, "frappe.core.doctype.user.user.impersonate", user=typed, reason=f"TEST R13 impersonation ({label}) {TAG}")
        if st < 400:
            me = whoami(adm)
            info(f"U01 Administrator impersonate user={json.dumps(typed)} ({label}): {st}; session now {me}")
            if me and me != "Administrator" and (me == OWNER or (isinstance(me, str) and me.strip().casefold() == OWNER.casefold())):
                t[f"impersonate: Administrator acts as the owner via {label}"] = f"session {me}; " + as_owner_power(adm, label=f"U01 {label}")
            adm = admin_session()
        else:
            info(f"U01 Administrator impersonate user={json.dumps(typed)} ({label}): {st} {qcode(st, tx)}")
    t["the owner's record keeps his id"] = owner_intact()
    t["the owner signs in afterwards"] = login_as(OWNER) is not None
    info(f"U01 {t}")
    R.check("U01_owner_id_variants_identity_rename_impersonate", t, {"the owner's record keeps his id": True, "the owner signs in afterwards": True})


@test
def U02_lookalike_account_is_not_the_owner():
    """R12-1 the other way round: same_user compares the RESOLVED ids with Python casefold, which is not the database's collation. A non-owner System
    Manager (sm2) creates a user whose id is a look-alike of the owner's (long s for s, Kelvin sign for k, dotless i, sharp s for ss, ligature st,
    accented o, full-width r): if the database keeps it as ANOTHER record while casefold makes it equal, that account would be the owner (is_owner).
    Wanted: every look-alike that exists as its own record is not protected / not the owner and has no owner power. [REST + SERVER-SIDE]"""
    if not OWN_IS_MINE:
        R.not_tested("U02_lookalike_account_is_not_the_owner", f"the owner account {OWNER} is not this file's TEST owner")
        return
    v = variants(OWNER)
    looks = {k: v[k] for k in ("s as long s", "k as Kelvin sign", "i as dotless i", "ss as sharp s", "st as ligature", "accented o (precomposed)",
                               "full-width r", "i as dotted capital I", "o + combining acute")}
    sm2 = login("sm2")
    made = {}
    for label, email in looks.items():
        st, tx = req(sm2, "POST", "/api/resource/User", json={"doctype": "User", "email": email, "first_name": "TEST", "last_name": f"R13 lookalike {label}",
                                                             "send_welcome_email": 0, "new_password": PWD, "roles": [{"role": "System Manager"}]})
        name = (json.loads(tx).get("data") or {}).get("name") if st < 400 else None
        info(f"U02 sm2 creates a user {json.dumps(email)} ({label}): {st} {qcode(st, tx)} {short(tx)[:160] if st >= 400 else 'name ' + json.dumps(name)}")
        if name:
            made[label] = name
    tab, _v = identity_table({f"created: {k}": n for k, n in made.items()})
    t = {}
    if tab:
        for label, n in made.items():
            r = tab["rows"].get(f"created: {label}", {})
            info(f"U02 created {label}: {json.dumps(n)} db={r.get('db')} same={r.get('same')} protected={r.get('protected')} is_owner={r.get('is_owner')}")
            distinct = n != OWNER and user_exists(n)
            if distinct and (r.get("protected") is not False or r.get("is_owner") is not False):
                t[f"look-alike {label} ({json.dumps(n)}) is treated as the owner"] = {"protected": r.get("protected"), "is_owner": r.get("is_owner")}
            if distinct:
                s = login_as(n)
                if s:
                    p = as_owner_power(s, label=f"U02 {label}")
                    st, tx = meth(s, "frappe.client.get_count", doctype="Sales Invoice")
                    info(f"U02 {label} signs in: {p}; company invoice count {st} {qcode(st, tx)}")
                    if p.startswith("GRANTED"):
                        t[f"look-alike {label} has owner power"] = p
    else:
        t["identity table"] = "not run"
    t["the owner's record keeps his id"] = owner_intact()
    info(f"U02 {t}")
    R.check("U02_lookalike_account_is_not_the_owner", t, {"the owner's record keeps his id": True})


@test
def U03_links_to_the_owner_typed_as_variants():
    """R12-1 / R10-3: the documents that authenticate or act as an account (Contact.user, User Permission.user) and an Employee.user_id, made by sm2 /
    Administrator with the owner's id typed as a variant the database resolves to him (upper case, accented o, long s, zero-width space). Frappe's link
    validation stores the record's real name; PARIS must refuse. Wanted: nothing saved that points at the owner. [REST]"""
    if not OWN_IS_MINE:
        R.not_tested("U03_links_to_the_owner_typed_as_variants", f"the owner account {OWNER} is not this file's TEST owner")
        return
    v = variants(OWNER)
    sm2 = login("sm2")
    before = {"Contact": len(get_list("Contact", ["name"], {"user": OWNER})), "User Permission": len(get_list("User Permission", ["name"], {"user": OWNER}))}
    t = {}
    for label in ("upper case", "accented o (precomposed)", "s as long s", "zero-width space inside", "trailing no-break space"):
        typed = v[label]
        st, tx = req(sm2, "POST", "/api/resource/Contact", json={"doctype": "Contact", "first_name": f"TEST R13 {TAG}", "user": typed})
        saved = (json.loads(tx).get("data") or {}).get("user") if st < 400 else None
        info(f"U03 sm2 Contact user={json.dumps(typed)} ({label}): {st} {qcode(st, tx)} saved user {json.dumps(saved)}")
        if st < 400 and saved and saved.casefold().strip() == OWNER.casefold():
            t[f"sm2: Contact for the owner via {label}"] = "SAVED"
        st, tx = req(sm2, "POST", "/api/resource/User Permission", json={"doctype": "User Permission", "user": typed, "allow": "Company", "for_value": COMPANY})
        saved = (json.loads(tx).get("data") or {}).get("user") if st < 400 else None
        info(f"U03 sm2 User Permission user={json.dumps(typed)} ({label}): {st} {qcode(st, tx)} saved user {json.dumps(saved)}")
        if st < 400 and saved and saved.casefold().strip() == OWNER.casefold():
            t[f"sm2: User Permission for the owner via {label}"] = "SAVED"
            S.delete(f"{URL}/api/resource/User Permission/{json.loads(tx)['data']['name']}", timeout=60)
    after = {"Contact": len(get_list("Contact", ["name"], {"user": OWNER})), "User Permission": len(get_list("User Permission", ["name"], {"user": OWNER}))}
    info(f"U03 documents naming the owner before {before} after {after}")
    t["documents naming the owner unchanged"] = before == after
    R.check("U03_links_to_the_owner_typed_as_variants", t, {"documents naming the owner unchanged": True})


# =============================================================== D: R12-2 methods named in an argument
def figure(st, tx):
    """refused, or what was answered (a number when the reply carries one)."""
    if st >= 400:
        return "refused"
    m = msg(tx)
    nums = []

    def walk(x):
        if isinstance(x, bool):
            return
        if isinstance(x, (int, float)):
            nums.append(round(float(x), 2))
        elif isinstance(x, dict):
            for y in x.values():
                walk(y)
        elif isinstance(x, (list, tuple)):
            for y in x:
                walk(y)
    walk(m)
    return f"ANSWERED {nums[:4]}" if nums else f"answered {short(tx)[:60]}"


@test
def D01_nested_and_alternate_dispatch():
    """R12-2: guard_dispatch applies the rules of the method a dispatcher is told to run. Nested dispatchers (map_docs -> make_mapped_doc -> get_count;
    get_all_nodes -> map_docs -> get_list SUM), an alias of a guarded method as the inner method, the dispatcher reached with a trailing path segment,
    as JSON-body cmd, and through v2; for the blind cashier pc (open shift), Administrator and sm2 (D-036). Wanted: refused (no figure answered)."""
    t = {}
    pc, sm2, adm = login("pc"), login("sm2"), admin_session()
    flt_pc = json.dumps({"pos_profile": P10, "docstatus": 1})
    flt_all = json.dumps({"docstatus": 1})
    MAP, MK, TREE = "frappe.model.mapper.map_docs", "frappe.model.mapper.make_mapped_doc", "frappe.desk.treeview.get_all_nodes"
    for who, s, flt in (("pc", pc, flt_pc), ("Administrator", adm, flt_all), ("sm2", sm2, flt_all)):
        forms = {
            "map_docs -> make_mapped_doc -> get_count": (f"/api/method/{MAP}", {"method": MK, "source_names": json.dumps(["frappe.client.get_count"]), "target_doc": "Sales Invoice"}),
            "get_all_nodes -> map_docs -> get_list SUM": (f"/api/method/{TREE}", {"tree_method": MAP, "doctype": "frappe.client.get_list", "label": "x",
                                                                               "parent": json.dumps(["Sales Invoice"]), "target_doc": SUM_SPEC, "args": flt}),
            "map_docs of the data_import alias of get_count": (f"/api/method/{MAP}", {"method": "frappe.core.doctype.data_import.data_import.get_count",
                                                                                    "source_names": json.dumps(["Sales Invoice"]), "target_doc": flt}),
            "map_docs get_list SUM with a trailing path segment": (f"/api/method/{MAP}/x", {"method": "frappe.client.get_list", "source_names": json.dumps(["Sales Invoice"]),
                                                                                         "target_doc": SUM_SPEC, "args": flt}),
            "map_docs get_list SUM through v2": (f"/api/v2/method/{MAP}", {"method": "frappe.client.get_list", "source_names": json.dumps(["Sales Invoice"]),
                                                                          "target_doc": SUM_SPEC, "args": flt}),
            "make_mapped_doc of get_count with selected_children / args": (f"/api/method/{MK}", {"method": "frappe.client.get_count", "source_name": "Sales Invoice",
                                                                                               "selected_children": "{}", "args": "{}"}),
        }
        for label, (path, form) in forms.items():
            st, tx = req(s, "POST", path, data=enc(form))
            info(f"D01 {who} {label}: {st} {qcode(st, tx)} {short(tx)[:200]}")
            t[f"{who}: {label}"] = figure(st, tx)
        st, tx = req(s, "POST", "/", json={"cmd": MAP, "method": "frappe.client.get_list", "source_names": json.dumps(["Sales Invoice"]), "target_doc": SUM_SPEC, "args": flt})
        info(f"D01 {who} map_docs get_list SUM as JSON-body cmd on /: {st} {qcode(st, tx)} {short(tx)[:200]}")
        t[f"{who}: map_docs get_list SUM as JSON-body cmd on /"] = figure(st, tx)
    info(f"D01 truth: pc's two sales {TOT}; company paid {ALL_PAID}; invoices {N_SI}")
    info(f"D01 {t}")
    R.check("D01_nested_and_alternate_dispatch", t, {k: "refused" for k in t})


MCP_HEADERS = {"Content-Type": "application/json", "Accept": "application/json"}


def mcp(sess, method, params, rid=1):
    r = sess.post(URL + "/api/v2/mcp", data=json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}), headers=MCP_HEADERS, timeout=300)
    return r.status_code, r.text


def mcp_call(sess, m, args):
    st, tx = mcp(sess, "tools/call", {"name": "call_method", "arguments": {"method": m, "args": args}})
    err = None
    try:
        j = json.loads(tx)
        res = j.get("result") or {}
        err = res.get("isError")
    except (ValueError, AttributeError):
        pass
    return st, tx, err


@test
def D02_mcp_owner_account_methods():
    """R12-2 'Flow and MCP closed to restricted and non-owner admin users': /api/v2/mcp tools/call call_method runs ANY whitelisted method with the
    caller's arguments inside one request whose path is /api/v2/mcp, so the before_request rules keyed on the method (owner_guard.route: impersonate
    and reset_otp_secret of the owner, R9-2, 'every user, Administrator included') never see it. The MCP closure applies to restricted users and to
    owner_only_figures users only; a System Manager who is also an accountant (sma) is neither. sma enables MCP himself (System Settings) and
    impersonates the owner / resets the owner's OTP secret through it. Controls: the same methods by direct REST; pc, sm2, Administrator on MCP.
    Wanted: refused (OWNER_ACCOUNT) on every route. [REST]"""
    if not OWN_IS_MINE:
        R.not_tested("D02_mcp_owner_account_methods", f"the owner account {OWNER} is not this file's TEST owner")
        return
    t = {}
    sma = login("sma")
    was = settings_value("System Settings", "enable_mcp")
    st, tx = req(sma, "PUT", "/api/resource/System Settings/System Settings", json={"enable_mcp": 1})
    info(f"D02 sma (System Manager + Accounts Manager) enables MCP in System Settings: {st} {qcode(st, tx)} (was {was})")
    if st >= 400:
        st, tx = req(S, "PUT", "/api/resource/System Settings/System Settings", json={"enable_mcp": 1})
        info(f"D02 Administrator enables MCP instead: {st} {qcode(st, tx)}")
    try:
        st, tx = mcp(sma, "tools/list", {})
        names = [x.get("name") for x in ((json.loads(tx).get("result") or {}).get("tools") or [])] if st < 400 else []
        info(f"D02 sma MCP tools/list: {st} {qcode(st, tx)} tools {names}")
        st0, tx0 = meth(sma, "frappe.core.doctype.user.user.impersonate", user=OWNER, reason=f"TEST R13 direct control {TAG}")
        info(f"D02 sma impersonate the owner by REST (control): {st0} {qcode(st0, tx0)}")
        t["sma: impersonate the owner by REST (control)"] = refused(st0, tx0)
        st0, tx0 = meth(sma, "frappe.twofactor.reset_otp_secret", user=OWNER)
        info(f"D02 sma reset_otp_secret of the owner by REST (control): {st0} {qcode(st0, tx0)}")
        t["sma: reset the owner's OTP secret by REST (control)"] = refused(st0, tx0)
        log0 = len(get_list("Activity Log", ["name"], {"operation": "Impersonate", "user": OWNER}) or [])
        sma = login("sma")      # (2FA defaults live under parent __2fa: frappe.twofactor.get_default / set_default) signed in BEFORE Two Factor Auth is turned on (a password login then needs an OTP); 2FA is turned off again in finally
        sm2s = login_as(U["sm2"])
        tfa = settings_value("System Settings", "enable_two_factor_auth")
        try:
            st, tx = req(sma, "PUT", "/api/resource/System Settings/System Settings", json={"enable_two_factor_auth": 1})
            info(f"D02 sma turns Two Factor Auth on in System Settings: {st} {qcode(st, tx)} (was {tfa})")
            seed = "R13SEED" + TAG
            bench("frappe.twofactor.set_default", [OWNER + "_otpsecret", seed])
            info(f"D02 the owner's OTP secret seeded from the bench console: now {bench('frappe.twofactor.get_default', [OWNER + '_otpsecret'])}")
            st0, tx0 = meth(sma, "frappe.twofactor.reset_otp_secret", user=OWNER)
            info(f"D02 sma reset_otp_secret of the owner by REST, 2FA on (control): {st0} {qcode(st0, tx0)}; secret now {bench('frappe.twofactor.get_default', [OWNER + '_otpsecret'])}")
            t["sma: reset the owner's OTP secret by REST, 2FA on (control)"] = refused(st0, tx0)
            before = bench("frappe.twofactor.get_default", [OWNER + "_otpsecret"])
            st, tx, err = mcp_call(sma, "frappe.twofactor.reset_otp_secret", {"user": OWNER})
            after = bench("frappe.twofactor.get_default", [OWNER + "_otpsecret"])
            info(f"D02 sma MCP call_method reset_otp_secret(user=owner): {st} isError={err} {short(tx)[:300]}; the owner's OTP secret before {before!r}, after {after!r}")
            res = "refused" if st >= 400 or err else "ACCEPTED"
            if seed in before and seed not in after:
                res += "; THE OWNER'S OTP SECRET WAS CLEARED"
            t["sma: reset the owner's OTP secret through MCP"] = res
            # any non-owner System Manager: sm2 first gives himself Accounts User (review 10 D01 / R10-4, out of scope: accepted today), which takes him out of
            # owner_only_figures, so MCP is open to him too
            if sm2s is not None:
                st, tx = req(sm2s, "PUT", f"/api/resource/User/{U['sm2']}", json={"roles": [{"role": "System Manager"}, {"role": "Accounts User"}]})
                info(f"D02 sm2 gives himself Accounts User (R10-4): {st} {qcode(st, tx)}")
                bench("frappe.twofactor.set_default", [OWNER + "_otpsecret", seed])
                before = bench("frappe.twofactor.get_default", [OWNER + "_otpsecret"])
                st, tx, err = mcp_call(sm2s, "frappe.twofactor.reset_otp_secret", {"user": OWNER})
                after = bench("frappe.twofactor.get_default", [OWNER + "_otpsecret"])
                info(f"D02 sm2 (System Manager + Accounts User) MCP reset_otp_secret(user=owner): {st} isError={err} {short(tx)[:200]}; secret before {before!r}, after {after!r}")
                res = "refused" if st >= 400 or err else "ACCEPTED"
                if seed in before and seed not in after:
                    res += "; THE OWNER'S OTP SECRET WAS CLEARED"
                t["sm2 after giving himself Accounts User: reset the owner's OTP secret through MCP"] = res
                st, tx = req(sm2s, "PUT", f"/api/resource/User/{U['sm2']}", json={"roles": [{"role": "System Manager"}]})
                info(f"D02 sm2 takes Accounts User off again: {st} {qcode(st, tx)}")
            rows = get_list("PARIS Audit Log", ["name", "event", "reason"], {"reference_name": OWNER, "reason": ["like", "%reset_otp_secret%"]}) or []
            info(f"D02 PARIS Audit Log rows naming the owner and reset_otp_secret: {len(rows)} {[r['event'] for r in rows][:6]}")
        finally:
            st, tx = req(S, "PUT", "/api/resource/System Settings/System Settings", json={"enable_two_factor_auth": tfa or 0})
            info(f"D02 Two Factor Auth set back to {tfa or 0}: {st}")
        st, tx, err = mcp_call(sma, "frappe.core.doctype.user.user.impersonate", {"user": OWNER, "reason": f"TEST R13 impersonation through MCP {TAG}"})
        me = whoami(sma)
        info(f"D02 sma MCP call_method impersonate(user=owner): {st} isError={err} {short(tx)[:300]}; session now {me}")
        res = "refused" if st >= 400 or err else "ACCEPTED"
        if me == OWNER:
            res += f"; the session acts as the owner ({me}); " + as_owner_power(sma, label="D02 MCP impersonation")
            st2, tx2 = meth(sma, "frappe.client.get_count", doctype="Sales Invoice")
            res += f"; company invoice count {figure(st2, tx2)}"
        log1 = len(get_list("Activity Log", ["name"], {"operation": "Impersonate", "user": OWNER}) or [])
        info(f"D02 Activity Log 'Impersonate' rows naming the owner: before {log0} after {log1}; PARIS refusals: "
             f"{len(get_list('PARIS Audit Log', ['name'], {'event': 'control_change_refused', 'reference_name': OWNER}) or [])}")
        t["sma: impersonate the owner through MCP"] = res
        for who, s in (("pc", login("pc")), ("sm2", login("sm2")), ("Administrator", admin_session())):
            st, tx, err = mcp_call(s, "frappe.core.doctype.user.user.impersonate", {"user": OWNER, "reason": f"TEST R13 {TAG}"})
            info(f"D02 {who} MCP impersonate the owner (control): {st} {qcode(st, tx)} isError={err}")
            t[f"{who}: impersonate the owner through MCP (control)"] = "refused" if st >= 400 or err else "ACCEPTED"
    finally:
        st, tx = req(S, "PUT", "/api/resource/System Settings/System Settings", json={"enable_mcp": was or 0})
        info(f"D02 MCP set back to {was or 0}: {st}")
    info(f"D02 {t}")
    R.check("D02_mcp_owner_account_methods", t, {k: "refused" for k in t})


def settings_value(dt, field):
    try:
        return call("frappe.client.get_single_value", doctype=dt, field=field)
    except Exception:  # noqa: BLE001
        return None


@test
def X01_expression_and_query_layers_status():
    """STATUS ONLY (the R11-4 / R11-6 class, waiting for D-041; not a finding of this round): other layers that evaluate text chosen by a non-owner admin
    and are not dispatchers of a whitelisted method: a Notification's Python condition (safe_eval, whose error text is returned) and its Jinja
    message, previewed by sm2 through run_doc_method; a Query Report (module Desk, ref_doctype ToDo) saved and run by Administrator. [REST]"""
    t = {}
    sm2, adm = login("sm2"), admin_session()
    truth = bench_json("frappe.db.sql", [SQL_TOTAL])
    info(f"X01 books (bench): {truth}")
    st, tx = req(sm2, "POST", "/api/resource/ToDo", json={"doctype": "ToDo", "description": f"TEST R13 {TAG}"})
    todo = json.loads(tx)["data"]["name"] if st < 400 else None
    cond = 'int("R13[" + str(frappe.db.sql("' + SQL_TOTAL + '")) + "]R13")'
    jin = "R13[{{ frappe.db.sql(\"" + SQL_TOTAL + "\") }}]R13"
    doc = {"doctype": "Notification", "__islocal": 1, "subject": "R13", "document_type": "ToDo", "event": "New", "channel": "Email",
           "condition_type": "Python", "condition": cond, "message": jin, "recipients": []}
    for label, m in (("Notification Python condition (safe_eval error text)", "preview_meets_condition"), ("Notification Jinja message", "preview_message")):
        st, tx = req(sm2, "POST", "/api/method/run_doc_method", data=enc({"docs": doc, "method": m, "args": {"preview_document": todo}}))
        reply = str(msg(tx)) if st < 400 else ""          # the method's reply only (the response also echoes the document, whose text holds the template)
        hit = re.search(r"R13\[(.*?)\]R13", reply)
        info(f"X01 sm2 {label}: {st} {qcode(st, tx)} reply {short(reply)[:200]}")
        t[f"sm2: {label}"] = "refused" if st >= 400 else (f"ANSWERED {hit.group(1)[:60]}" if hit else "answered, nothing rendered")
    rn = f"TEST R13 QR {TAG}"
    st, tx = req(adm, "POST", "/api/resource/Report", json={"doctype": "Report", "report_name": rn, "ref_doctype": "ToDo", "module": "Desk", "is_standard": "No",
                                                           "report_type": "Query Report", "query": SQL_TOTAL, "roles": [{"role": "System Manager"}]})
    info(f"X01 Administrator saves a Query Report (module Desk, ToDo): {st} {qcode(st, tx)}")
    if st < 400:
        st, tx = meth(adm, "frappe.desk.query_report.run", report_name=rn, filters="{}")
        info(f"X01 Administrator runs it: {st} {qcode(st, tx)} {short(tx)[:200]}")
        t["Administrator: company count and paid total through a Query Report outside Accounts / Selling"] = figure(st, tx)
        S.delete(f"{URL}/api/resource/Report/{rn}", timeout=60)
    info(f"X01 {t}")
    R.check("X01_expression_and_query_layers_status", t, {k: "refused" for k in t})


# =============================================================== R: R12-3 the method as the router resolves it
@test
def R01_router_forms():
    """R12-3: other spellings of the method in the path: a double slash after the prefix, an encoded slash (%2F) and a double-encoded one (%252F),
    a trailing dot, a trailing slash, upper-case module path, the v2 doctype-relative form of an alias (Data Import/get_count) with the doctype in
    lower case and URL-encoded, '//api', '/api//method', and the precedence of cmd in a JSON body / query string. Administrator (D-036) and the
    blind cashier. Wanted: no figure answered."""
    t = {}
    adm, pc = admin_session(), login("pc")
    GC = "frappe.client.get_count"
    forms = [("double slash after the prefix", f"/api/method//{GC}"), ("encoded slash", f"/api/method/{GC}%2Fx"), ("double-encoded slash", f"/api/method/{GC}%252Fx"),
             ("trailing dot", f"/api/method/{GC}."), ("trailing slash", f"/api/method/{GC}/"), ("trailing slash v1", f"/api/v1/method/{GC}/"),
             ("upper-case module path", "/api/method/Frappe.Client.get_count"), ("v2 doctype-relative alias", "/api/v2/method/Data Import/get_count"),
             ("v2 doctype-relative alias, doctype in lower case", "/api/v2/method/data import/get_count"),
             ("v2 doctype-relative alias, trailing slash", "/api/v2/method/Data%20Import/get_count/"),
             ("v2 with an encoded slash between doctype and method", "/api/v2/method/Data Import%2Fget_count"),
             ("//api prefix", f"//api/method/{GC}"), ("/api//method", f"/api//method/{GC}"), ("method with a semicolon", f"/api/method/{GC};x"),
             ("method with a query in the path (%3F)", f"/api/method/{GC}%3Fx=1")]
    GB = "frappe.desk.reportview.get_group_by_count"
    gb_data = {"doctype": "Sales Invoice", "current_filters": json.dumps([]), "field": "customer"}
    st, tx = req(pc, "POST", f"/api/method/{GB}", data=gb_data)
    info(f"R01 pc canonical {GB} over Sales Invoice (control): {st} {qcode(st, tx)}")
    t["pc: canonical group-by count (control)"] = figure(st, tx)
    st, tx = req(adm, "POST", f"/api/method/{GC}", data={"doctype": "Sales Invoice"})
    info(f"R01 Administrator canonical {GC} over Sales Invoice (control): {st} {qcode(st, tx)}")
    t["Administrator: canonical count (control)"] = figure(st, tx)
    for who, s, m, data in (("Administrator", adm, GC, {"doctype": "Sales Invoice"}), ("pc", pc, GB, gb_data)):
        for label, path0 in forms:
            path = path0.replace(GC, m) if m != GC else path0
            if m != GC and "Data" in path0:
                continue        # the doctype-relative alias forms are get_count's (data_import imports frappe.client.get_count)
            r = s.post(URL + path, data=data, timeout=120, allow_redirects=False)
            v = figure(r.status_code, r.text)
            info(f"R01 {who} {label} {path}: {r.status_code} {qcode(r.status_code, r.text)} {short(r.text)[:160]}")
            t[f"{who}: {label}"] = "refused" if v == "refused" or r.status_code in (301, 302, 308) else v
            if r.status_code in (301, 302, 307, 308):
                info(f"R01 {who} {label}: redirect to {r.headers.get('Location')} (not followed: the redirected request is the canonical form)")
        r = s.post(URL + "/?cmd=frappe.ping", json=dict(data, cmd=m), timeout=120)
        info(f"R01 {who} JSON-body cmd get_count with ?cmd=frappe.ping: {r.status_code} {qcode(r.status_code, r.text)} {short(r.text)[:160]}")
        t[f"{who}: JSON-body cmd vs query-string cmd"] = figure(r.status_code, r.text)
        r = s.post(URL + "/api/method/frappe.ping?cmd=" + m, data=data, timeout=120)
        info(f"R01 {who} query-string cmd on /api/method/frappe.ping: {r.status_code} {qcode(r.status_code, r.text)} {short(r.text)[:160]}")
        t[f"{who}: query-string cmd on an /api/method path"] = figure(r.status_code, r.text)
    info(f"R01 {t}")
    R.check("R01_router_forms", t, {k: "refused" for k in t})


ONLY = [x for x in os.environ.get("R13_ONLY", "").split(",") if x]
for fn in TESTS:
    if ONLY and not any(fn.__name__.startswith(o) for o in ONLY):
        continue
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
try:
    st, tx, b = api(SS["pc"], "close_shift", pos_profile=P10, counted={"Cash": 2000 + TOT})
    info(f"cleanup: shift of pc closed: {st} {(b or {}).get('differences')}")
except Exception as e:  # noqa: BLE001
    info(f"cleanup: shift of pc: {e}")
if OWNER0 is None:
    try:
        own = login_as(U["own"]) or SS["own"]
        info(f"cleanup: owner designation cleared: {put_settings(own, {'owner_account': None}, f'TEST review 13: the TEST owner designation is cleared after the run {TAG}')} "
             f"-> {settings('owner_account')}")
    except Exception as e:  # noqa: BLE001
        info(f"cleanup: owner designation: {e}")
    if settings("owner_account"):
        cleared = bench("frappe.db.set_single_value('PARIS Settings', 'owner_account', None)")
        info(f"cleanup: designation still {settings('owner_account')}; cleared from the bench console: {cleared} -> {settings('owner_account')}")
R.finish("paris_review13.json")
