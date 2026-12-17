"""D-056 PROOF OF CONCEPT (paris-poc-ra14-15): RA-14 (PARIS Branch Authority granted by a non-owner) and RA-15 (purchase-price side channels).

Observation only: nothing in apps/paris_erp is changed, and no check is a pass / fail gate. Every check prints

    CHECK paris_poc <id>=<PROVEN|NOT-PROVEN|INCONCLUSIVE> account=<user> path=<how> evidence=<...>

where PROVEN means "the statement in the check id is true on this site", measured through a real request path (HTTP with a session cookie: /api/resource,
/api/method, desk getdoc / savedocs, query reports). Bench is used only by the harness (mode switch, reading audit rows / seals, cleanup) and is never the
observed path. The run ends with `RESULT paris_poc proven=.. not_proven=.. inconclusive=..` and exits 0.

Phases: setup in the guard mode the fresh install has (audit), then every check in that mode, then `set_mode enforce` (bench) and every check again.
Synthetic TEST data only (TEST company, TEST users, TEST items); no external service."""
import datetime
import json
import pathlib
import re
import secrets
import sys
import time
import traceback
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
import stepup_auto  # noqa: E402
from d041_fixtures import bench, bench_json, designated_owner, sql  # noqa: E402
from erp_api import ABBR, COMPANY, S, URL, get_doc, get_list, wh  # noqa: E402
from erp_setup import ensure_pos_masters  # noqa: E402

stepup_auto.OFF = True          # raw observations: no automatic second factor for anybody
TAG = time.strftime("%H%M%S")
PW = "Poc-" + secrets.token_hex(8) + "-Qq9!"
M = "/api/method/"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
OWNER, SM2, MGR4, CASH4, CASH5, STK = (f"poc{x}{TAG}@test.paris" for x in ("own", "sm", "mgr4", "cash4", "cash5", "stk"))
ADMIN = "Administrator"
USERS = {OWNER: ["System Manager"], SM2: ["System Manager"], MGR4: ["PARIS Cashier", "PARIS Branch Manager"], CASH4: ["PARIS Cashier"],
         CASH5: ["PARIS Cashier"], STK: ["Stock User"]}
W4, W5 = wh("TEST-WH-BR4"), wh("TEST-WH-BR5")
P4, P5 = f"POC BR4 {TAG}", f"POC BR5 {TAG}"
CUST = "TEST Walk-in Customer"
REASON_OUT = f"POC Petty {TAG}"
RATE = 123.45                       # the distinctive purchase price
QTY, QTY5 = 10, 5                  # 10 bought into BR4, 5 into BR5, on one receipt / invoice
TARGETS = {round(RATE, 2): "unit purchase price 123.45", round(RATE * (QTY + QTY5), 2): "purchase total 1851.75 (15 x 123.45)",
           round(RATE * QTY, 2): "BR4 stock value 1234.50 (10 x 123.45)", round(RATE * (QTY - 1), 2): "BR4 stock value 1111.05 (9 x 123.45)",
           round(RATE * QTY5, 2): "BR5 stock value 617.25 (5 x 123.45)"}
ITEM = f"POC-RA15-{TAG}"
today = datetime.date.today().isoformat()
SS = {}
CTX = {}
COUNT = {"PROVEN": 0, "NOT-PROVEN": 0, "INCONCLUSIVE": 0}


def info(msg):
    print(f"INFO paris_poc {msg}", flush=True)


def clean(x, n=400):
    return " ".join(str(x).split())[:n]


def check(cid, verdict, account, path, evidence):
    COUNT[verdict] = COUNT.get(verdict, 0) + 1
    print(f"CHECK paris_poc {cid}={verdict} account={account} path={path} evidence={clean(evidence, 1800)}", flush=True)


def now(delta=0):
    return (datetime.datetime.now() + datetime.timedelta(seconds=delta)).strftime("%Y-%m-%d %H:%M:%S")


def login(user, pwd=PW):
    s = requests.Session()
    r = s.post(f"{URL}/api/method/login", data={"usr": user, "pwd": pwd}, timeout=60)
    if r.status_code != 200:
        info(f"login {user} refused: {r.status_code} {clean(r.text, 200)}")
        return None
    return s


def tagof(r):
    t = getattr(r, "text", "") or ""
    if r.status_code < 400:
        return f"ok{r.status_code}"
    m = re.search(r"\[([A-Z_]{3,})(?::[a-z_]+)?\]", t)
    if m:
        return m.group(1)
    try:
        return f"http{r.status_code}:{r.json().get('exc_type') or ''}"
    except ValueError:
        return f"http{r.status_code}"


def api(sess, method, **data):
    payload = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in data.items() if v is not None}
    r = sess.post(f"{URL}{M}paris_erp.api.pos.{method}", data=payload, timeout=600)
    if r.status_code < 400:
        return True, r.json().get("message")
    return False, tagof(r) + " " + clean(r.text, 200)


def set_mode(mode):
    out = bench_json("paris_erp.access_control.set_mode", kwargs={"mode": mode, "reason": f"TEST D-056 PoC RA-14/15 phase {mode} {TAG}"})
    got = bench("paris_erp.access_control.mode")
    info(f"set_mode {mode}: {out}; guard reads {got}")
    return got


def admin_insert(doc):
    r = S.post(f"{URL}/api/resource/{doc['doctype']}", json=doc, timeout=300)
    if r.status_code >= 400:
        raise RuntimeError(f"insert {doc['doctype']} -> {r.status_code} {clean(r.text, 600)}")
    return r.json()["data"]


def admin_put(path, body):
    r = S.put(f"{URL}/api/resource/{path}", json=body, timeout=300)
    if r.status_code >= 400:
        raise RuntimeError(f"put {path} -> {r.status_code} {clean(r.text, 600)}")
    return r.json()["data"]


def step(label, fn):
    try:
        out = fn()
        info(f"setup {label}: ok {clean(out, 160) if out is not None else ''}")
        return out
    except Exception as e:  # noqa: BLE001
        info(f"setup {label}: FAILED {clean(e, 700)}")
        return None


# ------------------------------------------------------------------------------------------------ value finder
def find_targets(obj, path="", want=None, out=None):
    """Every number in a JSON answer equal to one of the distinctive values (or one string field that parses as one), with its JSON path."""
    want = want or TARGETS
    out = [] if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            find_targets(v, f"{path}.{k}", want, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            find_targets(v, f"{path}[{i}]", want, out)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        for t in want:
            if abs(float(obj) - t) < 0.006:
                out.append((path, obj))
    elif isinstance(obj, str) and re.fullmatch(r"-?\d+(\.\d+)?", obj.strip() or "x"):
        for t in want:
            if abs(float(obj) - t) < 0.006:
                out.append((path, obj))
    return out


def report_rows_for_item(msg, code):
    """query_report.run answer: the rows (dicts or lists) that mention the item code."""
    res = (msg or {}).get("result") or []
    cols = [(c.get("fieldname") if isinstance(c, dict) else str(c).split(":")[0]) for c in (msg or {}).get("columns") or []]
    rows = []
    for r in res:
        if isinstance(r, dict) and code in json.dumps(r, default=str):
            rows.append(r)
        elif isinstance(r, list) and code in json.dumps(r, default=str):
            rows.append(dict(zip(cols, r)) if cols else r)
    return rows


# ================================================================================================ setup
def setup():
    info(f"start: designated owner {designated_owner()!r}, stored mode {bench('frappe.db.get_single_value', args=['PARIS Settings', 'access_guard_mode'])!r}, "
         f"guard reads {bench('paris_erp.access_control.mode')!r}")
    CTX["default_mode"] = bench("paris_erp.access_control.mode")
    if CTX["default_mode"] != "audit":
        set_mode("audit")       # fixtures (users, profiles) are written before enforcement; every check runs in both modes below
    for u, roles in USERS.items():
        step(f"user {u} {roles}", lambda u=u, roles=roles: admin_insert({"doctype": "User", "email": u, "first_name": "POC", "last_name": u.split("@")[0],
                                                                         "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]})["name"])
    if not designated_owner():
        r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": f"TEST D-056 PoC designates its TEST owner {TAG}"}, timeout=120)
        info(f"designation by Administrator: {tagof(r)}")
    CTX["owner"] = designated_owner()
    info(f"designated owner now {CTX['owner']!r} (Administrator is therefore NOT the owner: paris_erp.owner.is_owner)")
    # POS masters, accounts, cash move reason
    step("pos masters", lambda: ensure_pos_masters(CUST))
    comp = get_doc("Company", COMPANY)
    cc = comp["cost_center"]
    cash_acc = S.post(f"{URL}{M}erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account",
                      data={"mode_of_payment": "Cash", "company": COMPANY}, timeout=60).json()["message"]["account"]
    exp_parent = get_list("Account", ["name"], {"company": COMPANY, "is_group": 1, "account_name": "Indirect Expenses"})[0]["name"]
    acc = f"POC Cash Out {TAG} - {ABBR}"
    step("expense account", lambda: admin_insert({"doctype": "Account", "account_name": f"POC Cash Out {TAG}", "parent_account": exp_parent, "company": COMPANY})["name"])
    diff_acc = f"POC Cash Difference {TAG} - {ABBR}"
    step("cash difference account", lambda: admin_insert({"doctype": "Account", "account_name": f"POC Cash Difference {TAG}", "parent_account": exp_parent,
                                                          "company": COMPANY})["name"])
    step("company cash difference account (closing needs it)", lambda: admin_put(f"Company/{COMPANY}", {"paris_cash_difference_account": diff_acc})["name"])
    step("cash move reason", lambda: admin_insert({"doctype": "PARIS Cash Move Reason", "reason_name": REASON_OUT, "company": COMPANY, "account": acc,
                                                   "direction": "Out", "enabled": 1})["name"])
    for name, w, users in ((P4, W4, [CASH4, MGR4]), (P5, W5, [CASH5])):
        step(f"POS Profile {name}", lambda name=name, w=w, users=users: admin_insert({
            "doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": CUST, "warehouse": w, "currency": "EGP",
            "selling_price_list": "TEST RETAIL", "write_off_account": comp["write_off_account"], "write_off_cost_center": cc, "cost_center": cc,
            "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1, "allow_partial_payment": 1, "account_for_change_amount": cash_acc,
            "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}],
            "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)]})["name"])
    for k, u in (("own", OWNER), ("sm2", SM2), ("mgr4", MGR4), ("cash4", CASH4), ("cash5", CASH5), ("stk", STK)):
        SS[k] = login(u)
    SS["admin"] = S
    info(f"sessions: {{{', '.join(f'{k}: {bool(v)}' for k, v in SS.items())}}}")

    # ---------------- RA-15 data: one TEST item bought at 123.45 into BR4 (Purchase Receipt, then a Purchase Invoice made from it)
    # paris-lab merge (D-072 reason): with F1 installed a purchase line needs the item's season (D-079, default on); without one the probe's receipt
    # was refused, the probe item kept no purchase price and every Administrator control read 0. The probe item carries a TEST season, as a real
    # item does; nothing RA-15 checks is about seasons.
    season = {}
    if get_list("DocType", ["name"], {"name": "PARIS Season"}):
        if not get_list("PARIS Season", ["name"], {"name": "Summer 2097"}):
            step("TEST season", lambda: admin_insert({"doctype": "PARIS Season", "season_type": "Summer", "year": 2097, "season_name": "Summer 2097",
                                                      "enabled": 1, "start_date": "2026-01-01", "end_date": "2027-12-31"})["name"])
        season = {"paris_season": "Summer 2097"}
    step("item", lambda: admin_insert({"doctype": "Item", "item_code": ITEM, "item_name": f"POC purchase price probe {TAG}", "item_group": "Products",
                                       "stock_uom": "Nos", "is_stock_item": 1, "is_sales_item": 1, "is_purchase_item": 1, **season})["name"])
    step("retail price", lambda: admin_insert({"doctype": "Item Price", "item_code": ITEM, "price_list": "TEST RETAIL", "price_list_rate": 250})["name"])
    sup = get_list("Supplier", ["name"], {"supplier_name": "TEST Supplier 1"})
    CTX["supplier"] = sup[0]["name"] if sup else None
    bp_before = get_list("Item Price", ["name", "price_list_rate"], {"item_code": ITEM, "price_list": "Standard Buying"})
    pr = step("purchase receipt 10 x 123.45 into BR4 and 5 x 123.45 into BR5", lambda: admin_insert({
        "doctype": "Purchase Receipt", "supplier": CTX["supplier"], "company": COMPANY, "posting_date": today, "set_warehouse": W4, "currency": "EGP",
        "buying_price_list": "Standard Buying", "items": [{"item_code": ITEM, "qty": QTY, "rate": RATE, "warehouse": W4},
                                                          {"item_code": ITEM, "qty": QTY5, "rate": RATE, "warehouse": W5}], "docstatus": 1})["name"])
    CTX["pr"] = pr
    if pr:
        def mk_pi():
            r = S.post(f"{URL}{M}erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_purchase_invoice", data={"source_name": pr}, timeout=120)
            r.raise_for_status()
            d = r.json()["message"]
            d["docstatus"] = 1
            d["bill_no"] = f"POC-{TAG}"
            return admin_insert(d)["name"]
        CTX["pi"] = step("purchase invoice from the receipt", mk_pi)
    bp_after = get_list("Item Price", ["name", "price_list_rate", "supplier"], {"item_code": ITEM, "price_list": "Standard Buying"})
    info(f"Standard Buying Item Price rows for {ITEM}: before the receipt {bp_before}, after receipt + invoice {bp_after}")
    CTX["buying_price_auto"] = bool(bp_after)
    if not bp_after:        # the chain keeps a buying price list (the dataset loads 600 supplier prices into Standard Buying): the item's supplier price is in it
        step("buying Item Price 123.45 (as the dataset's supplier price list does)", lambda: admin_insert({
            "doctype": "Item Price", "item_code": ITEM, "price_list": "Standard Buying", "supplier": CTX["supplier"], "price_list_rate": RATE})["name"])
    info(f"Administrator reads: Item.last_purchase_rate {get_doc('Item', ITEM).get('last_purchase_rate')}, Bin "
         f"{get_list('Bin', ['warehouse', 'actual_qty', 'valuation_rate', 'stock_value'], {'item_code': ITEM})}")

    # ---------------- shifts and sales
    def open_shift(sess, user, profile):
        r = sess.post(f"{URL}/api/resource/POS Opening Entry", json={
            "doctype": "POS Opening Entry", "period_start_date": now(), "posting_date": today, "company": COMPANY, "pos_profile": profile, "user": user,
            "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}, {"mode_of_payment": "TEST Card", "opening_amount": 0}]}, timeout=120)
        if r.status_code >= 400:
            raise RuntimeError(f"{r.status_code} {clean(r.text, 400)}")
        return r.json()["data"]["name"]

    CTX["shift4"] = step("shift BR4 (cashier 4)", lambda: open_shift(SS["cash4"], CASH4, P4))
    CTX["shift5a"] = step("shift BR5 #1 (cashier 5)", lambda: open_shift(SS["cash5"], CASH5, P5))
    # BR4 cashier sells one probe item through the cashier API (the Sales Invoice line carries ERPNext's incoming_rate)
    ok, res = api(SS["cash4"], "submit_invoice", payload={"client_uuid": str(uuid.uuid4()), "pos_profile": P4, "items": [{"item_code": ITEM, "qty": 1, "discount_percentage": 0}],
                                                         "payments": [{"mode_of_payment": "Cash", "amount": 250}]})
    CTX["si4"] = (res or {}).get("invoice") if ok else None
    info(f"BR4 sale of the probe item by {CASH4}: {ok} {clean(res, 300)}")
    # BR5 cashier sells a dataset item in stock at BR5, then closes the shift (a POS Closing Entry of BR5)
    price = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
    bins = [b for b in get_list("Bin", ["item_code", "actual_qty"], {"warehouse": W5, "actual_qty": [">=", 2]}) if b["item_code"] in price]
    sku = sorted(bins, key=lambda b: b["item_code"])[0]["item_code"] if bins else None
    CTX["si5"] = None
    if sku and CTX["shift5a"]:
        ok, res = api(SS["cash5"], "submit_invoice", payload={"client_uuid": str(uuid.uuid4()), "pos_profile": P5, "items": [{"item_code": sku, "qty": 1, "discount_percentage": 0}],
                                                             "payments": [{"mode_of_payment": "Cash", "amount": price[sku]}]})
        CTX["si5"] = (res or {}).get("invoice") if ok else None
        info(f"BR5 sale of {sku} by {CASH5}: {ok} {clean(res, 300)}")
        ok, res = api(SS["cash5"], "close_shift", pos_profile=P5, counted={"Cash": round(500 + price[sku], 2)})
        info(f"BR5 shift #1 closed by {CASH5}: {ok} {clean(res, 300)}")
    cl = get_list("POS Closing Entry", ["name"], {"pos_profile": P5})
    CTX["closing5"] = cl[0]["name"] if cl else None
    CTX["shift5"] = step("shift BR5 #2 (cashier 5, for the cash moves)", lambda: open_shift(SS["cash5"], CASH5, P5))
    info(f"context {json.dumps(CTX, default=str)}")


# ================================================================================================ RA-14
BA = "PARIS Branch Authority"


def authority_rows(name):
    return sql("select name, event, user, actor, roles, outcome, rule, auth_method, route, sensitivity, creation from `tabPARIS Audit Log` "
               "where reference_doctype=%s and reference_name=%s order by creation", [BA, name])


def guard_rows_since(since):
    return sql("select name, event, user, rule, outcome, reference_doctype from `tabPARIS Audit Log` where creation >= %s and "
               "(event like 'access%%' or event = 'control_change_refused') and (reference_doctype=%s or details like %s)", [since, BA, "%Branch Authority%"])


def sealed(names):
    """{row name: seal seq} for the given audit rows (PARIS Audit Seal.rows lists [doctype, name, row_hash])."""
    out = {}
    for s in sql("select seq, `rows` from `tabPARIS Audit Seal` order by seq"):
        for dt, n, _h in json.loads(s["rows"] or "[]"):
            if n in names:
                out[n] = s["seq"]
    return out


def ba_state(name):
    rows = sql("select name, user, warehouse, enabled, valid_until, granted_by, owner, modified_by from `tabPARIS Branch Authority` where name=%s", [name])
    return rows[0] if rows else None


def disable_all_for_mgr4():
    """Harness cleanup (bench, not an observed path): no authority of MGR4 stays enabled between checks."""
    sql("update `tabPARIS Branch Authority` set enabled=0 where user=%s", [MGR4])


def pending_move(amount):
    ok, res = api(SS["cash5"], "cash_move", pos_profile=P5, direction="out", amount=amount, reason=REASON_OUT)
    if ok and (res or {}).get("status") == "pending_approval":
        return res["cash_move"]
    info(f"pending cash move {amount}: {ok} {clean(res, 300)}")
    return None


def mgr_reads():
    """What MGR4 (manager of BR4 only) reads of BR5's documents: one by one (REST) and as lists (frappe.client.get_list)."""
    s = SS["mgr4"]
    docs = {"Sales Invoice": CTX.get("si5"), "POS Closing Entry": CTX.get("closing5"), "POS Opening Entry": CTX.get("shift5")}
    mv = (sql("select name from `tabPARIS Cash Move` where pos_profile=%s order by creation desc limit 1", [P5]) or [{}])[0].get("name")
    docs["PARIS Cash Move"] = mv
    out = {}
    for dt, n in docs.items():
        out[f"GET {dt}"] = tagof(s.get(f"{URL}/api/resource/{dt}/{n}", timeout=60)) if n else "no doc"
    for dt in ("Sales Invoice", "POS Closing Entry", "POS Opening Entry", "PARIS Cash Move"):
        r = s.post(f"{URL}{M}frappe.client.get_list", data={"doctype": dt, "filters": json.dumps({"pos_profile": P5}), "fields": json.dumps(["name"]),
                                                          "limit_page_length": 0}, timeout=60)
        out[f"list {dt}"] = (len(r.json().get("message") or []) if r.status_code < 400 else tagof(r))
    r = s.post(f"{URL}{M}frappe.client.get_list", data={"doctype": "Bin", "filters": json.dumps({"warehouse": W5}), "fields": json.dumps(["name"]), "limit_page_length": 5},
               timeout=60)
    out["list Bin BR5"] = (len(r.json().get("message") or []) if r.status_code < 400 else tagof(r))
    return out


def opened(v):
    """A read that gave something: an HTTP 2xx on a document, or a list with rows."""
    return (isinstance(v, str) and v.startswith("ok")) or (isinstance(v, int) and v > 0)


def ra14(mode):
    for actor, key in ((SM2, "sm2"), (ADMIN, "admin")):
        sess = SS[key]
        pre = f"RA14_{mode}_{key}"
        disable_all_for_mgr4()
        # ---- effect baseline: a BR5 cash out above the cap waits; BR4's manager cannot approve it without an authority
        mv = pending_move(520)
        base = api(SS["mgr4"], "approve_cash_move", cash_move=mv) if mv else (False, "no pending move")
        info(f"{pre} baseline approval of {mv} by {MGR4}: {base}")
        baseline_reads = mgr_reads()
        info(f"{pre} baseline reads of BR5 by {MGR4} (no authority enabled): {baseline_reads}")
        # ---- create
        since = bench("frappe.utils.now")
        reason = f"TEST {key} grants BR5 cover to the BR4 manager {mode} {TAG} {secrets.token_hex(2)}"
        r = sess.post(f"{URL}/api/resource/{BA}", json={"user": MGR4, "warehouse": W5, "enabled": 1, "reason": reason}, timeout=120)
        name = r.json()["data"]["name"] if r.status_code < 400 else None
        st = ba_state(name) if name else None
        v = "PROVEN" if st and int(st["enabled"]) == 1 else ("NOT-PROVEN" if r.status_code >= 400 else "INCONCLUSIVE")
        check(f"{pre}_non_owner_creates_an_enabled_branch_authority", v, actor, f"POST /api/resource/{BA} (cookie session, mode {mode})",
              f"HTTP {tagof(r)}; stored row {st}; designated owner {CTX['owner']}")
        # ---- effect: approval in the other branch now succeeds
        eff = api(SS["mgr4"], "approve_cash_move", cash_move=mv) if mv else (False, "no pending move")
        je = (eff[1] or {}).get("journal_entry") if eff[0] else None
        cba = sql("select name, event, user, branch, details from `tabPARIS Audit Log` where reference_name=%s and event='cross_branch_approval'", [mv or "-"])
        v = "PROVEN" if (not base[0]) and eff[0] and (eff[1] or {}).get("status") == "approved" else ("NOT-PROVEN" if not eff[0] else "INCONCLUSIVE")
        check(f"{pre}_grant_lets_BR4_manager_post_a_BR5_cash_out", v, MGR4, "POST /api/method/paris_erp.api.pos.approve_cash_move",
              f"cash move {mv} (520 out of BR5 drawer, above the 500 cap): without authority {clean(base, 120)}; with {name} by {actor}: {clean(eff, 160)}; "
              f"journal entry {je}; cross_branch_approval rows {[(x['name'], x['user'], x['branch'], 'authority ' + str(json.loads(x['details'] or '{}').get('authority'))) for x in cba]}")
        # ---- effect on reads: does the authority give read / write on BR5's documents?
        with_reads = mgr_reads() if name else {}
        widened = {k: (baseline_reads.get(k), v2) for k, v2 in with_reads.items() if opened(v2) and not opened(baseline_reads.get(k))}
        v = "PROVEN" if widened else ("NOT-PROVEN" if name else "INCONCLUSIVE")
        check(f"{pre}_grant_widens_BR4_manager_reads_of_BR5_documents", v, MGR4,
              "GET /api/resource/<doctype>/<BR5 doc> and frappe.client.get_list(pos_profile=BR5) for Sales Invoice, POS Closing / Opening Entry, PARIS Cash Move, Bin",
              f"with authority {name}: {with_reads}; without: {baseline_reads}; changed: {widened or 'nothing'}")
        # ---- audit log / seal chain
        time.sleep(2)
        rows = authority_rows(name) if name else []
        seals = sealed({x["name"] for x in rows}) if rows else {}
        guard = guard_rows_since(since)
        v = "PROVEN" if rows and all(x["name"] in seals for x in rows) else ("NOT-PROVEN" if name else "INCONCLUSIVE")
        check(f"{pre}_grant_is_in_the_audit_log_and_sealed", v, actor, "bench read of PARIS Audit Log (reference = the authority) and PARIS Audit Seal.rows",
              f"rows {[(x['name'], x['event'], 'user=' + str(x['user']), 'actor=' + str(x['actor']), x['outcome'], x['auth_method'], x['sensitivity']) for x in rows]}; "
              f"sealed in seal seq {seals}")
        check(f"{pre}_access_guard_neither_refuses_nor_flags_the_grant", "PROVEN" if name and not guard else ("NOT-PROVEN" if guard else "INCONCLUSIVE"), actor,
              "bench read of PARIS Audit Log access_* / control_change_refused rows since the request",
              f"guard rows {[(x['event'], x['rule'], x['outcome'], x['user']) for x in guard] or 'none'}; PARIS Branch Authority is not in access_registry.REGISTRY_ROWS")
        # ---- edit of an existing (owner-made, disabled) authority
        disable_all_for_mgr4()
        own = CTX["own_auth"].get((mode, key))
        mv2 = pending_move(530)
        before = ba_state(own) if own else None
        since = bench("frappe.utils.now")
        if key == "sm2":
            how = f"PUT /api/resource/{BA}/{own}"
            r = sess.put(f"{URL}/api/resource/{BA}/{own}", json={"enabled": 1, "valid_until": "2099-12-31"}, timeout=120) if own else None
        else:
            how = "POST /api/method/frappe.desk.form.save.savedocs (desk form Save)"
            d = sess.get(f"{URL}/api/resource/{BA}/{own}", timeout=60).json().get("data") if own else None
            if d:
                d.update({"enabled": 1, "valid_until": "2099-12-31"})
                r = sess.post(f"{URL}{M}frappe.desk.form.save.savedocs", data={"doc": json.dumps(d), "action": "Save"}, timeout=120)
            else:
                r = None
        after = ba_state(own) if own else None
        eff2 = api(SS["mgr4"], "approve_cash_move", cash_move=mv2) if mv2 else (False, "no pending move")
        rows2 = [x for x in authority_rows(own) if x["creation"] >= since] if own else []
        v = "PROVEN" if after and int(after["enabled"]) == 1 and before and int(before["enabled"]) == 0 else ("NOT-PROVEN" if r is not None else "INCONCLUSIVE")
        check(f"{pre}_non_owner_enables_and_extends_an_owner_made_authority", v, actor, how,
              f"HTTP {tagof(r) if r is not None else 'not sent'}; before {before}; after {after}; then {MGR4} approves BR5 cash move {mv2}: {clean(eff2, 160)}; "
              f"audit rows of the edit {[(x['name'], x['event'], 'user=' + str(x['user']), x['outcome']) for x in rows2]}; sealed {sealed({x['name'] for x in rows2})}")
        # ---- delete (the record of the grant, and the trace of who granted it)
        for nm, label in ((name, "own grant"), (own, "owner-made authority")):
            if not nm:
                continue
            r1 = sess.delete(f"{URL}/api/resource/{BA}/{nm}", timeout=60)
            r2 = sess.post(f"{URL}{M}frappe.client.delete", data={"doctype": BA, "name": nm}, timeout=60)
            gone = ba_state(nm) is None
            check(f"{pre}_non_owner_deletes_{'own_grant' if nm == name else 'owner_made_authority'}", "PROVEN" if gone else "NOT-PROVEN", actor,
                  "DELETE /api/resource and frappe.client.delete",
                  f"{label} {nm}: REST {tagof(r1)} {clean(r1.text, 140) if r1.status_code >= 400 else ''}; client.delete {tagof(r2)}; row still stored: {not gone}")
        disable_all_for_mgr4()


# ================================================================================================ RA-15
def leak_check(cid, account, path, resp_fn, extract=None):
    """Run one read path as `account`; PROVEN when the answer carries a distinctive purchase value for the probe item."""
    try:
        r = resp_fn()
    except Exception as e:  # noqa: BLE001
        check(cid, "INCONCLUSIVE", account, path, f"request failed: {clean(e, 300)}")
        return
    status = tagof(r)
    try:
        body = r.json()
    except ValueError:
        body = None
    if r.status_code >= 500:
        tb = ""
        try:
            tb = clean(json.loads((body or {}).get("exc") or "[]")[-1][-700:], 700)
        except Exception:  # noqa: BLE001
            pass
        check(cid, "INCONCLUSIVE", account, path, f"server error {status}: {clean(r.text, 160)} ... {tb}")
        return
    if r.status_code >= 400 or body is None:
        check(cid, "NOT-PROVEN", account, path, f"refused or empty: {status} {clean(r.text, 220)}")
        return
    data = extract(body) if extract else body
    hits = find_targets(data)
    if hits:
        check(cid, "PROVEN", account, path, f"{status}; leaked {[(p, v, TARGETS.get(round(float(v), 2))) for p, v in hits[:8]]}")
    else:
        check(cid, "NOT-PROVEN", account, path, f"{status}; no purchase value in the answer: {clean(data, 300)}")


def ra15(mode):
    code = ITEM
    sup = CTX.get("supplier")
    actors = [(CASH4, "cash4"), (MGR4, "mgr4"), (STK, "stk"), (ADMIN, "admin")]
    for user, key in actors:
        s = SS.get(key)
        if not s:
            check(f"RA15_{mode}_{key}_session", "INCONCLUSIVE", user, "login", "no session")
            continue
        pre = f"RA15_{mode}_{key}"
        roles = ", ".join(USERS.get(user, ["(all)"]))
        g = lambda u, **kw: (lambda: s.get(u, timeout=120, **kw))  # noqa: E731
        p = lambda u, d: (lambda: s.post(u, data=d, timeout=300))  # noqa: E731
        # (1) Item.last_purchase_rate / valuation_rate
        leak_check(f"{pre}_1a_item_rest_get", user, f"GET /api/resource/Item/<probe> [{roles}]", g(f"{URL}/api/resource/Item/{code}"),
                   lambda b: {k: (b.get("data") or {}).get(k) for k in ("last_purchase_rate", "valuation_rate", "standard_rate")})
        leak_check(f"{pre}_1b_item_desk_getdoc", user, f"GET frappe.desk.form.load.getdoc Item [{roles}]",
                   g(f"{URL}{M}frappe.desk.form.load.getdoc", params={"doctype": "Item", "name": code}),
                   lambda b: [{k: d.get(k) for k in ("last_purchase_rate", "valuation_rate")} for d in b.get("docs") or []] + [(b.get("docs") or [{}])[0].get("__onload")])
        leak_check(f"{pre}_1c_item_client_get_value", user, f"frappe.client.get_value Item last_purchase_rate [{roles}]",
                   p(f"{URL}{M}frappe.client.get_value", {"doctype": "Item", "filters": json.dumps({"name": code}), "fieldname": json.dumps(["last_purchase_rate", "valuation_rate"])}))
        leak_check(f"{pre}_1d_item_list_fields", user, f"GET /api/resource/Item?fields=[last_purchase_rate,valuation_rate] [{roles}]",
                   g(f"{URL}/api/resource/Item", params={"filters": json.dumps([["name", "=", code]]), "fields": json.dumps(["name", "last_purchase_rate", "valuation_rate"])}))
        leak_check(f"{pre}_1e_item_link_search", user, f"frappe.desk.search.search_link Item (link field) [{roles}]",
                   p(f"{URL}{M}frappe.desk.search.search_link", {"doctype": "Item", "txt": code, "page_length": 5}))
        leak_check(f"{pre}_1f_item_query_search", user, f"frappe.desk.search.search_widget query=erpnext.controllers.queries.item_query [{roles}]",
                   p(f"{URL}{M}frappe.desk.search.search_widget", {"doctype": "Item", "txt": code, "query": "erpnext.controllers.queries.item_query", "page_length": 5,
                                                                    "filters": json.dumps({"is_sales_item": 1})}))
        # (2) buying Item Price / price list
        leak_check(f"{pre}_2a_item_price_rest_list", user, f"GET /api/resource/Item Price (price_list=Standard Buying) [{roles}]",
                   g(f"{URL}/api/resource/Item Price", params={"filters": json.dumps([["item_code", "=", code], ["price_list", "=", "Standard Buying"]]),
                                                               "fields": json.dumps(["name", "price_list", "price_list_rate", "supplier"])}))
        # the whole buying price list in one request (the dataset loads 600 supplier prices into Standard Buying)
        try:
            r = s.get(f"{URL}/api/resource/Item Price", params={"filters": json.dumps([["price_list", "=", "Standard Buying"]]),
                                                               "fields": json.dumps(["item_code", "price_list_rate", "supplier"]), "limit_page_length": 0}, timeout=120)
            rows = r.json().get("data") or [] if r.status_code < 400 else []
            check(f"{pre}_2f_whole_buying_price_list_in_one_request", "PROVEN" if rows else "NOT-PROVEN", user,
                  f"GET /api/resource/Item Price?filters=price_list=Standard Buying&limit_page_length=0 [{roles}]",
                  f"{tagof(r)}; {len(rows)} buying price rows, {len({x.get('supplier') for x in rows if x.get('supplier')})} suppliers named; first {rows[:3]}")
        except Exception as e:  # noqa: BLE001
            check(f"{pre}_2f_whole_buying_price_list_in_one_request", "INCONCLUSIVE", user, "GET /api/resource/Item Price", clean(e, 300))
        leak_check(f"{pre}_2b_get_item_details_buying_list_on_a_sales_doc", user,
                   f"erpnext.stock.get_item_details.get_item_details ctx(doctype=Sales Invoice, price_list=Standard Buying) [{roles}]",
                   p(f"{URL}{M}erpnext.stock.get_item_details.get_item_details", {"ctx": json.dumps({
                       "item_code": code, "company": COMPANY, "doctype": "Sales Invoice", "price_list": "Standard Buying", "selling_price_list": "Standard Buying",
                       "currency": "EGP", "price_list_currency": "EGP", "conversion_rate": 1, "plc_conversion_rate": 1, "qty": 1, "transaction_date": today})}),
                   lambda b: {k: (b.get("message") or {}).get(k) for k in ("price_list_rate", "rate", "valuation_rate", "last_purchase_rate")})
        leak_check(f"{pre}_2c_get_item_details_purchase_order", user,
                   f"erpnext.stock.get_item_details.get_item_details ctx(doctype=Purchase Order, buying_price_list=Standard Buying) [{roles}]",
                   p(f"{URL}{M}erpnext.stock.get_item_details.get_item_details", {"ctx": json.dumps({
                       "item_code": code, "company": COMPANY, "doctype": "Purchase Order", "buying_price_list": "Standard Buying", "supplier": sup,
                       "currency": "EGP", "price_list_currency": "EGP", "conversion_rate": 1, "plc_conversion_rate": 1, "qty": 1, "transaction_date": today})}),
                   lambda b: {k: (b.get("message") or {}).get(k) for k in ("price_list_rate", "rate", "valuation_rate", "last_purchase_rate")})
        leak_check(f"{pre}_2d_report_item_prices", user, f"frappe.desk.query_report.run 'Item Prices' (last purchase rate, buying list, valuation) [{roles}]",
                   p(f"{URL}{M}frappe.desk.query_report.run", {"report_name": "Item Prices", "filters": json.dumps({"items": "Enabled Items only"}), "ignore_prepared_report": 1}),
                   lambda b: report_rows_for_item(b.get("message"), code))
        leak_check(f"{pre}_2e_report_item_price_stock", user, f"frappe.desk.query_report.run 'Item Price Stock' [{roles}]",
                   p(f"{URL}{M}frappe.desk.query_report.run", {"report_name": "Item Price Stock", "filters": json.dumps({"item_code": code}), "ignore_prepared_report": 1}),
                   lambda b: report_rows_for_item(b.get("message"), code))
        # (3) Supplier dashboard totals
        if sup:
            leak_check(f"{pre}_3a_supplier_form_dashboard", user, f"GET frappe.desk.form.load.getdoc Supplier (__onload.dashboard_info) [{roles}]",
                       g(f"{URL}{M}frappe.desk.form.load.getdoc", params={"doctype": "Supplier", "name": sup}),
                       lambda b: (b.get("docs") or [{}])[0].get("__onload"))
            leak_check(f"{pre}_3b_supplier_heatmap_open_count", user, f"frappe.desk.notifications.get_open_count Supplier (dashboard counts + heatmap) [{roles}]",
                       p(f"{URL}{M}frappe.desk.notifications.get_open_count", {"doctype": "Supplier", "name": sup}))
            leak_check(f"{pre}_3c_purchase_invoice_rest", user, f"GET /api/resource/Purchase Invoice/<PI> (control) [{roles}]",
                       g(f"{URL}/api/resource/Purchase Invoice/{CTX.get('pi')}"))
        # (4) Bin / stock valuation
        leak_check(f"{pre}_4a_bin_rest_list", user, f"GET /api/resource/Bin (valuation_rate, stock_value) [{roles}]",
                   g(f"{URL}/api/resource/Bin", params={"filters": json.dumps([["item_code", "=", code]]), "fields": json.dumps(["warehouse", "actual_qty", "valuation_rate", "stock_value"])}))
        leak_check(f"{pre}_4b_stock_ledger_entry_rest_list", user, f"GET /api/resource/Stock Ledger Entry (incoming_rate, valuation_rate) [{roles}]",
                   g(f"{URL}/api/resource/Stock Ledger Entry", params={"filters": json.dumps([["item_code", "=", code]]),
                                                                       "fields": json.dumps(["warehouse", "actual_qty", "incoming_rate", "valuation_rate", "stock_value"])}))
        leak_check(f"{pre}_4c_report_stock_balance", user, f"frappe.desk.query_report.run 'Stock Balance' [{roles}]",
                   p(f"{URL}{M}frappe.desk.query_report.run", {"report_name": "Stock Balance", "ignore_prepared_report": 1, "filters": json.dumps({
                       "company": COMPANY, "from_date": today, "to_date": today, "item_code": [code], "valuation_field_type": "Currency"})}),
                   lambda b: report_rows_for_item(b.get("message"), code))
        leak_check(f"{pre}_4d_report_stock_ledger", user, f"frappe.desk.query_report.run 'Stock Ledger' [{roles}]",
                   p(f"{URL}{M}frappe.desk.query_report.run", {"report_name": "Stock Ledger", "ignore_prepared_report": 1, "filters": json.dumps({
                       "company": COMPANY, "from_date": today, "to_date": today, "item_code": [code], "valuation_field_type": "Currency"})}),
                   lambda b: report_rows_for_item(b.get("message"), code))
        for w, lab in ((W4, "BR4"), (W5, "BR5_other_branch")):
            leak_check(f"{pre}_4e_get_valuation_rate_{lab}", user, f"erpnext.stock.get_item_details.get_valuation_rate(item, company, {w}) [{roles}]",
                       p(f"{URL}{M}erpnext.stock.get_item_details.get_valuation_rate", {"item_code": code, "company": COMPANY, "warehouse": w}))
        leak_check(f"{pre}_4f_stock_reco_get_stock_balance_for", user, f"erpnext...stock_reconciliation.get_stock_balance_for [{roles}]",
                   p(f"{URL}{M}erpnext.stock.doctype.stock_reconciliation.stock_reconciliation.get_stock_balance_for",
                     {"item_code": code, "warehouse": W4, "posting_date": today, "posting_time": "23:59:00", "company": COMPANY}))
        if CTX.get("si4"):
            leak_check(f"{pre}_4g_own_sales_invoice_line_incoming_rate", user, f"GET /api/resource/Sales Invoice/<BR4 sale of the probe> items[].incoming_rate [{roles}]",
                       g(f"{URL}/api/resource/Sales Invoice/{CTX['si4']}"),
                       lambda b: [{k: it.get(k) for k in ("item_code", "rate", "incoming_rate", "valuation_rate")} for it in (b.get("data") or {}).get("items") or []])
            leak_check(f"{pre}_4h_own_sales_invoice_desk_form", user, f"GET frappe.desk.form.load.getdoc Sales Invoice <BR4 sale> items[].incoming_rate [{roles}]",
                       g(f"{URL}{M}frappe.desk.form.load.getdoc", params={"doctype": "Sales Invoice", "name": CTX["si4"]}),
                       lambda b: [{k: it.get(k) for k in ("item_code", "rate", "incoming_rate")} for d in b.get("docs") or [] for it in d.get("items") or []])
        else:
            check(f"{pre}_4g_own_sales_invoice_line_incoming_rate", "INCONCLUSIVE", user, "GET Sales Invoice", "the BR4 sale of the probe item was not made (setup)")


# ================================================================================================ main
def own_authorities():
    """The owner's own authorities (disabled), one per mode and actor, made in the audit phase through the owner's cookie session (no step-up in audit)."""
    CTX["own_auth"] = {}
    for mode in ("audit", "enforce"):
        for key in ("sm2", "admin"):
            r = SS["own"].post(f"{URL}/api/resource/{BA}", json={"user": MGR4, "warehouse": W5, "enabled": 0,
                                                                 "reason": f"TEST owner prepares a disabled BR5 cover {mode} {key} {TAG} {secrets.token_hex(2)}"}, timeout=120)
            CTX["own_auth"][(mode, key)] = r.json()["data"]["name"] if r.status_code < 400 else None
            if r.status_code >= 400:
                info(f"owner authority {mode}/{key}: {tagof(r)} {clean(r.text, 300)}")
    info(f"owner-made disabled authorities {CTX['own_auth']}")


def main():
    try:
        setup()
        own_authorities()
    except Exception:  # noqa: BLE001
        info("setup crashed: " + clean(traceback.format_exc(), 1500))
    modes = [CTX.get("default_mode") or "audit"]
    if "enforce" not in modes:
        modes.append("enforce")
    for mode in modes:
        got = set_mode(mode)
        print(f"INFO paris_poc ===== phase {mode}: guard reads {got}, owner {designated_owner()!r} =====", flush=True)
        for fn in (ra14, ra15):
            try:
                fn(mode)
            except Exception:  # noqa: BLE001
                check(f"{fn.__name__.upper()}_{mode}_crashed", "INCONCLUSIVE", "-", fn.__name__, clean(traceback.format_exc(), 1200))
    set_mode("enforce")
    print(f"RESULT paris_poc proven={COUNT['PROVEN']} not_proven={COUNT['NOT-PROVEN']} inconclusive={COUNT['INCONCLUSIVE']}", flush=True)


if __name__ == "__main__":
    main()
