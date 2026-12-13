"""H4 (D-112, Gemini risk 9; D-068 (6), D-069, D-081): multi-entity boundaries PROVEN OR DISPROVEN by real checks on a real site, piped into
`bench --site frontend console` by paris-features.yml (fake data only, TEST users with random passwords, a TEST second company made by this run;
only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).

The design (D-068 (6), D-069 A): one ERPNext Company per legal entity. A user is scoped to one entity by an ERPNext User Permission on Company
(apply to all doctypes), the owner's per-person choice. Entity A = the TEST company of the CI site (TEST PARIS GROUP); entity B = a TEST company
this run creates. ua is scoped to A, ub to B; both hold Accounts Manager, Stock User, Sales User and Purchase User (chain-wide in PARIS terms,
so only the entity scope can stop them).

REAL HTTP: from inside the backend container each user logs in with his password (POST /api/method/login) to the site's own gunicorn
(127.0.0.1:8000, else backend:8000 / frontend:8080), as tests/paris/f25g_runtime_attacks.py (V25) does; every before_request / route guard /
has_permission / query condition of the real request path runs. Data are committed before each HTTP call.

Risks (docs/reviews/H4.md):
 R1 a user scoped to entity A reads entity B's invoices, payments, journal entries, stock, accounts or company over REST (resource, v2,
    frappe.client, reportview, form load, link search, stock / account helper methods), reports (General Ledger, Trial Balance, Balance Sheet,
    Profit and Loss, Accounts Receivable / Payable, Sales / Purchase Register, Stock Balance, Stock Ledger) or print (print view, PDF).
    Every refusal has positive controls: ub reads the same B document by the same route, and ua reads his own A document by the same route.
 R2 a user scoped to A posts against B: a B invoice, a submit / change / cancel of a B document, a payment in A allocated to a B invoice, a
    journal entry in A with a B account, a stock entry in A from a B warehouse. Positive controls: the same in A by ua, the same in B by ub.
 R3 inter-entity invoices (ERPNext inter-company: an internal customer in A that represents B, an internal supplier in B that represents A):
    the legit pair keeps both books balanced and the receivable in A equal to the payable in B; a purchase invoice whose price or quantity
    differs from the sales invoice, a second full purchase invoice for the same sales invoice, a purchase line that is not on the sales
    invoice, the reverse direction with a changed price, and cancelling the origin while its counterpart stands are refused; partial purchase
    invoices within the sales invoice and cancelling the dependent first stay allowed (positive controls).
 R4 BELLA (D-081) is a separate instance: no BELLA company and no outbound sync in this instance, and a purchase from supplier BELLA is an
    ordinary document of one company. (The code side, no outbound client in paris_erp, is the pure test tests/paris/test_h4_entities.py.)
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell). This file runs PART "reads" (R1 over REST);
tests/paris/h4b_runtime_attacks.py runs the same SRC with PART "rest" (R1 reports and print, R2, R3, R4); test_h4_entities.py keeps the two SRC equal."""
SRC = r'''
import json
import secrets

import frappe
import requests
from frappe.utils import flt

SYS = "paris_h4"
CA = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
CB = f"TEST H4 ENTITY {TAG}"
ABB = f"H4{TAG.upper()}"
PW = {}
BASE = None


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
        frappe.db.rollback()
        _out(name, False, _err(e))
        return False


def raises(fn, code=None):
    """Refused in process: any exception (a PermissionError or a ValidationError), with the code when one is given; the transaction is rolled back."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    frappe.db.rollback()
    return False, "not refused"


def fresh():
    """End the console's transaction: what it wrote is visible to the server, and its next read sees what the server committed."""
    frappe.db.commit()


def money(x):
    x = round(flt(x), 2)
    return [f"{x:.2f}", f"{x:,.2f}"]


# ---------------------------------------------------------------- real HTTP (as V25)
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
    """One browser-like HTTP session of a user, logged in with his password at /api/method/login (no desk page, so no CSRF token)."""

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

    def post_json(self, path, body):
        return self.s.post(BASE + path, json=body, timeout=120)

    def put_json(self, path, body):
        return self.s.put(BASE + path, json=body, timeout=120)

    def page(self, path, **params):
        return self.s.get(BASE + path, params=params, headers={"Accept": "text/html"}, timeout=120)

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


def _empty(m):
    if isinstance(m, dict):
        if "result" in m:
            return _empty(m.get("result"))
        return not m.get("values") if "values" in m else all(_empty(v) for v in m.values())
    if isinstance(m, (list, tuple)):
        return all(_empty(v) for v in m)
    return m in (None, 0, "", False)


def hidden(r, markers, empty=True):
    """No leak: a refusal, or a 200 that holds none of the markers (and, for a data route, an empty answer)."""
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


# ---------------------------------------------------------------- setup
def make_user(key, roles, company):
    email = f"h4.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"H4 {key}", "send_welcome_email": 0, "new_password": PW[email],
                        "simultaneous_sessions": 10})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    if company:
        frappe.get_doc({"doctype": "User Permission", "user": email, "allow": "Company", "for_value": company, "apply_to_all_doctypes": 1,
                        "is_default": 1}).insert(ignore_permissions=True)
    return email


def leaf(doctype, field):
    return frappe.get_all(doctype, filters={"is_group": 0}, pluck="name", order_by=f"{field} asc", limit=1)[0]


def make_company_b():
    c = frappe.get_doc({"doctype": "Company", "company_name": CB, "abbr": ABB, "default_currency": "EGP", "country": "Egypt",
                        "create_chart_of_accounts_based_on": "Standard Template", "chart_of_accounts": "Standard"})
    c.insert(ignore_permissions=True)
    from erpnext.accounts.utils import get_fiscal_year
    today = frappe.utils.nowdate()
    fy = get_fiscal_year(today, company=CA, as_dict=True)
    fyd = frappe.get_doc("Fiscal Year", fy.name)
    if fyd.get("companies") and CB not in [r.company for r in fyd.companies]:
        fyd.append("companies", {"company": CB})
        fyd.save(ignore_permissions=True)
    return c.name


def entity(company, wh_pref):
    comp = frappe.get_doc("Company", company)
    whs = frappe.get_all("Warehouse", filters={"company": company, "is_group": 0}, pluck="name", order_by="name asc")
    wh = next((w for w in whs if w.startswith(wh_pref)), None) or whs[0]
    income = comp.default_income_account or frappe.get_all("Account", filters={"company": company, "root_type": "Income", "is_group": 0}, pluck="name", limit=1)[0]
    cash = comp.default_cash_account or frappe.get_all("Account", filters={"company": company, "account_type": "Cash", "is_group": 0}, pluck="name", limit=1)[0]
    return frappe._dict(company=company, abbr=comp.abbr, wh=wh, cash=cash, income=income, debtors=comp.default_receivable_account,
                        creditors=comp.default_payable_account, cc=comp.cost_center)


def post_si(E, customer, item, qty, rate, note, submit=True, price_list=None):
    d = frappe.get_doc({"doctype": "Sales Invoice", "company": E.company, "customer": customer, "posting_date": TODAY, "due_date": TODAY, "currency": "EGP",
                        "debit_to": E.debtors, "remarks": note, "cost_center": E.cc,
                        "items": [{"item_code": item, "qty": qty, "rate": rate, "income_account": E.income, "cost_center": E.cc}]})
    if price_list:
        d.selling_price_list = price_list
    d.flags.dont_auto_add_taxes = True
    d.insert(ignore_permissions=True)
    if submit:
        d.submit()
    return d


def post_pi(E, supplier, item, qty, rate, note, submit=True):
    d = frappe.get_doc({"doctype": "Purchase Invoice", "company": E.company, "supplier": supplier, "posting_date": TODAY, "due_date": TODAY, "currency": "EGP",
                        "credit_to": E.creditors, "remarks": note, "bill_no": f"H4-{secrets.token_hex(3)}", "cost_center": E.cc,
                        "items": [{"item_code": item, "qty": qty, "rate": rate, "cost_center": E.cc}]})
    d.flags.dont_auto_add_taxes = True
    d.insert(ignore_permissions=True)
    if submit:
        d.submit()
    return d


def post_pe(si_name, amount, note):
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    pe = get_payment_entry("Sales Invoice", si_name, party_amount=amount)
    pe.reference_no = f"H4-{TAG}"
    pe.reference_date = TODAY
    pe.custom_remarks = 1
    pe.remarks = note
    pe.insert(ignore_permissions=True)
    pe.submit()
    return pe


def post_je(E, amount, note):
    je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": E.company, "posting_date": TODAY, "user_remark": note,
                         "accounts": [{"account": E.cash, "debit_in_account_currency": amount, "cost_center": E.cc},
                                      {"account": E.income, "credit_in_account_currency": amount, "cost_center": E.cc}]})
    je.insert(ignore_permissions=True)
    je.submit()
    return je


def post_se(E, item, qty, rate, note):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": E.company, "posting_date": TODAY, "remarks": note,
                         "items": [{"item_code": item, "qty": qty, "t_warehouse": E.wh, "basic_rate": rate, "cost_center": E.cc}]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se


def gl_net(voucher_no, party):
    r = frappe.db.sql("select coalesce(sum(debit), 0) - coalesce(sum(credit), 0) from `tabGL Entry` where voucher_no = %s and party = %s and is_cancelled = 0",
                      (voucher_no, party))
    return round(flt(r[0][0]), 2)


def company_unbalance(company):
    r = frappe.db.sql("select coalesce(sum(debit), 0) - coalesce(sum(credit), 0) from `tabGL Entry` where company = %s and is_cancelled = 0", company)
    return round(flt(r[0][0]), 2)


def run():
    global BASE, TODAY
    frappe.set_user("Administrator")
    _info(f"run {TAG}")          # the console's prompt is printed before the first line of output: that line is never a CHECK line
    TODAY = frappe.utils.nowdate()
    check("setup_company_b_created", lambda: (make_company_b() == CB and bool(frappe.db.get_value("Company", CB, "default_receivable_account")), CB))
    fresh()
    A, B = entity(CA, "Stores"), entity(CB, "Stores")
    _info(f"A={A} B={B}")
    ig = leaf("Item Group", "name")
    stk = frappe.get_doc({"doctype": "Item", "item_code": f"TEST-H4-STK-{TAG}", "item_name": f"TEST H4 stock {TAG}", "item_group": ig, "stock_uom": "Nos",
                          "is_stock_item": 1, "valuation_rate": 12.34}).insert(ignore_permissions=True).name
    svc = frappe.get_doc({"doctype": "Item", "item_code": f"TEST-H4-SVC-{TAG}", "item_name": f"TEST H4 service {TAG}", "item_group": ig, "stock_uom": "Nos",
                          "is_stock_item": 0}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST H4 Cust {TAG}", "customer_type": "Company", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = leaf("Supplier Group", "name")
    supp = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST H4 Supp {TAG}", "supplier_group": sg}).insert(ignore_permissions=True).name
    A.note, B.note = f"H4ANOTE{TAG}", f"H4BNOTE{TAG}"
    docs = {}
    def posts():
        for E, k in ((A, 0), (B, 1)):
            E.si = post_si(E, cust, svc, 1, (4111.07, 4321.09)[k], E.note).name
            E.si_amt = frappe.db.get_value("Sales Invoice", E.si, "grand_total")
            E.pi = post_pi(E, supp, svc, 1, (3111.06, 3210.98)[k], E.note).name
            E.pi_amt = frappe.db.get_value("Purchase Invoice", E.pi, "grand_total")
            E.pe = post_pe(E.si, (1111.05, 1234.57)[k], E.note).name
            E.pe_amt = frappe.db.get_value("Payment Entry", E.pe, "paid_amount")
            E.je = post_je(E, (2111.04, 2109.87)[k], E.note).name
            E.je_amt = frappe.db.get_value("Journal Entry", E.je, "total_debit")
            E.se = post_se(E, stk, (55, 77)[k], 12.34, E.note).name
            E.se_amt = frappe.db.get_value("Stock Entry", E.se, "total_incoming_value")
            E.se_qty = (55, 77)[k]
            docs[E.company] = [E.si, E.pi, E.pe, E.je, E.se]
        fresh()
        return True, str(docs)
    if not check("setup_documents_posted_in_both_entities", posts):
        return
    U = {"ua": make_user("ua", ["Accounts Manager", "Stock User", "Sales User", "Purchase User"], CA),
         "ub": make_user("ub", ["Accounts Manager", "Stock User", "Sales User", "Purchase User"], CB)}
    fresh()
    BASE = _find_base()
    check("setup_real_http_server_reachable", lambda: (BASE is not None, f"base={BASE}"))
    if BASE is None:
        return
    UA, UB = Web(U["ua"]), Web(U["ub"])
    check("setup_http_a_user_logged_in_positive_control", lambda: (UA.login == 200 and UA.me() == U["ua"], f"login {UA.login} {UA.login_text[:80]}"))
    check("setup_http_b_user_logged_in_positive_control", lambda: (UB.login == 200 and UB.me() == U["ub"], f"login {UB.login} {UB.login_text[:80]}"))
    if PART == "reads":
        r1_reads(A, B, UA, UB, stk)
        return
    r1_reports(A, B, UA, UB)
    r1_print(A, B, UA, UB)
    r2_posting(A, B, UA, UB, U, cust, svc, stk)
    r3_inter_entity(A, B, UB, svc)
    r4_bella(A, svc)


# ---------------------------------------------------------------- R1: reads over REST
DOCS = {"si": ("Sales Invoice", "remarks", "grand_total"), "pi": ("Purchase Invoice", "remarks", "grand_total"), "pe": ("Payment Entry", "remarks", "paid_amount"),
        "je": ("Journal Entry", "user_remark", "total_debit"), "se": ("Stock Entry", "remarks", "total_incoming_value")}


def trio(name, route, A, B, UA, UB, mk, empty=True):
    """ua -> B hidden; ub -> B shown (the route works for B's document); ua -> A shown (ua's role reads this doctype by this route)."""
    check(f"{name}_a_user_hidden", lambda: hidden(route(UA, B), mk(B), empty=empty))
    check(f"{name}_b_user_positive_control", lambda: shown(route(UB, B), mk(B)))
    check(f"{name}_a_user_own_entity_positive_control", lambda: shown(route(UA, A), mk(A)))


def r1_reads(A, B, UA, UB, stk):
    fresh()
    for k, (dt, rf, af) in DOCS.items():
        dm = lambda E, k=k: [E.note] + money(E[k + "_amt"])                       # what a leak of the document shows (a refusal quotes its name, not these)
        lm = lambda E, k=k: [E[k], E.note] + money(E[k + "_amt"])                 # what a leak in a list shows
        flt_ = lambda E, k=k: [["name", "=", E[k]]]
        routes = {
            "resource_document": (lambda w, E, dt=dt, k=k: w.get(f"/api/resource/{dt}/{E[k]}"), dm),
            "v2_document": (lambda w, E, dt=dt, k=k: w.get(f"/api/v2/document/{dt}/{E[k]}"), dm),
            "client_get": (lambda w, E, dt=dt, k=k: w.get("/api/method/frappe.client.get", doctype=dt, name=E[k]), dm),
            "form_load_getdoc": (lambda w, E, dt=dt, k=k: w.get("/api/method/frappe.desk.form.load.getdoc", doctype=dt, name=E[k]), dm),
            "client_get_value": (lambda w, E, dt=dt, k=k, rf=rf, af=af: w.get("/api/method/frappe.client.get_value", doctype=dt, fieldname=[rf, af],
                                                                               filters={"name": E[k]}), dm),
            "resource_list": (lambda w, E, dt=dt, rf=rf, af=af, f=flt_: w.get(f"/api/resource/{dt}", fields=["name", rf, af], filters=f(E)), lm),
            "v2_list": (lambda w, E, dt=dt, rf=rf, af=af, f=flt_: w.get(f"/api/v2/document/{dt}", fields=["name", rf, af], filters=f(E)), lm),
            "client_get_list": (lambda w, E, dt=dt, rf=rf, af=af, f=flt_: w.get("/api/method/frappe.client.get_list", doctype=dt, fields=["name", rf, af],
                                                                                filters=f(E)), lm),
            "reportview_get": (lambda w, E, dt=dt, rf=rf, af=af, f=flt_: w.post("/api/method/frappe.desk.reportview.get", doctype=dt,
                                                                               fields=[f"`tab{dt}`.`name`", f"`tab{dt}`.`{rf}`", f"`tab{dt}`.`{af}`"], filters=f(E)), lm),
            "search_link": (lambda w, E, dt=dt, k=k: w.get("/api/method/frappe.desk.search.search_link", doctype=dt, txt=E[k]), lambda E, k=k: [E[k]]),
        }
        for rk, (route, mk) in routes.items():
            trio(f"r1_{k}_{rk}", route, A, B, UA, UB, mk)
        check(f"r1_{k}_client_get_count_a_user_zero_or_refused", lambda dt=dt, f=flt_: (lambda r: (r.status_code != 200 or _msg(r) == 0, _short(r)))(
            UA.get("/api/method/frappe.client.get_count", doctype=dt, filters=f(B))))
        check(f"r1_{k}_client_get_count_b_user_positive_control", lambda dt=dt, f=flt_: (lambda r: (r.status_code == 200 and _msg(r) == 1, _short(r)))(
            UB.get("/api/method/frappe.client.get_count", doctype=dt, filters=f(B))))
    # the ledgers behind the documents
    trio("r1_gl_entry_list", lambda w, E: w.get("/api/resource/GL Entry", fields=["voucher_no", "account", "debit", "credit", "remarks"],
                                                filters=[["voucher_no", "=", E.si]]), A, B, UA, UB, lambda E: [E.si, E.note])
    trio("r1_gl_entry_reportview", lambda w, E: w.post("/api/method/frappe.desk.reportview.get", doctype="GL Entry",
                                                       fields=["`tabGL Entry`.`voucher_no`", "`tabGL Entry`.`account`", "`tabGL Entry`.`debit`"],
                                                       filters=[["voucher_no", "=", E.je]]), A, B, UA, UB, lambda E: [E.je, f" - {E.abbr}"])
    trio("r1_stock_ledger_entry_list", lambda w, E: w.get("/api/resource/Stock Ledger Entry", fields=["voucher_no", "warehouse", "actual_qty"],
                                                          filters=[["voucher_no", "=", E.se]]), A, B, UA, UB, lambda E: [E.se, E.wh])
    trio("r1_payment_ledger_entry_list", lambda w, E: w.get("/api/resource/Payment Ledger Entry", fields=["voucher_no", "account", "amount"],
                                                            filters=[["voucher_no", "=", E.si]]), A, B, UA, UB, lambda E: [E.si])
    # stock: Bin has no company field (its warehouse belongs to a company)
    trio("r1_bin_resource_list", lambda w, E: w.get("/api/resource/Bin", fields=["warehouse", "item_code", "actual_qty"],
                                                    filters=[["warehouse", "=", E.wh], ["item_code", "=", stk]]), A, B, UA, UB, lambda E: [E.wh])
    trio("r1_bin_client_get_list", lambda w, E: w.get("/api/method/frappe.client.get_list", doctype="Bin", fields=["warehouse", "actual_qty"],
                                                      filters=[["warehouse", "=", E.wh], ["item_code", "=", stk]]), A, B, UA, UB, lambda E: [E.wh])
    trio("r1_bin_reportview_get", lambda w, E: w.post("/api/method/frappe.desk.reportview.get", doctype="Bin",
                                                      fields=["`tabBin`.`warehouse`", "`tabBin`.`actual_qty`"],
                                                      filters=[["warehouse", "=", E.wh], ["item_code", "=", stk]]), A, B, UA, UB, lambda E: [E.wh])
    trio("r1_bin_unfiltered_list", lambda w, E: w.get("/api/resource/Bin", fields=["warehouse", "actual_qty"], filters=[["item_code", "=", stk]]),
         A, B, UA, UB, lambda E: [E.wh], empty=False)
    trio("r1_item_dashboard_get_data", lambda w, E: w.get("/api/method/erpnext.stock.dashboard.item_dashboard.get_data", item_code=stk, warehouse=E.wh),
         A, B, UA, UB, lambda E: [E.wh])
    trio("r1_quick_stock_balance", lambda w, E: w.get("/api/method/erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details",
                                                      warehouse=E.wh, date=TODAY, item=stk), A, B, UA, UB,
         lambda E: money(E.se_amt) + [f'"qty":{flt(E.se_qty)}', f'"qty": {flt(E.se_qty)}'])
    # master data of the entity
    trio("r1_company_document", lambda w, E: w.get(f"/api/resource/Company/{E.company}"), A, B, UA, UB, lambda E: [f'"abbr":"{E.abbr}"', f'"abbr": "{E.abbr}"'])
    trio("r1_company_search_link", lambda w, E: w.get("/api/method/frappe.desk.search.search_link", doctype="Company", txt=E.company),
         A, B, UA, UB, lambda E: [E.company])
    trio("r1_warehouse_document", lambda w, E: w.get(f"/api/resource/Warehouse/{E.wh}"), A, B, UA, UB, lambda E: [f'"company":"{E.company}"', f'"company": "{E.company}"'])
    trio("r1_account_document", lambda w, E: w.get(f"/api/resource/Account/{E.cash}"), A, B, UA, UB, lambda E: [f'"company":"{E.company}"', f'"company": "{E.company}"'])
    trio("r1_account_search_link", lambda w, E: w.get("/api/method/frappe.desk.search.search_link", doctype="Account", txt=E.abbr),
         A, B, UA, UB, lambda E: [f" - {E.abbr}"])
    trio("r1_account_tree_children", lambda w, E: w.get("/api/method/erpnext.accounts.utils.get_children", doctype="Account", parent=E.company,
                                                        company=E.company, is_root=1), A, B, UA, UB, lambda E: [f" - {E.abbr}"])
    trio("r1_account_balances_coa", lambda w, E: w.get("/api/method/erpnext.accounts.utils.get_account_balances_coa", company=E.company),
         A, B, UA, UB, lambda E: [f" - {E.abbr}"])
    trio("r1_account_balances", lambda w, E: w.post("/api/method/erpnext.accounts.utils.get_account_balances", company=E.company,
                                                    accounts=[{"value": E.cash, "account_currency": "EGP"}]), A, B, UA, UB, lambda E: ['"balance"'])
    trio("r1_outstanding_reference_documents", lambda w, E: w.post("/api/method/erpnext.accounts.doctype.payment_entry.payment_entry.get_outstanding_reference_documents",
                                                                   args={"posting_date": TODAY, "company": E.company, "party_type": "Customer",
                                                                         "payment_type": "Receive", "party": frappe.db.get_value("Sales Invoice", E.si, "customer"),
                                                                         "party_account": E.debtors, "get_outstanding_invoices": True}),
         A, B, UA, UB, lambda E: [E.si])
    trio("r1_payment_reference_details", lambda w, E: w.post("/api/method/erpnext.accounts.doctype.payment_entry.payment_entry.get_reference_details",
                                                             reference_doctype="Sales Invoice", reference_name=E.si, party_account_currency="EGP"),
         A, B, UA, UB, lambda E: [f'"outstanding_amount":{flt(frappe.db.get_value("Sales Invoice", E.si, "outstanding_amount"))}',
                                  f'"outstanding_amount": {flt(frappe.db.get_value("Sales Invoice", E.si, "outstanding_amount"))}'])


# ---------------------------------------------------------------- R1: reports
def r1_reports(A, B, UA, UB):
    from erpnext.accounts.utils import get_fiscal_year
    fresh()
    fy = get_fiscal_year(TODAY, company=CA, as_dict=True)
    start, end = str(fy.year_start_date), str(fy.year_end_date)
    reports = {
        "general_ledger": ("General Ledger", lambda E: {"company": E.company, "from_date": start, "to_date": end, "categorize_by": "Categorize by Voucher (Consolidated)"},
                           lambda E: [E.si, E.je, E.pe]),
        "trial_balance": ("Trial Balance", lambda E: {"company": E.company, "fiscal_year": fy.name, "from_date": start, "to_date": end},
                          lambda E: [f" - {E.abbr}"]),
        "balance_sheet": ("Balance Sheet", lambda E: {"company": E.company, "filter_based_on": "Fiscal Year", "period_start_date": start, "period_end_date": end,
                                                      "from_fiscal_year": fy.name, "to_fiscal_year": fy.name, "periodicity": "Yearly"},
                          lambda E: [f" - {E.abbr}"]),
        "profit_and_loss": ("Profit and Loss Statement", lambda E: {"company": E.company, "filter_based_on": "Fiscal Year", "period_start_date": start,
                                                                    "period_end_date": end, "from_fiscal_year": fy.name, "to_fiscal_year": fy.name,
                                                                    "periodicity": "Yearly"}, lambda E: [f" - {E.abbr}"]),
        "accounts_receivable": ("Accounts Receivable", lambda E: {"company": E.company, "report_date": TODAY, "ageing_based_on": "Due Date",
                                                                  "range": "30, 60, 90, 120"}, lambda E: [E.si]),
        "accounts_payable": ("Accounts Payable", lambda E: {"company": E.company, "report_date": TODAY, "ageing_based_on": "Due Date",
                                                            "range": "30, 60, 90, 120"}, lambda E: [E.pi]),
        "sales_register": ("Sales Register", lambda E: {"company": E.company, "from_date": start, "to_date": end}, lambda E: [E.si]),
        "purchase_register": ("Purchase Register", lambda E: {"company": E.company, "from_date": start, "to_date": end}, lambda E: [E.pi]),
        "stock_balance": ("Stock Balance", lambda E: {"company": E.company, "from_date": start, "to_date": end}, lambda E: [E.wh]),
        "stock_ledger": ("Stock Ledger", lambda E: {"company": E.company, "from_date": start, "to_date": end}, lambda E: [E.se]),
    }
    for key, (rep, filters, mk) in reports.items():
        route = lambda w, E, rep=rep, filters=filters: w.post("/api/method/frappe.desk.query_report.run", report_name=rep, filters=filters(E), ignore_prepared_report=1)
        trio(f"r1_report_{key}", route, A, B, UA, UB, mk, empty=False)
    # a report run without a company filter: the warehouses of the other entity must not come back
    nf = lambda w: w.post("/api/method/frappe.desk.query_report.run", report_name="Stock Balance", filters={"from_date": start, "to_date": end}, ignore_prepared_report=1)
    check("r1_report_stock_balance_no_company_filter_a_user_hidden", lambda: hidden(nf(UA), [B.wh], empty=False))
    check("r1_report_stock_balance_no_company_filter_b_user_positive_control", lambda: shown(nf(UB), [B.wh]))
    check("r1_report_stock_balance_no_company_filter_a_user_own_positive_control", lambda: shown(nf(UA), [A.wh]))


# ---------------------------------------------------------------- R1: print
def r1_print(A, B, UA, UB):
    fresh()
    for k in ("si", "pi", "pe", "je"):
        dt = DOCS[k][0]
        trio(f"r1_print_{k}_html_and_style", lambda w, E, dt=dt, k=k: w.get("/api/method/frappe.www.printview.get_html_and_style", doc=dt, name=E[k],
                                                                             print_format="Standard"), A, B, UA, UB, lambda E, k=k: money(E[k + "_amt"]))
    PA, PB = Web(UA.user), Web(UB.user)            # pages may create a CSRF token: separate sessions, the API sessions above never get one
    trio("r1_print_si_printview_page", lambda w, E: w.page("/printview", doctype="Sales Invoice", name=E.si, format="Standard", no_letterhead=1),
         A, B, PA, PB, lambda E: money(E.si_amt), empty=False)
    def pdf(w, E):
        return w.s.get(BASE + "/api/method/frappe.utils.print_format.download_pdf", params={"doctype": "Sales Invoice", "name": E.si, "format": "Standard",
                                                                                            "no_letterhead": 1}, timeout=180)
    def is_pdf(r):
        return r.status_code == 200 and (r.content or b"")[:5] == b"%PDF-"

    def why(r):
        if is_pdf(r):
            return f"{r.status_code} pdf {len(r.content)} bytes"
        return f"{r.status_code} {r.headers.get('Content-Type')} {_short(r)}"

    def refused(r):
        return not is_pdf(r) and (r.status_code == 403 or "PermissionError" in (r.text or ""))

    def passed_permission(r):
        # the PDF, or a failure of the PDF engine of the CI container AFTER the permission check (not a refusal): the permission is what is tested
        return is_pdf(r) or (r.status_code not in (401, 403) and "PermissionError" not in (r.text or "") and "Not permitted" not in (r.text or ""))
    check("r1_print_si_pdf_a_user_refused", lambda: (lambda r: (refused(r), why(r)))(pdf(UA, B)))
    check("r1_print_si_pdf_b_user_positive_control", lambda: (lambda r: (passed_permission(r), why(r)))(pdf(UB, B)))
    check("r1_print_si_pdf_a_user_own_entity_positive_control", lambda: (lambda r: (passed_permission(r), why(r)))(pdf(UA, A)))


# ---------------------------------------------------------------- R2: posting against the other entity
def r2_posting(A, B, UA, UB, U, cust, svc, stk):
    fresh()
    def si_body(E, note, rate):
        return {"company": E.company, "customer": cust, "posting_date": TODAY, "due_date": TODAY, "debit_to": E.debtors, "remarks": note,
                "items": [{"item_code": svc, "qty": 1, "rate": rate, "income_account": E.income, "cost_center": E.cc}]}
    def made(note):
        fresh()
        return frappe.get_all("Sales Invoice", filters={"remarks": note}, pluck="name")
    for who, w, E, expect in (("a_user_in_b", UA, B, False), ("a_user_in_a", UA, A, True), ("b_user_in_b", UB, B, True)):
        note = f"H4P1{who}{TAG}"
        def p1(w=w, E=E, note=note, expect=expect):
            r = w.post_json("/api/resource/Sales Invoice", si_body(E, note, 501.11))
            got = made(note)
            return ((r.status_code == 200 and len(got) == 1) if expect else (r.status_code != 200 and not got)), f"{_short(r)} made={got}"
        check(f"r2_insert_sales_invoice_{who}_" + ("positive_control" if expect else "refused"), p1)
    # submit, change and cancel of B's documents
    bd1 = post_si(B, cust, svc, 1, 601.01, f"H4BD1{TAG}", submit=False).name
    bd2 = post_si(B, cust, svc, 1, 602.02, f"H4BD2{TAG}", submit=False).name
    ad1 = post_si(A, cust, svc, 1, 603.03, f"H4AD1{TAG}", submit=False).name
    bc1 = post_si(B, cust, svc, 1, 604.04, f"H4BC1{TAG}").name
    bc2 = post_si(B, cust, svc, 1, 605.05, f"H4BC2{TAG}").name
    ac1 = post_si(A, cust, svc, 1, 606.06, f"H4AC1{TAG}").name
    fresh()
    ds = lambda n: (fresh(), frappe.db.get_value("Sales Invoice", n, "docstatus"))[1]
    def submit(w, n):
        return w.put_json(f"/api/resource/Sales Invoice/{n}", {"docstatus": 1})
    check("r2_submit_b_draft_a_user_refused", lambda: (lambda r: (r.status_code != 200 and ds(bd1) == 0, _short(r)))(submit(UA, bd1)))
    check("r2_submit_b_draft_b_user_positive_control", lambda: (lambda r: (r.status_code == 200 and ds(bd2) == 1, _short(r)))(submit(UB, bd2)))
    check("r2_submit_a_draft_a_user_positive_control", lambda: (lambda r: (r.status_code == 200 and ds(ad1) == 1, _short(r)))(submit(UA, ad1)))
    def change(w, n):
        return w.put_json(f"/api/resource/Sales Invoice/{n}", {"remarks": f"H4CHANGED{TAG}"})
    rem = lambda n: (fresh(), frappe.db.get_value("Sales Invoice", n, "remarks"))[1]
    check("r2_change_b_draft_a_user_refused", lambda: (lambda r: (r.status_code != 200 and rem(bd1) == f"H4BD1{TAG}", _short(r)))(change(UA, bd1)))
    def cancel(w, n):
        return w.post("/api/method/frappe.client.cancel", doctype="Sales Invoice", name=n)
    check("r2_cancel_b_invoice_a_user_refused", lambda: (lambda r: (r.status_code != 200 and ds(bc1) == 1, _short(r)))(cancel(UA, bc1)))
    check("r2_cancel_b_invoice_b_user_positive_control", lambda: (lambda r: (r.status_code == 200 and ds(bc2) == 2, _short(r)))(cancel(UB, bc2)))
    check("r2_cancel_a_invoice_a_user_positive_control", lambda: (lambda r: (r.status_code == 200 and ds(ac1) == 2, _short(r)))(cancel(UA, ac1)))
    # a payment posted in A and allocated to a B invoice
    outstanding = lambda n: (fresh(), round(flt(frappe.db.get_value("Sales Invoice", n, "outstanding_amount")), 2))[1]
    def pe_body(E, si, amount):
        return {"payment_type": "Receive", "company": E.company, "posting_date": TODAY, "party_type": "Customer", "party": cust, "paid_from": E.debtors,
                "paid_to": E.cash, "paid_amount": amount, "received_amount": amount, "source_exchange_rate": 1, "target_exchange_rate": 1,
                "reference_no": f"H4P4{TAG}", "reference_date": TODAY, "docstatus": 1,
                "references": [{"reference_doctype": "Sales Invoice", "reference_name": si, "allocated_amount": amount}]}
    a_open = post_si(A, cust, svc, 1, 700.07, f"H4AOPEN{TAG}").name
    fresh()

    def moved(w, E, si, amount, expect):
        """Post a payment by HTTP and compare the invoice's outstanding before and after (read fresh each time)."""
        before = outstanding(si)
        r = w.post_json("/api/resource/Payment Entry", pe_body(E, si, amount))
        after = outstanding(si)
        ok = (r.status_code == 200 and after == round(before - amount, 2)) if expect else (r.status_code != 200 and after == before)
        return ok, f"{_short(r)} outstanding {before} -> {after}"
    check("r2_payment_in_a_allocated_to_b_invoice_a_user_refused", lambda: moved(UA, A, B.si, 10, False))
    def pe_admin():
        pe = frappe.get_doc(dict(pe_body(A, B.si, 11), doctype="Payment Entry", docstatus=0))
        pe.insert(ignore_permissions=True)
        pe.submit()
    def pe_admin_check():
        before = outstanding(B.si)
        res = raises(pe_admin)
        return res[0] and outstanding(B.si) == before, f"{res[1]} outstanding {before} -> {outstanding(B.si)}"
    check("r2_payment_in_a_allocated_to_b_invoice_refused_even_in_process", pe_admin_check)
    check("r2_payment_in_a_allocated_to_a_invoice_a_user_positive_control", lambda: moved(UA, A, a_open, 10, True))
    check("r2_payment_in_b_a_user_refused", lambda: moved(UA, B, B.si, 12, False))
    check("r2_payment_in_b_b_user_positive_control", lambda: moved(UB, B, B.si, 12, True))
    # a journal entry in A that names a B account: would break both books
    def je_body(E, credit_account, note):
        return {"voucher_type": "Journal Entry", "company": E.company, "posting_date": TODAY, "user_remark": note, "docstatus": 1,
                "accounts": [{"account": E.cash, "debit_in_account_currency": 7.77, "cost_center": E.cc},
                             {"account": credit_account, "credit_in_account_currency": 7.77, "cost_center": E.cc}]}
    je_made = lambda note: (fresh(), frappe.get_all("Journal Entry", filters={"user_remark": note, "docstatus": 1}, pluck="name"))[1]
    check("r2_journal_in_a_with_b_account_a_user_refused", lambda: (lambda r: (r.status_code != 200 and not je_made(f"H4P6X{TAG}"), _short(r)))(
        UA.post_json("/api/resource/Journal Entry", je_body(A, B.income, f"H4P6X{TAG}"))))
    def je_admin():
        frappe.get_doc(dict(je_body(A, B.income, f"H4P6Y{TAG}"), doctype="Journal Entry", docstatus=0)).insert(ignore_permissions=True).submit()
    check("r2_journal_in_a_with_b_account_refused_even_in_process", lambda: (lambda res: (res[0] and not je_made(f"H4P6Y{TAG}"), res[1]))(raises(je_admin)))
    check("r2_journal_in_a_with_a_accounts_a_user_positive_control", lambda: (lambda r: (r.status_code == 200 and len(je_made(f"H4P6Z{TAG}")) == 1, _short(r)))(
        UA.post_json("/api/resource/Journal Entry", je_body(A, A.income, f"H4P6Z{TAG}"))))
    # stock taken from a B warehouse by a stock entry of A
    bqty = lambda wh: (fresh(), flt(frappe.db.get_value("Bin", {"warehouse": wh, "item_code": stk}, "actual_qty")))[1]
    def se_body(E, typ, s_wh, t_wh):
        row = {"item_code": stk, "qty": 1, "basic_rate": 12.34, "cost_center": E.cc}
        if s_wh:
            row["s_warehouse"] = s_wh
        if t_wh:
            row["t_warehouse"] = t_wh
        return {"stock_entry_type": typ, "company": E.company, "posting_date": TODAY, "docstatus": 1, "items": [row]}
    b0 = bqty(B.wh)
    check("r2_stock_entry_in_a_from_b_warehouse_a_user_refused", lambda: (lambda r: (r.status_code != 200 and bqty(B.wh) == b0, f"{_short(r)} qty {b0} -> {bqty(B.wh)}"))(
        UA.post_json("/api/resource/Stock Entry", se_body(A, "Material Transfer", B.wh, A.wh))))
    def se_admin():
        frappe.get_doc(dict(se_body(A, "Material Transfer", B.wh, A.wh), doctype="Stock Entry", docstatus=0)).insert(ignore_permissions=True).submit()
    check("r2_stock_entry_in_a_from_b_warehouse_refused_even_in_process", lambda: (lambda res: (res[0] and bqty(B.wh) == b0, res[1]))(raises(se_admin)))
    a0 = bqty(A.wh)
    check("r2_stock_entry_in_a_a_user_positive_control", lambda: (lambda r: (r.status_code == 200 and bqty(A.wh) == a0 + 1, f"{_short(r)} qty {a0} -> {bqty(A.wh)}"))(
        UA.post_json("/api/resource/Stock Entry", se_body(A, "Material Receipt", None, A.wh))))


# ---------------------------------------------------------------- R3: inter-entity invoices
def r3_inter_entity(A, B, UB, svc):
    from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_inter_company_sales_invoice
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_inter_company_purchase_invoice
    frappe.set_user("Administrator")
    fresh()
    pl = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST H4 IC {TAG}", "currency": "EGP", "buying": 1, "selling": 1}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    ic_cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST H4 IC Cust {TAG}", "customer_type": "Company", "customer_group": base.customer_group,
                             "territory": base.territory, "is_internal_customer": 1, "represents_company": B.company,
                             "companies": [{"company": A.company}]}).insert(ignore_permissions=True).name
    ic_supp = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST H4 IC Supp {TAG}", "supplier_group": leaf("Supplier Group", "name"),
                             "is_internal_supplier": 1, "represents_company": A.company, "companies": [{"company": B.company}]}).insert(ignore_permissions=True).name
    fresh()
    _info(f"inter-entity parties {ic_cust} {ic_supp} price list {pl}")

    def ic_si(qty, rate, note):
        return post_si(A, ic_cust, svc, qty, rate, note, price_list=pl).name

    def ic_pi(si, edit=None, submit=True):
        pi = make_inter_company_purchase_invoice(si)
        pi.bill_no = f"H4IC-{secrets.token_hex(3)}"
        pi.bill_date = TODAY
        pi.posting_date = TODAY
        pi.set_posting_time = 1
        pi.due_date = TODAY
        pi.taxes_and_charges = None
        pi.set("taxes", [])
        pi.flags.dont_auto_add_taxes = True
        if edit:
            edit(pi)
        pi.insert(ignore_permissions=True)
        if submit:
            pi.submit()
        return pi

    st = {}
    def legit():
        st["si"] = ic_si(3, 700.25, f"H4IC0{TAG}")
        st["pi"] = ic_pi(st["si"]).name
        fresh()
        pi = frappe.db.get_value("Purchase Invoice", st["pi"], ["company", "supplier", "inter_company_invoice_reference", "grand_total"], as_dict=True)
        si = frappe.db.get_value("Sales Invoice", st["si"], ["inter_company_invoice_reference", "grand_total"], as_dict=True)
        ok = pi.company == B.company and pi.supplier == ic_supp and pi.inter_company_invoice_reference == st["si"] and si.inter_company_invoice_reference == st["pi"]
        return ok, f"si {st['si']} {si} pi {st['pi']} {pi}"
    if not check("r3_legit_inter_entity_pair_posts_positive_control", legit):
        return
    check("r3_both_books_balanced", lambda: (company_unbalance(A.company) == 0 and company_unbalance(B.company) == 0,
                                             f"A {company_unbalance(A.company)} B {company_unbalance(B.company)}"))
    def same_amount():
        rec, pay = gl_net(st["si"], ic_cust), -gl_net(st["pi"], ic_supp)
        # the amount each party owes is the invoiced total: the rounded total where rounding is on, else the grand total
        sgt = flt(frappe.db.get_value("Sales Invoice", st["si"], "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", st["si"], "grand_total"))
        pgt = flt(frappe.db.get_value("Purchase Invoice", st["pi"], "rounded_total")) or flt(frappe.db.get_value("Purchase Invoice", st["pi"], "grand_total"))
        return rec == pay == round(sgt, 2) == round(pgt, 2) and rec > 0, f"A receivable {rec} B payable {pay} si {sgt} pi {pgt}"
    check("r3_receivable_in_a_equals_payable_in_b", same_amount)
    # the attacks on the pair: each one would leave A's receivable and B's payable different. The sales invoices are committed first, so a
    # refused purchase invoice (rolled back) leaves its sales invoice for the positive control.
    st["si1"], st["si2"], st["si4"] = ic_si(1, 1000, f"H4IC1{TAG}"), ic_si(2, 333.33, f"H4IC2{TAG}"), ic_si(1, 400, f"H4IC4{TAG}")
    fresh()
    def rate_changed():
        def edit(pi):
            pi.items[0].rate = 1200
        return ic_pi(st["si1"], edit)
    check("r3_purchase_invoice_price_differs_from_sales_invoice_refused", lambda: raises(rate_changed, "INTER_ENTITY_MISMATCH"))
    check("r3_unchanged_purchase_invoice_of_that_sales_invoice_positive_control", lambda: (lambda pi: (pi.docstatus == 1, f"{st['si1']} -> {pi.name}"))(
        (lambda pi: (fresh(), pi)[1])(ic_pi(st["si1"]))))
    def qty_over():
        def edit(pi):
            pi.items[0].qty = 5
        return ic_pi(st["si2"], edit)
    check("r3_purchase_invoice_quantity_over_sales_invoice_refused", lambda: raises(qty_over, "INTER_ENTITY_MISMATCH"))
    def second_full():
        first = frappe.get_doc("Purchase Invoice", st["pi"])
        d = frappe.copy_doc(first)
        d.inter_company_invoice_reference = st["si"]
        for row, src in zip(d.items, first.items):
            row.sales_invoice_item = src.sales_invoice_item
        d.bill_no = f"H4IC-{secrets.token_hex(3)}"
        d.flags.dont_auto_add_taxes = True
        d.insert(ignore_permissions=True)
        d.submit()
    check("r3_second_full_purchase_invoice_for_the_same_sales_invoice_refused", lambda: raises(second_full, "INTER_ENTITY_MISMATCH"))
    def partials():
        si = ic_si(4, 250, f"H4IC3{TAG}")
        def one(pi):
            pi.items[0].qty = 1
        p1 = ic_pi(si, one).name
        p2 = ic_pi(si).name
        fresh()
        q = [flt(frappe.db.get_value("Purchase Invoice Item", {"parent": p}, "qty")) for p in (p1, p2)]
        return q == [1, 3], f"{si} -> {p1} {p2} qty {q}"
    check("r3_partial_purchase_invoices_within_the_sales_invoice_positive_control", partials)
    def extra_line():
        def edit(pi):
            pi.append("items", {"item_code": svc, "qty": 1, "rate": 99, "cost_center": B.cc})
        return ic_pi(st["si4"], edit)
    check("r3_purchase_line_not_on_the_sales_invoice_refused", lambda: raises(extra_line, "INTER_ENTITY_MISMATCH"))
    # the reverse direction: the purchase invoice in B first (supplier = B's internal supplier for A), the sales invoice in A made from it
    rpi = frappe.get_doc({"doctype": "Purchase Invoice", "company": B.company, "supplier": ic_supp, "posting_date": TODAY, "due_date": TODAY, "currency": "EGP",
                          "credit_to": B.creditors, "buying_price_list": pl, "bill_no": f"H4R-{secrets.token_hex(3)}", "remarks": f"H4R{TAG}",
                          "items": [{"item_code": svc, "qty": 2, "rate": 800, "cost_center": B.cc}]})
    rpi.flags.dont_auto_add_taxes = True
    rpi.insert(ignore_permissions=True)
    rpi.submit()
    fresh()
    st["rpi"] = rpi.name
    def reverse_si(edit=None):
        si = make_inter_company_sales_invoice(st["rpi"])
        si.due_date = TODAY
        si.taxes_and_charges = None
        si.set("taxes", [])
        si.flags.dont_auto_add_taxes = True
        if edit:
            edit(si)
        si.insert(ignore_permissions=True)
        si.submit()
        return si
    def rev_changed():
        def edit(si):
            si.items[0].rate = 900
        return reverse_si(edit)
    check("r3_reverse_sales_invoice_price_differs_from_purchase_invoice_refused", lambda: raises(rev_changed, "INTER_ENTITY_MISMATCH"))
    def rev_ok():
        si = reverse_si()
        fresh()
        return si.company == A.company and si.inter_company_invoice_reference == st["rpi"] and si.docstatus == 1, f"{si.name} {si.company} ref {si.inter_company_invoice_reference}"
    check("r3_reverse_unchanged_sales_invoice_positive_control", rev_ok)
    # INFO: can a user scoped to B make the purchase invoice from A's sales invoice himself (ERPNext's mapper reads A's invoice)
    r = UB.get("/api/method/erpnext.accounts.doctype.sales_invoice.sales_invoice.make_inter_company_purchase_invoice", source_name=st["si2"])
    _info(f"r3 B-scoped user maps A's inter-entity sales invoice himself: {_short(r)[:120]}")
    # cancelling: the origin while its counterpart stands, then the dependent first
    ds = lambda dt, n: (fresh(), frappe.db.get_value(dt, n, "docstatus"))[1]
    check("r3_cancel_origin_sales_invoice_while_purchase_invoice_posted_refused",
          lambda: (lambda res: (res[0] and ds("Sales Invoice", st["si"]) == 1, res[1]))(raises(lambda: frappe.get_doc("Sales Invoice", st["si"]).cancel(),
                                                                                              "INTER_ENTITY_COUNTERPART_POSTED")))
    def dependent_first():
        frappe.get_doc("Purchase Invoice", st["pi"]).cancel()
        fresh()
        frappe.get_doc("Sales Invoice", st["si"]).cancel()
        fresh()
        return ds("Purchase Invoice", st["pi"]) == 2 and ds("Sales Invoice", st["si"]) == 2, f"pi {ds('Purchase Invoice', st['pi'])} si {ds('Sales Invoice', st['si'])}"
    check("r3_cancel_dependent_purchase_invoice_first_then_origin_positive_control", dependent_first)
    check("r3_both_books_balanced_after_the_attacks", lambda: (company_unbalance(A.company) == 0 and company_unbalance(B.company) == 0,
                                                               f"A {company_unbalance(A.company)} B {company_unbalance(B.company)}"))
    def pairs_consistent():
        bad = []
        for s in frappe.get_all("Sales Invoice", filters={"customer": ic_cust, "docstatus": 1}, fields=["name", "net_total"]):
            got = flt(frappe.db.sql("select coalesce(sum(net_total), 0) from `tabPurchase Invoice` where inter_company_invoice_reference = %s and docstatus = 1", s.name)[0][0])
            if round(got, 2) > round(flt(s.net_total), 2):
                bad.append((s.name, s.net_total, got))
        return not bad, f"over-claimed pairs {bad}"
    check("r3_no_sales_invoice_has_more_purchase_invoices_than_its_amount", pairs_consistent)


# ---------------------------------------------------------------- R4: BELLA (D-081)
def r4_bella(A, svc):
    frappe.set_user("Administrator")
    fresh()
    check("r4_no_bella_company_in_this_instance", lambda: (lambda c: (not c, str(c)))(
        [c for c in frappe.get_all("Company", pluck="name") if "bella" in c.lower()]))
    def no_sync():
        found = {}
        if frappe.db.table_exists("Webhook"):
            found["Webhook"] = frappe.get_all("Webhook", filters={"enabled": 1}, pluck="name")
        for dt in ("Event Producer", "Event Consumer", "Event Sync Log"):
            if frappe.db.table_exists(dt):
                found[dt] = frappe.get_all(dt, pluck="name", limit=5)
        return not any(found.values()), str(found)
    check("r4_no_outbound_sync_to_another_instance", no_sync)
    def ordinary():
        sup = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST BELLA {TAG}", "supplier_group": leaf("Supplier Group", "name")}).insert(ignore_permissions=True)
        pi = post_pi(A, sup.name, svc, 2, 150, f"H4BELLA{TAG}")
        fresh()
        comps = frappe.get_all("GL Entry", filters={"voucher_no": pi.name, "is_cancelled": 0}, pluck="company", distinct=True)
        linked = frappe.get_all("Sales Invoice", filters={"inter_company_invoice_reference": pi.name}, pluck="name")
        ok = not sup.is_internal_supplier and not pi.inter_company_invoice_reference and comps == [A.company] and not linked
        return ok, f"{pi.name} internal={sup.is_internal_supplier} ref={pi.inter_company_invoice_reference} gl companies={comps} linked={linked}"
    check("r4_purchase_from_bella_is_an_ordinary_one_company_document", ordinary)


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
PART = "reads"          # R1 over REST here; R1 reports / print, R2, R3, R4 in tests/paris/h4b_runtime_attacks.py (the same SRC): the CI step shows
#                         the first 300 CHECK lines of one file only, and one file held 315
exec(compile(SRC, "paris_h4_runtime", "exec"), {"__name__": "__paris_h4__", "PART": PART})

print("INFO paris_h4 end of script", flush=True)
