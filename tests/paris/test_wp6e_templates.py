"""WP6 early closure (Michael's decision of 18 Dec 2026): T01 (server templates), X01 (Notification previews), T02 (volume reports). Pure Python and static source
checks (no Frappe):  python3 -m pytest -v tests/paris/test_wp6e_templates.py
The runtime proof is tests/paris/wp6e_runtime_attacks.py; review 11 T01 / T02 and review 13 X01 (paris-audit) are left exactly as written (D-062 / D-063).
Attack tests (D-072): never weaken."""
import ast
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
PKG = ROOT / "apps" / "paris_erp" / "paris_erp"
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
from paris_erp import template_guard_logic as L  # noqa: E402

SQL = 'select count(*), sum(paid_amount) from `tabSales Invoice` where docstatus = 1'
JIN = '{{ frappe.db.sql("' + SQL + '") }}'


def _tree(name):
    return ast.parse((PKG / name).read_text())


def _assign(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return node.value
    raise AssertionError(f"{name} not assigned")


def _func(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not defined")


def _calls(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute):
                out.add(f.attr)
                if isinstance(f.value, ast.Name):
                    out.add(f"{f.value.id}.{f.attr}")
            elif isinstance(f, ast.Name):
                out.add(f.id)
    return out


# ---- A. Jinja in a server template (T01)
def test_W6_A1_ATTACK_the_review11_payload_is_jinja():
    assert L.has_jinja("R11[" + JIN + "]R11")


def test_W6_A2_ATTACK_every_jinja_mark_counts():
    for t in ("{% set x = frappe.db.sql('select 1') %}", "{{x}}", "{#c#}", "a{{", "{%-raw-%}"):
        assert L.has_jinja(t), t


def test_W6_A3_plain_text_is_not_jinja():
    for t in (None, "", "Dear customer, thank you.", "price { 10 }", "{ not jinja }", 0):
        assert not L.has_jinja(t), t


def test_W6_A4_ATTACK_email_template_with_jinja_in_any_field_is_code():
    for f in ("subject", "response", "response_html"):
        assert L.template_has_jinja("Email Template", {f: JIN})


def test_W6_A5_ATTACK_address_template_and_terms_with_jinja_are_code():
    assert L.template_has_jinja("Address Template", {"template": "{{ address_line1 }}"})
    assert L.template_has_jinja("Terms and Conditions", {"terms": JIN})


def test_W6_A6_ATTACK_removing_the_jinja_of_a_stored_template_is_still_a_change_of_code():
    """A non-owner may not change or delete an owner's template that holds Jinja, even to plain text."""
    assert L.template_has_jinja("Email Template", {"response": "plain"}, {"response": JIN})


def test_W6_A7_plain_templates_stay_ordinary_documents():
    assert not L.template_has_jinja("Email Template", {"subject": "Hello", "response": "Thank you"}, {"subject": "Hi", "response": "Thanks"})
    assert not L.template_has_jinja("Terms and Conditions", {"terms": "No returns after 14 days."})
    assert not L.template_has_jinja("ToDo", {"description": JIN})          # not a server template


def test_W6_A8_ATTACK_a_non_string_value_is_read_as_text():
    assert L.template_has_jinja("Email Template", {"response": ["{{ 1 }}"]})


# ---- B. Notification previews (X01)
def body(doctype="Notification"):
    return json.dumps({"doctype": doctype, "__islocal": 1, "subject": "x", "document_type": "ToDo", "message": JIN})


def test_W6_B1_ATTACK_run_doc_method_with_a_document_body():
    for cmd in L.RUN_DOC_METHOD:
        assert L.doc_method_target("/api/method/run_doc_method", cmd, {"method": "preview_message", "docs": body()}) == ("preview_message", "Notification")


def test_W6_B2_ATTACK_body_as_dict_or_list_and_by_name():
    assert L.doc_method_target("", "run_doc_method", {"method": "preview_message", "docs": json.loads(body())})[1] == "Notification"
    assert L.doc_method_target("", "run_doc_method", {"method": "preview_message", "docs": [json.loads(body())]})[1] == "Notification"
    assert L.doc_method_target("", "run_doc_method", {"method": "preview_subject", "dt": "Notification", "dn": "N1"}) == ("preview_subject", "Notification")


def test_W6_B3_ATTACK_v2_document_route():
    assert L.doc_method_target("/api/v2/document/Notification/N1/method/preview_message", "", {}) == ("preview_message", "Notification")
    assert L.doc_method_target("/api/v2/document/Notification/N%201/method/preview_meets_condition/", "", {}) == ("preview_meets_condition", "Notification")


def test_W6_B2b_ATTACK_v2_method_route_document_body_and_the_deprecated_alias():
    """/api/v2/method/run_doc_method takes the body as `document`; frappe.handler.runserverobj is the deprecated alias of run_doc_method."""
    assert L.doc_method_target("/api/v2/method/run_doc_method", "run_doc_method", {"method": "preview_message", "document": body()}) == ("preview_message", "Notification")
    for cmd in ("runserverobj", "frappe.handler.runserverobj"):
        assert cmd in L.RUN_DOC_METHOD
        assert L.doc_method_target("", cmd, {"method": "preview_message", "docs": body()}) == ("preview_message", "Notification"), cmd


def test_W6_B3b_ATTACK_v1_resource_route_with_run_method():
    """/api/resource/<doctype>/<name>/ (POST, or GET with run_method): Frappe's v1 execute_doc_method / read_doc run doc.run_method(run_method)."""
    for p in ("/api/resource/Notification/N1", "/api/resource/Notification/N1/", "/api/v1/resource/Notification/N%201/"):
        assert L.doc_method_target(p, "", {"run_method": "preview_message"}) == ("preview_message", "Notification"), p
    assert L.doc_method_target("/api/resource/Notification/N1", "", {}) == (None, None)
    assert L.doc_method_target("/api/resource/Notification", "", {"run_method": "preview_message"}) == (None, None)


def test_W6_B4_every_preview_method_is_refused_to_a_non_owner():
    for m in ("preview_meets_condition", "preview_message", "preview_subject"):
        assert L.preview_refused(m, "Notification", False), m


def test_W6_B5_ATTACK_doctype_case_and_spaces_do_not_slip_through():
    for dt in ("notification", "NOTIFICATION", " Notification ", "Notification\t"):
        assert L.preview_refused("preview_message", dt, False), dt


def test_W6_B6_the_owner_previews():
    assert not L.preview_refused("preview_message", "Notification", True)


def test_W6_B7_other_methods_and_doctypes_are_not_touched():
    assert not L.preview_refused("get_documents_for_today", "Notification", False)
    assert not L.preview_refused("preview_message", "ToDo", False)
    assert not L.preview_refused(None, "Notification", False)
    assert L.doc_method_target("/api/method/frappe.client.get", "frappe.client.get", {"method": "preview_message"}) == (None, None)


def test_W6_B8_bad_bodies_fail_safe():
    for docs in ("not json", "[]", "{}", "5", None):
        m, dt = L.doc_method_target("", "run_doc_method", {"method": "preview_message", "docs": docs})
        assert dt is None and m == "preview_message"


# ---- C. volume reports (T02)
MONEY, VOLUME, MODULES = {"Sales Invoice"}, {"Sales Invoice", "Stock Ledger Entry"}, {"Accounts", "Selling"}


def test_W6_C1_ATTACK_stock_ledger_and_stock_balance_are_closed():
    assert L.report_closed("Stock", "Stock Ledger Entry", MODULES, MONEY, VOLUME)


def test_W6_C2_the_r10_5_rule_is_kept():
    assert L.report_closed("Accounts", "Item", MODULES, MONEY, VOLUME)
    assert L.report_closed("Stock", "Sales Invoice", MODULES, MONEY, VOLUME)


def test_W6_C3_other_stock_reports_stay_open():
    assert not L.report_closed("Stock", "Item", MODULES, MONEY, VOLUME)


# ---- D. wiring (static)
def test_W6_D1_the_three_templates_are_code_bearing_with_the_jinja_condition():
    cb = ast.literal_eval(_assign(_tree("access_registry.py"), "CODE_BEARING"))
    for dt in ("Email Template", "Address Template", "Terms and Conditions"):
        assert cb.get(dt) == "template_has_jinja", dt


def test_W6_D2_they_are_no_longer_recorded_as_open_wp6():
    wp6 = ast.literal_eval(_assign(_tree("access_registry.py"), "CODE_WP6"))
    assert "Email Template" not in wp6 and "Address Template" not in wp6


def test_W6_D3_each_template_has_an_owner_only_customisation_rule():
    src = (PKG / "access_registry.py").read_text()
    seg = src[src.index("_CUSTOMISATION = "):src.index("REGISTRY_ROWS = ")]
    for dt in ("Email Template", "Address Template", "Terms and Conditions"):
        assert f'"{dt}"' in seg, dt


def test_W6_D4_access_control_condition_reads_new_and_stored_text():
    f = _func(_tree("access_control.py"), "template_has_jinja")
    calls = _calls(f)
    assert "template_has_jinja" in calls and "stored_row" in calls


def test_W6_D5_apply_rules_runs_the_preview_rule_for_every_signed_in_user():
    tree = _tree("blind.py")
    f = _func(tree, "apply_rules")
    assert "template_guard.request_rule" in _calls(f)
    src = ast.get_source_segment((PKG / "blind.py").read_text(), f)
    assert src.index("template_guard.request_rule") < src.index('if not user or user in ("Guest", "Administrator"):')


def test_W6_D6_every_owner_only_report_check_uses_the_volume_rule():
    tree = _tree("blind.py")
    for name in ("company_wide_guard", "report_doc_guard"):
        calls = _calls(_func(tree, name))
        assert "_company_report_blocked" in calls, name
        assert "_report_blocked" not in calls, name
    assert "report_closed" in _calls(_func(tree, "_company_report_blocked"))


def test_W6_D7_blind_branch_rules_keep_their_own_report_rule():
    """The blind cashier / branch-staff rules (check_method) are not changed by T02: their report allow-list already decides."""
    assert "_report_blocked" in _calls(_func(_tree("blind.py"), "check_method"))


def test_W6_D8_the_preview_refusal_is_logged_and_says_who_may():
    f = _func(_tree("template_guard.py"), "request_rule")
    calls = _calls(f)
    assert "preview_refused" in calls and "is_owner" in calls and "_refuse" in calls
    r = _func(_tree("template_guard.py"), "_refuse")
    assert "audit_log.log" in _calls(r) and "frappe.throw" in _calls(r)
