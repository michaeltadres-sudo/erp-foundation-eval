"""V4: Gemini's second-opinion notes on F4 stocktake (13 Dec, verdict PASS WITH FIXES, all minor) PROVEN OR DISPROVEN by real tests on a real
site, piped into `bench --site frontend console` by paris-features.yml (fake data only: TEST users with random passwords, TEST warehouses,
items, an item group and POS profiles; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).

REAL HTTP where a person would use the route: from inside the backend container the script logs in over HTTP (POST /api/method/login with
the test user's password) to the site's own gunicorn (127.0.0.1:8000, else backend:8000 / frontend:8080, whichever answers
/api/method/ping first); every before_request / route guard / has_permission / query condition of the real request path runs. Data are
committed before each HTTP call (the server sees only committed rows). Every refusal check has a positive control.

Claims (docs/reviews/V4_gemini_claims.md):
 1 count_items(start=0) during a Recount pages the item master first and filters after: an item on the second-count list beyond the first
   50 items is not found (60 items in one TEST item group, the 60th sent to the second count).
 2 STK_BLIND: read routes missing from STOCK_LEVEL_METHODS (frappe.client.get_value / get_single_value, erpnext.controllers.queries.item_query,
   frappe.desk.reportview.get / get_count) let a named counter of an open count see the expected quantity (a marker quantity 4373), over HTTP;
   the same request by a stock reader who counts nothing shows it (control).
 3 a JSON true / false is taken as 1 / 0 by check_qty (add_count over HTTP with a JSON body) and by the owner's limits (set_limits).
 4 two identical PARIS Permission Rules inserted at the same moment (two database connections in two threads, the owner's identity in each:
   the owner's password is not known on the CI site) both succeed (no lock before the duplicate check).
 5 missing runtime tests: the D-075 stock keeper's scope, the 1 % cap making a count LARGE (every item within 3 pieces), the recount grid
   beyond the first 50 items (claim 1).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets
import threading

import frappe
import frappe.client  # noqa: F401
import requests
from frappe.utils import cint, flt

SYS = "paris_f4g"
DT = "PARIS Stocktake"
CDT = "PARIS Stocktake Count"
COMPANY = "TEST PARIS GROUP"
KEEPER = "PARIS Stock Keeper"
TAG = secrets.token_hex(3)
while "4373" in TAG:
    TAG = secrets.token_hex(3)
QA = 4373                       # the marker quantity of the blind-count item (claim 2)
MARK = re.compile(r"(?<![\w.])4373(\.0+)?(?![\w])")
PW = {}
BASE = None
FIELDS = ("stocktake_small_max_pieces", "stocktake_small_max_percent", "limit_change_reason")
REASON_N = [0]


def _out(name, ok, detail=""):
    # a refused HTTP answer may quote the server's traceback text: the CI job counts that word as a script error, so it is never printed
    detail = str(detail).replace("Traceback", "Trace-back")
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}".replace("Traceback", "Trace-back"), flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        import traceback
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        where = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]
        msg = f"{' '.join(log)} at {' < '.join(reversed(where))}"
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return (code is None or code in str(e)), _err(e)
    return False, "not refused"


def empty_or_refused(fn):
    try:
        r = fn()
    except frappe.PermissionError as e:
        return True, "refused: " + _err(e)[:80]
    return (not r), f"rows={len(r or [])}"


def as_user(user, fn):
    from paris_erp import branch as B
    from paris_erp import stocktake as S
    frappe.set_user(user)
    B.clear_cache()
    S._clear_counter_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()
        S._clear_counter_cache()


def fresh():
    """End the console's transaction: what it wrote is visible to the server, and its next read sees what the server committed."""
    frappe.db.commit()


def make_user(key, roles):
    email = f"f4g.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F4G {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F4G {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer, default=1):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F4G {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": default if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F4G stocktake profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(code, group):
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


# ---------------------------------------------------------------- real HTTP
def _find_base():
    hdr = {"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site}
    for b in ("http://127.0.0.1:8000", "http://backend:8000", "http://frontend:8080", "http://localhost:8080"):
        try:
            r = requests.get(b + "/api/method/ping", headers=hdr, timeout=15)
            if r.status_code == 200 and "pong" in r.text:
                return b
        except Exception:  # noqa: BLE001
            continue
    return None


class Web:
    """One browser-like HTTP session of a user: logged in with his password at /api/method/login (no desk page loaded: no CSRF token)."""

    def __init__(self, user):
        self.user = user
        self.s = requests.Session()
        self.s.headers.update({"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site, "Accept": "application/json"})
        r = self.s.post(BASE + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        self.login = r.status_code
        self.login_text = r.text[:200]

    def get(self, path, **params):
        return self.s.get(BASE + path, params={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params.items()}, timeout=90)

    def post(self, path, **data):
        return self.s.post(BASE + path, data={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in data.items()}, timeout=90)

    def post_json(self, path, body):
        return self.s.post(BASE + path, json=body, timeout=90)

    def me(self):
        r = self.get("/api/method/frappe.auth.get_logged_user")
        try:
            return r.json().get("message")
        except ValueError:
            return None


def _short(r):
    return f"{r.status_code} {(r.text or '')[:160]}".replace("\n", " ")


def _msg(r):
    try:
        j = r.json()
    except ValueError:
        return None
    return j.get("message", j.get("data"))


def _marked(r):
    return bool(MARK.search(r.text or ""))


def run():
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first line of output: that line is never a CHECK line
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in FIELDS}
    qsb_had = frappe.db.sql("select field, value from `tabSingles` where doctype='Quick Stock Balance'")
    tidy = {"rules": [], "counts": []}
    try:
        _run(tidy)
    finally:
        frappe.db.rollback()
        owner = OW.owner_account() or "Administrator"
        for n in tidy["rules"]:
            try:
                as_user(owner, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n, ignore_permissions=True))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        from paris_erp import stocktake as S
        for name, who in tidy["counts"]:
            try:
                st = frappe.db.get_value(DT, name, "status")
                if st in ("Counting", "Recount"):
                    as_user(who, lambda name=name: S.cancel(name, f"TEST F4G cleanup of run {TAG}"))
                elif st == "Submitted":
                    as_user(owner, lambda name=name: S.reject(name, f"TEST F4G cleanup of run {TAG}"))
                frappe.db.commit()
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                _info(f"{name} not closed: {_err(e)}")
        for f in FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.db.sql("delete from `tabSingles` where doctype='Quick Stock Balance'")
        for f, v in qsb_had:
            frappe.db.sql("insert into `tabSingles` (doctype, field, value) values ('Quick Stock Balance', %s, %s)", (f, v))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def _run(tidy):
    global BASE
    from paris_erp import owner as OW
    from paris_erp import permission_rules as PR
    from paris_erp import stocktake as S
    OWNER = OW.owner_account() or "Administrator"
    # ---------------------------------------------------------------- setup
    if not frappe.db.exists("Role", KEEPER):
        frappe.get_doc({"doctype": "Role", "role_name": KEEPER, "desk_access": 1}).insert(ignore_permissions=True)      # D-075's role (paris-d075 not merged)
        _info(f"role {KEEPER} made for this run")
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F4G C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    WA, WB, WC, WD, WE = (make_warehouse(k) for k in ("WA", "WB", "WC", "WD", "WE"))
    U = {"mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "keeper": make_user("keep", [KEEPER]), "stk": make_user("stk", ["System Manager", "Stock Manager", "Stock User", "Accounts Manager"])}
    for k, w in (("PA", WA), ("PC", WC), ("PD", WD), ("PE", WE)):
        make_profile(k, w, [U["mgr_a"]], cust, default=1 if k == "PA" else 0)          # one default POS profile per user (ERPNext)
    make_profile("PB", WB, [U["mgr_b"]], cust)
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", order_by="name asc", limit=1)[0]
    root = frappe.get_all("Item Group", filters={"is_group": 1}, pluck="name", order_by="lft asc", limit=1)[0]
    GR = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"TEST F4G R {TAG}", "parent_item_group": root, "is_group": 0}).insert(
        ignore_permissions=True).name
    R = [make_item(f"TEST-F4G-R-{TAG}-{i:03d}", GR) for i in range(1, 61)]          # 60 items in one group, sorted by name: R[59] is the 60th
    I1, IP, IQ = (make_item(f"TEST-F4G-{k}-{TAG}", group) for k in ("I1", "IP", "IQ"))
    receive(WA, [(I1, QA)])
    receive(WC, [(IP, 200)])
    receive(WD, [(IQ, 300)])
    receive(WE, [(R[59], 10)])
    fresh()
    check("setup_limits_default_3_pieces_1_percent", lambda: (S.limits() == (3, 1.0), str(S.limits())))
    _info(f"branches A={WA} B={WB} C={WC} D={WD} E={WE} owner={'designated' if OW.owner_account() else 'Administrator'}")

    def opened(user, branch, counters, **kw):
        name = as_user(user, lambda: S.open_count(branch, json.dumps(counters), **kw))["name"]
        tidy["counts"].append((name, user))
        fresh()
        return name

    # ================================================================ claim 1 / 5c: the recount grid beyond the first 50 items
    SE = opened(U["mgr_a"], WE, [U["mgr_a"]], item_group=GR, note=f"TEST F4G recount grid {TAG}")
    def grid(start=0, search=None):
        return as_user(U["mgr_a"], lambda: S.count_items(SE, search=search, start=start))
    g0, g1 = grid(0), grid(50)
    check("c1_grid_counting_first_page_50_items_control", lambda: (len(g0["items"]) == 50 and g0["items"][0]["item_code"] == R[0], f"{len(g0['items'])}"))
    check("c1_grid_counting_second_page_10_items_control", lambda: (len(g1["items"]) == 10 and g1["items"][-1]["item_code"] == R[59], f"{len(g1['items'])}"))
    as_user(U["mgr_a"], lambda: S.add_count(SE, 0, item_code=R[0]))
    rc = as_user(U["mgr_a"], lambda: S.submit(SE))
    fresh()
    check("c1_setup_item_60_sent_to_second_count", lambda: (rc.get("status") == "Recount" and [x["item_code"] for x in rc["recount_items"]] == [R[59]], str(rc)[:160]))
    def recount_first_page():
        g = grid(0)
        codes = [x["item_code"] for x in g["items"]]
        return codes == [R[59]] and g["status"] == "Recount", f"status={g['status']} items={codes[:5]}"
    check("c1_recount_grid_start_0_finds_item_60", recount_first_page)
    check("c1_recount_grid_search_finds_item_60_control", lambda: ([x["item_code"] for x in grid(0, search=R[59])["items"]] == [R[59]], ""))
    check("c1_recount_grid_shows_no_item_off_the_list", lambda: (not [x for x in grid(50)["items"] if x["item_code"] != R[59]], ""))
    check("c1_recount_item_60_countable_control", lambda: (as_user(U["mgr_a"], lambda: S.add_count(SE, 10, item_code=R[59]))["counted_total"] == 10, ""))
    fresh()

    # ================================================================ claim 5b: the 1 % cap makes a count LARGE (every item within 3 pieces)
    SC = opened(U["mgr_a"], WC, [U["mgr_a"]])
    as_user(U["mgr_a"], lambda: S.add_count(SC, 198, item_code=IP))          # 200 in stock: 2 short (within 3), 2 / 198 = 1.01 % > 1 %
    as_user(U["mgr_a"], lambda: S.submit(SC))
    SD = opened(U["mgr_a"], WD, [U["mgr_a"]])
    as_user(U["mgr_a"], lambda: S.add_count(SD, 298, item_code=IQ))          # 300 in stock: 2 short, 2 / 298 = 0.67 % within 1 %
    as_user(U["mgr_a"], lambda: S.submit(SD))
    fresh()
    def tier_of(name, item):
        h = frappe.db.get_value(DT, name, ["status", "tier", "moved_during_count", "short_pieces", "counted_pieces"], as_dict=True)
        d = flt(frappe.db.get_value("PARIS Stocktake Line", {"stocktake": name, "item_code": item}, "diff_qty"))
        return h, d
    def pct_large():
        h, d = tier_of(SC, IP)
        return (h.status == "Submitted" and h.tier == "Large" and not cint(h.moved_during_count) and d == -2 and flt(h.counted_pieces) == 198), f"{dict(h)} diff={d}"
    check("c5_percent_cap_1_makes_count_large_items_within_3_pieces", pct_large)
    def pct_small():
        h, d = tier_of(SD, IQ)
        return (h.status == "Submitted" and h.tier == "Small" and not cint(h.moved_during_count) and d == -2), f"{dict(h)} diff={d}"
    check("c5_percent_within_cap_small_control", pct_small)
    def large_needs_owner():
        as_user(U["mgr_a"], lambda: S.set_reason(SC, IP, "Unknown"))
        fresh()
        return refused(lambda: as_user(U["mgr_a"], lambda: S.approve(SC)), "NOT_ALLOWED")
    check("c5_percent_large_needs_owner_manager_refused", large_needs_owner)
    frappe.db.rollback()

    # ================================================================ the blind count of branch A (claims 2, 3 and the keeper's scope)
    SA = opened(U["mgr_a"], WA, [U["mgr_a"]], note=f"TEST F4G blind {TAG}")
    as_user(U["mgr_a"], lambda: S.add_count(SA, 1, item_code=I1))
    fresh()
    check("c2_setup_counter_named_on_open_count", lambda: (WA in as_user(U["mgr_a"], lambda: S._open_counts_of(U["mgr_a"])), ""))

    # ---------------------------------------------------------------- claim 5a: the D-075 stock keeper's scope
    K = U["keeper"]
    check("c5_keeper_role_default_grants_stk_count_control", lambda: (PR.decide(K, "STK-COUNT", S.ACTIONS["STK-COUNT"], WA) == "Grant", ""))
    check("c5_keeper_role_default_grants_stk_view_control", lambda: (PR.decide(K, "STK-VIEW", S.ACTIONS["STK-VIEW"], WA) == "Grant", ""))
    _info(f"PARIS Stock Keeper doctype installed: {bool(frappe.db.table_exists('PARIS Stock Keeper'))} (D-075's one-branch row: paris-d075)")
    check("c5_keeper_without_a_branch_cannot_be_named_counter", lambda: _keeper_not_counter(S, U, K, WE))
    def manager_alone():
        try:
            as_user(U["mgr_a"], lambda: S.open_count(WE, json.dumps([U["mgr_a"]])))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            return "STK_NOT_A_COUNTER" not in str(e), "refused for another cause (the branch has its count): " + _err(e)[:120]
        frappe.db.rollback()
        return False, "opened a second count"
    check("c5_manager_alone_is_a_valid_counter_control", manager_alone)
    frappe.db.rollback()
    check("c5_keeper_cannot_open_a_count", lambda: refused(lambda: as_user(K, lambda: S.open_count(WA)), "NOT_ALLOWED"))
    check("c5_keeper_cannot_submit", lambda: refused(lambda: as_user(K, lambda: S.submit(SA))))
    check("c5_keeper_cannot_count_in_a_count_of_a_branch_not_his", lambda: refused(lambda: as_user(K, lambda: S.add_count(SA, 1, item_code=I1))))
    check("c5_keeper_count_items_of_a_branch_not_his_refused", lambda: refused(lambda: as_user(K, lambda: S.count_items(SA)), "STK_NOT_FOUND"))
    check("c5_keeper_lists_no_stocktake_of_a_branch_not_his", lambda: empty_or_refused(lambda: as_user(K, lambda: frappe.get_list(DT, filters={"branch": WA},
                                                                                                                                    pluck="name"))))
    check("c5_keeper_lists_no_count_entry_of_a_branch_not_his", lambda: empty_or_refused(lambda: as_user(K, lambda: frappe.get_list(CDT, filters={"stocktake": SA},
                                                                                                                                      pluck="name"))))
    check("c5_manager_lists_his_branch_count_control", lambda: (SA in as_user(U["mgr_a"], lambda: frappe.get_list(DT, filters={"branch": WA}, pluck="name")), ""))
    frappe.db.rollback()
    def keeper_rule_no_branch():
        d = {"doctype": "PARIS Permission Rule", "user": K, "action": "STK-COUNT", "decision": "Grant", "branch": WE, "reason": f"TEST F4G keeper rule for run {TAG}"}
        try:
            rn = as_user(OWNER, lambda: frappe.get_doc(d).insert(ignore_permissions=True).name)
        except Exception as e:  # noqa: BLE001
            # paris-lab merge (D-072 reason): D-118 refuses the rule (the keeper does not work in WE); recorded, then the row is written
            # directly, as one made before D-118, and the check below still proves it opens nothing (unchanged)
            if "NOT_HIS_BRANCH" not in str(e):
                raise
            _out("d118_refused_keeper_rule_for_a_branch_he_has_not", True, str(e)[:90])
            r = frappe.get_doc(d)
            r.name = frappe.generate_hash(length=10)
            r.db_insert()
            rn = r.name
        tidy["rules"].append(rn)
        fresh()
        return _keeper_not_counter(S, U, K, WE, note="with an owner Grant rule for that branch")
    check("c5_keeper_grant_rule_never_opens_a_branch_he_has_not", keeper_rule_no_branch)
    frappe.db.rollback()

    # ---------------------------------------------------------------- HTTP sessions
    BASE = _find_base()
    check("setup_real_http_server_reachable", lambda: (BASE is not None, f"base={BASE}"))
    if BASE is None:
        return
    M, C = Web(U["mgr_a"]), Web(U["stk"])
    check("http_counter_logged_in_positive_control", lambda: (M.login == 200 and M.me() == U["mgr_a"], f"login {M.login} {M.login_text[:80]}"))
    check("http_stock_reader_logged_in_positive_control", lambda: (C.login == 200 and C.me() == U["stk"], f"login {C.login} {C.login_text[:80]}"))

    # ================================================================ claim 2: read routes outside STOCK_LEVEL_METHODS, over HTTP
    qsb = frappe.get_meta("Quick Stock Balance")
    if qsb.issingle and qsb.has_field("qty"):
        frappe.db.set_single_value("Quick Stock Balance", {"item": I1, "warehouse": WA, "qty": QA} if qsb.has_field("item") else {"warehouse": WA, "qty": QA})
        fresh()
    binf = [["Bin", "item_code", "=", I1], ["Bin", "warehouse", "=", WA]]
    probe = binf + [["Bin", "actual_qty", "=", QA]]          # a count of rows with that quantity tells the quantity
    routes = {
        "client_get_value_bin": ("GET", "/api/method/frappe.client.get_value",
                                 {"doctype": "Bin", "fieldname": ["actual_qty", "projected_qty"], "filters": {"item_code": I1, "warehouse": WA}}),
        "client_get_value_sle": ("GET", "/api/method/frappe.client.get_value",
                                 {"doctype": "Stock Ledger Entry", "fieldname": ["qty_after_transaction"],
                                  "filters": {"item_code": I1, "warehouse": WA, "is_cancelled": 0}}),
        "client_get_single_value_quick_stock_balance": ("GET", "/api/method/frappe.client.get_single_value",
                                                        {"doctype": "Quick Stock Balance", "field": "qty"}),
        "reportview_get_bin": ("POST", "/api/method/frappe.desk.reportview.get",
                               {"doctype": "Bin", "fields": ["`tabBin`.`item_code`", "`tabBin`.`actual_qty`"], "filters": binf}),
        "reportview_get_sle": ("POST", "/api/method/frappe.desk.reportview.get",
                               {"doctype": "Stock Ledger Entry", "fields": ["`tabStock Ledger Entry`.`qty_after_transaction`"],
                                "filters": [["Stock Ledger Entry", "item_code", "=", I1], ["Stock Ledger Entry", "warehouse", "=", WA]]}),
    }
    counts = {
        "reportview_get_count_bin_probe": ("POST", "/api/method/frappe.desk.reportview.get_count", {"doctype": "Bin", "filters": probe}),
        "client_get_count_bin_probe": ("GET", "/api/method/frappe.client.get_count", {"doctype": "Bin", "filters": probe}),
    }

    def call(w, spec):
        how, path, args = spec
        return w.get(path, **args) if how == "GET" else w.post(path, **args)

    def hidden(r):
        if _marked(r):
            return False, "LEAK " + _short(r)
        return (r.status_code != 200 or not _msg(r)), _short(r)

    for key, spec in routes.items():
        check(f"c2_http_counter_{key}_hidden", lambda spec=spec: hidden(call(M, spec)))
        check(f"c2_http_stock_reader_{key}_positive_control", lambda spec=spec: (lambda r: (r.status_code == 200 and _marked(r), _short(r)))(call(C, spec)))
        check(f"c2_guard_refuses_{key}_for_counter", lambda spec=spec: refused(lambda: S.refuse_request(U["mgr_a"], spec[1], spec[2]), "STK_BLIND"))
    for key, spec in counts.items():
        check(f"c2_http_counter_{key}_zero_or_refused", lambda spec=spec: (lambda r: (r.status_code != 200 or not cint(_msg(r)), _short(r)))(call(M, spec)))
        check(f"c2_http_stock_reader_{key}_positive_control", lambda spec=spec: (lambda r: (r.status_code == 200 and cint(_msg(r)) == 1, _short(r)))(call(C, spec)))
        check(f"c2_guard_refuses_{key}_for_counter", lambda spec=spec: refused(lambda: S.refuse_request(U["mgr_a"], spec[1], spec[2]), "STK_BLIND"))
    iq = ("POST", "/api/method/erpnext.controllers.queries.item_query",
          {"doctype": "Item", "txt": I1, "searchfield": "name", "start": 0, "page_len": 20, "filters": {}})
    def item_query_no_qty():
        r = call(M, iq)
        return (not _marked(r)), _short(r)
    check("c2_http_counter_item_query_shows_no_quantity", item_query_no_qty)
    check("c2_http_item_query_answers_with_the_item_positive_control", lambda: (lambda r: (r.status_code == 200 and I1 in r.text and not _marked(r), _short(r)))(call(C, iq)))
    check("c2_guard_not_refusing_a_non_counter_control", lambda: (S.refuse_request(U["mgr_b"], "/api/method/frappe.client.get_value", routes["client_get_value_bin"][2]) is None, ""))

    # ================================================================ claim 3: JSON true / false as a counted quantity (HTTP, JSON body)
    def entries():
        return frappe.db.count(CDT, {"stocktake": SA, "item_code": I1})
    for val in (True, False):
        def bool_qty(val=val):
            fresh()
            n0 = entries()
            r = M.post_json("/api/method/paris_erp.stocktake.add_count", {"name": SA, "qty": val, "item_code": I1})
            fresh()
            return r.status_code != 200 and "BAD_PAYLOAD" in r.text and entries() == n0, f"{_short(r)} entries {n0}->{entries()}"
        check(f"c3_http_add_count_json_{str(val).lower()}_refused", bool_qty)
    def one_qty():
        fresh()
        n0 = entries()
        r = M.post_json("/api/method/paris_erp.stocktake.add_count", {"name": SA, "qty": 1, "item_code": I1})
        fresh()
        return r.status_code == 200 and entries() == n0 + 1, f"{_short(r)} entries {n0}->{entries()}"
    check("c3_http_add_count_json_number_positive_control", one_qty)
    WHY = f"TEST F4G limits with a JSON boolean for run {TAG}"
    for p, c, key in ((True, 1, "pieces_true"), (3, True, "percent_true"), (3, False, "percent_false")):
        def bool_limit(p=p, c=c, key=key):
            REASON_N[0] += 1
            out = raises(lambda: as_user(OWNER, lambda: S.set_limits(p, c, f"{WHY} {key} {REASON_N[0]}")), "BAD_PAYLOAD")
            frappe.db.rollback()
            return out[0] and S.limits() == (3, 1.0), f"{out[1]} limits now {S.limits()}"
        check(f"c3_owner_limits_json_{key}_refused", bool_limit)
    def limit_number():
        REASON_N[0] += 1
        r = as_user(OWNER, lambda: S.set_limits(3, 1, f"{WHY} numbers {REASON_N[0]}"))
        frappe.db.rollback()
        return r == {"max_pieces": 3, "max_percent": 1.0}, str(r)
    check("c3_owner_limits_numbers_positive_control", limit_number)

    # ================================================================ claim 4: two identical PARIS Permission Rules at the same moment
    site, sites_path = frappe.local.site, frappe.local.sites_path

    def race(target, action, branch):
        gate1, gate2, res = threading.Barrier(2), threading.Barrier(2), [None, None]

        def go(k):
            frappe.init(site=site, sites_path=sites_path)
            frappe.connect()
            try:
                frappe.set_user(OWNER)
                frappe.db.sql("select count(*) from `tabPARIS Permission Rule`")         # each transaction has read before the race, as a request does
                gate1.wait(60)
                d = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": target, "action": action, "decision": "Block" if k else "Ask",
                                    "branch": branch, "reason": f"TEST F4G concurrent rule {k} of run {TAG}"})
                d.insert(ignore_permissions=True)
                try:
                    gate2.wait(10)          # both inserted, neither committed (when no lock serialises them)
                except threading.BrokenBarrierError:
                    pass
                frappe.db.commit()
                res[k] = ("ok", d.name)
            except Exception as e:  # noqa: BLE001
                try:
                    frappe.db.rollback()
                except Exception:  # noqa: BLE001
                    pass
                gate2.abort()
                res[k] = ("refused", _err(e)[:160])
            finally:
                frappe.destroy()

        ts = [threading.Thread(target=go, args=(k,)) for k in (0, 1)]
        [t.start() for t in ts]
        [t.join(180) for t in ts]
        fresh()
        rows = frappe.get_all("PARIS Permission Rule", filters={"user": target, "action": action, "branch": branch or ["is", "not set"]}, pluck="name")
        tidy["rules"].extend(rows)
        return rows, res

    def race_check(i, branch):
        rows, res = race(U["mgr_b"], f"V4RACE{i}{TAG}".upper(), branch)
        loser = [x[1] for x in res if x and x[0] == "refused"]
        ok = len(rows) == 1 and len(loser) == 1 and any(w in loser[0] for w in ("DUPLICATE", "Deadlock", "Lock wait"))
        return ok, f"rows={len(rows)} results={res}"
    check("c4_two_identical_rules_at_once_one_kept_every_branch", lambda: race_check(1, None))
    check("c4_two_identical_rules_at_once_one_kept_second_round", lambda: race_check(2, None))
    check("c4_two_identical_rules_at_once_one_kept_one_branch", lambda: race_check(3, WB))
    def sequential():
        act = f"V4SEQ{TAG}".upper()
        mk = lambda: frappe.get_doc({"doctype": "PARIS Permission Rule", "user": U["mgr_b"], "action": act, "decision": "Grant", "branch": None,  # noqa: E731
                                     "reason": f"TEST F4G sequential rule of run {TAG}"}).insert(ignore_permissions=True).name
        tidy["rules"].append(as_user(OWNER, mk))
        fresh()
        out = raises(lambda: as_user(OWNER, mk), "DUPLICATE")
        frappe.db.rollback()
        return out
    check("c4_sequential_duplicate_refused_control", sequential)
    def other_branch_ok():
        act = f"V4SEQ{TAG}".upper()
        n = as_user(OWNER, lambda: frappe.get_doc({"doctype": "PARIS Permission Rule", "user": U["mgr_b"], "action": act, "decision": "Block", "branch": WB,
                                                    "reason": f"TEST F4G branch rule of run {TAG}"}).insert(ignore_permissions=True).name)
        tidy["rules"].append(n)
        fresh()
        return bool(n), n
    check("c4_same_action_other_branch_allowed_control", other_branch_ok)


def _keeper_not_counter(S, U, K, branch, note=""):
    """The keeper has no branch on this site (no PARIS Stock Keeper row, D-075 not merged; a keeper cannot be on a POS Profile): the manager of
    `branch` cannot name him as a counter there, while he can name himself (control)."""
    ok, detail = refused(lambda: as_user(U["mgr_a"], lambda: S.open_count(branch, json.dumps([U["mgr_a"], K]))), "STK_NOT_A_COUNTER")
    frappe.db.rollback()
    return ok, f"{note} {detail}".strip()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f4g_runtime", "exec"), {"__name__": "__paris_f4g__"})

print("INFO paris_f4g end of script", flush=True)
