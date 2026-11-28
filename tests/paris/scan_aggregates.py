"""Repeatable scan of the Frappe / ERPNext sources for server-side money aggregates a blind cashier could reach
(owner decision D-032 (1): mandatory after every update). Pure stdlib (ast); run INSIDE the backend container on the
installed apps:  python3 - <apps dir> < tests/paris/scan_aggregates.py   -> JSON on stdout.

Three scans:
- whitelisted: @frappe.whitelist methods taking a doctype / chart / card / doc and an aggregate, field or group-by
  input, or whose body builds SUM / COUNT / group_by;
- balance: @frappe.whitelist methods (not document methods) that call balance / outstanding / stock-value helpers or
  are about balances / totals / charts / stats / counts and build aggregates;
- onload: every key passed to set_onload (values computed when a form opens)."""
import ast
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
APPS = sys.argv[2:] or ["frappe", "erpnext"]
DT = {"doctype", "document_type", "ref_doctype", "reference_doctype", "doc", "chart", "card", "chart_name", "report_name", "dt", "parent_doctype", "data"}
AGG = {"function", "aggregate_function", "aggregate_on", "aggregate_on_field", "fields", "field", "fieldname", "group_by", "chart_type",
       "value_based_on", "based_on", "aggregate_function_based_on", "group_by_based_on", "column", "sum_field", "order_by"}
BUILD = ('"SUM"', "'SUM'", '"COUNT"', "Sum(", "Count(", "sum(", "count(", "group_by", "aggregate")
NAME = re.compile(r"balance|total|outstanding|summary|dashboard|chart|stats|count|amount|value|heatmap|timeline", re.I)
CALLS = re.compile(r"get_balance_on\(|get_account_balances?\(|get_outstanding|get_party_account_balance|get_dashboard_info\(|"
                   r"get_balance\(|get_stock_value|get_actual_qty|get_stock_balance\(")


def whitelisted(n):
    return any((isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "whitelist") or (isinstance(d, ast.Attribute) and d.attr == "whitelist")
               for d in n.decorator_list)


def version(app):
    m = re.search(r'__version__\s*=\s*["\']([^"\']+)', (ROOT / app / app / "__init__.py").read_text(encoding="utf-8"))
    return m.group(1) if m else "?"


out = {"versions": {}, "whitelisted": [], "balance": [], "onload": []}
for app in APPS:
    base = ROOT / app
    out["versions"][app] = version(app)
    for p in sorted((base / app).rglob("*.py")):
        rel = str(p.relative_to(base))
        if "/test" in rel or "/patches/" in rel or rel.split("/")[-1].startswith("test_"):
            continue
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except (SyntaxError, UnicodeDecodeError):
            continue
        mod = rel[:-3].replace("/", ".")
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "set_onload" and n.args and isinstance(n.args[0], ast.Constant):
                out["onload"].append(f"{mod}:{n.args[0].value}")
            if not (isinstance(n, ast.FunctionDef) and whitelisted(n)):
                continue
            args = {a.arg for a in n.args.args + n.args.kwonlyargs}
            body = ast.get_source_segment(src, n) or ""
            builds = any(k in body for k in BUILD)
            if args & DT and (args & AGG or builds):
                out["whitelisted"].append(f"{mod}.{n.name}")
            if "self" not in args and (CALLS.search(body) or (NAME.search(n.name) and re.search(r"sum\(|Sum\(|SUM|Count\(|count\(", body))):
                out["balance"].append(f"{mod}.{n.name}")
for k in ("whitelisted", "balance", "onload"):
    out[k] = sorted(set(out[k]))
print(json.dumps(out, indent=1))
