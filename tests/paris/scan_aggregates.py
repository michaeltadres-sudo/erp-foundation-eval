"""Repeatable scan of the Frappe / ERPNext sources for server-side money aggregates a blind cashier could reach
(owner decision D-032 (1): mandatory after every update). Pure stdlib (ast); run INSIDE the backend container on the
installed apps:  python3 - <apps dir> < tests/paris/scan_aggregates.py   -> JSON on stdout.

Four scans:
- whitelisted: @frappe.whitelist methods taking a doctype / chart / card / doc and an aggregate, field or group-by
  input, or whose body builds SUM / COUNT / group_by;
- balance: @frappe.whitelist module-level methods that call balance / outstanding / stock-value helpers or are about
  balances / totals / charts / stats / counts and build aggregates;
- docmethods (review 8 R8-3): @frappe.whitelist DOCUMENT methods (taking self), which /api/method/run_doc_method (and
  /api/v2/method/run_doc_method, /api/v2/method/<doctype>/<method>) reach on any document the user can read, with the
  same tests as the other two;
- onload: every key passed to set_onload (values computed when a form opens).
Review 8 R8-3: the body tests follow helper calls ONE level: a whitelisted method that only delegates (ERPNext 16's
customer_overview.get_customer_overview calls position() / trend() / pipeline(), which hold the sums) is judged on its own
body plus the bodies of the functions of the same module it calls by name (module functions, and methods of the same
class through self.<name>(...))."""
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


out = {"versions": {}, "whitelisted": [], "balance": [], "docmethods": [], "onload": []}


def called_names(fn):
    """Names called as name(...) and self.name(...) / cls.name(...) in a function body."""
    names = set()
    for c in ast.walk(fn):
        if isinstance(c, ast.Call):
            f = c.func
            if isinstance(f, ast.Name):
                names.add(f.id)
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in ("self", "cls"):
                names.add(f.attr)
    return names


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
        funcs = {}                                  # name -> FunctionDef, module level
        classes = {}                                # class name -> {method name -> FunctionDef}
        for top in tree.body:
            if isinstance(top, ast.FunctionDef):
                funcs[top.name] = top
            elif isinstance(top, ast.ClassDef):
                classes[top.name] = {m.name: m for m in top.body if isinstance(m, ast.FunctionDef)}
        owner = {}                                  # id(FunctionDef) -> class name (None: module level / nested)
        for cname, ms in classes.items():
            for m in ms.values():
                owner[id(m)] = cname

        def extended_body(n):
            """The function's own source plus, one level down, the source of what it calls in the same module."""
            body = ast.get_source_segment(src, n) or ""
            cname = owner.get(id(n))
            for name in sorted(called_names(n)):
                helper = (classes.get(cname, {}).get(name) if cname else None) or funcs.get(name)
                if helper is not None and helper is not n:
                    body += "\n" + (ast.get_source_segment(src, helper) or "")
            return body

        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "set_onload" and n.args and isinstance(n.args[0], ast.Constant):
                out["onload"].append(f"{mod}:{n.args[0].value}")
            if not (isinstance(n, ast.FunctionDef) and whitelisted(n)):
                continue
            args = {a.arg for a in n.args.args + n.args.kwonlyargs}
            body = extended_body(n)
            builds = any(k in body for k in BUILD)
            if "self" in args:
                cname = owner.get(id(n))
                if cname and (CALLS.search(body) or (NAME.search(n.name) and re.search(r"sum\(|Sum\(|SUM|Count\(|count\(", body)) or builds):
                    out["docmethods"].append(f"{mod}.{cname}.{n.name}")
                continue
            if args & DT and (args & AGG or builds):
                out["whitelisted"].append(f"{mod}.{n.name}")
            if CALLS.search(body) or (NAME.search(n.name) and re.search(r"sum\(|Sum\(|SUM|Count\(|count\(", body)):
                out["balance"].append(f"{mod}.{n.name}")
for k in ("whitelisted", "balance", "docmethods", "onload"):
    out[k] = sorted(set(out[k]))
print(json.dumps(out, indent=1))
