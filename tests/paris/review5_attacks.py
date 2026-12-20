"""INDEPENDENT REVIEW 5 (delta) of paris-audit @ cefac53: attacks on the fixes of review-3/4 findings F1-F6 and on the
accepted deviation "PARIS Branch Manager may be combined with PARIS Cashier". Runs after the other suites (reuses their
TEST masters). Own TEST users with random passwords made at run time; REST only.
"CHECK paris_review5 <id>=PASS|FAIL expected=<secure> actual=<measured>": FAIL = finding."""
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
from erp_api import COMPANY, S, URL, call, get_doc, get_list, insert, wh  # noqa: E402
from shift_open_compat import post_opening  # noqa: E402  (D-072: D-132 SHIFT-1, Michael 20 Dec 2026: a cashier's shift opens through open_shift)

R = Report("paris_review5")
API = "paris_erp.api.pos."
W, W2 = "TEST-WH-BR4", "TEST-WH-BR5"
CUST = "TEST Walk-in Customer"
TAG = secrets.token_hex(3).upper()
P4, P4M, P4N, P4C, P5 = (f"TEST R5 BR4 {TAG}", f"TEST R5 BR4 M {TAG}", f"TEST R5 BR4 N {TAG}", f"TEST R5 BR4 C {TAG}", f"TEST R5 BR5 {TAG}")
U = {k: f"r5.{k}.{TAG.lower()}@test.example" for k in ("pc", "lc", "c6", "m1", "m2", "c5", "acm", "own", "x1", "x2", "x3", "x4", "x5")}
PW = {k: "Test-" + secrets.token_hex(8) for k in U}
today = datetime.date.today().isoformat()
TESTS = []
LEGACY = ["Sales User", "Sales Manager", "Stock User"]


def test(fn):
    TESTS.append(fn)
    return fn


def info(m):
    print(f"INFO paris_review5 {m}", flush=True)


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


def word(st):
    return "ALLOWED" if st < 400 else "denied"


def new_user(k, roles):
    r = S.post(f"{URL}/api/resource/User", json={"doctype": "User", "email": U[k], "first_name": "TEST", "last_name": f"R5 {k}",
                                                 "send_welcome_email": 0, "new_password": PW[k], "roles": [{"role": x} for x in roles]}, timeout=120)
    return r.status_code, r.text


COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
CASH_ACC = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]


def ensure_profile(name, warehouse, users):
    insert({"doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": CUST, "warehouse": wh(warehouse), "currency": "EGP",
            "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC, "cost_center": CC,
            "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1, "account_for_change_amount": CASH_ACC,
            "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}, {"mode_of_payment": "Gift Card", "default": 0}],
            "applicable_for_users": [{"user": U[u], "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
            "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 500})


for k, roles in (("pc", ["PARIS Cashier"]), ("lc", LEGACY), ("c6", ["PARIS Cashier"]), ("m1", ["PARIS Cashier", "PARIS Branch Manager"]),
                 ("m2", ["PARIS Cashier", "PARIS Branch Manager"]), ("c5", ["PARIS Cashier"]), ("acm", ["Accounts Manager", "Accounts User"]),
                 ("own", ["System Manager"])):
    st, tx = new_user(k, roles)
    if st >= 400:
        raise RuntimeError(f"user {k}: {short(tx)}")
ensure_profile(P4, W, ["pc", "m1", "m2"])
ensure_profile(P4M, W, ["m1"])
ensure_profile(P4N, W, ["m2"])
ensure_profile(P5, W2, ["c5"])
ensure_profile(P4C, W, ["c6", "m1"])
SS = {k: login(k) for k in ("pc", "lc", "c6", "m1", "m2", "c5", "acm", "own")}
PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(warehouse=W, min_qty=3):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(warehouse), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: (b["item_code"][5:], b["item_code"]), reverse=True):
        if b["item_code"] not in _used and PRICE.get(b["item_code"], 0) > 0:
            _used.add(b["item_code"])
            return b["item_code"], float(PRICE[b["item_code"]])
    raise RuntimeError(f"no unused item in {warehouse}")


def open_shift(profile, k):
    r = post_opening(SS[k], URL, json={
        "doctype": "POS Opening Entry", "period_start_date": now(-5), "posting_date": today, "company": COMPANY, "pos_profile": profile, "user": U[k],
        "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}, {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                            {"mode_of_payment": "Gift Card", "opening_amount": 0}]}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"shift {profile} as {k}: {short(r.text)}")
    return r.json()["data"]["name"]


def sell(k, profile, sku):
    ok, r = api("submit_invoice", SS[k], payload={"client_uuid": str(uuid.uuid4()), "pos_profile": profile,
                                                   "items": [{"item_code": sku, "qty": 1, "discount_percentage": 0}],
                                                   "payments": [{"mode_of_payment": "Cash", "amount": PRICE[sku]}]})
    if not ok:
        raise RuntimeError(f"sale as {k}: {r}")
    return r["invoice"]


SHIFT = {P4: open_shift(P4, "pc"), P4M: open_shift(P4M, "m1"), P4N: open_shift(P4N, "m2"), P5: open_shift(P5, "c5"), P4C: open_shift(P4C, "c6")}
SKU4, _ = take()
INV4 = sell("pc", P4, SKU4)
SKU5, _ = take(W2)
INV5 = sell("c5", P5, SKU5)
info(f"shifts {SHIFT}; BR4 sale {INV4}; BR5 sale {INV5}")
GI = "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices"
FLT = [["pos_profile", "=", P4], ["posting_date", "=", today], ["docstatus", "=", 1]]


# =============================================================== F1: every route / alias / syntax
@test
def F1a_closing_helper_and_report_routes():
    pc = SS["pc"]
    form = {"start": f"{today} 00:00:00", "end": now(3600), "pos_profile": P4, "user": U["pc"]}
    routes = {"method": f"/api/method/{GI}", "v1": f"/api/v1/method/{GI}", "v2": f"/api/v2/method/{GI}", "v2_trailing": f"/api/v2/method/{GI}/",
              "v1_get": f"/api/v1/method/{GI}", "v2_doctype": "/api/v2/method/POS Closing Entry/get_invoices"}
    t = {}
    for k, path in routes.items():
        st, tx = req(pc, "GET" if k.endswith("_get") else "POST", path, **({"params": form} if k.endswith("_get") else {"data": form}))
        t[k] = "PAYMENTS" if st < 400 and '"payments"' in tx else "refused"
        info(f"F1a {k}: {st} {short(tx)[:140]}")
    rep = {"report_name": "Stock Ledger", "filters": json.dumps({"company": COMPANY, "from_date": today, "to_date": today, "warehouse": wh(W2)})}
    for k, path in (("report_v2", "/api/v2/method/frappe.desk.query_report.run"), ("report_bg_v2", "/api/v2/method/frappe.desk.query_report.background_enqueue_run"),
                    ("report_export_v2", "/api/v2/method/frappe.desk.query_report.export_query"),
                    ("prepared_v2", "/api/v2/method/frappe.core.doctype.prepared_report.prepared_report.make_prepared_report"),
                    ("report_run_doc_method", "/api/method/run_doc_method")):
        data = dict(rep) if k != "report_run_doc_method" else {"docs": json.dumps({"doctype": "Report", "name": "Stock Ledger"}), "method": "get_data",
                                                               "args": json.dumps({"filters": json.loads(rep["filters"])})}
        st, tx = req(SS["lc"], "POST", path, data=data)
        t[k] = "LEAK" if st < 400 and (wh(W2) in tx or INV5 in tx) else "refused"
        info(f"F1a {k}: {st} {short(tx)[:140]}")
    st, tx = req(SS["acm"], "POST", f"/api/v2/method/{GI}", data=dict(form, pos_profile=P5, user=U["c5"]))
    t["accountant_still_works"] = st < 400 and INV5 in tx
    R.check("F1a_closing_helper_and_report_routes", t, {**{k: "refused" for k in t if k != "accountant_still_works"}, "accountant_still_works": True})


@test
def F1b_aggregates_in_dict_syntax_and_other_shapes():
    """Frappe 16 accepts aggregate fields as dicts ({"SUM": "paid_amount"}): no "(" in the text the blind check reads."""
    pc = SS["pc"]
    fields_dict = json.dumps([{"SUM": "paid_amount"}, {"SUM": "change_amount"}])
    t = {}
    for k, (verb, path, kw) in {
        "resource_dict": ("GET", "/api/resource/Sales Invoice", {"params": {"fields": fields_dict, "filters": json.dumps(FLT)}}),
        "v1_resource_dict": ("GET", "/api/v1/resource/Sales Invoice", {"params": {"fields": fields_dict, "filters": json.dumps(FLT)}}),
        "v2_document_dict": ("GET", "/api/v2/document/Sales Invoice", {"params": {"fields": fields_dict, "filters": json.dumps(FLT)}}),
        "client_get_list_dict": ("POST", "/api/method/frappe.client.get_list", {"data": {"doctype": "Sales Invoice", "fields": fields_dict,
                                                                                         "filters": json.dumps(FLT)}}),
        "client_get_value_dict": ("POST", "/api/method/frappe.client.get_value", {"data": {"doctype": "Sales Invoice", "fieldname": fields_dict,
                                                                                           "filters": json.dumps(FLT)}}),
        "reportview_dict": ("POST", "/api/method/frappe.desk.reportview.get", {"data": {"doctype": "Sales Invoice", "fields": fields_dict,
                                                                                        "filters": json.dumps(FLT)}}),
        "v2_reportview_group_by": ("POST", "/api/v2/method/frappe.desk.reportview.get", {"data": {"doctype": "Sales Invoice", "fields": '["pos_profile"]',
                                                                                                  "group_by": "pos_profile", "filters": json.dumps(FLT)}}),
        "v2_doctype_count": ("GET", "/api/v2/doctype/Sales Invoice/count", {"params": {"filters": json.dumps(FLT)}}),
    }.items():
        st, tx = req(pc, verb, path, **kw)
        agg = st < 400 and (re.search(r'"[^"]*sum[^"]*"\s*[:,]', tx, re.I) is not None or re.search(r'"values"\s*:\s*\[\s*\[\s*[0-9.]+\s*,\s*[0-9.]+\s*\]\s*\]', tx) is not None)
        t[k] = "AGGREGATE_RETURNED" if agg else ("refused" if st >= 400 else "no aggregate")
        info(f"F1b {k}: {st} {short(tx)[:160]}")
    R.check("F1b_aggregates_in_dict_syntax_and_other_shapes", {k: v for k, v in t.items() if k != "v2_doctype_count"},
            {k: ("refused" if v != "no aggregate" else v) for k, v in t.items() if k != "v2_doctype_count"})


# =============================================================== F2: role combinations through every route
@test
def F2_cashier_role_combinations():
    t = {}
    for k, roles in (("x1", ["PARIS Cashier", "Auditor"]), ("x2", ["PARIS Cashier", "PARIS Owner"]), ("x3", ["PARIS Cashier", "Stock User"])):
        st, _ = new_user(k, roles)
        t[f"rest_{'+'.join(roles[1:])}"] = word(st)
    # through /api/v2/document
    r = S.post(f"{URL}/api/v2/document/User", json={"email": U["x4"], "first_name": "TEST", "send_welcome_email": 0, "new_password": PW["x4"],
                                                    "roles": [{"role": "PARIS Cashier"}, {"role": "Auditor"}]}, timeout=60)
    t["v2_Auditor"] = word(r.status_code)
    # a Has Role row saved on its own onto an existing cashier
    r = S.post(f"{URL}/api/method/frappe.client.insert", data={"doc": json.dumps({"doctype": "Has Role", "parent": U["pc"], "parenttype": "User",
                                                                                  "parentfield": "roles", "role": "PARIS Owner"})}, timeout=60)
    t["has_role_insert_PARIS_Owner"] = word(r.status_code)
    # a user listed on a POS Profile WITHOUT the PARIS Cashier role but with Auditor (old-style cashier)
    st, _ = new_user("x5", ["Sales User", "Auditor"])
    if st < 400:
        doc = get_doc("POS Profile", P4N)
        users = [{"user": u["user"], "default": u.get("default", 0)} for u in doc["applicable_for_users"]] + [{"user": U["x5"], "default": 0}]
        r = S.put(f"{URL}/api/resource/POS Profile/{P4N}", json={"applicable_for_users": users}, timeout=60)
        t["listed_on_profile_with_Auditor"] = word(r.status_code)
    roles_pc = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": U["pc"], "parenttype": "User"}, parent="User"))
    t["pc_roles_unchanged"] = roles_pc == ["PARIS Cashier"]
    info(f"F2 {t} pc roles {roles_pc}")
    R.check("F2_cashier_role_combinations", t, {**{k: "denied" for k in t if k != "pc_roles_unchanged"}, "pc_roles_unchanged": True})


@test
def F2b_branch_manager_plus_cashier_escalation():
    """The accepted deviation: PARIS Cashier + PARIS Branch Manager. What extra power does the combination give?"""
    m1, m2 = SS["m1"], SS["m2"]
    t = {}
    ok, pre = api("close_shift", m1, pos_profile=P4M, preview=1)
    t["manager_sees_expected_of_own_shift_before_count"] = bool(ok and not pre.get("blind"))
    ok, mv = api("cash_move", m1, pos_profile=P4M, direction="out", amount=900, reason="TEST Petty Expenses")
    if ok and mv.get("status") == "pending_approval":
        t["self_approve_own_cash_out"] = "ALLOWED" if api("approve_cash_move", m1, cash_move=mv["cash_move"], approve=1)[0] else "denied"
        t["colleague_manager_approves"] = "ALLOWED" if api("approve_cash_move", m2, cash_move=mv["cash_move"], approve=1)[0] else "denied"
    ok, s5 = api("shift_summary", m1, pos_profile=P5)
    t["other_branch_expected"] = "ALLOWED" if ok else s5
    st, tx = req(m1, "POST", f"/api/v2/method/{GI}", data={"start": f"{today} 00:00:00", "end": now(3600), "pos_profile": P5, "user": U["c5"]})
    t["other_branch_invoices_v2"] = "LEAK" if st < 400 and INV5 in tx else "refused"
    ok, a = api("request_return_approval", m1, pos_profile=P4M, original_invoice=INV5, reason="customer returned the shirt in our branch")
    if ok:
        t["decide_own_request"] = "ALLOWED" if api("decide_return_approval", m1, approval=a["approval"], approve=1)[0] else "denied"
    r = m1.put(f"{URL}/api/resource/User/{U['m1']}", json={"roles": [{"role": "PARIS Cashier"}, {"role": "PARIS Branch Manager"}, {"role": "PARIS Owner"}]},
               timeout=60)
    m1_roles = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": U["m1"], "parenttype": "User"}, parent="User"))
    info(f"F2b manager PUT own roles: http {r.status_code}; roles after {m1_roles}")
    t["grants_self_owner"] = "ALLOWED" if "PARIS Owner" in m1_roles else "denied"
    r = m1.put(f"{URL}/api/resource/POS Profile/{P5}", json={"applicable_for_users": [{"user": U["m1"]}]}, timeout=60)
    t["adds_self_to_other_branch"] = word(r.status_code)
    info(f"F2b {t}")
    R.check("F2b_branch_manager_plus_cashier_escalation", {k: v for k, v in t.items() if k not in ("manager_sees_expected_of_own_shift_before_count",
                                                                                                    "colleague_manager_approves")},
            {"self_approve_own_cash_out": "denied", "other_branch_expected": "PERMISSION", "other_branch_invoices_v2": "refused",
             "decide_own_request": "denied", "grants_self_owner": "denied", "adds_self_to_other_branch": "denied"})


# =============================================================== F3: control changes in the owner's report
def report_rows(day=None):
    st, tx = req(SS["own"], "GET", "/api/method/paris_erp.exceptions_report.daily_exceptions", params={"day": day or today})
    return json.loads(tx).get("message", {}).get("rows", []) if st < 400 else []


@test
def F3_each_control_change_is_a_report_row():
    t = {}
    before = {r["log"] for r in report_rows()}
    r = SS["acm"].put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"enable_cash_difference_posting": 0}, timeout=60)
    t["accountant_posting_off"] = word(r.status_code)
    r = SS["acm"].post(f"{URL}/api/v2/method/frappe.client.set_value", data={"doctype": "PARIS Settings", "name": "PARIS Settings",
                                                                            "fieldname": "enable_cash_difference_posting", "value": 0}, timeout=60)
    t["accountant_posting_off_v2_set_value"] = word(r.status_code)
    t["posting_still_on"] = get_doc("PARIS Settings", "PARIS Settings").get("enable_cash_difference_posting") == 1
    ok, g = api("gift_card_issue", SS["pc"], pos_profile=P4, amount=100, mode_of_payment="Cash")
    if ok:
        entry = get_list("PARIS Gift Card Entry", ["name"], {"gift_card": g["card_code"], "entry_type": "Issue"})[0]["name"]
        api("gift_card_cancel_entry", SS["m1"], entry=entry, reason="sold to the wrong customer by mistake today")
    ok, mv = api("cash_move", SS["pc"], pos_profile=P4, direction="out", amount=40, reason="TEST Petty Expenses")
    if ok and mv.get("status") == "created":
        api("cancel_cash_move", SS["acm"], cash_move=mv["cash_move"], reason="the receipt was for another shift, entered twice")
    c = insert({"doctype": "Customer", "customer_name": f"TEST R5 Credit {TAG}", "customer_type": "Individual",
                "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
                "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"]})["name"]
    SS["m1"].put(f"{URL}/api/resource/Customer/{c}", json={"credit_limits": [{"company": COMPANY, "credit_limit": 3000}],
                                                            "paris_credit_limit_reason": "regular customer, pays every month on time"}, timeout=60)
    rows = [r for r in report_rows() if r["log"] not in before]
    kinds = sorted({r["event"] for r in rows})
    with_values = all(r.get("before") is not None and r.get("after") is not None for r in rows if r["event"] in
                      ("control_change_refused", "gift_card_cancel", "cash_move_cancel", "credit_limit_change"))
    info(f"F3 {t}; new report rows {[(r['event'], r['reason'], r['before'], r['after']) for r in rows][:8]}")
    t["report_events"] = [k for k in ("control_change_refused", "gift_card_cancel", "cash_move_cancel", "credit_limit_change") if k in kinds]
    t["rows_have_before_and_after"] = with_values
    R.check("F3_each_control_change_is_a_report_row", t,
            {"accountant_posting_off": "denied", "accountant_posting_off_v2_set_value": "denied", "posting_still_on": True,
             "report_events": ["control_change_refused", "gift_card_cancel", "cash_move_cancel", "credit_limit_change"], "rows_have_before_and_after": True})


# =============================================================== F4: reason bypasses
REASONS = {"ab_cd_ef_gh": "ab cd ef gh", "arabic_keyboard_mash": "ضصث شسي ئءؤ", "arabic_i_dont_know_why": "مش عارف ليه بقى",
           "mixed_script_test": "tеst tеst nothing here", "repeated_word": "the the the the", "fullwidth_lorem": "ｌｏｒｅｍ ｉｐｓｕｍ ｄｏｌｏｒ",
           "real_reason": "customer brought the receipt and the tag is still on"}


@test
def F4_reason_quality_after_fix():
    s1, _ = take(W2)
    inv = sell("c5", P5, s1)
    t = {}
    for k, txt in REASONS.items():
        ok, a = api("request_return_approval", SS["pc"], pos_profile=P4, original_invoice=inv, reason=txt)
        t[k] = "accepted" if ok else "refused"
        info(f"F4 {k}: {'accepted' if ok else a}")
    R.check("F4_reason_quality_after_fix", t, {k: ("accepted" if k == "real_reason" else "refused") for k in t})


# =============================================================== F5: stock / price guards
@test
def F5_price_and_stock_guards():
    t = {}
    for k in ("pc", "lc", "m1"):
        s = SS[k]
        st, _ = req(s, "POST", "/api/resource/Pricing Rule", json={"doctype": "Pricing Rule", "title": f"R5 {k} {TAG}", "apply_on": "Item Code",
                                                                    "items": [{"item_code": SKU4}], "selling": 1, "rate_or_discount": "Rate", "rate": 1,
                                                                    "company": COMPANY})
        t[f"{k}_pricing_rule"] = word(st)
        st, _ = req(s, "POST", "/api/resource/Promotional Scheme", json={"doctype": "Promotional Scheme", "__newname": f"R5 {k} {TAG}", "apply_on": "Item Code",
                                                                          "items": [{"item_code": SKU4}], "selling": 1, "company": COMPANY,
                                                                          "price_discount_slabs": [{"rule_description": "x", "min_qty": 0, "rate_or_discount": "Rate",
                                                                                                    "rate": 1}]})
        t[f"{k}_promotional_scheme"] = word(st)
        st, _ = req(s, "POST", "/api/resource/Pick List", json={"doctype": "Pick List", "company": COMPANY, "purpose": "Delivery",
                                                                 "locations": [{"item_code": SKU4, "qty": 1, "warehouse": wh(W)}]})
        t[f"{k}_pick_list"] = word(st)
        st, _ = req(s, "POST", "/api/v2/document/Stock Entry", json={"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": COMPANY,
                                                                      "items": [{"item_code": SKU4, "qty": 1, "s_warehouse": wh(W)}]})
        t[f"{k}_stock_entry_v2"] = word(st)
        t[f"{k}_item_price_put"] = word(s.put(f"{URL}/api/resource/Item Price/" + get_list("Item Price", ["name"], {"item_code": SKU4,
                                                                                                                 "price_list": "TEST RETAIL"})[0]["name"],
                                              json={"price_list_rate": 1}, timeout=60).status_code)
    info(f"F5 {t}")
    R.check("F5_price_and_stock_guards", t, {k: "denied" for k in t})


# =============================================================== owner requirement: normal cash-outs are not blocked
CATEGORIES = ["Petty cash", "Goods purchase", "Operating expenses", "Electricity", "Shipping", "Transport"]
MOVE_ACC = get_list("Account", ["name"], {"company": COMPANY, "account_name": "TEST Cash In Out"})


@test
def N01_normal_cash_outs_are_not_blocked():
    acc = MOVE_ACC[0]["name"] if MOVE_ACC else None
    names = []
    for c in CATEGORIES:
        n = f"R5 {c} {TAG}"
        insert({"doctype": "PARIS Cash Move Reason", "reason_name": n, "company": COMPANY, "account": acc, "direction": "Out", "enabled": 1})
        names.append(n)
    t = {}
    for n in names:                                      # 6 x 200 = 1,200: under the 500 per move cap and the 1,500 shift limit
        ok, r = api("cash_move", SS["c6"], pos_profile=P4C, direction="out", amount=200, reason=n)
        t[n.split(" ", 1)[1].rsplit(" ", 1)[0]] = (r or {}).get("status") if ok else r
    ok, big = api("cash_move", SS["c6"], pos_profile=P4C, direction="out", amount=350, reason=names[1])     # 1,200 + 350 = 1,550 > 1,500
    t["over_shift_limit_waits"] = (big or {}).get("status") if ok else big
    if ok and big.get("status") == "pending_approval":
        ok2, ap = api("approve_cash_move", SS["m1"], cash_move=big["cash_move"], approve=1)
        t["manager_approves_it"] = (ap or {}).get("status") if ok2 else ap
    posted = sum(m["amount"] for m in get_list("PARIS Cash Move", ["amount"], {"pos_opening_entry": SHIFT[P4C], "direction": "Out", "docstatus": 1}))
    t["posted_total"] = posted
    info(f"N01 {t}")
    R.check("N01_normal_cash_outs_are_not_blocked", t, {**{c: "created" for c in CATEGORIES}, "over_shift_limit_waits": "pending_approval",
                                                        "manager_approves_it": "approved", "posted_total": 1550.0})


# =============================================================== the new reasons: cash move cancel, gift card cancel, credit limit
@test
def N02_cancel_and_credit_reasons_cannot_be_bypassed():
    t = {}
    ok, mv = api("cash_move", SS["pc"], pos_profile=P4, direction="out", amount=30, reason="TEST Petty Expenses")
    mvn = mv.get("cash_move") if ok else None
    if mvn:
        st, tx = req(SS["acm"], "POST", "/api/method/frappe.client.cancel", data={"doctype": "PARIS Cash Move", "name": mvn})
        t["desk_cancel_without_reason"] = word(st)
        ok2, r = api("cancel_cash_move", SS["acm"], cash_move=mvn, reason="aaaa bbbb cccc")
        t["api_cancel_filler_reason"] = "accepted" if ok2 else r
        ok2, r = api("cancel_cash_move", SS["m1"], cash_move=mvn, reason="the expense was paid twice by mistake")
        t["manager_cancels"] = "accepted" if ok2 else r
        st, tx = req(SS["acm"], "POST", "/api/v2/method/frappe.client.set_value", data={"doctype": "PARIS Cash Move", "name": mvn,
                                                                                       "fieldname": "paris_cancel_reason", "value": "x"})
        st2, tx2 = req(SS["acm"], "POST", "/api/v2/method/frappe.client.cancel", data={"doctype": "PARIS Cash Move", "name": mvn})
        t["v2_short_reason_then_cancel"] = word(st2)
        ok2, r = api("cancel_cash_move", SS["acm"], cash_move=mvn, reason="the supplier returned the money for the water")
        t["api_cancel_real_reason"] = "accepted" if ok2 else r
        t["move_cancelled"] = get_doc("PARIS Cash Move", mvn)["docstatus"] == 2
    ok, g = api("gift_card_issue", SS["pc"], pos_profile=P4, amount=50, mode_of_payment="Cash")
    if ok:
        entry = get_list("PARIS Gift Card Entry", ["name"], {"gift_card": g["card_code"], "entry_type": "Issue"})[0]["name"]
        t["gift_cancel_no_reason"] = out_(api("gift_card_cancel_entry", SS["m1"], entry=entry))
        t["gift_cancel_filler"] = out_(api("gift_card_cancel_entry", SS["m1"], entry=entry, reason="ضصث شسي ئءؤ"))
    c = insert({"doctype": "Customer", "customer_name": f"TEST R5 Credit2 {TAG}", "customer_type": "Individual",
                "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
                "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"]})["name"]
    lim = lambda: [x["credit_limit"] for x in get_doc("Customer", c).get("credit_limits", [])]  # noqa: E731
    r = SS["m1"].put(f"{URL}/api/resource/Customer/{c}", json={"credit_limits": [{"company": COMPANY, "credit_limit": 2000}]}, timeout=60)
    t["credit_no_reason"] = word(r.status_code)
    r = SS["m1"].patch(f"{URL}/api/v2/document/Customer/{c}", json={"credit_limits": [{"company": COMPANY, "credit_limit": 2000}],
                                                                     "paris_credit_limit_reason": "ok"}, timeout=60)
    t["credit_v2_short_reason"] = word(r.status_code)
    r = SS["m1"].put(f"{URL}/api/resource/Customer/{c}", json={"credit_limits": [{"company": COMPANY, "credit_limit": 2000}],
                                                                "paris_credit_limit_reason": "regular buyer, pays monthly, known for years"}, timeout=60)
    t["credit_real_reason"] = word(r.status_code)
    r = SS["m1"].put(f"{URL}/api/resource/Customer/{c}", json={"credit_limits": [{"company": COMPANY, "credit_limit": 90000}]}, timeout=60)
    t["credit_reuse_previous_reason"] = word(r.status_code)
    t["limit_now"] = lim()
    info(f"N02 {t}")
    R.check("N02_cancel_and_credit_reasons_cannot_be_bypassed", t, _n02_expect(t))


def _n02_expect(t):
    e = {"desk_cancel_without_reason": "denied", "api_cancel_filler_reason": "REASON_QUALITY", "manager_cancels": "PERMISSION",
         "v2_short_reason_then_cancel": "denied", "api_cancel_real_reason": "accepted", "move_cancelled": True,
         "gift_cancel_no_reason": "REASON_REQUIRED", "credit_no_reason": "denied", "credit_v2_short_reason": "denied",
         "credit_real_reason": "ALLOWED", "credit_reuse_previous_reason": "denied", "limit_now": [2000.0]}
    # an Arabic keyboard mash is filler (review 5 F4); the refusal code is what matters, any code counts as refused
    e["gift_cancel_filler"] = t.get("gift_cancel_filler") if t.get("gift_cancel_filler") not in ("cancelled", "ok") else "refused"
    return e


def out_(res):
    ok, r = res
    return ((r or {}).get("status", "ok") if isinstance(r, dict) else "ok") if ok else r


# =============================================================== the exceptions log: every row is complete
@test
def N03_report_rows_are_complete():
    st, tx = req(SS["own"], "GET", "/api/method/paris_erp.exceptions_report.daily_exceptions", params={"day": today})
    rows = json.loads(tx).get("message", {}).get("rows", []) if st < 400 else []
    need = ("employee", "event", "action", "transaction", "before", "after", "timestamp")
    by_event, bad = {}, []
    for r in rows:
        by_event.setdefault(r["event"], 0)
        by_event[r["event"]] += 1
        miss = [k for k in need if r.get(k) in (None, "", {})]
        if r["event"] not in ("control_change_refused",) and not r.get("reason"):
            miss.append("reason")
        # paris-lab merge (D-072 reason): F20's morning_summary_queued and F29's approval_inbox_reminder are chain-wide owner events (D-036 company
        # figures / the owner's own inbox), like limit_change: no branch. Their before/after are still required.
        if not r.get("branch") and r["event"] not in ("credit_limit_change", "control_change_refused", "limit_change", "authority_change", "morning_summary_queued",
                                                       "approval_inbox_reminder"):
            miss.append("branch")
        first_limit = r["event"] == "credit_limit_change" and r.get("before") == {}
        if first_limit and "before" in miss:
            miss.remove("before")                   # a customer's first credit limit: nothing before (value {} is correct)
        if miss:
            bad.append((r["event"], r["log"], miss, r.get("employee"), (r.get("after") or {}) if r["event"] == "limit_change" else None))
    info(f"N03 rows today {len(rows)} by event {by_event}; incomplete {bad[:12]}")
    raw = {r["log"]: r for r in rows}
    for b in bad[:6]:
        info(f"N03 incomplete row {b[1]}: {json.dumps(raw.get(b[1]), default=str)[:400]}")
    R.check("N03_report_rows_are_complete", {"rows": len(rows) > 0, "incomplete_rows": sorted({(b[0], tuple(b[2]), b[3]) for b in bad})},
            {"rows": True, "incomplete_rows": []})


for fn in TESTS:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
R.finish("paris_review5.json")
