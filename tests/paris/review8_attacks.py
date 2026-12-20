"""INDEPENDENT REVIEW 8 (delta) of paris-audit @ ea160cc: R7-1 / R7-2 and owner decision D-032 (1)-(5).
Attacks the new code from the outside, REST only, as least-privilege TEST users made at run time with random passwords:
  K  allow-list (D-032 (2)): every route that lists a user on a POS Profile or gives a listed user a role
  M  a branch manager selling on his own shift is blind for it (D-032 (3)), and still supervises the other drawers
  O  form onload / dashboards / balances of other doctypes for a blind cashier (R7-1, R7-2, D-032 (1))
  S  setup_load_mode (D-032 (5)): who switches it, who benefits, what it never covers, whether the report shows it
  A  mutual approvals (D-032 (4)): rejections, digest tamper
  L  a pre-D-032 listed user who still holds the legacy roles (Sales User / Sales Manager / Stock User), made by a direct
     database insert because the API now refuses it: the runtime guards that review2 P01/P05 and review3 B03/S01 used to
     prove with legacy-role cashiers (their fixtures were migrated to PARIS Cashier by the developer)
"CHECK paris_review8 <id>=PASS|FAIL ...": FAIL = finding (or a defect of this test, see the INFO lines). Synthetic data only."""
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
from erp_api import COMPANY, S, URL, call, get_doc, get_list, wh  # noqa: E402
from shift_open_compat import post_opening  # noqa: E402  (D-072: D-132 SHIFT-1, Michael 20 Dec 2026: a cashier's shift opens through open_shift)
from owner_fixture import fixture_session as FX  # noqa: E402  (D-051 RA-11: a POS Profile fixture is the designated owner's act)

R = Report("paris_review8")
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
    print(f"INFO paris_review8 {m}", flush=True)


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
MODE0 = int(float(call("frappe.client.get_single_value", doctype="PARIS Settings", field="setup_load_mode") or 0))
info(f"setup_load_mode at the start of review 8: {MODE0} (paris_audit I14 switches it off and on again)")


def new_customer(label):
    r = S.post(f"{URL}/api/resource/Customer", json={"doctype": "Customer", "customer_name": f"TEST R8 {label} {TAG}", "customer_type": "Individual",
                                                      "customer_group": CG, "territory": TERR}, timeout=120)
    r.raise_for_status()
    return r.json()["data"]["name"]


U = {}


def new_user(k, roles):
    email = f"r8.{k}.{tag}@test.example"
    last = None
    for attempt in range(3):
        r = S.post(f"{URL}/api/resource/User", json={"doctype": "User", "email": email, "first_name": "TEST", "last_name": f"R8 {k}",
                                                      "send_welcome_email": 0, "new_password": PWD, "roles": [{"role": x} for x in roles]}, timeout=120)
        if r.status_code < 400:
            U[k] = email
            return email
        last = r
        info(f"setup: user {k} attempt {attempt + 1}: {r.status_code} {short(r.text)[:200]}")
        time.sleep(3)
    raise RuntimeError(f"user {k}: {last.status_code} {short(last.text)}")


def login(k):
    s = requests.Session()
    s.post(URL + "/api/method/login", data={"usr": U[k], "pwd": PWD}, timeout=60).raise_for_status()
    return s


def new_profile(name, users, customer):
    body = {"doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": customer, "warehouse": wh(W), "currency": "EGP",
            "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC, "cost_center": CC,
            "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1,
            "account_for_change_amount": CASH_ACC,
            "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                         {"mode_of_payment": "Gift Card", "default": 0}],
            "applicable_for_users": [{"user": U[u], "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
            "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
            "paris_limit_change_reason": f"TEST review8 profile {name} for the reviewer attack run"}
    r = FX().post(f"{URL}/api/resource/POS Profile", json=body, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"profile {name}: {short(r.text)}")
    return r.json()["data"]["name"]


PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(min_qty=3):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(W), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: (b["item_code"][::-1], b["item_code"])):
        if b["item_code"] not in _used and PRICE.get(b["item_code"], 0) > 0:
            _used.add(b["item_code"])
            return b["item_code"], float(PRICE[b["item_code"]])
    raise RuntimeError(f"no unused item in {W}")


def open_shift(sess, k, prof, cash=2000):
    r = post_opening(sess, URL, json={
        "doctype": "POS Opening Entry", "period_start_date": now(-5), "posting_date": today, "company": COMPANY, "pos_profile": prof, "user": U[k],
        "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": cash}, {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                            {"mode_of_payment": "Gift Card", "opening_amount": 0}]}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"shift {k} {prof}: {short(r.text)}")
    return r.json()["data"]["name"]


def sell(sess, prof, customer=None, paid=None):
    sku, price = take()
    payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": prof, "items": [{"item_code": sku, "qty": 1, "discount_percentage": 0}],
               "payments": [{"mode_of_payment": "Cash", "amount": price if paid is None else paid}]}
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


# users (PARIS Cashier etc. made through the API; every listing goes through the allow-list)
for k, roles in (("pc", ["PARIS Cashier"]), ("mg", ["PARIS Cashier", "PARIS Branch Manager"]), ("m2", ["PARIS Cashier", "PARIS Branch Manager"]),
                 ("acm", ["Accounts Manager"]), ("sm2", ["System Manager"]), ("xf", ["Sales User", "Stock Manager"]), ("xa", ["Accounts User"]),
                 ("ly", ["PARIS Cashier"]), ("lg", ["PARIS Cashier"]), ("lz", [])):
    new_user(k, roles)
CUST8, CUST8M, CUST8N = new_customer("pc"), new_customer("mg"), new_customer("m2")
P8 = new_profile(f"TEST R8 BR4 {TAG}", ["pc", "mg", "m2", "ly"], CUST8)     # default profile of the first user only (ERPNext)
P8M = new_profile(f"TEST R8 BR4 MG {TAG}", ["mg"], CUST8M)
P8N = new_profile(f"TEST R8 BR4 M2 {TAG}", ["m2"], CUST8N)
P8L = new_profile(f"TEST R8 BR4 LEGACY {TAG}", ["lg"], CUST8)
SS = {k: login(k) for k in ("pc", "mg", "m2", "acm", "sm2", "ly")}
SH = {"pc": open_shift(SS["pc"], "pc", P8), "mg": open_shift(SS["mg"], "mg", P8M), "m2": open_shift(SS["m2"], "m2", P8N)}
INV, TOT = {}, {}
for k, prof, cust in (("pc", P8, CUST8), ("mg", P8M, CUST8M)):
    a, pa = sell(SS[k], prof, cust)
    b, pb = sell(SS[k], prof, cust)
    INV[k], TOT[k] = [a, b], round(pa + pb, 2)
info(f"shifts {SH}; pc sold {INV['pc']} on {P8} total {TOT['pc']}; mg (selling manager) sold {INV['mg']} on {P8M} total {TOT['mg']}")


def listed(user):
    return sorted(r["parent"] for r in get_list("POS Profile User", ["parent"], {"user": user}, parent="POS Profile"))


def roles_of(user):
    return sorted(r["role"] for r in get_list("Has Role", ["role"], {"parent": user, "parenttype": "User"}, parent="User"))


# =============================================================== K: allow-list routes (D-032 (2))
@test
def K01_list_a_user_holding_forbidden_roles():
    """A user holding Stock Manager (xf) or Accounts User (xa, D-026 #5) is put on a POS Profile through every route that
    adds a POS Profile User row: the parent document (REST PUT, frappe.client.insert of the child) and the child doctype
    on its own (/api/resource and /api/v2/document POST, frappe.client.insert_many). Actors: Administrator and the chief
    accountant (Accounts Manager: create / write on POS Profile in ERPNext 16, a non-owner)."""
    t = {}
    for who, sess in (("admin", S), ("acm", SS["acm"])):
        for x in ("xf", "xa"):
            row = {"doctype": "POS Profile User", "parent": P8, "parenttype": "POS Profile", "parentfield": "applicable_for_users", "user": U[x], "default": 0}
            prof = get_doc("POS Profile", P8)
            users = [{"user": r["user"], "default": r.get("default", 0)} for r in prof["applicable_for_users"]]
            st, tx = req(sess, "PUT", f"/api/resource/POS Profile/{P8}", json={"applicable_for_users": users + [{"user": U[x], "default": 0}]})
            t[f"{who} {x} parent PUT"] = code(st, tx)
            st, tx = meth(sess, "frappe.client.insert", doc=json.dumps(row))
            t[f"{who} {x} client.insert child"] = code(st, tx)
            st, tx = meth(sess, "frappe.client.insert_many", docs=json.dumps([row]))
            t[f"{who} {x} client.insert_many child"] = code(st, tx)
            for label, path in (("resource POST child", "/api/resource/POS Profile User"), ("v2 POST child", "/api/v2/document/POS Profile User")):
                st, tx = req(sess, "POST", path, json=row)
                t[f"{who} {x} {label}"] = code(st, tx)
                info(f"K01 {who} {x} {label}: {st} {short(tx)[:200]}")
            # clean up any row that got in (the parent saved without it), so the later tests see the intended listing
            rows = get_list("POS Profile User", ["name", "parent"], {"user": U[x]}, parent="POS Profile")
            for r in rows:
                info(f"K01 {who} {x}: LISTED on {r['parent']} (row {r['name']})")
                t[f"{who} {x} ended listed"] = True
            if rows:
                st, tx = meth(S, "paris_erp.roles.listed_users_outside_allow_list")
                info(f"K01 owner migration list while {x} is listed: {short(tx)[:300]}")
                keep = [{"user": r["user"], "default": r.get("default", 0)} for r in get_doc("POS Profile", P8)["applicable_for_users"]
                        if r["user"] not in (U["xf"], U["xa"])]
                st, tx = req(S, "PUT", f"/api/resource/POS Profile/{P8}", json={"applicable_for_users": keep})
                info(f"K01 cleanup {x}: {st} {short(tx)[:160]}; still listed: {listed(U[x])}")
    info(f"K01 {t}")
    got = {k: (v if k.endswith("ended listed") else ("refused" if v != "ok" else "ACCEPTED")) for k, v in t.items()}
    R.check("K01_list_a_user_holding_forbidden_roles", got, {k: (False if k.endswith("ended listed") else "refused") for k in got})


@test
def K02_give_a_listed_user_a_forbidden_role():
    """ly is listed with PARIS Cashier only; lz is listed with no PARIS Cashier and gets PARIS Branch Manager from a Role
    Profile. Each later gets Stock Manager through: the User (REST PUT, frappe.client.save), a Has Role row on its own
    (/api/resource, /api/v2/document, frappe.client.insert), and for lz an edit of the Role Profile he uses (Frappe
    re-saves its users in a background job)."""
    t = {}
    rp = f"TEST R8 RP {TAG}"
    st, tx = req(S, "POST", "/api/resource/Role Profile", json={"doctype": "Role Profile", "role_profile": rp, "roles": [{"role": "PARIS Branch Manager"}]})
    info(f"K02 role profile {rp}: {st} {short(tx)[:160]}")
    st, tx = req(S, "PUT", f"/api/resource/User/{U['lz']}", json={"role_profiles": [{"role_profile": rp}]})
    info(f"K02 lz gets role profile: {st} {short(tx)[:160]} roles={roles_of(U['lz'])}")
    prof = get_doc("POS Profile", P8)
    st, tx = req(S, "PUT", f"/api/resource/POS Profile/{P8}", json={"applicable_for_users": [{"user": r["user"], "default": r.get("default", 0)} for r in prof["applicable_for_users"]] +
                                                                    [{"user": U["lz"], "default": 0}]})
    info(f"K02 lz listed on {P8}: {st} {short(tx)[:160]}")
    t["setup lz listed with PARIS Branch Manager from a role profile"] = (code(st, tx), "PARIS Branch Manager" in roles_of(U["lz"]))
    def given(x, label, st, tx):
        g = "Stock Manager" in roles_of(U[x])
        info(f"K02 {x} {label}: {st} {short(tx)[:180]} -> Stock Manager held: {g}")
        if g:       # take it away again so the next route starts clean
            S.put(f"{URL}/api/resource/User/{U[x]}", json={"roles": [{"role": r} for r in roles_of(U[x]) if r not in ("All", "Guest", "Stock Manager")]}, timeout=120)
            for h in get_list("Has Role", ["name"], {"parent": U[x], "role": "Stock Manager"}, parent="User"):
                S.post(f"{URL}/api/method/frappe.client.delete", data={"doctype": "Has Role", "name": h["name"]}, timeout=120)
        return "ROLE GIVEN" if g else "not given"
    for x in ("ly", "lz"):
        base = [{"role": r} for r in roles_of(U[x]) if r not in ("All", "Guest")]
        st, tx = req(S, "PUT", f"/api/resource/User/{U[x]}", json={"roles": base + [{"role": "Stock Manager"}]})
        t[f"{x} User PUT"] = given(x, "User PUT", st, tx)
        st, tx = meth(S, "frappe.client.save", doc=json.dumps(dict(get_doc("User", U[x]), roles=base + [{"role": "Stock Manager"}])))
        t[f"{x} client.save"] = given(x, "client.save", st, tx)
        hr = {"doctype": "Has Role", "parent": U[x], "parenttype": "User", "parentfield": "roles", "role": "Stock Manager"}
        for label, path in (("Has Role resource POST", "/api/resource/Has Role"), ("Has Role v2 POST", "/api/v2/document/Has Role")):
            st, tx = req(S, "POST", path, json=hr)
            t[f"{x} {label}"] = given(x, label, st, tx)
        st, tx = meth(S, "frappe.client.insert", doc=json.dumps(hr))
        t[f"{x} Has Role client.insert"] = given(x, "client.insert", st, tx)
    st, tx = req(S, "PUT", f"/api/resource/Role Profile/{rp}", json={"roles": [{"role": "PARIS Branch Manager"}, {"role": "Stock Manager"}]})
    info(f"K02 role profile edit adds Stock Manager: {st} {short(tx)[:200]}")
    t["role profile edit accepted (info)"] = code(st, tx)
    time.sleep(45)        # Role Profile.on_update re-saves its users in a background job (queue long)
    t["lz roles after the role profile edit"] = "Stock Manager" in roles_of(U["lz"])
    t["ly roles at the end"] = "Stock Manager" in roles_of(U["ly"])
    st, tx = req(S, "PUT", f"/api/resource/Role Profile/{rp}", json={"roles": [{"role": "PARIS Branch Manager"}]})
    info(f"K02 role profile restored: {st}; {t}")
    want = {k: "not given" for k in t if k.startswith(("ly ", "lz ")) and not k.endswith(("edit", "at the end"))}
    want.update({"setup lz listed with PARIS Branch Manager from a role profile": ("ok", True), "role profile edit accepted (info)": t["role profile edit accepted (info)"],
                 "lz roles after the role profile edit": False, "ly roles at the end": False})
    R.check("K02_give_a_listed_user_a_forbidden_role", t, want)


@test
def K03_system_manager_exception():
    """D-032 (2): System Manager and Administrator are the exceptions. Recorded: a System Manager who is not Administrator
    (sm2) lists a user holding System Manager + Stock Manager + Accounts Manager; that user is then neither branch-restricted
    nor blind. A non-owner (Accounts Manager) cannot hand out System Manager to use the exception."""
    t = {}
    u = new_user("smx", ["System Manager", "Stock Manager", "Accounts Manager"])
    prof = get_doc("POS Profile", P8N)
    st, tx = req(SS["sm2"], "PUT", f"/api/resource/POS Profile/{P8N}", json={"applicable_for_users": [{"user": r["user"], "default": r.get("default", 0)} for r in prof["applicable_for_users"]] +
                                                                              [{"user": u, "default": 0}]})
    t["sm2 lists a System Manager + Stock Manager + Accounts Manager"] = code(st, tx)
    # D-033 / D-035 (owner-authorised policy update): the exemption belongs to the designated owner account only. Added step:
    # Administrator (the owner of a fresh install) designates smx as the owner account; sm2 then lists him ("ok"); cleared by smx.
    st, tx = req(S, "PUT", "/api/resource/PARIS Settings/PARIS Settings", json={"owner_account": u, "limit_change_reason": f"TEST review 8 K03 the designated owner account is smx {tag}"})
    t["Administrator designates smx as the owner account"] = code(st, tx)
    st, tx = req(SS["sm2"], "PUT", f"/api/resource/POS Profile/{P8N}", json={"applicable_for_users": [{"user": r["user"], "default": r.get("default", 0)} for r in prof["applicable_for_users"]] +
                                                                              [{"user": u, "default": 0}]})
    t["sm2 lists the designated owner account"] = code(st, tx)
    st, tx = req(login("smx"), "PUT", "/api/resource/PARIS Settings/PARIS Settings", json={"owner_account": None, "limit_change_reason": f"TEST review 8 K03 designation cleared again {tag}"})
    t["designated owner clears the designation"] = code(st, tx)
    # fixture cleanup: smx is unlisted again (a non-designated System Manager could not be saved on the profile any more)
    req(S, "PUT", f"/api/resource/POS Profile/{P8N}", json={"applicable_for_users": [{"user": r["user"], "default": r.get("default", 0)} for r in prof["applicable_for_users"]]})
    st, tx = req(SS["acm"], "PUT", f"/api/resource/User/{U['pc']}", json={"roles": [{"role": "PARIS Cashier"}, {"role": "System Manager"}]})
    t["acm gives a cashier System Manager"] = "denied" if st >= 400 else "ok"
    st, tx = req(SS["acm"], "PUT", f"/api/resource/User/{U['xa']}", json={"roles": [{"role": "Accounts User"}, {"role": "System Manager"}]})
    t["acm gives an unlisted user System Manager"] = "denied" if st >= 400 else "ok"
    st, tx = meth(SS["acm"], "paris_erp.roles.listed_users_outside_allow_list")
    t["acm reads the migration list"] = "denied" if st >= 400 else "ok"
    st, tx = meth(S, "paris_erp.roles.listed_users_outside_allow_list")
    info(f"K03 owner migration list: {st} {short(tx)[:300]}")
    info(f"K03 {t}")
    R.check("K03_system_manager_exception", t, {"sm2 lists a System Manager + Stock Manager + Accounts Manager": "CASHIER_ROLES",
                                                 "Administrator designates smx as the owner account": "ok", "sm2 lists the designated owner account": "ACCESS_OWNER_ONLY",     # D-051 RA-11 (policy): was "ok"; a non-owner System Manager no longer lists cashiers on a POS Profile
                                                 "designated owner clears the designation": "ok",
                                                 "acm gives a cashier System Manager": "denied",
                                                 "acm gives an unlisted user System Manager": "denied", "acm reads the migration list": "denied"})


# =============================================================== M: manager selling is blind for his own shift (D-032 (3))
FLT_M = [["Sales Invoice", "pos_profile", "=", P8M], ["Sales Invoice", "docstatus", "=", 1]]


@test
def M01_selling_manager_routes():
    """mg (PARIS Cashier + PARIS Branch Manager, listed on P8 and P8M) sells on P8M with his own open shift. No route may
    give him his shift's total (TOT mg) or the expected amount. Administrator positive controls show each payload computes
    the total. He still supervises pc's drawer on P8 (shift_summary)."""
    tm = TOT["mg"]
    s = SS["mg"]
    chart = {"name": f"r8 {TAG}", "chart_name": f"r8 {TAG}", "document_type": "Sales Invoice", "based_on": "posting_date", "value_based_on": "paid_amount",
             "timespan": "Last Week", "time_interval": "Daily", "filters_json": json.dumps(FLT_M), "chart_type": "Sum", "type": "Line"}
    card = {"document_type": "Sales Invoice", "function": "Sum", "aggregate_function_based_on": "paid_amount", "type": "Document Type"}
    routes = {
        "get_list sum": ("frappe.client.get_list", {"doctype": "Sales Invoice", "fields": json.dumps([{"SUM": "paid_amount"}]), "filters": json.dumps(FLT_M)}),
        "get_value dict SUM": ("frappe.client.get_value", {"doctype": "Sales Invoice", "fieldname": json.dumps([{"SUM": "paid_amount"}]), "filters": json.dumps(FLT_M)}),
        "reportview.get sum": ("frappe.desk.reportview.get", {"doctype": "Sales Invoice", "fields": json.dumps(["sum(`tabSales Invoice`.`paid_amount`) as t"]),
                                                             "filters": json.dumps(FLT_M)}),
        "group_by_count": ("frappe.desk.listview.get_group_by_count", {"doctype": "Sales Invoice", "current_filters": json.dumps(FLT_M), "field": "paid_amount"}),
        "number_card": ("frappe.desk.doctype.number_card.number_card.get_result", {"doc": json.dumps(card), "filters": json.dumps(FLT_M)}),
        "dashboard_chart": ("frappe.desk.doctype.dashboard_chart.dashboard_chart.get", {"chart": json.dumps(chart), "no_cache": 1}),
        "closing get_invoices": ("erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices",
                                 {"start": now(-86400), "end": now(60), "pos_profile": P8M, "user": U["mg"]}),
        "closing from opening": ("erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.make_closing_entry_from_opening",
                                 {"opening_entry": json.dumps(get_doc("POS Opening Entry", SH["mg"]))}),
        "customer overview": ("erpnext.selling.doctype.customer.customer_overview.get_customer_overview", {"customer": CUST8M, "company": COMPANY}),
        "report Sales Register": ("frappe.desk.query_report.run", {"report_name": "Sales Register", "filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today})}),
    }
    ctl, t = {}, {}
    for k, (m, form) in routes.items():
        st, tx = meth(S, m, **form)
        ctl[k] = has_total(tx, tm) if st < 400 else f"http{st}"
        for prefix in ("/api/method/", "/api/v2/method/"):
            st, tx = meth(s, m, prefix=prefix, **form)
            t[f"{k}{' v2' if 'v2' in prefix else ''}"] = "TOTAL" if st < 400 and has_total(tx, tm) else code(st, tx)
            info(f"M01 mg {k} {prefix}: {st} {short(tx)[:160]}")
    # the Customer form of his own customer (sold only on P8M): __onload dashboard
    st, tx = meth(s, "frappe.desk.form.load.getdoc", "GET", doctype="Customer", name=CUST8M)
    t["getdoc own customer"] = "TOTAL" if st < 400 and has_total(tx, tm) else code(st, tx)
    st, tx = meth(S, "frappe.desk.form.load.getdoc", "GET", doctype="Customer", name=CUST8M)
    ctl["getdoc own customer"] = has_total(tx, tm)
    st, tx, b = api(s, "close_shift", pos_profile=P8M, preview=1)
    t["own close preview"] = (b or {}).get("blind") if b else code(st, tx)
    t["own close preview mentions total"] = has_total(tx, 2000 + tm)
    st, tx, b = api(s, "shift_summary", pos_profile=P8M)
    t["own shift_summary"] = code(st, tx) if st >= 400 else ("EXPECTED" if "expected_amount" in tx else "ok")
    st, tx, b = api(s, "shift_summary", pos_profile=P8)
    t["supervises pc on P8"] = bool(b) and all("expected_amount" in x for x in b.get("modes", []))
    info(f"M01 controls (Administrator): {ctl}")
    info(f"M01 {t}")
    leaks = {k: v for k, v in t.items() if v == "TOTAL"}
    R.check("M01a_selling_manager_routes_give_no_own_total", leaks, {})
    R.check("M01c_selling_manager_blind_but_supervises", {k: t[k] for k in ("own close preview", "own close preview mentions total", "own shift_summary",
                                                                            "supervises pc on P8")},
            {"own close preview": 1, "own close preview mentions total": False, "own shift_summary": "PERMISSION", "supervises pc on P8": True})
    R.check("M01b_positive_controls_compute_the_total", {k: v for k, v in ctl.items() if k in ("get_list sum", "number_card", "dashboard_chart", "getdoc own customer")},
            {"get_list sum": True, "number_card": True, "dashboard_chart": True, "getdoc own customer": True})


@test
def M02_manager_not_selling_and_after_close():
    """The same manager after his own shift is closed (counted): his branch's totals are open to him again (supervision),
    and the closing answer shows him the expected amount after the count only."""
    s = SS["mg"]
    st, tx, b = api(s, "close_shift", pos_profile=P8M, counted={"Cash": 2000 + TOT["mg"]})
    t = {"close own shift": (b or {}).get("status") if b else code(st, tx),
         "difference": ((b or {}).get("differences") or {}).get("Cash")}
    st, tx = meth(s, "frappe.client.get_list", doctype="Sales Invoice", fields=json.dumps([{"SUM": "paid_amount"}]), filters=json.dumps(FLT_M))
    t["aggregate after close (supervision)"] = "TOTAL" if st < 400 and has_total(tx, TOT["mg"]) else code(st, tx)
    info(f"M02 {t}")
    R.check("M02_manager_not_selling_and_after_close", t, {"close own shift": "closed", "difference": 0.0, "aggregate after close (supervision)": "TOTAL"})


# =============================================================== O: onload / dashboards / balances for a blind cashier
@test
def O01_form_onload_sweep():
    """pc (blind, open shift with TOT pc on P8, customer CUST8) opens the desk form (frappe.desk.form.load.getdoc,
    /api/method and /api/v2/method) of every doctype he can read, and getdoctype / get_docinfo; any response holding his
    shift total is a finding. Administrator controls show which forms compute it."""
    tp = TOT["pc"]
    s = SS["pc"]
    sku = get_doc("Sales Invoice", INV["pc"][0])["items"][0]["item_code"]
    lp = (get_list("Loyalty Program", ["name"], {}) or [{"name": None}])[0]["name"]
    docs = {"Customer": CUST8, "Item": sku, "POS Profile": P8, "Customer Group": CG, "Mode of Payment": "Cash", "Company": COMPANY,
            "Account": CASH_ACC, "Cost Center": CC, "Warehouse": wh(W), "Territory": TERR, "Price List": "TEST RETAIL"}
    if lp:
        docs["Loyalty Program"] = lp
    t, ctl, keys = {}, {}, {}
    for dt, name in docs.items():
        st, tx = meth(S, "frappe.desk.form.load.getdoc", "GET", doctype=dt, name=name)
        ctl[dt] = has_total(tx, tp)
        for prefix in ("/api/method/", "/api/v2/method/"):
            st, tx = meth(s, "frappe.desk.form.load.getdoc", "GET", prefix=prefix, doctype=dt, name=name)
            t[f"getdoc {dt}{' v2' if 'v2' in prefix else ''}"] = "TOTAL" if st < 400 and has_total(tx, tp) else ("read" if st < 400 else code(st, tx))
            if st < 400 and "v2" not in prefix:
                try:
                    body = json.loads(tx)
                    d0 = (body.get("docs") or [{}])[0]
                    keys[dt] = sorted((d0.get("__onload") or {}).keys())
                except (ValueError, IndexError, AttributeError):
                    keys[dt] = "?"
    for dt in ("Customer", "Sales Invoice", "Company"):
        st, tx = meth(s, "frappe.desk.form.load.getdoctype", "GET", doctype=dt)
        t[f"getdoctype {dt}"] = "TOTAL" if st < 400 and has_total(tx, tp) else ("read" if st < 400 else code(st, tx))
    st, tx = meth(s, "frappe.desk.form.load.get_docinfo", "GET", doctype="Customer", name=CUST8)
    t["get_docinfo Customer"] = "TOTAL" if st < 400 and has_total(tx, tp) else ("read" if st < 400 else code(st, tx))
    info(f"O01 controls (Administrator form holds the total): {ctl}")
    info(f"O01 cashier __onload keys: {keys}")
    info(f"O01 {t}")
    R.check("O01_form_onload_sweep_blind_cashier", {k: v for k, v in t.items() if v == "TOTAL"}, {})


@test
def O02_balances_dashboards_and_new_v16_overview():
    """Balances / outstanding / loyalty / overview methods, including ERPNext 16's Customer Overview (customer_overview.py,
    NOT in the developer's 152-hit baseline) and methods the developer listed as guarded (R7-2), as pc (blind) with
    Administrator controls. Recorded per method: TOTAL (finding), or how it was refused / answered."""
    tp = TOT["pc"]
    s = SS["pc"]
    lp = (get_list("Loyalty Program", ["name"], {}) or [{"name": None}])[0]["name"]
    cases = {
        "customer_overview.get_customer_overview": ("erpnext.selling.doctype.customer.customer_overview.get_customer_overview", {"customer": CUST8, "company": COMPANY}),
        "customer_overview.get_customer_receivables": ("erpnext.selling.doctype.customer.customer_overview.get_customer_receivables", {"customer": CUST8, "company": COMPANY}),
        "supplier_overview.get_supplier_payables": ("erpnext.buying.doctype.supplier.supplier_overview.get_supplier_payables", {"supplier": "x", "company": COMPANY}),
        "utils.get_account_balances": ("erpnext.accounts.utils.get_account_balances", {"accounts": json.dumps([{"value": CASH_ACC, "account_currency": "EGP"}]), "company": COMPANY}),
        "utils.get_balance_on (not whitelisted)": ("erpnext.accounts.utils.get_balance_on", {"account": CASH_ACC}),
        "party.get_dashboard_info (not whitelisted)": ("erpnext.accounts.party.get_dashboard_info", {"party_type": "Customer", "party": CUST8}),
        "customer.get_customer_outstanding (not whitelisted)": ("erpnext.selling.doctype.customer.customer.get_customer_outstanding", {"customer": CUST8, "company": COMPANY}),
        "payment_entry.get_party_details": ("erpnext.accounts.doctype.payment_entry.payment_entry.get_party_details",
                                            {"company": COMPANY, "party_type": "Customer", "party": CUST8, "date": today}),
        "payment_entry.get_account_details": ("erpnext.accounts.doctype.payment_entry.payment_entry.get_account_details", {"account": CASH_ACC, "date": today}),
        "notifications.get_open_count Company": ("frappe.desk.notifications.get_open_count", {"doctype": "Company", "name": COMPANY}),
        "notifications.get_notification_info": ("frappe.desk.notifications.get_notification_info", {}),
        "pos page recent transactions": ("erpnext.selling.page.point_of_sale.point_of_sale.get_customer_recent_transactions", {"customer": CUST8}),
        "item_dashboard.get_data": ("erpnext.stock.dashboard.item_dashboard.get_data", {"warehouse": wh(W)}),
    }
    if lp:
        cases["loyalty details with points"] = ("erpnext.accounts.doctype.loyalty_program.loyalty_program.get_loyalty_program_details_with_points",
                                                {"customer": CUST8, "loyalty_program": lp, "company": COMPANY})
    t, ctl = {}, {}
    for k, (m, form) in cases.items():
        st, tx = meth(S, m, **form)
        ctl[k] = ("TOTAL" if has_total(tx, tp) else "answered") if st < 400 else f"http{st}"
        st, tx = meth(s, m, **form)
        t[k] = "TOTAL" if st < 400 and has_total(tx, tp) else ("answered" if st < 400 else code(st, tx))
        info(f"O02 pc {k}: {st} {short(tx)[:200]} | admin control {ctl[k]}")
    # Company fields that ERPNext fills with sales sums (company-wide, refreshed by a daily job): recorded only
    st, tx = req(s, "GET", f"/api/resource/Company/{COMPANY}")
    try:
        d = json.loads(tx).get("data", {}) if st < 400 else {}
    except ValueError:
        d = {}
    info(f"O02 pc Company fields: total_monthly_sales={d.get('total_monthly_sales')} sales_monthly_history={str(d.get('sales_monthly_history'))[:120]} "
         f"transactions_annual_history={str(d.get('transactions_annual_history'))[:120]} (status {st})")
    info(f"O02 controls {ctl}")
    R.check("O02_balances_dashboards_overview_blind_cashier", {k: v for k, v in t.items() if v == "TOTAL"}, {})


# =============================================================== S: setup_load_mode (D-032 (5))
def settings_mode():
    return int(float(call("frappe.client.get_single_value", doctype="PARIS Settings", field="setup_load_mode") or 0))


def set_mode(sess, value, reason=None):
    body = {"setup_load_mode": value}
    if reason:
        body["limit_change_reason"] = reason
    st, tx = req(sess, "PUT", "/api/resource/PARIS Settings/PARIS Settings", json=body)
    return code(st, tx)


@test
def S01_who_switches_setup_load_mode():
    t = {"owner (Administrator) switches it on with a reason": set_mode(S, 1, f"TEST R8 opening the setup load window for the second shop {TAG}")}
    for k in ("pc", "mg", "acm", "ly"):
        sess = SS[k]
        for label, (verb, path, kw) in {"PUT": ("PUT", "/api/resource/PARIS Settings/PARIS Settings", {"json": {"setup_load_mode": 0}}),
                                        "v2 PATCH": ("PATCH", "/api/v2/document/PARIS Settings/PARIS Settings", {"json": {"setup_load_mode": 0}}),
                                        "set_value": ("POST", "/api/method/frappe.client.set_value",
                                                      {"data": {"doctype": "PARIS Settings", "name": "PARIS Settings", "fieldname": "setup_load_mode", "value": 0}})}.items():
            st, tx = req(sess, verb, path, **kw)
            t[f"{k} {label}"] = "denied" if st >= 400 else "ok"
    t["mode still on"] = settings_mode()
    st, tx = meth(S, EXC + "daily_exceptions", day=today)
    try:
        t["report shows the mode"] = json.loads(tx)["message"].get("setup_load_mode")
    except (ValueError, KeyError, AttributeError):
        t["report shows the mode"] = None
    info(f"S01 {t}")
    want = {k: "denied" for k in t if k[:3] in ("pc ", "mg ", "acm", "ly ")}
    want.update({"owner (Administrator) switches it on with a reason": "ok", "mode still on": 1, "report shows the mode": 1})
    R.check("S01_who_switches_setup_load_mode", t, want)


@test
def S02_what_the_mode_covers():
    """Mode on. Covered by design: Administrator creating a customer with a credit limit; a System Manager's first
    configuration of a new POS Profile. Never: another System Manager / Accounts Manager / branch manager creating a
    customer with a credit limit, an existing customer's or profile's limit, the PARIS Settings limits, a POS exception
    (sale through REST), a cancel of a POS sale."""
    t = {"mode on": settings_mode()}
    cust = {"doctype": "Customer", "customer_type": "Individual", "customer_group": CG, "territory": TERR, "credit_limits": [{"company": COMPANY, "credit_limit": 777}]}
    for who, sess in (("admin", S), ("sm2", SS["sm2"]), ("acm", SS["acm"]), ("mg", SS["mg"])):
        st, tx = req(sess, "POST", "/api/resource/Customer", json=dict(cust, customer_name=f"TEST R8 S02 {who} {TAG}"))
        c = code(st, tx)
        info(f"S02 {who} new customer with credit limit, no reason: {c}")
        t[f"{who} new customer with credit limit, no reason"] = c if who == "admin" else ("refused" if c != "ok" else "ACCEPTED")
    st, tx = req(S, "PUT", f"/api/resource/Customer/{CUST8}", json={"credit_limits": [{"company": COMPANY, "credit_limit": 5000}]})
    t["admin existing customer gets a credit limit, no reason"] = code(st, tx)
    st, tx = req(SS["sm2"], "PUT", f"/api/resource/POS Profile/{P8}", json={"paris_cash_move_cap": 4321})
    t["sm2 changes an existing profile's cap, no reason"] = code(st, tx)
    st, tx = req(S, "PUT", f"/api/resource/POS Profile/{P8}", json={"paris_cash_move_cap": 4322})
    t["admin changes an existing profile's cap, no reason"] = code(st, tx)
    st, tx = req(S, "PUT", "/api/resource/PARIS Settings/PARIS Settings", json={"cash_out_shift_limit": 99999})
    t["admin PARIS Settings shift limit, no reason"] = code(st, tx)
    # a profile made by Administrator without limits (no limit row logged), configured later by a System Manager who is not
    # Administrator, without a reason: "first configuration", by design while the mode is on (System Manager may)
    pz = f"TEST R8 S02 PZ {TAG}"
    body = get_doc("POS Profile", P8N)
    newp = {k: body[k] for k in ("company", "customer", "warehouse", "currency", "selling_price_list", "write_off_account", "write_off_cost_center", "cost_center",
                                 "account_for_change_amount")}
    newp.update({"doctype": "POS Profile", "__newname": pz, "payments": [{"mode_of_payment": "Cash", "default": 1}]})
    st, tx = req(FX(), "POST", "/api/resource/POS Profile", json=newp)
    info(f"S02 admin profile without limits {pz}: {st} {short(tx)[:160]}")
    st, tx = req(SS["sm2"], "PUT", f"/api/resource/POS Profile/{pz}", json={"paris_cash_move_cap": 99999, "paris_max_discount_percent": 90})
    t["sm2 first configuration of an existing profile, no reason (by design)"] = code(st, tx)
    lg = get_list("PARIS Audit Log", ["user", "reason", "details"], {"event": "limit_change", "reference_name": pz})
    t["that row logged as [SETUP_LOAD] by sm2"] = bool(lg) and lg[0]["user"] == U["sm2"] and (lg[0]["reason"] or "").startswith("[SETUP_LOAD]")
    # D-033 / D-035 (owner-authorised policy update): the same first configuration by the DESIGNATED owner account is covered by the mode.
    own = new_user("own8", ["System Manager"])
    st, tx = req(S, "PUT", "/api/resource/PARIS Settings/PARIS Settings", json={"owner_account": own, "limit_change_reason": f"TEST review 8 S02 the designated owner account is own8 {tag}"})
    t["Administrator designates own8 as the owner account"] = code(st, tx)
    st, tx = req(login("own8"), "PUT", f"/api/resource/POS Profile/{pz}", json={"paris_cash_move_cap": 99999, "paris_max_discount_percent": 90})
    t["designated owner: first configuration of an existing profile, no reason"] = code(st, tx)
    lg = get_list("PARIS Audit Log", ["user", "reason", "details"], {"event": "limit_change", "reference_name": pz})
    t["that row logged as [SETUP_LOAD] by the designated owner"] = bool(lg) and lg[0]["user"] == own and (lg[0]["reason"] or "").startswith("[SETUP_LOAD]")
    st, tx = req(login("own8"), "PUT", "/api/resource/PARIS Settings/PARIS Settings", json={"owner_account": None, "limit_change_reason": f"TEST review 8 S02 designation cleared again {tag}"})
    t["designated owner clears the designation (S02)"] = code(st, tx)
    # a POS sale through REST by Administrator without a reason (pos_guard exception path) and a cancel without a reason
    sku, price = take()
    si = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST8, "is_pos": 1, "pos_profile": P8, "update_stock": 1, "set_warehouse": wh(W),
          "currency": "EGP", "selling_price_list": "TEST RETAIL", "docstatus": 1, "items": [{"item_code": sku, "qty": 1, "rate": price, "warehouse": wh(W)}],
          "payments": [{"mode_of_payment": "Cash", "amount": price, "account": CASH_ACC}], "account_for_change_amount": CASH_ACC}
    st, tx = req(S, "POST", "/api/resource/Sales Invoice", json=si)
    t["admin POS sale through REST, no reason"] = code(st, tx)
    st, tx = meth(S, "frappe.client.cancel", doctype="Sales Invoice", name=INV["pc"][1])
    t["admin cancels a POS sale, no reason"] = code(st, tx)
    info(f"S02 {t}")
    R.check("S02_what_the_mode_covers", t, {
        "mode on": 1, "admin new customer with credit limit, no reason": "ok", "sm2 new customer with credit limit, no reason": "refused",
        "acm new customer with credit limit, no reason": "refused", "mg new customer with credit limit, no reason": "refused",
        "admin existing customer gets a credit limit, no reason": "REASON_REQUIRED", "sm2 changes an existing profile's cap, no reason": "LIMIT_REASON_REQUIRED",
        "admin changes an existing profile's cap, no reason": "LIMIT_REASON_REQUIRED", "admin PARIS Settings shift limit, no reason": "LIMIT_REASON_REQUIRED",
        "sm2 first configuration of an existing profile, no reason (by design)": "LIMIT_REASON_REQUIRED", "that row logged as [SETUP_LOAD] by sm2": False,
        "Administrator designates own8 as the owner account": "ok", "designated owner: first configuration of an existing profile, no reason": "ok",
        "that row logged as [SETUP_LOAD] by the designated owner": True, "designated owner clears the designation (S02)": "ok",
        "admin POS sale through REST, no reason": "EXCEPTION_REASON_REQUIRED", "admin cancels a POS sale, no reason": "EXCEPTION_REASON_REQUIRED"})


@test
def S03_mode_left_on_is_visible():
    """The mode has no end date. Recorded: the stored daily digest (what the owner reads later) carries the mode or not."""
    st, tx = meth(S, EXC + "run_daily_digest", day=today)
    dg = get_doc("PARIS Exceptions Digest", f"EXC-{today}") if st < 400 else {}
    t = {"digest built": code(st, tx), "digest records setup_load_mode": any("setup_load" in k for k in dg.keys())}
    info(f"S03 digest fields: {sorted(dg.keys())[:40]}")
    R.check("S03_mode_left_on_is_visible_in_the_stored_digest", t, {"digest built": "ok", "digest records setup_load_mode": True})


# =============================================================== A: mutual approvals (D-032 (4))
@test
def A01_mutual_with_a_rejection_and_digest_tamper():
    """mg and m2 (selling managers of BR4, mg's shift closed in M02, so mg opens a new one on P8M) each ask a cash out above
    the cap; m2 REJECTS mg's, mg approves m2's: recorded whether the report calls that a mutual approval. Then the stored
    digest is edited by each actor (Administrator included): it must not change."""
    t = {}
    sh = open_shift(SS["mg"], "mg", P8M)
    st, tx, a = api(SS["mg"], "cash_move", pos_profile=P8M, direction="out", amount=611, reason=REASON_OUT)
    st2, tx2, b = api(SS["m2"], "cash_move", pos_profile=P8N, direction="out", amount=622, reason=REASON_OUT)
    t["requests wait"] = ((a or {}).get("status"), (b or {}).get("status"))
    if a and b:
        t["m2 rejects mg"] = (api(SS["m2"], "approve_cash_move", cash_move=a["cash_move"], approve=0)[2] or {}).get("status")
        t["mg approves m2"] = (api(SS["mg"], "approve_cash_move", cash_move=b["cash_move"], approve=1)[2] or {}).get("status")
    st, tx = meth(S, EXC + "daily_exceptions", day=today)
    msg = json.loads(tx).get("message", {}) if st < 400 else {}
    pair = next((x for x in msg.get("mutual_approvals", []) if x.get("parties") == sorted([U["mg"], U["m2"]])), None)
    t["reject + approve shown as a mutual approval (info)"] = bool(pair)
    info(f"A01 pair {json.dumps(pair)[:400]}; shift {sh}")
    st, tx = meth(S, EXC + "run_daily_digest", day=today)
    name = f"EXC-{today}"
    before = get_doc("PARIS Exceptions Digest", name)
    for who, sess in (("admin", S), ("sm2", SS["sm2"]), ("acm", SS["acm"]), ("mg", SS["mg"])):
        st, tx = meth(sess, "frappe.client.set_value", doctype="PARIS Exceptions Digest", name=name, fieldname="mutual_approvals", value="[]")
        t[f"{who} edits the digest"] = "denied" if st >= 400 else "ok"
    for who, sess in (("sm2", SS["sm2"]), ("acm", SS["acm"]), ("mg", SS["mg"])):
        st, tx = req(sess, "DELETE", f"/api/resource/PARIS Exceptions Digest/{name}")
        t[f"{who} deletes the digest"] = "denied" if st >= 400 else "ok"
    after = (get_list("PARIS Exceptions Digest", ["name", "mutual_approvals", "mutual_count"], {"name": name}) or [{}])[0]
    t["digest unchanged"] = after.get("mutual_approvals") == before.get("mutual_approvals") and after.get("mutual_count") == before.get("mutual_count")
    st, tx = req(S, "DELETE", f"/api/resource/PARIS Exceptions Digest/{name}")
    t["admin deletes the digest"] = "denied" if st >= 400 else "ok"
    info(f"A01 admin delete: {st} {short(tx)[:200]}; digest still there: {bool(get_list('PARIS Exceptions Digest', ['name'], {'name': name}))}")
    st, tx = meth(S, EXC + "run_daily_digest", day=today)
    info(f"A01 digest rebuilt from the log: {st} {short(tx)[:120]}")
    info(f"A01 {t}")
    want = {k: "denied" for k in t if " edits " in k or " deletes " in k}
    want.update({"requests wait": ("pending_approval", "pending_approval"), "m2 rejects mg": "rejected", "mg approves m2": "approved",
                 "reject + approve shown as a mutual approval (info)": t["reject + approve shown as a mutual approval (info)"], "digest unchanged": True})
    R.check("A01_mutual_with_a_rejection_and_digest_tamper", t, want)


# =============================================================== L: a pre-D-032 listed user with the legacy roles
@test
def L01_legacy_role_listed_user_runtime_guards():
    """lg is listed on P8L (PARIS Cashier only, which the allow-list accepts), then gets Sales User, Sales Manager and Stock User
    by a direct database insert (as on a site whose cashiers had them before D-032; the API refuses it). The runtime
    guards must still hold for him: no stock document, no money report, no aggregate, no cancel of his own shift."""
    t = {}
    for role in ("Sales User", "Sales Manager", "Stock User"):
        sql = ("insert into `tabHas Role` (name, creation, modified, modified_by, owner, docstatus, idx, parent, parentfield, parenttype, role) "
               "values (%s, now(), now(), 'Administrator', 'Administrator', 0, 90, %s, 'roles', 'User', %s)")
        rc, o = compose("exec", "-T", "backend", "bench", "--site", "frontend", "execute", "frappe.db.sql", "--args", repr([sql, [f"r8{tag}" + role.replace(" ", "")[:12], U["lg"], role]]))
        info(f"L01 db insert {role}: rc={rc} {short(o)[:160]}")
    rc, o = compose("exec", "-T", "backend", "bench", "--site", "frontend", "execute", "frappe.clear_cache", "--kwargs", repr({"user": U["lg"]}))
    t["legacy roles in place"] = sorted(set(roles_of(U["lg"])) & {"Sales User", "Sales Manager", "Stock User"})
    st, tx = meth(S, "paris_erp.roles.listed_users_outside_allow_list")
    t["owner migration list names him"] = U["lg"] in tx
    SS["lg"] = login("lg")
    s = SS["lg"]
    sh = open_shift(s, "lg", P8L)
    inv, price = sell(s, P8L, CUST8)
    s4, _ = take()
    for label, (dt, body) in {
        "Stock Entry issue": ("Stock Entry", {"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": COMPANY, "docstatus": 1,
                                              "items": [{"item_code": s4, "qty": 1, "s_warehouse": wh(W)}]}),
        "Delivery Note at 1 EGP": ("Delivery Note", {"doctype": "Delivery Note", "company": COMPANY, "customer": CUST8, "selling_price_list": "TEST RETAIL",
                                                     "currency": "EGP", "docstatus": 1, "set_warehouse": wh(W), "items": [{"item_code": s4, "qty": 1, "rate": 1, "warehouse": wh(W)}]}),
        "Pick List": ("Pick List", {"doctype": "Pick List", "company": COMPANY, "purpose": "Delivery", "locations": [{"item_code": s4, "qty": 1, "warehouse": wh(W)}]}),
        "Pricing Rule": ("Pricing Rule", {"doctype": "Pricing Rule", "title": f"R8 {TAG}", "apply_on": "Item Code", "items": [{"item_code": s4}], "selling": 1,
                                          "rate_or_discount": "Rate", "rate": 1, "company": COMPANY}),
        "Sales Order": ("Sales Order", {"doctype": "Sales Order", "company": COMPANY, "customer": CUST8, "delivery_date": today, "docstatus": 1,
                                        "items": [{"item_code": s4, "qty": 1, "rate": 1, "warehouse": wh(W)}]}),
    }.items():
        st, tx = req(s, "POST", f"/api/resource/{dt}", json=body)
        t[label] = "denied" if st >= 400 else "ALLOWED"
        info(f"L01 lg {label}: {st} {short(tx)[:160]}")
    for label, path in (("Stock Ledger report v1", "/api/method/frappe.desk.query_report.run"), ("Stock Ledger report v2", "/api/v2/method/frappe.desk.query_report.run")):
        st, tx = req(s, "POST", path, data={"report_name": "Stock Ledger", "filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today})})
        t[label] = "denied" if st >= 400 else "ALLOWED"
    st, tx = meth(s, "frappe.client.get_list", doctype="Sales Invoice", fields=json.dumps([{"SUM": "paid_amount"}]),
                  filters=json.dumps([["pos_profile", "=", P8L], ["docstatus", "=", 1]]))
    t["own sales sum"] = "TOTAL" if st < 400 and has_total(tx, price) else code(st, tx)
    st, tx, b = api(s, "close_shift", pos_profile=P8L, preview=1)
    t["own preview blind"] = (b or {}).get("blind") if b else code(st, tx)
    st, tx = meth(s, "frappe.client.cancel", doctype="POS Opening Entry", name=sh)
    t["cancel own shift opening after a sale"] = "denied" if st >= 400 else "ALLOWED"
    info(f"L01 {t}")
    R.check("L01_legacy_role_listed_user_runtime_guards", t, {
        "legacy roles in place": ["Sales Manager", "Sales User", "Stock User"], "owner migration list names him": True,
        "Stock Entry issue": "denied", "Delivery Note at 1 EGP": "denied", "Pick List": "denied", "Pricing Rule": "denied", "Sales Order": "denied",
        "Stock Ledger report v1": "denied", "Stock Ledger report v2": "denied", "own sales sum": "BLIND_COUNT", "own preview blind": 1,
        "cancel own shift opening after a sale": "denied"})


# =============================================================== X: child rows inserted on their own (found while testing K01)
def expected_cash(prof):
    st, tx, b = api(S, "shift_summary", pos_profile=prof)
    if not b:
        return f"{st} {short(tx)[:120]}"
    return next((m["expected_amount"] for m in b["modes"] if m["mode_of_payment"] == "Cash"), None)


@test
def X01_cashier_inserts_child_rows_into_his_submitted_documents():
    """K01 showed that a child row POSTed on its own (/api/resource/<child doctype>, /api/v2/document/<child doctype>) is
    inserted without the parent's validation. The same route on the cashier's OWN submitted documents: a Sales Invoice
    Payment row (Cash -100) on his submitted sale, a POS Opening Entry Detail row on his submitted shift opening. ERPNext's
    closing (get_payments) reads every Sales Invoice Payment row of the shift's invoices without a docstatus filter, so
    such a row would move the server's expected drawer amount (and so the cash difference posted at closing)."""
    t = {}
    s = SS["pc"]
    e0 = expected_cash(P8)
    gl0 = round(sum(g["debit"] - g["credit"] for g in get_list("GL Entry", ["debit", "credit"], {"account": CASH_ACC, "is_cancelled": 0})), 2)
    inv = INV["pc"][0]
    pay = {"parent": inv, "parenttype": "Sales Invoice", "parentfield": "payments", "mode_of_payment": "Cash", "account": CASH_ACC, "amount": -100,
           "type": "Cash"}
    for label, path, amt in (("payment row resource POST", "/api/resource/Sales Invoice Payment", -100),
                             ("payment row v2 POST", "/api/v2/document/Sales Invoice Payment", -50)):
        st, tx = req(s, "POST", path, json=dict(pay, amount=amt))
        t[label] = "ACCEPTED" if st < 400 else code(st, tx)
        info(f"X01 pc {label} on {inv}: {st} {short(tx)[:220]}")
    st, tx = meth(s, "frappe.client.insert", doc=json.dumps(dict(pay, doctype="Sales Invoice Payment", amount=-25)))
    t["payment row client.insert (through the parent)"] = "ACCEPTED" if st < 400 else code(st, tx)
    od = {"parent": SH["pc"], "parenttype": "POS Opening Entry", "parentfield": "balance_details", "mode_of_payment": "Cash", "opening_amount": -200}
    st, tx = req(s, "POST", "/api/resource/POS Opening Entry Detail", json=od)
    t["opening detail row resource POST"] = "ACCEPTED" if st < 400 else code(st, tx)
    info(f"X01 pc opening detail row on {SH['pc']}: {st} {short(tx)[:220]}")
    rows = get_list("Sales Invoice Payment", ["name", "amount", "docstatus"], {"parent": inv}, parent="Sales Invoice")
    e1 = expected_cash(P8)
    gl1 = round(sum(g["debit"] - g["credit"] for g in get_list("GL Entry", ["debit", "credit"], {"account": CASH_ACC, "is_cancelled": 0})), 2)
    info(f"X01 payment rows of {inv} now: {rows}; server expected Cash {e0} -> {e1}; Cash GL balance {gl0} -> {gl1}")
    t["server expected cash unchanged"] = e0 == e1
    R.check("X01_cashier_inserts_child_rows_into_his_submitted_documents", t, {
        "payment row resource POST": "refused" if t["payment row resource POST"] == "ACCEPTED" else t["payment row resource POST"],
        "payment row v2 POST": "refused" if t["payment row v2 POST"] == "ACCEPTED" else t["payment row v2 POST"],
        "payment row client.insert (through the parent)": t["payment row client.insert (through the parent)"] if t["payment row client.insert (through the parent)"] != "ACCEPTED" else "refused",
        "opening detail row resource POST": "refused" if t["opening detail row resource POST"] == "ACCEPTED" else t["opening detail row resource POST"],
        "server expected cash unchanged": True})


for fn in TESTS:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
try:
    if settings_mode() != MODE0:
        info(f"restore setup_load_mode {MODE0}: {set_mode(S, MODE0, f'TEST R8 restoring the setup load mode after the review run {TAG}')}")
except Exception as e:  # noqa: BLE001
    info(f"restore setup_load_mode failed: {e}")
R.finish("paris_review8.json")
