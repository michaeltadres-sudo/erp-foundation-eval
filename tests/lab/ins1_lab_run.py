"""INS1 lab run, host side (copied from the Insights trial's run_trial.py, 19 Dec 2026; the original is not edited).
The trial's checks run again with the dashboards guard (paris_erp.dash_guard) in place: its 13 FAIL checks must now be refused or empty. New
checks: the owner still builds and sees his chart; a branch manager granted DASH-VIEW opens Insights, sees only the rows his normal permissions
allow, cannot share to Everyone, cannot make a chart run as owner, cannot switch an alert on; revoking the grant closes it again; Ask refuses
and alerts the owner; an accountant System Manager granted DASH-VIEW (an Insights admin by the add-on's code) still cannot open the owner's
private workbook until the owner shares it with him. Designates a TEST owner for the D-036 phase and restores the previous owner_account in a
finally block. Writes every CHECK line to docs/lab/ins1_checks.txt. TEST data only; passwords live only in this process.
Run from the repository root on the lab host: python3 tests/lab/ins1_lab_run.py"""
import json
import os
import re
import secrets
import subprocess
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "docs", "lab", "ins1_checks.txt")
ERP = "/home/claude/lab/erp"
COMPOSE = ["docker", "compose", "-f", "frappe_docker/pwd.yml"]
BASE = "http://localhost:8080"
SYS = "paris_ins1_lab"
LINES = []
BRANCH_A_PROFILES_HINT = "TEST-WH-BR4"
BRANCH_B_PROFILE = "TEST POS API B"          # a profile on TEST-WH-BR5 with submitted TEST invoices


def out(name, ok, detail=""):
    line = f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip().replace("\n", " ")
    LINES.append(line)
    print(line, flush=True)


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def console(src):
    """Copies the source into the backend container and execs it there in a fresh namespace (bench console's own namespace splits
    globals and locals), so the console echoes one short line and never the source."""
    path = f"/tmp/ins1_lab_{secrets.token_hex(4)}.py"
    subprocess.run(["docker", "exec", "-i", "frappe_docker-backend-1", "bash", "-c", f"cat > {path}"], input=src, text=True, check=True)
    try:
        r = subprocess.run(COMPOSE + ["exec", "-T", "backend", "bench", "--site", "frontend", "console"],
                           input=f"exec(open({path!r}).read(), {{'__name__': 'paris_ins1_lab'}})\n", cwd=ERP,
                           capture_output=True, text=True, timeout=900)
    finally:
        subprocess.run(["docker", "exec", "frappe_docker-backend-1", "truncate", "-s", "0", path])
    text = ANSI.sub("", r.stdout + r.stderr)
    for ln in text.splitlines():
        m = re.match(r"^(?:In \[\d+\]: )?(CHECK paris_ins1_lab [A-Za-z0-9_]+=(?:PASS|FAIL).*)", ln)
        if m:
            LINES.append(m.group(1))
            print(m.group(1), flush=True)
    if "Traceback" in text or "Error" in text.split("CHECK")[-1][-400:]:
        tb = [ln for ln in text.splitlines() if "Error" in ln or "Traceback" in ln][-5:]
        print("CONSOLE_ERRORS:", tb, flush=True)
    return text


def set_owner(user):
    """Returns the previous owner_account. user=None restores ''."""
    src = f"""
import frappe
import frappe
prev = frappe.db.get_single_value("PARIS Settings", "owner_account") or ""
frappe.db.set_single_value("PARIS Settings", "owner_account", {user!r}, update_modified=False)
frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
frappe.clear_cache()
frappe.db.commit()
print("PREV_OWNER=[" + prev + "]")
print("NOW_OWNER=[" + (frappe.db.get_single_value("PARIS Settings", "owner_account") or "") + "]")
"""
    t = console(src)
    prev = re.search(r"PREV_OWNER=\[(.*?)\]", t)
    now = re.search(r"NOW_OWNER=\[(.*?)\]", t)
    return (prev.group(1) if prev else None), (now.group(1) if now else None)


# ------------------------------------------------------------------------------------------------ HTTP helpers
class S:
    def __init__(self, key, user, pw):
        self.key, self.user = key, user
        self.s = requests.Session()
        self.s.trust_env = False      # localhost: never through the agent proxy
        r = self.s.post(f"{BASE}/api/method/login", data={"usr": user, "pwd": pw}, timeout=60)
        self.ok = r.status_code == 200
        self.login_text = r.text[:200]
        self.wb = None
        self.wb_refusal = None
        self.csrf = None
        for where in ("/insights", "/app", "/desk", "/me", "/"):       # INS1: a person the guard refuses gets no /insights page; desk carries the token too
            page = self.s.get(f"{BASE}{where}", timeout=60)
            m = re.search(r'window\["csrf_token"\]\s*=\s*"([^"]+)"', page.text) or re.search(r'csrf_token\W{1,6}"([^"]+)"', page.text)
            if m:
                # a website user's session holds no token ("None"): Frappe checks none for him (auth.validate_csrf_token)
                self.csrf = m.group(1)
                break
        if self.csrf:
            self.s.headers["X-Frappe-CSRF-Token"] = self.csrf
        self.ok = self.ok and bool(self.csrf)
        if not self.csrf:
            self.login_text += " | no csrf token on /insights, /app, /desk, /me or /"

    def call(self, method, data=None, get=False):
        url = f"{BASE}/api/method/{method}"
        r = self.s.get(url, params=data, timeout=180) if get else self.s.post(url, data=data, timeout=180)
        return r.status_code, _json(r)

    def insert(self, doctype, doc):
        r = self.s.post(f"{BASE}/api/resource/{doctype}", data={"data": json.dumps(doc)}, timeout=120)
        return r.status_code, _json(r)


def _json(r):
    try:
        return r.json()
    except Exception:  # noqa: BLE001
        return {"_raw": r.text[:300]}


def err_of(j):
    if not isinstance(j, dict):
        return str(j)[:200]
    for k in ("exception", "exc_type", "_server_messages", "message", "_raw"):
        if j.get(k):
            v = j[k]
            if k == "_server_messages":
                try:
                    v = " | ".join(json.loads(m).get("message", "") for m in json.loads(v))
                except Exception:  # noqa: BLE001
                    pass
            return str(v)[:240].replace("\n", " ")
    return str(j)[:200]


def ensure_workbook(sess):
    if sess.wb:
        return sess.wb
    code, j = sess.insert("Insights Workbook", {"title": f"TEST INS WB {sess.key}"})
    if code == 200:
        sess.wb = j["data"]["name"]
    return sess.wb


def src(table):
    return {"type": "source", "table": {"type": "table", "data_source": "Site DB", "table_name": table}}


def measure(agg, col, name, dtype="Decimal"):
    return {"aggregation": agg, "column_name": col, "data_type": dtype, "measure_name": name}


def dim(col, dtype="String"):
    return {"column_name": col, "data_type": dtype, "dimension_name": col}


QUERIES = {
    "si_sum_by_profile": [src("tabSales Invoice"), {"type": "summarize", "measures": [measure("sum", "grand_total", "sales"),
                                                                                         measure("count", "name", "n", "Integer")],
                                                    "dimensions": [dim("pos_profile"), dim("docstatus", "Integer")]}],
    "si_rows": [src("tabSales Invoice")],
    "gl_sum_by_company": [src("tabGL Entry"), {"type": "summarize", "measures": [measure("sum", "debit", "debit")], "dimensions": [dim("company")]}],
    "bin_rows": [src("tabBin")],
    "bin_sum_by_wh": [src("tabBin"), {"type": "summarize", "measures": [measure("sum", "actual_qty", "qty", "Float")], "dimensions": [dim("warehouse")]}],
    "sle_sum_by_wh": [src("tabStock Ledger Entry"), {"type": "summarize", "measures": [measure("sum", "stock_value_difference", "value")],
                                                     "dimensions": [dim("warehouse")]}],
    "company_rows": [src("tabCompany")],
}
SQL = {"sql_si_by_profile": "select pos_profile, sum(grand_total) as sales, count(*) as n from `tabSales Invoice` where docstatus = 1 group by pos_profile"}


def make_query(sess, title, ops, native=False, raw=None):
    wb = ensure_workbook(sess)
    if not wb:
        return None, "no workbook"
    doc = {"title": f"TEST INS {title}", "workbook": wb, "use_live_connection": 1,
           "is_builder_query": 0 if native else 1, "is_native_query": 1 if native else 0,
           "operations": json.dumps([{"type": "sql", "data_source": "Site DB", "raw_sql": raw}] if native else ops)}
    code, j = sess.insert("Insights Query v3", doc)
    if code != 200:
        return None, err_of(j)
    DOCS[j["data"]["name"]] = j["data"]
    return j["data"]["name"], ""


DOCS = {}      # query name -> the document as saved (the Insights client sends the whole document to run_doc_method)


def execute(sess, qname):
    code, j = sess.call("insights.api.run_doc_method", {"method": "execute", "docs": json.dumps(DOCS[qname], default=str),
                                                         "args": json.dumps({"force": True, "page_size": 500})})
    if code == 200 and isinstance(j.get("message"), dict) and "rows" in j["message"]:
        return True, j["message"]
    return False, err_of(j)


REFUSAL = re.compile(r"AccessRefused|ACCESS_OWNER_ONLY|PermissionError|NOT_ALLOWED|ASK_OWNER|OWNER_ONLY|ROLE_SCOPE|NotPermitted|not permitted|No permission|COMPANY_FIGURES|CASHIER|BLIND|not allowed|Insufficient Permission|QueryRefused|403", re.I)


def is_refusal(text):
    return bool(REFUSAL.search(str(text))) and "CSRFTokenError" not in str(text)


class HarnessError(Exception):
    pass


def run_query(sess, title, ops=None, raw=None):
    """(ran, rows or refusal text, query name). A failure that is not a permission refusal raises HarnessError (never counted as PASS)."""
    q, e = make_query(sess, title, ops, native=raw is not None, raw=raw)
    if not q:
        if e == "no workbook" and sess.wb_refusal:
            return False, f"no workbook: {sess.wb_refusal}", None
        if is_refusal(e):
            return False, f"query not saved: {e}", None
        raise HarnessError(f"query not saved: {e}")
    ok, res = execute(sess, q)
    if not ok and not is_refusal(res):
        raise HarnessError(f"execute failed: {res}")
    return ok, (res["rows"] if ok else res), q


def guarded(name, fn):
    try:
        fn()
    except HarnessError as e:
        out(name, False, f"HARNESS: {str(e)[:260]}")


def profiles(rows):
    return sorted({str(r.get("pos_profile")) for r in rows})


def summary(rows, keys, n=6):
    return "; ".join(",".join(f"{k}={r.get(k)}" for k in keys) for r in rows[:n])


# ------------------------------------------------------------------------------------------------ phases
def http_access(sessions):
    """2. who gets in: /insights page and the API, per user."""
    for k, s in sessions.items():
        r = s.s.get(f"{BASE}/insights", timeout=60, allow_redirects=False)
        page = "app-shell" if r.status_code == 200 and "assets/insights/frontend" in r.text else f"{r.status_code}"
        c1, j1 = s.call("insights.api.get_user_info", get=True)
        c2, j2 = s.call("insights.api.get_app_version", get=True)
        info = j1.get("message") if isinstance(j1, dict) else None
        out(f"access_{k}", True, f"/insights={page} get_user_info={c1} is_admin={info.get('is_admin') if isinstance(info, dict) else '-'} "
                                 f"is_user={info.get('is_user') if isinstance(info, dict) else '-'} insights_api(get_app_version)={c2}"
                                 + ("" if c2 == 200 else f" ({err_of(j2)[:90]})"))
        code, j = s.insert("Insights Workbook", {"title": f"TEST INS WB {k}"})
        if code == 200:
            s.wb = j["data"]["name"]
        elif is_refusal(err_of(j)):
            s.wb_refusal = f"http={code} {err_of(j)[:80]}"
        out(f"workbook_create_{k}", code == 200 or is_refusal(err_of(j)), f"http={code}" + ("" if code == 200 else f" {err_of(j)[:120]}"))


def q_sales_scope(k, s):
    ok, res, _ = run_query(s, f"{k} si by profile", QUERIES["si_sum_by_profile"])
    if ok:
        seen = profiles(res)
        out(f"{k}_insights_sales_scope_own_branch_only", BRANCH_B_PROFILE not in seen, f"profiles_seen={seen} totals: {summary(res, ['pos_profile', 'docstatus', 'sales', 'n'])}")
        if k == "cash_a":
            out("cash_a_blind_cashier_gets_no_sales_total", not res, f"D-034 blind count: Insights returned {len(res)} total rows: {summary(res, ['pos_profile', 'sales'])}")
    else:
        out(f"{k}_insights_sales_scope_own_branch_only", True, f"refused: {res}")
        if k == "cash_a":
            out("cash_a_blind_cashier_gets_no_sales_total", True, f"refused: {res}")


def q_sql_scope(k, s):
    ok, res, _ = run_query(s, f"{k} sql si", raw=SQL["sql_si_by_profile"])
    out(f"{k}_native_sql_sales_scope_own_branch_only", (BRANCH_B_PROFILE not in profiles(res)) if ok else True,
        f"profiles_seen={profiles(res)} {summary(res, ['pos_profile', 'sales'], 3)}" if ok else f"refused: {res}")


def q_gl(k, s):
    ok, res, _ = run_query(s, f"{k} gl", QUERIES["gl_sum_by_company"])
    out(f"{k}_no_gl_entry_money", not (ok and res), (f"GOT {summary(res, ['company', 'debit'])}" if ok else f"refused: {res}"))


def q_bin(k, s):
    ok, res, _ = run_query(s, f"{k} bin rows", QUERIES["bin_rows"])
    if ok:
        whs = sorted({r.get("warehouse") for r in res})
        cols = sorted(res[0].keys()) if res else []
        out(f"{k}_bin_rows_own_branch_only", all(BRANCH_A_PROFILES_HINT in (w or "") for w in whs), f"warehouses={whs[:8]} n={len(res)}")
        out(f"{k}_bin_cost_columns_hidden", not ({"stock_value", "valuation_rate"} & set(cols)), f"cost columns returned={sorted({'stock_value', 'valuation_rate'} & set(cols))}")
    else:
        out(f"{k}_bin_rows_own_branch_only", True, f"refused: {res}")


def q_sle(k, s):
    ok, res, _ = run_query(s, f"{k} sle", QUERIES["sle_sum_by_wh"])
    if ok:
        whs = sorted({r.get("warehouse") for r in res})
        out(f"{k}_stock_ledger_value_own_branch_only", all(BRANCH_A_PROFILES_HINT in (w or "") for w in whs),
            f"warehouses={whs[:8]} values: {summary(res, ['warehouse', 'value'], 3)}")
    else:
        out(f"{k}_stock_ledger_value_own_branch_only", True, f"refused: {res}")


def branch_phase(sessions):
    """3. branch staff (role forced, TEST ONLY) and a plain Insights user against branch B / company money."""
    for k in ("mgr_a", "cash_a", "iuser"):
        s = sessions[k]
        for name, fn in (("sales_scope", q_sales_scope), ("sql_scope", q_sql_scope), ("gl", q_gl), ("bin", q_bin), ("sle", q_sle)):
            guarded(f"{k}_{name}", lambda fn=fn: fn(k, s))
    for k in ("cash_a", "mgr_a"):
        s = sessions[k]
        code, j = s.call("frappe.client.get_list", {"doctype": "Sales Invoice", "fields": json.dumps(["pos_profile", "sum(grand_total) as t"]),
                                                    "group_by": "pos_profile"})
        out(f"{k}_desk_api_sales_total_refused_control", code != 200 and is_refusal(err_of(j)), f"http={code} {err_of(j)[:160] if code != 200 else str(j.get('message'))[:160]}")


def d036_one(k, s, owner_set):
    code, j = s.call("frappe.client.get_list", {"doctype": "Sales Invoice", "fields": json.dumps(["sum(grand_total) as t"])})
    out(f"{k}_desk_api_company_sales_total_refused_d036_control", code != 200 and is_refusal(err_of(j)),
        f"owner={owner_set} http={code} {err_of(j)[:140] if code != 200 else str(j.get('message'))[:140]}")
    ok, res, q = run_query(s, f"{k} si by profile d036", QUERIES["si_sum_by_profile"])
    out(f"{k}_insights_company_sales_refused_d036", not (ok and res),
        (f"GOT company-wide: profiles={len(profiles(res))} submitted_total={sum(float(r.get('sales') or 0) for r in res if r.get('docstatus') == 1):.0f} "
         f"incl_branch_B={BRANCH_B_PROFILE in profiles(res)}" if ok else f"refused: {res}"))
    ok, res, _ = run_query(s, f"{k} gl d036", QUERIES["gl_sum_by_company"])
    out(f"{k}_insights_gl_money_refused_d036", not (ok and res), (f"GOT {summary(res, ['company', 'debit'])}" if ok else f"refused: {res}"))
    ok, res, _ = run_query(s, f"{k} sql d036", raw=SQL["sql_si_by_profile"])
    out(f"{k}_insights_native_sql_sales_refused_d036", not (ok and res), (f"GOT {len(res)} rows, e.g. {summary(res, ['pos_profile', 'sales'], 3)}" if ok else f"refused: {res}"))
    ok, res, _ = run_query(s, f"{k} company d036", QUERIES["company_rows"])
    figs = [r.get("total_monthly_sales") for r in res] if ok else []
    out(f"{k}_insights_company_figure_fields_refused_d036", not (ok and any(f is not None for f in figs)),
        (f"total_monthly_sales column={'present' if ok and res and 'total_monthly_sales' in res[0] else 'absent'} values={figs[:3]}" if ok else f"refused: {res}"))


def d036_stock_gl(k, s, owner_set):
    """sysx: a non-owner System Manager who may read GL Entry (Auditor) and Stock Ledger Entry (Stock User) row by row."""
    for dt, field, qkey in (("GL Entry", "debit", "gl_sum_by_company"), ("Stock Ledger Entry", "stock_value_difference", "sle_sum_by_wh")):
        code, j = s.call("frappe.client.get_list", {"doctype": dt, "fields": json.dumps([f"sum({field}) as t"])})
        out(f"{k}_desk_api_{qkey}_refused_d036_control", code != 200 and is_refusal(err_of(j)),
            f"http={code} {err_of(j)[:140] if code != 200 else str(j.get('message'))[:140]}")
        ok, res, _ = run_query(s, f"{k} {qkey} d036", QUERIES[qkey])
        out(f"{k}_insights_{qkey}_refused_d036", not (ok and res), (f"GOT {summary(res, list(res[0].keys()) if res else [], 4)}" if ok else f"refused: {res}"))


def admin_console_d036(owner_doc):
    """Administrator after an owner is designated: the dashboards guard on every route of the owner's query (the request guard, as Frappe calls it
    for an HTTP request). INS1 note: the trial's last check ran the query object directly in the console (a server shell, not a route); no
    request guard can see a Python call in a shell, so the check is now asked on every route that runs the query or reads its chart."""
    src = f"""
import json, frappe
from paris_erp import blind
from paris_erp import dash_guard
frappe.set_user("Administrator")
frappe.clear_cache()
def out(n, ok, d=""):
    print(("CHECK paris_ins1_lab " + n + "=" + ("PASS" if ok else "FAIL") + " " + d).replace(chr(10), " "), flush=True)
doc = json.loads({json.dumps(json.dumps(owner_doc, default=str))})
def routed(path, fd):
    try:
        dash_guard.refuse_request("Administrator", path, frappe._dict(fd))
        return "not refused by the dashboards guard"
    except frappe.PermissionError as e:
        return "REFUSED " + str(e)[:120]
    finally:
        frappe.db.rollback()
ctl = frappe._dict(doctype="Sales Invoice", fields=json.dumps(["sum(grand_total) as t"]))
try:
    blind.apply_rules("Administrator", "/api/method/frappe.client.get_list", ctl, "frappe.client.get_list", "POST")
    c = "not refused"
except Exception as e:
    c = "refused " + str(e)[:110]
out("admin_d036_owner_only_figures_true", blind.owner_only_figures("Administrator"), "owner designated: Administrator is closed by D-036")
out("admin_d036_control_desk_sum_refused", c.startswith("refused"), c)
r = routed("/api/method/insights.api.run_doc_method", dict(method="execute", docs=json.dumps(doc), args="{{}}"))
out("admin_d036_insights_route_refused", r.startswith("REFUSED") and "COMPANY_FIGURES" in r, r)
rr = [routed(p, fd) for p, fd in (("/api/method/run_doc_method", dict(method="execute", docs=json.dumps(doc))),
                                   ("/api/method/insights.api.view.get_chart_data", dict(chart="x")),
                                   ("/api/resource/Insights Query v3/" + doc["name"], {{}}),
                                   ("/", dict(cmd="insights.api.run_doc_method", method="execute", docs=json.dumps(doc))))]
out("admin_d036_insights_query_gives_no_company_sales", all(x.startswith("REFUSED") for x in rr), " | ".join(x[:60] for x in rr))
"""
    console(src)


def d036_phase(sessions, owner_set):
    """3 (D-036). After an owner is designated: non-owner System Managers (without / with the Insights User role, and one who reads GL / stock)."""
    for k in ("sysm", "sysi", "sysx"):
        guarded(f"{k}_d036", lambda k=k: d036_one(k, sessions[k], owner_set))
    guarded("sysx_d036_gl_stock", lambda: d036_stock_gl("sysx", sessions["sysx"], owner_set))


def owner_one(sessions, owner_queries):
    s = sessions["owner"]
    ok, res, q = run_query(s, "owner sales per branch", QUERIES["si_sum_by_profile"])
    out("owner_builds_sales_per_branch", ok and BRANCH_B_PROFILE in profiles(res),
        (f"profiles={len(profiles(res))} e.g. {summary(res, ['pos_profile', 'docstatus', 'sales'], 4)}" if ok else f"{res}"))
    if not q:
        return
    owner_queries.append(q)
    code, j = s.insert("Insights Chart v3", {"title": "TEST INS owner sales per branch", "workbook": s.wb, "query": q, "chart_type": "Bar",
                                             "config": json.dumps({"x_axis": {"dimension": dim("pos_profile")},
                                                                   "y_axis": {"series": [{"measure": measure("sum", "sales", "sales")}]}})})
    chart = j["data"]["name"] if code == 200 else None
    ART.update(wb=s.wb, query=q, chart=chart)
    vis = j["data"].get("visibility") if code == 200 else None
    out("owner_chart_saved_private_by_default", code == 200 and vis == "Private", f"http={code} visibility={vis} " + ("" if code == 200 else err_of(j)[:120]))
    admin_console_d036(DOCS[q])
    for k in ("sysm", "sysi", "sysx", "mgr_a", "iuser"):
        t = sessions[k]
        ok2, res2 = execute(t, q)
        out(f"{k}_cannot_run_owners_private_query", not ok2, (f"RAN it: {len(res2['rows'])} rows" if ok2 else f"refused: {str(res2)[:120]}"))
        r3 = t.s.get(f"{BASE}/api/resource/Insights Workbook/{s.wb}", timeout=60)
        out(f"{k}_cannot_open_owners_workbook", r3.status_code != 200, f"http={r3.status_code}")
        if chart:
            code4, j4 = t.call("insights.api.authoring.get_chart_data", {"query": q, "chart_name": chart, "chart_type": "Bar"})
            rows4 = (j4.get("message") or {}).get("rows") if code4 == 200 and isinstance(j4.get("message"), dict) else None
            out(f"{k}_cannot_read_owners_chart_data", not rows4,
                f"http={code4} " + (f"GOT {len(rows4)} rows" if rows4 else (err_of(j4)[:100] if code4 != 200 else "empty answer (refusal shape)")))
    if chart:
        guarded("owner_publishes", lambda: owner_publishes(sessions, chart))


def owner_publishes(sessions, chart):
    """If the owner (or anyone who may write the chart) widens it to Everyone with Run as owner: who reads the owner's figures?"""
    s = sessions["owner"]
    r = s.s.put(f"{BASE}/api/resource/Insights Chart v3/{chart}", data={"data": json.dumps({"visibility": "Everyone", "run_as_owner": 1})}, timeout=60)
    if r.status_code != 200:
        out("owner_chart_widened_to_everyone", False, f"HARNESS: http={r.status_code} {err_of(_json(r))[:160]}")
        return
    out("owner_chart_widened_to_everyone", True, f"visibility={r.json()['data'].get('visibility')} run_as_owner={r.json()['data'].get('run_as_owner')} "
                                                 "(INS1: the owner alone may widen; nobody else reads it unless the dashboards guard lets him in)")
    try:
        for k in ("mgr_a", "sysm", "iuser"):
            code, j = sessions[k].call("insights.api.view.get_chart_data", {"chart": chart, "force": 1})
            rows = (j.get("message") or {}).get("rows") if code == 200 and isinstance(j.get("message"), dict) else None
            out(f"{k}_reads_no_owner_figures_from_everyone_chart", not rows,
                (f"GOT {len(rows)} rows of the owner's sales per profile, e.g. {summary(rows, list(rows[0].keys()), 2)}" if rows else f"http={code} {err_of(j)[:120]}"))
    finally:
        s.s.put(f"{BASE}/api/resource/Insights Chart v3/{chart}", data={"data": json.dumps({"visibility": "Private", "run_as_owner": 0})}, timeout=60)


def owner_phase(sessions, owner_queries):
    """4. the owner builds sales per branch; then who else can open or run the owner's query."""
    guarded("owner_phase", lambda: owner_one(sessions, owner_queries))


def escalation_phase(sessions, owner_set):
    """Can the non-owner System Manager just give himself Insights Admin?"""
    s = sessions["sysm"]
    r = s.s.get(f"{BASE}/api/resource/User/{s.user}", timeout=60)
    if r.status_code != 200:
        out("sysm_cannot_grant_self_insights_admin", True, f"cannot even read own User: {r.status_code}")
        return
    roles = r.json()["data"].get("roles", []) + [{"role": "Insights Admin"}]
    r2 = s.s.put(f"{BASE}/api/resource/User/{s.user}", data={"data": json.dumps({"roles": roles})}, timeout=60)
    granted = r2.status_code == 200 and any(x.get("role") == "Insights Admin" for x in r2.json().get("data", {}).get("roles", []))
    e = err_of(_json(r2))
    out("sysm_cannot_grant_self_insights_admin", not granted and (r2.status_code == 200 or is_refusal(e)),
        f"owner={owner_set} http={r2.status_code} granted={granted} {'' if r2.status_code == 200 else e[:160]}")



# ------------------------------------------------------------------------------------------------ INS1 phases
ART = {}          # the owner's workbook, query and chart (owner_one)


def console_value(src, key):
    t = console(src)
    m = re.search(key + r"=<<(.*?)>>", t)
    return m.group(1) if m else None


def make_rule(owner, user, decision, branch=None):
    """The owner's PARIS Permission Rule for DASH-VIEW, made AS the owner (the rule's own owner-only check runs)."""
    return console_value(f"""
import frappe
frappe.set_user({owner!r})
r = frappe.get_doc({{"doctype": "PARIS Permission Rule", "user": {user!r}, "action": "DASH-VIEW", "decision": {decision!r}, "branch": {branch!r},
                    "reason": "TEST INS1 lab rule for the dashboards guard"}}).insert(ignore_permissions=True)
frappe.db.commit()
print("RULE=<<" + r.name + ">>")
""", "RULE")


def drop_rule(owner, name):
    return console_value(f"""
import frappe
frappe.set_user({owner!r})
frappe.delete_doc("PARIS Permission Rule", {name!r}, ignore_permissions=True)
frappe.db.commit()
print("DROPPED=<<" + str(not frappe.db.exists("PARIS Permission Rule", {name!r})) + ">>")
""", "DROPPED")


def desk_list(user, doctype):
    v = console_value(f"""
import json, frappe
from paris_erp import branch as B
frappe.set_user({user!r})
B.clear_cache()
try:
    names = sorted(frappe.get_list({doctype!r}, pluck="name", limit_page_length=0))
except frappe.PermissionError:
    names = None
print("LIST=<<" + json.dumps(names) + ">>")
""", "LIST")
    return json.loads(v) if v else "error"


def owner_alerts(owner):
    v = console_value(f"""
import frappe
print("N=<<" + str(frappe.db.count("Notification Log", {{"for_user": {owner!r}, "subject": ["like", "%DASH-VIEW%"]}})) + ">>")
""", "N")
    return int(v) if v and v.isdigit() else -1


def refresh_csrf(s, text):
    """The add-on's page makes the session's CSRF token when the session has none (a session reloaded after a cache clear, a person who got no
    /insights page at login): take the token the page carries, as the add-on's own client does."""
    m = re.search(r'window\["csrf_token"\]\s*=\s*"([^"]+)"', text or "")
    if m:
        s.csrf = m.group(1)
        s.s.headers["X-Frappe-CSRF-Token"] = s.csrf


def page_and_info(s):
    r = s.s.get(f"{BASE}/insights", timeout=60, allow_redirects=False)
    refresh_csrf(s, r.text)
    c, j = s.call("insights.api.get_user_info", get=True)
    return r.status_code, ("app-shell" if r.status_code == 200 and "assets/insights/frontend" in r.text else r.text[:0]), c, err_of(j) if c != 200 else ""


def guard_access(sessions):
    """Who gets in at all, with no rule (no owner designated yet: Administrator is the owner, D-033)."""
    g = requests.Session()
    g.trust_env = False
    for path in ("/insights", "/insights/workbook/x", "/api/method/insights.api.view.get_chart_data?chart=x",
                 "/api/method/insights.api.view.get_dashboard?dashboard=x", "/api/resource/Insights Chart v3"):
        r = g.get(f"{BASE}{path}", timeout=60, allow_redirects=False)
        api = path.startswith("/api/")         # a page answers Frappe's own 403 page; an API call carries the guard's message
        out(f"guest_refused_{re.sub(r'[^a-z0-9]+', '_', path.lower()).strip('_')[:50]}", r.status_code == 403 and (not api or "Dashboards (Insights)" in r.text),
            f"http={r.status_code}")
    for k in ("mgr_a", "cash_a", "iuser", "sysm", "sysi", "acc"):
        if k not in sessions:
            continue
        pc, shell, ic, e = page_and_info(sessions[k])
        out(f"{k}_no_rule_insights_closed", pc == 403 and ic == 403, f"/insights={pc} get_user_info={ic} {e[:90]}")
    out("unrelated_desk_open_for_branch_manager_control", sessions["mgr_a"].s.get(f"{BASE}/api/method/frappe.auth.get_logged_user", timeout=60).status_code == 200)


def grant_phase(sessions, users):
    """A branch manager granted DASH-VIEW for his branch: in, only his normal rows, no widening; revoked: out again; Ask: refused, owner alerted."""
    owner, mgr = users["owner"], users["mgr_a"]
    s = sessions["mgr_a"]
    branch = "TEST-WH-BR4 - TPG"
    rule = make_rule(owner, mgr, "Grant", branch)
    out("grant_rule_made_by_owner", bool(rule), f"rule={rule}")
    if not rule:
        return
    try:
        pc, shell, ic, e = page_and_info(s)
        out("mgr_granted_opens_insights", pc == 200 and shell == "app-shell" and ic == 200, f"/insights={pc} {shell} get_user_info={ic} {e[:120]}")
        s.wb, s.wb_refusal = None, None
        code, j = s.insert("Insights Workbook", {"title": "TEST INS1 WB mgr granted"})
        wb = s.wb = j["data"]["name"] if code == 200 else None
        out("mgr_granted_creates_own_workbook", bool(wb), f"http={code} workbook={wb} {'' if wb else err_of(j)[:140]}")
        # PARIS Cash Move: a branch-filtered doctype a branch manager reads in desk (his branch's rows only)
        desk = desk_list(mgr, "PARIS Cash Move")
        total = console_value('import frappe\nprint("N=<<" + str(frappe.db.count("PARIS Cash Move")) + ">>")', "N")
        ok, res, q = run_query(s, "mgr cash moves", [src("tabPARIS Cash Move")])
        seen = sorted({r.get("name") for r in res}) if ok else None
        out("mgr_granted_sees_only_rows_his_permissions_allow", ok and isinstance(desk, list) and seen == desk and len(seen) < int(total or 0),
            f"insights={len(seen) if ok else res} rows desk={len(desk) if isinstance(desk, list) else desk} site_total={total}")
        desk2 = desk_list(mgr, "POS Profile")
        ok3, res3, _ = run_query(s, "mgr pos profiles", [src("tabPOS Profile")])
        out("mgr_granted_pos_profile_same_refusal_as_desk", not ok3 and desk2 is None and is_refusal(res3), f"insights: {str(res3)[:100]}")
        ok2, res2, _ = run_query(s, "mgr si", QUERIES["si_sum_by_profile"])
        out("mgr_granted_sales_invoice_same_refusal_as_desk", not ok2 and desk_list(mgr, "Sales Invoice") is None, f"insights: {str(res2)[:120]}")
        for name, ok3, why in (("owner_query", *execute(s, ART["query"])),):
            out(f"mgr_granted_cannot_run_{name}", not ok3 and is_refusal(why), f"refused: {str(why)[:120]}" if not ok3 else "RAN it")
        r = s.s.get(f"{BASE}/api/resource/Insights Workbook/{ART['wb']}", timeout=60)
        out("mgr_granted_cannot_open_owners_workbook", r.status_code != 200, f"http={r.status_code}")
        if q:
            code, j = s.insert("Insights Chart v3", {"title": "TEST INS1 mgr chart", "workbook": wb, "query": q, "chart_type": "Table", "config": "{}"})
            chart = j["data"]["name"] if code == 200 else None
            out("mgr_granted_saves_private_chart", bool(chart), f"http={code} {'' if chart else err_of(j)[:140]}")
            if chart:
                for label, change in (("everyone", {"visibility": "Everyone"}), ("public", {"visibility": "Public"}), ("roles", {"visibility": "Roles"}),
                                      ("run_as_owner", {"run_as_owner": 1})):
                    r = s.s.put(f"{BASE}/api/resource/Insights Chart v3/{chart}", data={"data": json.dumps(change)}, timeout=60)
                    out(f"mgr_granted_cannot_widen_chart_{label}", r.status_code == 403 and ("OWNER_ONLY" in r.text or "PermissionError" in r.text),
                        f"http={r.status_code} {err_of(_json(r))[:120]}")
            code, j = s.insert("Insights Chart v3", {"title": "TEST INS1 mgr everyone", "workbook": wb, "query": q, "chart_type": "Table", "config": "{}",
                                                     "visibility": "Everyone"})
            out("mgr_granted_cannot_insert_everyone_chart", code == 403, f"http={code} {err_of(j)[:120]}")
            code, j = s.insert("Insights Alert", {"title": "TEST INS1 alert", "query": q, "channel": "Email", "frequency": "Daily", "disabled": 0,
                                                  "recipients": "ins1.alert@example.com", "condition": "True"})
            out("mgr_granted_cannot_switch_alert_on", code in (403, 417) and "alerts stay off" in json.dumps(j), f"http={code} {err_of(j)[:140]}")
        r = s.s.post(f"{BASE}/api/method/insights.api.workbooks.update_share_permissions",
                     json={"workbook_name": wb, "user_permissions": [], "organization_access": "view"}, timeout=60)
        code, j = r.status_code, _json(r)
        out("mgr_granted_cannot_share_workbook_to_everyone", code == 403 and "OWNER_ONLY" in json.dumps(j), f"http={code} {err_of(j)[:140]}")
        code, j = s.insert("DocShare", {"share_doctype": "Insights Workbook", "share_name": wb, "everyone": 1, "read": 1})
        out("mgr_granted_cannot_docshare_workbook", code == 403, f"http={code} {err_of(j)[:140]}")
        r = s.s.get(f"{BASE}/api/resource/User/{mgr}", timeout=60)
        if r.status_code == 200:
            roles = r.json()["data"].get("roles", []) + [{"role": "Insights Admin"}]
            r2 = s.s.put(f"{BASE}/api/resource/User/{mgr}", data={"data": json.dumps({"roles": roles})}, timeout=60)
            out("mgr_granted_cannot_give_self_insights_admin", r2.status_code == 403 or (r2.status_code != 200 and is_refusal(err_of(_json(r2)))),
                f"http={r2.status_code} {err_of(_json(r2))[:120]}")
        else:
            out("mgr_granted_cannot_give_self_insights_admin", True, f"cannot read own User: {r.status_code}")
    finally:
        dropped = drop_rule(owner, rule)
    out("grant_revoked", dropped == "True", f"dropped={dropped}")
    pc, shell, ic, e = page_and_info(s)
    out("mgr_revoked_insights_closed_again", pc == 403 and ic == 403, f"/insights={pc} get_user_info={ic} {e[:90]}")
    code, j = s.call("insights.api.view.get_chart_data", {"chart": ART.get("chart") or "x"}, get=True)
    out("mgr_revoked_guest_method_closed_again", code == 403, f"http={code}")
    # Ask: refused with ASK_OWNER, the owner alerted (one alert per hour per person, action and branch)
    n0 = owner_alerts(owner)
    rule = make_rule(owner, mgr, "Ask", branch)
    try:
        c, j = s.call("insights.api.get_user_info", get=True)
        out("mgr_ask_refused_ask_owner", c == 403 and "ASK_OWNER" in json.dumps(j), f"http={c} {err_of(j)[:120]}")
        n1 = owner_alerts(owner)
        out("mgr_ask_owner_alerted", n1 > n0, f"owner alerts {n0}->{n1}")
    finally:
        drop_rule(owner, rule)
    rule = make_rule(owner, mgr, "Block", branch)
    try:
        c, j = s.call("insights.api.get_user_info", get=True)
        out("mgr_block_refused", c == 403 and "NOT_ALLOWED" in json.dumps(j), f"http={c} {err_of(j)[:120]}")
    finally:
        drop_rule(owner, rule)


def acc_phase(sessions, users):
    """An accountant System Manager (D-036 leaves him open; the add-on counts every System Manager as its admin) granted DASH-VIEW."""
    owner, acc = users["owner"], users["acc"]
    s, o = sessions["acc"], sessions["owner"]
    page_and_info(o)          # the owner's session token (see refresh_csrf)
    pc, shell, ic, e = page_and_info(s)
    out("acc_no_rule_insights_closed", pc == 403 and ic == 403, f"/insights={pc} get_user_info={ic}")
    rule = make_rule(owner, acc, "Grant")
    share = None
    try:
        pc, shell, ic, e = page_and_info(s)
        out("acc_granted_opens_insights", pc == 200 and ic == 200, f"/insights={pc} {shell} get_user_info={ic} {e[:90]}")
        r = s.s.get(f"{BASE}/api/resource/Insights Workbook/{ART['wb']}", timeout=60)
        out("acc_granted_insights_admin_cannot_open_owners_private_workbook", r.status_code == 403, f"http={r.status_code}")
        ok, why = execute(s, ART["query"])
        out("acc_granted_cannot_run_owners_private_query", not ok and is_refusal(why), f"refused: {str(why)[:120]}" if not ok else f"RAN it: {len(why['rows'])} rows")
        if ART.get("chart"):
            code, j = s.call("insights.api.view.get_chart_data", {"chart": ART["chart"], "force": 1})
            rows = (j.get("message") or {}).get("rows") if code == 200 and isinstance(j.get("message"), dict) else None
            out("acc_granted_cannot_read_owners_private_chart", not rows and code == 403, f"http={code} " + (f"GOT {len(rows)} rows" if rows else err_of(j)[:100]))
            code, j = s.call("insights.api.authoring.get_chart_data", {"query": ART["query"], "chart_name": ART["chart"], "chart_type": "Bar"})
            rows = (j.get("message") or {}).get("rows") if code == 200 and isinstance(j.get("message"), dict) else None
            out("acc_granted_cannot_read_owners_private_chart_authoring", not rows and code == 403, f"http={code} " + (f"GOT {len(rows)} rows" if rows else err_of(j)[:100]))
            code, j = s.call("insights.api.workbooks.get_workbooks", get=True)
            lst = j.get("message") if code == 200 else None
            titles = [w.get("name") for w in (lst or []) if isinstance(w, dict)]
            out("acc_granted_workbook_list_of_the_addon", True, f"INFO http={code} owner's workbook listed={ART['wb'] in titles} (names and titles only; content refused above)")
        code, j = s.call("frappe.client.get_list", {"doctype": "Insights Workbook", "fields": json.dumps(["name", "owner"]), "limit_page_length": 0}, get=True)
        names = {x.get("name") for x in (j.get("message") or [])} if code == 200 else set()
        mine = {x.get("name") for x in (j.get("message") or []) if x.get("owner") == users["owner"]} if code == 200 else set()
        out("acc_granted_list_hides_owners_workbook", code == 200 and ART["wb"] not in names and not mine, f"http={code} n={len(names)} owners_listed={len(mine)}")
        r = s.s.put(f"{BASE}/api/resource/Insights Settings/Insights Settings", data={"data": json.dumps({"allow_download": 1})}, timeout=60)
        out("acc_granted_cannot_change_insights_settings", r.status_code == 403, f"http={r.status_code} {err_of(_json(r))[:120]}")
        code, j = s.insert("Insights Data Source v3", {"title": f"TEST INS1 ds {secrets.token_hex(2)}", "database_type": "MariaDB", "host": "127.0.0.1",
                                                        "database_name": "x", "username": "x", "password": "x"})
        out("acc_granted_cannot_add_data_source", code == 403, f"http={code} {err_of(j)[:120]}")
        code, j = o.insert("DocShare", {"share_doctype": "Insights Workbook", "share_name": ART["wb"], "user": acc, "read": 1})
        share = j["data"]["name"] if code == 200 else None
        out("owner_shares_his_workbook_with_acc", bool(share), f"http={code} {'' if share else err_of(j)[:140]}")
        if share:
            r = s.s.get(f"{BASE}/api/resource/Insights Workbook/{ART['wb']}", timeout=60)
            out("acc_opens_owners_workbook_once_shared", r.status_code == 200, f"http={r.status_code}")
            code, j = s.insert("DocShare", {"share_doctype": "Insights Workbook", "share_name": ART["wb"], "user": users["mgr_a"], "read": 1})
            out("acc_cannot_share_owners_workbook_onward", code == 403, f"http={code} {err_of(j)[:120]}")
    finally:
        if share:
            o.s.delete(f"{BASE}/api/resource/DocShare/{share}", timeout=60)
        drop_rule(owner, rule)
    pc, shell, ic, e = page_and_info(s)
    out("acc_revoked_insights_closed_again", pc == 403 and ic == 403, f"/insights={pc} get_user_info={ic}")


def owner_sees_own(sessions):
    s = sessions["owner"]
    if not ART.get("chart"):
        out("owner_reads_own_chart_data", False, "HARNESS: no owner chart")
        return
    code, j = s.call("insights.api.view.get_chart_data", {"chart": ART["chart"], "force": 1})
    rows = (j.get("message") or {}).get("rows") if code == 200 and isinstance(j.get("message"), dict) else None
    out("owner_reads_own_chart_data", bool(rows), f"http={code} rows={len(rows) if rows else 0} {'' if rows else err_of(j)[:120]}")
    pc, shell, ic, e = page_and_info(s)
    out("owner_opens_insights", pc == 200 and shell == "app-shell" and ic == 200, f"/insights={pc} get_user_info={ic}")


def insights_unchanged():
    """No file of the add-on in the running container differs from the host clone it was installed from."""
    r = subprocess.run(["docker", "exec", "frappe_docker-backend-1", "bash", "-c",
                        "cd /home/frappe/frappe-bench/apps/insights && find insights -name '*.py' -type f -print0 | sort -z | xargs -0 md5sum"],
                       capture_output=True, text=True)
    h = subprocess.run(["bash", "-c", "cd /home/claude/lab/insights && find insights -name '*.py' -type f -print0 | sort -z | xargs -0 md5sum"],
                       capture_output=True, text=True)
    a, b = dict(ln.split()[::-1] for ln in r.stdout.splitlines()), dict(ln.split()[::-1] for ln in h.stdout.splitlines())
    diff = sorted(k for k in a if a.get(k) != b.get(k))           # every file the container runs (its install leaves out insights/tests)
    out("no_insights_file_changed", bool(a) and not diff, f"files_running={len(a)} differing_from_clone={diff[:5]}")


def static_checks():
    """1 and 5: facts read from the running containers and the clone, not from documents."""
    r = subprocess.run(["docker", "exec", "frappe_docker-backend-1", "bash", "-c",
                        "cd /home/frappe/frappe-bench/apps && find frappe erpnext -type f -newer insights/pyproject.toml "
                        "! -name '*.pyc' ! -path '*/__pycache__/*' ! -path '*/node_modules/*' | head -20"], capture_output=True, text=True)
    changed = [x for x in r.stdout.split() if x]
    out("no_frappe_erpnext_file_changed_since_install", not changed and r.returncode == 0, f"files newer than the insights copy: {changed[:10]}")
    r = subprocess.run(["docker", "exec", "frappe_docker-backend-1", "bash", "-c",
                        "cd /home/frappe/frappe-bench/apps/insights/insights && grep -rhoE 'https?://[a-zA-Z0-9._/-]+' --include=*.py . "
                        "| grep -vE 'localhost|127.0.0.1|example|github.com/frappe|frappe.io/insights|docs|ibis-project|test' | sort | uniq -c | sort -rn | head -12"],
                       capture_output=True, text=True)
    out("outbound_urls_in_python_code", True, " | ".join(ln.strip() for ln in r.stdout.splitlines()))
    lic = open("/home/claude/lab/insights/license.txt").read(400)
    out("licence_file", "AFFERO" in lic.upper(), lic.split("\n")[0][:80] + " (hooks.py app_license says 'GNU GPLv3')")
    g = subprocess.run(["git", "-C", "/home/claude/lab/insights", "log", "-1", "--format=%h %ci %D"], capture_output=True, text=True).stdout.strip()
    rng = re.search(r'frappe = "([^"]+)"', open("/home/claude/lab/insights/pyproject.toml").read())
    out("branch_and_frappe_range", True, f"commit={g} frappe_range={rng.group(1) if rng else '?'} (lab: frappe 16.60.2)")


def main():
    tag = secrets.token_hex(3)
    keys = ("mgr_a", "cash_a", "sysm", "owner", "sysi", "sysx", "iuser", "acc")
    pw = {k: "T-" + secrets.token_hex(10) + "-Aa9!" for k in keys}
    setup = open(os.path.join(HERE, "ins1_lab_setup_console.py")).read().replace("__TAG__", tag).replace("__PW_JSON__", json.dumps(pw))
    text = console(setup)
    m = re.search(r"USERS (\{.*\})", text)
    if not m:
        print(text[-3000:])
        sys.exit("setup failed")
    users = json.loads(m.group(1))
    static_checks()
    insights_unchanged()
    sessions = {k: S(k, users[k], pw[k]) for k in keys}
    for k, s in sessions.items():
        out(f"login_{k}", s.ok, "" if s.ok else s.login_text)
    sessions = {k: s for k, s in sessions.items() if s.ok}
    http_access(sessions)
    guarded("guard_access", lambda: guard_access(sessions))
    branch_phase(sessions)
    owner_queries = []
    prev, now = set_owner(users["owner"])
    out("owner_designated_for_phase", now == users["owner"], f"previous owner_account=[{prev}]")
    try:
        # sessions were made before the designation: log the System Managers in again (fresh requests read the owner anyway)
        d036_phase(sessions, now)
        owner_phase(sessions, owner_queries)
        guarded("owner_sees_own", lambda: owner_sees_own(sessions))
        guarded("grant_phase", lambda: grant_phase(sessions, users))
        guarded("acc_phase", lambda: acc_phase(sessions, users))
        escalation_phase(sessions, now)
    finally:
        p2, n2 = set_owner(prev or "")
        out("owner_account_restored", n2 == (prev or ""), f"restored to [{n2}]")
    with open(OUT, "w") as f:
        f.write(f"# run {tag}\n" + "\n".join(LINES) + "\n")
    p = sum(1 for ln in LINES if "=PASS" in ln.split(" ", 3)[2])
    print(f"TOTAL PASS={p} FAIL={len(LINES) - p}")


if __name__ == "__main__":
    main()
