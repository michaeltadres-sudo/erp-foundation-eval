"""INS1 (Michael, 19 Dec 2026: "every permission is optional for any person; we add or remove it by permissions"): the dashboards add-on
Insights (frappe/insights) follows the owner's permission screen. Pure-Python tests (no Frappe):
  python3 -m pytest -v tests/paris/test_dash_guard.py
Proven in the lab before this guard (docs/lab/insights_trial_checks.txt, 13 FAIL): Insights' own totals passed by the blind count (D-034) and by
D-036, a chart widened to Everyone with "run as owner" showed the owner's figures to everyone, and every System Manager is an Insights admin.
The guard (paris_erp.dash_guard + the pure rules in paris_erp.dash_guard_logic) asks the D-097 action DASH-VIEW (owner only by default,
Grant / Ask / Block per person by the owner's rule) on every route of the add-on, keeps fixed refusals no rule opens (Guest, a blind user,
a cashier, D-036), and refuses every widening by a person who is not the owner. Written first; they fail until the code exists.
Runtime proof: tests/paris/ins1_runtime_attacks.py (CI, add-on absent) and tests/lab/ins1_lab_run.py (lab, add-on installed)."""
import ast
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))


def logic():
    from paris_erp import dash_guard_logic as L
    return L


def _imports(path):
    tree = ast.parse(path.read_text())
    return {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import)
                                                                                 for a in n.names}


# ---------------------------------------------------------------- the action
def test_action_is_dash_view_owner_only_by_default():
    L = logic()
    assert L.ACTION == "DASH-VIEW"
    assert tuple(L.DEFAULT_ROLES) == ()
    assert set(L.INSIGHTS_ROLES) == {"Insights User", "Insights Admin"}


# ---------------------------------------------------------------- routes of the add-on
@pytest.mark.parametrize("dt", ["Insights Workbook", "Insights Query v3", "Insights Chart v3", "Insights Dashboard v3", "Insights Alert",
                                "Insights Folder", "Insights Team", "Insights Settings", "Insights Data Source v3", "Insights Table v3",
                                "Insights Query Execution Log", "Insights Dashboard Chart v3", " insights chart v3 ", "INSIGHTS  Workbook"])
def test_insights_doctypes(dt):
    assert logic().is_insights_doctype(dt) is True


@pytest.mark.parametrize("dt", ["Item", "Insight", "Insightsx", "PARIS Insights Note", "Dashboard Chart", "Number Card", "Dashboard", None, 5, ""])
def test_other_doctypes(dt):
    assert logic().is_insights_doctype(dt) is False


@pytest.mark.parametrize("m", ["insights.api.get_user_info", "insights.api.view.get_chart_data", "insights.api.run_doc_method", "Insights.api.x",
                               " insights.api.view.get_dashboard", "insights.insights.doctype.insights_query_v3.insights_query_v3.execute"])
def test_insights_methods(m):
    assert logic().is_insights_method(m) is True


@pytest.mark.parametrize("m", ["frappe.client.get_list", "paris_erp.ask.answer", "insightsx.api", "erpnext.insights", None, "", 3])
def test_other_methods(m):
    assert logic().is_insights_method(m) is False


@pytest.mark.parametrize("path,app", [("/insights", None), ("/insights/", None), ("/insights/workbook/x", None), ("/INSIGHTS/home", None),
                                      ("/insights%2Fhome", None), ("/_insights", None), ("/dash", "dash"), ("/dash/w/1", "/dash/"),
                                      ("/insights", "dash"), ("//insights", None)])
def test_insights_pages(path, app):
    assert logic().is_insights_page(path, app) is True


@pytest.mark.parametrize("path", ["/app/item", "/desk", "/insightsx", "/ask", "/assets/insights/frontend/index.js", "", None, "/api/method/ping"])
def test_other_pages(path):
    assert logic().is_insights_page(path, None) is False


def test_app_path_mirrors_the_addon_setting():
    L = logic()
    assert L.app_path(None) == "insights"
    assert L.app_path("") == "insights"
    assert L.app_path("/dash/") == "dash"
    assert L.app_path("///") == "insights"


@pytest.mark.parametrize("fd,want", [
    ({"doctype": "Insights Chart v3"}, {"Insights Chart v3"}),
    ({"docs": '{"doctype": "Insights Query v3", "name": "q"}'}, {"Insights Query v3"}),
    ({"docs": {"doctype": "Insights Query v3", "name": "q"}}, {"Insights Query v3"}),
    ({"doc": '{"doctype": "Insights Workbook"}'}, {"Insights Workbook"}),
    ({"dt": "Insights Alert"}, {"Insights Alert"}),
    ({"parent": "Insights Chart v3", "doctype": "Has Role"}, {"Has Role", "Insights Chart v3"}),
    ({"parenttype": "Insights Dashboard v3"}, {"Insights Dashboard v3"}),
    ({"ref_doctype": "Insights Workbook"}, {"Insights Workbook"}),
    ({"reference_doctype": "Insights Workbook"}, {"Insights Workbook"}),
    ({"share_doctype": "Insights Workbook"}, {"Insights Workbook"}),
    ({"docs": '[{"doctype": "Insights Folder"}, {"doctype": "Item"}]'}, {"Insights Folder", "Item"}),
    ({"doctype": {"Insights Workbook": ["a"]}}, {"Insights Workbook"}),
    ({"docs": "{not json"}, {"{not json"}),
    ({}, set()),
    (None, set()),
])
def test_doctypes_in_every_parameter(fd, want):
    assert logic().doctypes_in(fd) == want


def test_route_by_page_method_or_doctype():
    L = logic()
    assert L.is_insights_route("/insights", {}, (), (), None) is True
    assert L.is_insights_route("/api/method/frappe.client.get_list", {}, ("frappe.client.get_list",), {"Insights Workbook"}, None) is True
    assert L.is_insights_route("/api/method/insights.api.view.get_chart_data", {}, ("insights.api.view.get_chart_data",), set(), None) is True
    assert L.is_insights_route("/", {"cmd": "insights.api.get_user_info"}, ("insights.api.get_user_info",), set(), None) is True
    assert L.is_insights_route("/api/method/frappe.client.get_list", {}, ("frappe.client.get_list",), {"Item"}, None) is False
    assert L.is_insights_route("/app/item", {}, (), set(), None) is False
    assert L.is_insights_route("/api/method/run_doc_method", {"docs": '{"doctype": "Insights Query v3"}'}, ("run_doc_method",), set(), None) is True


# ---------------------------------------------------------------- who: fixed refusals and the owner's rule
BASE = dict(guest=False, owner=False, owner_only_figures=False, administrator=False, blind=False, cashier=False)


def fo(**kw):
    return logic().fixed_out(**{**BASE, **kw})


def test_fixed_out_order():
    assert fo(guest=True) == "NOT_ALLOWED"
    assert fo(owner=True) is None
    assert fo(owner=True, owner_only_figures=True, blind=True, cashier=True) is None      # the owner is never fixed out
    assert fo(owner_only_figures=True) == "COMPANY_FIGURES"
    assert fo(owner_only_figures=True, administrator=True) == "COMPANY_FIGURES"
    assert fo(administrator=True) == "NOT_ALLOWED"
    assert fo(blind=True) == "BLIND_COUNT"
    assert fo(cashier=True) == "NOT_ALLOWED"
    assert fo(blind=True, cashier=True) == "BLIND_COUNT"
    assert fo() is None


@pytest.mark.parametrize("decisions,want", [(["Grant"], "Grant"), (["Block", "Grant"], "Grant"), (["Ask", "Block"], "Ask"), (["Block"], "Block"),
                                            ([], "Block"), (["Ask"], "Ask"), (["Nonsense"], "Block")])
def test_overall_decision_over_branches(decisions, want):
    assert logic().overall(decisions) == want


@pytest.mark.parametrize("decision,code", [("Grant", None), ("Ask", "ASK_OWNER"), ("Block", "NOT_ALLOWED"), ("x", "NOT_ALLOWED")])
def test_code_of_decision(decision, code):
    assert logic().code_of(decision) == code


# ---------------------------------------------------------------- no widening by anybody but the owner
@pytest.mark.parametrize("doc,want", [
    ({"visibility": "Private", "run_as_owner": 0}, []),
    ({"visibility": None}, []),
    ({"visibility": ""}, []),
    ({"visibility": "Everyone"}, ["visibility Everyone"]),
    ({"visibility": "Roles"}, ["visibility Roles"]),
    ({"visibility": "Public"}, ["visibility Public"]),
    ({"visibility": "private"}, ["visibility private"]),
    ({"visibility": "Private", "run_as_owner": 1}, ["run as owner"]),
    ({"visibility": "Private", "run_as_owner": "1"}, ["run as owner"]),
    ({"visibility": "Everyone", "run_as_owner": True}, ["visibility Everyone", "run as owner"]),
    ({"visibility": "Private", "run_as_owner": "0"}, []),
])
def test_widened(doc, want):
    assert logic().widened(doc) == want


@pytest.mark.parametrize("doc,on", [({"disabled": 0}, True), ({}, True), ({"disabled": None}, True), ({"disabled": 1}, False),
                                    ({"disabled": "1"}, False), ({"disabled": "0"}, True)])
def test_alert_enabled(doc, on):
    assert logic().alert_enabled(doc) is on


def test_new_insights_roles():
    L = logic()
    assert L.new_insights_roles({"Item Manager"}, {"Item Manager", "Insights User"}) == {"Insights User"}
    assert L.new_insights_roles({"Insights User"}, {"Insights User", "Insights Admin"}) == {"Insights Admin"}
    assert L.new_insights_roles({"Insights Admin"}, set()) == set()                # removal is always allowed
    assert L.new_insights_roles(None, ["Insights Admin", "System Manager"]) == {"Insights Admin"}
    assert L.new_insights_roles(set(), {"System Manager"}) == set()


def test_owner_only_write_doctypes():
    L = logic()
    assert {"Insights Settings", "Insights Team", "Insights Data Source v3"} <= set(L.OWNER_ONLY_WRITE)


# ---------------------------------------------------------------- the owner's private content (an Insights admin is not the owner)
@pytest.mark.parametrize("kw,closed", [
    (dict(kind="Insights Workbook", ptype="read", owners_workbook=False), False),
    (dict(kind="Insights Workbook", ptype="read", owners_workbook=True), True),
    (dict(kind="Insights Workbook", ptype="read", owners_workbook=True, shared=True), False),
    (dict(kind="Insights Workbook", ptype="write", owners_workbook=True, shared=True), False),
    (dict(kind="Insights Query v3", ptype="read", owners_workbook=True), True),
    (dict(kind="Insights Query v3", ptype="read", owners_workbook=True, used_by_open_chart=True), False),
    (dict(kind="Insights Query v3", ptype="write", owners_workbook=True, used_by_open_chart=True), True),
    (dict(kind="Insights Chart v3", ptype="read", owners_workbook=True), True),
    (dict(kind="Insights Chart v3", ptype="read", owners_workbook=True, open_visibility=True), False),
    (dict(kind="Insights Chart v3", ptype="read", owners_workbook=True, in_open_dashboard=True), False),
    (dict(kind="Insights Chart v3", ptype="write", owners_workbook=True, open_visibility=True), True),
    (dict(kind="Insights Dashboard v3", ptype="read", owners_workbook=True, open_visibility=True), False),
    (dict(kind="Insights Dashboard v3", ptype="share", owners_workbook=True, open_visibility=True), True),
    (dict(kind="Insights Folder", ptype="read", owners_workbook=True), True),
    (dict(kind="Insights Alert", ptype="read", owners_workbook=True), True),
    (dict(kind="Insights Alert", ptype="read", owners_workbook=True, shared=True), False),
])
def test_owner_private_content(kw, closed):
    assert logic().private_closed(**kw) is closed


# ---------------------------------------------------------------- the module and its wiring (static)
def test_logic_has_no_frappe_and_no_addon_import():
    mods = _imports(PKG / "dash_guard_logic.py")
    assert not any(m and (m.startswith("frappe") or m.startswith("insights")) for m in mods)


def test_guard_module_never_imports_the_addon():
    mods = _imports(PKG / "dash_guard.py")
    assert not any(m and m.split(".")[0] == "insights" for m in mods)
    assert "import insights" not in (PKG / "dash_guard.py").read_text()


def test_guard_reuses_the_permission_screen_and_the_existing_tests():
    src = (PKG / "dash_guard.py").read_text()
    for needle in ("permission_rules", ".decide(", ".require(", "owner_only_figures", "is_blind", "is_owner", "user_branches", "is_restricted",
                   "_doctypes_named", "_doctype_of", "method_of", "frappe.PermissionError", "COMPANY_FIGURES", "BLIND_COUNT", "audit_log"):
        assert needle in src, needle


def test_guard_functions_exist():
    tree = ast.parse((PKG / "dash_guard.py").read_text())
    names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert {"gate", "refuse_request", "before_request", "after_auth", "guard_visibility", "guard_alert", "guard_share", "guard_owner_only",
            "guard_user_roles", "guard_has_role", "has_permission", "query_conditions"} <= names


HOOK_LINES = ['before_request.append("paris_erp.dash_guard.before_request")', 'auth_hooks.append("paris_erp.dash_guard.after_auth")']


def test_hooks_wire_the_guard_per_request_and_per_token():
    src = (PKG / "hooks.py").read_text()
    for line in HOOK_LINES:
        assert line in src, line


@pytest.mark.parametrize("needle", ['"paris_erp.dash_guard.guard_visibility"', '"paris_erp.dash_guard.guard_alert"', '"paris_erp.dash_guard.guard_share"',
                                    '"paris_erp.dash_guard.guard_owner_only"', '"paris_erp.dash_guard.guard_user_roles"',
                                    '"paris_erp.dash_guard.guard_has_role"', '"paris_erp.dash_guard.has_permission"',
                                    '"paris_erp.dash_guard.query_conditions"'])
def test_hooks_wire_the_document_guards(needle):
    assert needle in (PKG / "hooks.py").read_text()


def test_f36_screen_guard_stays_last_after_the_ins1_lines():
    """CI 50471762417 (WA-1): F36's role_screens before_request must stay LAST; the INS1 lines are followed by the same move-to-last block."""
    src = (PKG / "hooks.py").read_text()
    ins = src.rindex(HOOK_LINES[0])
    last = src.rindex('    before_request.append("paris_erp.role_screens.before_request")')
    assert last > ins


def test_hooks_module_evaluates_with_role_screens_last_and_the_guard_present():
    """hooks.py is plain Python over literals: evaluate it with a stub frappe and check the final lists, as Frappe reads them."""
    import types

    stub = types.ModuleType("frappe")
    stub.conf = types.SimpleNamespace(get=lambda *a, **k: None)
    saved = sys.modules.get("frappe")
    sys.modules["frappe"] = stub
    try:
        ns = {"__name__": "paris_erp.hooks"}
        try:
            exec(compile((PKG / "hooks.py").read_text(), str(PKG / "hooks.py"), "exec"), ns)
        # D-072: Michael 19 Dec (INS1): tightened, only a missing Frappe piece skips; any other error in hooks.py (a KeyError) now fails
        except (ImportError, AttributeError) as exc:
            pytest.skip(f"hooks.py needs more of Frappe to evaluate here: {type(exc).__name__}")
    finally:
        if saved is None:
            sys.modules.pop("frappe", None)
        else:
            sys.modules["frappe"] = saved
    assert ns["before_request"][-1] == "paris_erp.role_screens.before_request"
    assert "paris_erp.dash_guard.before_request" in ns["before_request"]
    assert "paris_erp.dash_guard.after_auth" in ns["auth_hooks"]
    for dt in ("Insights Chart v3", "Insights Dashboard v3"):
        v = ns["doc_events"][dt]["validate"]
        assert "paris_erp.dash_guard.guard_visibility" in ([v] if isinstance(v, str) else v)
    v = ns["doc_events"]["DocShare"]["validate"]
    assert "paris_erp.dash_guard.guard_share" in ([v] if isinstance(v, str) else v)
    v = ns["doc_events"]["User"]["validate"]
    assert "paris_erp.dash_guard.guard_user_roles" in ([v] if isinstance(v, str) else v)
    for dt in ("Insights Workbook", "Insights Query v3", "Insights Chart v3", "Insights Dashboard v3", "Insights Folder", "Insights Alert"):
        hp = ns["has_permission"][dt]
        assert "paris_erp.dash_guard.has_permission" in ([hp] if isinstance(hp, str) else hp)
        qc = ns["permission_query_conditions"][dt]
        assert "paris_erp.dash_guard.query_conditions" in ([qc] if isinstance(qc, str) else qc)


def test_no_frappe_or_erpnext_or_insights_file_in_this_change():
    """No core change: the guard lives in paris_erp only (the repository carries no copy of frappe, erpnext or insights)."""
    assert not (ROOT / "apps" / "insights").exists()


# ---------------------------------------------------------------- the owner's private content on the add-on's own API (lab: an Insights admin
# granted DASH-VIEW read the owner's Private chart through insights.api.view.get_chart_data, which checks the add-on's own rules only)
@pytest.mark.parametrize("path,fd,want", [
    ("/api/method/insights.api.view.get_chart_data", {"chart": "c1"}, [("Insights Chart v3", "c1")]),
    ("/api/method/insights.api.view.get_chart_data", {"chart": "c1", "dashboard": "d1"}, [("Insights Chart v3", "c1"), ("Insights Dashboard v3", "d1")]),
    ("/api/method/insights.api.authoring.get_chart_data", {"query": "q1", "chart_name": "c1"}, [("Insights Chart v3", "c1"), ("Insights Query v3", "q1")]),
    ("/api/method/insights.api.workbooks.get_share_permissions", {"workbook_name": "w1"}, [("Insights Workbook", "w1")]),
    ("/api/method/insights.api.x", {"workbook": "w1", "dashboard_name": "d2", "query_name": "q2"},
     [("Insights Dashboard v3", "d2"), ("Insights Query v3", "q2"), ("Insights Workbook", "w1")]),
    ("/api/method/insights.api.run_doc_method", {"docs": '{"doctype": "Insights Query v3", "name": "q3"}'}, [("Insights Query v3", "q3")]),
    ("/api/method/frappe.desk.form.load.getdoc", {"doctype": "Insights Workbook", "name": "w2"}, [("Insights Workbook", "w2")]),
    ("/api/method/frappe.client.get", {"doctype": "Insights Chart v3", "name": "c2"}, [("Insights Chart v3", "c2")]),
    ("/api/method/x", {"dt": "Insights Alert", "dn": "a1"}, [("Insights Alert", "a1")]),
    ("/api/resource/Insights Workbook/w3", {}, [("Insights Workbook", "w3")]),
    ("/api/resource/Insights%20Chart%20v3/c3", {}, [("Insights Chart v3", "c3")]),
    ("/api/v2/document/Insights Query v3/q4", {}, [("Insights Query v3", "q4")]),
    ("/api/v2/document/Insights Query v3/q4/method/execute", {}, [("Insights Query v3", "q4")]),
    ("/api/resource/Insights Workbook", {}, []),
    ("/api/method/frappe.client.get", {"doctype": "Item", "name": "i"}, []),
    ("/api/method/insights.api.view.get_chart_data", {"chart": ["c1"]}, []),
    ("/api/method/insights.api.view.get_chart_data", {"chart": ""}, []),
    ("/insights", {}, []),
])
def test_content_refs(path, fd, want):
    assert sorted(logic().content_refs(path, fd)) == sorted(want)


def test_guard_checks_the_owners_private_content_per_request():
    src = (PKG / "dash_guard.py").read_text()
    assert "content_refs" in src and "_refuse_private" in src


def test_alert_and_visibility_guards_run_before_the_addons_own_validate():
    """Lab: the add-on's own validate refused the alert first (no recipient), so PARIS's rule was never reached: it runs at before_validate too."""
    import types

    stub = types.ModuleType("frappe")
    saved = sys.modules.get("frappe")
    sys.modules["frappe"] = stub
    try:
        ns = {"__name__": "paris_erp.hooks"}
        exec(compile((PKG / "hooks.py").read_text(), str(PKG / "hooks.py"), "exec"), ns)
    finally:
        if saved is None:
            sys.modules.pop("frappe", None)
        else:
            sys.modules["frappe"] = saved
    de = ns["doc_events"]
    for dt, fn in (("Insights Alert", "paris_erp.dash_guard.guard_alert"), ("Insights Chart v3", "paris_erp.dash_guard.guard_visibility"),
                   ("Insights Dashboard v3", "paris_erp.dash_guard.guard_visibility")):
        for ev in ("before_validate", "validate"):
            v = de[dt][ev]
            assert fn in ([v] if isinstance(v, str) else v), (dt, ev)
