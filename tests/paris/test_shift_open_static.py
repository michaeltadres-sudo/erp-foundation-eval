"""SHIFT-1 (owner decision D-132, 20 Dec 2026, option A): static checks of the cashier's narrow shift-opening checks. Written before
the code. The cashier never gets Sales Manager; paris_erp.api.pos.open_shift opens the shift after its own checks, inserting and
submitting the POS Opening Entry with ignore_permissions only inside the PARIS writing guard (shift_open._opening), logged. Fix of the
paris-audit regressions (run 50573030157): a POS Opening Entry a branch-restricted user makes any other way (his REST insert as before
SHIFT-1, frappe.client, create_opening_voucher, ignore_permissions code) passes the SAME checks (shift_open.check_opening, shared code)
in document hooks, and is logged with before / after; the owner's path is unchanged; the PARIS Cashier keeps the rights it held before
SHIFT-1 (read / write / create / submit; never cancel / delete / amend)."""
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
    fn = ast.unparse(_func(MOD, "check_opening"))       # shared by open_for and the document route
    src = _read(MOD)
    assert "_lock(" in fn
    lock = ast.unparse(_func(MOD, "_lock"))
    assert "for update" in lock and "tabUser" in lock and "tabPOS Profile" in lock
    assert re.search(r"tabPOS Opening Entry.*for update", src, re.S), "the open-shift check after the lock must be a locking read"


def test_SS5_logged():
    fn = ast.unparse(_func(MOD, "open_for"))
    assert "_log_opened(" in fn
    lo = ast.unparse(_func(MOD, "_log_opened"))
    assert "shift_opened" in lo and "audit_log" in lo
    assert "shift_open_refused" in ast.unparse(_func(MOD, "_refuse"))
    assert "_log_opened(" in ast.unparse(_func(MOD, "log_opening"))


def test_SS5b_every_log_row_has_before_and_after():
    """paris-audit H02 / review 5 N03: every owner-report row carries before / after (and a refusal its transaction)."""
    lo, rf = ast.unparse(_func(MOD, "_log_opened")), ast.unparse(_func(MOD, "_refuse"))
    for src in (lo, rf):
        assert "'before'" in src and "'after'" in src, src[:200]
    assert "ref or '(new)'" in rf, "a refusal names the transaction (the opening, or (new) before it exists)"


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
    for ev, fn in (("before_insert", "guard_opening"), ("before_submit", "guard_opening"), ("on_submit", "log_opening")):
        cur = de[ev] if isinstance(de[ev], list) else [de[ev]]
        assert "paris_erp.shift_open." + fn in cur, (ev, cur)
    # the existing guards stay: the derived shift state (R9-1) and, where wired, the month lock
    assert "paris_erp.shift_guard.before_update_after_submit" in (de["before_update_after_submit"] if isinstance(de["before_update_after_submit"], list)
                                                                  else [de["before_update_after_submit"]])


def test_SS7_guard_lets_chain_wide_users_through_and_checks_branch_staff():
    g = ast.unparse(_func(MOD, "guard_opening"))
    c = ast.unparse(_func(MOD, "_checked_here"))
    assert "_checked_here()" in g and "is_restricted" in c and "in_opening" in c
    assert "check_opening(" in g and "doc_user=" in g and "doc_rows=" in g, "the document route runs the same checks"
    assert "PermissionError" in ast.unparse(_func(MOD, "_doc_fail"))


def test_SS7b_one_set_of_checks_for_both_routes():
    co = ast.unparse(_func(MOD, "check_opening"))
    for part in ("check_caller(", "_lock(", "_open_now(", "SHIFT_ALREADY_OPEN", "SHIFT_OPEN_ELSEWHERE", "SHIFT_BUSY", "document_rows(", "opening_rows("):
        assert part in co, part
    assert "check_opening(" in ast.unparse(_func(MOD, "open_for"))
    assert "doc_user != user" in co, "a shift only in his own name"


def test_SS8_cashier_rights_on_opening_as_before_shift1():
    tree = ast.parse(_read(INSTALL))
    perms = None
    withdrawn = None
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            if n.targets[0].id == "CASHIER_PERMS":
                perms = ast.literal_eval(n.value)
            if n.targets[0].id == "WITHDRAWN_PERMS":
                withdrawn = n.value
    # the rights of 33fd9f3 (before SHIFT-1): nothing wider; the checks are in the document hooks
    assert perms is not None and tuple(perms["POS Opening Entry"]) == ("read", "write", "create", "submit")
    assert perms["POS Closing Entry"] == ("read", "write", "create", "submit"), "closing keeps its existing path"
    assert withdrawn is not None
    w = ast.unparse(withdrawn)
    for p in ("cancel", "delete", "amend"):
        assert p in w
    assert "submit" not in w and "create" not in w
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
