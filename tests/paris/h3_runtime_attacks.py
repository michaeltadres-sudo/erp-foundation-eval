"""H3 (D-112, pre-pilot hardening): offline end-to-end over REAL HTTP, proven or disproven on a real site (paris-features runs this file in
`bench --site frontend console`; fake data only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error
prints a FAIL line, never a traceback). Review: docs/reviews/H3.md.

Story: two branches (branch A with two tills on one warehouse, branch B with one till) sell while offline, with skewed device clocks and
overlapping stock (the two tills of branch A both sold the last pieces of one item). Then they reconnect: the devices sync at the same moment,
one device sends its batch twice in two sessions, another loses its connection in the middle of the sync and sends again. After the sync the
tills return and exchange offline sales (online, the only way the server allows), and close their shifts. Risks checked:
 R1 no duplicate invoice (client_uuid idempotency) through resends, two sessions, a lost connection, the online route and another branch
 R2 no lost sale: every offline sale is posted, or kept as a review draft with an open PARIS Sync Issue holding its whole payload
 R3 skewed device clocks: a plausible time is posted, an impossible one goes to review (never posted into the wrong shift or day)
 R4 overlapping stock: the last pieces are sold once; the other sale goes to review as a stock conflict; stock never goes negative
 R5 GL and stock ledger balanced: every voucher, the company, every bin equals its ledger and the expected quantity
 R6 returns and exchanges linked to the right originals; a review draft and another branch's sale cannot be returned
 R7 conflicts flagged to the owner: every sync issue reaches the owner (desk alert and his daily exceptions report); branch managers see
    their own branch's issues only
 D-115 the device sends its own clock with each sale at sync (device_now): a gap to the server's clock beyond the tolerance (PARIS Settings,
    default 5 minutes, owner only) keeps the sale for review (Timestamp), with one owner alert like every sync issue; an honest late sync with
    a right clock is posted; a missing or garbage clock is kept for review, never a crash; the online route cannot skip the rule
 R8 shift totals right: each till's closing counts exactly its own posted invoices, the expected cash equals an independent sum, and a sale
    synced after its shift closed goes to review instead of into the next shift
Real HTTP: logs in with each test user's password at /api/method/login on the site's own gunicorn (127.0.0.1:8000, else backend:8000 /
frontend:8080) as in V25 (f25g_runtime_attacks.py); every before_request guard, has_permission hook and query condition runs. Every refusal
check has a positive control. Data are committed before each HTTP call."""
SRC = r'''
import json
import secrets
import threading
import time
import uuid as _uuid
from datetime import timedelta

import frappe
import requests
from frappe.utils import add_days, flt, get_datetime, getdate, now_datetime, nowdate

SYS = "paris_h3"
SI = "Sales Invoice"
ISSUE = "PARIS Sync Issue"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
BASE = None
API = "/api/method/paris_erp.api.pos."


def _out(name, ok, detail=""):
    detail = str(detail).replace("Traceback", "Trace-back")       # the CI job counts that word as a script error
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


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def fresh():
    frappe.db.commit()


def ts(d):
    return str(d)[:19]


def make_user(key, roles):
    email = f"h3.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"H3 {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"H3 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST H3 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST H3 offline till {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group, price, since):
    code = f"TEST-H3-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 40}).insert(ignore_permissions=True)
    ip = frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": price}).insert(ignore_permissions=True)
    # the TEST item is priced since before the shift opened (fixture): an offline sale made early in the shift has a known price
    frappe.db.sql("update `tabItem Price` set creation = %s, valid_from = null where name = %s", (since, ip.name))
    return code, ip.name


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 40} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def open_shift(user, profile, start):
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": start, "posting_date": nowdate(), "company": COMPANY,
                         "pos_profile": profile, "user": user, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    return op.name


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
    def __init__(self, user):
        self.user = user
        self.s = requests.Session()
        self.s.headers.update({"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site, "Accept": "application/json"})
        r = self.s.post(BASE + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        self.login = r.status_code

    def get(self, path, **params):
        return self.s.get(BASE + path, params={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params.items()}, timeout=180)

    def post(self, path, _timeout=240, **data):
        if path.endswith("sync_offline") and isinstance(data.get("batch"), list):
            data["batch"] = _stamp(data["batch"])
        return self.s.post(BASE + path, data={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in data.items()}, timeout=_timeout)

    def put(self, path, **data):
        return self.s.put(BASE + path, json=data, timeout=180)

    def me(self):
        try:
            return self.get("/api/method/frappe.auth.get_logged_user").json().get("message")
        except Exception:  # noqa: BLE001
            return None


def _short(r):
    return f"{r.status_code} {(r.text or '')[:200]}".replace("\n", " ")


def _msg(r):
    try:
        j = r.json()
    except ValueError:
        return None
    return j.get("message", j.get("data"))


# ---------------------------------------------------------------- the offline devices
# D-115 (owner decision 15 Dec 2026): the POS screen sends its own clock (device_now) with each sale every time it syncs, and the
# server sends a sale to review when that clock is far from its own. Changed test (D-072): every sync this file sends now carries
# device_now, stamped at the moment of sending, as the updated screen does (paris_pos.js syncNow); before D-115 nothing was
# stamped. Every earlier expectation is unchanged: a device's clock is right (offset 0) unless CLOCK says otherwise for a sale.
CLOCK = {}        # client_uuid -> the device clock's offset from the server's in seconds when it sends, or ("raw", value) / ("absent",)


def _stamp(batch):
    out = []
    for e in batch:
        if not isinstance(e, dict):
            out.append(e)
            continue
        e = dict(e)
        c = CLOCK.get(e.get("client_uuid"), 0)
        if isinstance(c, tuple):
            if c[0] == "absent":
                e.pop("device_now", None)
            else:
                e["device_now"] = c[1]
        else:
            e["device_now"] = ts(now_datetime() + timedelta(seconds=c))
        out.append(e)
    return out


SALES = {}        # key -> {"till", "entry", "expect"}
TILL = {}         # till -> {"profile", "user", "warehouse"}
FINAL = {}        # uuid -> last final result of the sync
SENT = []         # every raw first-round sync answer (status codes, statuses) for the evidence


def sale(key, till, lines, paid, when="now", expect="created", **extra):
    t = TILL[till]
    e = {"client_uuid": str(_uuid.uuid4()), "pos_profile": t["profile"], "offline": 1,
         "items": [{"item_code": i, "qty": q, "price": p} for i, q, p in lines],
         "payments": [{"mode_of_payment": "Cash", "amount": paid}] if paid else []}
    if when is not None:
        e["offline_created_at"] = ts(now_datetime()) if when == "now" else when
    e.update(extra)
    SALES[key] = {"till": till, "entry": e, "expect": expect, "lines": lines, "paid": paid}
    return e


def batch_of(till, keys=None):
    return [SALES[k]["entry"] for k in SALES if SALES[k]["till"] == till and (keys is None or k in keys)]


def settle(web, entries, first=None, rounds=15):
    """What a device does: send what is not final yet, again, until every entry has a final answer (created / duplicate / review / refused).
    A 'retry' answer, an error answer or a lost connection means: send it again."""
    pending = {e["client_uuid"]: e for e in entries}
    log = []
    if first is not None:
        log.append(first)
    for n in range(rounds):
        if not pending:
            break
        try:
            r = web.post(API + "sync_offline", batch=list(pending.values()))
        except Exception as ex:  # noqa: BLE001
            log.append(f"lost:{type(ex).__name__}")
            time.sleep(1)
            continue
        if r.status_code != 200:
            log.append(f"http{r.status_code}:{(r.text or '')[:120]}")
            time.sleep(1)
            continue
        for res in (_msg(r) or {}).get("results", []):
            u = res.get("client_uuid")
            log.append(res.get("status"))
            if res.get("status") in ("created", "duplicate", "review", "refused") and u in pending:
                FINAL[u] = res
                pending.pop(u, None)
        if pending:
            time.sleep(1)
    return pending, log


def first_answer(r):
    if isinstance(r, Exception):
        return f"lost:{type(r).__name__}"
    if r is None:
        return "none"
    if r.status_code != 200:
        return f"http{r.status_code}"
    return ",".join(sorted({x.get("status") for x in (_msg(r) or {}).get("results", [])}))


def sis(u):
    return frappe.get_all(SI, filters={"paris_client_uuid": u}, fields=["name", "docstatus", "is_created_using_pos", "pos_profile", "grand_total",
                                                                         "rounded_total", "paid_amount", "outstanding_amount", "posting_date"])


def issues_of(u):
    return frappe.get_all(ISSUE, filters={"client_uuid": u}, fields=["name", "issue_type", "status", "sales_invoice", "payload", "details", "pos_profile"])


def gl_rows(voucher):
    return frappe.db.sql("select coalesce(sum(debit), 0), coalesce(sum(credit), 0), count(*) from `tabGL Entry` where voucher_no = %s and is_cancelled = 0",
                         (voucher,))[0]


def sle_rows(voucher):
    return frappe.db.sql("select item_code, warehouse, actual_qty from `tabStock Ledger Entry` where voucher_no = %s and is_cancelled = 0", (voucher,), as_dict=True)


def run():
    global BASE
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console prompt hides the first printed line: never a CHECK line
    t = now_datetime()
    if t.hour == 23 and t.minute >= 50:
        # the scenario's device times (up to 4 minutes ahead) and the late syncs must stay on one site day: start after midnight
        time.sleep(max(0, (get_datetime(str(add_days(getdate(t), 1)) + " 00:00:20") - t).total_seconds()))
    T0 = now_datetime()
    start = max(T0 - timedelta(hours=1), get_datetime(nowdate() + " 00:00:01"))
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST H3 walk-in {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                             "territory": base.territory}).insert(ignore_permissions=True).name
    WA, WB = make_warehouse("WA"), make_warehouse("WB")
    U = {"ca1": make_user("ca1", ["PARIS Cashier"]), "ca2": make_user("ca2", ["PARIS Cashier"]), "cb": make_user("cb", ["PARIS Cashier"]),
         "mgr_a": make_user("mgra", ["PARIS Cashier", "PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Cashier", "PARIS Branch Manager"]),
         "acc": make_user("acc", ["Accounts Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    PA1 = make_profile("A1", WA, [U["ca1"], U["mgr_a"]], walkin)
    PA2 = make_profile("A2", WA, [U["ca2"]], walkin)
    PB = make_profile("B", WB, [U["cb"], U["mgr_b"]], walkin)
    TILL.update({"A1": {"profile": PA1, "user": U["ca1"], "warehouse": WA}, "A2": {"profile": PA2, "user": U["ca2"], "warehouse": WA},
                 "B": {"profile": PB, "user": U["cb"], "warehouse": WB}})
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    since = ts(start - timedelta(minutes=10))
    I1, _p1 = make_item("I1", group, 100, since)
    I2S, _p2 = make_item("I2S", group, 200, since)
    I2M, _p3 = make_item("I2M", group, 200, since)
    I3, _p4 = make_item("I3", group, 50, since)
    I4, P4 = make_item("I4", group, 100, since)
    I5, _p5 = make_item("I5", group, 70, since)
    I6, _p6 = make_item("I6", group, 80, since)
    ITEMS = [I1, I2S, I2M, I3, I4, I5, I6]
    RECEIVED = {(I1, WA): 20, (I2S, WA): 5, (I2M, WA): 5, (I3, WA): 3, (I4, WA): 5, (I5, WA): 10, (I6, WA): 10, (I1, WB): 10, (I3, WB): 1}
    receive(WA, [(I1, 20), (I2S, 5), (I2M, 5), (I3, 3), (I4, 5), (I5, 10), (I6, 10)])
    receive(WB, [(I1, 10), (I3, 1)])
    SH = {"A1": open_shift(U["ca1"], PA1, ts(start)), "A2": open_shift(U["ca2"], PA2, ts(start)), "B": open_shift(U["cb"], PB, ts(start))}
    fresh()
    _info(f"branch A={WA} (tills {PA1}, {PA2}) branch B={WB} ({PB}) shift start {ts(start)} server now {ts(now_datetime())}")
    time.sleep(1.2)
    # ---------------------------------------------------------------- the devices sell offline (their clocks are what they send)
    now = now_datetime()
    sale("a1_sale", "A1", [(I1, 2, 100)], 200)
    sale("a1_exch_orig", "A1", [(I2S, 1, 200)], 200)
    sale("a1_overlap", "A1", [(I3, 2, 50)], 100, expect="overlap")
    sale("a1_behind_ok", "A1", [(I1, 1, 100)], 100, when=ts(now - timedelta(minutes=20)) if now - timedelta(minutes=20) >= start else ts(now))
    sale("a1_ahead_ok", "A1", [(I1, 1, 100)], 100, when=ts(now + timedelta(minutes=4)))
    sale("a1_ahead_bad", "A1", [(I1, 1, 100)], 100, when=ts(now + timedelta(minutes=20)), expect="Timestamp")
    sale("a1_behind_bad", "A1", [(I1, 1, 100)], 100, when=ts(now - timedelta(hours=3)), expect="Session")
    sale("a1_dayold", "A1", [(I1, 1, 100)], 100, when=ts(now - timedelta(days=1)), expect="Session")
    sale("a1_notime", "A1", [(I1, 1, 100)], 100, when=None, expect="Timestamp")
    sale("a1_offline_return", "A1", [(I1, -1, 100)], -100, expect="any_review")
    sale("a1_offline_exchange", "A1", [(I2S, -1, 200), (I2M, 1, 200)], 0, expect="any_review")
    sale("a2_overlap", "A2", [(I3, 2, 50)], 100, expect="overlap")
    sale("a2_sale", "A2", [(I1, 1, 100)], 100)
    # the price of I4 changes during the shift: a sale made before the change is charged the old price, one made after it the new one
    sale("a1_oldprice", "A1", [(I4, 1, 100)], 100)
    time.sleep(1.2)
    ipd = frappe.get_doc("Item Price", P4)
    ipd.price_list_rate = 130
    ipd.save(ignore_permissions=True)
    ch_at = now_datetime()
    time.sleep(1.2)
    sale("a2_newprice", "A2", [(I4, 1, 130)], 130, when=ts(now_datetime() + timedelta(seconds=2)))
    # D-115: the device clock at the moment of sending (CLOCK) against the server's clock when the sync arrives. A sale made after the
    # price change on a device whose clock was set back 10 minutes carries a time before the change (the old price): to review. The same
    # sale time from a device whose clock is right is an honest late sync of a sale made 10 minutes ago: posted at the price of its time.
    now2 = now_datetime()
    back10 = now2 - timedelta(minutes=10)
    CLOCK[sale("d115_back_old_price", "A1", [(I4, 1, 100)], 100, when=ts(back10), expect="Timestamp")["client_uuid"]] = -600
    ctl_when = back10 if back10 >= start else now2
    sale("d115_back_control", "A1", [(I4, 1, 100 if ctl_when < ch_at else 130)], 100 if ctl_when < ch_at else 130, when=ts(ctl_when))
    # a device 10 minutes fast: a sale made 30 minutes ago carries "20 minutes ago" (10 minutes later than the truth): to review
    CLOCK[sale("d115_forward_old_sale", "A1", [(I1, 1, 100)], 100, when=ts(now2 - timedelta(minutes=20)), expect="Timestamp")["client_uuid"]] = 600
    # a device 2 hours fast: the sale's own time is in the future too
    CLOCK[sale("d115_forward_2h", "A1", [(I1, 1, 100)], 100, when=ts(now2 + timedelta(hours=2) - timedelta(minutes=1)), expect="Timestamp")["client_uuid"]] = 7200
    # the device's clock ran backwards between the sale and the sync (4.5 min slow now, the sale stamped 4 min ahead of the server)
    CLOCK[sale("d115_backwards", "A1", [(I1, 1, 100)], 100, when=ts(now2 + timedelta(minutes=4)), expect="Timestamp")["client_uuid"]] = -270
    # positive controls: a clock 2 minutes slow (inside the 5-minute default), and an honest late sync of a sale made 40 minutes ago
    w5 = now2 - timedelta(minutes=5)
    CLOCK[sale("d115_small_skew_control", "A1", [(I1, 1, 100)], 100, when=ts(w5 if w5 >= start else now2))["client_uuid"]] = -120
    w40 = now2 - timedelta(minutes=40)
    sale("d115_late_honest_control", "A1", [(I1, 1, 100)], 100, when=ts(w40 if w40 >= start else now2))
    sale("b_sale", "B", [(I1, 3, 100)], 300)
    sale("b_last", "B", [(I3, 1, 50)], 50)
    sale("b_over", "B", [(I3, 1, 50)], 50, expect="Stock")
    phone = "010" + "".join(secrets.choice("0123456789") for _ in range(8))
    sale("b_credit", "B", [(I1, 1, 100)], 0, expect="credit", customer_name=f"TEST H3 credit {TAG}", customer_phone=phone,
         payments=[{"mode_of_payment": "Cash", "amount": 0}])     # as the POS screen sends a sale with nothing paid (paris_pos.js buildPayload)
    fresh()
    BASE = _find_base()
    check("setup_real_http_server_reachable", lambda: (BASE is not None, f"base={BASE}"))
    if BASE is None:
        return
    had_owner = OW.owner_account()
    if not had_owner:
        frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    fresh()
    try:
        _main(U, OW, WA, WB, PA1, PA2, PB, SH, ITEMS, RECEIVED, I1, I2S, I2M, I3, I4, had_owner, T0, I5, I6)
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        fresh()


TOL_FIELD = "offline_clock_tolerance_minutes"
D115 = {}         # evidence of the D-115 phase


def _tolerance_stored():
    """The stored value read from the table itself (no cache of this console's connection), as an int when it is one."""
    r = frappe.db.sql("select value from `tabSingles` where doctype = 'PARIS Settings' and field = %s", (TOL_FIELD,))
    v = r[0][0] if r else None
    try:
        return int(float(v)) if v not in (None, "") else None
    except (TypeError, ValueError):
        return v


def _set_tolerance(OWN, value, why):
    """The owner changes the tolerance over HTTP with a fresh reason (the positive control of the refusals); without an owner session
    (a site that already had its owner) the test sets the stored value directly."""
    if OWN is not None:
        r = OWN.put("/api/resource/PARIS Settings/PARIS Settings", **{TOL_FIELD: value,
                                                                     "limit_change_reason": f"TEST H3 D-115 {why} run {TAG} {secrets.token_hex(2)}"})
        fresh()
        return r
    try:
        frappe.db.set_single_value("PARIS Settings", TOL_FIELD, value)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
    fresh()
    return None


def _d115_phase(W, OWN, I1):
    """D-115 with A1's shift open: (1) a batch holding only sales whose device clock is missing or garbage gets an answer (HTTP 200, each
    kept for review), never a crash; (2) the tolerance is a setting only the owner changes (with a reason, logged): a cashier and an
    accountant are refused; (3) at 1 minute a 2-minute gap goes to review and a 30-second gap is posted; back at the default (5 minutes)
    a 2-minute gap is posted again."""
    left = {}
    g = []
    for key, val in (("d115_missing", ("absent",)), ("d115_garbage_text", ("raw", "around noon")), ("d115_garbage_number", ("raw", 1734270000000)),
                     ("d115_garbage_object", ("raw", {"t": ts(now_datetime())})), ("d115_garbage_null", ("raw", None)),
                     ("d115_garbage_bad_date", ("raw", "2026-13-45 99:99:99")), ("d115_garbage_empty", ("raw", ""))):
        e = sale(key, "A1", [(I1, 1, 100)], 100, expect="Timestamp")
        CLOCK[e["client_uuid"]] = val
        g.append(e)
    try:
        r = W["ca1"].post(API + "sync_offline", batch=g)
        D115["garbage_first"] = (r.status_code, [(x.get("status"), x.get("code")) for x in (_msg(r) or {}).get("results", [])] if r.status_code == 200 else _short(r))
    except Exception as ex:  # noqa: BLE001
        D115["garbage_first"] = (None, f"lost:{type(ex).__name__}")
    p, _log = settle(W["ca1"], g)
    left.update(p)
    # (2) who may change the tolerance
    D115["before"] = _tolerance_stored()
    D115["cashier_put"] = W["ca1"].put("/api/resource/PARIS Settings/PARIS Settings", **{TOL_FIELD: 1000, "limit_change_reason": f"TEST H3 cashier {TAG}"})
    fresh()
    D115["after_cashier"] = _tolerance_stored()
    D115["acc_put"] = W["acc"].put("/api/resource/PARIS Settings/PARIS Settings", **{TOL_FIELD: 1000, "limit_change_reason": f"TEST H3 accountant {TAG}"})
    fresh()
    D115["after_acc"] = _tolerance_stored()
    D115["logs_before"] = frappe.db.count("PARIS Audit Log", {"event": "limit_change", "reference_doctype": "PARIS Settings"})
    D115["owner_put"] = _set_tolerance(OWN, 1, "owner sets the device clock tolerance to 1 minute to test the setting")
    D115["at_one"] = _tolerance_stored()
    D115["logs_after"] = frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "reference_doctype": "PARIS Settings"},
                                        fields=["name", "details"], order_by="creation desc", limit=1)
    over = sale("d115_tol1_gap_2min", "A1", [(I1, 1, 100)], 100, expect="Timestamp")
    CLOCK[over["client_uuid"]] = -120
    within = sale("d115_tol1_gap_30s_control", "A1", [(I1, 1, 100)], 100)
    CLOCK[within["client_uuid"]] = -30
    p, _log = settle(W["ca1"], [over, within])
    left.update(p)
    D115["restore_put"] = _set_tolerance(OWN, D115["before"] if isinstance(D115["before"], int) and D115["before"] > 0 else 5,
                                         "owner puts the device clock tolerance back after the test")
    D115["restored"] = _tolerance_stored()
    back = sale("d115_default_gap_2min_control", "A1", [(I1, 1, 100)], 100)
    CLOCK[back["client_uuid"]] = -120
    p, _log = settle(W["ca1"], [back])
    left.update(p)
    return left


def _main(U, OW, WA, WB, PA1, PA2, PB, SH, ITEMS, RECEIVED, I1, I2S, I2M, I3, I4, had_owner, T0, I5, I6):
    owner = OW.owner_account()
    owner_http = not had_owner
    W = {k: Web(U[k]) for k in ("ca1", "ca2", "cb", "mgr_a", "mgr_b", "acc")}
    W["ca2b"] = Web(U["ca2"])                    # the same device's second session (it sends the same batch again at once)
    for k, w in W.items():
        check(f"http_{k}_logged_in_positive_control", lambda w=w: (w.login == 200 and w.me() == w.user, f"login {w.login}"))
    OWN = Web(owner) if owner_http else None
    # ---------------------------------------------------------------- reconnect: A1, A2 (twice, two sessions) sync at the same moment
    gate, res = threading.Barrier(3), [None, None, None]
    jobs = [(W["ca1"], batch_of("A1")), (W["ca2"], batch_of("A2")), (W["ca2b"], batch_of("A2"))]
    def go(k):
        w, b = jobs[k]
        gate.wait()
        try:
            res[k] = w.post(API + "sync_offline", batch=b)
        except Exception as ex:  # noqa: BLE001
            res[k] = ex
    ts_ = [threading.Thread(target=go, args=(k,)) for k in range(3)]
    [t.start() for t in ts_]
    [t.join(400) for t in ts_]
    firsts = [first_answer(r) for r in res]
    left_a1, log_a1 = settle(W["ca1"], batch_of("A1"), first=firsts[0])
    left_a2, log_a2 = settle(W["ca2"], batch_of("A2"), first=firsts[1:])
    _info(f"A first answers {firsts}; A1 rounds {log_a1[:30]}; A2 rounds {log_a2[:30]}")
    # ---------------------------------------------------------------- B loses its connection in the middle of the sync, then sends again
    lost = None
    try:
        W["cb"].post(API + "sync_offline", _timeout=0.3, batch=batch_of("B"))
        lost = "answered before the cut"
    except Exception as ex:  # noqa: BLE001
        lost = f"cut: {type(ex).__name__}"
    left_b, log_b = settle(W["cb"], batch_of("B"), first=lost)
    _info(f"B: {lost}; rounds {log_b[:30]}")
    # the B device later sends an entry carrying the uuid A1's sale was synced with (a reused / colliding uuid)
    collide = dict(SALES["b_sale"]["entry"], client_uuid=SALES["a1_sale"]["entry"]["client_uuid"])
    rc = W["cb"].post(API + "sync_offline", batch=[collide])
    # two tills of one branch reconnect at the same moment with batches that hold the same two items in the opposite order
    # (the classic lock-order crossing): every sale a device was told is created must really be there
    crossed_said, crossed_log = [], []
    for n in range(3):
        xa = [sale(f"x{n}_a1_i5", "A1", [(I5, 1, 70)], 70), sale(f"x{n}_a1_i6", "A1", [(I6, 1, 80)], 80)]
        xb = [sale(f"x{n}_a2_i6", "A2", [(I6, 1, 80)], 80), sale(f"x{n}_a2_i5", "A2", [(I5, 1, 70)], 70)]
        gate, xr = threading.Barrier(2), [None, None]
        def gx(k, w, b):
            gate.wait()
            try:
                xr[k] = w.post(API + "sync_offline", batch=b)
            except Exception as ex:  # noqa: BLE001
                xr[k] = ex
        th = [threading.Thread(target=gx, args=(0, W["ca1"], xa)), threading.Thread(target=gx, args=(1, W["ca2"], xb))]
        [t.start() for t in th]
        [t.join(300) for t in th]
        for r in xr:
            crossed_log.append(first_answer(r))
            if r is not None and not isinstance(r, Exception) and r.status_code == 200:
                crossed_said += [x for x in (_msg(r) or {}).get("results", []) if x.get("status") in ("created", "duplicate")]
        settle(W["ca1"], xa)
        settle(W["ca2"], xb)
    d115_left = _d115_phase(W, OWN, I1)
    fresh()
    check("d115_phase_every_entry_has_a_final_answer", lambda: (not d115_left, f"left {len(d115_left)}"))
    check("sync_every_entry_has_a_final_answer", lambda: (not left_a1 and not left_a2 and not left_b, f"left A1 {len(left_a1)} A2 {len(left_a2)} B {len(left_b)}"))
    status = {k: (FINAL.get(v["entry"]["client_uuid"]) or {}).get("status") for k, v in SALES.items()}
    _info("final statuses " + json.dumps(status))
    # what the server holds (not what it answered): the submitted invoice of each uuid, else its draft
    inv, posted = {}, set()
    for k, v in SALES.items():
        rows = sis(v["entry"]["client_uuid"])
        sub = [r.name for r in rows if r.docstatus == 1]
        inv[k] = sub[0] if sub else (rows[0].name if rows else (FINAL.get(v["entry"]["client_uuid"]) or {}).get("invoice"))
        if sub:
            posted.add(k)
    def answers_true():
        bad = []
        for k, v in SALES.items():
            f = FINAL.get(v["entry"]["client_uuid"]) or {}
            said_posted = f.get("status") in ("created", "duplicate")
            if said_posted != (k in posted) or (said_posted and f.get("invoice") != inv[k]):
                bad.append((k, f.get("status"), f.get("invoice"), inv[k], k in posted))
        return not bad, f"device answers that differ from the server's state: {bad}"
    check("r2_device_answer_matches_the_server_state", answers_true)
    winner = [k for k in ("a1_overlap", "a2_overlap") if k in posted]
    def crossed():
        gone = [x for x in crossed_said if frappe.db.get_value(SI, {"paris_client_uuid": x.get("client_uuid"), "docstatus": 1}, "name") != x.get("invoice")]
        keys = [k for k in SALES if k.startswith("x")]
        notposted = [k for k in keys if k not in posted]
        return not gone and not notposted, f"first answers {crossed_log}; told created but not there {gone[:3]}; not posted after resend {notposted}"
    check("r2_crossed_batches_same_moment_every_answered_sale_is_there", crossed)
    # ---------------------------------------------------------------- R1 no duplicate invoice
    def one_per_uuid():
        bad = {k: len(sis(v["entry"]["client_uuid"])) for k, v in SALES.items() if len(sis(v["entry"]["client_uuid"])) > 1}
        return not bad, f"uuids with more than one invoice: {bad}"
    check("r1_one_invoice_per_client_uuid_after_concurrent_double_and_cut_syncs", one_per_uuid)
    check("r1_unique_index_on_client_uuid", lambda: (bool(frappe.db.sql("show index from `tabSales Invoice` where Column_name = 'paris_client_uuid' and Non_unique = 0")), ""))
    def a2_twice():
        n = {k: len(sis(SALES[k]["entry"]["client_uuid"])) for k in SALES if SALES[k]["till"] == "A2"}
        return all(x == 1 for x in n.values()), f"A2 batch sent by two sessions at once: invoices per uuid {n}; first answers {firsts[1:]}"
    check("r1_same_batch_two_sessions_same_moment_one_invoice_each", a2_twice)
    def b_cut():
        n = {k: len(sis(SALES[k]["entry"]["client_uuid"])) for k in SALES if SALES[k]["till"] == "B"}
        return all(x == 1 for x in n.values()) and lost.startswith("cut"), f"{lost}; invoices per uuid {n}"
    check("r1_connection_lost_mid_sync_then_resent_one_invoice_each", b_cut)
    def collide_refused():
        res = ((_msg(rc) or {}).get("results") or [{}])[0]
        a = sis(SALES["a1_sale"]["entry"]["client_uuid"])
        return (rc.status_code == 200 and res.get("status") == "refused" and res.get("code") == "BAD_PAYLOAD" and len(a) == 1 and a[0].pos_profile == PA1
                and a[0].name == inv["a1_sale"]), f"{res} A1 invoice {[(x.name, x.pos_profile) for x in a]}"
    check("r1_uuid_of_another_branch_refused_original_untouched", collide_refused)
    check("r1_uuid_of_another_branch_positive_control_b_sale_posted", lambda: ("b_sale" in posted, str(status.get("b_sale"))))
    def online_dup():
        p = dict(SALES["a2_sale"]["entry"], offline=0)
        p.pop("offline_created_at", None)
        r = W["ca2"].post(API + "submit_invoice", payload=p)
        m = _msg(r) or {}
        return r.status_code == 200 and m.get("status") == "duplicate" and m.get("invoice") == inv["a2_sale"] and len(sis(p["client_uuid"])) == 1, _short(r)
    check("r1_online_submit_of_a_synced_uuid_answers_duplicate", online_dup)
    # ---------------------------------------------------------------- R2 nothing lost
    def accounted():
        bad = []
        for k, v in SALES.items():
            u = v["entry"]["client_uuid"]
            rows, iss = sis(u), issues_of(u)
            ok = (len(rows) == 1 and rows[0].docstatus == 1) or (iss and all(json.loads(i.payload or "{}").get("client_uuid") == u for i in iss)
                                                                   and any(i.status == "Open" for i in iss))
            if not ok:
                bad.append((k, [(r.name, r.docstatus) for r in rows], [i.issue_type for i in iss]))
        return not bad, f"{len(SALES)} offline sales; not accounted: {bad}"
    check("r2_every_offline_sale_posted_or_kept_with_an_open_issue_and_payload", accounted)
    def review_payload():
        bad = []
        for k, v in SALES.items():
            if status[k] != "review":
                continue
            e = v["entry"]
            iss = issues_of(e["client_uuid"])
            pl = json.loads(iss[0].payload or "{}") if iss else {}
            if not iss or pl.get("items") != e["items"] or pl.get("payments") != e["payments"] or pl.get("offline_created_at") != e.get("offline_created_at"):
                bad.append(k)
        return not bad, f"review entries whose issue lacks the device's payload: {bad}"
    check("r2_review_issue_keeps_the_whole_device_payload", review_payload)
    def drafts_outside():
        bad = []
        for k in SALES:
            if status[k] != "review":
                continue
            for r in sis(SALES[k]["entry"]["client_uuid"]):
                if r.docstatus != 0 or r.is_created_using_pos or gl_rows(r.name)[2] or sle_rows(r.name):
                    bad.append((k, r.name, r.docstatus))
        return not bad, f"review drafts posted / in a shift / with ledger rows: {bad}"
    check("r2_review_drafts_outside_the_ledgers_and_shifts", drafts_outside)
    def no_false_issue():
        bad = []
        for k in posted:
            for i in issues_of(SALES[k]["entry"]["client_uuid"]):
                if i.issue_type != "credit_limit_exceeded":
                    bad.append((k, i.name, i.issue_type))
        return not bad, f"posted sales that also carry a conflict issue: {bad}"
    check("r2_no_conflict_issue_on_a_posted_sale", no_false_issue)
    # ---------------------------------------------------------------- R3 skewed clocks
    for k, want in (("a1_behind_ok", "created"), ("a1_ahead_ok", "created")):
        check(f"r3_{k}_posted", lambda k=k: (k in posted, f"{status[k]} at {SALES[k]['entry'].get('offline_created_at')}"))
    for k in ("a1_ahead_bad", "a1_notime", "a1_behind_bad", "a1_dayold"):
        want = SALES[k]["expect"]
        check(f"r3_{k}_to_review_as_{want.lower()}", lambda k=k, want=want: (
            status[k] == "review" and k not in posted and any(i.issue_type == want for i in issues_of(SALES[k]["entry"]["client_uuid"])),
            f"{status[k]} {(FINAL.get(SALES[k]['entry']['client_uuid']) or {}).get('code')} {[i.issue_type for i in issues_of(SALES[k]['entry']['client_uuid'])]}"))
    def price_history():
        a = frappe.get_doc(SI, inv["a1_oldprice"]) if "a1_oldprice" in posted else None
        b = frappe.get_doc(SI, inv["a2_newprice"]) if "a2_newprice" in posted else None
        return (a is not None and b is not None and abs(flt(a.items[0].price_list_rate) - 100) < 0.01 and abs(flt(b.items[0].price_list_rate) - 130) < 0.01,
                f"before the change {a.items[0].price_list_rate if a else status['a1_oldprice']} after {b.items[0].price_list_rate if b else status['a2_newprice']}")
    check("r3_price_at_the_device_time_before_and_after_a_price_change", price_history)
    # ---------------------------------------------------------------- D-115 device clock against the server clock at sync
    def code_of(k):
        return (FINAL.get(SALES[k]["entry"]["client_uuid"]) or {}).get("code")
    def to_review(k, codes):
        u = SALES[k]["entry"]["client_uuid"]
        iss = issues_of(u)
        return (status.get(k) == "review" and k not in posted and code_of(k) in codes and any(i.issue_type == "Timestamp" for i in iss)
                and not frappe.get_all(SI, filters={"paris_client_uuid": u, "docstatus": 1}),
                f"{status.get(k)} {code_of(k)} issues {[(i.issue_type, json.loads(i.details or '{}').get('code')) for i in iss]} "
                f"msg {[(i.name and frappe.db.get_value(ISSUE, i.name, 'message') or '')[:140] for i in iss][:1]}")
    SKEW = ("DEVICE_CLOCK_SKEW",)
    check("d115_clock_set_back_10_min_after_a_price_change_to_review", lambda: to_review("d115_back_old_price", SKEW))
    def back_control():
        k = "d115_back_control"
        d = frappe.get_doc(SI, inv[k]) if k in posted else None
        want = SALES[k]["lines"][0][2]
        return d is not None and abs(flt(d.items[0].price_list_rate) - want) < 0.01, f"{status.get(k)} {code_of(k)} price {d.items[0].price_list_rate if d else None} want {want}"
    check("d115_same_sale_time_with_a_right_clock_posted_at_the_price_of_its_time_positive_control", back_control)
    check("d115_clock_set_forward_10_min_old_sale_to_review", lambda: to_review("d115_forward_old_sale", SKEW))
    check("d115_clock_set_forward_2h_to_review", lambda: to_review("d115_forward_2h", SKEW + ("OFFLINE_TIME",)))
    check("d115_clock_ran_backwards_since_the_sale_to_review", lambda: to_review("d115_backwards", ("DEVICE_CLOCK_BACKWARDS",)))
    check("d115_clock_2_min_slow_inside_the_default_posted_positive_control", lambda: ("d115_small_skew_control" in posted,
                                                                                       f"{status.get('d115_small_skew_control')} {code_of('d115_small_skew_control')}"))
    check("d115_honest_late_sync_40_min_with_a_right_clock_posted", lambda: ("d115_late_honest_control" in posted,
                                                                               f"{status.get('d115_late_honest_control')} {code_of('d115_late_honest_control')} "
                                                                               f"at {SALES['d115_late_honest_control']['entry'].get('offline_created_at')}"))
    GARB = [k for k in SALES if k == "d115_missing" or k.startswith("d115_garbage_")]
    def garbage_answered():
        code, res = D115.get("garbage_first", (None, None))
        return code == 200 and isinstance(res, list) and len(res) == len(GARB) and all(x[0] == "review" for x in res), f"first answer {code} {res}"
    check("d115_missing_or_garbage_clock_batch_answered_200_not_a_crash", garbage_answered)
    def garbage_review():
        bad = [(k, to_review(k, ("DEVICE_CLOCK_MISSING",))[1]) for k in GARB if not to_review(k, ("DEVICE_CLOCK_MISSING",))[0]]
        return len(GARB) == 7 and not bad, f"{len(GARB)} entries; not kept for review as Timestamp / DEVICE_CLOCK_MISSING: {bad[:3]}"
    check("d115_missing_or_garbage_clock_each_kept_for_review_as_timestamp", garbage_review)
    CLK = [k for k in SALES if k.startswith("d115_") and SALES[k]["expect"] == "Timestamp"]
    def clock_alerts():
        from paris_erp import owner as OW2
        own = OW2.owner_account()
        bad = []
        for k in CLK:
            for i in issues_of(SALES[k]["entry"]["client_uuid"]):
                n = frappe.db.count("Notification Log", {"for_user": own, "document_type": ISSUE, "document_name": i.name})
                a = frappe.db.count("PARIS Audit Log", {"event": "sync_issue", "reference_name": i.name})
                if n != 1 or a != 1:
                    bad.append((k, i.name, n, a))
        none = [k for k in CLK if not issues_of(SALES[k]["entry"]["client_uuid"])]
        return bool(own) and not bad and not none, f"{len(CLK)} clock reviews; (sale, issue, owner alerts, audit rows) not exactly one: {bad[:4]}; no issue: {none}"
    check("d115_every_clock_review_alerts_the_owner_once_like_other_sync_issues", clock_alerts)
    # the tolerance is a setting: only the owner changes it (with a fresh reason, logged); a cashier and an accountant cannot
    cp, ap = D115.get("cashier_put"), D115.get("acc_put")
    check("d115_cashier_cannot_change_the_clock_tolerance", lambda: (cp is not None and cp.status_code != 200 and D115.get("after_cashier") == D115.get("before"),
                                                                     f"{_short(cp) if cp is not None else None}; stored {D115.get('before')} -> {D115.get('after_cashier')}"))
    check("d115_accountant_cannot_change_the_clock_tolerance", lambda: (ap is not None and ap.status_code != 200 and D115.get("after_acc") == D115.get("before"),
                                                                        f"{_short(ap) if ap is not None else None}; stored {D115.get('before')} -> {D115.get('after_acc')}"))
    def default_five():
        from paris_erp.api import pos as P
        return D115.get("before") == 5 and P._clock_tolerance_seconds() == 300, f"stored {D115.get('before')} effective {P._clock_tolerance_seconds()} s"
    check("d115_default_tolerance_is_5_minutes", default_five)
    if OWN is not None:
        def owner_changes():
            r = D115.get("owner_put")
            lg = D115.get("logs_after") or []
            det = json.loads(lg[0].details or "{}") if lg else {}
            return (r is not None and r.status_code == 200 and D115.get("at_one") == 1 and TOL_FIELD in (det.get("fields") or [])
                    and (det.get("after") or {}).get(TOL_FIELD) in (1, 1.0)), f"{_short(r) if r is not None else None}; stored {D115.get('at_one')}; log {det}"
        check("d115_owner_changes_the_tolerance_with_a_reason_logged_positive_control", owner_changes)
    check("d115_tolerance_1_min_sends_a_2_min_gap_to_review", lambda: to_review("d115_tol1_gap_2min", SKEW))
    check("d115_tolerance_1_min_30s_gap_posted_positive_control", lambda: ("d115_tol1_gap_30s_control" in posted, f"{status.get('d115_tol1_gap_30s_control')} {code_of('d115_tol1_gap_30s_control')}"))
    check("d115_tolerance_back_to_default_2_min_gap_posted", lambda: ("d115_default_gap_2min_control" in posted and D115.get("restored") == 5,
                                                                       f"{status.get('d115_default_gap_2min_control')} {code_of('d115_default_gap_2min_control')} stored {D115.get('restored')}"))
    # ---------------------------------------------------------------- R4 overlapping stock
    def overlap():
        loser = [k for k in ("a1_overlap", "a2_overlap") if k not in posted]
        li = issues_of(SALES[loser[0]]["entry"]["client_uuid"]) if len(loser) == 1 else []
        return (len(winner) == 1 and len(loser) == 1 and status[loser[0]] == "review" and any(i.issue_type == "Stock" for i in li),
                f"two tills sold 2 + 2 of the last 3 offline: posted {winner}, review {loser} {[(i.issue_type, (i.details or '')[:160]) for i in li]}")
    check("r4_two_tills_last_pieces_one_posted_other_stock_review", overlap)
    def b_seq():
        bi = issues_of(SALES["b_over"]["entry"]["client_uuid"])
        return "b_last" in posted and "b_over" not in posted and any(i.issue_type == "Stock" for i in bi), f"{status['b_last']} {status['b_over']} {[i.issue_type for i in bi]}"
    check("r4_same_device_sells_the_last_piece_twice_second_to_stock_review", b_seq)
    # ---------------------------------------------------------------- R6 returns and exchanges after reconnecting
    fresh()
    def lines_of(web, profile, name):
        r = web.post(API + "find_invoice_for_return", pos_profile=profile, invoice=name)
        invs = (_msg(r) or {}).get("invoices") or []
        return invs[0]["lines"] if invs else [], r
    def ret(web, profile, name, row, qty):
        return web.post(API + "submit_return", payload={"client_uuid": str(_uuid.uuid4()), "pos_profile": profile, "original_invoice": name,
                                                         "lines": [{"row": row, "qty": qty}]})
    RET = []
    # another branch cannot return A's offline sale without the approval of its own manager (D-025 #2); A's own till can
    la, _r = lines_of(W["ca1"], PA1, inv["a1_sale"])
    row_sale = la[0]["row"] if la else None
    lb, rb = lines_of(W["cb"], PB, inv["a1_sale"])
    check("r6_other_branch_does_not_find_a_offline_sale", lambda: (rb.status_code == 200 and not lb, _short(rb)))
    rx = ret(W["cb"], PB, inv["a1_sale"], row_sale, 1)
    check("r6_other_branch_return_refused_without_approval", lambda: (rx.status_code != 200 and "BRANCH_APPROVAL_REQUIRED" in rx.text, _short(rx)))
    r1 = ret(W["ca1"], PA1, inv["a1_sale"], row_sale, 1)
    m1 = _msg(r1) or {}
    if r1.status_code == 200:
        RET.append(("A1", m1.get("return_invoice"), -100))
    check("r6_return_of_an_offline_sale_linked_to_its_original", lambda: (r1.status_code == 200 and m1.get("return_against") == inv["a1_sale"]
                                                                          and frappe.db.get_value(SI, m1.get("return_invoice"), "return_against") == inv["a1_sale"]
                                                                          and frappe.db.get_value(SI, inv["a1_sale"], "paris_client_uuid") == SALES["a1_sale"]["entry"]["client_uuid"],
                                                                          _short(r1)))
    check("r6_return_refund_back_in_cash_of_the_returning_till", lambda: (m1.get("refunds") == [{"mode": "Cash", "amount": -100.0}]
                                                                          and frappe.db.get_value(SI, m1.get("return_invoice"), "pos_profile") == PA1, str(m1.get("refunds"))))
    # the last piece of that line returned by two sessions of the till at the same moment: once only
    A1b = Web(U["ca1"])
    gate, rr = threading.Barrier(2), [None, None]
    def gr(k, w):
        gate.wait()
        rr[k] = ret(w, PA1, inv["a1_sale"], row_sale, 1)
    th = [threading.Thread(target=gr, args=(0, W["ca1"])), threading.Thread(target=gr, args=(1, A1b))]
    [t.start() for t in th]
    [t.join(240) for t in th]
    codes = [r.status_code if r is not None else None for r in rr]
    for r in rr:
        if r is not None and r.status_code == 200:
            RET.append(("A1", (_msg(r) or {}).get("return_invoice"), -100))
    fresh()
    def race_ret():
        back = frappe.db.sql("select coalesce(sum(-sii.qty), 0) from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent "
                             "where si.docstatus = 1 and si.return_against = %s", (inv["a1_sale"],))[0][0]
        loser = [r for r in rr if r is not None and r.status_code != 200]
        return codes.count(200) == 1 and loser and "RETURN_QTY" in loser[0].text and abs(flt(back) - 2) < 1e-6, f"{codes} returned {back} of 2"
    check("r6_same_line_returned_twice_at_once_only_once", race_ret)
    # an exchange: the small size of an offline sale back, the medium size sold (online, after reconnecting)
    le, _r = lines_of(W["ca1"], PA1, inv["a1_exch_orig"])
    re_ = ret(W["ca1"], PA1, inv["a1_exch_orig"], le[0]["row"] if le else None, 1)
    me = _msg(re_) or {}
    if re_.status_code == 200:
        RET.append(("A1", me.get("return_invoice"), -200))
    ns = {"client_uuid": str(_uuid.uuid4()), "pos_profile": PA1, "items": [{"item_code": I2M, "qty": 1}], "payments": [{"mode_of_payment": "Cash", "amount": 200}]}
    rn = W["ca1"].post(API + "submit_invoice", payload=ns)
    mn = _msg(rn) or {}
    if rn.status_code == 200:
        RET.append(("A1", mn.get("invoice"), 200))
    check("r6_exchange_return_linked_to_the_offline_original", lambda: (re_.status_code == 200 and me.get("return_against") == inv["a1_exch_orig"], _short(re_)))
    # D-115 attack: the online route with a sale marked offline cannot skip the clock rule (refused; a right clock posts, positive control)
    def online_marked_offline(offset):
        when = ts(max(now_datetime() - timedelta(minutes=3), get_datetime(nowdate() + " 00:00:01")))
        pl = {"client_uuid": str(_uuid.uuid4()), "pos_profile": PA1, "offline": 1, "offline_created_at": when, "device_now": ts(now_datetime() + timedelta(seconds=offset)),
              "items": [{"item_code": I1, "qty": 1}], "payments": [{"mode_of_payment": "Cash", "amount": 100}]}
        r = W["ca1"].post(API + "submit_invoice", payload=pl)
        if r.status_code == 200 and (_msg(r) or {}).get("invoice"):
            RET.append(("A1", (_msg(r) or {}).get("invoice"), 100))
        return r, pl["client_uuid"]
    ro, uo = online_marked_offline(-1800)
    check("d115_online_submit_marked_offline_with_a_clock_30_min_slow_refused", lambda: (ro.status_code != 200 and "DEVICE_CLOCK_SKEW" in ro.text
                                                                                         and not frappe.get_all(SI, filters={"paris_client_uuid": uo, "docstatus": 1}), _short(ro)))
    rk, uk = online_marked_offline(0)
    check("d115_online_submit_marked_offline_with_a_right_clock_posted_positive_control", lambda: (rk.status_code == 200 and (_msg(rk) or {}).get("status") == "created",
                                                                                                    _short(rk)))
    check("r6_exchange_new_size_sold", lambda: (rn.status_code == 200 and mn.get("status") == "created" and abs(flt(mn.get("grand_total")) - 200) < 0.01, _short(rn)))
    # a sale kept for review (draft) cannot be returned: it was never posted
    dn = inv.get("a1_ahead_bad") or (sis(SALES["a1_ahead_bad"]["entry"]["client_uuid"]) or [{}])[0].get("name")
    ld, rd = lines_of(W["ca1"], PA1, dn) if dn else ([], None)
    rdr = ret(W["ca1"], PA1, dn, "x", 1) if dn else None
    check("r6_review_draft_not_returnable", lambda: (dn is not None and rdr is not None and rdr.status_code != 200 and "BAD_PAYLOAD" in rdr.text and not ld
                                                     and not frappe.get_all(SI, filters={"return_against": dn}), f"draft {dn}: {_short(rdr) if rdr is not None else 'none'}"))
    check("r6_offline_return_and_exchange_entries_never_posted", lambda: (
        all(k not in posted and status[k] == "review" and not frappe.get_all(SI, filters={"paris_client_uuid": SALES[k]["entry"]["client_uuid"], "docstatus": 1})
            for k in ("a1_offline_return", "a1_offline_exchange")), f"{status['a1_offline_return']} {status['a1_offline_exchange']}"))
    # ---------------------------------------------------------------- R8 shift totals: A1 and A2 close at the same moment, then B
    fresh()
    def own_posted(till):
        names = {inv[k] for k in posted if SALES[k]["till"] == till}
        return names | {n for t, n, _a in RET if t == till and n}
    def expected_cash(till):
        cash = 500.0
        for k in posted:
            if SALES[k]["till"] == till:
                cash += flt(SALES[k]["paid"])
        cash += sum(a for t, _n, a in RET if t == till)
        return round(cash, 2)
    exp = {t: expected_cash(t) for t in ("A1", "A2", "B")}
    counted = {"A1": exp["A1"], "A2": exp["A2"], "B": round(exp["B"] - 10, 2)}
    gate, cr = threading.Barrier(2), {}
    def close(t, w):
        gate.wait()
        cr[t] = w.post(API + "close_shift", pos_profile=TILL[t]["profile"], counted={"Cash": counted[t]})
    th = [threading.Thread(target=close, args=("A1", W["ca1"])), threading.Thread(target=close, args=("A2", W["ca2"]))]
    [t.start() for t in th]
    [t.join(300) for t in th]
    cr["B"] = W["cb"].post(API + "close_shift", pos_profile=PB, counted={"Cash": counted["B"]})
    fresh()
    for t in ("A1", "A2", "B"):
        r = cr.get(t)
        m = (_msg(r) or {}) if r is not None else {}
        check(f"r8_{t.lower()}_shift_closed", lambda r=r: (r is not None and r.status_code == 200 and (_msg(r) or {}).get("status") == "closed",
                                                           _short(r) if r is not None else "none"))
        check(f"r8_{t.lower()}_expected_cash_equals_independent_sum", lambda m=m, t=t: (abs(flt((m.get("expected") or {}).get("Cash")) - exp[t]) < 0.01,
                                                                                         f"server {(m.get('expected') or {}).get('Cash')} independent {exp[t]}"))
        check(f"r8_{t.lower()}_difference_right", lambda m=m, t=t: (abs(flt((m.get("differences") or {}).get("Cash")) - (counted[t] - exp[t])) < 0.01,
                                                                     f"{(m.get('differences') or {}).get('Cash')} wanted {round(counted[t] - exp[t], 2)}"))
        def inv_set(m=m, t=t):
            if not m.get("closing"):
                return False, "no closing"
            got = {x.sales_invoice for x in frappe.get_doc("POS Closing Entry", m["closing"]).sales_invoices}
            want = own_posted(t)
            return got == want, f"closing has {len(got)}; missing {sorted(want - got)[:5]} extra {sorted(got - want)[:5]}"
        check(f"r8_{t.lower()}_closing_counts_exactly_its_own_posted_invoices", inv_set)
    def b_total():
        m = _msg(cr["B"]) or {}
        c = frappe.get_doc("POS Closing Entry", m["closing"]) if m.get("closing") else None
        want = sum(flt(frappe.db.get_value(SI, n, "grand_total")) for n in own_posted("B"))
        bc = FINAL.get(SALES["b_credit"]["entry"]["client_uuid"]) or {}
        return (c is not None and abs(flt(c.grand_total) - want) < 0.01 and abs(want - 450) < 0.01,
                f"closing {c.grand_total if c else None} posted {want} (300 + 50 + credit 100); credit sale {bc.get('status')} {bc.get('code')}")
    check("r8_b_closing_total_includes_the_credit_sale_cash_excludes_it", b_total)
    # a sale made during the closed shift and synced after it: never added to the next shift
    late = sale("a1_late", "A1", [(I1, 1, 100)], 100, when=ts(now_datetime() - timedelta(minutes=2)), expect="Session")
    _left, _log = settle(W["ca1"], [late])
    fresh()
    check("r8_sale_synced_after_its_shift_closed_to_review", lambda: (FINAL.get(late["client_uuid"], {}).get("status") == "review" and not
                                                                     frappe.get_all(SI, filters={"paris_client_uuid": late["client_uuid"], "docstatus": 1}),
                                                                     str(FINAL.get(late["client_uuid"]))))
    try:
        sh2 = open_shift(U["ca1"], PA1, ts(now_datetime()))
        fresh()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("r8_setup_next_shift_opened", False, _err(e))
        sh2 = None
    late2 = sale("a1_late2", "A1", [(I1, 1, 100)], 100, when=ts(now_datetime() - timedelta(minutes=3)), expect="Session")
    _left, _log = settle(W["ca1"], [late, late2])
    fresh()
    check("r8_late_sales_stay_out_of_the_next_shift", lambda: (all(FINAL.get(x["client_uuid"], {}).get("status") == "review" for x in (late, late2))
                                                               and not frappe.get_all(SI, filters={"paris_client_uuid": ["in", [late["client_uuid"], late2["client_uuid"]]],
                                                                                                   "docstatus": 1}),
                                                               f"{FINAL.get(late['client_uuid'], {}).get('status')} {FINAL.get(late2['client_uuid'], {}).get('status')}"))
    def shift2():
        r = W["mgr_a"].get(API + "shift_summary", pos_profile=PA1)
        modes = {x["mode_of_payment"]: x for x in (_msg(r) or {}).get("modes", [])}
        c = modes.get("Cash") or {}
        return r.status_code == 200 and (_msg(r) or {}).get("shift") == sh2 and abs(flt(c.get("expected_amount")) - 500) < 0.01 and not flt(c.get("invoice_payments")), _short(r)
    check("r8_next_shift_totals_hold_only_its_opening", shift2)
    # ---------------------------------------------------------------- R1 again: every device resends everything after the returns and the closings
    n_si = frappe.db.count(SI, {"paris_client_uuid": ["in", [v["entry"]["client_uuid"] for v in SALES.values()]]})
    n_is = frappe.db.count(ISSUE, {"client_uuid": ["in", [v["entry"]["client_uuid"] for v in SALES.values()]]})
    again = {}
    for till, web in (("A1", W["ca1"]), ("A2", W["ca2"]), ("B", W["cb"])):
        r = web.post(API + "sync_offline", batch=batch_of(till))
        for x in (_msg(r) or {}).get("results", []):
            again[x.get("client_uuid")] = x.get("status")
    fresh()
    def resend():
        n2 = frappe.db.count(SI, {"paris_client_uuid": ["in", [v["entry"]["client_uuid"] for v in SALES.values()]]})
        i2 = frappe.db.count(ISSUE, {"client_uuid": ["in", [v["entry"]["client_uuid"] for v in SALES.values()]]})
        bad = [k for k, v in SALES.items() if (k in posted and again.get(v["entry"]["client_uuid"]) != "duplicate")
               or (k not in posted and again.get(v["entry"]["client_uuid"]) not in ("review", "refused"))]
        return n2 == n_si and i2 == n_is and not bad, f"invoices {n_si}->{n2} issues {n_is}->{i2} wrong answers {bad}"
    check("r1_full_resend_after_returns_and_closings_changes_nothing", resend)
    # ---------------------------------------------------------------- R5 ledgers
    fresh()
    vouchers = sorted({inv[k] for k in posted} | {n for _t, n, _a in RET if n})
    def vouchers_balanced():
        bad = [(v, gl_rows(v)) for v in vouchers if abs(flt(gl_rows(v)[0]) - flt(gl_rows(v)[1])) > 0.005 or not gl_rows(v)[2]]
        return not bad, f"{len(vouchers)} posted vouchers; unbalanced or without GL: {bad[:4]}"
    check("r5_every_posted_voucher_gl_balanced", vouchers_balanced)
    def closings_balanced():
        jes = [(_msg(cr[t]) or {}).get("journal_entry") for t in cr if cr[t] is not None]
        jes = [j for j in jes if j]
        bad = [(j, gl_rows(j)) for j in jes if abs(flt(gl_rows(j)[0]) - flt(gl_rows(j)[1])) > 0.005]
        from paris_erp import cash_difference as CD
        on = CD.feature_enabled()       # default on; when the owner switched posting off, no entry is the right answer
        return not bad and (len(jes) >= 1 if on else not jes), f"posting {'on' if on else 'off'}; cash difference JEs {jes}; unbalanced {bad}"
    check("r5_cash_difference_journal_balanced", closings_balanced)
    def company_balanced():
        r = frappe.db.sql("select coalesce(sum(debit), 0) - coalesce(sum(credit), 0) from `tabGL Entry` where company = %s and is_cancelled = 0", COMPANY)[0][0]
        return abs(flt(r)) < 0.01, f"company debit - credit = {flt(r):.2f}"
    check("r5_company_books_balanced", company_balanced)
    def stock_expected():
        want = dict(RECEIVED)
        for k in posted:
            wh = TILL[SALES[k]["till"]]["warehouse"]
            for i, q, _p in SALES[k]["lines"]:
                want[(i, wh)] = want.get((i, wh), 0) - q
        for t, n, _a in RET:
            for it in frappe.get_doc(SI, n).items:
                want[(it.item_code, it.warehouse)] = want.get((it.item_code, it.warehouse), 0) - flt(it.qty)
        bad = []
        for (i, wh), q in want.items():
            binq = flt(frappe.db.get_value("Bin", {"item_code": i, "warehouse": wh}, "actual_qty"))
            sle = flt(frappe.db.sql("select coalesce(sum(actual_qty), 0) from `tabStock Ledger Entry` where item_code = %s and warehouse = %s and is_cancelled = 0",
                                    (i, wh))[0][0])
            if abs(binq - q) > 1e-6 or abs(sle - q) > 1e-6:
                bad.append((i[-8:], wh[:12], q, binq, sle))
        return not bad, f"(item, warehouse, expected, bin, ledger) differing: {bad}"
    check("r5_every_bin_equals_its_ledger_and_the_expected_quantity", stock_expected)
    def never_negative():
        r = frappe.db.sql("select count(*) from `tabStock Ledger Entry` where item_code in %s and is_cancelled = 0 and qty_after_transaction < 0", (tuple(ITEMS),))[0][0]
        return not r, f"{r} ledger rows below zero"
    check("r5_stock_never_negative", never_negative)
    check("r5_i3_in_branch_a_one_left_after_the_overlap", lambda: (abs(flt(frappe.db.get_value("Bin", {"item_code": I3, "warehouse": WA}, "actual_qty")) - 1) < 1e-6,
                                                                  str(frappe.db.get_value("Bin", {"item_code": I3, "warehouse": WA}, "actual_qty"))))
    # ---------------------------------------------------------------- R7 conflicts flagged to the owner
    uuids = [v["entry"]["client_uuid"] for v in SALES.values()]
    all_issues = frappe.get_all(ISSUE, filters={"client_uuid": ["in", uuids]}, fields=["name", "issue_type", "pos_profile", "client_uuid"])
    check("r7_setup_conflicts_exist", lambda: (len(all_issues) >= 8, f"{len(all_issues)} sync issues: {sorted({i.issue_type for i in all_issues})}"))
    check("r7_owner_designated", lambda: (bool(owner), "this run's TEST owner" if owner_http else "the site's owner"))
    def owner_alert():
        miss = [i.name for i in all_issues if not frappe.get_all("Notification Log", filters={"for_user": owner, "document_type": ISSUE, "document_name": i.name}, limit=1)]
        return not miss, f"{len(all_issues) - len(miss)} of {len(all_issues)} issues alerted to the owner's desk; missing {miss[:5]}"
    check("r7_every_sync_issue_alerts_the_owner_desk", owner_alert)
    def owner_report():
        from paris_erp import exceptions_report as X
        day = as_user(owner, lambda: X.daily_exceptions(nowdate()))
        names = {r.get("reference_name") for r in day.get("rows", []) if r.get("event") == "sync_issue"}
        miss = [i.name for i in all_issues if i.name not in names]
        return not miss, f"{len(all_issues) - len(miss)} of {len(all_issues)} issues in the owner's daily exceptions report; missing {miss[:5]}"
    check("r7_every_sync_issue_in_the_owner_daily_report", owner_report)
    def no_alert_clean():
        clean = [inv[k] for k in posted if not issues_of(SALES[k]["entry"]["client_uuid"])]
        n = frappe.db.count("Notification Log", {"for_user": owner, "document_type": ISSUE, "document_name": ["in", [i.name for i in all_issues] or ["-"]]})
        stray = frappe.db.count("Notification Log", {"for_user": owner, "document_name": ["in", clean or ["-"]]})
        return n == len(all_issues) and not stray, f"owner alerts {n} for {len(all_issues)} issues; alerts on {len(clean)} clean sales: {stray}"
    check("r7_one_alert_per_issue_none_for_clean_sales_control", no_alert_clean)
    if OWN is not None:
        def owner_http_list():
            r = OWN.get(f"/api/resource/{ISSUE}", fields=["name"], filters=[["client_uuid", "in", uuids]], limit_page_length=0)
            got = {x["name"] for x in (_msg(r) or [])} if r.status_code == 200 else set()
            return got == {i.name for i in all_issues}, f"{len(got)} of {len(all_issues)} {_short(r)[:80]}"
        check("r7_owner_lists_every_issue_over_http", owner_http_list)
    def mgr_list(w, mine):
        r = w.get(f"/api/resource/{ISSUE}", fields=["name", "pos_profile"], filters=[["client_uuid", "in", uuids]], limit_page_length=0)
        got = {x["name"] for x in (_msg(r) or [])} if r.status_code == 200 else None
        want = {i.name for i in all_issues if i.pos_profile in mine}
        return got == want and bool(want), f"got {len(got) if got is not None else _short(r)} want {len(want)}"
    check("r7_branch_a_manager_lists_only_branch_a_issues", lambda: mgr_list(W["mgr_a"], (PA1, PA2)))
    check("r7_branch_b_manager_lists_only_branch_b_issues", lambda: mgr_list(W["mgr_b"], (PB,)))
    check("r7_accountant_lists_every_issue_positive_control", lambda: mgr_list(W["acc"], (PA1, PA2, PB)))
    def cashier_cannot_resolve():
        mine = [i for i in all_issues if i.pos_profile == PB]
        if not mine:
            return False, "no B issue"
        r = W["cb"].post("/api/method/frappe.client.set_value", doctype=ISSUE, name=mine[0].name, fieldname="status", value="Resolved")
        return r.status_code != 200 and frappe.db.get_value(ISSUE, mine[0].name, "status") == "Open", _short(r)
    check("r7_cashier_cannot_resolve_his_own_issue", cashier_cannot_resolve)
    _info(f"done: {len(SALES)} offline sales, {len(posted)} posted, {len(all_issues)} issues, returns {len(RET)}")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_h3_runtime", "exec"), {"__name__": "__paris_h3__"})

print("INFO paris_h3 end of script", flush=True)
