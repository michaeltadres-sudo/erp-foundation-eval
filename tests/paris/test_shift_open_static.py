"""SHIFT-1 (owner decision D-132, 20 Dec 2026, option A): static checks of the cashier's narrow shift-opening path. Written before
the code. The cashier never gets Sales Manager; paris_erp.api.pos.open_shift opens the shift after its own checks, inserting and
submitting the POS Opening Entry with ignore_permissions only inside the PARIS writing guard (shift_open._opening), logged; a
POS Opening Entry made any other way by a branch-restricted user is refused by a document hook; the PARIS Cashier keeps only
read / write / submit on POS Opening Entry, no create (write and submit: ERPNext's closing saves the submitted opening's state, and
Frappe checks submit for that change; shift_guard derives the state, guard_opening refuses his submit of any opening outside open_shift)."""
import ast
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")
POS = os.path.join(APP, "api", "pos.py")
MOD = os.path.join(APP, "shift_open.py")
HOOKS = os.path.join(APP, "hooks.py")
INSTALL = os.path.join(APP, "install.py")
PAGE = os.path.join(APP, "paris_erp", "page", "paris_pos", "paris_pos.js")


def _read(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def _func(path, name):
    tree = ast.parse(_read(path))
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return n
    raise AssertionError(f"{name} not found in {path}")


def _whitelist(fn):
    for d in fn.decorator_list:
        if isinstance(d, ast.Call) and ast.unparse(d.func) == "frappe.whitelist":
            return d
    return None


def test_SS1_open_shift_is_whitelisted_post_only_no_guest():
    fn = _func(POS, "open_shift")
    d = _whitelist(fn)
    assert d is not None, "open_shift must be @frappe.whitelist"
    kw = {k.arg: ast.unparse(k.value) for k in d.keywords}
    assert kw.get("methods") in ('["POST"]', "['POST']"), kw
    assert "allow_guest" not in kw
    assert [a.arg for a in fn.args.args][:2] == ["pos_profile", "opening_cash"]


def test_SS2_open_shift_delegates_to_the_guarded_module():
    src = ast.unparse(_func(POS, "open_shift"))
    assert "shift_open" in src and "open_for" in src


def test_SS3_ignore_permissions_only_inside_the_writing_guard():
    src = _read(MOD)
    fn = ast.unparse(_func(MOD, "open_for"))
    assert "ignore_permissions = True" in fn or "ignore_permissions=True" in fn
    # the insert and the submit are inside `with _opening():`
    tree = _func(MOD, "open_for")
    withs = [n for n in ast.walk(tree) if isinstance(n, ast.With) and any("_opening" in ast.unparse(i.context_expr) for i in n.items)]
    assert withs, "open_for must write inside `with _opening():`"
    body = "\n".join(ast.unparse(s) for w in withs for s in w.body)
    assert ".insert(" in body and ".submit(" in body
    assert "contextmanager" in src and "def _opening" in src


def test_SS4_row_locks_and_locked_recheck():
    fn = ast.unparse(_func(MOD, "open_for"))
    src = _read(MOD)
    assert "_lock(" in fn
    lock = ast.unparse(_func(MOD, "_lock"))
    assert "for update" in lock and "tabUser" in lock and "tabPOS Profile" in lock
    assert re.search(r"tabPOS Opening Entry.*for update", src, re.S), "the open-shift check after the lock must be a locking read"


def test_SS5_logged():
    fn = ast.unparse(_func(MOD, "open_for"))
    assert "shift_opened" in fn and "audit_log" in fn
    guard = ast.unparse(_func(MOD, "guard_opening"))
    assert "shift_open_refused" in guard


def _hooks_ns():
    """hooks.py executed as Frappe imports it (frappe stubbed), as test_damaged_logic does."""
    import sys
    import types

    import pytest

    fake = types.ModuleType("frappe")
    fake._ = lambda s: s
    saved = sys.modules.get("frappe")
    sys.modules["frappe"] = fake
    sys.path.insert(0, os.path.join(APP, ".."))
    try:
        ns = {"__name__": "paris_erp.hooks", "__file__": HOOKS}
        try:
            exec(compile(_read(HOOKS), HOOKS, "exec"), ns)
        except ImportError as e:
            pytest.skip(f"hooks.py imports {e}")
    finally:
        if saved is not None:
            sys.modules["frappe"] = saved
        else:
            sys.modules.pop("frappe", None)
    return ns


def test_SS6_document_hook_on_pos_opening_entry():
    de = _hooks_ns()["doc_events"]["POS Opening Entry"]
    for ev in ("before_insert", "before_submit"):
        cur = de[ev] if isinstance(de[ev], list) else [de[ev]]
        assert "paris_erp.shift_open.guard_opening" in cur, (ev, cur)
    # the existing guards stay: the derived shift state (R9-1) and, where wired, the month lock
    assert "paris_erp.shift_guard.before_update_after_submit" in (de["before_update_after_submit"] if isinstance(de["before_update_after_submit"], list)
                                                                  else [de["before_update_after_submit"]])


def test_SS7_guard_lets_chain_wide_users_through_and_refuses_branch_staff():
    g = ast.unparse(_func(MOD, "guard_opening"))
    assert "is_restricted" in g and "in_opening" in g and "PermissionError" in g


def test_SS8_cashier_has_no_create_on_opening():
    tree = ast.parse(_read(INSTALL))
    perms = None
    withdrawn = None
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            if n.targets[0].id == "CASHIER_PERMS":
                perms = ast.literal_eval(n.value)
            if n.targets[0].id == "WITHDRAWN_PERMS":
                withdrawn = n.value
    assert perms is not None and tuple(perms["POS Opening Entry"]) == ("read", "write", "submit")
    assert perms["POS Closing Entry"] == ("read", "write", "create", "submit"), "closing keeps its existing path"
    assert withdrawn is not None, "the old create / submit rows of existing sites are switched off"
    w = ast.unparse(withdrawn)
    for p in ("create", "cancel"):
        assert p in w
    assert "submit" not in w, "the closing needs submit on the opening (change after submit)"
    assert "ensure_withdrawn" in ast.unparse(_func(INSTALL, "ensure_role_perms"))


def test_SS9_page_calls_open_shift_not_erpnext():
    js = _read(PAGE)
    assert "create_opening_voucher" not in js.split("*/", 1)[1], "the page no longer opens through ERPNext's method"
    assert re.search(r'pos\("open_shift"', js)
    assert "opening_cash" in js


def test_SS10_page_has_arabic_text_for_the_new_codes():
    js = _read(PAGE)
    for c in ("SHIFT_ALREADY_OPEN", "OPENING_TOO_LARGE", "SHIFT_BUSY"):
        assert re.search(c + r'\s*:', js), c


def test_SS11_no_sales_manager_anywhere_in_the_new_path():
    for p in (MOD,):
        code = "\n".join(ln for ln in _read(p).splitlines() if not ln.lstrip().startswith("#"))
        tree = ast.parse(code)
        strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        doc = ast.get_docstring(tree) or ""
        assert not [s for s in strings if "Sales Manager" in s and s != doc], "the new path must not grant or test for Sales Manager"
