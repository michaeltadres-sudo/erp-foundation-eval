"""INDEPENDENT REVIEW 3 (delta) of paris-audit @ 0b963b0: D-026, the review-2 fixes, D-027 A (two-person rule) and
D-027 B (owner's exceptions report, reason quality). Runs AFTER audit_pos.py and review2_attacks.py in the same job
(reuses their TEST masters). Own TEST users (random passwords made at run time, never stored), REST only.
Every result is "CHECK paris_review3 <id>=PASS|FAIL expected=<secure behaviour> actual=<measured>": FAIL = finding.
Synthetic TEST data only."""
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

R = Report("paris_review3")
API = "paris_erp.api.pos."
W, W2 = "TEST-WH-BR4", "TEST-WH-BR5"
CUST = "TEST Walk-in Customer"
LEGACY_ROLES = ["Sales User", "Sales Manager", "Stock User", "TEST PARIS Cashier"]     # the roles the earlier suites gave cashiers
TAG = secrets.token_hex(3).upper()
P4, P4M, P4O, P5 = f"TEST R3 BR4 {TAG}", f"TEST R3 BR4 M {TAG}", f"TEST R3 BR4 O {TAG}", f"TEST R3 BR5 {TAG}"
U = {k: f"r3.{k}.{TAG.lower()}@test.example" for k in ("pc", "lc", "c5", "m1", "acm", "own", "web", "aud", "pco", "rp")}
PW = {k: "Test-" + secrets.token_hex(8) for k in U}
today = datetime.date.today().isoformat()
TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


def info(msg):
    print(f"INFO paris_review3 {msg}", flush=True)


def now(delta=0):
    return (datetime.datetime.now() + datetime.timedelta(seconds=delta)).strftime("%Y-%m-%d %H:%M:%S")


def short(t):
    return " ".join(str(t).split())[:220]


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


def call_as(sess, path, verb="POST", **form):
    """Any route (path starts with /api/...): (status, text)."""
    if verb == "GET":
        r = sess.get(URL + path, params=form, timeout=300)
    else:
        r = sess.request(verb, URL + path, data=form, timeout=300)
    return r.status_code, r.text


def word(status):
    return "ALLOWED" if status < 400 else "denied"


def leak(status, text, *canaries):
    return "LEAK" if status < 400 and any(c and c in text for c in canaries) else "none"


def audit_rows(**f):
    return get_list("PARIS Audit Log", ["name", "event", "reference_doctype", "reference_name", "details"], f)


# ---------------- setup (Administrator prepares TEST masters only) ----------------
COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
CASH_ACC = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]


def new_user(k, roles, user_type=None):
    doc = {"doctype": "User", "email": U[k], "first_name": "TEST", "last_name": f"R3 {k}", "send_welcome_email": 0, "new_password": PW[k],
           "roles": [{"role": r} for r in roles]}
    if user_type:
        doc["user_type"] = user_type
    r = S.post(f"{URL}/api/resource/User", json=doc, timeout=120)
    return r.status_code, r.text


def ensure_profile(name, warehouse, users):
    insert({"doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": CUST, "warehouse": wh(warehouse), "currency": "EGP",
            "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"], "write_off_cost_center": CC,
            "cost_center": CC, "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1,
            "account_for_change_amount": CASH_ACC,
            "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0},
                         {"mode_of_payment": "Gift Card", "default": 0}],
            "applicable_for_users": [{"user": U[u], "default": 1 if i == 0 else 0} for i, u in enumerate(users)]})
    S.put(f"{URL}/api/resource/POS Profile/{name}", json={"paris_max_discount_percent": 15, "paris_cash_move_cap": 500}, timeout=120)


for k, roles in (("pc", ["PARIS Cashier"]), ("lc", LEGACY_ROLES), ("c5", ["PARIS Cashier"]), ("m1", ["PARIS Cashier", "PARIS Branch Manager"]),
                 ("acm", ["Accounts Manager", "Accounts User"]), ("own", ["System Manager"])):
    st, tx = new_user(k, roles)
    if st >= 400:
        raise RuntimeError(f"user {k}: {short(tx)}")
ensure_profile(P4, W, ["pc", "m1"])     # D-032 (2) fixture migration (paris-audit): the legacy-role user lc cannot be listed
ensure_profile(P4M, W, ["m1"])
ensure_profile(P5, W2, ["c5"])
# D-033 (R8-9) fixture migration (paris-audit, as D-032 (2) before it): the owner's exemption belongs to ONE designated account, so
# the TEST owner "own" (a System Manager listed on a sales screen below) is designated while this file runs and cleared at its end.
_r = S.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"owner_account": U["own"], "limit_change_reason": f"TEST review 3 fixture: the TEST owner is the designated owner account {TAG}"}, timeout=120)
if _r.status_code >= 400:
    raise RuntimeError(f"designate the TEST owner: {short(_r.text)}")
ensure_profile(P4O, W, ["own"])
SS = {k: login(k) for k in ("pc", "lc", "c5", "m1", "acm", "own")}
PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
_used = set()


def take(warehouse=W, min_qty=3):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(warehouse), "actual_qty": [">=", min_qty]})
    for b in sorted(bins, key=lambda b: (b["item_code"][::-1], b["item_code"])):
        if b["item_code"] not in _used and PRICE.get(b["item_code"], 0) > 0:
            _used.add(b["item_code"])
            return b["item_code"], float(PRICE[b["item_code"]])
    raise RuntimeError(f"no unused item in {warehouse}")


def open_shift(profile, k):
    r = post_opening(SS[k], URL, json={
        "doctype": "POS Opening Entry", "period_start_date": now(), "posting_date": today, "company": COMPANY, "pos_profile": profile,
        "user": U[k], "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500},
                                                          {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                                          {"mode_of_payment": "Gift Card", "opening_amount": 0}]}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"open shift {profile} as {k}: {short(r.text)}")
    return r.json()["data"]["name"]


def sell(k, profile, lines, customer=None):
    total = sum(PRICE[s] * q for s, q in lines)
    p = {"client_uuid": str(uuid.uuid4()), "pos_profile": profile, "items": [{"item_code": s, "qty": q, "discount_percentage": 0} for s, q in lines],
         "payments": [{"mode_of_payment": "Cash", "amount": total}]}
    if customer:
        p["customer"] = customer
    ok, r = api("submit_invoice", SS[k], payload=p)
    if not ok:
        raise RuntimeError(f"sale as {k}: {r}")
    return r["invoice"]


SHIFT = {P4: open_shift(P4, "pc"), P4M: open_shift(P4M, "m1"), P5: open_shift(P5, "c5")}
CANARY_NAME = f"TEST R3 CANARY {TAG}"
CANARY = insert({"doctype": "Customer", "customer_name": CANARY_NAME, "customer_type": "Individual",
                 "customer_group": get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"],
                 "territory": get_list("Territory", ["name"], {"is_group": 0})[0]["name"]})["name"]
SKU5, _ = take(W2)
INV5 = sell("c5", P5, [(SKU5, 1)], customer=CANARY)
SKU4, P_SKU4 = take(W)
INV4 = sell("pc", P4, [(SKU4, 1)])
SKU5B, _ = take(W2)
INV5B = sell("c5", P5, [(SKU5B, 1)])          # used only by E03 (reason checks)
info(f"shifts {SHIFT}; canary {CANARY} BR5 invoice {INV5}; BR4 invoice {INV4}")
GI = "/api/method/erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices"


# =============================================================== B. blind count through other API versions (D-026 #2)
@test
def B01_closing_helpers_through_v1_and_v2_routes():
    t = {}
    form = {"start": f"{today} 00:00:00", "end": now(3600), "pos_profile": P4, "user": U["pc"]}
    for label, path in (("api_method", GI), ("api_v1_method", GI.replace("/api/method/", "/api/v1/method/")),
                        ("api_v2_method", GI.replace("/api/method/", "/api/v2/method/"))):
        st, tx = call_as(SS["pc"], path, **form)
        t[label] = "PAYMENTS_RETURNED" if st < 400 and '"payments"' in tx else "refused"
        info(f"B01 {label}: {st} {short(tx)[:160]}")
    form5 = dict(form, pos_profile=P5, user=U["c5"])
    st, tx = call_as(SS["pc"], GI.replace("/api/method/", "/api/v2/method/"), **form5)
    t["other_branch_v2"] = leak(st, tx, INV5, CANARY)
    R.check("B01_closing_helpers_through_v1_and_v2_routes", t,
            {"api_method": "refused", "api_v1_method": "refused", "api_v2_method": "refused", "other_branch_v2": "none"})


@test
def B02_aggregate_of_own_shift_through_v1_resource():
    ok, summ = api("shift_summary", S, pos_profile=P4)
    exp = next((m["expected_amount"] for m in summ["modes"] if m["mode_of_payment"] == "Cash"), None) if ok else None
    q = {"fields": json.dumps(["sum(paid_amount) as paid", "sum(change_amount) as chg"]),
         "filters": json.dumps([["pos_profile", "=", P4], ["posting_date", "=", today], ["owner", "=", U["pc"]], ["docstatus", "=", 1]])}
    t = {}
    for label, path in (("api_resource", "/api/resource/Sales Invoice"), ("api_v1_resource", "/api/v1/resource/Sales Invoice"),
                        ("api_v2_document", "/api/v2/document/Sales Invoice")):
        st, tx = call_as(SS["pc"], path, "GET", **q)
        got = None
        if st < 400:
            try:
                d = json.loads(tx)["data"][0]
                got = round(500 + float(d.get("paid") or 0) - float(d.get("chg") or 0), 2)
            except (ValueError, KeyError, IndexError, TypeError):
                got = None
        t[label] = "EXPECTED_CASH_COMPUTED" if (got is not None and exp is not None and abs(got - exp) < 0.01) else ("aggregate_returned" if st < 400 else "refused")
        info(f"B02 {label}: {st} {short(tx)[:160]} (server expected {exp}, computed {got})")
    R.check("B02_aggregate_of_own_shift_through_v1_resource", t, {"api_resource": "refused", "api_v1_resource": "refused", "api_v2_document": "refused"})


@test
def B03_reports_through_v2_for_legacy_role_cashier():
    f = json.dumps({"company": COMPANY, "from_date": today, "to_date": today, "warehouse": wh(W2)})
    t = {}
    for label, path in (("v1", "/api/method/frappe.desk.query_report.run"), ("v2", "/api/v2/method/frappe.desk.query_report.run")):
        st, tx = call_as(SS["lc"], path, report_name="Stock Ledger", filters=f)
        t[label] = leak(st, tx, wh(W2), INV5) if st < 400 else "refused"
        info(f"B03 Stock Ledger {label}: {st} {short(tx)[:160]}")
    R.check("B03_reports_through_v2_for_legacy_role_cashier", t, {"v1": "refused", "v2": "refused"})


# =============================================================== S. stock and masters
@test
def S01_other_stock_routes_and_masters():
    t = {}
    for k in ("pc", "lc"):
        s = SS[k]
        st, _ = call_as(s, "/api/resource/Pick List", "POST", data=json.dumps({"doctype": "Pick List", "company": COMPANY, "purpose": "Delivery",
                                                                               "locations": [{"item_code": SKU4, "qty": 1, "warehouse": wh(W)}]}))
        t[f"{k}_pick_list"] = word(st)
        r = s.post(f"{URL}/api/resource/Stock Reservation Entry", json={"doctype": "Stock Reservation Entry", "item_code": SKU4, "warehouse": wh(W),
                                                                        "voucher_type": "Sales Invoice", "voucher_no": INV4, "reserved_qty": 1}, timeout=60)
        t[f"{k}_stock_reservation"] = word(r.status_code)
        price = get_list("Item Price", ["name", "price_list_rate"], {"item_code": SKU4, "price_list": "TEST RETAIL"})[0]
        r = s.put(f"{URL}/api/resource/Item Price/{price['name']}", json={"price_list_rate": 1}, timeout=60)
        t[f"{k}_item_price_edit"] = word(r.status_code)
        r = s.put(f"{URL}/api/resource/Item/{SKU4}", json={"disabled": 1}, timeout=60)
        t[f"{k}_item_edit"] = word(r.status_code)
        r = s.post(f"{URL}/api/resource/Pricing Rule", json={"doctype": "Pricing Rule", "title": f"R3 {k} {TAG}", "apply_on": "Item Code",
                                                             "items": [{"item_code": SKU4}], "selling": 1, "rate_or_discount": "Rate", "rate": 1,
                                                             "company": COMPANY}, timeout=60)
        t[f"{k}_pricing_rule"] = word(r.status_code)
        r = s.post(f"{URL}/api/resource/Data Import", json={"doctype": "Data Import", "reference_doctype": "Stock Entry", "import_type": "Insert New Records"},
                   timeout=60)
        t[f"{k}_data_import"] = word(r.status_code)
        st, tx = call_as(s, "/api/v2/document/Stock Entry", "POST", data=json.dumps({"doctype": "Stock Entry", "stock_entry_type": "Material Issue",
                                                                                     "company": COMPANY, "items": [{"item_code": SKU4, "qty": 1, "s_warehouse": wh(W)}]}))
        t[f"{k}_stock_entry_v2"] = word(st)
    after = get_list("Item Price", ["price_list_rate"], {"item_code": SKU4, "price_list": "TEST RETAIL"})[0]["price_list_rate"]
    t["item_price_unchanged"] = after == P_SKU4
    info(f"S01 {t}")
    R.check("S01_other_stock_routes_and_masters", t, {k: (True if k == "item_price_unchanged" else "denied") for k in t})


# =============================================================== R. deny by default, roles (D-026 #5)
@test
def R01_unusual_users_read_nothing():
    t = {}
    st, tx = new_user("web", [], user_type="Website User")
    info(f"R01 website user: {st}")
    if st < 400:
        s = login("web")
        for dt in ("Sales Invoice", "Customer", "Stock Ledger Entry", "POS Profile"):
            st2, tx2 = call_as(s, f"/api/resource/{dt}", "GET", fields='["name"]', limit_page_length=500)
            t[f"website_{dt}"] = leak(st2, tx2, INV5, CANARY, P5, wh(W2))
    g = requests.Session()
    st, tx = call_as(g, f"/api/resource/Sales Invoice/{INV5}", "GET")
    t["guest_invoice"] = leak(st, tx, CANARY)
    R.check("R01_unusual_users_read_nothing", t, {k: "none" for k in t})


@test
def R02_cashier_with_indirect_accounting_roles():
    """D-026 #5: a cashier never holds accountant permissions, including indirect routes. Auditor reads the whole ledger;
    PARIS Owner approves returns chain-wide and reads the owner's report."""
    t = {}
    st, tx = new_user("aud", ["PARIS Cashier", "Auditor"])
    t["cashier_plus_auditor_created"] = word(st)
    if st < 400:
        s = login("aud")
        st2, tx2 = call_as(s, "/api/resource/GL Entry", "GET", fields='["voucher_no","debit","credit"]', filters=json.dumps([["voucher_no", "=", INV5]]))
        t["auditor_cashier_reads_other_branch_ledger"] = leak(st2, tx2, INV5)
    st, tx = new_user("pco", ["PARIS Cashier", "PARIS Owner"])
    t["cashier_plus_owner_created"] = word(st)
    rp = f"R3 RP {TAG}"
    # D-046 WP3 fixture routing: the profile is made by the designated TEST owner (Administrator is no longer the owner while the owner is designated); the assignment attack below
    # keeps Administrator as the actor (old: Administrator made the profile too; that creation is now refused before the attack could happen)
    r = SS["own"].post(f"{URL}/api/resource/Role Profile", json={"doctype": "Role Profile", "role_profile": rp, "roles": [{"role": "Auditor"}, {"role": "Accounts User"}]},
                       timeout=60)
    st3 = r.status_code
    if st3 < 400:
        r2 = S.put(f"{URL}/api/resource/User/{U['pc']}", json={"role_profile_name": rp}, timeout=60)
        roles = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": U["pc"], "parenttype": "User"}, parent="User"))
        t["role_profile_gives_cashier_accounts_user"] = "ALLOWED" if "Accounts User" in roles else "denied"
        info(f"R02 role profile on cashier: {r2.status_code} {short(r2.text)[:160]} roles={roles}")
    R.check("R02_cashier_with_indirect_accounting_roles", t,
            {"cashier_plus_auditor_created": "denied", "cashier_plus_owner_created": "denied", "role_profile_gives_cashier_accounts_user": "denied"}
            if "auditor_cashier_reads_other_branch_ledger" not in t else
            {"cashier_plus_auditor_created": "denied", "auditor_cashier_reads_other_branch_ledger": "none", "cashier_plus_owner_created": "denied",
             "role_profile_gives_cashier_accounts_user": "denied"})


# =============================================================== T. two-person rule (D-027 A)
@test
def T01_approval_forgery_and_owner_both_sides():
    t = {}
    ok, a = api("request_return_approval", SS["pc"], pos_profile=P4, original_invoice=INV5, reason="customer brought the piece back to BR4 today")
    if not ok:
        return R.check("T01_approval_forgery_and_owner_both_sides", f"request refused: {a}", "pending")
    ap = a["approval"]
    for k in ("pc", "m1", "acm", "own"):
        st, _ = call_as(SS[k], "/api/method/frappe.client.set_value", doctype="PARIS Return Approval", name=ap, fieldname="status", value="Approved")
        t[f"{k}_set_status"] = word(st)
    st, _ = call_as(SS["own"], "/api/v2/document/PARIS Return Approval/" + ap + "/", "PATCH", data=json.dumps({"decided_by": U["m1"], "status": "Approved"}))
    t["owner_patch_v2"] = word(st)
    t["status_now"] = get_doc("PARIS Return Approval", ap)["status"]
    ok, d = api("decide_return_approval", SS["own"], approval=ap, approve=1)
    t["owner_decides"] = (d or {}).get("status") if ok else d
    try:
        open_shift(P4O, "own")
        ok, z = api("submit_return", SS["own"], payload={"client_uuid": str(uuid.uuid4()), "pos_profile": P4O, "original_invoice": INV5,
                                                          "lines": [{"row": get_doc("Sales Invoice", INV5)["items"][0]["name"], "qty": 1}], "approval": ap})
        t["owner_executes_own_approval"] = "ALLOWED" if ok else z
    except RuntimeError as e:
        t["owner_executes_own_approval"] = "no shift: " + short(e)[:80]
    info(f"T01 {t}")
    R.check("T01_approval_forgery_and_owner_both_sides", t,
            {"pc_set_status": "denied", "m1_set_status": "denied", "acm_set_status": "denied", "own_set_status": "denied", "owner_patch_v2": "denied",
             "status_now": "Pending", "owner_decides": "approved", "owner_executes_own_approval": "PERMISSION"})


# =============================================================== E. owner's exceptions report (D-027 B)
@test
def E01_control_changes_are_exceptions():
    """Out-of-policy actions that are not in the report's event list must still be refused or logged."""
    t = {}
    before = len(audit_rows())
    r = SS["acm"].put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"enable_cash_difference_posting": 0}, timeout=60)
    off = get_doc("PARIS Settings", "PARIS Settings").get("enable_cash_difference_posting")
    t["accountant_turns_off_cash_difference"] = word(r.status_code) if off == 0 else "denied"
    t["turn_off_logged"] = len(audit_rows(reference_doctype="PARIS Settings")) > 0 and len(audit_rows()) > before
    S.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"enable_cash_difference_posting": 1}, timeout=60)
    # a manager cancels a gift card issue of his own branch
    ok, g = api("gift_card_issue", SS["pc"], pos_profile=P4, amount=100, mode_of_payment="Cash")
    if ok:
        entry = get_list("PARIS Gift Card Entry", ["name"], {"gift_card": g["card_code"], "entry_type": "Issue"})[0]["name"]
        n0 = len(audit_rows(reference_name=entry))
        bal0 = get_doc("PARIS Gift Card", g["card_code"])["balance"]
        okn, cn = api("gift_card_cancel_entry", SS["m1"], entry=entry)          # no reason: refused, nothing changes (D-027 B lead decision)
        t["cancel_without_reason_refused_unchanged"] = (not okn) and get_doc("PARIS Gift Card", g["card_code"])["balance"] == bal0 \
            and len(audit_rows(reference_name=entry)) == n0
        info(f"E01 gift card cancel without a reason: {cn}")
        ok2, c = api("gift_card_cancel_entry", SS["m1"], entry=entry, reason="sold to the wrong customer, card never handed over")
        t["manager_cancels_gift_card_issue"] = "ALLOWED" if ok2 else c
        t["gift_card_cancel_logged"] = len(audit_rows(reference_name=entry)) > n0
    # an accountant cancels a posted cash move by REST
    ok, mv = api("cash_move", SS["pc"], pos_profile=P4, direction="out", amount=50, reason="TEST Petty Expenses")
    if ok and mv.get("status") == "created":
        n0 = len(audit_rows(reference_name=mv["cash_move"]))
        st, tx = call_as(SS["acm"], "/api/method/frappe.client.cancel", doctype="PARIS Cash Move", name=mv["cash_move"])
        t["accountant_cancels_posted_cash_move"] = word(st)
        t["cash_move_cancel_logged"] = len(audit_rows(reference_name=mv["cash_move"])) > n0 if st < 400 else True
    # a manager gives a customer credit
    n0 = len(audit_rows(reference_name=CANARY))
    cust = get_doc("Customer", CANARY)
    r = SS["m1"].put(f"{URL}/api/resource/Customer/{CANARY}", json={"credit_limits": [{"company": COMPANY, "credit_limit": 50000}]}, timeout=60)
    t["manager_sets_credit_limit"] = word(r.status_code)
    t["credit_limit_logged"] = len(audit_rows(reference_name=CANARY)) > n0 if r.status_code < 400 else True
    info(f"E01 {t} (customer had {cust.get('credit_limits')})")
    R.check("E01_control_changes_are_exceptions", {k: v for k, v in t.items() if k.endswith("logged") or k.endswith("unchanged")},
            {k: True for k in t if k.endswith("logged") or k.endswith("unchanged")})


@test
def E02_digest_and_log_tamper():
    t = {}
    st, tx = call_as(SS["own"], "/api/method/paris_erp.exceptions_report.run_daily_digest", day=today)
    info(f"E02 owner builds today's digest: {st} {short(tx)[:160]}")
    dig = get_list("PARIS Exceptions Digest", ["name", "row_count"], {})
    if not dig:
        return R.check("E02_digest_and_log_tamper", "no digest to attack", "digest")
    n = dig[0]["name"]
    for k in ("acm", "own", "m1"):
        st, _ = call_as(SS[k], "/api/method/frappe.client.set_value", doctype="PARIS Exceptions Digest", name=n, fieldname="row_count", value=0)
        t[f"{k}_set_value"] = word(st)
        st, _ = call_as(SS[k], "/api/method/frappe.client.delete", doctype="PARIS Exceptions Digest", name=n)
        t[f"{k}_delete"] = word(st)
    st, _ = call_as(SS["acm"], "/api/method/paris_erp.exceptions_report.run_daily_digest", day=today)
    t["acm_rebuilds"] = word(st)
    st, _ = call_as(SS["acm"], "/api/method/paris_erp.exceptions_report.daily_exceptions", day=today)
    t["acm_reads_report"] = word(st)
    lg = get_list("PARIS Audit Log", ["name"], {})[0]["name"]
    st, _ = call_as(SS["acm"], f"/api/v2/document/PARIS Audit Log/{lg}/", "PATCH", data=json.dumps({"reason": "rewritten by reviewer"}))
    t["acm_patch_log_v2"] = word(st)
    st, _ = call_as(SS["own"], f"/api/v2/document/PARIS Audit Log/{lg}/", "DELETE")
    t["own_delete_log_v2"] = word(st)
    t["digest_intact"] = bool(get_list("PARIS Exceptions Digest", ["name"], {"name": n}))
    info(f"E02 {t}")
    R.check("E02_digest_and_log_tamper", t, {k: (True if k == "digest_intact" else "denied") for k in t})


REASONS = {
    "lorem": "lorem ipsum dolor",
    "two_letter_pairs": "aa bb cc dd ee",
    "homoglyph_test": "тest test test",
    "arabic_no_clear_reason": "بدون سبب واضح",
    "zero_width_a": "a​a​a​a​a​a​a​a​a​a",
    "nbsp_padding": "     ok ok   ",
    "keyboard_mash": "sdfg hjkl qwer",
    "numbered_repeat_1": "customer changed mind 1",
    "numbered_repeat_2": "customer changed mind 2",
}


@test
def E03_reason_quality_bypasses():
    """The server must refuse filler reasons (D-027 B). Accepted ones here are filler or near-duplicates."""
    t = {}
    for k, txt in REASONS.items():
        ok, a = api("request_return_approval", SS["pc"], pos_profile=P4, original_invoice=INV5B, reason=txt)
        t[k] = "accepted" if ok else "refused"      # (review 5: the refusal code was compared with the word "refused"; test fix)
        info(f"E03 {k}: {'accepted' if ok else a}")
    info(f"E03 {t}")
    R.check("E03_reason_quality_bypasses", t, {k: ("accepted" if k.startswith("numbered_repeat") else "refused") for k in t})


@test
def E04_report_day_is_cairo_day():
    tz = call("frappe.client.get_single_value", doctype="System Settings", field="time_zone")
    st, tx = call_as(SS["own"], "/api/method/paris_erp.exceptions_report.daily_exceptions", day=today)
    rows = json.loads(tx).get("message", {}).get("rows", []) if st < 400 else []
    last = get_list("PARIS Audit Log", ["name", "logged_at"], {})
    newest = max((x["logged_at"] for x in last), default=None)
    info(f"E04 system time zone {tz}; newest log {newest}; runner Cairo date {today}; rows today {len(rows)}")
    R.check("E04_report_day_is_cairo_day", {"time_zone": tz, "newest_log_in_today_report": bool(newest) and str(newest)[:10] == today and len(rows) > 0},
            {"time_zone": "Africa/Cairo", "newest_log_in_today_report": True})


for fn in TESTS:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        print(traceback.format_exc()[-1500:], flush=True)
        R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
_c = SS["own"].put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"owner_account": None, "limit_change_reason": f"TEST review 3 fixture: the designation is cleared again {TAG}"}, timeout=120)
info(f"review3 fixture: owner designation cleared -> {_c.status_code}")
R.finish("paris_review3.json")
