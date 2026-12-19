"""WA-1 (owner request 19 Dec, track b): D-036 for the WhatsApp add-on (frappe/whatsapp). Pure-Python tests (no Frappe):
  python3 -m pytest -v tests/paris/test_whatsapp_guard.py
Proven in the lab (docs/lab/wa_trial_checks.txt): with an owner designated, a System Manager who is not the owner read WA Message, WA Log and
WA Profile (customers' phones and messages) over HTTP. The guard refuses, per request, every route that names a WhatsApp doctype ("WA ...") or
runs a method of the add-on ("whatsapp."), for the users D-036 closes the company figures to (blind.owner_only_figures). It never imports the
add-on, so PARIS works with or without it. Written first; they fail until the code exists. Runtime proof: tests/paris/wa1_runtime_attacks.py."""
import ast
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))


def logic():
    from paris_erp import whatsapp_guard_logic as L
    return L


@pytest.mark.parametrize("dt", ["WA Message", "WA Log", "WA Profile", "WA Account", "WA Settings", "WA Template", "WA Flow",
                                "WA Message Interactive Button", "WA Template Variable", " WA Message ", "wa message", "WA  Log"])
def test_whatsapp_doctypes_are_closed(dt):
    assert logic().closed({dt}, None) is True


@pytest.mark.parametrize("method", ["whatsapp.whatsapp.api.whatsapp.send", "whatsapp.whatsapp.doctype.wa_message.wa_message.send_template",
                                    "WhatsApp.anything", " whatsapp.x"])
def test_whatsapp_methods_are_closed(method):
    assert logic().closed(set(), method) is True


@pytest.mark.parametrize("dt,method", [({"Item"}, None), ({"PARIS WhatsApp Message"}, None), ({"Customer"}, "frappe.client.get_list"),
                                       (set(), "paris_erp.stocktake.my_counts"), ({None, ""}, ""), (set(), None),
                                       ({"WAREHOUSE"}, None), ({"Wa"}, None), (set(), "whatsappish.module")])
def test_other_routes_stay_open(dt, method):
    assert logic().closed(dt, method) is False


def test_non_text_values_ignored():
    assert logic().closed({1, ("WA Log",), None}, 5) is False


def test_logic_has_no_frappe_and_no_addon_import():
    src = (PKG / "whatsapp_guard_logic.py").read_text()
    tree = ast.parse(src)
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m and (m.startswith("frappe") or m.startswith("whatsapp")) for m in mods)


def test_guard_module_never_imports_the_addon():
    src = (PKG / "whatsapp_guard.py").read_text()
    tree = ast.parse(src)
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m and m.startswith("whatsapp") for m in mods)


def test_guard_reuses_the_d036_test_and_the_route_readers():
    src = (PKG / "whatsapp_guard.py").read_text()
    for needle in ("owner_only_figures", "_doctypes_named", "_doctype_of", "method_of", "COMPANY_FIGURES", "frappe.PermissionError"):
        assert needle in src, needle


def test_guard_checks_parent_and_desk_and_print_routes():
    src = (PKG / "whatsapp_guard.py").read_text()
    for needle in ('"/api/"', '"/app/"', '"/printview"', '"/desk"', '"parent"', '"cmd"'):
        assert needle in src, needle


def test_hooks_wire_the_guard_per_request_and_per_token():
    src = (PKG / "hooks.py").read_text()
    assert 'before_request.append("paris_erp.whatsapp_guard.before_request")' in src
    assert 'auth_hooks.append("paris_erp.whatsapp_guard.after_auth")' in src


def test_guard_functions_exist():
    tree = ast.parse((PKG / "whatsapp_guard.py").read_text())
    names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert {"refuse_request", "before_request", "after_auth"} <= names


def test_f36_screen_guard_stays_last_after_the_wa1_lines():
    """CI 50471762417: f36 hook_before_request_last failed because the WA-1 lines were appended after F36's move-to-last block."""
    src = (PKG / "hooks.py").read_text()
    wa = src.rindex('before_request.append("paris_erp.whatsapp_guard.before_request")')
    last = src.rindex('    before_request.append("paris_erp.role_screens.before_request")')
    assert last > wa
