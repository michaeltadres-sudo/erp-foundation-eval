"""INDEPENDENT REVIEW 6 (delta) of paris-audit @ 7cc1674: the query-level aggregate guard (F1b), the deny-list for users
listed on a POS Profile without PARIS Cashier (F2), and Arabic reason bypasses (F4). Runs after the other suites.
Own TEST users with random passwords made at run time; REST only. "CHECK paris_review6 <id>=PASS|FAIL ...": FAIL = finding."""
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

R = Report("paris_review6")
API = "paris_erp.api.pos."
W, W2 = "TEST-WH-BR4", "TEST-WH-BR5"
CUST = "TEST Walk-in Customer"
TAG = secrets.token_hex(3).upper()
P4, P4L, P5 = f"TEST R6 BR4 {TAG}", f"TEST R6 BR4 L {TAG}", f"TEST R6 BR5 {TAG}"
U = {k: f"r6.{k}.{TAG.lower()}@test.example" for k in ("pc", "c5", "l1", "l2", "l3", "l4")}
PW = {k: "Test-" + secrets.token_hex(8) for k in U}
today = datetime.date.today().isoformat()
TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


def info(m):
    print(f"INFO paris_review6 {m}", flush=True)


def short(t):
    return " ".join(str(t).split())[:200]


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


def req(sess, verb, path, **kw):
    r = sess.request(verb, URL + path, timeout=300, **kw)
    return r.status_code, r.text


COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
CASH_ACC = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]


def new_user(k, roles):
    r = S.post(f"{URL}/api/resource/User", json={"doctype": "User", "email": U[k], "first_name": "TEST", "last_name": f"R6 {k}",
                                                 "send_welcome_email": 0, "new_password": PW[k], "roles": [{"role": x} for x in roles]}, timeout=120)
    return r.status_code, r.text


def profile(name, warehouse, users):
    return FX().post(f"{URL}/api/resource/POS Profile", json={
        "doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": CUST, "warehouse": wh(warehouse), "currency": "EGP",
        "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC, "cost_center": CC,
        "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1, "account_for_change_amount": CASH_ACC,
        "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}, {"mode_of_payment": "Gift Card", "default": 0}],
        "applicable_for_users": [{"user": U[u], "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 500}, timeout=120)


for k in ("pc", "c5"):
    new_user(k, ["PARIS Cashier"])
for name, whs, users in ((P4, W, ["pc"]), (P5, W2, ["c5"])):
    r = profile(name, whs, users)
    if r.status_code >= 400:
        raise RuntimeError(f"profile {name}: {short(r.text)}")
SS = {k: login(k) for k in ("pc", "c5")}
PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(warehouse=W, min_qty=3):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(warehouse), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: (b["item_code"][6:], b["item_code"])):
        if b["item_code"] not in _used and PRICE.get(b["item_code"], 0) > 0:
            _used.add(b["item_code"])
            return b["item_code"], float(PRICE[b["item_code"]])
    raise RuntimeError(f"no unused item in {warehouse}")


def open_shift(profile_name, k):
    r = post_opening(SS[k], URL, json={
        "doctype": "POS Opening Entry", "period_start_date": now(-5), "posting_date": today, "company": COMPANY, "pos_profile": profile_name, "user": U[k],
        "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}, {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                            {"mode_of_payment": "Gift Card", "opening_amount": 0}]}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"shift as {k}: {short(r.text)}")
    return r.json()["data"]["name"]


def sell(k, profile_name, sku):
    ok, r = api("submit_invoice", SS[k], payload={"client_uuid": str(uuid.uuid4()), "pos_profile": profile_name,
                                                   "items": [{"item_code": sku, "qty": 1, "discount_percentage": 0}],
                                                   "payments": [{"mode_of_payment": "Cash", "amount": PRICE[sku]}]})
    if not ok:
        raise RuntimeError(f"sale as {k}: {r}")
    return r["invoice"]


SHIFT = {P4: open_shift(P4, "pc"), P5: open_shift(P5, "c5")}
S1, PR1 = take()
S2, PR2 = take()
INV1, INV2 = sell("pc", P4, S1), sell("pc", P4, S2)
SALES = round(PR1 + PR2, 2)
info(f"shift {SHIFT[P4]}: sales {INV1}, {INV2}; cash sales {SALES}")
FLT = [["pos_profile", "=", P4], ["posting_date", "=", today], ["docstatus", "=", 1]]


def total_in(text):
    """True when the answer carries the shift's cash sales total (the number a blind cashier must not get in one answer)."""
    return any(abs(float(x) - SALES) < 0.01 for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", text or ""))


# =============================================================== F1c: other aggregate routes
@test
def F1c_aggregates_through_other_methods():
    pc = SS["pc"]
    t = {}
    card = {"document_type": "Sales Invoice", "function": "Sum", "aggregate_function_based_on": "paid_amount", "type": "Document Type"}
    st, tx = req(pc, "POST", "/api/method/frappe.desk.doctype.number_card.number_card.get_result",
                 data={"doc": json.dumps(card), "filters": json.dumps(FLT)})
    t["number_card_sum"] = "TOTAL_RETURNED" if st < 400 and total_in(tx) else ("refused" if st >= 400 else "no total")
    info(f"F1c number card: {st} {short(tx)}")
    st, tx = req(pc, "POST", "/api/v2/method/frappe.desk.doctype.number_card.number_card.get_result",
                 data={"doc": json.dumps(card), "filters": json.dumps(FLT)})
    t["number_card_sum_v2"] = "TOTAL_RETURNED" if st < 400 and total_in(tx) else ("refused" if st >= 400 else "no total")
    chart = {"chart_type": "Sum", "document_type": "Sales Invoice", "based_on": "posting_date", "value_based_on": "paid_amount", "type": "Line",
             "timespan": "Last Week", "time_interval": "Daily", "filters_json": json.dumps(FLT), "chart_name": f"r6 {TAG}"}
    st, tx = req(pc, "POST", "/api/method/frappe.desk.doctype.dashboard_chart.dashboard_chart.get", data={"chart": json.dumps(chart), "refresh": 1})
    t["dashboard_chart_sum"] = "TOTAL_RETURNED" if st < 400 and total_in(tx) else ("refused" if st >= 400 else "no total")
    info(f"F1c dashboard chart: {st} {short(tx)}")
    chart_g = dict(chart, chart_type="Group By", group_by_type="Sum", group_by_based_on="pos_profile", aggregate_function_based_on="paid_amount")
    st, tx = req(pc, "POST", "/api/method/frappe.desk.doctype.dashboard_chart.dashboard_chart.get", data={"chart": json.dumps(chart_g), "refresh": 1})
    t["dashboard_chart_group_by_sum"] = "TOTAL_RETURNED" if st < 400 and total_in(tx) else ("refused" if st >= 400 else "no total")
    info(f"F1c dashboard chart group by: {st} {short(tx)}")
    # child tables, every route, dict syntax / distinct / as_list / pluck
    child = {"doctype": "Sales Invoice Payment", "parent": "Sales Invoice", "filters": json.dumps([["parent", "in", [INV1, INV2]]])}
    for k, (verb, path, kw) in {
        "child_dict_method": ("POST", "/api/method/frappe.client.get_list", {"data": dict(child, fields=json.dumps([{"SUM": "amount"}]))}),
        "child_dict_v1": ("POST", "/api/v1/method/frappe.client.get_list", {"data": dict(child, fields=json.dumps([{"SUM": "amount"}]))}),
        "child_dict_v2": ("POST", "/api/v2/method/frappe.client.get_list", {"data": dict(child, fields=json.dumps([{"SUM": "amount"}]))}),
        "child_distinct": ("POST", "/api/method/frappe.client.get_list", {"data": dict(child, fields='["amount"]', distinct=1)}),
        "child_reportview_aggregate": ("POST", "/api/method/frappe.desk.reportview.get", {"data": dict(child, fields='["amount"]',
                                                                                                         aggregate_on_field="amount",
                                                                                                         aggregate_function="sum")}),
        "parent_order_by_sum": ("POST", "/api/method/frappe.client.get_list", {"data": {"doctype": "Sales Invoice", "fields": '["name"]',
                                                                                         "filters": json.dumps(FLT), "order_by": "sum(paid_amount) desc"}}),
        "parent_json_body_dict": ("POST", "/api/method/frappe.client.get_list", {"json": {"doctype": "Sales Invoice", "fields": [{"SUM": "paid_amount"}],
                                                                                         "filters": FLT}}),
    }.items():
        st, tx = req(pc, verb, path, **kw)
        t[k] = "TOTAL_RETURNED" if st < 400 and total_in(tx) else ("refused" if st >= 400 else "no total")
        info(f"F1c {k}: {st} {short(tx)[:160]}")
    st, tx = req(pc, "POST", "/api/method/frappe.client.get_list", data=dict(child, fields='["amount"]', as_list=1))
    t["child_rows_as_list_info"] = "rows" if st < 400 else "refused"         # individual rows: the accepted limit (adding up by hand)
    R.check("F1c_aggregates_through_other_methods", {k: v for k, v in t.items() if not k.endswith("_info")},
            {k: ("refused" if v == "TOTAL_RETURNED" else v) for k, v in t.items() if not k.endswith("_info")})


# =============================================================== F2c: listed users without PARIS Cashier (deny-list)
@test
def F2c_listed_user_role_deny_list():
    t = {}
    for k, roles in (("l1", ["Sales User", "HR Manager"]), ("l2", ["Sales User", "Purchase User"]), ("l3", ["Sales User", "Website Manager"]),
                     ("l4", ["Sales User", "Auditor"])):
        st, _ = new_user(k, roles)
        if st >= 400:
            t["+".join(roles[1:])] = "user not created"
            continue
        r = profile(f"TEST R6 L{k} {TAG}", W, [k])
        t["+".join(roles[1:])] = "ALLOWED" if r.status_code < 400 else "denied"
    info(f"F2c {t}")
    R.check("F2c_listed_user_role_deny_list", t, {"HR Manager": "denied", "Purchase User": "denied", "Website Manager": "denied", "Auditor": "denied"})


# =============================================================== F4b: Arabic reason bypasses
REASONS = {
    "tatweel_dont_know": "مـش عـارف لـيـه",
    "presentation_forms": "ﻣﺶ ﻋﺎﺭﻑ ﻟﻴﻪ ﺑﻘﻰ",
    "just_like_that": "كده وخلاص يعني بس",
    "nothing_happened": "مفيش حاجة حصلت خالص",
    "any_reason_words": "سبب سبب سبب سبب",
    "mixed_digits": "١٢٣ ٤٥٦ ٧٨٩ ١٠",
    "persian_letters": "مش عارف چرا",
    "real_reason": "العميل رجع القطعة بالفاتورة والتيكت لسه عليها",
}


@test
def F4b_arabic_reason_bypasses():
    s1, _ = take(W2)
    inv = sell("c5", P5, s1)
    t = {}
    for k, txt in REASONS.items():
        ok, a = api("request_return_approval", SS["pc"], pos_profile=P4, original_invoice=inv, reason=txt)
        t[k] = "accepted" if ok else "refused"
        info(f"F4b {k}: {'accepted' if ok else a}")
    R.check("F4b_arabic_reason_bypasses", t, {k: ("accepted" if k == "real_reason" else "refused") for k in t})


for fn in TESTS:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_review6.json")
