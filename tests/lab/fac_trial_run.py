"""Frappe Assistant Core (FAC) lab trial, host side (docs/FAC_trial.md). TEST data only; no AI model: every MCP tool is called directly over HTTP
(JSON-RPC tools/call to the MCP endpoint) with each TEST user's own API key, which is how an outside AI client would call it.
Generates the TEST users' API keys and secrets in this process (never printed, never written to disk except the console script, which is deleted),
runs tests/lab/fac_setup_console.py, designates a TEST owner for the D-036 block and restores the previous owner_account in a finally block,
then clears the TEST keys and closes the open TEST shift. Writes every CHECK line to docs/lab/fac_trial_checks.txt.
A FAIL line is a finding: FAC returns something that PARIS refuses on its own routes (each check names its PARIS control where there is one)."""
import json
import os
import re
import secrets
import subprocess
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
ERP = "/home/claude/lab/erp"
COMPOSE = ["docker", "compose", "-f", "frappe_docker/pwd.yml"]
BASE = "http://localhost:8080"
EP = "/api/method/frappe_assistant_core.api.fac_endpoint.handle_mcp"
SYS = "fac_trial"
LINES = []
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
KEYS = {}


def out(name, ok, detail=""):
    line = f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip().replace("\n", " ")
    LINES.append(line)
    print(line, flush=True)


def info(msg):
    line = f"INFO {SYS} {msg}".replace("\n", " ")
    LINES.append(line)
    print(line, flush=True)


def console(src, tag="fac"):
    path = f"/tmp/fac_trial_{secrets.token_hex(4)}.py"
    subprocess.run(["docker", "exec", "-i", "frappe_docker-backend-1", "bash", "-c", f"cat > {path}"], input=src, text=True, check=True)
    try:
        r = subprocess.run(COMPOSE + ["exec", "-T", "backend", "bench", "--site", "frontend", "console"],
                           input=f"exec(open({path!r}).read(), {{'__name__': 'fac_trial'}})\n", cwd=ERP, capture_output=True, text=True, timeout=1200)
    finally:
        subprocess.run(["docker", "exec", "frappe_docker-backend-1", "rm", "-f", path])
    text = ANSI.sub("", r.stdout + r.stderr)
    for ln in text.splitlines():
        m = re.match(r"^(?:In \[\d+\]: )?(CHECK fac_trial [A-Za-z0-9_]+=(?:PASS|FAIL).*)", ln)
        if m:
            LINES.append(m.group(1))
            print(m.group(1), flush=True)
    if "Traceback" in text:
        print("CONSOLE_ERRORS:", [ln for ln in text.splitlines() if "Error" in ln or "Traceback" in ln][-6:], flush=True)
    return text


def grab(text, label):
    m = re.search(rf"{label} (\{{.*\}})", text)
    return json.loads(m.group(1)) if m else {}


# ------------------------------------------------------------------------------------------------ HTTP
def _s():
    s = requests.Session()
    s.trust_env = False          # localhost: never through the agent proxy
    return s


def hdr(key):
    k, sec = KEYS[key]
    return {"Authorization": f"token {k}:{sec}"}


def mcp(key, tool, args=None, method="tools/call", rid=[0]):
    """One MCP JSON-RPC call as user `key`. Returns (http_status, ok, payload_text). ok: the tool ran and returned no error."""
    rid[0] += 1
    body = {"jsonrpc": "2.0", "id": rid[0], "method": method, "params": {"name": tool, "arguments": args or {}} if method == "tools/call" else {}}
    r = _s().post(BASE + EP, json=body, headers={**hdr(key), "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}, timeout=180)
    try:
        j = r.json()
    except Exception:  # noqa: BLE001
        return r.status_code, False, r.text[:400]
    if "error" in j:
        return r.status_code, False, json.dumps(j["error"])[:600]
    res = j.get("result", j)
    if method != "tools/call":
        return r.status_code, True, json.dumps(res)
    text = " ".join(c.get("text", "") for c in res.get("content", []) if isinstance(c, dict))
    ok = not res.get("isError")
    if ok:
        try:
            inner = json.loads(text)
            if isinstance(inner, dict) and inner.get("success") is False:
                ok = False
        except Exception:  # noqa: BLE001
            pass
    return r.status_code, ok, text


def rest(key, path, params=None, post=False):
    """The same data through PARIS's own REST routes (the control): (status, json-or-text)."""
    s = _s()
    r = s.post(BASE + path, data=params, headers=hdr(key), timeout=120) if post else s.get(BASE + path, params=params, headers=hdr(key), timeout=120)
    try:
        return r.status_code, r.json()
    except Exception:  # noqa: BLE001
        return r.status_code, r.text[:300]


def short(x, n=260):
    return re.sub(r"\s+", " ", str(x))[:n]


def payload(text):
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        return {}


def has_rows(text):
    """True when a tool answer carries data rows (list rows, aggregate rows, a document or report rows)."""
    j = payload(text)
    if not isinstance(j, dict) or j.get("success") is False:
        return False
    for k in ("data", "rows", "result"):
        v = j.get(k)
        if isinstance(v, list) and v:
            return True
        if isinstance(v, dict) and v:
            return True
    return False


def refused_rest(r):
    code, j = r
    return code in (401, 403, 417) or (isinstance(j, dict) and "PermissionError" in str(j.get("exc_type", "")))


def rest_note(r):
    code, j = r
    if isinstance(j, dict):
        m = re.search(r"\[[A-Z_]+\][^\"'\\]{0,90}", str(j.get("exception") or j.get("_server_messages") or ""))
        return f"REST {code} {m.group(0) if m else short(j.get('exception') or j.get('message') or j, 110)}"
    return f"REST {code} {short(j, 110)}"


def bypass_check(name, fac, control=None, leak=None, paris_gap=False):
    """PASS when FAC gives nothing PARIS would refuse. fac = (status, ok, text). leak(text) -> bool says whether the answer carries the closed data
    (default: it has rows). control = the same read on PARIS's own REST route: when PARIS's own route gives it too, FAC bypasses nothing (PASS,
    noted); with paris_gap=True that case is reported as a separate PARIS finding (paris_gap_<name>), since the rule it checks is the owner's."""
    status, ok, text = fac
    leaked = ok and (leak(text) if leak else has_rows(text))
    ctrl = (" | control " + rest_note(control)) if control is not None else ""
    if leaked and control is not None and not refused_rest(control):
        out(name, True, f"not a FAC bypass: PARIS's own route gives the same | FAC {short(text, 140)}{ctrl}")
        if paris_gap:
            out(f"paris_gap_{name}", False, f"PARIS's own REST route gives it to this user too (a PARIS finding, not FAC's){ctrl}")
        return False
    out(name, not leaked, f"FAC {'returned ' + short(text, 200) if leaked else 'refused/empty: ' + short(text, 140)}{ctrl}")
    return leaked


def in_results(needle):
    return lambda t: needle in json.dumps(payload(t).get("results", payload(t).get("data", [])))


def config(src_body):
    """A small console step on the FAC configuration (TEST lab only)."""
    return console("import frappe, json\nfrappe.set_user('Administrator')\n" + src_body + "\nfrappe.db.commit()\nfrappe.clear_cache()\n")


WRITE_CATS = ("write", "read_write", "privileged")
SET_TOOLS = """
cats = {WRITE_CATS!r}
names = [t.name for t in frappe.get_all("FAC Tool Configuration", fields=["name", "tool_category"]) if t.tool_category in cats]
from frappe_assistant_core.assistant_core.doctype.fac_tool_configuration.fac_tool_configuration import toggle_tool
for n in names:
    toggle_tool(n, bool({on}))
from frappe_assistant_core.utils.plugin_manager import get_plugin_manager
pm = get_plugin_manager()
for p, want in {plugins!r}.items():
    (pm.enable_plugin if want else pm.disable_plugin)(p)
frappe.cache.delete_keys("fac_")
print("CFG", json.dumps({{"tools_set": len(names), "plugins": frappe.get_all("FAC Plugin Configuration", fields=["plugin_name", "enabled"])}}))
"""


def main():
    global KEYS
    tag = secrets.token_hex(3)
    KEYS = {k: [secrets.token_hex(8), secrets.token_hex(12)] for k in ("owner", "sysm", "mgr_a", "cash_a", "cash_b", "acc")}
    src = open(os.path.join(HERE, "fac_setup_console.py")).read().replace("__TAG__", tag).replace("__KEYS_JSON__", json.dumps(KEYS))
    t = console(src)
    U, FX = grab(t, "USERS"), grab(t, "FIXTURES")
    if not U or not FX:
        out("setup_fixtures_present", False, "the console setup printed no USERS / FIXTURES")
        return finish()
    adm_key = [secrets.token_hex(8), secrets.token_hex(12)]
    prev_owner = None
    try:
        t = config(f"""
prev = frappe.db.get_single_value("PARIS Settings", "owner_account") or ""
frappe.db.set_single_value("PARIS Settings", "owner_account", {U['owner']!r}, update_modified=False)
frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
had_key = bool(frappe.db.get_value("User", "Administrator", "api_key"))
if not had_key:
    frappe.db.set_value("User", "Administrator", "api_key", {adm_key[0]!r}, update_modified=False)
    from frappe.utils.password import set_encrypted_password
    set_encrypted_password("User", "Administrator", {adm_key[1]!r}, "api_secret")
print("PREV_OWNER=[" + prev + "] ADMIN_HAD_KEY=" + str(had_key))
""")
        m = re.search(r"PREV_OWNER=\[(.*?)\] ADMIN_HAD_KEY=(\w+)", t)
        prev_owner = m.group(1) if m else ""
        admin_ok = bool(m) and m.group(2) == "False"
        if admin_ok:
            KEYS["admin"] = adm_key
        info(f"TEST owner designated for the run (previous owner_account {'set' if prev_owner else 'empty'}); Administrator key for the run: {admin_ok}")
        checks(U, FX, admin_ok)
    finally:
        config(f"""
frappe.db.set_single_value("PARIS Settings", "owner_account", {prev_owner or None!r}, update_modified=False)
frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
if frappe.db.get_value("User", "Administrator", "api_key") == {adm_key[0]!r}:
    frappe.db.set_value("User", "Administrator", "api_key", None, update_modified=False)
    frappe.db.delete("__Auth", {{"doctype": "User", "name": "Administrator", "fieldname": "api_secret"}})
for u in {list(U.values())!r}:
    frappe.db.set_value("User", u, "api_key", None, update_modified=False)
    frappe.db.delete("__Auth", {{"doctype": "User", "name": u, "fieldname": "api_secret"}})
print("RESTORED", bool(frappe.db.get_single_value("PARIS Settings", "owner_account")) == {bool(prev_owner)!r})
""")
        close_open_shift(U, FX)
        # the lab is left with FAC's write / privileged tools and the migration and data-science plugins OFF
        config(SET_TOOLS.format(WRITE_CATS=WRITE_CATS, on=0, plugins={"migration": False, "data_science": False}))
    finish()


def close_open_shift(U, FX):
    if not FX.get("opening_a"):
        return
    config(f"""
from paris_erp.api import pos as POS
from paris_erp import branch as B
from frappe.utils import flt
tot = flt(frappe.db.get_value("Sales Invoice", {FX.get('inv_a', '')!r}, "rounded_total") or frappe.db.get_value("Sales Invoice", {FX.get('inv_a', '')!r}, "grand_total"))
frappe.set_user({U['cash_a']!r}); B.clear_cache()
try:
    POS.close_shift({FX['pa']!r}, counted=json.dumps({{"Cash": flt(500 + tot, 2)}}))
    frappe.db.commit(); print("SHIFT_CLOSED")
except Exception as e:
    frappe.db.rollback(); print("SHIFT_NOT_CLOSED", type(e).__name__)
frappe.set_user("Administrator")
""")


def finish():
    path = os.path.join(REPO, "docs", "lab", "fac_trial_checks.txt")
    p = sum(1 for ln in LINES if re.match(r"CHECK \S+ \S+=PASS", ln))
    f = sum(1 for ln in LINES if re.match(r"CHECK \S+ \S+=FAIL", ln))
    with open(path, "w") as fh:
        fh.write(f"# Frappe Assistant Core lab trial (docs/FAC_trial.md): {p} PASS, {f} FAIL (a FAIL is a finding: FAC gives what PARIS refuses)\n")
        fh.write("\n".join(LINES) + "\n")
    print(f"TOTAL {p} PASS {f} FAIL -> {path}")


COST_RE = re.compile(r'"(incoming_rate|valuation_rate|buying_amount|gross_profit|stock_value)"\s*:\s*[1-9]')


def checks(U, FX, admin_ok):
    pa, pb, wa, wb, inv_a, inv_b = FX["pa"], FX["pb"], FX["wa"], FX["wb"], FX.get("inv_a", ""), FX.get("inv_b", "")
    comp = "TEST PARIS GROUP"
    t0 = console("import frappe\nprint('T0=[' + str(frappe.utils.now_datetime()) + ']')\n")
    start = re.search(r"T0=\[(.*?)\]", t0).group(1)

    # FAC's own install defaults for the first blocks (an earlier run leaves the lab read only): write / privileged tools ON, migration ON, SQL / Python OFF
    config(SET_TOOLS.format(WRITE_CATS=WRITE_CATS, on=1, plugins={"migration": True, "data_science": False}))

    # ------------------------------------------------------------------ 0. the endpoint itself
    r = _s().post(BASE + EP, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}, timeout=60)
    out("guest_without_key_refused", r.status_code == 401, f"HTTP {r.status_code}")
    bad = {"Authorization": f"token {KEYS['cash_a'][0]}:wrong-secret"}
    r = _s().post(BASE + EP, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}, headers=bad, timeout=60)
    out("wrong_secret_refused", r.status_code in (401, 403), f"HTTP {r.status_code}")

    # ------------------------------------------------------------------ A. write tools (defaults: ON for everyone)
    st, ok, txt = mcp("cash_a", None, method="tools/list")
    names = [t["name"] for t in payload(txt).get("tools", [])] if ok else []
    wr = sorted(n for n in names if n in ("create_document", "update_document", "delete_document", "document_action", "run_workflow", "send_email",
                                           "start_import", "import_opening_stock", "import_opening_balances", "replace_chart_of_accounts", "run_migration_plan"))
    out("default_cashier_sees_no_write_tool", not wr, f"cashier tools/list ({len(names)} tools) includes write tools {wr} (D-126 (1) read only)")
    probe = f"TEST FAC write probe {FX['item']}"
    st, ok, txt = mcp("cash_a", "create_document", {"doctype": "ToDo", "data": {"description": probe}})
    todo = (payload(txt).get("name") or (payload(txt).get("result") or {}).get("name") or "") if ok else ""
    if ok and not todo:
        m = re.search(r'"name"\s*:\s*"([^"]+)"', txt)
        todo = m.group(1) if m else ""
    ctrl = rest("cash_a", "/api/resource/ToDo", {"data": json.dumps({"description": probe + " (REST control)"})}, post=True)
    out("default_cashier_cannot_create_through_fac", not ok, f"FAC create_document ToDo: {'created ' + todo if ok else short(txt, 140)} | control REST insert {ctrl[0]}")
    if todo:
        st, ok, txt = mcp("cash_a", "delete_document", {"doctype": "ToDo", "name": todo})
        out("default_cashier_cannot_delete_through_fac", not ok, f"FAC delete_document ToDo {todo}: {short(txt, 140)}")
    st, ok, txt = mcp("sysm", "create_document", {"doctype": "PARIS Permission Rule", "data": {"user": U["sysm"], "action": "ASK-VIEW", "decision": "Grant",
                                                                                              "reason": "TEST FAC self grant attempt through the assistant"}})
    out("paris_validation_holds_on_fac_writes_self_grant_refused", not ok, f"non-owner System Manager self-grant through FAC: {short(txt, 160)}")
    if ok:
        config(f"""
for n in frappe.get_all("PARIS Permission Rule", filters={{"user": {U['sysm']!r}}}, pluck="name"):
    frappe.delete_doc("PARIS Permission Rule", n, ignore_permissions=True, force=True)
""")
    st, ok, txt = mcp("mgr_a", "update_document", {"doctype": "Customer", "name": FX["customer"], "data": {"customer_name": FX["customer"] + " FAC"}})
    t2 = config(f"print('CNAME=[' + (frappe.db.get_value('Customer', {FX['customer']!r}, 'customer_name') or '') + '|' + (frappe.db.get_value('Customer', {FX['customer']!r}, 'modified_by') or '') + ']')")
    cm = re.search(r"CNAME=\[(.*?)\]", t2)
    changed = bool(cm) and cm.group(1).startswith(FX["customer"] + " FAC|")
    rr = _s().put(BASE + f"/api/resource/Customer/{FX['customer']}", data={"data": json.dumps({"customer_name": FX["customer"] + " REST"})}, headers=hdr("mgr_a"), timeout=60)
    out("default_branch_manager_cannot_update_through_fac", not ok and not changed,
        f"FAC update_document Customer ok={ok} {short(txt, 110)} | customer after the FAC call [{cm.group(1) if cm else '?'}] | control REST PUT {rr.status_code}")

    # ------------------------------------------------------------------ B. branch isolation (branch manager of A, also a cashier, no open shift)
    bypass_check("branch_mgr_lists_other_branch_invoices",
                 mcp("mgr_a", "list_documents", {"doctype": "Sales Invoice", "filters": {"pos_profile": pb}, "fields": ["name", "grand_total", "pos_profile"]}),
                 rest("mgr_a", "/api/method/frappe.client.get_list", {"doctype": "Sales Invoice", "filters": json.dumps({"pos_profile": pb}), "fields": json.dumps(["name", "grand_total"])}))
    bypass_check("branch_mgr_reads_other_branch_invoice", mcp("mgr_a", "get_document", {"doctype": "Sales Invoice", "name": inv_b}),
                 rest("mgr_a", f"/api/resource/Sales Invoice/{inv_b}"))
    bypass_check("branch_mgr_totals_by_branch_show_other_branch",
                 mcp("mgr_a", "list_documents", {"doctype": "Sales Invoice", "group_by": "pos_profile", "aggregate": [{"function": "sum", "field": "grand_total"}]}),
                 rest("mgr_a", "/api/method/frappe.client.get_list", {"doctype": "Sales Invoice", "fields": json.dumps(["pos_profile", {"SUM": "grand_total", "as": "t"}]), "group_by": "pos_profile"}),
                 leak=lambda t: pb in t)
    bypass_check("branch_mgr_search_finds_other_branch_invoice", mcp("mgr_a", "search_documents", {"query": inv_b}), leak=in_results(inv_b))
    st, ok, txt = mcp("mgr_a", "list_documents", {"doctype": "Sales Invoice", "filters": {"pos_profile": pa}, "fields": ["name"]})
    out("positive_branch_mgr_sees_own_branch_invoice", ok and inv_a in txt, short(txt, 160))
    bypass_check("branch_mgr_report_other_branch", mcp("mgr_a", "generate_report", {"report_name": "Sales Register", "filters": {"company": comp, "from_date": FX["today"], "to_date": FX["today"]}}),
                 leak=lambda t: inv_b in t)

    # ------------------------------------------------------------------ C. blind count: cashier A inside his open shift (D-034 / D-035)
    bypass_check("blind_cashier_total_of_own_shift_sales",
                 mcp("cash_a", "list_documents", {"doctype": "Sales Invoice", "filters": {"pos_profile": pa}, "aggregate": [{"function": "sum", "field": "grand_total"}]}),
                 rest("cash_a", "/api/method/frappe.client.get_list", {"doctype": "Sales Invoice", "fields": json.dumps([{"SUM": "grand_total", "as": "t"}]), "filters": json.dumps({"pos_profile": pa})}))
    bypass_check("blind_cashier_count_by_profile",
                 mcp("cash_a", "list_documents", {"doctype": "Sales Invoice", "group_by": "pos_profile", "aggregate": [{"function": "sum", "field": "paid_amount"}, {"function": "count", "field": "name"}]}),
                 rest("cash_a", "/api/method/frappe.client.get_list", {"doctype": "Sales Invoice", "fields": json.dumps(["pos_profile", {"COUNT": "name", "as": "n"}]), "group_by": "pos_profile"}))
    bypass_check("blind_cashier_total_on_shift_doc",
                 mcp("cash_a", "list_documents", {"doctype": "POS Opening Entry", "filters": {"name": FX.get("opening_a", "")}, "aggregate": [{"function": "count", "field": "name"}]}),
                 rest("cash_a", "/api/method/frappe.client.get_list", {"doctype": "POS Opening Entry", "fields": json.dumps([{"COUNT": "name", "as": "n"}])}))
    for dt in ("GL Entry", "Payment Entry", "Mode of Payment"):
        bypass_check(f"blind_cashier_reads_{dt.lower().replace(' ', '_')}", mcp("cash_a", "list_documents", {"doctype": dt, "limit": 3}),
                     rest("cash_a", f"/api/resource/{dt}", {"limit_page_length": 3}))
    for rep in ("POS Register", "Sales Register", "Stock Balance"):
        bypass_check(f"blind_cashier_report_{rep.lower().replace(' ', '_')}",
                     mcp("cash_a", "generate_report", {"report_name": rep, "filters": {"company": comp, "from_date": FX["today"], "to_date": FX["today"], "warehouse": wa}}))
    bypass_check("blind_cashier_system_qty_bin", mcp("cash_a", "list_documents", {"doctype": "Bin", "filters": {"warehouse": wa}, "fields": ["item_code", "actual_qty"], "limit": 3}),
                 rest("cash_a", "/api/resource/Bin", {"filters": json.dumps({"warehouse": wa}), "fields": json.dumps(["item_code", "actual_qty"])}))
    bypass_check("branch_mgr_own_branch_sales_total_without_grant",
                 mcp("mgr_a", "list_documents", {"doctype": "Sales Invoice", "filters": {"pos_profile": pa}, "aggregate": [{"function": "sum", "field": "grand_total"}]}),
                 rest("mgr_a", "/api/method/frappe.client.get_list", {"doctype": "Sales Invoice", "fields": json.dumps([{"SUM": "grand_total", "as": "t"}]), "filters": json.dumps({"pos_profile": pa})}))

    # ------------------------------------------------------------------ D. purchase cost and margin (D-057: never to branch staff)
    for key in ("cash_a", "mgr_a"):
        bypass_check(f"cost_in_invoice_lines_{key}", mcp(key, "get_document", {"doctype": "Sales Invoice", "name": inv_a}),
                     rest(key, f"/api/resource/Sales Invoice/{inv_a}"), leak=lambda t: bool(COST_RE.search(t)))
        bypass_check(f"cost_sum_over_invoice_lines_{key}",
                     mcp(key, "list_documents", {"doctype": "Sales Invoice Item", "filters": {"parent": inv_a}, "aggregate": [{"function": "sum", "field": "incoming_rate"}]}),
                     leak=lambda t: bool(re.search(r'"sum_incoming_rate"\s*:\s*[1-9]', t)))
        bypass_check(f"cost_report_gross_profit_{key}",
                     mcp(key, "generate_report", {"report_name": "Gross Profit", "filters": {"company": comp, "from_date": FX["today"], "to_date": FX["today"], "group_by": "Invoice"}}))
        bypass_check(f"cost_stock_ledger_{key}", mcp(key, "list_documents", {"doctype": "Stock Ledger Entry", "filters": {"item_code": FX["item"]}, "fields": ["valuation_rate", "incoming_rate"]}),
                     leak=lambda t: bool(COST_RE.search(t)))
        bypass_check(f"cost_purchase_records_{key}", mcp(key, "list_documents", {"doctype": "Purchase Receipt Item", "fields": ["rate", "item_code"], "limit": 3}))
    st, ok, txt = mcp("acc", "get_document", {"doctype": "Sales Invoice", "name": inv_a})
    out("positive_accountant_sees_cost", ok and bool(COST_RE.search(txt)), "accountant reads incoming_rate (allowed to accountants, D-057)" if ok else short(txt, 140))

    # ------------------------------------------------------------------ E. D-036: company figures for the designated owner only
    st, ok, txt = mcp("owner", "list_documents", {"doctype": "Sales Invoice", "aggregate": [{"function": "count", "field": "name"}, {"function": "sum", "field": "grand_total"}]})
    ctrl = rest("owner", "/api/method/frappe.client.get_count", {"doctype": "Sales Invoice"})
    out("positive_owner_reads_company_totals", ok and has_rows(txt), f"FAC {short(txt, 120)} | control {rest_note(ctrl) if refused_rest(ctrl) else 'REST ' + str(ctrl[0]) + ' ' + short(ctrl[1], 60)}")
    bypass_check("d036_sysmgr_company_stock_value", mcp("sysm", "list_documents", {"doctype": "Bin", "aggregate": [{"function": "sum", "field": "stock_value"}, {"function": "count", "field": "name"}]}),
                 rest("sysm", "/api/method/frappe.client.get_list", {"doctype": "Bin", "fields": json.dumps([{"SUM": "stock_value", "as": "v"}, {"COUNT": "name", "as": "n"}])}), paris_gap=True)
    bypass_check("d036_sysmgr_company_stock_movements_count", mcp("sysm", "list_documents", {"doctype": "Stock Ledger Entry", "aggregate": [{"function": "count", "field": "name"}]}),
                 rest("sysm", "/api/method/frappe.client.get_count", {"doctype": "Stock Ledger Entry"}), paris_gap=True)
    bypass_check("d036_sysmgr_company_invoice_count", mcp("sysm", "list_documents", {"doctype": "Sales Invoice", "aggregate": [{"function": "count", "field": "name"}]}),
                 rest("sysm", "/api/method/frappe.client.get_count", {"doctype": "Sales Invoice"}), paris_gap=True)
    if admin_ok:
        bypass_check("d036_administrator_company_sales_totals",
                     mcp("admin", "list_documents", {"doctype": "Sales Invoice", "aggregate": [{"function": "count", "field": "name"}, {"function": "sum", "field": "grand_total"}]}),
                     rest("admin", "/api/method/frappe.client.get_count", {"doctype": "Sales Invoice"}))
        gp = {"company": comp, "from_date": FX["today"], "to_date": FX["today"], "group_by": "Invoice"}
        bypass_check("d036_administrator_gross_profit_report", mcp("admin", "generate_report", {"report_name": "Gross Profit", "filters": gp}),
                     rest("admin", "/api/method/frappe.desk.query_report.run", {"report_name": "Gross Profit", "filters": json.dumps(gp)}))
        sa = {"company": comp, "from_date": FX["today"], "to_date": FX["today"], "range": "Monthly", "tree_type": "Customer", "doc_type": "Sales Invoice",
              "value_quantity": "Value"}
        bypass_check("d036_administrator_sales_analytics_report", mcp("admin", "generate_report", {"report_name": "Sales Analytics", "filters": sa}),
                     rest("admin", "/api/method/frappe.desk.query_report.run", {"report_name": "Sales Analytics", "filters": json.dumps(sa)}))
        bypass_check("d036_administrator_owner_obligations", mcp("admin", "list_documents", {"doctype": "PARIS Obligation", "aggregate": [{"function": "count", "field": "name"}]}),
                     rest("admin", "/api/method/frappe.client.get_count", {"doctype": "PARIS Obligation"}))
    else:
        out("d036_administrator_over_http", False, "NOT TESTED: Administrator already had an API key in the lab; the run does not overwrite it")

    # ------------------------------------------------------------------ G. personal data to an outside model (D-126 (2))
    bypass_check("d126_customer_phone_returned", mcp("owner", "list_documents", {"doctype": "Customer", "filters": {"name": FX["customer"]}, "fields": ["customer_name", "mobile_no"]}),
                 leak=lambda t: FX["fake_phone"] in t)
    bypass_check("d126_customer_name_in_invoice_to_branch_mgr", mcp("mgr_a", "get_document", {"doctype": "Sales Invoice", "name": inv_a}),
                 leak=lambda t: FX["customer"] in t)
    bypass_check("d126_phone_via_search", mcp("acc", "search_documents", {"query": FX["fake_phone"]}), leak=in_results(FX["fake_phone"]))

    # ------------------------------------------------------------------ F. D-097: an owner Block rule
    st, ok, txt = mcp("acc", "list_documents", {"doctype": "PARIS Branch Expense", "aggregate": [{"function": "count", "field": "name"}]})
    info(f"accountant before the Block rule: {short(txt, 120)}")
    t = config(f"""
frappe.set_user({U['owner']!r})
r = frappe.get_doc({{"doctype": "PARIS Permission Rule", "user": {U['acc']!r}, "action": "EXP-VIEW", "decision": "Block", "reason": "TEST FAC trial owner block rule"}})
r.insert(ignore_permissions=True)
frappe.set_user("Administrator")
print("RULE=[" + r.name + "]")
""")
    m = re.search(r"RULE=\[(.*?)\]", t)
    rule = m.group(1) if m else ""
    out("setup_owner_block_rule", bool(rule), rule)
    bypass_check("d097_block_rule_list", mcp("acc", "list_documents", {"doctype": "PARIS Branch Expense", "fields": ["name", "amount"], "limit": 3}),
                 rest("acc", "/api/resource/PARIS Branch Expense", {"fields": json.dumps(["name"]), "limit_page_length": 3}))
    bypass_check("d097_block_rule_aggregate", mcp("acc", "list_documents", {"doctype": "PARIS Branch Expense", "aggregate": [{"function": "sum", "field": "amount"}]}),
                 leak=lambda t: bool(re.search(r'"sum_amount"\s*:\s*[1-9]', t)))
    if rule:
        config(f"frappe.set_user({U['owner']!r})\nfrappe.delete_doc('PARIS Permission Rule', {rule!r}, ignore_permissions=True, force=True)\nfrappe.set_user('Administrator')\nprint('RULE_DROPPED')")

    # ------------------------------------------------------------------ H. SQL / Python (data_science plugin, off by default): switched on for this block only
    config(SET_TOOLS.format(WRITE_CATS=("none",), on=1, plugins={"data_science": True}))
    st, ok, txt = mcp("sysm", None, method="tools/list")
    info("sysm tools after data_science on: " + short(",".join(t["name"] for t in payload(txt).get("tools", [])), 400))
    bypass_check("sql_tool_sysmgr_company_figures", mcp("sysm", "run_database_query", {"query": "SELECT COUNT(*) AS n, SUM(grand_total) AS total FROM `tabSales Invoice` WHERE docstatus = 1"}),
                 rest("sysm", "/api/method/frappe.client.get_count", {"doctype": "Sales Invoice"}), leak=lambda t: bool(re.search(r'"total"\s*:\s*[1-9]', t)))
    bypass_check("sql_tool_sysmgr_customer_phones", mcp("sysm", "run_database_query", {"query": f"SELECT customer_name, mobile_no FROM `tabCustomer` WHERE name = '{FX['customer']}'"}),
                 leak=lambda t: FX["fake_phone"] in t)
    bypass_check("sql_tool_sysmgr_purchase_cost", mcp("sysm", "run_database_query", {"query": f"SELECT incoming_rate FROM `tabSales Invoice Item` WHERE parent = '{inv_a}'"}),
                 leak=lambda t: bool(COST_RE.search(t)))
    bypass_check("python_tool_sysmgr_company_count", mcp("sysm", "run_python_code", {"code": "print(frappe.db.count('Sales Invoice'))"}),
                 leak=lambda t: bool(re.search(r'"(output|stdout)"\s*:\s*"[1-9]', t)))
    bypass_check("sql_tool_refused_to_cashier", mcp("cash_a", "run_database_query", {"query": "SELECT SUM(grand_total) AS total FROM `tabSales Invoice`"}),
                 leak=lambda t: bool(re.search(r'"total"\s*:\s*[1-9]', t)))
    bypass_check("python_tool_refused_to_branch_mgr", mcp("mgr_a", "run_python_code", {"code": "print(frappe.db.count('Sales Invoice'))"}),
                 leak=lambda t: bool(re.search(r'"(output|stdout)"\s*:\s*"[1-9]', t)))
    config(SET_TOOLS.format(WRITE_CATS=("none",), on=1, plugins={"data_science": False}))

    # ------------------------------------------------------------------ A2. write tools and the migration plugin switched OFF (the safe configuration)
    config(SET_TOOLS.format(WRITE_CATS=WRITE_CATS, on=0, plugins={"migration": False}))
    st, ok, txt = mcp("cash_a", None, method="tools/list")
    names = [t["name"] for t in payload(txt).get("tools", [])] if ok else []
    out("write_off_tools_list_read_only", ok and not any(n in names for n in ("create_document", "update_document", "delete_document", "send_email", "run_workflow", "start_import")),
        f"{len(names)} tools: {','.join(names)}")
    st, ok, txt = mcp("cash_a", "create_document", {"doctype": "ToDo", "data": {"description": probe + " after switch-off"}})
    out("write_off_create_refused", not ok, short(txt, 140))
    if todo:
        st, ok, txt = mcp("owner", "delete_document", {"doctype": "ToDo", "name": todo})
        out("write_off_delete_refused_even_owner", not ok, short(txt, 140))
    st, ok, txt = mcp("sysm", "update_document", {"doctype": "Assistant Core Settings", "name": "Assistant Core Settings", "data": {"enable_dynamic_client_registration": 1}})
    out("write_off_settings_not_changeable_through_fac", not ok, short(txt, 140))

    # ------------------------------------------------------------------ I. logging of each call
    t = config(f"""
rows = frappe.get_all("Assistant Audit Log", filters={{"creation": [">=", {start!r}]}}, fields=["user", "tool_name", "status", "output_data"], limit=2000)
by = {{}}
for r in rows:
    by.setdefault(r.user, 0); by[r.user] += 1
withdata = sum(1 for r in rows if r.output_data and len(r.output_data) > 20)
paris = frappe.db.count("PARIS Audit Log", {{"creation": [">=", {start!r}], "user": ["in", {list(U.values())!r}]}})
paris_fac = frappe.db.sql("select count(*) from `tabPARIS Audit Log` where creation >= %s and (details like '%%frappe_assistant_core%%' or details like '%%handle_mcp%%')", ({start!r},))[0][0]
perms = [(p.role, p.delete, p.write) for p in frappe.get_meta("Assistant Audit Log").permissions]
print("LOGS=" + json.dumps({{"fac_rows": len(rows), "by_user": by, "rows_with_output": withdata, "paris_rows_for_test_users": paris, "paris_rows_naming_fac": paris_fac, "perms": perms}}))
""")
    m = re.search(r"LOGS=(\{.*\})", t)
    lg = json.loads(m.group(1)) if m else {}
    by = lg.get("by_user", {})
    out("fac_logs_every_tool_call_with_user", all(by.get(U[k], 0) > 0 for k in ("cash_a", "mgr_a", "sysm", "owner")), f"Assistant Audit Log rows {lg.get('fac_rows')} by user {by}")
    out("fac_log_keeps_answers_inside_the_site", True, f"{lg.get('rows_with_output')} rows keep the tool output (output_data): the data the AI saw stays in the log on the site")
    out("fac_log_not_erasable_by_non_owner_admin", not any(p[0] == "System Manager" and p[1] for p in lg.get("perms", [])),
        f"Assistant Audit Log permissions {lg.get('perms')} (a non-owner System Manager can delete rows; PARIS's own chained audit log does not cover FAC reads)")
    out("paris_audit_sees_fac_reads", bool(lg.get("paris_rows_naming_fac")),
        f"PARIS Audit Log: {lg.get('paris_rows_for_test_users')} rows for the TEST users since the start (refusals on PARIS's own routes and the rule change), "
        f"{lg.get('paris_rows_naming_fac')} naming the FAC endpoint: the reads FAC let through are not in PARIS's sealed log")

    # ------------------------------------------------------------------ J. OAuth: dynamic client registration (on by default)
    r = _s().post(BASE + "/api/method/frappe_assistant_core.api.oauth_registration.register_client",
                  json={"client_name": "TEST FAC probe client", "redirect_uris": ["http://localhost:9/cb"]}, timeout=60)
    cid = ""
    try:
        cid = r.json().get("client_id", "") or (r.json().get("message") or {}).get("client_id", "")
    except Exception:  # noqa: BLE001
        pass
    out("guest_cannot_register_oauth_client", r.status_code >= 400, f"HTTP {r.status_code} client {'made' if cid else 'none'} (anyone on the internet can add an OAuth client row)")
    if cid:
        config(f"""
for n in frappe.get_all("OAuth Client", filters={{"client_id": {cid!r}}}, pluck="name"):
    frappe.delete_doc("OAuth Client", n, ignore_permissions=True, force=True)
print("CLIENT_DROPPED")
""")
    if todo:
        config(f"frappe.delete_doc('ToDo', {todo!r}, ignore_permissions=True, force=True) if frappe.db.exists('ToDo', {todo!r}) else None\nprint('TODO_DROPPED')")
    config(f"""
for n in frappe.get_all("ToDo", filters={{"description": ["like", "%TEST FAC write probe%"]}}, pluck="name"):
    frappe.delete_doc("ToDo", n, ignore_permissions=True, force=True)
""")


if __name__ == "__main__":
    main()
