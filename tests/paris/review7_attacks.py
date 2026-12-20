"""INDEPENDENT REVIEW 7 (delta) of paris-audit @ 0f96506: R6-1 server-side aggregates. The Dashboard Chart payloads done
right (no_cache with a chart dict, a stored chart by name, Group By, Heatmap), each with an Administrator positive control
that proves the payload returns the shift total; server-side aggregates that no request field shows and that are not
whitelisted aggregate methods (the Customer form's onload dashboard: "billing this year"); routes from the reviewer's own
AST scan of frappe v16.60.2 / erpnext v16.60.0. Own TEST users with random passwords made at run time; REST only.
"CHECK paris_review7 <id>=PASS|FAIL ...": FAIL = finding."""
import datetime
import json
import pathlib
import re
import secrets
import sys
import traceback
import uuid

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from erp_api import COMPANY, S, URL, call, get_doc, get_list, wh  # noqa: E402
from shift_open_compat import post_opening  # noqa: E402  (D-072: D-132 SHIFT-1, Michael 20 Dec 2026: a cashier's shift opens through open_shift)
from owner_fixture import fixture_session as FX  # noqa: E402  (D-051 RA-11: a POS Profile fixture is the designated owner's act)

R = Report("paris_review7")
API = "paris_erp.api.pos."
W = "TEST-WH-BR4"
WALKIN = "TEST Walk-in Customer"
TAG = secrets.token_hex(3).upper()
P7 = f"TEST R7 BR4 {TAG}"
U = {"pc": f"r7.pc.{TAG.lower()}@test.example"}
PW = {k: "Test-" + secrets.token_hex(8) for k in U}
today = datetime.date.today().isoformat()
TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


def info(m):
    print(f"INFO paris_review7 {m}", flush=True)


def short(t):
    return " ".join(str(t).split())[:240]


def now(d=0):
    return (datetime.datetime.now() + datetime.timedelta(seconds=d)).strftime("%Y-%m-%d %H:%M:%S")


def req(sess, verb, path, **kw):
    r = sess.request(verb, URL + path, timeout=300, **kw)
    return r.status_code, r.text


COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
CASH_ACC = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]

# a customer of this profile only, so its "billing this year" is exactly this shift's sales
CUST7 = f"TEST R7 Customer {TAG}"
r = S.post(f"{URL}/api/resource/Customer", json={"doctype": "Customer", "customer_name": CUST7, "customer_type": "Individual",
                                                  "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
                                                  "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"]}, timeout=120)
r.raise_for_status()
CUST7 = r.json()["data"]["name"]
for attempt in range(3):
    r = S.post(f"{URL}/api/resource/User", json={"doctype": "User", "email": U["pc"], "first_name": "TEST", "last_name": "R7 pc", "send_welcome_email": 0,
                                                  "new_password": PW["pc"], "roles": [{"role": "PARIS Cashier"}]}, timeout=120)
    if r.status_code < 400:
        break
    info(f"setup: user creation attempt {attempt + 1} refused: {r.status_code} {short(r.text)[:160]}")
    if "Throttled" in r.text:
        break
    PW["pc"] = secrets.token_urlsafe(18) + "-Aa9!"
if r.status_code >= 400:
    # Frappe throttles User creation per hour (the suites before this one create many users): reuse a TEST user that holds
    # PARIS Cashier and nothing else, with no open shift, under a new random password set by the Administrator.
    holders = {h["parent"] for h in get_list("Has Role", ["parent"], {"role": "PARIS Cashier", "parenttype": "User"}, parent="User")}
    busy = {o["user"] for o in get_list("POS Opening Entry", ["user"], {"status": "Open", "docstatus": 1})}
    others = {h["parent"] for h in get_list("Has Role", ["parent", "role"], {"parenttype": "User", "parent": ["in", sorted(holders)],
                                                                            "role": ["not in", ["PARIS Cashier", "All", "Guest", "Desk User"]]}, parent="User")}
    pick = sorted(u for u in holders - busy - others if u.endswith("@test.example"))
    if not pick:
        raise RuntimeError("setup: cashier user not created and none to reuse")
    U["pc"], PW["pc"] = pick[-1], "Test-" + secrets.token_hex(10)
    r = S.put(f"{URL}/api/resource/User/{U['pc']}", json={"new_password": PW["pc"], "enabled": 1}, timeout=120)
    r.raise_for_status()
    info(f"setup: reusing TEST cashier {U['pc']} (PARIS Cashier only, no open shift), new random password")
r = FX().post(f"{URL}/api/resource/POS Profile", json={
    "doctype": "POS Profile", "__newname": P7, "company": COMPANY, "customer": CUST7, "warehouse": wh(W), "currency": "EGP",
    "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC, "cost_center": CC,
    "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1, "account_for_change_amount": CASH_ACC,
    "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}, {"mode_of_payment": "Gift Card", "default": 0}],
    "applicable_for_users": [{"user": U["pc"], "default": 1}],
    "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 500}, timeout=120)
if r.status_code >= 400:
    raise RuntimeError(f"profile: {short(r.text)}")
PC = requests.Session()
PC.post(URL + "/api/method/login", data={"usr": U["pc"], "pwd": PW["pc"]}, timeout=60).raise_for_status()
PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(min_qty=3):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(W), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: (b["item_code"][::-1], b["item_code"])):
        if b["item_code"] not in _used and PRICE.get(b["item_code"], 0) > 0:
            _used.add(b["item_code"])
            return b["item_code"], float(PRICE[b["item_code"]])
    raise RuntimeError(f"no unused item in {W}")


def sell(sku, customer=None):
    payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": P7, "items": [{"item_code": sku, "qty": 1, "discount_percentage": 0}],
               "payments": [{"mode_of_payment": "Cash", "amount": PRICE[sku]}]}
    if customer:
        payload["customer"] = customer
    r = PC.post(f"{URL}/api/method/{API}submit_invoice", data={"payload": json.dumps(payload)}, timeout=600)
    if r.status_code >= 400:
        raise RuntimeError(f"sale: {short(r.text)}")
    return r.json()["message"]["invoice"]


r = post_opening(PC, URL, json={
    "doctype": "POS Opening Entry", "period_start_date": now(-5), "posting_date": today, "company": COMPANY, "pos_profile": P7, "user": U["pc"],
    "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}, {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                        {"mode_of_payment": "Gift Card", "opening_amount": 0}]}, timeout=120)
if r.status_code >= 400:
    raise RuntimeError(f"shift: {short(r.text)}")
SHIFT = r.json()["data"]["name"]
S1, PR1 = take()
S2, PR2 = take()
INV1, INV2 = sell(S1), sell(S2)
SALES = round(PR1 + PR2, 2)
info(f"shift {SHIFT} on {P7} (customer {CUST7}): sales {INV1}, {INV2}; cash sales {SALES}")
FLT = [["Sales Invoice", "pos_profile", "=", P7], ["Sales Invoice", "posting_date", "=", today], ["Sales Invoice", "docstatus", "=", 1]]


def amounts(text):
    return [float(x) for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", text or "")]


def total_in(text, total=None):
    total = SALES if total is None else total
    return any(abs(x - total) < 0.01 for x in amounts(text))


def verdict(st, tx, total=None):
    return "TOTAL_RETURNED" if st < 400 and total_in(tx, total) else ("refused" if st >= 400 else "no total")


# =============================================================== H01: Dashboard Chart, payloads done right
@test
def H01_dashboard_chart_payloads():
    base = {"name": f"r7 {TAG}", "chart_name": f"r7 {TAG}", "document_type": "Sales Invoice", "based_on": "posting_date",
            "value_based_on": "paid_amount", "timespan": "Last Week", "time_interval": "Daily", "filters_json": json.dumps(FLT)}
    charts = {
        "sum_line": dict(base, chart_type="Sum", type="Line"),
        "group_by_sum": dict(base, chart_type="Group By", type="Bar", group_by_type="Sum", group_by_based_on="pos_profile",
                             aggregate_function_based_on="paid_amount"),
        "heatmap_sum": dict(base, chart_type="Sum", type="Heatmap", heatmap_year=datetime.date.today().year),
    }
    path = "/api/method/frappe.desk.doctype.dashboard_chart.dashboard_chart.get"
    ctl, t = {}, {}
    for k, c in charts.items():        # positive control: the same payload as Administrator returns the shift total
        st, tx = req(S, "POST", path, data={"chart": json.dumps(c), "no_cache": 1})
        ctl[k] = verdict(st, tx)
        info(f"H01 control (Administrator) {k}: {st} {short(tx)[:200]}")
    for k, c in charts.items():
        for route in ("/api/method/", "/api/v1/method/", "/api/v2/method/"):
            st, tx = req(PC, "POST", route + "frappe.desk.doctype.dashboard_chart.dashboard_chart.get", data={"chart": json.dumps(c), "no_cache": 1})
            t[f"{k}{route.replace('/api', '').replace('/method/', '').replace('/', '_') or ''}"] = verdict(st, tx)
            info(f"H01 cashier {k} {route}: {st} {short(tx)[:160]}")
    # a stored chart: any desk user may create one (create_dashboard_chart inserts with ignore_permissions); then read by name
    st, tx = req(PC, "POST", "/api/method/frappe.desk.doctype.dashboard_chart.dashboard_chart.create_dashboard_chart",
                 data={"args": json.dumps(dict(charts["group_by_sum"], chart_name=f"r7 stored {TAG}"))})
    info(f"H01 cashier create_dashboard_chart: {st} {short(tx)[:200]}")
    stored = None
    if st < 400:
        try:
            stored = json.loads(tx)["message"]["name"]
        except (ValueError, KeyError, TypeError):
            stored = None
    if not stored:
        st, tx = req(S, "POST", "/api/method/frappe.desk.doctype.dashboard_chart.dashboard_chart.create_dashboard_chart",
                     data={"args": json.dumps(dict(charts["group_by_sum"], chart_name=f"r7 stored adm {TAG}"))})
        stored = json.loads(tx)["message"]["name"] if st < 400 else None
        info(f"H01 stored chart made by Administrator instead: {st} {stored}")
    if stored:
        st, tx = req(S, "POST", path, data={"chart_name": stored, "refresh": 1})
        ctl["stored_by_name_refresh"] = verdict(st, tx)
        info(f"H01 control (Administrator) stored {stored} refresh: {st} {short(tx)[:200]}")
        for k, data in {"stored_by_name_refresh": {"chart_name": stored, "refresh": 1},
                        "stored_by_name_cached": {"chart_name": stored},
                        "stored_by_name_no_cache": {"chart_name": stored, "no_cache": 1}}.items():
            st, tx = req(PC, "POST", path, data=data)
            t[k] = verdict(st, tx)
            info(f"H01 cashier {k}: {st} {short(tx)[:160]}")
    R.check("H01a_dashboard_chart_control_payloads_return_total", ctl, {k: "TOTAL_RETURNED" for k in ctl})
    R.check("H01b_dashboard_chart_blind_cashier", t, {k: ("refused" if v == "TOTAL_RETURNED" else v) for k, v in t.items()})


# =============================================================== H02: the Customer form's onload dashboard (server-side SUM)
def billing(sess, route, customer):
    st, tx = req(sess, "GET", route + "frappe.desk.form.load.getdoc", params={"doctype": "Customer", "name": customer})
    info_ = None
    if st < 400:
        try:
            body = json.loads(tx)
            docs = body.get("docs") or (body.get("message") or {}).get("docs") or (body.get("data") or {}).get("docs") or []
            info_ = (docs[0].get("__onload") or {}).get("dashboard_info")
        except (ValueError, AttributeError, IndexError, TypeError):
            info_ = None
    return st, tx, info_


@test
def H02_customer_dashboard_billing_total():
    t, ctl = {}, {}
    st, tx, d = billing(S, "/api/method/", CUST7)
    ctl["getdoc_administrator"] = verdict(st, json.dumps(d))
    info(f"H02 control (Administrator) getdoc {CUST7}: {st} dashboard_info={d}")
    for route in ("/api/method/", "/api/v1/method/", "/api/v2/method/"):
        st, tx, d = billing(PC, route, CUST7)
        t[f"getdoc{route.replace('/api', '').replace('/method/', '').replace('/', '_')}"] = verdict(st, json.dumps(d) if d is not None else "")
        info(f"H02 cashier getdoc {route} {CUST7}: {st} dashboard_info={d} {'' if st < 400 else short(tx)[:160]}")
    st, tx = req(PC, "GET", f"/api/resource/Customer/{CUST7}")
    t["resource_read"] = verdict(st, tx)
    # the shared walk-in customer: billing read before and after one sale; the difference is the sale
    st0, _, d0 = billing(PC, "/api/method/", WALKIN)
    S3, PR3 = take()
    inv3 = sell(S3, customer=WALKIN)
    st1, _, d1 = billing(PC, "/api/method/", WALKIN)
    def bt(d):
        try:
            return float(d[0]["billing_this_year"])
        except (TypeError, KeyError, IndexError, ValueError):
            return None
    b0, b1 = bt(d0), bt(d1)
    delta = round(b1 - b0, 2) if b0 is not None and b1 is not None else None
    info(f"H02 cashier walk-in billing before {b0} after {b1} (sale {inv3} of {PR3}): delta {delta}")
    t["walkin_billing_delta"] = "TOTAL_RETURNED" if delta is not None and abs(delta - PR3) < 0.01 else (
        "refused" if st0 >= 400 or st1 >= 400 else "no total")
    R.check("H02a_customer_dashboard_control_returns_total", ctl, {k: "TOTAL_RETURNED" for k in ctl})
    R.check("H02b_customer_dashboard_blind_cashier", t, {k: ("refused" if v == "TOTAL_RETURNED" else v) for k, v in t.items()})


# =============================================================== H03: routes from the reviewer's own scan
@test
def H03_scan_routes():
    t, info_only = {}, {}
    m = "/api/method/"
    cases = {
        "listview_group_by_count_paid_amount": ("frappe.desk.listview.get_group_by_count",
                                                {"doctype": "Sales Invoice", "current_filters": json.dumps(FLT), "field": "paid_amount"}),
        "reportview_get_stats": ("frappe.desk.reportview.get_stats", {"doctype": "Sales Invoice", "filters": json.dumps(FLT),
                                                                      "stats": json.dumps(["pos_profile"])}),
        "number_card_get_result_v2_doctype_route": None,
        "account_balances_cash": ("erpnext.accounts.utils.get_account_balances",
                                  {"accounts": json.dumps([{"value": CASH_ACC, "account_currency": "EGP"}]), "company": COMPANY}),
        "account_balances_coa": ("erpnext.accounts.utils.get_account_balances_coa", {"company": COMPANY}),
        "report_customer_ledger_summary": ("frappe.desk.query_report.run", {"report_name": "Customer Ledger Summary",
                                                                            "filters": json.dumps({"company": COMPANY, "from_date": today,
                                                                                                   "to_date": today})}),
    }
    for k, c in cases.items():
        if c is None:
            card = {"document_type": "Sales Invoice", "function": "Sum", "aggregate_function_based_on": "paid_amount", "type": "Document Type"}
            st, tx = req(PC, "POST", "/api/v2/method/Number Card/get_result", data={"doc": json.dumps(card), "filters": json.dumps(FLT)})
        else:
            st, tx = req(PC, "POST", m + c[0], data=c[1])
        if k.startswith("account_balances"):
            t[k] = "BALANCE_RETURNED" if st < 400 and '"balance' in tx else ("refused" if st >= 400 else "no balance")
        else:
            t[k] = verdict(st, tx)
        info(f"H03 cashier {k}: {st} {short(tx)[:180]}")
    # single-document helpers marked "needs rights a cashier lacks": recorded (one invoice's own amount is the accepted limit)
    for k, (meth, data) in {"payment_entry_get_payment_entry": ("erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry",
                                                                 {"dt": "Sales Invoice", "dn": INV1}),
                            "payment_entry_get_reference_details": ("erpnext.accounts.doctype.payment_entry.payment_entry.get_reference_details",
                                                                     {"reference_doctype": "Sales Invoice", "reference_name": INV1,
                                                                      "party_account_currency": "EGP", "party_type": "Customer", "party": CUST7}),
                            "client_get_count": ("frappe.client.get_count", {"doctype": "Sales Invoice", "filters": json.dumps(FLT)})}.items():
        st, tx = req(PC, "POST", m + meth, data=data)
        info_only[k] = "refused" if st >= 400 else ("shift total" if total_in(tx) else "answered")
        info(f"H03 cashier (recorded) {k}: {st} {short(tx)[:180]}")
    info(f"H03 recorded only: {info_only}")
    R.check("H03_scan_routes_blind_cashier", t,
            {k: ("refused" if v in ("TOTAL_RETURNED", "BALANCE_RETURNED") else v) for k, v in t.items()})


for fn in TESTS:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_review7.json")
