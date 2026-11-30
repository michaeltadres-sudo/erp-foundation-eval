"""Review 12 R12-2: find, by AST, every whitelisted function that calls ANOTHER method named by its caller (a dispatcher). Pure Python (no frappe import):
imported by alias_scan (CI) and usable on any source tree.

A function is a dispatcher when its body hands a value derived from one of its parameters (or from frappe.form_dict) to a method-resolving call:
frappe.get_attr / get_attr, frappe.call, frappe.override_whitelisted_method, frappe.enqueue-less `run_method` on a document, or to another dispatcher
(delegation: validate_link_and_fetch -> search_widget -> its `query`). Values are followed through assignments inside the function (taint)."""
import ast
import os

RESOLVERS = {"get_attr", "frappe.get_attr", "frappe.call", "call", "frappe.override_whitelisted_method", "override_whitelisted_method",
             "frappe.get_method", "get_method", "run_method", "frappe.get_doc_method"}
FORM_DICT = ("frappe.form_dict", "form_dict", "frappe.local.form_dict")


def _is_whitelisted(fn):
    for d in fn.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Attribute) and target.attr == "whitelist" or isinstance(target, ast.Name) and target.id == "whitelist":
            return True
    return False


def _names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _from_form_dict(node):
    return any(ast.unparse(n).startswith(FORM_DICT) for n in ast.walk(node) if isinstance(n, (ast.Attribute, ast.Name, ast.Subscript, ast.Call)))


def _tainted_names(fn):
    taint = {a.arg for a in fn.args.args + fn.args.kwonlyargs} - {"self", "cls"}
    if fn.args.kwarg:
        taint.add(fn.args.kwarg.arg)
    for _round in range(4):
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and (_names(node.value) & taint or _from_form_dict(node.value)):
                for t in node.targets:
                    taint |= _names(t)
    return taint


def dispatchers(roots, known_short=()):
    """{"<module>.<function>": "<call>"} for every whitelisted function that dispatches on a caller-supplied name. roots: {app: directory of the app's package}."""
    out = {}
    for _round in range(3):             # delegation: a function that calls a dispatcher with a tainted argument is one too
        short = set(known_short) | {k.rsplit(".", 1)[1] for k in out}
        for app, root in roots.items():
            for base, _dirs, files in os.walk(root):
                parts = os.path.relpath(base, os.path.dirname(root)).split(os.sep)
                if any(p in ("tests", "test", "patches", "node_modules") for p in parts):
                    continue
                for f in files:
                    if not f.endswith(".py") or f.startswith("test_"):
                        continue
                    path = os.path.join(base, f)
                    try:
                        tree = ast.parse(open(path, encoding="utf-8").read())
                    except (SyntaxError, UnicodeDecodeError, OSError):
                        continue
                    module = ".".join(parts + ([] if f == "__init__.py" else [f[:-3]]))
                    for fn in ast.walk(tree):
                        if not isinstance(fn, ast.FunctionDef) or not _is_whitelisted(fn):
                            continue
                        taint = _tainted_names(fn)
                        for call in ast.walk(fn):
                            if not isinstance(call, ast.Call):
                                continue
                            callee = ast.unparse(call.func)
                            tail = callee.rsplit(".", 1)[-1]
                            args = call.args[:1] + [k.value for k in call.keywords if k.arg in ("method", "fn", "query", "tree_method")]
                            if callee in RESOLVERS or tail in short or tail == "run_method":
                                if tail in short and callee not in RESOLVERS and tail != "run_method":
                                    args = list(call.args) + [k.value for k in call.keywords]
                                if any(_names(a) & taint or _from_form_dict(a) for a in args):
                                    out.setdefault(f"{module}.{fn.name}", ast.unparse(call)[:80])
    return out
