#!/usr/bin/env python3
"""site_config_keys.py <app_dir> -> JSON on stdout: the site config keys the app reads (design section 4: required site config keys).
Finds, by AST and by regex over every .py file of the app:
  frappe.conf.get("k") / frappe.conf["k"] / frappe.conf.k / frappe.local.conf.get("k") / get_site_config().get("k") / frappe.get_conf().get("k")
  json.load(open(...site_config.json...)).get("k") inside a function that opens site_config.json, including a parameter name that the callers
  fill with a literal (e.g. _conf_flag("paris_ci_mode"), _conf_seconds("paris_stepup_window", ...)).
Each key lists file:line sites. Read-only."""
import ast
import json
import pathlib
import re
import sys

root = pathlib.Path(sys.argv[1])
keys = {}


def add(key, file, line, how):
    keys.setdefault(key, []).append({"file": str(file.relative_to(root)), "line": line, "how": how})


RX = [(re.compile(r"""(?:frappe\.(?:local\.)?conf|frappe\.get_conf\(\)|frappe\.get_site_config\(\)|get_site_config\(\))\s*\.get\(\s*["'](\w+)["']"""), "conf.get"),
      (re.compile(r"""(?:frappe\.(?:local\.)?conf|frappe\.get_site_config\(\)|get_site_config\(\))\s*\[\s*["'](\w+)["']\s*\]"""), "conf[]")]
files = sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)
func_params = {}   # function name -> (param index, file) for functions that read site_config.json and pass a parameter to .get()
for f in files:
    src = f.read_text(encoding="utf-8", errors="replace")
    for i, line in enumerate(src.splitlines(), 1):
        for rx, how in RX:
            for m in rx.finditer(line):
                add(m.group(1), f, i, how)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        continue
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        opens = any(isinstance(n, ast.Constant) and n.value == "site_config.json" for n in ast.walk(fn))
        if not opens:
            continue
        params = [a.arg for a in fn.args.args]
        for n in ast.walk(fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args:
                a0 = n.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    add(a0.value, f, n.lineno, "site_config.json file read")
                elif isinstance(a0, ast.Name) and a0.id in params:
                    func_params[fn.name] = (params.index(a0.id), f, fn.lineno)
for f in files:
    try:
        tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        continue
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            nm = n.func.id if isinstance(n.func, ast.Name) else (n.func.attr if isinstance(n.func, ast.Attribute) else None)
            if nm in func_params and len(n.args) > func_params[nm][0]:
                a = n.args[func_params[nm][0]]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    add(a.value, f, n.lineno, f"argument of {nm}() which reads site_config.json")
print(json.dumps({k: keys[k] for k in sorted(keys)}, indent=1))
