"""INDEPENDENT REVIEW 4 (D-029 delta) of paris-audit @ 6ad6795: discount above the cashier cap needs a reason (#1),
and every read of the detailed PARIS Audit Log is recorded (#3). Runs after the other suites in the same job.
Own TEST users with random passwords made at run time. "CHECK paris_review4 <id>=PASS|FAIL ...": FAIL = finding."""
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
from erp_api import COMPANY, URL, call, get_doc, get_list, insert, wh  # noqa: E402
from shift_open_compat import post_opening  # noqa: E402  (D-072: D-132 SHIFT-1, Michael 20 Dec 2026: a cashier's shift opens through open_shift)

R = Report("paris_review4")
API = "paris_erp.api.pos."
W = "TEST-WH-BR4"
CUST = "TEST Walk-in Customer"
TAG = secrets.token_hex(3).upper()
P, PC = f"TEST R4 BR4 {TAG}", f"TEST R4 BR4 C {TAG}"
U = {k: f"r4.{k}.{TAG.lower()}@test.example" for k in ("pc", "m1", "acm", "own")}
PW = {k: "Test-" + secrets.token_hex(8) for k in U}
today = datetime.date.today().isoformat()
TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


def info(msg):
    print(f"INFO paris_review4 {msg}", flush=True)


def short(t):
    return " ".join(str(t).split())[:220]


def now(d=0):
    return (datetime.datetime.now() + datetime.timedelta(seconds=d)).strftime("%Y-%m-%d %H:%M:%S")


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
    return False, (m.group(1) if m else f"http{r.status_code}:{short(r.text)[:120]}")


def out(res):
    ok, r = res
    return (r or {}).get("status", "ok") if ok and isinstance(r, dict) else (r if not ok else "ok")


COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
CASH_ACC = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]
for k, roles in (("pc", ["PARIS Cashier"]), ("m1", ["PARIS Cashier", "PARIS Branch Manager"]), ("acm", ["Accounts Manager", "Accounts User"]),
                 ("own", ["System Manager"])):
    insert({"doctype": "User", "email": U[k], "first_name": "TEST", "last_name": f"R4 {k}", "send_welcome_email": 0, "new_password": PW[k],
            "roles": [{"role": r} for r in roles]})
for _name, _user in ((P, "m1"), (PC, "pc")):
    insert({"doctype": "POS Profile", "__newname": _name, "company": COMPANY, "customer": CUST, "warehouse": wh(W), "currency": "EGP",
            "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC, "cost_center": CC,
            "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1, "account_for_change_amount": CASH_ACC,
            "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}, {"mode_of_payment": "Gift Card", "default": 0}],
            "applicable_for_users": [{"user": U[_user], "default": 1}],
            "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 500})
SS = {k: login(k) for k in U}
PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(min_qty=4):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(W), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: (b["item_code"][3:], b["item_code"])):
        if b["item_code"] not in _used and PRICE.get(b["item_code"], 0) > 0:
            _used.add(b["item_code"])
            return b["item_code"], float(PRICE[b["item_code"]])
    raise RuntimeError("no unused item")


def open_shift(k, profile=None):
    r = post_opening(SS[k], URL, json={
        "doctype": "POS Opening Entry", "period_start_date": now(), "posting_date": today, "company": COMPANY, "pos_profile": profile or P, "user": U[k],
        "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}, {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                            {"mode_of_payment": "Gift Card", "opening_amount": 0}]}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"shift as {k}: {short(r.text)}")
    return r.json()["data"]["name"]


def sale(lines, inv_disc=0, reason=None, profile=None, **extra):
    """lines: [(sku, qty, line discount %)]; paid in cash exactly at the server rounding (2 decimals, half up)."""
    total = 0.0
    for s, q, d in lines:
        rate = round(PRICE[s] * (1 - d / 100.0) + 1e-9, 2)
        total += rate * q
    total = round(total * (1 - inv_disc / 100.0) + 1e-9, 2)
    p = {"client_uuid": str(uuid.uuid4()), "pos_profile": profile or P, "items": [{"item_code": s, "qty": q, "discount_percentage": d} for s, q, d in lines],
         "payments": [{"mode_of_payment": "Cash", "amount": total + 1}], "discount_percentage": inv_disc}
    if reason is not None:
        p["discount_reason"] = reason
    p.update(extra)
    return p


SHIFT_M = open_shift("m1")
info(f"profile {P}, manager shift {SHIFT_M}")


# =============================================================== D. discount above the cashier cap (D-029 #1)
@test
def D01_discount_reason_rule():
    m = SS["m1"]
    t = {}
    s1, _ = take()
    t["manager_20pct_no_reason"] = out(api("submit_invoice", m, payload=sale([(s1, 1, 20)])))
    t["manager_20pct_filler_reason"] = out(api("submit_invoice", m, payload=sale([(s1, 1, 20)], reason="aaaaaaaaaaaa")))
    s2, _ = take()
    t["mixed_10_line_plus_6_invoice_no_reason"] = out(api("submit_invoice", m, payload=sale([(s2, 1, 10)], inv_disc=6)))
    s3, _ = take()
    t["exactly_15_no_reason"] = out(api("submit_invoice", m, payload=sale([(s3, 1, 15)])))
    s4, _ = take()
    t["15_point_01_no_reason"] = out(api("submit_invoice", m, payload=sale([(s4, 1, 15.01)])))
    s5, _ = take()
    ok, r = api("submit_invoice", m, payload=sale([(s5, 1, 20)], reason="last piece, small stain on the sleeve"))
    t["manager_20pct_real_reason"] = out((ok, r))
    if ok:
        rows = get_list("PARIS Audit Log", ["name", "reason", "details", "user"], {"event": "exceptional_discount", "reference_name": r["invoice"]})
        det = json.loads(rows[0]["details"]) if rows else {}
        t["logged_with_reason_and_approver"] = bool(rows) and rows[0]["reason"] == "last piece, small stain on the sleeve" and det.get("approved_by") == U["m1"]
    s6, _ = take()
    open_shift("pc", PC)
    t["cashier_20pct_with_reason"] = out(api("submit_invoice", SS["pc"], payload=sale([(s6, 1, 20)], reason="customer is a regular, manager said ok",
                                                                                       profile=PC)))
    # offline path: the manager's offline sale above the cashier cap, without a reason
    s7, _ = take()
    x = sale([(s7, 1, 20)], offline=1, offline_created_at=now(-60))
    ok, r = api("sync_offline", m, batch=[x])
    res = (r or {}).get("results", [{}])[0] if ok else {"status": r}
    inv = get_list("Sales Invoice", ["name", "docstatus"], {"paris_client_uuid": x["client_uuid"]})
    info(f"D01 offline 20% without a reason: {res} invoices {inv}")
    t["offline_20pct_no_reason_not_posted"] = res.get("status") in ("review", "refused") and all(i["docstatus"] != 1 for i in inv)
    # desk / REST: the manager posts a discounted POS sale outside the cashier API
    s8, _ = take()
    si = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "is_pos": 1, "pos_profile": P, "update_stock": 1, "set_warehouse": wh(W),
          "currency": "EGP", "selling_price_list": "TEST RETAIL", "docstatus": 1,
          "items": [{"item_code": s8, "qty": 1, "discount_percentage": 20, "warehouse": wh(W)}],
          "payments": [{"mode_of_payment": "Cash", "amount": PRICE[s8], "account": CASH_ACC}], "account_for_change_amount": CASH_ACC}
    t["manager_rest_sale_20pct"] = "ALLOWED" if m.post(f"{URL}/api/resource/Sales Invoice", json=si, timeout=120).status_code < 400 else "denied"
    info(f"D01 {t}")
    R.check("D01_discount_reason_rule", t, {
        "manager_20pct_no_reason": "DISCOUNT_REASON_REQUIRED", "manager_20pct_filler_reason": "REASON_QUALITY",
        "mixed_10_line_plus_6_invoice_no_reason": "DISCOUNT_REASON_REQUIRED", "exactly_15_no_reason": "created",
        "15_point_01_no_reason": "DISCOUNT_REASON_REQUIRED", "manager_20pct_real_reason": "created", "logged_with_reason_and_approver": True,
        "cashier_20pct_with_reason": "DISCOUNT_OVER_LIMIT", "offline_20pct_no_reason_not_posted": True,
        "manager_rest_sale_20pct": "denied"})


# =============================================================== A. PARIS Audit Log Access (D-029 #3)
def access_count(user):
    return len(get_list("PARIS Audit Log Access", ["name"], {"user": user}))


ROUTES = {
    "client_get_list_star": ("POST", "/api/method/frappe.client.get_list", {"doctype": "PARIS Audit Log", "fields": '["*"]', "limit_page_length": 5}),
    "client_get_list_as_list": ("POST", "/api/method/frappe.client.get_list", {"doctype": "PARIS Audit Log", "fields": '["name","reason"]', "as_list": 1}),
    "resource_fields_star": ("GET", "/api/resource/PARIS Audit Log", {"fields": '["*"]', "limit_page_length": 5}),
    "v1_resource_list": ("GET", "/api/v1/resource/PARIS Audit Log", {"fields": '["name","reason"]'}),
    "v2_document_list": ("GET", "/api/v2/document/PARIS Audit Log", {"fields": '["name","reason"]'}),
    "reportview_get": ("POST", "/api/method/frappe.desk.reportview.get", {"doctype": "PARIS Audit Log", "fields": '["name","reason","details"]'}),
    "reportview_get_count": ("POST", "/api/method/frappe.desk.reportview.get_count", {"doctype": "PARIS Audit Log"}),
    "client_get_count": ("POST", "/api/method/frappe.client.get_count", {"doctype": "PARIS Audit Log"}),
    "client_get_value": ("POST", "/api/method/frappe.client.get_value", {"doctype": "PARIS Audit Log", "fieldname": '["name","reason"]', "filters": "{}"}),
    "search_link": ("POST", "/api/method/frappe.desk.search.search_link", {"doctype": "PARIS Audit Log", "txt": "PAL"}),
    "validate_link": ("POST", "/api/method/frappe.client.validate_link_and_fetch", {"doctype": "PARIS Audit Log", "docname": "PAL-000001",
                                                                                     "fields_to_fetch": '["reason","details"]'}),
    "export_query": ("POST", "/api/method/frappe.desk.reportview.export_query", {"doctype": "PARIS Audit Log", "file_format_type": "CSV",
                                                                                  "fields": '["name","reason","details"]', "title": "x"}),
    "query_report_builder": ("POST", "/api/method/frappe.desk.query_report.run", {"report_name": "PARIS Audit Log"}),
    "group_by_count": ("POST", "/api/method/frappe.desk.listview.get_group_by_count", {"doctype": "PARIS Audit Log", "current_filters": "[]",
                                                                                       "field": "event"}),
    "getdoc": ("GET", "/api/method/frappe.desk.form.load.getdoc", {"doctype": "PARIS Audit Log", "name": "PAL-000001"}),
    "client_get": ("POST", "/api/method/frappe.client.get", {"doctype": "PARIS Audit Log", "name": "PAL-000001"}),
    "printview": ("GET", "/printview", {"doctype": "PARIS Audit Log", "name": "PAL-000001"}),
    "pdf": ("GET", "/api/method/frappe.utils.print_format.download_pdf", {"doctype": "PARIS Audit Log", "name": "PAL-000001"}),
}


@test
def A01_every_read_of_the_log_is_recorded():
    s = SS["acm"]
    t = {}
    for label, (verb, path, form) in ROUTES.items():
        before = access_count(U["acm"])
        r = s.get(URL + path, params=form, timeout=120) if verb == "GET" else s.post(URL + path, data=form, timeout=120)
        got_data = r.status_code < 400 and (("PAL-" in r.text) or re.search(r'"message":\s*[1-9]', r.text) is not None
                                            or r.headers.get("content-type", "").startswith(("application/pdf", "text/csv", "application/octet")))
        rec = access_count(U["acm"]) - before
        t[label] = "read NOT recorded" if got_data and rec == 0 else ("recorded" if got_data else f"no data ({r.status_code})")
        info(f"A01 {label}: http {r.status_code} data={got_data} new access rows {rec} {short(r.text)[:120]}")
    R.check("A01_every_read_of_the_log_is_recorded", {k: v for k, v in t.items() if v == "read NOT recorded"}, {})


@test
def A02_access_records_cannot_be_changed():
    rows = get_list("PARIS Audit Log Access", ["name"], {})
    if not rows:
        return R.check("A02_access_records_cannot_be_changed", "no access row", "rows")
    n = rows[0]["name"]
    t = {}
    for k in ("acm", "own"):
        s = SS[k]
        t[f"{k}_delete"] = "ALLOWED" if s.post(f"{URL}/api/method/frappe.client.delete", data={"doctype": "PARIS Audit Log Access", "name": n}).status_code < 400 else "denied"
        t[f"{k}_set_value"] = "ALLOWED" if s.post(f"{URL}/api/method/frappe.client.set_value", data={"doctype": "PARIS Audit Log Access", "name": n,
                                                                                                         "fieldname": "user", "value": "Administrator"}).status_code < 400 else "denied"
        t[f"{k}_insert"] = "ALLOWED" if s.post(f"{URL}/api/resource/PARIS Audit Log Access", json={"doctype": "PARIS Audit Log Access", "user": U[k],
                                                                                                     "access_type": "list"}).status_code < 400 else "denied"
    r = SS["acm"].get(f"{URL}/api/resource/PARIS Audit Log Access", params={"fields": '["name"]'})
    t["acm_reads_access_records"] = "ALLOWED" if r.status_code < 400 and "PALA-" in r.text else "denied"
    t["acm_edits_log"] = "ALLOWED" if SS["acm"].put(f"{URL}/api/resource/PARIS Audit Log/PAL-000001", json={"reason": "rewritten"}).status_code < 400 else "denied"
    t["row_intact"] = bool(get_list("PARIS Audit Log Access", ["name"], {"name": n}))
    info(f"A02 {t}")
    R.check("A02_access_records_cannot_be_changed", t, {k: (True if k == "row_intact" else "denied") for k in t})


for fn in TESTS:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_review4.json")
