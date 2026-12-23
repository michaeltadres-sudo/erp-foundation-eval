"""Insights lab trial, host side. Fills and runs the console setup, then checks over HTTP (the PARIS guards run per HTTP request),
designates a TEST owner for the D-036 phase and restores the previous owner_account in a finally block.
Writes every CHECK line to checks.txt next to this file. TEST data only; passwords live only in this process."""
import json
import os
import re
import secrets
import subprocess
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ERP = "/home/claude/lab/erp"
COMPOSE = ["docker", "compose", "-f", "frappe_docker/pwd.yml"]
BASE = "http://localhost:8080"
SYS = "insights_trial"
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
    path = f"/tmp/ins_trial_{secrets.token_hex(4)}.py"
    subprocess.run(["docker", "exec", "-i", "frappe_docker-backend-1", "bash", "-c", f"cat > {path}"], input=src, text=True, check=True)
    try:
        r = subprocess.run(COMPOSE + ["exec", "-T", "backend", "bench", "--site", "frontend", "console"],
                           input=f"exec(open({path!r}).read(), {{'__name__': 'insights_trial'}})\n", cwd=ERP,
                           capture_output=True, text=True, timeout=900)
    finally:
        subprocess.run(["docker", "exec", "frappe_docker-backend-1", "rm", "-f", path])
    text = ANSI.sub("", r.stdout + r.stderr)
    for ln in text.splitlines():
        m = re.match(r"^(?:In \[\d+\]: )?(CHECK insights_trial [A-Za-z0-9_]+=(?:PASS|FAIL).*)", ln)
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
        page = self.s.get(f"{BASE}/insights", timeout=60)
        m = re.search(r'window\["csrf_token"\]\s*=\s*"([^"]+)"', page.text)
        self.csrf = m.group(1) if m else None
        if self.csrf:
            self.s.headers["X-Frappe-CSRF-Token"] = self.csrf
        self.ok = self.ok and bool(self.csrf)
        if not self.csrf:
            self.login_text += " | no csrf token on /insights"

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


REFUSAL = re.compile(r"AccessRefused|ACCESS_OWNER_ONLY|PermissionError|NotPermitted|not permitted|No permission|COMPANY_FIGURES|CASHIER|BLIND|not allowed|Insufficient Permission|QueryRefused|403", re.I)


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
    """Administrator after an owner is designated: the PARIS rule set for the Insights route, and the owner's query run as Administrator."""
    src = f"""
import json, frappe
from paris_erp import blind
frappe.set_user("Administrator")
frappe.clear_cache()
def out(n, ok, d=""):
    print(("CHECK insights_trial " + n + "=" + ("PASS" if ok else "FAIL") + " " + d).replace(chr(10), " "), flush=True)
doc = json.loads({json.dumps(json.dumps(owner_doc, default=str))})
fd = frappe._dict(method="execute", docs=json.dumps(doc), args="{{}}")
try:
    blind.apply_rules("Administrator", "/api/method/insights.api.run_doc_method", fd, "insights.api.run_doc_method", "POST")
    routed = "not refused by the PARIS rule set"
except Exception as e:
    routed = "REFUSED " + str(e)[:160]
ctl = frappe._dict(doctype="Sales Invoice", fields=json.dumps(["sum(grand_total) as t"]))
try:
    blind.apply_rules("Administrator", "/api/method/frappe.client.get_list", ctl, "frappe.client.get_list", "POST")
    c = "not refused"
except Exception as e:
    c = "refused " + str(e)[:110]
out("admin_d036_owner_only_figures_true", blind.owner_only_figures("Administrator"), "owner designated: Administrator is closed by D-036")
out("admin_d036_control_desk_sum_refused", c.startswith("refused"), c)
out("admin_d036_insights_route_refused", routed.startswith("REFUSED"), routed)
q = frappe.get_doc(doc)
try:
    r = q.execute(force=True)
    rows = r["rows"]
    out("admin_d036_insights_query_gives_no_company_sales", not rows, "GOT " + str(len(rows)) + " rows, company-wide total=" + str(sum(float(x.get("sales") or 0) for x in rows if x.get("docstatus") == 1)))
except Exception as e:
    out("admin_d036_insights_query_gives_no_company_sales", True, "refused " + str(e)[:160])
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
    out("owner_chart_widened_to_everyone", True, f"visibility={r.json()['data'].get('visibility')} run_as_owner={r.json()['data'].get('run_as_owner')} (one setting, no PARIS check)")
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
    keys = ("mgr_a", "cash_a", "sysm", "owner", "sysi", "sysx", "iuser")
    pw = {k: "T-" + secrets.token_hex(10) + "-Aa9!" for k in keys}
    setup = open(os.path.join(HERE, "setup_console.py")).read().replace("__TAG__", tag).replace("__PW_JSON__", json.dumps(pw))
    text = console(setup)
    m = re.search(r"USERS (\{.*\})", text)
    if not m:
        print(text[-3000:])
        sys.exit("setup failed")
    users = json.loads(m.group(1))
    static_checks()
    sessions = {k: S(k, users[k], pw[k]) for k in keys}
    for k, s in sessions.items():
        out(f"login_{k}", s.ok, "" if s.ok else s.login_text)
    sessions = {k: s for k, s in sessions.items() if s.ok}
    http_access(sessions)
    branch_phase(sessions)
    owner_queries = []
    prev, now = set_owner(users["owner"])
    out("owner_designated_for_phase", now == users["owner"], f"previous owner_account=[{prev}]")
    try:
        # sessions were made before the designation: log the System Managers in again (fresh requests read the owner anyway)
        d036_phase(sessions, now)
        owner_phase(sessions, owner_queries)
        escalation_phase(sessions, now)
    finally:
        p2, n2 = set_owner(prev or "")
        out("owner_account_restored", n2 == (prev or ""), f"restored to [{n2}]")
    with open(os.path.join(HERE, "checks.txt"), "w") as f:
        f.write(f"# run {tag}\n" + "\n".join(LINES) + "\n")
    p = sum(1 for ln in LINES if "=PASS" in ln.split(" ", 3)[2])
    print(f"TOTAL PASS={p} FAIL={len(LINES) - p}")


if __name__ == "__main__":
    main()
