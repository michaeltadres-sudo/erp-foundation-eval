"""Review 12 S01: independent RUNTIME scan of the aliases of the guarded whitelisted functions (not an AST scan).
Run inside the backend container with the bench Python, site context from argv[1] (default "frontend"):
    ../env/bin/python - frontend < tests/paris/review12_alias_scan.py      (cwd = frappe-bench/sites)
It imports every non-test module of the installed apps, then for every module attribute that IS a whitelisted function object
(frappe.whitelisted) it records the dotted name under which frappe.get_attr reaches it. For each guarded function it reports:
  aliases   other names of the SAME object (module-level imports, assignments, star imports, nested imports executed at import time)
  unguarded aliases that paris_erp.blind.canonical_method does not resolve to a guarded name (and that is_test_module does not refuse)
  wrapped   whitelisted functions whose __wrapped__ chain reaches a guarded function (functools.wraps decorators)
  copies    whitelisted functions with the same code (bytecode, constants, names) as a guarded function but another object and another code object,
            compared after inspect.unwrap (review 13: a decorator's shared closure code is not a copy)
  delegates whitelisted functions (not guarded) whose own body calls a guarded function by a name resolved in their module (informational)
Prints one JSON object on the last line, prefixed with R12SCAN."""
import ast
import warnings
import importlib
import inspect
import json
import pkgutil
import sys
import textwrap

warnings.simplefilter("ignore")
import frappe  # noqa: E402

site = sys.argv[1] if len(sys.argv) > 1 else "frontend"
frappe.init(site=site, sites_path=".")
frappe.connect()
from paris_erp import blind  # noqa: E402

SKIP_PARTS = ("commands", "patches", "__main__")
errors, modules = 0, {}
for app in frappe.get_installed_apps():
    try:
        pkg = importlib.import_module(app)
    except Exception:  # noqa: BLE001
        errors += 1
        continue
    for info in pkgutil.walk_packages(pkg.__path__, app + ".", onerror=lambda _n: None):
        name = info.name
        parts = name.split(".")
        if blind.is_test_module(name + ".x") or any(p in SKIP_PARTS for p in parts):
            continue
        try:
            modules[name] = importlib.import_module(name)
        except BaseException:  # noqa: BLE001  (a module that does not import in this image)
            errors += 1
wl = set(frappe.whitelisted)
guarded = sorted(blind.guarded_names())
gfn = {}
for n in guarded:
    try:
        gfn.setdefault(frappe.get_attr(n), n)
    except Exception:  # noqa: BLE001
        pass
names_of = {}
for mname, mod in modules.items():
    for attr, val in list(vars(mod).items()):
        try:
            if callable(val) and val in wl:
                names_of.setdefault(val, set()).add(f"{mname}.{attr}")
        except TypeError:
            continue
total_alias = 0
aliases, unguarded = {}, []
for fn, names in names_of.items():
    home = f"{getattr(fn, '__module__', '?')}.{getattr(fn, '__name__', '?')}"
    others = sorted(n for n in names if n != home)
    total_alias += len(others)
    if fn in gfn:
        aliases[gfn[fn]] = others
        for a in others:
            if blind.is_test_module(a):
                continue
            c = blind.canonical_method(a)
            if c not in blind.guarded_names():
                unguarded.append(f"{a} -> {gfn[fn]} (canonical_method gives {c})")


def _inner(f):
    # review 13 (S01 fix): compare the function a decorator wraps, not the decorator's own closure. Every function decorated by the same
    # decorator shares the closure's code object (e.g. frappe.www.printview.get_rendered_raw_commands), which made the review 12 "copies" list
    # name unrelated functions (a false positive).
    try:
        return inspect.unwrap(f)
    except ValueError:
        return f


def code_key(f):
    c = getattr(_inner(f), "__code__", None)
    return (c.co_code, repr(c.co_consts), c.co_names) if c else None


gkeys = {code_key(f): n for f, n in gfn.items() if code_key(f)}
gcode = {getattr(_inner(f), "__code__", None): n for f, n in gfn.items()}
wrapped, copies, delegates = [], [], []
for f in wl:
    if f in gfn:
        continue
    home = f"{getattr(f, '__module__', '?')}.{getattr(f, '__qualname__', '?')}"
    if blind.is_test_module(home):
        continue
    w, seen = getattr(f, "__wrapped__", None), 0
    while w is not None and seen < 10:
        if w in gfn:
            wrapped.append(f"{home} wraps {gfn[w]}")
            break
        w, seen = getattr(w, "__wrapped__", None), seen + 1
    k = code_key(f)
    if k and k in gkeys and getattr(_inner(f), "__code__", None) not in gcode:     # the SAME code object is a shared closure, not a copy
        copies.append(f"{home} has the code of {gkeys[k]}")
    try:
        src = textwrap.dedent(inspect.getsource(f))
        tree = ast.parse(src)
        g = getattr(f, "__globals__", {})
        called = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                expr = ast.unparse(node.func)
                head = expr.split(".")[0]
                if head in g:
                    obj = g[head]
                    try:
                        for part in expr.split(".")[1:]:
                            obj = getattr(obj, part)
                    except Exception:  # noqa: BLE001  (LocalProxy objects unbound outside a request, properties that fail)
                        continue
                    try:
                        hit = obj in gfn and obj is not f
                    except TypeError:
                        continue
                    if hit:
                        called.add(gfn[obj])
        if called:
            delegates.append(f"{home} calls {sorted(called)}")
    except (OSError, TypeError, SyntaxError):
        pass
out = {"modules": len(modules), "import_errors": errors, "whitelisted_functions": len(wl), "aliases_of_whitelisted_functions": total_alias,
       "guarded_names": len(guarded), "guarded_functions_resolved": len(gfn),
       "guarded_functions_with_aliases": sum(1 for v in aliases.values() if v), "aliases_of_guarded_functions": sum(len(v) for v in aliases.values()),
       "aliases_of_guarded_non_test": sum(1 for v in aliases.values() for a in v if not blind.is_test_module(a)),
       "aliases": {k: v for k, v in aliases.items() if v}, "unguarded": sorted(unguarded), "wrapped": sorted(wrapped), "copies": sorted(copies),
       "delegates": sorted(delegates)}
print("R12SCAN " + json.dumps(out), flush=True)
