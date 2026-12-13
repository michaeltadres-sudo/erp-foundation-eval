"""V25: a second-opinion review of F25 (13 Dec, verdict FAIL) PROVEN OR DISPROVEN by real tests on a real site, piped into
`bench --site frontend console` by paris-features.yml (fake data only, TEST users with random passwords, TEST ledger accounts; only CHECK /
INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).

REAL HTTP: from inside the backend container the script logs in over HTTP (POST /api/method/login with the test user's password) to the
site's own gunicorn (127.0.0.1:8000, else backend:8000 / frontend:8080, whichever answers /api/method/ping first) and calls the routes a
browser or a script would call; every before_request / route guard / has_permission / query condition of the real request path runs.
Data are committed before each HTTP call (the server sees only committed rows).

Claims (docs/reviews/V25_gemini_claims.md):
 1 (FAIL claim) once the owner is designated (D-036), a System Manager who is no accountant reads PARIS Cash Handover (or its Journal Entry /
   GL rows) through a route the guards miss: /api/resource list and document, /api/v2/document, frappe.desk.reportview.get,
   frappe.client.get_list / get_value / get_count / get, frappe.desk.form.load.getdoc, /printview and printview.get_html_and_style, global
   search and link search. Each must be refused or return no row / field; the same request by an accountant (positive control) returns it.
 2 a confirmed handover with a difference (sent 1000, counted 900): the books stay balanced, the difference is on the document, visible to
   the owner, logged and alerted (no silent loss); an exact confirmation raises no difference alert (control).
 3 concurrency over two real HTTP sessions: the same handover confirmed twice at the same moment gives one confirmation and one Journal
   Entry; two sends that together exceed the branch's cash: the second is refused.
 4 pending_list(): a branch-restricted manager gets his branch only; asking for another branch is refused explicitly (NOT_YOUR_BRANCH).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets
import threading

import frappe
import requests
from frappe.utils import add_days, flt

SYS = "paris_f25g"
DT = "PARIS Cash Handover"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
NOTE = f"F25GNOTE{TAG}"
BASE = None


def _out(name, ok, detail=""):
    # a refused HTTP answer may quote the server's traceback text: the CI job counts that word as a script error, so it is never printed
    detail = str(detail).replace("Traceback", "Trace-back")
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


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


def make_user(key, roles):
    email = f"f25g.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F25G {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F25G {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F25G handover profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_account(name, parent, kind):
    a = frappe.get_doc({"doctype": "Account", "account_name": f"TEST F25G {name} {TAG}", "parent_account": parent, "company": COMPANY,
                        "account_type": kind, "is_group": 0})
    a.insert(ignore_permissions=True)
    return a.name


def book(account):
    """The account's book balance (debit - credit) from its posted GL rows, read fresh."""
    r = frappe.db.sql("select coalesce(sum(debit), 0) - coalesce(sum(credit), 0) from `tabGL Entry` where account = %s and is_cancelled = 0", account)
    return round(flt(r[0][0]), 2)


def pending_sum(account):
    r = frappe.db.sql("select coalesce(sum(amount), 0) from `tabPARIS Cash Handover` where from_account = %s and status = 'Pending'", account)
    return round(flt(r[0][0]), 2)


def get(name, f):
    return frappe.db.get_value(DT, name, f)


def jes_of(name):
    return frappe.get_all("Journal Entry", filters={"user_remark": ["like", f"%{name}%"], "docstatus": ["<", 2]}, pluck="name")


def send(user, branch, amount, to_user, note=None):
    from paris_erp import cash_handover as CH
    return as_user(user, lambda: CH.send(branch=branch, amount=amount, to_kind="Main Treasury", to_user=to_user, note=note))


def confirm(user, name, amount):
    from paris_erp import cash_handover as CH
    return as_user(user, lambda: CH.confirm(name, amount))


def fresh():
    """End the console's transaction: what it wrote is visible to the server, and its next read sees what the server committed."""
    frappe.db.commit()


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
    """One browser-like HTTP session of a user: logged in with his password at /api/method/login; no desk page is loaded, so no CSRF token
    is created (as tests/trial_erpnext.py notes)."""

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

    def page(self, path, **params):
        r = self.s.get(BASE + path, params=params, headers={"Accept": "text/html"}, timeout=90)
        m = re.search(r'csrf_token\s*=\s*"([^"]+)"', r.text or "")
        if m and m.group(1) not in ("", "None"):
            self.s.headers["X-Frappe-CSRF-Token"] = m.group(1)          # a page may create the session's CSRF token: keep it for later posts
        return r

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


def hidden(r, markers, empty=True):
    """No leak: the response is a refusal, or a 200 that holds none of the markers (and, for a data route, an empty answer)."""
    text = r.text or ""
    leaked = [m for m in markers if m and m in text]
    if leaked:
        return False, f"LEAK {leaked} {_short(r)}"
    if r.status_code == 200 and empty and not _empty(_msg(r)):
        return False, f"200 with data {_short(r)}"
    return True, _short(r)


def _empty(m):
    if isinstance(m, dict):
        return not m.get("values") if "values" in m else all(_empty(v) for v in m.values())
    if isinstance(m, (list, tuple)):
        return all(_empty(v) for v in m)
    return m in (None, 0, "", False)


def shown(r, markers):
    text = r.text or ""
    return r.status_code == 200 and any(m and m in text for m in markers), _short(r)


def run():
    global BASE
    from paris_erp import cash_handover as CH
    from paris_erp import clock
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first line of output: that line is never a CHECK line
    today = clock.today()
    # ---------------------------------------------------------------- setup (as f25_runtime_attacks.py)
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F25G C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Bank"}, pluck="name", limit=1) \
        or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1)
    treas, owna, trans = make_account("Main Treasury", parent[0], "Cash"), make_account("Owner Cash", parent[0], "Cash"), make_account("Cash In Transit", parent[0], "Cash")
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    U = {"acc": make_user("acc", ["Accounts Manager"]), "accu": make_user("accu", ["Accounts User"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]),
         "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("A", wa, [U["mgr_a"]], cust)
    make_profile("B", wb, [U["mgr_b"]], cust)
    fields = ("handover_treasury_account", "handover_owner_account", "handover_transit_account", "handover_late_hours")
    had = {f: frappe.db.get_single_value("PARIS Settings", f) for f in fields}
    for f, v in zip(fields, (treas, owna, trans, 24)):
        frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)          # the owner's setup, for this run
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    fresh()
    # the branch cash must hold enough for the sends below (claim 3 measures what is left of it): a TEST funding entry when it does not
    funded = []
    def fund():
        avail0 = book(cash) - pending_sum(cash)
        if avail0 < 20000:
            eq = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Equity"}, pluck="name", limit=1) \
                or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Liability"}, pluck="name", limit=1)
            src = make_account("Funding", eq[0], "")
            amt = round(50000 - avail0, 2)
            cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
            je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": COMPANY, "posting_date": today,
                                 "user_remark": f"TEST F25G funding of the branch cash for run {TAG}",
                                 "accounts": [{"account": cash, "debit_in_account_currency": amt, "cost_center": cc},
                                              {"account": src, "credit_in_account_currency": amt, "cost_center": cc}]})
            je.insert(ignore_permissions=True)
            je.submit()
            funded.append(je.name)
            fresh()
        avail = book(cash) - pending_sum(cash)
        return avail >= 20000, f"cash {cash} book before {avail0:.2f} funded {funded} available now {avail:.2f}"
    check("setup_branch_cash_available", fund)
    BASE = _find_base()
    check("setup_real_http_server_reachable", lambda: (BASE is not None, f"base={BASE}"))
    if BASE is None:
        return
    _info(f"branches A={wa} B={wb} cash={cash} http={BASE}")
    had_owner = OW.owner_account()
    if not had_owner:
        frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        fresh()
    try:
        _main(U, CH, OW, wa, wb, cash, treas, had_owner)
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
        for f, v in had.items():
            frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        fresh()


def _main(U, CH, OW, wa, wb, cash, treas, had_owner):
    from paris_erp import blind
    owner = OW.owner_account()
    owner_http = not had_owner                     # the owner's password is known only when this run designated him
    check("d036_owner_designated", lambda: (bool(owner), "this run's TEST owner" if owner_http else "an owner already designated on the site"))
    check("d036_sysmgr_is_a_non_owner_non_accountant_system_manager", lambda: (bool(blind.owner_only_figures(U["sysmgr"])) and not OW.is_owner(U["sysmgr"])
                                                                             and "System Manager" in frappe.get_roles(U["sysmgr"]), str(frappe.get_roles(U["sysmgr"]))))
    # ---------------------------------------------------------------- the handover the attacks aim at (confirmed: it has its Journal Entry)
    HC = send(U["mgr_a"], wa, 1234.56, U["accu"], note=f"{NOTE} handover for the D-036 attacks")["name"]
    JE = confirm(U["accu"], HC, 1234.56)["journal_entry"]
    fresh()
    S = Web(U["sysmgr"])
    A = Web(U["acc"])
    check("http_sysmgr_logged_in_positive_control", lambda: (S.login == 200 and S.me() == U["sysmgr"], f"login {S.login} me={S.me()} {S.login_text[:80]}"))
    check("http_accountant_logged_in_positive_control", lambda: (A.login == 200 and A.me() == U["acc"], f"login {A.login} me={A.me()}"))
    O = Web(owner) if owner_http else None
    if O is not None:
        check("http_owner_logged_in_positive_control", lambda: (O.login == 200 and O.me() == owner, f"login {O.login} {O.login_text[:80]}"))
    HM = [NOTE, "1234.56", "1,234.56"]                                # what a leak of the handover would show
    JM = [f"PARIS cash handover {HC}", "1234.56", "1,234.56"]         # what a leak of its Journal Entry / GL rows would show
    hfields = ["name", "amount", "note", "difference", "journal_entry"]
    hflt = [["name", "=", HC]]
    routes = {
        "resource_list": lambda w: w.get(f"/api/resource/{DT}", fields=hfields, filters=hflt),
        "resource_document": lambda w: w.get(f"/api/resource/{DT}/{HC}"),
        "v2_document": lambda w: w.get(f"/api/v2/document/{DT}/{HC}"),
        "v2_list": lambda w: w.get(f"/api/v2/document/{DT}", fields=hfields, filters=hflt),
        "reportview_get": lambda w: w.post("/api/method/frappe.desk.reportview.get", doctype=DT,
                                           fields=[f"`tab{DT}`.`name`", f"`tab{DT}`.`amount`", f"`tab{DT}`.`note`"], filters=hflt),
        "client_get_list": lambda w: w.get("/api/method/frappe.client.get_list", doctype=DT, fields=hfields, filters=hflt),
        "client_get_value": lambda w: w.get("/api/method/frappe.client.get_value", doctype=DT, fieldname=["amount", "note"], filters={"name": HC}),
        "client_get": lambda w: w.get("/api/method/frappe.client.get", doctype=DT, name=HC),
        "form_load_getdoc": lambda w: w.get("/api/method/frappe.desk.form.load.getdoc", doctype=DT, name=HC),
        "printview_html_and_style": lambda w: w.get("/api/method/frappe.www.printview.get_html_and_style", doc=DT, name=HC, print_format="Standard"),
        "search_link": lambda w: w.get("/api/method/frappe.desk.search.search_link", doctype=DT, txt=HC),
    }
    for key, fn in routes.items():
        check(f"c1_http_sysmgr_{key}_hidden", lambda fn=fn, key=key: hidden(fn(S), HM + ([HC] if key in ("resource_list", "v2_list", "search_link") else [])))
        check(f"c1_http_accountant_{key}_positive_control", lambda fn=fn, key=key: shown(fn(A), HM + ([HC] if key == "search_link" else [])))
    check("c1_http_sysmgr_client_get_count_zero_or_refused", lambda: (lambda r: (r.status_code != 200 or _msg(r) == 0, _short(r)))(
        S.get("/api/method/frappe.client.get_count", doctype=DT, filters=hflt)))
    check("c1_http_accountant_client_get_count_positive_control", lambda: (lambda r: (r.status_code == 200 and _msg(r) == 1, _short(r)))(
        A.get("/api/method/frappe.client.get_count", doctype=DT, filters=hflt)))
    # the print view page (/printview): a separate session each, so a page that creates a CSRF token never touches the API sessions above
    SP, AP = Web(U["sysmgr"]), Web(U["acc"])
    check("c1_http_sysmgr_printview_page_hidden", lambda: hidden(SP.page("/printview", doctype=DT, name=HC, format="Standard", no_letterhead=1), HM, empty=False))
    check("c1_http_accountant_printview_page_positive_control", lambda: shown(AP.page("/printview", doctype=DT, name=HC, format="Standard", no_letterhead=1), HM))
    # global search: the handover doctype has no global-search field, so nothing of it is indexed for anyone; the sysmgr's searches return nothing of it
    meta = frappe.get_meta(DT)
    check("c1_handover_not_indexed_in_global_search", lambda: (not [f.fieldname for f in meta.fields if f.get("in_global_search")]
                                                               and not frappe.db.sql("select 1 from `__global_search` where doctype = %s limit 1", DT), ""))
    for text in (NOTE, HC, "1234.56"):
        check(f"c1_http_sysmgr_global_search_{'note' if text == NOTE else ('name' if text == HC else 'amount')}_hidden",
              lambda text=text: hidden(S.get("/api/method/frappe.utils.global_search.search", text=text, limit=50), [NOTE, HC], empty=False))
    check("c1_http_sysmgr_global_search_in_doctype_hidden", lambda: hidden(S.get("/api/method/frappe.utils.global_search.search", text=HC, doctype=DT, limit=50),
                                                                         [NOTE, HC], empty=False))
    check("c1_http_sysmgr_module_method_pending_list_refused", lambda: (lambda r: (r.status_code == 403 and "COMPANY_FIGURES" in r.text and HC not in r.text, _short(r)))(
        S.get("/api/method/paris_erp.cash_handover.pending_list")))
    # the Journal Entry / GL rows the handover links
    jflt = [["user_remark", "like", f"%{HC}%"]]
    jroutes = {
        "je_resource_document": lambda w: w.get(f"/api/resource/Journal Entry/{JE}"),
        "je_v2_document": lambda w: w.get(f"/api/v2/document/Journal Entry/{JE}"),
        "je_resource_list": lambda w: w.get("/api/resource/Journal Entry", fields=["name", "total_debit", "user_remark"], filters=jflt),
        "je_client_get_list": lambda w: w.get("/api/method/frappe.client.get_list", doctype="Journal Entry", fields=["name", "total_debit", "user_remark"], filters=jflt),
        "je_client_get_value": lambda w: w.get("/api/method/frappe.client.get_value", doctype="Journal Entry", fieldname=["total_debit", "user_remark"],
                                               filters={"name": JE}),
        "je_reportview_get": lambda w: w.post("/api/method/frappe.desk.reportview.get", doctype="Journal Entry",
                                              fields=["`tabJournal Entry`.`name`", "`tabJournal Entry`.`total_debit`", "`tabJournal Entry`.`user_remark`"], filters=jflt),
        "je_printview_html_and_style": lambda w: w.get("/api/method/frappe.www.printview.get_html_and_style", doc="Journal Entry", name=JE, print_format="Standard"),
        "gl_resource_list": lambda w: w.get("/api/resource/GL Entry", fields=["account", "debit", "credit", "remarks", "voucher_no"], filters=[["voucher_no", "=", JE]]),
        "gl_client_get_list": lambda w: w.get("/api/method/frappe.client.get_list", doctype="GL Entry", fields=["account", "debit", "credit", "remarks", "voucher_no"],
                                              filters=[["voucher_no", "=", JE]]),
        "gl_reportview_get": lambda w: w.post("/api/method/frappe.desk.reportview.get", doctype="GL Entry",
                                              fields=["`tabGL Entry`.`account`", "`tabGL Entry`.`debit`", "`tabGL Entry`.`remarks`"], filters=[["voucher_no", "=", JE]]),
    }
    for key, fn in jroutes.items():
        check(f"c1_http_sysmgr_{key}_hidden", lambda fn=fn, key=key: hidden(fn(S), JM + ([JE] if "list" in key or "reportview" in key else [])))
        check(f"c1_http_accountant_{key}_positive_control", lambda fn=fn: shown(fn(A), JM))
    check("c1_http_sysmgr_je_printview_page_hidden", lambda: hidden(SP.page("/printview", doctype="Journal Entry", name=JE, format="Standard", no_letterhead=1), JM, empty=False))
    check("c1_http_accountant_je_printview_page_positive_control", lambda: shown(AP.page("/printview", doctype="Journal Entry", name=JE, format="Standard", no_letterhead=1), JM))
    if O is not None:
        check("c1_http_owner_reads_the_handover_positive_control", lambda: shown(O.get(f"/api/resource/{DT}/{HC}"), [NOTE]))
    # ---------------------------------------------------------------- claim 2: a difference is never a silent loss
    fresh()
    cash0, treas0 = book(cash), book(treas)
    HD = send(U["mgr_a"], wa, 1000, U["accu"], note=f"TEST F25G {TAG} difference case")["name"]
    fresh()
    R = Web(U["accu"])
    rd = R.post("/api/method/paris_erp.cash_handover.confirm", name=HD, amount_received=900, note="TEST F25G one hundred missing")
    fresh()
    check("c2_receiver_confirms_900_of_1000_over_http", lambda: (rd.status_code == 200 and get(HD, "status") == "Confirmed with Difference", _short(rd)))
    JD = get(HD, "journal_entry")
    def je_lines():
        je = frappe.get_doc("Journal Entry", JD)
        lines = {(a.account, round(flt(a.debit), 2), round(flt(a.credit), 2)) for a in je.accounts}
        return lines == {(treas, 900.0, 0.0), (cash, 0.0, 900.0)} and je.docstatus == 1, f"{JD} {lines}"
    check("c2_journal_posts_the_counted_amount_only", je_lines)
    check("c2_journal_entry_balanced", lambda: (lambda je: (abs(flt(je.total_debit) - flt(je.total_credit)) < 0.005 and abs(flt(je.total_debit) - 900) < 0.005,
                                                            f"{je.total_debit} / {je.total_credit}"))(frappe.get_doc("Journal Entry", JD)))
    def gl_balanced():
        r = frappe.db.sql("select coalesce(sum(debit), 0), coalesce(sum(credit), 0), count(*) from `tabGL Entry` where voucher_no = %s and is_cancelled = 0", JD)[0]
        return abs(flt(r[0]) - flt(r[1])) < 0.005 and abs(flt(r[0]) - 900) < 0.005 and r[2] == 2, str(r)
    check("c2_gl_rows_balanced", gl_balanced)
    def company_balanced():
        r = frappe.db.sql("select coalesce(sum(debit), 0) - coalesce(sum(credit), 0) from `tabGL Entry` where company = %s and is_cancelled = 0", COMPANY)[0][0]
        return abs(flt(r)) < 0.01, f"company debit - credit = {flt(r):.2f}"
    check("c2_company_books_balanced", company_balanced)
    check("c2_branch_cash_down_by_the_counted_amount_only_shortage_stays_in_branch_cash",
          lambda: (abs((cash0 - book(cash)) - 900) < 0.005 and abs((book(treas) - treas0) - 900) < 0.005 and abs(flt(get(HD, "difference")) - 100) < 0.005,
                   f"cash {cash0}->{book(cash)} treasury {treas0}->{book(treas)} difference {get(HD, 'difference')}"))
    def owner_sees():
        if O is not None:
            r = O.get(f"/api/resource/{DT}/{HD}")
            d = (_msg(r) or {}) if r.status_code == 200 else {}
            return (r.status_code == 200 and abs(flt(d.get("difference")) - 100) < 0.005 and d.get("status") == "Confirmed with Difference"
                    and abs(flt(d.get("amount_received")) - 900) < 0.005), "http " + _short(r)
        d = as_user(owner, lambda: frappe.client.get(DT, HD))
        return abs(flt(d.get("difference")) - 100) < 0.005 and d.get("status") == "Confirmed with Difference", "in-process (owner designated before this run)"
    check("c2_owner_reads_the_difference", owner_sees)
    def owner_lists():
        names = as_user(owner, lambda: frappe.get_list(DT, filters={"status": "Confirmed with Difference", "difference": ["!=", 0]}, pluck="name", limit_page_length=0))
        return HD in names and HC not in names, f"{len(names)} with a difference"
    check("c2_owner_lists_every_handover_with_a_difference", owner_lists)
    def desk_alert():
        rows = frappe.get_all("Notification Log", filters={"for_user": owner, "document_name": HD}, fields=["subject"])
        return any("1,000.00" in r.subject and "900.00" in r.subject for r in rows), str([r.subject for r in rows])[:200]
    check("c2_owner_desk_alert_with_both_amounts", desk_alert)
    def whatsapp():
        rows = frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", f"%{HD}%"]}, fields=["status", "message"])
        return any(r.status == "Pending" and "1,000.00" in r.message and "900.00" in r.message and "100.00" in r.message for r in rows), str(len(rows))
    check("c2_owner_whatsapp_queued_pending_with_the_difference", whatsapp)
    def logged():
        rows = frappe.get_all("PARIS Audit Log", filters={"reference_name": HD, "event": "handover_difference"}, fields=["name", "details"])
        return any('"difference": 100' in (r.details or "") or "100.0" in (r.details or "") for r in rows), str(rows)[:200]
    check("c2_difference_logged_with_the_amount", logged)
    check("c2_owner_reads_the_difference_log", lambda: as_user(owner, lambda: bool(frappe.get_list("PARIS Audit Log", filters={"reference_name": HD,
                                                                                                                            "event": "handover_difference"}))))
    check("c2_sender_told_of_the_difference", lambda: bool(frappe.get_all("Notification Log", filters={"for_user": U["mgr_a"], "document_name": HD}, limit=1)))
    check("c2_exact_confirmation_raises_no_difference_alert_control",
          lambda: (not frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", f"%{HC}%"]}, limit=1)
                   and not frappe.get_all("PARIS Audit Log", filters={"reference_name": HC, "event": "handover_difference"}, limit=1)
                   and get(HC, "status") == "Confirmed" and not flt(get(HC, "difference")), ""))
    # ---------------------------------------------------------------- claim 4: pending_list for a branch-restricted manager
    HA = send(U["mgr_a"], wa, 20, U["accu"])["name"]
    HB = send(U["mgr_b"], wb, 21, U["accu"])["name"]
    fresh()
    M = Web(U["mgr_a"])
    def mgr_none():
        r = M.get("/api/method/paris_erp.cash_handover.pending_list")
        rows = (_msg(r) or {}).get("rows", []) if r.status_code == 200 else None
        names = {x["name"] for x in rows or []}
        return (rows is not None and HA in names and HB not in names and all(x.get("branch") == wa for x in rows)), f"{_short(r)[:60]} {sorted(names)[:6]}"
    check("c4_http_manager_pending_list_none_gives_his_branch_only", mgr_none)
    check("c4_http_manager_pending_list_other_branch_refused", lambda: (lambda r: (r.status_code == 403 and "NOT_YOUR_BRANCH" in r.text and HB not in r.text, _short(r)))(
        M.get("/api/method/paris_erp.cash_handover.pending_list", branch=wb)))
    check("c4_manager_pending_list_other_branch_refused_in_process", lambda: refused(lambda: as_user(U["mgr_a"], lambda: CH.pending_list(branch=wb)), "NOT_YOUR_BRANCH"))
    check("c4_http_manager_pending_list_own_branch_positive_control", lambda: (lambda r: (r.status_code == 200 and HA in r.text and HB not in r.text, _short(r)[:80]))(
        M.get("/api/method/paris_erp.cash_handover.pending_list", branch=wa)))
    check("c4_http_accountant_pending_list_other_branch_positive_control", lambda: (lambda r: (r.status_code == 200 and HB in r.text and HA not in r.text, _short(r)[:80]))(
        A.get("/api/method/paris_erp.cash_handover.pending_list", branch=wb)))
    # ---------------------------------------------------------------- claim 3a: two sessions confirm the same handover at the same moment
    R2 = Web(U["accu"])
    def race_confirm():
        out = []
        for i in range(3):
            h = send(U["mgr_a"], wa, 40 + i, U["accu"])["name"]
            fresh()
            gate, res = threading.Barrier(2), [None, None]
            def go(k, w, h=h, gate=gate, res=res, amount=40 + i):
                gate.wait()
                res[k] = w.post("/api/method/paris_erp.cash_handover.confirm", name=h, amount_received=amount)
            ts = [threading.Thread(target=go, args=(0, R)), threading.Thread(target=go, args=(1, R2))]
            [t.start() for t in ts]
            [t.join(180) for t in ts]
            fresh()
            codes = [r.status_code if r is not None else None for r in res]
            wins = codes.count(200)
            loser = [r for r in res if r is not None and r.status_code != 200]
            ok = wins == 1 and len(jes_of(h)) == 1 and get(h, "status") == "Confirmed" and loser and ("BAD_MOVE" in loser[0].text or "Deadlock" in loser[0].text
                                                                                                         or "Lock wait" in loser[0].text or "TimestampMismatch" in loser[0].text)
            out.append((h, codes, len(jes_of(h)), get(h, "status"), ok))
        return all(x[-1] for x in out), str([x[:4] for x in out])
    check("c3_two_sessions_confirm_the_same_handover_once_one_journal_entry", race_confirm)
    # ---------------------------------------------------------------- claim 3b: sends that together exceed the branch cash
    # D-113 (Michael, 13 Dec 2026, "اختار التنبيه"): a send over the branch cash the books show (less the pending handovers) is KEPT and the
    # owner is ALERTED, no longer refused. D-072: the V25 checks c3_two_simultaneous_sends_over_the_branch_cash_second_refused and
    # c3_send_over_what_is_left_of_the_branch_cash_refused are replaced by the checks below, because the owner changed the rule; the lock
    # that makes the figure exact stays, and is now checked by "exactly one of two simultaneous over-sends raises the alert".
    fresh()
    left = []
    def over_marks(n):
        audit = frappe.get_all("PARIS Audit Log", filters={"reference_name": n, "event": "handover_over_cash"}, pluck="name")
        desk = frappe.get_all("Notification Log", filters={"for_user": owner, "document_name": n}, pluck="subject")
        wa_ = frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", f"%{n}%"]}, fields=["status"])
        return audit, desk, wa_
    def within():
        r = send(U["mgr_a"], wa, 1, U["accu"])
        left.append(r["name"])
        fresh()
        audit, desk, wa_ = over_marks(r["name"])
        ok = get(r["name"], "status") == "Pending" and not r.get("over_branch_cash") and not audit and not desk and not wa_
        return ok, f"{r} audit {len(audit)} desk {len(desk)} whatsapp {len(wa_)}"
    check("c3_send_within_the_branch_cash_positive_control_no_over_cash_alert", within)
    def race_send():
        avail = round(book(cash) - pending_sum(cash), 2)
        amt = round(avail * 0.6, 2)
        if amt > 10 ** 8 or amt <= 1:
            return False, f"available {avail} out of the range this check can test"
        M2 = Web(U["mgr_a"])
        gate, res = threading.Barrier(2), [None, None]
        def go(k, w):
            gate.wait()
            res[k] = w.post("/api/method/paris_erp.cash_handover.send", branch=wa, amount=amt, to_kind="Main Treasury", to_user=U["accu"])
        ts = [threading.Thread(target=go, args=(0, M)), threading.Thread(target=go, args=(1, M2))]
        [t.start() for t in ts]
        [t.join(180) for t in ts]
        fresh()
        names = []
        for r in res:
            if r is not None and r.status_code == 200:
                names.append((_msg(r) or {}).get("name"))
        left.extend(names)
        codes = [r.status_code if r is not None else None for r in res]
        marks = {n: over_marks(n) for n in names}
        alerted = [n for n in names if marks[n][0] and marks[n][1]]
        flagged = [(_msg(r) or {}).get("over_branch_cash") for r in res if r is not None and r.status_code == 200]
        ok = (codes.count(200) == 2 and len(names) == 2 and all(get(n, "status") == "Pending" for n in names)
              and len(alerted) == 1 and sum(1 for n in names if marks[n][0]) == 1 and flagged.count(True) == 1)
        return ok, f"available {avail} two sends of {amt}: {codes} alerted {len(alerted)} flags {flagged} pending {pending_sum(cash)} book {book(cash)}"
    check("c3_two_simultaneous_sends_over_the_branch_cash_both_kept_exactly_one_owner_alert", race_send)
    def sequential():
        avail = round(book(cash) - pending_sum(cash), 2)
        r = send(U["mgr_a"], wa, round(max(avail, 0) + 1, 2), U["accu"])
        left.append(r["name"])
        fresh()
        audit, desk, wa_ = over_marks(r["name"])
        ok = (get(r["name"], "status") == "Pending" and r.get("over_branch_cash") is True and len(audit) == 1 and len(desk) == 1
              and len(wa_) == 1 and wa_[0]["status"] == "Pending")
        return ok, f"available {avail}: {r} audit {len(audit)} desk {desk[:1]} whatsapp {wa_}"
    check("c3_send_over_what_is_left_of_the_branch_cash_kept_pending_and_owner_alerted", sequential)
    def no_balance_to_sender():
        r = send(U["mgr_a"], wa, round(max(book(cash) - pending_sum(cash), 0) + 2, 2), U["accu"])
        left.append(r["name"])
        fresh()
        figures = {f"{book(cash):,.2f}", f"{round(book(cash), 2)}", f"{round(book(cash) - pending_sum(cash), 2)}"}
        return set(r) <= {"name", "status", "over_branch_cash"} and not any(x in str(r) for x in figures), str(r)
    check("c3_over_cash_answer_to_the_sender_shows_no_book_balance_d035", no_balance_to_sender)
    def sender_not_alerted_as_owner():
        n = left[-1]
        return not frappe.get_all("Notification Log", filters={"for_user": U["mgr_a"], "document_name": n, "subject": ["like", "%over%"]}, limit=1), n
    check("c3_over_cash_alert_goes_to_the_owner_not_the_sender", sender_not_alerted_as_owner)
    # ---------------------------------------------------------------- cleanup: the pending ones of this run are withdrawn (no ledger)
    for n in left + [HA, HB]:
        try:
            who = frappe.db.get_value(DT, n, "from_user")
            if n and get(n, "status") == "Pending":
                as_user(who, lambda n=n: CH.cancel(n, "TEST F25G cleanup of this run"))
        except Exception as e:  # noqa: BLE001
            _info(f"{n} not cancelled: {_err(e)}")
    fresh()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f25g_runtime", "exec"), {"__name__": "__paris_f25g__"})

print("INFO paris_f25g end of script", flush=True)
