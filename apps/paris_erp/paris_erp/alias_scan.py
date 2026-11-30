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
from paris_erp import dispatch_scan
from paris_erp import guarded_methods as G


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


# Review 12 R12-2: whitelisted functions that look like dispatchers (a method named by the caller) and are NOT routed through blind.guard_dispatch, each with
# the reason it is not a route to an unchecked method.
NOT_DISPATCHERS = {
    "erpnext.manufacturing.doctype.workstation.workstation.update_job_card": "the document method is checked against ALLOWED_JOB_CARD_METHODS (a fixed list of Job Card methods)",
    "frappe.contacts.doctype.address.address.address_query": "calls search_widget with no `query`: the standard Address search",
    "frappe.desk.reportview.get_sidebar_stats": "frappe.call(controller.get_stats): the doctype controller's own hook of a fixed name (the rules of get_sidebar_stats apply to the call itself)",
    "frappe.integrations.google_oauth.callback": "callback_method is read from the server-side, single-use OAuth state, not from the request",
}


def dispatcher_report():
    """(unrouted, found): the dispatchers found by AST in every installed app that are neither in guarded_methods (DISPATCHER_METHODS, BEFORE_REQUEST_DISPATCHERS)
    nor in NOT_DISPATCHERS; plus the guarded ones the scan did not find any more (a stale name after an upgrade)."""
    roots = {app: os.path.join(os.path.dirname(frappe.get_app_path(app)), app) for app in frappe.get_installed_apps()}
    found = dispatch_scan.dispatchers(roots, known_short=("search_widget",))
    covered = set(G.DISPATCHER_METHODS) | set(G.BEFORE_REQUEST_DISPATCHERS)
    unrouted = sorted(k for k in found if k not in covered and k not in NOT_DISPATCHERS)
    stale = sorted(k for k in covered if k.split(".")[0] in roots and k not in found)
    return unrouted, stale, found


def report():
    unrouted, stale, dispatchers_found = dispatcher_report()
    if unrouted or stale:
        return "UNGUARDED: " + json.dumps({"dispatchers_not_routed": unrouted, "guarded_dispatchers_not_found": stale})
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
    return (f"NONE ({len(found)} aliases of whitelisted functions, {mine} of guarded ones, {tests} in test modules; "
            f"{len(dispatchers_found)} dispatchers found, {len(set(G.DISPATCHER_METHODS) | set(G.BEFORE_REQUEST_DISPATCHERS))} routed through guard_dispatch, {len(NOT_DISPATCHERS)} reviewed as not a route)")
