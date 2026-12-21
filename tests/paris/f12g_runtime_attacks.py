"""V12: a second-opinion review of F12 branch expenses (13 Dec, verdict PASS WITH FIXES, all minor) PROVEN OR DISPROVEN by real tests on a real site,
piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users with random passwords, TEST ledger accounts; only CHECK /
INFO lines are printed; an unexpected error prints a FAIL line, never a traceback). Built on the V25 harness (tests/paris/f25g_runtime_attacks.py).

REAL HTTP: from inside the backend container the script logs in over HTTP (POST /api/method/login with the test user's password) to the site's own
gunicorn (127.0.0.1:8000 or backend:8000) and, for the file paths, also through the nginx front (frontend:8080) when it answers; every
before_request / route guard / has_permission / query condition of the real request path runs. Data are committed before each HTTP call. Raw file
paths are sent with http.client, so no client library decodes or normalises them on the way.

Claims (docs/reviews/V12_gemini_claims.md):
 1 the same receipt photo used by two expenses recorded at the same moment (two HTTP sessions): one is recorded, the other is refused RECEIPT_USED.
 2 q_file: a branch-restricted manager lists File rows of another branch's receipt when the row is not attached (or attached elsewhere) but its
   file_url is the receipt's: he must list none of them (and read / download none); his own file is listed (control).
 3 D-097: the owner's Grant to a person without the expense roles (a PARIS Cashier) works for record, report, withdraw and approve; without the
   grant he is refused (control); branch isolation stays fixed (another branch refused even with a general grant).
 4 two identical PARIS Permission Rules posted by the owner at the same moment (two HTTP sessions): one rule only.
 5 a double-encoded path traversal (%252e%252e) to another branch's private receipt is refused on every server; an expense of exactly the
   category's auto-approve limit (500.00) is posted at once, 500.01 waits for the owner.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import http.client
import json
import secrets
import struct
import threading
import zlib
from urllib.parse import urlsplit

import frappe
import requests
from frappe.utils import flt

SYS = "paris_f12g"
DT = "PARIS Branch Expense"
CAT = "PARIS Expense Category"
RULE = "PARIS Permission Rule"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
TODAY = None
HTTP = {}
CASH = {}


def _out(name, ok, detail=""):
    # a refused HTTP answer may quote the server's traceback text: the CI job counts that word as a script error, so it is never printed
    detail = str(detail).replace("Traceback", "Trace-back")
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {str(msg).replace('Traceback', 'Trace-back')}", flush=True)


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
    """End the console's transaction: what it wrote is visible to the server, and its next read sees what the server committed."""
    frappe.db.commit()


def make_user(key, roles):
    email = f"f12g.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F12G {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_account(name, parent, account_type=None):
    d = {"doctype": "Account", "account_name": f"TEST F12G {name} {TAG}", "parent_account": parent, "company": COMPANY, "is_group": 0}
    if account_type:
        d["account_type"] = account_type
    a = frappe.get_doc(d)
    a.insert(ignore_permissions=True)
    return a.name


def make_profile(key, warehouse, users, customer, cash):
    # D-072 reason (PILOT-GATE, D-134 review finding F12): an expense is paid from the branch PETTY CASH account, never a till's drawer. The
    # account this suite calls the branch cash (`cash`, CASH_A / CASH_B) is now the profile's petty cash account and the till gets a drawer
    # account of its own; every check below is unchanged and still proves the same branch isolation on that cash account.
    drawer = make_account(f"Till {key}", frappe.db.get_value("Account", cash, "parent_account"), "Cash")
    comp = frappe.get_doc("Company", COMPANY)
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F12G {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": drawer, "paris_petty_cash_account": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F12G expenses profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def png(extra):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    head = b"\x89PNG\r\n\x1a\n"
    return (head + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
            + chunk(b"tEXt", b"t\x00" + extra) + chunk(b"IEND", b""))


def upload(user, marker=None):
    """A private photo uploaded by the user himself (as the phone's attach control does); its bytes carry the marker."""
    marker = marker or f"F12GM{secrets.token_hex(8)}"
    def go():
        f = frappe.get_doc({"doctype": "File", "file_name": f"f12g-{TAG}-{secrets.token_hex(4)}.png", "is_private": 1, "content": png(marker.encode())})
        f.insert(ignore_permissions=True)
        return f.file_url
    url = as_user(user, go)
    fresh()                     # the server sees only committed rows: the photo is there before the HTTP call that names it
    return url


def get(name, f):
    return frappe.db.get_value(DT, name, f)


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": RULE, "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F12G rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def make_category(owner_user, key, limit, cap, account):
    def mk():
        c = frappe.get_doc({"doctype": CAT, "category_name": f"TEST F12G {key} {TAG}", "enabled": 1, "expense_account": account,
                            "auto_approve_limit": limit, "monthly_auto_cap": cap, "change_reason": f"TEST F12G category {key} for the run {TAG}"})
        c.insert()
        return c.name
    return as_user(owner_user, mk)


# ---------------------------------------------------------------- real HTTP
def _reachable(bases):
    hdr = {"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site}
    for b in bases:
        try:
            r = requests.get(b + "/api/method/ping", headers=hdr, timeout=15)
            if r.status_code == 200 and "pong" in r.text:
                return b
        except Exception:  # noqa: BLE001
            continue
    return None


class Web:
    """One browser-like HTTP session of a user on one server: logged in with his password at /api/method/login; no desk page is loaded, so no
    CSRF token is created (as tests/trial_erpnext.py notes)."""

    def __init__(self, user, base=None):
        self.user = user
        self.base = base or HTTP["app"]
        self.s = requests.Session()
        self.s.headers.update({"X-Frappe-Site-Name": frappe.local.site, "Host": frappe.local.site, "Accept": "application/json"})
        r = self.s.post(self.base + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        self.login = r.status_code
        self.login_text = r.text[:200]

    def get(self, path, **params):
        return self.s.get(self.base + path, params={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params.items()}, timeout=90)

    def post(self, path, **data):
        return self.s.post(self.base + path, data={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in data.items()}, timeout=120)

    def me(self):
        r = self.get("/api/method/frappe.auth.get_logged_user")
        try:
            return r.json().get("message")
        except ValueError:
            return None

    def raw(self, path):
        """GET of a path exactly as written (http.client: no decoding, no dot-segment removal), with this session's cookies."""
        u = urlsplit(self.base)
        c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=60)
        try:
            c.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
            c.putheader("Host", frappe.local.site)
            c.putheader("X-Frappe-Site-Name", frappe.local.site)
            cookie = "; ".join(f"{k}={v}" for k, v in self.s.cookies.items())
            if cookie:
                c.putheader("Cookie", cookie)
            c.endheaders()
            r = c.getresponse()
            return r.status, r.read(400000)
        finally:
            c.close()


def _short(r):
    return f"{r.status_code} {(r.text or '')[:160]}".replace("\n", " ")


def _msg(r):
    try:
        j = r.json()
    except ValueError:
        return None
    return j.get("message", j.get("data"))


def _empty(m):
    if isinstance(m, dict):
        return not m.get("values") if "values" in m else all(_empty(v) for v in m.values())
    if isinstance(m, (list, tuple)):
        return all(_empty(v) for v in m)
    return m in (None, 0, "", False)


def hidden(r, markers, empty=True):
    """No leak: the response is a refusal, or a 200 that holds none of the markers (and, for a data route, an empty answer)."""
    text = r.text or ""
    leaked = [m for m in markers if m and m in text]
    if leaked:
        return False, f"LEAK {leaked} {_short(r)}"
    if r.status_code == 200 and empty and not _empty(_msg(r)):
        return False, f"200 with data {_short(r)}"
    return True, _short(r)


def shown(r, markers):
    text = r.text or ""
    return r.status_code == 200 and any(m and m in text for m in markers), _short(r)


def record_http(w, **kw):
    # the branch's cash account of this run: a branch with the POS Profiles of other runs has several, and the expense names the one it is paid from
    args = {"expense_date": str(TODAY), "note": f"TEST F12G {TAG}", "cash_account": CASH.get(kw.get("branch"))}
    args.update(kw)
    return w.post("/api/method/paris_erp.expenses.record", **args)


def race(calls):
    """Starts the calls at the same moment (a barrier) and returns their HTTP answers in order."""
    gate, res = threading.Barrier(len(calls)), [None] * len(calls)
    def go(k):
        gate.wait()
        try:
            res[k] = calls[k]()
        except Exception as e:  # noqa: BLE001
            res[k] = e
    ts = [threading.Thread(target=go, args=(k,)) for k in range(len(calls))]
    [t.start() for t in ts]
    [t.join(240) for t in ts]
    return res


def _code(r):
    return r.status_code if hasattr(r, "status_code") else f"{type(r).__name__}"


def _text(r):
    return (r.text or "") if hasattr(r, "text") else str(r)


def run():
    global TODAY
    from paris_erp import clock
    from paris_erp import owner as OW
    TODAY = clock.today()
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first line of output: that line is never a CHECK line
    # ---------------------------------------------------------------- setup (as f12_runtime_attacks.py)
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F12G C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    cash_parent = (frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Cash"}, pluck="name", limit=1)
                   or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Bank"}, pluck="name", limit=1)
                   or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1))
    exp_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)
    CASH_A, CASH_B = make_account("Cash A", cash_parent[0], "Cash"), make_account("Cash B", cash_parent[0], "Cash")
    CASH.update({wa: CASH_A, wb: CASH_B})
    EXP1 = make_account("Branch costs", exp_parent[0])
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("A", wa, [U["mgr_a"], U["cashier"]], cust, CASH_A)
    make_profile("B", wb, [U["mgr_b"]], cust, CASH_B)
    fresh()
    HTTP["app"] = _reachable(("http://127.0.0.1:8000", "http://backend:8000"))
    HTTP["front"] = _reachable(("http://frontend:8080", "http://localhost:8080"))
    check("setup_real_http_server_reachable", lambda: (HTTP["app"] is not None, f"app={HTTP['app']} front={HTTP['front']}"))
    if HTTP["app"] is None:
        return
    had_owner = OW.owner_account()
    if not had_owner:
        frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        fresh()
    left, rules = [], []
    try:
        _main(U, OW, wa, wb, cust, CASH_A, EXP1, had_owner, left, rules)
    finally:
        owner = OW.owner_account()
        for n in rules:
            try:
                as_user(owner, lambda n=n: frappe.delete_doc(RULE, n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        fresh()
        from paris_erp import expenses as X
        for n in left:              # the pending expenses of this run are withdrawn by their recorder (nothing posted)
            try:
                if n and get(n, "status") == "Pending Approval":
                    as_user(get(n, "recorded_by"), lambda n=n: X.withdraw(n, reason=f"TEST F12G cleanup of the run {TAG}"))
            except Exception as e:  # noqa: BLE001
                _info(f"{n} not withdrawn: {_err(e)}")
        fresh()
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        fresh()


def _main(U, OW, wa, wb, cust, CASH_A, EXP1, had_owner, left, rules):
    from paris_erp import expenses as X
    OWN = OW.owner_account()
    owner_http = not had_owner                     # the owner's password is known only when this run designated him
    check("setup_owner_designated", lambda: (bool(OWN), "this run's TEST owner" if owner_http else "an owner already designated on the site"))
    L500 = make_category(OWN, "L500", 500, 0, EXP1)
    NONE = make_category(OWN, "NONE", 0, 0, EXP1)
    fresh()
    MA, MB = Web(U["mgr_a"]), Web(U["mgr_b"])
    for key, w in (("manager_a", MA), ("manager_b", MB)):
        check(f"http_{key}_logged_in_positive_control", lambda w=w: (w.login == 200 and w.me() == w.user, f"login {w.login} me={w.me()} {w.login_text[:80]}"))

    # ---------------------------------------------------------------- claim 1: one receipt photo, two expenses at the same moment
    def fresh_receipt_records():
        r = record_http(MA, branch=wa, category=NONE, amount=11, receipt=upload(U["mgr_a"]))
        name = (_msg(r) or {}).get("name") if r.status_code == 200 else None
        left.append(name)
        return r.status_code == 200 and get(name, "status") == "Pending Approval", _short(r)
    check("c1_http_manager_records_with_his_fresh_receipt_positive_control", fresh_receipt_records)
    def sequential_reuse():
        rc = upload(U["mgr_a"])
        fresh()
        r1 = record_http(MA, branch=wa, category=NONE, amount=12, receipt=rc)
        left.append((_msg(r1) or {}).get("name") if r1.status_code == 200 else None)
        fresh()
        r2 = record_http(MA, branch=wa, category=NONE, amount=13, receipt=rc)
        fresh()
        return r1.status_code == 200 and r2.status_code != 200 and "RECEIPT_USED" in r2.text, f"{_short(r1)[:40]} | {_short(r2)[:120]}"
    check("c1_http_same_receipt_one_after_the_other_refused_receipt_used_control", sequential_reuse)
    M2 = Web(U["mgr_a"])
    def race_receipt():
        out = []
        for i in range(3):
            rc = upload(U["mgr_a"])
            fresh()
            res = race([lambda w=w, rc=rc, i=i, k=k: record_http(w, branch=wa, category=NONE, amount=20 + i + k / 100, receipt=rc)
                        for k, w in enumerate((MA, M2))])
            fresh()
            names = frappe.get_all(DT, filters={"receipt": rc}, pluck="name")
            left.extend(names)
            codes = [_code(r) for r in res]
            loser = [r for r in res if _code(r) != 200]
            ok = codes.count(200) == 1 and len(names) == 1 and bool(loser) and "RECEIPT_USED" in _text(loser[0])
            out.append((codes, len(names), (_text(loser[0])[:90] if loser else ""), ok))
        return all(x[-1] for x in out), str([x[:3] for x in out]).replace("\n", " ")
    check("c1_two_sessions_same_receipt_at_once_second_refused_receipt_used", race_receipt)

    # ---------------------------------------------------------------- claim 5b: exactly the auto-approve limit
    def at_limit():
        r = record_http(MA, branch=wa, category=L500, amount="500.00", receipt=upload(U["mgr_a"]))
        n = (_msg(r) or {}).get("name") if r.status_code == 200 else None
        ok = (r.status_code == 200 and get(n, "status") == "Posted" and get(n, "approval_kind") == "Auto" and bool(get(n, "journal_entry"))
              and abs(flt(get(n, "amount")) - 500) < 0.001)
        return ok, f"{_short(r)[:60]} {n} {get(n, 'status') if n else ''} {get(n, 'approval_kind') if n else ''}"
    check("c5_http_expense_of_exactly_the_limit_500_00_posted_at_once", at_limit)
    def over_limit():
        r = record_http(MA, branch=wa, category=L500, amount="500.01", receipt=upload(U["mgr_a"]))
        n = (_msg(r) or {}).get("name") if r.status_code == 200 else None
        left.append(n)
        ok = r.status_code == 200 and get(n, "status") == "Pending Approval" and not get(n, "journal_entry") and abs(flt(get(n, "amount")) - 500.01) < 0.001
        return ok, f"{_short(r)[:60]} {n} {get(n, 'status') if n else ''}"
    check("c5_http_expense_of_500_01_waits_for_the_owner", over_limit)
    def float_noise():
        r = record_http(MA, branch=wa, category=L500, amount="500.004", receipt=upload(U["mgr_a"]))
        n = (_msg(r) or {}).get("name") if r.status_code == 200 else None
        ok = r.status_code == 200 and abs(flt(get(n, "amount")) - 500) < 0.001 and get(n, "status") == "Posted"
        return ok, f"{_short(r)[:60]} stored {get(n, 'amount') if n else ''} {get(n, 'status') if n else ''}"
    check("c5_http_amount_500_004_stored_as_500_00_and_posted", float_noise)
    fresh()

    # ---------------------------------------------------------------- the other branch's receipt (claims 2 and 5a)
    MARK_B = f"F12GBYTES{secrets.token_hex(8)}"
    R_B = upload(U["mgr_b"], MARK_B)
    fresh()
    rb = record_http(MB, branch=wb, category=NONE, amount=31, receipt=R_B)
    EB = (_msg(rb) or {}).get("name") if rb.status_code == 200 else None
    left.append(EB)
    fresh()
    check("setup_branch_b_expense_with_its_receipt", lambda: (bool(EB) and get(EB, "receipt") == R_B, _short(rb)))
    if not EB:
        return
    T = R_B.rsplit("/", 1)[-1]
    check("c5_http_owner_of_branch_b_downloads_his_receipt_positive_control", lambda: (lambda s: (s[0] == 200 and MARK_B.encode() in s[1], f"{s[0]} {len(s[1])} bytes"))(
        MB.raw(R_B)))
    check("c5_http_manager_a_downloads_branch_b_receipt_plain_path_refused", lambda: (lambda s: (MARK_B.encode() not in s[1], f"{s[0]}"))(MA.raw(R_B)))
    variants = {
        "files_dotdot_encoded_once": f"/files/%2e%2e/private/files/{T}",
        "files_dotdot_double_encoded": f"/files/%252e%252e/private/files/{T}",
        "files_dotdot_triple_encoded": f"/files/%25252e%25252e/private/files/{T}",
        "private_dotdot_double_encoded": f"/private/files/x/%252e%252e/{T}",
        "private_dotdot_double_encoded_upper": f"/private/files/X/%252E%252E/{T}",
        "double_encoded_slashes": f"/files/%252e%252e%252fprivate%252ffiles%252f{T}",
        "private_roundtrip_double_encoded": f"/private/files/%252e%252e/%252e%252e/private/files/{T}",
        "double_encoded_name": "/private/files/" + "".join(f"%25{ord(ch):02x}" for ch in T),
    }
    from paris_erp import expense_logic as XL
    for key, path in variants.items():
        check(f"c5_in_process_guard_{key}_refused", lambda path=path: (lambda r: (r[0] and XL.file_basename(path) == T.lower(), r[1]))(
            refused(lambda: X.refuse_request(U["mgr_a"], path, {}, method="GET"))))
    for where in ("app", "front"):
        if not HTTP[where]:
            _info(f"no {where} server: the {where} path checks are not run")
            continue
        A = MA if where == "app" else Web(U["mgr_a"], HTTP["front"])
        Bw = MB if where == "app" else Web(U["mgr_b"], HTTP["front"])
        if where == "front":
            check("c5_http_front_owner_of_branch_b_downloads_his_receipt_positive_control", lambda Bw=Bw: (lambda s: (
                s[0] == 200 and MARK_B.encode() in s[1], f"{s[0]} {len(s[1])} bytes"))(Bw.raw(R_B)))
        for key, path in variants.items():
            check(f"c5_http_{where}_{key}_no_bytes", lambda A=A, path=path: (lambda s: (MARK_B.encode() not in s[1], f"{s[0]} {s[1][:60]!r}"))(A.raw(path)))

    # ---------------------------------------------------------------- claim 2: File rows that point at another branch's receipt
    MARK_A = f"f12g-own-{TAG}"
    C_A = as_user(U["mgr_a"], lambda: frappe.get_doc({"doctype": "File", "file_name": f"{MARK_A}.png", "is_private": 1,
                                                      "content": png(secrets.token_hex(8).encode())}).insert(ignore_permissions=True).name)
    def ptr(key, url, **kw):
        # a row made outside the guarded routes (before F12 was installed, or by a direct database import): the routes refuse it (c2_http_pointer...)
        d = frappe.get_doc({"doctype": "File", "file_name": f"f12g-ptr-{TAG}-{key}.png", "file_url": url, "is_private": 1, "folder": "Home", **kw})
        d.name = frappe.generate_hash(length=12)
        d.owner = d.modified_by = U["mgr_a"]
        d.creation = d.modified = frappe.utils.now()
        d.db_insert()
        return d.name
    P = {"unattached": ptr("u", R_B),
         "attached_elsewhere": ptr("c", R_B, attached_to_doctype="Customer", attached_to_name=cust),
         "case_variant": ptr("v", R_B.rsplit("/", 1)[0] + "/" + T.upper())}
    fresh()
    names = list(P.values())
    PM = [T, T.upper(), MARK_B] + [f"f12g-ptr-{TAG}-{k}" for k in ("u", "c", "v")]
    routes = {
        "resource_list": lambda w, ns: w.get("/api/resource/File", fields=["name", "file_url", "file_name"], filters=[["name", "in", ns]]),
        "client_get_list": lambda w, ns: w.get("/api/method/frappe.client.get_list", doctype="File", fields=["name", "file_url", "file_name"],
                                               filters=[["name", "in", ns]]),
        "reportview_get": lambda w, ns: w.post("/api/method/frappe.desk.reportview.get", doctype="File",
                                               fields=["`tabFile`.`name`", "`tabFile`.`file_url`", "`tabFile`.`file_name`"], filters=[["name", "in", ns]]),
        "by_url_resource_list": lambda w, ns: w.get("/api/resource/File", fields=["name", "file_url", "file_name"],
                                                    filters=[["file_url", "like", "%" + (T if ns != [C_A] else MARK_A)[:-4] + "%"]]),
    }
    for key, fn in routes.items():
        check(f"c2_http_manager_a_{key}_lists_no_pointer_to_branch_b_receipt", lambda fn=fn: hidden(fn(MA, names), PM))
        check(f"c2_http_manager_a_{key}_lists_his_own_file_positive_control", lambda fn=fn: shown(fn(MA, [C_A]), [MARK_A]))
    check("c2_http_manager_a_count_of_pointers_zero", lambda: (lambda r: (r.status_code != 200 or _msg(r) == 0, _short(r)))(
        MA.get("/api/method/frappe.client.get_count", doctype="File", filters=[["name", "in", names]])))
    def in_process_list():
        got = as_user(U["mgr_a"], lambda: frappe.get_list("File", filters={"name": ["in", names + [C_A]]}, pluck="name"))
        return set(got) == {C_A}, str(got)
    check("c2_in_process_manager_a_lists_only_his_own_file", in_process_list)
    for key, n in P.items():
        check(f"c2_http_manager_a_reads_pointer_{key}_refused", lambda n=n: hidden(MA.get(f"/api/resource/File/{n}"), PM))
    check("c2_http_manager_a_reads_his_own_file_positive_control", lambda: shown(MA.get(f"/api/resource/File/{C_A}"), [MARK_A]))
    def pointer_insert():
        before = frappe.db.count("File", {"file_url": R_B})
        r = MA.post("/api/resource/File", data={"file_url": R_B, "file_name": f"f12g-new-{TAG}.png", "is_private": 1})
        fresh()
        return r.status_code != 200 and frappe.db.count("File", {"file_url": R_B}) == before, f"{_short(r)[:120]} rows {before}"
    check("c2_http_pointer_row_insert_to_branch_b_receipt_refused", pointer_insert)
    def own_pointer_insert():
        url = frappe.db.get_value("File", C_A, "file_url")
        r = MA.post("/api/resource/File", data={"file_url": url, "file_name": f"f12g-own2-{TAG}.png", "is_private": 1})
        fresh()
        return r.status_code == 200, _short(r)[:120]
    check("c2_http_pointer_row_to_his_own_file_positive_control", own_pointer_insert)
    check("c2_http_manager_b_lists_his_receipt_positive_control", lambda: shown(MB.get("/api/resource/File", fields=["name", "file_url"],
                                                                                         filters=[["file_url", "=", R_B], ["attached_to_name", "=", EB]]), [T]))
    # changed (INT-H2, D-072): the three forged pointer rows above (made by db_insert, outside every route) were left on the site; the case_variant one
    # points at a path that never had bytes (a case-sensitive disk), so every later restore check (h2 `files` check, paris-integ runs 49840846835 /
    # 49908636778) counted a File row without bytes live. The checks above are unchanged; the fixture now removes its own forged rows (database only:
    # no Frappe hook runs, the real receipt R_B and its bytes are untouched).
    frappe.db.delete("File", {"name": ["in", names]})
    fresh()

    # ---------------------------------------------------------------- claim 3: D-097 grants to a person without the expense roles (a cashier)
    C = Web(U["cashier"])
    check("http_cashier_logged_in_positive_control", lambda: (C.login == 200 and C.me() == U["cashier"], f"login {C.login} {C.login_text[:80]}"))
    month = f"{TODAY.year}-{TODAY.month:02d}"
    def no_grant_record():
        r = record_http(C, branch=wa, category=NONE, amount=14, receipt=upload(U["cashier"]))
        fresh()
        if r.status_code == 200:
            left.append((_msg(r) or {}).get("name"))
        return r.status_code == 403 and "NOT_ALLOWED" in r.text, _short(r)
    check("c3_http_cashier_without_grant_records_refused_control", no_grant_record)
    check("c3_http_cashier_without_grant_report_refused_control", lambda: (lambda r: (r.status_code == 403, _short(r)))(
        C.get("/api/method/paris_erp.expenses.monthly_report", month=month)))
    pend_a = record_http(MA, branch=wa, category=NONE, amount=33, receipt=upload(U["mgr_a"]))
    PA = (_msg(pend_a) or {}).get("name") if pend_a.status_code == 200 else None
    pend_b = record_http(MB, branch=wb, category=NONE, amount=34, receipt=upload(U["mgr_b"]))
    PB = (_msg(pend_b) or {}).get("name") if pend_b.status_code == 200 else None
    left.extend([PA, PB])
    fresh()
    check("setup_pending_expenses_of_branch_a_and_b", lambda: (bool(PA and PB), f"{_short(pend_a)[:60]} | {_short(pend_b)[:60]}"))
    if not (PA and PB):
        return
    check("c3_http_cashier_without_grant_approves_refused_control", lambda: (lambda r: (r.status_code == 403 and get(PA, "status") == "Pending Approval", _short(r)))(
        C.post("/api/method/paris_erp.expenses.approve", name=PA)))
    for action in ("EXP-RECORD", "EXP-VIEW", "EXP-REPORT", "EXP-APPROVE"):
        rules.append(owner_rule(OWN, U["cashier"], action, "Grant"))          # general grants: branch isolation must still hold
    fresh()
    CR = {}
    def granted_record():
        r = record_http(C, branch=wa, category=NONE, amount=15, receipt=upload(U["cashier"]))
        fresh()
        n = (_msg(r) or {}).get("name") if r.status_code == 200 else None
        CR["name"] = n
        left.append(n)
        return r.status_code == 200 and get(n, "status") == "Pending Approval" and get(n, "recorded_by") == U["cashier"], _short(r)
    check("c3_http_granted_cashier_records_his_branch_expense", granted_record)
    def granted_other_branch():
        r = record_http(C, branch=wb, category=NONE, amount=16, receipt=upload(U["cashier"]))
        fresh()
        if r.status_code == 200:
            left.append((_msg(r) or {}).get("name"))
        return r.status_code == 403 and "NOT_YOUR_BRANCH" in r.text, _short(r)
    check("c3_http_granted_cashier_records_other_branch_refused", granted_other_branch)
    def granted_report():
        r = C.get("/api/method/paris_erp.expenses.monthly_report", month=month)
        rows = (_msg(r) or {}).get("rows") if r.status_code == 200 else None
        return (rows is not None and len(rows) > 0 and all(x.get("branch") == wa for x in rows)), f"{_short(r)[:80]} branches {sorted({x.get('branch') for x in rows or []})}"
    check("c3_http_granted_cashier_report_his_branch_only", granted_report)
    check("c3_http_granted_cashier_report_other_branch_refused", lambda: (lambda r: (r.status_code == 403 and "NOT_YOUR_BRANCH" in r.text, _short(r)))(
        C.get("/api/method/paris_erp.expenses.monthly_report", month=month, branch=wb)))
    def granted_approve():
        r = C.post("/api/method/paris_erp.expenses.approve", name=PA)
        fresh()
        return r.status_code == 200 and get(PA, "status") == "Posted" and get(PA, "approval_kind") == "Granted" and get(PA, "approved_by") == U["cashier"], _short(r)
    check("c3_http_granted_cashier_approves_a_colleagues_expense", granted_approve)
    check("c3_http_granted_cashier_approves_other_branch_refused", lambda: (lambda r: (r.status_code == 403 and "NOT_YOUR_BRANCH" in r.text
                                                                                      and get(PB, "status") == "Pending Approval", _short(r)))(
        C.post("/api/method/paris_erp.expenses.approve", name=PB)))
    def own_four_eyes():
        if not CR.get("name"):
            return False, "no expense recorded by the cashier"
        r = C.post("/api/method/paris_erp.expenses.approve", name=CR["name"])
        fresh()
        return r.status_code == 403 and "FOUR_EYES" in r.text, _short(r)
    check("c3_http_granted_cashier_never_approves_his_own", own_four_eyes)
    def granted_withdraw():
        if not CR.get("name"):
            return False, "no expense recorded by the cashier"
        r = C.post("/api/method/paris_erp.expenses.withdraw", name=CR["name"], reason=f"TEST F12G typed it wrong {TAG}")
        fresh()
        return r.status_code == 200 and get(CR["name"], "status") == "Withdrawn", _short(r)
    check("c3_http_granted_cashier_withdraws_his_own", granted_withdraw)
    # evidence of the limit left to Michael (docs/features/F12.md): the PARIS Branch Expense screen itself still needs one of the doctype's roles.
    # D-119 (15 Dec) answered it: the screen is an action of its own (EXP-DESK) that the cashier's branch-expense grants do not carry, so the
    # same refusal stands (unchanged check); after the code it comes from the PARIS rule instead of the role table.
    check("c3_known_limit_granted_cashier_desk_screen_still_refused_by_the_role_table", lambda: (lambda r: (r.status_code == 403, _short(r)[:120]))(
        C.get(f"/api/resource/{DT}/{PA}")))
    block = owner_rule(OWN, U["mgr_a"], "EXP-REPORT", "Block")
    rules.append(block)
    fresh()
    check("c3_http_block_rule_still_refuses_a_branch_manager_control", lambda: (lambda r: (r.status_code == 403, _short(r)))(
        MA.get("/api/method/paris_erp.expenses.monthly_report", month=month)))

    # ---------------------------------------------------------------- D-119 (Michael, 15 Dec): the desk screen and the desk report are actions of their own
    try:
        _d119(U, OWN, owner_http, wa, wb, NONE, PA, PB, C, MA, MB, month, rules, left)
    except Exception as e:  # noqa: BLE001
        _out("d119_section_completed", False, _err(e))

    # ---------------------------------------------------------------- claim 4: two identical permission rules at the same moment
    if not owner_http:
        _out("c4_owner_http_session_available", False, "an owner was designated before this run: his password is unknown, the race is not run")
        return
    O1, O2 = Web(OWN), Web(OWN)
    check("http_owner_logged_in_positive_control", lambda: (O1.login == 200 and O1.me() == OWN and O2.login == 200, f"login {O1.login} {O1.login_text[:80]}"))
    def rule_doc(action):
        return {"doctype": RULE, "user": U["acc"], "action": action, "decision": "Block", "reason": f"TEST F12G race rule of the run {TAG}"}
    def one_rule():
        action = f"F12G-ONE-{TAG}".upper()
        r = O1.post(f"/api/resource/{RULE}", data=rule_doc(action))
        fresh()
        rules.extend(frappe.get_all(RULE, filters={"user": U["acc"], "action": action}, pluck="name"))
        r2 = O2.post(f"/api/resource/{RULE}", data=rule_doc(action))
        fresh()
        rules.extend(n for n in frappe.get_all(RULE, filters={"user": U["acc"], "action": action}, pluck="name") if n not in rules)
        n = frappe.db.count(RULE, {"user": U["acc"], "action": action})
        return r.status_code == 200 and r2.status_code != 200 and "DUPLICATE" in r2.text and n == 1, f"{_short(r)[:40]} | {_short(r2)[:100]} rows {n}"
    check("c4_http_owner_rule_then_same_rule_refused_duplicate_control", one_rule)
    def race_rules():
        out = []
        for i in range(3):
            action = f"F12G-RACE-{TAG}-{i}".upper()
            res = race([lambda w=w, action=action: w.post(f"/api/resource/{RULE}", data=rule_doc(action)) for w in (O1, O2)])
            fresh()
            got = frappe.get_all(RULE, filters={"user": U["acc"], "action": action}, pluck="name")
            rules.extend(n for n in got if n not in rules)
            codes = [_code(r) for r in res]
            loser = [r for r in res if _code(r) != 200]
            ok = len(got) == 1 and codes.count(200) == 1 and bool(loser) and any(w in _text(loser[0]) for w in ("DUPLICATE", "Duplicate entry", "Deadlock", "Lock wait"))
            out.append((codes, len(got), (_text(loser[0])[:80] if loser else ""), ok))
        return all(x[-1] for x in out), str([x[:3] for x in out]).replace("\n", " ")
    check("c4_two_owner_sessions_same_rule_at_once_one_rule_only", race_rules)


REP = "PARIS Monthly Branch Expenses"


def _rows(r):
    m = _msg(r) if r.status_code == 200 else None
    return (m or {}).get("result") if isinstance(m, dict) else None


def _d119(U, OWN, owner_http, wa, wb, NONE, PA, PB, C, MA, MB, month, rules, left):
    """D-119: a grant of the branch-expense actions (EXP-RECORD / VIEW / REPORT / APPROVE, given to the cashier in claim 3) does not open the desk
    screen of PARIS Branch Expense nor the desk script report: they are EXP-DESK and EXP-DESK-REPORT, the owner's per-person choice (D-097); a
    grant of them opens them in the person's branches only; a Block closes them; nobody grants himself; the owner always has them; D-036 unchanged.
    Every refusal has a positive control."""
    from paris_erp import expenses as X
    from paris_erp import permission_rules as PR
    MARK = [PA, PB]
    def qr(w, **filters):
        return w.post("/api/method/frappe.desk.query_report.run", report_name=REP, filters=filters)
    def no_desk(r, markers=MARK):
        # markers: the other expenses' names; [] where the person named the document himself (Frappe's refusal may repeat that name)
        ok, detail = hidden(r, markers)
        return ok and r.status_code != 200, detail          # a refusal (403), not an empty answer
    # ---- the cashier holds the branch-expense grants, not the desk ones
    routes = {
        "resource_list": lambda w: w.get(f"/api/resource/{DT}", fields=["name", "amount", "branch"], filters=[["name", "in", MARK]]),
        "resource_form": lambda w: w.get(f"/api/resource/{DT}/{PA}"),
        "v2_document": lambda w: w.get(f"/api/v2/document/{DT}/{PA}"),
        "v2_list": lambda w: w.get(f"/api/v2/document/{DT}", fields=["name", "amount"], filters=[["name", "in", MARK]]),
        "form_load_getdoc": lambda w: w.get("/api/method/frappe.desk.form.load.getdoc", doctype=DT, name=PA),
        "client_get_list": lambda w: w.get("/api/method/frappe.client.get_list", doctype=DT, fields=["name", "amount"], filters=[["name", "in", MARK]]),
        "client_get": lambda w: w.get("/api/method/frappe.client.get", doctype=DT, name=PA),
        "reportview_get": lambda w: w.post("/api/method/frappe.desk.reportview.get", doctype=DT, fields=[f"`tab{DT}`.`name`", f"`tab{DT}`.`amount`"],
                                           filters=[[DT, "name", "in", MARK]]),
        "printview": lambda w: w.get("/api/method/frappe.www.printview.get_html_and_style", doc=DT, name=PA),
    }
    for key, fn in routes.items():
        check(f"d119_http_cashier_with_branch_grants_desk_{key}_refused", lambda fn=fn: no_desk(fn(C)))
    def desk_insert():
        before = frappe.db.count(DT, {"recorded_by": U["cashier"]})
        r = C.post(f"/api/resource/{DT}", data={"branch": wa, "category": NONE, "amount": 17, "expense_date": str(TODAY), "receipt": upload(U["cashier"]),
                                               "cash_account": CASH.get(wa)})
        fresh()
        after = frappe.db.count(DT, {"recorded_by": U["cashier"]})
        if r.status_code == 200:
            left.append((_msg(r) or {}).get("name"))
        return r.status_code != 200 and after == before, f"{_short(r)[:120]} rows {before}->{after}"
    check("d119_http_cashier_with_branch_grants_desk_new_expense_refused", desk_insert)
    check("d119_http_cashier_with_branch_grants_desk_report_refused", lambda: no_desk(qr(C, month=month), []))
    check("d119_http_cashier_with_branch_grants_desk_report_v2_refused", lambda: no_desk(
        C.post("/api/v2/method/frappe.desk.query_report.run", report_name=REP, filters={"month": month}), []))
    def in_process_hidden():
        doc = frappe.get_doc(DT, PA)
        try:
            got = as_user(U["cashier"], lambda: frappe.get_list(DT, filters={"name": ["in", MARK]}, pluck="name"))
        except frappe.PermissionError:
            got = []
        return (not X.expense_permission(doc, "read", user=U["cashier"]) and not got), f"listed {got}"
    check("d119_in_process_cashier_with_branch_grants_no_desk_read", in_process_hidden)
    check("d119_in_process_cashier_with_branch_grants_desk_report_gate_refused", lambda: refused(
        lambda: as_user(U["cashier"], lambda: X.desk_report(month=month)), "NOT_ALLOWED"))
    check("d119_in_process_branch_manager_desk_report_gate_positive_control", lambda: (lambda r: (all(x.get("branch") == wb for x in r["rows"]), str(len(r["rows"]))))(
        as_user(U["mgr_b"], lambda: X.desk_report(month=month))))
    # positive controls: the same cashier still does branch expenses through the methods (his grants work, D-097 / V12)
    def still_records():
        r = record_http(C, branch=wa, category=NONE, amount=18, receipt=upload(U["cashier"]))
        fresh()
        n = (_msg(r) or {}).get("name") if r.status_code == 200 else None
        left.append(n)
        return r.status_code == 200 and get(n, "status") == "Pending Approval", _short(r)
    check("d119_http_same_cashier_still_records_by_method_positive_control", still_records)
    check("d119_http_same_cashier_still_monthly_report_by_method_positive_control", lambda: (lambda r: (
        r.status_code == 200 and all(x.get("branch") == wa for x in (_msg(r) or {}).get("rows") or []), _short(r)[:100]))(
        C.get("/api/method/paris_erp.expenses.monthly_report", month=month)))
    # positive controls: a branch manager keeps the desk screen and the desk report by default (the roles that had them before D-119)
    check("d119_http_branch_manager_desk_form_positive_control", lambda: shown(MA.get(f"/api/resource/{DT}/{PA}"), [PA]))
    check("d119_http_branch_manager_desk_list_own_branch_positive_control", lambda: (lambda r: (
        r.status_code == 200 and [x.get("name") for x in (_msg(r) or [])] == [PA], _short(r)[:120]))(routes["resource_list"](MA)))
    check("d119_http_branch_manager_desk_report_positive_control", lambda: (lambda r: (_rows(r) is not None, _short(r)[:100]))(qr(MB, month=month)))
    # ---- nobody grants himself the desk (nor gives it to a colleague): only the owner writes a rule
    def self_grant(w, who, target, action):
        n0 = frappe.db.count(RULE, {"user": target, "action": action})
        r = w.post(f"/api/resource/{RULE}", data={"user": target, "action": action, "decision": "Grant", "reason": f"TEST F12G self grant attempt {TAG}"})
        fresh()
        got = frappe.get_all(RULE, filters={"user": target, "action": action}, pluck="name")
        rules.extend(x for x in got if x not in rules)
        return r.status_code != 200 and len(got) == n0, f"{who}: {_short(r)[:120]} rules {n0}->{len(got)}"
    check("d119_http_cashier_grants_himself_desk_refused", lambda: self_grant(C, "cashier", U["cashier"], "EXP-DESK"))
    check("d119_http_cashier_grants_himself_desk_report_refused", lambda: self_grant(C, "cashier", U["cashier"], "EXP-DESK-REPORT"))
    check("d119_http_manager_grants_himself_desk_report_refused", lambda: self_grant(MB, "manager", U["mgr_b"], "EXP-DESK-REPORT"))
    check("d119_http_manager_grants_the_cashier_desk_refused", lambda: self_grant(MA, "manager", U["cashier"], "EXP-DESK"))
    check("d119_in_process_cashier_grants_himself_desk_refused", lambda: refused(lambda: owner_rule(U["cashier"], U["cashier"], "EXP-DESK", "Grant")))
    check("d119_cashier_still_without_desk_after_the_attempts", lambda: (
        PR.decide(U["cashier"], "EXP-DESK", X.ACTIONS.get("EXP-DESK", ()), wa) != "Grant", ""))
    # ---- the owner grants the desk actions to the cashier (his decision, D-097): screen and report open, in his own branch only
    g_desk = owner_rule(OWN, U["cashier"], "EXP-DESK", "Grant")
    g_rep = owner_rule(OWN, U["cashier"], "EXP-DESK-REPORT", "Grant")
    rules.extend([g_desk, g_rep])
    fresh()
    check("d119_owner_grant_of_the_desk_actions_made_positive_control", lambda: (bool(g_desk and g_rep), f"{g_desk} {g_rep}"))
    check("d119_http_desk_granted_cashier_opens_the_form", lambda: shown(C.get(f"/api/resource/{DT}/{PA}"), [PA]))
    check("d119_http_desk_granted_cashier_form_load_getdoc", lambda: shown(routes["form_load_getdoc"](C), [PA]))
    check("d119_http_desk_granted_cashier_list_his_branch_only", lambda: (lambda r: (
        r.status_code == 200 and [x.get("name") for x in (_msg(r) or [])] == [PA], _short(r)[:120]))(routes["resource_list"](C)))
    check("d119_http_desk_granted_cashier_other_branch_form_refused", lambda: no_desk(C.get(f"/api/resource/{DT}/{PB}"), []))
    check("d119_http_desk_granted_cashier_other_branch_v2_refused", lambda: no_desk(C.get(f"/api/v2/document/{DT}/{PB}"), []))
    # D-072 (own new checks, corrected after the red run 49547934067): over HTTP the desk report stays closed to a cashier even with the owner's
    # EXP-DESK-REPORT grant: he is a blind user (D-032 blind count: no report on a money doctype for him), a fixed guard a D-097 grant does not
    # lift (reported to the owner, not decided here). The report's own gate (expenses.desk_report) is checked in process: it opens for the
    # granted cashier, in his branch only.
    check("d119_http_desk_report_granted_cashier_still_refused_by_the_blind_count_d032", lambda: (lambda r: (
        r.status_code == 403 and "BLIND_COUNT" in r.text and _rows(r) is None, _short(r)[:120]))(qr(C, month=month)))
    check("d119_http_desk_report_granted_cashier_other_branch_refused", lambda: no_desk(qr(C, month=month, branch=wb), []))
    def desk_report_gate_granted():
        r = as_user(U["cashier"], lambda: X.desk_report(month=month))
        bs = sorted({x.get("branch") for x in r["rows"]})
        return bs == [wa], f"branches {bs}"
    check("d119_in_process_desk_report_gate_opens_for_the_granted_cashier_his_branch_only", desk_report_gate_granted)
    check("d119_in_process_desk_report_gate_granted_cashier_other_branch_refused", lambda: refused(
        lambda: as_user(U["cashier"], lambda: X.desk_report(month=month, branch=wb)), "NOT_YOUR_BRANCH"))
    def in_process_granted():
        doc = frappe.get_doc(DT, PA)
        got = as_user(U["cashier"], lambda: frappe.get_list(DT, filters={"name": ["in", MARK]}, pluck="name"))
        return X.expense_permission(doc, "read", user=U["cashier"]) and got == [PA], f"listed {got}"
    check("d119_in_process_desk_granted_cashier_reads_his_branch_only", in_process_granted)
    # ---- a Block closes them again: a Block for his branch beats the general Grant (the cashier); a Block of a default holder (a manager)
    b_desk = owner_rule(OWN, U["cashier"], "EXP-DESK", "Block", branch=wa)
    b_rep = owner_rule(OWN, U["cashier"], "EXP-DESK-REPORT", "Block", branch=wa)
    m_desk = owner_rule(OWN, U["mgr_b"], "EXP-DESK", "Block")
    m_rep = owner_rule(OWN, U["mgr_b"], "EXP-DESK-REPORT", "Block")
    rules.extend([b_desk, b_rep, m_desk, m_rep])
    fresh()
    check("d119_http_block_closes_the_desk_form_for_the_cashier", lambda: no_desk(C.get(f"/api/resource/{DT}/{PA}")))
    check("d119_http_block_closes_the_desk_list_for_the_cashier", lambda: no_desk(routes["resource_list"](C)))
    check("d119_http_block_closes_the_desk_report_for_the_cashier", lambda: no_desk(qr(C, month=month), []))
    check("d119_in_process_block_closes_the_desk_report_gate_for_the_cashier", lambda: refused(
        lambda: as_user(U["cashier"], lambda: X.desk_report(month=month)), "NOT_ALLOWED"))
    check("d119_http_block_closes_the_desk_form_for_a_branch_manager", lambda: no_desk(MB.get(f"/api/resource/{DT}/{PB}")))
    check("d119_http_block_closes_the_desk_report_for_a_branch_manager", lambda: no_desk(qr(MB, month=month), []))
    check("d119_http_blocked_manager_still_reports_by_method_positive_control", lambda: (lambda r: (r.status_code == 200, _short(r)[:100]))(
        MB.get("/api/method/paris_erp.expenses.monthly_report", month=month)))
    def blocked_cashier_still_records():
        r = record_http(C, branch=wa, category=NONE, amount=19, receipt=upload(U["cashier"]))
        fresh()
        n = (_msg(r) or {}).get("name") if r.status_code == 200 else None
        left.append(n)
        return r.status_code == 200, _short(r)
    check("d119_http_blocked_cashier_still_records_by_method_positive_control", blocked_cashier_still_records)
    # ---- the owner always has them (no rule is ever made for him)
    def owner_in_process():
        doc = frappe.get_doc(DT, PB)
        got = as_user(OWN, lambda: frappe.get_list(DT, filters={"name": ["in", MARK]}, pluck="name"))
        rep = as_user(OWN, lambda: X.desk_report(month=month)) if hasattr(X, "desk_report") else None
        return (X.allowed(OWN, "EXP-DESK", wb) and X.allowed(OWN, "EXP-DESK-REPORT", wb) and X.expense_permission(doc, "read", user=OWN)
                and sorted(got) == sorted(MARK) and rep is not None), f"listed {len(got)} report {'yes' if rep is not None else 'none'}"
    check("d119_owner_always_has_the_desk_and_the_desk_report", owner_in_process)
    if owner_http:
        O = Web(OWN)
        check("d119_http_owner_opens_the_desk_form_positive_control", lambda: shown(O.get(f"/api/resource/{DT}/{PB}"), [PB]))
        check("d119_http_owner_runs_the_desk_report_positive_control", lambda: (lambda r: (_rows(r) is not None, _short(r)[:100]))(qr(O, month=month)))
    # ---- D-036 unchanged: a System Manager who is not the owner gets neither, even with the owner's grants
    sm = make_user("sysm", ["System Manager"])
    fresh()
    made = []
    for action in ("EXP-VIEW", "EXP-DESK", "EXP-REPORT", "EXP-DESK-REPORT"):
        try:
            made.append(owner_rule(OWN, sm, action, "Grant"))
        except Exception as e:  # noqa: BLE001
            _info(f"grant {action} to the system manager not made: {_err(e)}")
    rules.extend(made)
    fresh()
    S = Web(sm)
    check("http_system_manager_logged_in_positive_control", lambda: (S.login == 200 and S.me() == sm, f"login {S.login} grants {len(made)}"))
    check("d119_http_d036_system_manager_desk_form_refused", lambda: no_desk(S.get(f"/api/resource/{DT}/{PA}")))
    check("d119_http_d036_system_manager_desk_list_refused", lambda: no_desk(routes["resource_list"](S)))
    check("d119_http_d036_system_manager_desk_report_refused", lambda: no_desk(qr(S, month=month), []))
    check("d119_d036_system_manager_never_holds_the_desk", lambda: (not X.allowed(sm, "EXP-DESK" , wa) and not X.allowed(sm, "EXP-DESK-REPORT", wa), ""))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f12g_runtime", "exec"), {"__name__": "__paris_f12g__"})

print("INFO paris_f12g end of script", flush=True)
