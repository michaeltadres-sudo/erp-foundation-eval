"""Static checks of apps/paris_erp for the adversarial audit (no ERPNext needed). Prints CHECK paris_audit_static lines.
- allow_guest whitelisted methods (expected none)
- frappe.db.sql whose query is built from non-constant text (f-string, .format, %, a variable): SQL injection risk
- every whitelisted method must reach a permission gate (_profile, _require_manager, frappe.has_permission, only_for)
- review 12 R12-1: no exact (==, !=) comparison of a user id with the designated owner account (MariaDB matches ids case-insensitively: owner.same_user)
- ignore_permissions sites are listed for review (not a failure by themselves)"""
import ast
import pathlib
import sys

ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "apps/paris_erp")
# _guarded_original (paris_erp/overrides.py, review 3 F1): a wrapper that adds blind.check_method and then runs the
# original Frappe / ERPNext method, which keeps every permission check of its own (is_whitelisted, HTTP method, doc perms).
GATES = {"_profile", "_require_manager", "has_permission", "only_for", "_sync_one", "_guarded_original"}
# paris-lab merge (D-072 reason, 16 Dec 2026): the backup / alert / point-in-time / standby screens (B1-B4, H-series) gate with D-097's capability
# check _need(...) and then _require_reader(); both are real refusals (frappe.PermissionError), read at the merge, so they count as gates.
GATES |= {"_need", "_require_reader"}
# Reviewed one by one at the merge: methods whose gate sits one call down. A NEW whitelisted method is still flagged unless it is added here
# with the reason.
REVIEWED_GATES = {
    "paris_erp/paris_erp/labels.py:label_rows": "collect() -> _load(): STK-LABELS decision / role default, branch scope, submitted only",
    "paris_erp/paris_erp/labels.py:print_labels": "collect() -> _load(): same gate",
    "paris_erp/paris_erp/labels.py:labels_fragment": "collect() -> _load(): same gate",
    "paris_erp/paris_erp/discounts.py:backoffice_caps": "answers only the signed-in user's own caps and decision (no other person's data); Guest cannot call it",
    # TEAM-1 T6 step 3 (23 Dec 2026): the staff view; reviewed with the piece
    "paris_erp/paris_erp/team.py:my_cards": "_require_viewer(): owner, else D-036 closed, chain-wide refused, blind count, TEAM-VIEW per branch (refused and "
                                            "logged when none); each card then needs its source's D-097 action for its branch (_staff_cards)",
}


def const_text(node):
    """True when the node is built only from string constants (+ constant conditional parts)."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return const_text(node.left) and const_text(node.right)
    if isinstance(node, ast.IfExp):
        return const_text(node.body) and const_text(node.orelse)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" and const_text(node.func.value)
            and all(isinstance(a, ast.Name) and a.id.isupper() for a in node.args) and not node.keywords):
        return True     # "...{0}...".format(MODULE_CONSTANT): a fixed identifier, not caller data (listed as INFO below)
    return False


def is_whitelisted(fn):
    for d in fn.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Attribute) and target.attr == "whitelist":
            guest = isinstance(d, ast.Call) and any(k.arg == "allow_guest" and getattr(k.value, "value", False) for k in d.keywords)
            return True, guest
    return False, False


def called_names(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            out.add(f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
    return out


bad_sql, guest, ungated, ip_sites, wl, exact_owner = [], [], [], [], [], []
for path in sorted(ROOT.rglob("*.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    rel = str(path.relative_to(ROOT.parent))
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("sql", "multisql") and n.args:
            if not const_text(n.args[0]):
                bad_sql.append(f"{rel}:{n.lineno}")
            elif isinstance(n.args[0], ast.Call):
                print(f"INFO paris_audit_static sql formatted with a module constant only: {rel}:{n.lineno}")
        if isinstance(n, ast.Attribute) and n.attr == "ignore_permissions":
            ip_sites.append(f"{rel}:{n.lineno}")
        if isinstance(n, ast.keyword) and n.arg == "ignore_permissions":
            ip_sites.append(f"{rel}:{n.value.lineno}")
        if isinstance(n, ast.FunctionDef):
            w, g = is_whitelisted(n)
            if w:
                wl.append(f"{rel}:{n.name}")
                if g:
                    guest.append(f"{rel}:{n.name}")
                if not (called_names(n) & GATES) and f"{rel}:{n.name}" not in REVIEWED_GATES:
                    ungated.append(f"{rel}:{n.name}")



def _tail(call):
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def _owner_source(node):
    """True when `node` itself reads the designated owner account: owner_account(), get_single_value / get_value / .get(...) of the field "owner_account",
    the attribute .owner_account or a ["owner_account"] subscript."""
    if isinstance(node, ast.Call):
        if _tail(node) == "owner_account":
            return True
        if _tail(node) in ("get_single_value", "get_value", "get", "get_cached_value") and any(isinstance(a, ast.Constant) and a.value == "owner_account" for a in node.args):
            return True
    if isinstance(node, ast.Attribute) and node.attr == "owner_account":
        return True
    return isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value == "owner_account"


STR_METHODS = ("strip", "lstrip", "rstrip", "lower", "upper", "casefold", "title", "strip")


def _tainted(node, names):
    """The VALUE of node is (or is built from, structurally) the designated owner account: a source, a tainted name, a tuple / list / set / boolean /
    conditional / subscript / string-method of one. Arguments of other calls (filters={"parent": owner}) do not carry it."""
    if _owner_source(node):
        return True
    if isinstance(node, ast.Name):
        return node.id in names
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return any(_tainted(e, names) for e in node.elts)
    if isinstance(node, ast.BoolOp):
        return any(_tainted(v, names) for v in node.values)
    if isinstance(node, ast.IfExp):
        return _tainted(node.body, names) or _tainted(node.orelse, names)
    if isinstance(node, (ast.Subscript, ast.Starred)):
        return _tainted(node.value, names)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in STR_METHODS:
        return _tainted(node.func.value, names)
    if isinstance(node, ast.Dict):
        return any(v is not None and _tainted(v, names) for v in node.values)
    return False


def exact_owner_comparisons(tree, rel):
    """Review 12 R12-1 / review 13 R13-2: data flow from every read of the designated owner account (assignments, tuple unpacking, walrus followed over three
    rounds, per function and at module level) to any exact comparison with another value: ==, !=, is, in, not in (tuple / list / set / dict operands), a
    dict or set built with it as key / member, or a __eq__ / __ne__ / __contains__ call. Two stored designations compared with each other (old != new) are
    not a user id against the owner and are not flagged. The right comparison is owner.same_user(a, b)."""
    out = []
    scopes = [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    for scope in scopes:
        names = set()
        for _round in range(3):
            for n in ast.walk(scope):
                if isinstance(n, ast.Assign) and _tainted(n.value, names):
                    for t in n.targets:
                        names |= {x.id for x in ast.walk(t) if isinstance(x, ast.Name)}
                elif isinstance(n, (ast.AnnAssign, ast.AugAssign)) and n.value is not None and _tainted(n.value, names):
                    names |= {x.id for x in ast.walk(n.target) if isinstance(x, ast.Name)}
                elif isinstance(n, ast.NamedExpr) and _tainted(n.value, names):
                    names.add(n.target.id)
        for n in ast.walk(scope):
            if isinstance(n, ast.Compare) and any(isinstance(o, (ast.Eq, ast.NotEq, ast.Is, ast.IsNot, ast.In, ast.NotIn)) for o in n.ops):
                ops = [n.left] + n.comparators
                flags = [_tainted(o, names) for o in ops]
                if any(flags) and not all(flags) and not any(isinstance(o, ast.Constant) for o in ops):
                    out.append(f"{rel}:{n.lineno}")
            elif isinstance(n, ast.Dict) and any(k is not None and _tainted(k, names) for k in n.keys):
                out.append(f"{rel}:{n.lineno}")
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("__eq__", "__ne__", "__contains__"):
                if _tainted(n.func.value, names) or any(_tainted(a, names) for a in n.args):
                    out.append(f"{rel}:{n.lineno}")
    return sorted(set(out))


for _path in sorted(ROOT.rglob("*.py")):
    exact_owner += exact_owner_comparisons(ast.parse(_path.read_text(encoding="utf-8")), str(_path.relative_to(ROOT.parent)))
print(f"INFO paris_audit_static whitelisted methods ({len(wl)}): {wl}")
print(f"INFO paris_audit_static ignore_permissions sites ({len(ip_sites)}): {ip_sites}")


def check(name, actual, want):
    print(f"CHECK paris_audit_static {name}={'PASS' if actual == want else 'FAIL'} expected={want} actual={actual}", flush=True)
    return actual == want


ok = all([check("no_allow_guest", guest, []), check("no_sql_built_from_variable_text", bad_sql, []),
          check("every_whitelisted_method_has_a_permission_gate", ungated, []),
          check("no_exact_comparison_with_the_owner_account", exact_owner, [])])
sys.exit(0 if ok else 1)   # review 11 TI-1: a failed static check fails the job (it printed 'exit 0' before)
