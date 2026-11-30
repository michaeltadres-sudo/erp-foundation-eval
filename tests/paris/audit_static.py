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
        if isinstance(n, ast.Compare) and any(isinstance(o, (ast.Eq, ast.NotEq)) for o in n.ops):
            for side in [n.left] + n.comparators:
                text = ast.unparse(side)
                if "owner_account()" in text or (isinstance(side, ast.Name) and side.id in ("designated", "owner_id")):
                    exact_owner.append(f"{rel}:{n.lineno}")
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
                if not (called_names(n) & GATES):
                    ungated.append(f"{rel}:{n.name}")

print(f"INFO paris_audit_static whitelisted methods ({len(wl)}): {wl}")
print(f"INFO paris_audit_static ignore_permissions sites ({len(ip_sites)}): {ip_sites}")


def check(name, actual, want):
    print(f"CHECK paris_audit_static {name}={'PASS' if actual == want else 'FAIL'} expected={want} actual={actual}", flush=True)
    return actual == want


ok = all([check("no_allow_guest", guest, []), check("no_sql_built_from_variable_text", bad_sql, []),
          check("every_whitelisted_method_has_a_permission_gate", ungated, []),
          check("no_exact_comparison_with_the_owner_account", exact_owner, [])])
sys.exit(0 if ok else 1)   # review 11 TI-1: a failed static check fails the job (it printed 'exit 0' before)
