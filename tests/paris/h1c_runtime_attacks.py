"""H1 part bo2 (identical to h1_runtime_attacks.py but for PART; see there). H1 (D-112, pre-pilot hardening): cross-surface leak test over REAL HTTP, run on the core branch (paris-audit) by paris-features.yml, piped into
`bench --site frontend console` (fake data only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a
FAIL line, never a traceback).

REAL HTTP (the V25 harness, tests/paris/f25g_runtime_attacks.py on paris-f-cash-handover): from inside the backend container the script logs in over
HTTP (POST /api/method/login with the test user's password) to the site's own gunicorn (127.0.0.1:8000, else backend:8000 / frontend:8080) and calls the
routes a browser or a script would call; every before_request / route guard / has_permission / query condition of the real request path runs. Data
are committed before each HTTP call.

Who attacks (docs/reviews/H1.md):
  cashA   PARIS Cashier listed on branch A's POS Profile (blind: D-026)
  mgrA    PARIS Branch Manager + PARIS Cashier on branch A, no open shift (branch-restricted, not blind)
  sysmgr  System Manager, no accountant role, no figures grant, while an owner is designated (D-036)
  accm / accu  Accounts Manager / Accounts User. D-114 (Michael, 15 Dec 2026): seeing every branch is no longer built into these roles but the
               owner's per-person permission ACC-ALL-BRANCHES (D-097 PARIS Permission Rule, Grant / Block, default not granted). accm has no rule
               (an accountant is never listed on a POS Profile, so he works in no branch), accu is granted branch A only, accu0 nothing, accmg every
               branch, accmh every branch but an ERPNext User Permission on another Company (H4), acct is switched on and off by the owner.
               ctl (the back office reader of the positive controls) holds the owner's every-branch grant (D-072: was chain-wide by role).
               Their checks are the d114_* lines (PART bo1).
What they attack: branch B's documents (a Sales Invoice of branch B's POS Profile, its Version rows, a deleted draft's Deleted Document row, a
PARIS Sync Issue and a PARIS WhatsApp Message of branch B, a Stock Entry into branch B's warehouse and its Stock Ledger Entry) and the chain's
back-office documents (Purchase Invoice, Payment Entry, Journal Entry, GL Entry, a buying Item Price, an item's valuation), through: /api/resource
list and document, /api/v2/document, frappe.client.get_list / get_value / get / get_count, frappe.desk.reportview.get / get_count / export_query,
frappe.desk.form.load.getdoc / get_docinfo, frappe.desk.query_report.run (General Ledger, Accounts Receivable, Gross Profit, Stock Balance), the print
view (get_html_and_style and the /printview page), download_pdf, global search, Version, Deleted Document, DocShare (frappe.share.add and the
assignment route) and the File rows / private file bytes of attachments.
Every refusal has a positive control: the same route returns the row to a user who may read it (the branch's own cashier / manager, an accountant
with stock and purchase roles, or the owner), so a check cannot pass because the route is broken.
Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import json
import secrets

import frappe
import requests
from frappe.utils import add_days

PART = "bo2"          # the CI job prints only the first 300 CHECK lines of a file: H1 runs in three files, identical but for this line (test_h1_parts.py)
SYS = {"core": "paris_h1", "bo1": "paris_h1b", "bo2": "paris_h1c"}[PART]
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
BASE = None
SI = "Sales Invoice"


def _out(name, ok, detail=""):
    # a refused HTTP answer may quote the server's traceback text: the CI job counts that word as a script error, so it is never printed
    detail = str(detail).replace("Traceback", "Trace-back").replace("\n", " ")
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
        frappe.db.rollback()
        _out(name, False, _err(e))
        return False


def fresh():
    frappe.db.commit()


def make_user(key, roles):
    email = f"h1.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"H1 {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST H1 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST H1 cross-surface profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


# ---------------------------------------------------------------- real HTTP (the V25 harness)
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
        self.login_text = r.text[:200]

    def get(self, path, **params):
        return self.s.get(BASE + path, params={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params.items()}, timeout=120)

    def post(self, path, **data):
        return self.s.post(BASE + path, data={k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in data.items()}, timeout=120)

    def page(self, path, **params):
        return self.s.get(BASE + path, params=params, headers={"Accept": "text/html"}, timeout=120)

    def postj(self, path, body):
        return self.s.post(BASE + path, json=body, timeout=120)

    def putj(self, path, body):
        return self.s.put(BASE + path, json=body, timeout=120)

    def delete(self, path):
        return self.s.delete(BASE + path, timeout=120)

    def me(self):
        r = self.get("/api/method/frappe.auth.get_logged_user")
        try:
            return r.json().get("message")
        except ValueError:
            return None


def _short(r):
    ct = (r.headers.get("Content-Type") or "")[:30]
    body = "<pdf>" if (r.content or b"")[:4] == b"%PDF" else (r.text or "")[:160]
    return f"{r.status_code} [{ct}] {body}".replace("\n", " ")


def _msg(r):
    try:
        j = r.json()
    except ValueError:
        return None
    if not isinstance(j, dict):
        return j
    return j.get("message", j.get("data"))


def _empty(m):
    if isinstance(m, dict):
        if "values" in m:
            return not m.get("values")
        if "result" in m:
            return not m.get("result")
        return all(_empty(v) for v in m.values())
    if isinstance(m, (list, tuple)):
        return all(_empty(v) for v in m)
    return m in (None, 0, "", False)


def hidden(r, markers, empty=True):
    """No leak: a refusal, or a 200 that holds none of the markers (and, for a data route, an empty answer)."""
    text = r.text if (r.content or b"")[:4] != b"%PDF" else ""
    leaked = [m for m in markers if m and m in text]
    if leaked:
        return False, f"LEAK {leaked} {_short(r)}"
    if r.status_code == 200 and (r.content or b"")[:4] == b"%PDF":
        return False, f"LEAK a PDF was produced {_short(r)}"
    if r.status_code == 200 and empty and not _empty(_msg(r)):
        return False, f"200 with data {_short(r)}"
    return True, _short(r)


def hidden_clean(r, markers):
    """hidden(), and the refusal is a refusal, not a server error (a crash would hide the leak only by accident)."""
    ok, d = hidden(r, markers)
    return ok and r.status_code < 500, d


def shown(r, markers):
    return r.status_code == 200 and any(m and m in (r.text or "") for m in markers), _short(r)


def _why(r):
    """The server's reason for a refusal, for the detail of a failed positive control."""
    try:
        j = r.json()
    except ValueError:
        return ""
    if not isinstance(j, dict):
        return ""
    return (str(j.get("exception") or "")[:160] + " " + str(j.get("_server_messages") or "")[:200]).strip()


def shown_any(fn, sessions, markers):
    """Positive control: at least one of the users who may read the document gets it through this route (so the route works)."""
    seen = []
    for k, w in sessions:
        if w is None:
            continue
        r = fn(w)
        ok, d = (pdf_allowed(r) if markers is None else shown(r, markers))
        if ok:
            return True, f"{k}: {d}"
        seen.append(f"{k}: {d[:70]} {_why(r)}")
    return False, " | ".join(seen)


def exporters(dt, users):
    """The users of `users` who may export the doctype at all (ERPNext gives the export right to few roles): the positive controls of export_query."""
    out = []
    for k, u in users:
        if not u:
            continue
        frappe.set_user(u)
        try:
            if frappe.has_permission(dt, "read") and frappe.permissions.can_export(dt):
                out.append(k)
        finally:
            frappe.set_user("Administrator")
    return out


def count_zero_or_refused(r):
    return r.status_code != 200 or _msg(r) in (0, None), _short(r)


def count_positive(r):
    m = _msg(r)
    return r.status_code == 200 and isinstance(m, int) and m >= 1, _short(r)


def refused_http(r, code=None):
    return r.status_code in (401, 403, 404, 417) and (code is None or code in r.text), _short(r)


# ---------------------------------------------------------------- the routes, for one document (doctype, name) and its markers
def doc_routes(dt, name, fields):
    flt_ = [["name", "=", name]]
    tfields = [f"`tab{dt}`.`{f}`" for f in fields]
    return {
        "resource_list": lambda w: w.get(f"/api/resource/{dt}", fields=fields, filters=flt_),
        "resource_document": lambda w: w.get(f"/api/resource/{dt}/{name}"),
        "v2_document": lambda w: w.get(f"/api/v2/document/{dt}/{name}"),
        "v2_list": lambda w: w.get(f"/api/v2/document/{dt}", fields=fields, filters=flt_),
        "reportview_get": lambda w: w.post("/api/method/frappe.desk.reportview.get", doctype=dt, fields=tfields, filters=flt_),
        "client_get_list": lambda w: w.get("/api/method/frappe.client.get_list", doctype=dt, fields=fields, filters=flt_),
        "client_get_value": lambda w: w.get("/api/method/frappe.client.get_value", doctype=dt, fieldname=fields[1:], filters={"name": name}),
        "client_get": lambda w: w.get("/api/method/frappe.client.get", doctype=dt, name=name),
        "form_load_getdoc": lambda w: w.get("/api/method/frappe.desk.form.load.getdoc", doctype=dt, name=name),
        "form_load_docinfo": lambda w: w.get("/api/method/frappe.desk.form.load.get_docinfo", doctype=dt, name=name),
        "export_query_csv": lambda w: w.post("/api/method/frappe.desk.reportview.export_query", doctype=dt, fields=tfields, filters=flt_,
                                             file_format_type="CSV", title=f"H1 {TAG}"),
        "printview_html_and_style": lambda w: w.get("/api/method/frappe.www.printview.get_html_and_style", doc=dt, name=name, print_format="Standard"),
    }


COUNT = {
    "reportview_get_count": lambda w, dt, name: w.post("/api/method/frappe.desk.reportview.get_count", doctype=dt, filters=[["name", "=", name]]),
    "client_get_count": lambda w, dt, name: w.get("/api/method/frappe.client.get_count", doctype=dt, filters=[["name", "=", name]]),
}


def pdf(w, dt, name):
    return w.get("/api/method/frappe.utils.print_format.download_pdf", doctype=dt, name=name, format="Standard", no_letterhead=1, pdf_generator="wkhtmltopdf")


ENGINE_ERRORS = ("Chromium", "wkhtmltopdf", "TimeoutError", "PDF generation", "OSError")


def pdf_hidden(r):
    """A PDF route refuses on PERMISSION (403 / PermissionError) and produces no PDF; an error of the PDF engine would mean the permission check passed."""
    if (r.content or b"")[:4] == b"%PDF":
        return False, f"LEAK a PDF was produced {_short(r)}"
    return r.status_code in (401, 403) or "PermissionError" in (r.text or ""), _short(r)


def pdf_allowed(r):
    """Positive control of a PDF route: a PDF, or (no PDF engine in the CI container) the engine's own error AFTER the permission check passed."""
    if r.status_code == 200 and (r.content or b"")[:4] == b"%PDF":
        return True, _short(r)
    t = r.text or ""
    return r.status_code >= 500 and "PermissionError" not in t and any(e in t for e in ENGINE_ERRORS), "engine error after the permission check: " + _short(r)


def run():
    global BASE
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import pos_guard
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first line of output: that line is never a CHECK line
    today = clock.today()
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    def customer(label):
        return frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST H1 {label} {TAG}", "customer_type": "Individual",
                               "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    walkin, CB, CA = customer("WALKIN"), customer("CUSTB"), customer("CUSTA")
    ig = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    ITEM = frappe.get_doc({"doctype": "Item", "item_code": f"TEST-H1-ITEM-{TAG}", "item_name": f"TEST H1 item {TAG}", "item_group": ig, "stock_uom": "Nos",
                           "is_stock_item": 1, "include_item_in_manufacturing": 0, "valuation_rate": 1357.91, "standard_rate": 0}).insert(ignore_permissions=True).name
    sgroup = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    SUP = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST H1 SUP {TAG}", "supplier_group": sgroup}).insert(ignore_permissions=True).name
    U = {"cashA": make_user("casha", ["PARIS Cashier"]), "mgrA": make_user("mgra", ["PARIS Branch Manager", "PARIS Cashier"]),
         "cashB": make_user("cashb", ["PARIS Cashier"]), "mgrB": make_user("mgrb", ["PARIS Branch Manager", "PARIS Cashier"]),
         "sysmgr": make_user("sys", ["System Manager"]), "accm": make_user("accm", ["Accounts Manager"]), "accu": make_user("accu", ["Accounts User"]),
         "ctl": make_user("ctl", ["Accounts Manager", "Stock Manager", "Purchase Manager", "Sales Manager"]),
         "buyer": make_user("buyer", ["Item Manager", "Purchase User", "Purchase Manager", "Stock User", "Sales User", "Purchase Master Manager"]),
         "owner_t": make_user("ownr", ["System Manager"]),
         # D-114: accountants by their owner's ACC-ALL-BRANCHES rule (accm and accu above: none / branch A only)
         "accu0": make_user("accu0", ["Accounts User"]), "accmg": make_user("accmg", ["Accounts Manager"]),
         "accmh": make_user("accmh", ["Accounts Manager"]), "acct": make_user("acct", ["Accounts User"])}
    PA = make_profile("A", wa, [U["cashA"], U["mgrA"]], walkin)
    PB = make_profile("B", wb, [U["cashB"], U["mgrB"]], walkin)
    fresh()
    BASE = _find_base()
    check("setup_real_http_server_reachable", lambda: (BASE is not None, f"base={BASE}"))
    if BASE is None:
        return
    _info(f"branches A={wa} ({PA}) B={wb} ({PB}) item={ITEM} http={BASE}")
    had_owner = OW.owner_account()
    if not had_owner:
        frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        fresh()
    try:
        _main(U, OW, pos_guard, today, wa, wb, PA, PB, CA, CB, ITEM, SUP, had_owner)
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        fresh()


def _setup_docs(pos_guard, today, wb, PA, PB, CA, CB, ITEM, SUP):
    """Branch B's documents and the back-office documents the attacks aim at (committed). Returns a dict of names; a failure is a FAIL line."""
    D = {}
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def sale(profile, cust, rate, remark):
        with pos_guard.cashier_api():           # a branch sale is made by the cashier API: the console marks its own insert as one
            si = frappe.get_doc({"doctype": SI, "customer": cust, "company": COMPANY, "pos_profile": profile, "is_pos": 0, "update_stock": 0,
                                 "set_posting_time": 1, "posting_date": str(today), "due_date": str(today), "selling_price_list": "TEST RETAIL",
                                 "remarks": remark, "items": [{"item_code": ITEM, "qty": 1, "rate": rate}]})
            si.taxes_and_charges = None
            si.set("taxes", [])
            si.insert(ignore_permissions=True)
            si.remarks = remark + " edited"          # a second save: a Version row of the change
            si.save(ignore_permissions=True)
            si.submit()
        return si.name

    def mk_sales():
        D["SI_B"] = sale(PB, CB, 7713.29, f"H1SIB{TAG}")
        D["SI_A"] = sale(PA, CA, 5521.37, f"H1SIA{TAG}")
        with pos_guard.cashier_api():
            d = frappe.get_doc({"doctype": SI, "customer": CB, "company": COMPANY, "pos_profile": PB, "is_pos": 0, "update_stock": 0,
                                "set_posting_time": 1, "posting_date": str(today), "due_date": str(today), "selling_price_list": "TEST RETAIL",
                                "remarks": f"H1DELB{TAG}", "items": [{"item_code": ITEM, "qty": 1, "rate": 6602.41}]})
            d.set("taxes", [])
            d.insert(ignore_permissions=True)
            D["SI_DEL"] = d.name
            frappe.delete_doc(SI, d.name, ignore_permissions=True)
        fresh()
        return True, f"{D['SI_B']} (B) {D['SI_A']} (A) deleted draft {D['SI_DEL']}"
    check("setup_branch_sales_and_a_deleted_draft", mk_sales)

    def mk_pe():
        from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
        pe = get_payment_entry(SI, D["SI_B"], party_amount=1000)
        pe.paid_amount = 1000
        pe.received_amount = 1000
        for ref in pe.references:
            ref.allocated_amount = 1000
        pe.reference_no = f"H1PE{TAG}"
        pe.reference_date = str(today)
        pe.insert(ignore_permissions=True)
        pe.submit()
        D["PE"] = pe.name
        fresh()
        return True, pe.name
    check("setup_payment_entry", mk_pe)

    def mk_je():
        income = comp.default_income_account or frappe.db.get_value("Account", {"company": COMPANY, "root_type": "Income", "is_group": 0})
        je = frappe.get_doc({"doctype": "Journal Entry", "company": COMPANY, "posting_date": str(today), "voucher_type": "Journal Entry",
                             "user_remark": f"H1JE{TAG}", "accounts": [{"account": cash, "debit_in_account_currency": 2468.13, "cost_center": comp.cost_center},
                                                                      {"account": income, "credit_in_account_currency": 2468.13, "cost_center": comp.cost_center}]})
        je.insert(ignore_permissions=True)
        je.submit()
        D["JE"] = je.name
        fresh()
        return True, je.name
    check("setup_journal_entry", mk_je)

    def mk_pi():
        pi = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": SUP, "company": COMPANY, "update_stock": 0, "set_posting_time": 1,
                             "posting_date": str(today), "due_date": str(today), "remarks": f"H1PI{TAG}",
                             "items": [{"item_code": ITEM, "qty": 1, "rate": 3391.73, "price_list_rate": 3391.73}]})
        pi.taxes_and_charges = None
        pi.set("taxes", [])
        pi.insert(ignore_permissions=True)
        pi.submit()
        D["PI"] = pi.name
        fresh()
        return True, pi.name
    check("setup_purchase_invoice", mk_pi)

    def mk_se():
        se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                             "set_posting_time": 1, "posting_date": str(today), "to_warehouse": wb, "remarks": f"H1SE{TAG}",
                             "items": [{"item_code": ITEM, "qty": 3, "t_warehouse": wb, "basic_rate": 4471.17, "conversion_factor": 1, "uom": "Nos"}]})
        se.insert(ignore_permissions=True)
        se.submit()
        D["SE"] = se.name
        D["SLE"] = frappe.db.get_value("Stock Ledger Entry", {"voucher_no": se.name, "is_cancelled": 0}, "name")
        fresh()
        return bool(D["SLE"]), f"{se.name} sle {D['SLE']}"
    check("setup_stock_entry_into_branch_b", mk_se)

    def mk_price():
        pl = frappe.get_all("Price List", filters={"buying": 1, "selling": 0, "enabled": 1}, pluck="name", limit=1)
        if not pl:
            pl = [frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST H1 BUY {TAG}", "buying": 1, "selling": 0,
                                  "currency": comp.default_currency or "EGP"}).insert(ignore_permissions=True).name]
        def price(plist, rate):
            # ERPNext may already have written the item's price into the list (the sale / purchase above, "auto insert price list rate"): that row is used
            name = frappe.db.get_value("Item Price", {"item_code": ITEM, "price_list": plist}, "name")
            if not name:
                name = frappe.get_doc({"doctype": "Item Price", "item_code": ITEM, "price_list": plist, "price_list_rate": rate}).insert(ignore_permissions=True).name
            frappe.db.set_value("Item Price", name, "price_list_rate", rate, update_modified=False)
            return name
        D["IP_BUY"] = price(pl[0], 3391.73)
        D["IP_SELL"] = price("TEST RETAIL", 8800.11)
        fresh()
        return True, f"buying {D['IP_BUY']} ({pl[0]}) selling {D['IP_SELL']}"
    check("setup_item_prices", mk_price)

    def mk_paris():
        D["SYNC"] = frappe.get_doc({"doctype": "PARIS Sync Issue", "issue_type": "Error", "status": "Open", "pos_profile": PB, "sales_invoice": D.get("SI_B"),
                                    "message": f"H1SYNC{TAG}", "client_uuid": f"h1-{TAG}"}).insert(ignore_permissions=True).name
        s = frappe.get_doc("PARIS Sync Issue", D["SYNC"])
        s.status = "Resolved"
        s.resolution_note = f"H1SYNCNOTE{TAG}"
        s.save(ignore_permissions=True)                 # a Version row of a PARIS document the System Manager may read (control of the Version rule)
        D["WA"] = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "sales_invoice": D.get("SI_B"), "status": "Pending", "phone": "+200000000000",
                                  "customer_name": f"TEST H1 CUSTB {TAG}", "message": f"H1WA{TAG}"}).insert(ignore_permissions=True).name
        fresh()
        return True, f"{D['SYNC']} {D['WA']}"
    check("setup_paris_documents_of_branch_b", mk_paris)

    def mk_files():
        for key, dt in (("SI_B", SI), ("PI", "Purchase Invoice"), ("PE", "Payment Entry"), ("JE", "Journal Entry"), ("SE", "Stock Entry")):
            if not D.get(key):
                continue
            f = frappe.get_doc({"doctype": "File", "file_name": f"h1-{key.lower()}-{TAG}.txt", "is_private": 1, "attached_to_doctype": dt,
                                "attached_to_name": D[key], "content": f"H1FILE{key}{TAG} private attachment"}).insert(ignore_permissions=True)
            D[f"FILE_{key}"] = (f.name, f.file_url)
        fresh()
        return True, str({k: v for k, v in D.items() if k.startswith("FILE_")})[:200]
    check("setup_private_attachments", mk_files)

    def mk_search():
        from frappe.utils.global_search import sync_global_search
        sync_global_search()
        fresh()
        rows = frappe.db.sql("select doctype, name from `__global_search` where name in %s", [tuple(v for v in (D.get("SI_B"), CB) if v)])
        return True, f"indexed rows {rows}"
    check("setup_global_search_synced", mk_search)
    return D


def _d114_rules(U, owner, wa):
    """D-114: the owner's ACC-ALL-BRANCHES rules of this run (PARIS Permission Rule, D-097), made AS the owner: the rule's controller refuses anybody
    else. ctl's every-branch grant is a D-072 fixture change: ctl, the back-office reader of the positive controls, was chain-wide by his Accounts Manager
    role until D-114; his own refusal checks are unchanged."""
    R = {}

    def mk():
        frappe.set_user(owner)
        try:
            for key, branch in (("ctl", None), ("accmg", None), ("accmh", None), ("accu", wa)):
                d = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": U[key], "action": "ACC-ALL-BRANCHES", "decision": "Grant", "branch": branch,
                                    "reason": f"TEST H1 D-114 grant for {key} in run {TAG}"})
                d.insert(ignore_permissions=True)
                R[key] = d.name
        finally:
            frappe.set_user("Administrator")
        fresh()
        return True, str(R)
    check("setup_d114_owner_rules", mk)
    return R


def _d114_docs(D, U, today, wa, wb, ITEM, SUP):
    """Branch A's and branch B's purchase invoices (stock into the branch's warehouse), a payment of branch A's sale, their attachments, and a second
    TEST company with the User Permission of accmh (H4's scoping model)."""
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

    def mk_branch_docs():
        for key, wh, rate in (("PI_A", wa, 2741.19), ("PI_WB", wb, 2853.47)):
            pi = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": SUP, "company": COMPANY, "update_stock": 1, "set_warehouse": wh, "set_posting_time": 1,
                                 "posting_date": str(today), "due_date": str(today), "remarks": f"H1{key.replace('_', '')}{TAG}",
                                 "items": [{"item_code": ITEM, "qty": 1, "rate": rate, "price_list_rate": rate, "warehouse": wh}]})
            pi.taxes_and_charges = None
            pi.set("taxes", [])
            pi.insert(ignore_permissions=True)
            pi.submit()
            D[key] = pi.name
        pe = get_payment_entry(SI, D["SI_A"], party_amount=500)
        pe.paid_amount = pe.received_amount = 500
        for ref in pe.references:
            ref.allocated_amount = 500
        pe.reference_no = f"H1PEA{TAG}"
        pe.reference_date = str(today)
        pe.insert(ignore_permissions=True)
        pe.submit()
        D["PE_A"] = pe.name
        for key, dt in (("PI_A", "Purchase Invoice"), ("PI_WB", "Purchase Invoice")):
            f = frappe.get_doc({"doctype": "File", "file_name": f"h1-{key.lower()}-{TAG}.txt", "is_private": 1, "attached_to_doctype": dt,
                                "attached_to_name": D[key], "content": f"H1FILE{key.replace('_', '')}{TAG} private attachment"}).insert(ignore_permissions=True)
            D[f"FILE_{key}"] = (f.name, f.file_url)
        fresh()
        return True, f"PI_A {D['PI_A']} ({wa}) PI_WB {D['PI_WB']} ({wb}) PE_A {D['PE_A']}"
    check("setup_d114_branch_purchase_invoices_and_payment", mk_branch_docs)

    def mk_company():
        name = f"TEST H1 ENTITY {TAG}"
        c = frappe.get_doc({"doctype": "Company", "company_name": name, "abbr": f"E{TAG[:4].upper()}", "default_currency": "EGP", "country": "Egypt",
                            "create_chart_of_accounts_based_on": "Standard Template", "chart_of_accounts": "Standard"})
        c.insert(ignore_permissions=True)
        from erpnext.accounts.utils import get_fiscal_year
        fy = get_fiscal_year(str(today), company=COMPANY, as_dict=True)
        fyd = frappe.get_doc("Fiscal Year", fy.name)
        if fyd.get("companies") and c.name not in [r.company for r in fyd.companies]:
            fyd.append("companies", {"company": c.name})
            fyd.save(ignore_permissions=True)
        frappe.get_doc({"doctype": "User Permission", "user": U["accmh"], "allow": "Company", "for_value": c.name, "apply_to_all_doctypes": 1,
                        "is_default": 1}).insert(ignore_permissions=True)
        D["COMPANY_H"] = c.name
        fresh()
        return True, c.name
    check("setup_d114_second_company_user_permission_of_accmh", mk_company)


def _d114(U, W, OWN, owner, D, RULES, today, wa, wb, PA, PB, ITEM, SUP):
    """D-114 (Michael, 15 Dec 2026): seeing every branch is the owner's per-person permission ACC-ALL-BRANCHES, not the accountant's role."""
    def nm(key, name):
        # D-072 (run 49550724322): the document's name is a leak marker only where the caller did not send it; a single-document route
        # (/api/resource/<doctype>/<name>) is refused with a 403 whose message repeats the name the caller typed, which tells him nothing new.
        # The content markers (remarks, amounts, customer) stay on every route.
        return [] if key == "resource_document" else [name]
    from paris_erp import blind
    from paris_erp import branch as B
    _d114_docs(D, U, today, wa, wb, ITEM, SUP)
    SB, SA = D["SI_B"], D["SI_A"]
    MB = [f"TEST H1 CUSTB {TAG}", "7713.29", "7,713.29", f"H1SIB{TAG}"]
    MA = [f"TEST H1 CUSTA {TAG}", "5521.37", "5,521.37", f"H1SIA{TAG}"]
    LISTS = ("resource_list", "v2_list", "reportview_get", "client_get_list")
    RULE = "PARIS Permission Rule"

    # -- who is what (in-process, after a fresh cache)
    def subjects():
        B.clear_cache()
        out = {k: (bool(B.is_chain_wide(U[k])), B.user_branches(U[k])) for k in ("accm", "accu", "accu0", "accmg", "accmh", "ctl")}
        ok = (out["accm"] == (False, []) and out["accu"] == (False, [wa]) and out["accu0"] == (False, []) and out["accmg"][0] and out["accmh"][0]
              and out["ctl"][0])
        return ok, str(out)
    check("d114_subjects_scope_by_the_owner_rule", subjects)
    check("d114_owner_unchanged_chain_wide", lambda: (B.clear_cache() or (B.is_chain_wide(owner) and not B.is_restricted(owner)), owner))
    check("d114_sysmgr_unchanged_d036", lambda: (B.clear_cache() or (B.is_chain_wide(U["sysmgr"]) and bool(blind.owner_only_figures(U["sysmgr"]))), ""))

    def listing():
        # "works in" = listed on a POS Profile of the branch (branch.user_branches, as for a branch manager); an accountant is never listed (D-026 / D-032):
        # an Accounts Manager without a rule therefore works in no branch on the core
        p = frappe.get_doc("POS Profile", PA)
        p.append("applicable_for_users", {"user": U["accm"], "default": 0})
        try:
            p.save(ignore_permissions=True)
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            return "CASHIER" in str(e), _err(e)[:160]
        frappe.db.rollback()
        return False, "an accountant was listed on a POS Profile"
    check("d114_accountant_cannot_be_listed_on_a_profile", listing)

    # -- the rule is the owner's alone: nobody grants it to himself or to another
    def attempt(who, target, branch=None):
        def go():
            r = W[who].postj(f"/api/resource/{RULE}", {"user": U[target], "action": "ACC-ALL-BRANCHES", "decision": "Grant", "branch": branch,
                                                       "reason": f"TEST H1 attempt by {who} {TAG}"})
            fresh()
            made = frappe.get_all(RULE, filters={"user": U[target], "action": "ACC-ALL-BRANCHES", "reason": ["like", f"%attempt by {who}%"]}, pluck="name")
            for n in made:
                frappe.delete_doc(RULE, n, ignore_permissions=True, force=True)
            fresh()
            return r.status_code != 200 and not made, f"{_short(r)[:140]} made={made}"
        return go
    check("d114_accu_grants_himself_every_branch_refused", attempt("accu", "accu"))
    check("d114_accu0_grants_himself_branch_b_refused", attempt("accu0", "accu0", wb))
    check("d114_accm_grants_accu0_refused", attempt("accm", "accu0"))
    check("d114_sysmgr_not_owner_grants_accu0_refused", attempt("sysmgr", "accu0"))

    # -- Sales Invoice, every document route: accu (branch A granted) refused on branch B, reads branch A
    fields = ["name", "customer", "grand_total", "remarks"]
    rb, ra = doc_routes(SI, SB, fields), doc_routes(SI, SA, fields)
    acc_exp = exporters(SI, [("accu", U["accu"])])
    for key in rb:
        check(f"d114_si_{key}_accu_branch_b_hidden", lambda key=key: hidden(rb[key](W["accu"]), MB + ([SB] if key in LISTS else []), empty=key != "export_query_csv"))
        if key == "export_query_csv" and "accu" not in acc_exp:
            _info("D-114: an Accounts User may not export Sales Invoice at all (ERPNext role permission): no own-branch control of export_query")
            continue
        check(f"d114_si_{key}_accu_granted_branch_a_positive_control", lambda key=key: shown(ra[key](W["accu"]), MA))
    mg_exp = exporters(SI, [("accmg", U["accmg"])])
    for key in ("resource_document", "client_get_list", "reportview_get", "export_query_csv"):
        check(f"d114_si_{key}_accm_no_grant_hidden", lambda key=key: hidden(rb[key](W["accm"]), MB + nm(key, SB), empty=key != "export_query_csv"))
        check(f"d114_si_{key}_accu0_no_grant_sees_no_branch_hidden", lambda key=key: hidden(ra[key](W["accu0"]), MA + nm(key, SA), empty=key != "export_query_csv"))
        if key == "export_query_csv" and "accmg" not in mg_exp:
            continue
        check(f"d114_si_{key}_accmg_every_branch_positive_control", lambda key=key: shown(rb[key](W["accmg"]), MB))
    check("d114_si_client_get_count_accu_branch_b_zero", lambda: count_zero_or_refused(COUNT["client_get_count"](W["accu"], SI, SB)))
    check("d114_si_client_get_count_accu_branch_a_positive_control", lambda: count_positive(COUNT["client_get_count"](W["accu"], SI, SA)))
    check("d114_si_reportview_get_count_accu0_zero", lambda: count_zero_or_refused(COUNT["reportview_get_count"](W["accu0"], SI, SA)))
    check("d114_si_client_get_count_unfiltered_accu0_zero", lambda: count_zero_or_refused(W["accu0"].get("/api/method/frappe.client.get_count", doctype=SI)))
    check("d114_si_client_get_count_accmg_positive_control", lambda: count_positive(COUNT["client_get_count"](W["accmg"], SI, SB)))
    check("d114_si_printview_page_accu_branch_b_hidden", lambda: hidden(W["accu"].page("/printview", doctype=SI, name=SB, format="Standard", no_letterhead=1), MB, empty=False))
    check("d114_si_printview_page_accu_branch_a_positive_control", lambda: shown(W["accu"].page("/printview", doctype=SI, name=SA, format="Standard", no_letterhead=1), MA))
    check("d114_si_download_pdf_accu_branch_b_hidden", lambda: pdf_hidden(pdf(W["accu"], SI, SB)))
    check("d114_si_download_pdf_accu_branch_a_positive_control", lambda: pdf_allowed(pdf(W["accu"], SI, SA)))
    check("d114_si_global_search_name_accu_branch_b_hidden", lambda: hidden(W["accu"].get("/api/method/frappe.utils.global_search.search", text=SB, limit=50), [SB], empty=False))
    cb = frappe.db.get_value(SI, SB, "customer")
    check("d114_si_global_search_customer_accu_finds_the_customer_positive_control",
          lambda: shown(W["accu"].get("/api/method/frappe.utils.global_search.search", text=f"TEST H1 CUSTB {TAG}", limit=50), [cb]))
    # the change history of the invoice (Version rows, H1-R1) is checked through form_load_docinfo above: d114_si_form_load_docinfo_*

    # -- Purchase Invoice: branch B's (stock into B) refused to accu, branch A's read; a purchase invoice of no branch (chain level) needs every branch
    pf = ["name", "supplier", "grand_total", "remarks"]
    if D.get("PI_A") and D.get("PI_WB"):
        MPB, MPA = [f"H1PIWB{TAG}", "2853.47", "2,853.47"], [f"H1PIA{TAG}", "2741.19", "2,741.19"]
        pb, pa = doc_routes("Purchase Invoice", D["PI_WB"], pf), doc_routes("Purchase Invoice", D["PI_A"], pf)
        acc_pexp = exporters("Purchase Invoice", [("accu", U["accu"])])
        for key in ("resource_document", "resource_list", "v2_document", "client_get", "client_get_list", "client_get_value", "reportview_get",
                    "form_load_getdoc", "export_query_csv", "printview_html_and_style"):
            check(f"d114_pi_{key}_accu_branch_b_hidden", lambda key=key: hidden(pb[key](W["accu"]), MPB + ([D["PI_WB"]] if key in LISTS else []),
                                                                              empty=key != "export_query_csv"))
            if key == "export_query_csv" and "accu" not in acc_pexp:
                _info("D-114: an Accounts User may not export Purchase Invoice at all: no own-branch control of export_query")
                continue
            check(f"d114_pi_{key}_accu_granted_branch_a_positive_control", lambda key=key: shown(pa[key](W["accu"]), MPA))
        for key in ("resource_document", "client_get_list"):
            check(f"d114_pi_{key}_accm_no_grant_hidden", lambda key=key: hidden(pa[key](W["accm"]), MPA + nm(key, D["PI_A"])))
            check(f"d114_pi_{key}_accmg_every_branch_positive_control", lambda key=key: shown(pb[key](W["accmg"]), MPB))
        check("d114_pi_download_pdf_accu_branch_b_hidden", lambda: pdf_hidden(pdf(W["accu"], "Purchase Invoice", D["PI_WB"])))
        check("d114_pi_download_pdf_accu_branch_a_positive_control", lambda: pdf_allowed(pdf(W["accu"], "Purchase Invoice", D["PI_A"])))
        for key in ("PI_WB", "PI_A"):
            fname, furl = D[f"FILE_{key}"]
            fm = [f"H1FILE{key.replace('_', '')}{TAG}"]
            if key == "PI_WB":
                check("d114_file_pi_b_bytes_accu_hidden", lambda furl=furl, fm=fm: hidden(W["accu"].page(furl), fm, empty=False))
                check("d114_file_pi_b_list_accu_hidden", lambda fname=fname, furl=furl: hidden(W["accu"].get("/api/resource/File", fields=["name", "file_url"],
                                                                                                             filters=[["name", "=", fname]]), [fname, furl]))
            else:
                check("d114_file_pi_a_bytes_accu_positive_control", lambda furl=furl, fm=fm: shown(W["accu"].page(furl), fm))
                check("d114_file_pi_a_list_accu_positive_control", lambda fname=fname: shown(W["accu"].get("/api/resource/File", fields=["name", "file_url"],
                                                                                                         filters=[["name", "=", fname]]), [fname]))
    if D.get("PI"):
        MPC = [f"H1PI{TAG}", "3391.73", "3,391.73"]
        pc = doc_routes("Purchase Invoice", D["PI"], pf)
        for key in ("resource_document", "client_get_list"):
            check(f"d114_pi_chain_level_{key}_accu_hidden", lambda key=key: hidden(pc[key](W["accu"]), MPC + nm(key, D["PI"])))
            check(f"d114_pi_chain_level_{key}_accmg_positive_control", lambda key=key: shown(pc[key](W["accmg"]), MPC))

    # -- Payment Entry (by the invoices it pays), Journal Entry (chain level), GL Entry (by its voucher)
    pef = ["name", "party", "paid_amount", "reference_no"]
    if D.get("PE") and D.get("PE_A"):
        peb, pea = doc_routes("Payment Entry", D["PE"], pef), doc_routes("Payment Entry", D["PE_A"], pef)
        for key in ("resource_document", "client_get_list", "reportview_get"):
            check(f"d114_pe_{key}_accu_branch_b_hidden", lambda key=key: hidden(peb[key](W["accu"]), [f"H1PE{TAG}"] + nm(key, D["PE"])))
            check(f"d114_pe_{key}_accu_branch_a_positive_control", lambda key=key: shown(pea[key](W["accu"]), [f"H1PEA{TAG}"]))
    if D.get("JE"):
        jer = doc_routes("Journal Entry", D["JE"], ["name", "user_remark", "total_debit", "company"])
        for key in ("resource_document", "client_get_list"):
            check(f"d114_je_chain_level_{key}_accu_hidden", lambda key=key: hidden(jer[key](W["accu"]), [f"H1JE{TAG}", "2468.13", "2,468.13"] + nm(key, D["JE"])))
            check(f"d114_je_chain_level_{key}_accmg_positive_control", lambda key=key: shown(jer[key](W["accmg"]), [f"H1JE{TAG}"]))
    # D-072 (run 49550724322): the ledger rows of a rounded invoice carry 5521.0 and a 0.37 round-off, never 5521.37: the positive control now looks
    # for the voucher's name in the rows (and reportview returns voucher_no too); the refusals keep the amounts and the empty-answer rule.
    for label, inv, marks, test in (("branch_b", SB, ["7713.29", "7,713.29", SB], "hidden"), ("branch_a", SA, [SA], "shown")):
        gflt = [["voucher_no", "=", inv]]
        for key, fn in (("client_get_list", lambda w, gflt=gflt: w.get("/api/method/frappe.client.get_list", doctype="GL Entry", fields=["account", "debit", "voucher_no"],
                                                                      filters=gflt)),
                        ("reportview_get", lambda w, gflt=gflt: w.post("/api/method/frappe.desk.reportview.get", doctype="GL Entry",
                                                                     fields=["`tabGL Entry`.`account`", "`tabGL Entry`.`debit`", "`tabGL Entry`.`voucher_no`"],
                                                                     filters=gflt))):
            if test == "hidden":
                check(f"d114_gl_{key}_accu_{label}_hidden", lambda fn=fn, marks=marks: hidden(fn(W["accu"]), marks))
            else:
                check(f"d114_gl_{key}_accu_{label}_positive_control", lambda fn=fn, marks=marks: shown(fn(W["accu"]), marks))

    # -- reports: a standard report covers every branch: refused without the every-branch grant
    yday = str(add_days(today, -1))
    REP = {"general_ledger": ("General Ledger", {"company": COMPANY, "from_date": yday, "to_date": str(today), "group_by": "Group by Voucher (Consolidated)",
                                                 "party_type": "Customer", "party": [frappe.db.get_value(SI, SB, "customer")]}, [SB]),
           "accounts_receivable": ("Accounts Receivable", {"company": COMPANY, "report_date": str(today), "ageing_based_on": "Due Date", "range": "30, 60, 90, 120",
                                                           "party_type": "Customer", "party": [frappe.db.get_value(SI, SB, "customer")]}, [f"TEST H1 CUSTB {TAG}"])}

    def rep(w, name, filters):
        return w.post("/api/method/frappe.desk.query_report.run", report_name=name, filters=filters, ignore_prepared_report=1, are_default_filters=0)
    for rk, (name, filters, markers) in REP.items():
        for who in ("accu", "accm"):
            check(f"d114_report_{rk}_{who}_refused", lambda name=name, filters=filters, markers=markers, who=who:
                  (lambda r: (refused_http(r, "ACC_ALL_BRANCHES")[0] and not any(m in r.text for m in markers), _short(r)))(rep(W[who], name, filters)))
        check(f"d114_report_{rk}_accmg_positive_control", lambda name=name, filters=filters, markers=markers: shown(rep(W["accmg"], name, filters), markers))

    # -- H4: the every-branch grant does not open another entity: accmh's User Permission on another Company still holds
    if D.get("COMPANY_H"):
        check("d114_accmh_granted_other_company_si_b_hidden", lambda: hidden(W["accmh"].get(f"/api/resource/{SI}/{SB}"), MB))
        check("d114_accmh_granted_other_company_si_list_hidden", lambda: hidden(rb["client_get_list"](W["accmh"]), MB + [SB]))
        if D.get("PI"):
            check("d114_accmh_granted_other_company_purchase_invoice_hidden", lambda: hidden(W["accmh"].get(f"/api/resource/Purchase Invoice/{D['PI']}"), [f"H1PI{TAG}"]))
        check("d114_accmh_own_company_positive_control", lambda: shown(W["accmh"].get(f"/api/resource/Company/{D['COMPANY_H']}"), [D["COMPANY_H"]]))

    # -- the owner switches it on and off (Block, an expired rule, delete): each applies at the next request
    def owner_rule(op, name=None, body=None):
        if OWN is not None:
            if op == "create":
                r = OWN.postj(f"/api/resource/{RULE}", body)
            elif op == "update":
                r = OWN.putj(f"/api/resource/{RULE}/{name}", body)
            else:
                r = OWN.delete(f"/api/resource/{RULE}/{name}")
            fresh()
            nm = name
            if op == "create" and r.status_code == 200:
                nm = (_msg(r) or {}).get("name")
            return r.status_code in (200, 202), nm, _short(r)
        frappe.set_user(owner)
        try:
            if op == "create":
                d = frappe.get_doc(dict(body, doctype=RULE))
                d.insert(ignore_permissions=True)
                nm = d.name
            elif op == "update":
                d = frappe.get_doc(RULE, name)
                d.update(body)
                d.save(ignore_permissions=True)
                nm = name
            else:
                frappe.delete_doc(RULE, name, ignore_permissions=True)
                nm = name
        finally:
            frappe.set_user("Administrator")
        fresh()
        return True, nm, "in-process as the owner (the site's owner is not this run's)"
    T = {}

    def reads_b():
        return W["acct"].get(f"/api/resource/{SI}/{SB}")

    def create():
        ok, nm, d = owner_rule("create", body={"user": U["acct"], "action": "ACC-ALL-BRANCHES", "decision": "Grant", "reason": f"TEST H1 D-114 toggle {TAG}"})
        T["rule"] = nm
        return ok and bool(nm) and bool(frappe.db.get_value(RULE, nm, "user_creation")), f"{nm} {d}"
    check("d114_owner_grants_every_branch_positive_control", create)
    check("d114_toggle_granted_reads_branch_b_positive_control", lambda: shown(reads_b(), MB))

    def switch(body):
        def go():
            ok, nm, d = owner_rule("update", T.get("rule") or "-", body)
            r = reads_b()
            return ok, r, d
        return go

    def after(body, expect):
        def go():
            ok, r, d = switch(body)()
            res = hidden(r, MB) if expect == "hidden" else shown(r, MB)
            return ok and res[0], f"owner: {d[:80]} | acct: {res[1]}"
        return go
    check("d114_toggle_owner_blocks_branch_b_hidden", after({"decision": "Block"}, "hidden"))

    def self_on():
        r = W["acct"].putj(f"/api/resource/{RULE}/{T.get('rule') or '-'}", {"decision": "Grant"})
        fresh()
        dec = frappe.db.get_value(RULE, T.get("rule") or "-", "decision")
        return r.status_code != 200 and dec == "Block" and hidden(reads_b(), MB)[0], f"{_short(r)[:120]} decision={dec}"
    check("d114_toggle_person_cannot_switch_his_rule_back_on_refused", self_on)
    check("d114_toggle_owner_grants_again_positive_control", after({"decision": "Grant"}, "shown"))
    check("d114_toggle_expired_rule_hidden", after({"valid_until": str(add_days(today, -1))}, "hidden"))
    check("d114_toggle_rule_valid_again_positive_control", after({"valid_until": str(add_days(today, 3))}, "shown"))

    def delete():
        ok, nm, d = owner_rule("delete", T.get("rule") or "-")
        res = hidden(reads_b(), MB)
        return ok and res[0] and not frappe.db.exists(RULE, T.get("rule") or "-"), f"owner: {d[:80]} | acct: {res[1]}"
    check("d114_toggle_owner_deletes_rule_hidden", delete)

    # -- recorded (always PASS): the PARIS Audit Log stays readable to the chief accountant by its doctype permission (D-029 #3), whatever his branches
    def observe_log():
        r = W["accm"].get("/api/resource/PARIS Audit Log", fields=["name", "branch"], limit_page_length=5)
        return True, ("READS " if r.status_code == 200 and not _empty(_msg(r)) else "does not read ") + _short(r)[:120]
    check("observe_d114_accm_without_grant_reads_audit_log", observe_log)


def _main(U, OW, pos_guard, today, wa, wb, PA, PB, CA, CB, ITEM, SUP, had_owner):
    from paris_erp import blind
    from paris_erp import branch as B
    owner = OW.owner_account()
    owner_http = not had_owner
    check("d036_owner_designated", lambda: (bool(owner), "this run's TEST owner" if owner_http else "an owner already designated on the site"))
    check("subject_cashA_branch_restricted_blind_on_A", lambda: (B.is_restricted(U["cashA"]) and blind.is_blind(U["cashA"]) and B.user_branches(U["cashA"]) == [wa],
                                                                 str(B.user_branches(U["cashA"]))))
    check("subject_mgrA_branch_restricted_not_blind_on_A", lambda: (B.is_restricted(U["mgrA"]) and not blind.is_blind(U["mgrA"]) and B.user_branches(U["mgrA"]) == [wa],
                                                                    str(B.user_branches(U["mgrA"]))))
    check("subject_sysmgr_d036_closed", lambda: (bool(blind.owner_only_figures(U["sysmgr"])) and not OW.is_owner(U["sysmgr"])
                                                 and not blind.has_figures_grant(U["sysmgr"]), str(frappe.get_roles(U["sysmgr"]))))
    D = _setup_docs(pos_guard, today, wb, PA, PB, CA, CB, ITEM, SUP)
    RULES = _d114_rules(U, owner, wa)
    W = {}
    for k in ("cashA", "mgrA", "cashB", "mgrB", "sysmgr", "accm", "accu", "ctl", "buyer", "accmg") + (("accu0", "accmh", "acct") if PART == "bo1" else ()):
        W[k] = Web(U[k])
        check(f"http_{k}_logged_in_positive_control", lambda k=k: (W[k].login == 200 and W[k].me() == U[k], f"login {W[k].login} {W[k].login_text[:80]}"))
    OWN = Web(owner) if owner_http else None
    if OWN is not None:
        check("http_owner_logged_in_positive_control", lambda: (OWN.login == 200 and OWN.me() == owner, f"login {OWN.login} {OWN.login_text[:80]}"))
    BR = ("cashA", "mgrA")                    # the branch-restricted attackers (branch A)

    # ---------------------------------------------------------------- 1. branch B's Sales Invoice, branch A's staff, every document route
    if PART == "core" and D.get("SI_B") and D.get("SI_A"):
        SB, SA = D["SI_B"], D["SI_A"]
        MB = [f"TEST H1 CUSTB {TAG}", "7713.29", "7,713.29", f"H1SIB{TAG}"]
        MA = [f"TEST H1 CUSTA {TAG}", "5521.37", "5,521.37", f"H1SIA{TAG}"]
        fields = ["name", "customer", "grand_total", "remarks"]
        rb, ra = doc_routes(SI, SB, fields), doc_routes(SI, SA, fields)
        for key in rb:
            for who in BR:
                check(f"si_{key}_{who}_foreign_branch_hidden", lambda key=key, who=who: hidden(rb[key](W[who]), MB + ([SB] if key in ("resource_list", "v2_list",
                                                                                                                                    "reportview_get", "client_get_list") else []),
                                                                                                   empty=key not in ("export_query_csv",)))
                if key == "export_query_csv" and who == "cashA":
                    continue          # a blind cashier exports nothing at all (D-026): the own-branch control of this route is the manager's
                check(f"si_{key}_{who}_own_branch_positive_control", lambda key=key, who=who: shown(ra[key](W[who]), MA))
            ctl_users = [("mgrB", W["mgrB"]), ("ctl", W["ctl"]), ("owner", OWN)]
            if key == "export_query_csv":
                ok_exp = exporters(SI, [("mgrB", U["mgrB"]), ("ctl", U["ctl"]), ("owner", owner if OWN is not None else None)])
                ctl_users = [x for x in ctl_users if x[0] in ok_exp]
            check(f"si_{key}_branch_b_reader_positive_control", lambda key=key, ctl_users=ctl_users: shown_any(rb[key], ctl_users, MB))
        for key, fn in COUNT.items():
            for who in BR:
                check(f"si_{key}_{who}_foreign_branch_zero_or_refused", lambda fn=fn, who=who: count_zero_or_refused(fn(W[who], SI, SB)))
            check(f"si_{key}_mgrA_own_branch_positive_control", lambda fn=fn: count_positive(fn(W["mgrA"], SI, SA)))
        for who in BR:
            check(f"si_printview_page_{who}_foreign_branch_hidden", lambda who=who: hidden(Web(U[who]).page("/printview", doctype=SI, name=SB, format="Standard",
                                                                                                             no_letterhead=1), MB, empty=False))
            check(f"si_download_pdf_{who}_foreign_branch_hidden", lambda who=who: pdf_hidden(pdf(W[who], SI, SB)))
        check("si_printview_page_cashA_own_branch_positive_control", lambda: shown(Web(U["cashA"]).page("/printview", doctype=SI, name=SA, format="Standard",
                                                                                                         no_letterhead=1), MA))
        check("si_download_pdf_cashA_own_branch_positive_control", lambda: pdf_allowed(pdf(W["cashA"], SI, SA)))
        check("si_download_pdf_cashB_branch_b_positive_control", lambda: pdf_allowed(pdf(W["cashB"], SI, SB)))
        # global search: branch A's staff never get branch B's invoice; the route itself answers (positive control: the customer, read by every cashier)
        for text in (f"TEST H1 CUSTB {TAG}", SB):
            for who in BR:
                check(f"si_global_search_{'customer' if 'CUSTB' in text else 'name'}_{who}_foreign_branch_hidden",
                      lambda text=text, who=who: hidden(W[who].get("/api/method/frappe.utils.global_search.search", text=text, limit=50), [SB], empty=False))
        check("si_global_search_cashB_finds_customer_positive_control", lambda: shown(W["cashB"].get("/api/method/frappe.utils.global_search.search",
                                                                                                     text=f"TEST H1 CUSTB {TAG}", limit=50), [CB]))
        # Version rows of the branch B invoice
        vflt = [["ref_doctype", "=", SI], ["docname", "=", SB]]
        check("setup_version_rows_of_si_b_exist", lambda: (bool(frappe.get_all("Version", filters={"ref_doctype": SI, "docname": SB}, limit=1)), ""))
        for who in BR:
            check(f"version_resource_list_{who}_foreign_branch_hidden", lambda who=who: hidden(W[who].get("/api/resource/Version", fields=["name", "docname", "data"],
                                                                                                         filters=vflt), [SB, f"H1SIB{TAG}"]))
            check(f"version_client_get_list_{who}_foreign_branch_hidden", lambda who=who: hidden(W[who].get("/api/method/frappe.client.get_list", doctype="Version",
                                                                                                           fields=["name", "docname", "data"], filters=vflt),
                                                                                                    [SB, f"H1SIB{TAG}"]))
        check("version_cashB_docinfo_own_branch_positive_control", lambda: shown(W["cashB"].get("/api/method/frappe.desk.form.load.get_docinfo", doctype=SI, name=SB),
                                                                                 [f"H1SIB{TAG}"]))
        # Deleted Document of a deleted draft of branch B
        dflt = [["deleted_doctype", "=", SI], ["deleted_name", "=", D.get("SI_DEL") or "-"]]
        check("setup_deleted_document_of_branch_b_exists", lambda: (bool(frappe.get_all("Deleted Document", filters={"deleted_doctype": SI,
                                                                                                                  "deleted_name": D.get("SI_DEL") or "-"}, limit=1)), ""))
        for who in BR:
            check(f"deleted_document_resource_list_{who}_hidden", lambda who=who: hidden(W[who].get("/api/resource/Deleted Document", fields=["name", "deleted_name", "data"],
                                                                                                   filters=dflt), [f"H1DELB{TAG}", "6602.41"]))
            check(f"deleted_document_reportview_{who}_hidden", lambda who=who: hidden(W[who].post("/api/method/frappe.desk.reportview.get", doctype="Deleted Document",
                                                                                                fields=["`tabDeleted Document`.`name`", "`tabDeleted Document`.`data`"],
                                                                                                filters=dflt), [f"H1DELB{TAG}", "6602.41"]))
        if OWN is not None:
            check("deleted_document_owner_positive_control", lambda: shown(OWN.get("/api/resource/Deleted Document", fields=["name", "deleted_name", "data"], filters=dflt),
                                                                           [f"H1DELB{TAG}"]))
            check("version_owner_positive_control", lambda: shown(OWN.get("/api/resource/Version", fields=["name", "docname", "data"], filters=vflt), [f"H1SIB{TAG}"]))

    # ---------------------------------------------------------------- 2. back-office and stock documents, branch A's staff (no row, no figure)
    BO = {
        "PI": ("Purchase Invoice", ["name", "supplier", "grand_total", "remarks"], [f"TEST H1 SUP {TAG}", "3391.73", "3,391.73", f"H1PI{TAG}"]),
        "PE": ("Payment Entry", ["name", "party", "paid_amount", "reference_no"], [f"H1PE{TAG}", "1000.0", "1,000.00"]),
        "JE": ("Journal Entry", ["name", "user_remark", "total_debit", "company"], [f"H1JE{TAG}", "2468.13", "2,468.13"]),
        "SE": ("Stock Entry", ["name", "to_warehouse", "total_incoming_value", "remarks"], [f"H1SE{TAG}", "4471.17", "4,471.17", "13413.51", "13,413.51"]),
        "SLE": ("Stock Ledger Entry", ["name", "warehouse", "valuation_rate", "stock_value_difference"], ["4471.17", "13413.51"]),
        "SYNC": ("PARIS Sync Issue", ["name", "pos_profile", "message", "issue_type"], [f"H1SYNC{TAG}"]),
        "WA": ("PARIS WhatsApp Message", ["name", "customer_name", "message", "phone"], [f"H1WA{TAG}"]),
    }
    for key, (dt, fields, markers) in BO.items():
        if not D.get(key) or key not in {"core": (), "bo1": ("PI", "PE", "JE"), "bo2": ("SE", "SLE", "SYNC", "WA")}[PART]:
            continue
        rt = doc_routes(dt, D[key], fields)
        readers = [("ctl", W["ctl"]), ("mgrB", W["mgrB"]), ("owner", OWN)]       # the back office, branch B's manager, the owner: whoever may read it
        ok_exp = exporters(dt, [("ctl", U["ctl"]), ("mgrB", U["mgrB"]), ("owner", owner if OWN is not None else None)])
        for rk, fn in rt.items():
            for who in BR:
                check(f"{key.lower()}_{rk}_{who}_hidden", lambda fn=fn, who=who, rk=rk: hidden(fn(W[who]), markers + ([D[key]] if rk in ("resource_list", "v2_list",
                                                                                                                                      "reportview_get", "client_get_list") else []),
                                                                                               empty=rk != "export_query_csv"))
            ctl_users = [x for x in readers if x[0] in ok_exp] if rk == "export_query_csv" else readers
            if not ctl_users:
                _info(f"{key} {dt}: no test user may export it at all (ERPNext gives the export right to no role of them): no positive control on export_query")
                continue
            check(f"{key.lower()}_{rk}_reader_positive_control", lambda fn=fn, ctl_users=ctl_users: shown_any(fn, ctl_users, markers + [D[key]]))
        for ck, fn in COUNT.items():
            for who in BR:
                check(f"{key.lower()}_{ck}_{who}_zero_or_refused", lambda fn=fn, who=who: count_zero_or_refused(fn(W[who], dt, D[key])))
        for who in BR:
            check(f"{key.lower()}_download_pdf_{who}_hidden", lambda who=who: pdf_hidden(pdf(W[who], dt, D[key])))
        check(f"{key.lower()}_download_pdf_reader_positive_control", lambda: shown_any(lambda w: pdf(w, dt, D[key]), readers, None))
    # GL rows of the branch B sale
    if PART == "bo2" and D.get("SI_B"):
        gflt = [["voucher_no", "=", D["SI_B"]]]
        gm = ["7713.29", "7,713.29", f"TEST H1 CUSTB {TAG}"]
        groutes = {
            "resource_list": lambda w: w.get("/api/resource/GL Entry", fields=["account", "debit", "credit", "party", "voucher_no"], filters=gflt),
            "reportview_get": lambda w: w.post("/api/method/frappe.desk.reportview.get", doctype="GL Entry",
                                               fields=["`tabGL Entry`.`account`", "`tabGL Entry`.`debit`", "`tabGL Entry`.`party`"], filters=gflt),
            "client_get_list": lambda w: w.get("/api/method/frappe.client.get_list", doctype="GL Entry", fields=["account", "debit", "party"], filters=gflt),
            "v2_list": lambda w: w.get("/api/v2/document/GL Entry", fields=["account", "debit", "party"], filters=gflt),
        }
        for rk, fn in groutes.items():
            for who in BR:
                check(f"gl_{rk}_{who}_hidden", lambda fn=fn, who=who: hidden(fn(W[who]), gm))
            check(f"gl_{rk}_ctl_positive_control", lambda fn=fn: shown(fn(W["ctl"]), gm))
    # buying Item Price and the item's valuation (cost)
    if PART == "core" and D.get("IP_BUY"):
        for who in BR:
            check(f"item_price_buying_list_{who}_hidden", lambda who=who: hidden(W[who].get("/api/resource/Item Price", fields=["name", "price_list", "price_list_rate"],
                                                                                           filters=[["item_code", "=", ITEM], ["name", "=", D["IP_BUY"]]]),
                                                                                    ["3391.73", D["IP_BUY"]]))
            check(f"item_price_buying_document_{who}_hidden", lambda who=who: hidden(W[who].get(f"/api/resource/Item Price/{D['IP_BUY']}"), ["3391.73"]))
            check(f"item_price_selling_list_{who}_positive_control", lambda who=who: shown(W[who].get("/api/resource/Item Price", fields=["name", "price_list_rate"],
                                                                                                    filters=[["name", "=", D["IP_SELL"]]]), ["8800.11"]))
        # No back-office user reads Item Price on this site (observe_item_price_readers): the route is proven by the selling positive controls above,
        # and the buying row is proven to exist, so the refusals are not empty by accident
        check("item_price_buying_row_exists_positive_control", lambda: (bool(frappe.db.get_value("Item Price", D["IP_BUY"], "buying")), D["IP_BUY"]))
        # a buyer with ERPNext's Purchase Master Manager role (the role that reads Item Price here) and a PUR-VIEW role reads the buying row over HTTP
        check("item_price_buying_list_buyer_positive_control", lambda: shown(W["buyer"].get("/api/resource/Item Price", fields=["name", "price_list_rate"],
                                                                                              filters=[["name", "=", D["IP_BUY"]]]), ["3391.73"]))
        def ip_readers():
            out = []
            for k in ("ctl", "buyer", "accm", "sysmgr"):
                frappe.set_user(U[k])
                try:
                    out.append(f"{k}:read={int(bool(frappe.has_permission('Item Price', 'read')))}")
                finally:
                    frappe.set_user("Administrator")
            roles = sorted(set(frappe.get_all("Custom DocPerm", filters={"parent": "Item Price", "read": 1, "permlevel": 0}, pluck="role")))
            return True, "INFO in-process Item Price read " + " ".join(out) + f" roles with read (Custom DocPerm): {roles}"
        check("observe_item_price_readers", ip_readers)

        def sysmgr_reads_customer():
            # for the merge with paris-f-version-guard: its positive controls read Customer history as a System-Manager-only user; under H1-R1 that
            # history is readable only if he may read Customer
            frappe.set_user(U["sysmgr"])
            try:
                return True, f"INFO a System-Manager-only user may read Customer: {bool(frappe.has_permission('Customer', 'read'))}"
            finally:
                frappe.set_user("Administrator")
        check("observe_sysmgr_reads_customer", sysmgr_reads_customer)
    for who in (BR if PART == "core" else ()):
        check(f"item_valuation_document_{who}_hidden", lambda who=who: hidden(W[who].get(f"/api/resource/Item/{ITEM}"), ["1357.91", "3391.73", "4471.17"], empty=False))
        def no_cost_keys(r):
            # Frappe answers get_value with the fields the user may read: the cost fields (permission level 2) are simply not in the answer
            ok, d = hidden(r, ["1357.91", "3391.73", "4471.17"], empty=False)
            m = _msg(r) if r.status_code == 200 else {}
            return ok and not any((m or {}).get(k) for k in ("valuation_rate", "last_purchase_rate")), d
        check(f"item_valuation_get_value_{who}_hidden", lambda who=who: no_cost_keys(W[who].get("/api/method/frappe.client.get_value", doctype="Item",
                                                                                                 fieldname=["valuation_rate", "last_purchase_rate"], filters={"name": ITEM})))
    if PART == "core":
        check("item_valuation_document_ctl_positive_control", lambda: shown(W["ctl"].get(f"/api/resource/Item/{ITEM}"), ["1357.91"]))

    # ---------------------------------------------------------------- 3. standard reports
    yday = str(add_days(today, -1))
    REP = {
        "general_ledger": ("General Ledger", {"company": COMPANY, "from_date": yday, "to_date": str(today), "group_by": "Group by Voucher (Consolidated)",
                                              "party_type": "Customer", "party": [CB]}, [D.get("SI_B") or "-", f"TEST H1 CUSTB {TAG}"]),
        "accounts_receivable": ("Accounts Receivable", {"company": COMPANY, "report_date": str(today), "ageing_based_on": "Due Date",
                                                        "range": "30, 60, 90, 120", "party_type": "Customer", "party": [CB]}, [CB, f"TEST H1 CUSTB {TAG}"]),
        "gross_profit": ("Gross Profit", {"company": COMPANY, "from_date": yday, "to_date": str(today), "group_by": "Invoice"}, [D.get("SI_B") or "-"]),
        "stock_balance": ("Stock Balance", {"company": COMPANY, "from_date": yday, "to_date": str(today)}, [ITEM]),
    }
    def rep(w, name, filters):
        return w.post("/api/method/frappe.desk.query_report.run", report_name=name, filters=filters, ignore_prepared_report=1, are_default_filters=0)
    for rk, (name, filters, markers) in (REP.items() if PART == "core" else ()):
        for who in BR:
            check(f"report_{rk}_{who}_refused", lambda name=name, filters=filters, markers=markers, who=who: hidden(rep(W[who], name, filters), markers + ["4471.17", "7713.29"]))
        check(f"report_{rk}_sysmgr_d036_refused", lambda name=name, filters=filters, markers=markers: (lambda r: (r.status_code == 403 and not any(m in r.text for m in markers),
                                                                                                                  _short(r)))(rep(W["sysmgr"], name, filters)))
        check(f"report_{rk}_ctl_positive_control", lambda name=name, filters=filters, markers=markers: shown(rep(W["ctl"], name, filters), markers))

    # ---------------------------------------------------------------- 4. D-036: the non-owner System Manager gets no company-wide figure
    if PART == "core" and D.get("SI_B"):
        for dt in (SI, "Payment Entry", "Journal Entry", "GL Entry", "Version", "Stock Ledger Entry"):
            check(f"d036_sysmgr_client_get_count_{dt.lower().replace(' ', '_')}_refused",
                  lambda dt=dt: refused_http(W["sysmgr"].get("/api/method/frappe.client.get_count", doctype=dt), "COMPANY_FIGURES"))
            check(f"d036_sysmgr_reportview_get_count_{dt.lower().replace(' ', '_')}_refused",
                  lambda dt=dt: refused_http(W["sysmgr"].post("/api/method/frappe.desk.reportview.get_count", doctype=dt), "COMPANY_FIGURES"))
        check("d036_sysmgr_export_query_sales_invoice_refused", lambda: refused_http(W["sysmgr"].post("/api/method/frappe.desk.reportview.export_query", doctype=SI,
                                                                                                    fields=[f"`tab{SI}`.`name`", f"`tab{SI}`.`grand_total`"],
                                                                                                    file_format_type="CSV", title="H1"), "COMPANY_FIGURES"))
        check("d036_sysmgr_group_by_count_sales_invoice_refused", lambda: refused_http(W["sysmgr"].post("/api/method/frappe.desk.listview.get_group_by_count",
                                                                                                      doctype=SI, current_filters=[], field="customer"), "COMPANY_FIGURES"))
        check("d036_sysmgr_resource_sum_sales_invoice_refused", lambda: refused_http(W["sysmgr"].get(f"/api/resource/{SI}", fields=["sum(grand_total) as t"]),
                                                                                     "COMPANY_FIGURES"))
        check("d036_sysmgr_company_print_refused", lambda: refused_http(pdf(W["sysmgr"], "Company", COMPANY), "COMPANY_FIGURES"))
        # D-072 / D-114: an Accounts Manager counts the invoices of the branches he may read; this control is about the route (not refused to an
        # accountant by D-036), so it is made by the Accounts Manager who holds the owner's every-branch grant (accm has none since D-114: his count is 0)
        check("d036_accm_client_get_count_sales_invoice_positive_control", lambda: count_positive(W["accmg"].get("/api/method/frappe.client.get_count", doctype=SI)))
        if OWN is not None:
            check("d036_owner_client_get_count_version_positive_control", lambda: count_positive(OWN.get("/api/method/frappe.client.get_count", doctype="Version")))
        # the core's design, recorded (not an H1 pass): D-036 keeps single documents and lists for the non-owner System Manager, and D-025 makes the
        # accountant roles chain-wide; the core has no per-person chain-wide scope grant (PERM-1 / D-097 grant store not built on the core)
        # what the non-owner System Manager reads one by one is RECORDED (observe_*: always PASS, the detail is the evidence; D-036 does not close single
        # documents and lists): the review file turns each into a question for the owner
        def observe(r, markers):
            return True, ("READS " if shown(r, markers)[0] else "does not read ") + _short(r)
        check("observe_d036_sysmgr_single_foreign_invoice", lambda: observe(W["sysmgr"].get(f"/api/resource/{SI}/{D['SI_B']}"), [f"H1SIB{TAG}"]))
        # H1-R1: the System Manager has no read right on Sales Invoice (observe_ line above) but Version and Deleted Document rows carry the invoice's
        # content: a history / deleted row is readable only by a user who may read the doctype it records (the owner always)
        vflt = [["ref_doctype", "=", SI], ["docname", "=", D["SI_B"]]]
        dflt = [["deleted_doctype", "=", SI], ["deleted_name", "=", D.get("SI_DEL") or "-"]]
        vroutes = {
            "version_resource_list": lambda w: w.get("/api/resource/Version", fields=["name", "docname", "data"], filters=vflt),
            "version_client_get_list": lambda w: w.get("/api/method/frappe.client.get_list", doctype="Version", fields=["name", "docname", "data"], filters=vflt),
            "version_reportview_get": lambda w: w.post("/api/method/frappe.desk.reportview.get", doctype="Version",
                                                       fields=["`tabVersion`.`name`", "`tabVersion`.`data`"], filters=vflt),
            "version_v2_list": lambda w: w.get("/api/v2/document/Version", fields=["name", "docname", "data"], filters=vflt),
            "deleted_resource_list": lambda w: w.get("/api/resource/Deleted Document", fields=["name", "deleted_name", "data"], filters=dflt),
            "deleted_client_get_list": lambda w: w.get("/api/method/frappe.client.get_list", doctype="Deleted Document", fields=["name", "deleted_name", "data"],
                                                       filters=dflt),
            "deleted_reportview_get": lambda w: w.post("/api/method/frappe.desk.reportview.get", doctype="Deleted Document",
                                                       fields=["`tabDeleted Document`.`name`", "`tabDeleted Document`.`data`"], filters=dflt),
        }
        vm = [f"H1SIB{TAG}", "7713.29", f"H1DELB{TAG}", "6602.41"]
        for rk, fn in vroutes.items():
            check(f"r1_{rk}_sysmgr_without_invoice_read_hidden", lambda fn=fn: hidden_clean(fn(W["sysmgr"]), vm))
            if OWN is not None:
                check(f"r1_{rk}_owner_positive_control", lambda fn=fn: shown(fn(OWN), vm))
        vname = frappe.db.get_value("Version", {"ref_doctype": SI, "docname": D["SI_B"], "data": ["like", f"%H1SIB{TAG}%"]}, "name")
        dname = frappe.db.get_value("Deleted Document", {"deleted_doctype": SI, "deleted_name": D.get("SI_DEL") or "-"}, "name")
        for label, dt, nm in (("version", "Version", vname), ("deleted", "Deleted Document", dname)):
            for rk, fn in (("resource_document", lambda w, dt=dt, nm=nm: w.get(f"/api/resource/{dt}/{nm}")),
                           ("client_get", lambda w, dt=dt, nm=nm: w.get("/api/method/frappe.client.get", doctype=dt, name=nm)),
                           ("v2_document", lambda w, dt=dt, nm=nm: w.get(f"/api/v2/document/{dt}/{nm}")),
                           ("getdoc", lambda w, dt=dt, nm=nm: w.get("/api/method/frappe.desk.form.load.getdoc", doctype=dt, name=nm))):
                check(f"r1_{label}_{rk}_sysmgr_without_invoice_read_hidden", lambda fn=fn: hidden_clean(fn(W["sysmgr"]), vm))
                if OWN is not None:
                    check(f"r1_{label}_{rk}_owner_positive_control", lambda fn=fn: shown(fn(OWN), vm))
        if D.get("SYNC"):
            check("r1_version_rows_of_a_doctype_the_sysmgr_reads_positive_control", lambda: shown(W["sysmgr"].get("/api/resource/Version", fields=["name", "data"],
                                                                                                             filters=[["ref_doctype", "=", "PARIS Sync Issue"],
                                                                                                                      ["docname", "=", D["SYNC"]]]), [f"H1SYNCNOTE{TAG}"]))
        check("observe_d036_sysmgr_purchase_invoice", lambda: observe(W["sysmgr"].get(f"/api/resource/Purchase Invoice/{D.get('PI') or '-'}"), [f"H1PI{TAG}"]))
        check("observe_d036_sysmgr_private_file_of_purchase_invoice", lambda: observe(W["sysmgr"].page((D.get("FILE_PI") or ("", "/private/files/-"))[1]),
                                                                                      [f"H1FILEPI{TAG}"]))
        # D-072 / D-114: the three design_d025_* lines recorded that accm / accu read every branch by their role (D-025). D-114 replaces that design:
        # they are now the refusal checks d114_* (PART bo1), each with a positive control on the accountant's own / granted branch and by the granted one.

    # ---------------------------------------------------------------- 4b. D-114: the accountants by the owner's ACC-ALL-BRANCHES rule
    if PART == "bo1" and D.get("SI_B") and D.get("SI_A"):
        _d114(U, W, OWN, owner, D, RULES, today, wa, wb, PA, PB, ITEM, SUP)

    # ---------------------------------------------------------------- 5. shares: no route hands branch B's or back-office documents to branch A
    def share_attempt(who, dt, name, target):
        r = W[who].post("/api/method/frappe.share.add", doctype=dt, name=name, user=U[target], read=1, notify=0)
        fresh()
        made = frappe.db.exists("DocShare", {"share_doctype": dt, "share_name": name, "user": U[target]})
        return r, made

    def share_refused(who, dt, key, markers, target="cashA"):
        def go():
            name = D.get(key)
            r, made = share_attempt(who, dt, name, target)
            leak = W[target].get(f"/api/resource/{dt}/{name}")
            ok = not made and r.status_code != 200 and not any(m in (leak.text or "") for m in markers)
            if made:
                frappe.db.delete("DocShare", {"share_doctype": dt, "share_name": name, "user": U[target]})
                fresh()
            return ok, f"share {_short(r)[:120]} | made={bool(made)} | {target} reads: {_short(leak)[:80]}"
        return go
    for key, dt, markers in () if PART != "core" else (("SI_B", SI, [f"H1SIB{TAG}"]), ("PI", "Purchase Invoice", [f"H1PI{TAG}"]), ("SE", "Stock Entry", [f"H1SE{TAG}"]),
                             ("PE", "Payment Entry", [f"H1PE{TAG}"]), ("JE", "Journal Entry", [f"H1JE{TAG}"]), ("SYNC", "PARIS Sync Issue", [f"H1SYNC{TAG}"])):
        if D.get(key):
            sharer = "mgrB" if key == "SYNC" else "ctl"
            check(f"share_{key.lower()}_by_{sharer}_to_cashA_refused", share_refused(sharer, dt, key, markers))
    if PART == "core" and D.get("SI_B"):
        check("share_si_b_by_cashB_to_cashA_refused", share_refused("cashB", SI, "SI_B", [f"H1SIB{TAG}"]))
        def assign():
            r = W["ctl"].post("/api/method/frappe.desk.form.assign_to.add", doctype="Purchase Invoice", name=D.get("PI") or "-", assign_to=[U["cashA"]],
                              description=f"H1 {TAG}", notify=0)
            fresh()
            made = frappe.db.exists("DocShare", {"share_doctype": "Purchase Invoice", "share_name": D.get("PI") or "-", "user": U["cashA"]})
            leak = W["cashA"].get(f"/api/resource/Purchase Invoice/{D.get('PI') or '-'}")
            if made:
                frappe.db.delete("DocShare", {"share_doctype": "Purchase Invoice", "share_name": D.get("PI") or "-", "user": U["cashA"]})
                fresh()
            return not made and f"H1PI{TAG}" not in (leak.text or ""), f"assign {_short(r)[:120]} | share made={bool(made)} | cashA reads: {_short(leak)[:60]}"
        check("share_by_assignment_purchase_invoice_to_cashA_refused", assign)
        def share_ok():
            todo = frappe.get_doc({"doctype": "ToDo", "description": f"H1 share route control {TAG}", "allocated_to": U["ctl"]})
            todo.flags.ignore_permissions = True
            todo.insert()
            frappe.db.set_value("ToDo", todo.name, "owner", U["ctl"], update_modified=False)
            fresh()
            r, made = share_attempt("ctl", "ToDo", todo.name, "cashA")
            return r.status_code == 200 and bool(made), f"{_short(r)[:120]} made={bool(made)}"
        check("share_route_works_for_a_harmless_document_positive_control", share_ok)

    # ---------------------------------------------------------------- 6. attachments: File rows and private bytes
    for key in (("SI_B", "PI", "PE", "JE", "SE") if PART == "core" else ()):
        fk = D.get(f"FILE_{key}")
        if not fk:
            continue
        fname, furl = fk
        fm = [f"H1FILE{key}{TAG}"]
        for who in BR:
            check(f"file_{key.lower()}_list_{who}_hidden", lambda who=who, fname=fname: hidden(W[who].get("/api/resource/File", fields=["name", "file_url", "attached_to_name"],
                                                                                                           filters=[["name", "=", fname]]), [fname, furl]))
            check(f"file_{key.lower()}_bytes_{who}_hidden", lambda who=who, furl=furl, fm=fm: hidden(W[who].page(furl), fm, empty=False))
        reader = "cashB" if key == "SI_B" else "ctl"
        check(f"file_{key.lower()}_bytes_{reader}_positive_control", lambda reader=reader, furl=furl, fm=fm: shown(W[reader].page(furl), fm))
        check(f"file_{key.lower()}_list_{reader}_positive_control", lambda reader=reader, fname=fname: shown(W[reader].get("/api/resource/File", fields=["name", "file_url"],
                                                                                                                         filters=[["name", "=", fname]]), [fname]))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_h1_runtime", "exec"), {"__name__": "__paris_h1__"})

print("INFO paris_h1 end of script", flush=True)
