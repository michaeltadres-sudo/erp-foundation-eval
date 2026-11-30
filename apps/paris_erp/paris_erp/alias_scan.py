"""Review 11 R11-3: every whitelisted FUNCTION that is imported into another module is reachable under that module's name too
(frappe.get_attr('<module>.<name>') returns the same object and Frappe accepts it when it is whitelisted). PARIS rules follow the function
(blind.canonical_method), and a method of a test module is refused. This scan proves it for the installed versions: it finds every alias of a
whitelisted function by AST (module-level `from X import name [as alias]`, followed through chains of imports) and checks that each alias of a
GUARDED function resolves to the guarded method (or is a test module). Run by CI: bench --site <site> execute paris_erp.alias_scan.report
-> a string starting with NONE, or UNGUARDED: [...]."""
import ast
import json
import os

import frappe

from paris_erp import blind


def _is_whitelisted(fn):
    for d in fn.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Attribute) and target.attr == "whitelist" or isinstance(target, ast.Name) and target.id == "whitelist":
            return True
    return False


def _modules(app):
    root = os.path.dirname(frappe.get_app_path(app))
    for base, _dirs, files in os.walk(os.path.join(root, app)):
        for f in files:
            if f.endswith(".py"):
                path = os.path.join(base, f)
                rel = os.path.relpath(path, root)[:-3].split(os.sep)
                package = rel[:-1] if rel[-1] == "__init__" else rel[:-1]
                yield ".".join(rel[:-1] if rel[-1] == "__init__" else rel), package, path


def aliases():
    """{alias dotted name: (defining module, function)} for every alias of a whitelisted function, chains of imports followed."""
    defs, imports = set(), []
    for app in frappe.get_installed_apps():
        for module, package, path in _modules(app):
            try:
                tree = ast.parse(open(path, encoding="utf-8").read())
            except (SyntaxError, UnicodeDecodeError, OSError):
                continue
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and _is_whitelisted(node):
                    defs.add((module, node.name))
                elif isinstance(node, ast.ImportFrom) and node.names:
                    base = ".".join(package[:len(package) - node.level + 1]) if node.level else ""
                    target = ".".join(x for x in (base, node.module) if x)
                    for n in node.names:
                        if n.name != "*":
                            imports.append((module, n.asname or n.name, target, n.name))
    origin = {d: d for d in defs}
    for _hop in range(5):
        for module, alias, target, name in imports:
            if (target, name) in origin and (module, alias) not in origin:
                origin[(module, alias)] = origin[(target, name)]
    return {f"{m}.{a}": f"{o[0]}.{o[1]}" for (m, a), o in origin.items() if (m, a) != o}


def report():
    found = aliases()
    guarded = blind.guarded_names()
    canon = {n: blind.canonical_method(n) for n in guarded}
    mine, bad, tests = 0, [], 0
    for alias, target in sorted(found.items()):
        if blind.is_test_module(alias):
            tests += 1
            if target in guarded or canon.get(target) in guarded:
                mine += 1
            continue
        if target in guarded or blind.canonical_method(target) in guarded:
            mine += 1
            if blind.canonical_method(alias) not in guarded:
                bad.append(alias)
    if bad:
        return "UNGUARDED: " + json.dumps(bad)
    return f"NONE ({len(found)} aliases of whitelisted functions, {mine} of guarded ones, {tests} in test modules)"
