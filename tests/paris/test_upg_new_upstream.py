"""UPG-1664 (Frappe v16.68.0 / ERPNext v16.64.0), audit 51378066742: what the new version brings that PARIS must classify, and what the
independent review of the new upstream endpoints found (docs/reviews/UPG_v16_64.md). Static checks of the PARIS lists; the runtime checks
are the CI census and attack suites (A2_I09, A2_E03, T02, paris_scan)."""
import ast
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"


def consts(name, file):
    tree = ast.parse((APP / file).read_text(encoding="utf-8"))
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == name for t in n.targets):
            return ast.literal_eval(n.value.args[0]) if isinstance(n.value, ast.Call) else ast.literal_eval(n.value)
    raise KeyError(name)


def test_the_new_cost_methods_are_refused_to_staff():
    vm = consts("VALUATION_METHODS", "cost_guard.py")
    for m in ("erpnext.manufacturing.doctype.bom.bom.get_secondary_item_valuation_rate",
              "erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.get_valuation_steps",
              "erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.get_stock_breakdown",
              "erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.repost_from_entry",
              "erpnext.manufacturing.page.bom_browser.bom_browser.get_bom_tree"):
        assert m in vm, m


def test_the_standard_cost_item_search_is_reviewed():
    assert "erpnext.stock.doctype.item_standard_cost.item_standard_cost.get_standard_cost_items" in consts("REVIEWED", "cost_guard.py")


def test_the_new_and_the_old_cost_fields_of_selling_documents_are_level_two():
    src = (APP / "cost_guard.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fields = parents = None
    for n in tree.body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "COST_FIELDS":
            fields = ast.literal_eval(n.value)
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "COST_PARENTS":
            parents = ast.literal_eval(n.value)
    assert set(fields["Item Standard Cost"]) == {"standard_rate"}
    for child in ("Sales Order Item", "Quotation Item"):
        assert set(fields[child]) == {"valuation_rate", "gross_profit"}, child
    for p in ("Item Standard Cost", "Sales Order", "Quotation"):
        assert p in parents, p


def test_weasyprint_is_a_print_route():
    assert "frappe.utils.weasyprint.download_pdf" in consts("PRINT_METHODS", "blind.py")


def test_custom_icon_is_the_owners_alone():
    src = (APP / "access_registry.py").read_text(encoding="utf-8")
    assert '"Custom Icon": None' in src
    tree = ast.parse(src)
    cust = next(n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "_CUSTOMISATION")
    names = {c.value for c in ast.walk(cust) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    for dt in ("Custom Icon", "Flow Provider", "Flow Model"):
        assert dt in names, dt


def test_the_mcp_switches_are_the_owners():
    assert {"enable_mcp", "additional_mcp_roles"} <= set(consts("SYSTEM_SETTINGS_SECURITY_FIELDS", "access_registry.py"))
    assert {"enable_mcp", "additional_mcp_roles"} <= set(consts("ENFORCED_SYSTEM_SETTINGS", "access_registry.py"))


def test_bulk_role_changes_are_bulk_jobs():
    bm = consts("BULK_METHODS", "jobproof.py")
    assert {"frappe.core.doctype.user.user.bulk_add_roles", "frappe.core.doctype.user.user.bulk_remove_roles"} <= set(bm)


def test_the_job_canary_reads_the_function_that_sets_the_job():
    src = (APP / "jobproof.py").read_text(encoding="utf-8")
    assert '"_execute_job"' in src


def test_every_new_scan_hit_has_a_written_reason():
    base = json.loads((ROOT / "tests/paris/aggregate_scan_baseline.json").read_text(encoding="utf-8"))
    for kind, m in (("whitelisted", "erpnext.controllers.accounts_controller.update_child_qty_rate"),
                    ("balance", "erpnext.stock.page.valuation_rate_breakdown.valuation_rate_breakdown.get_valuation_steps"),
                    ("onload", "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry:is_stuck_in_queue"),
                    ("onload", "erpnext.manufacturing.doctype.bom.bom:batch_based_operations"),
                    ("onload", "erpnext.subcontracting.doctype.subcontracting_inward_order.subcontracting_inward_order:allow_delivery_of_overproduced_qty"),
                    ("onload", "erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order:unreserved_qty"),
                    ("onload", "erpnext.subcontracting.doctype.subcontracting_receipt.subcontracting_receipt:has_rejected_qty_to_return")):
        assert m in base[kind], m
        assert not base[kind][m].startswith("TODO"), m


def test_the_rename_test_waits_for_the_new_owner_sweep():
    src = (ROOT / "tests/paris/audit_pos.py").read_text(encoding="utf-8")
    assert "pending rename" in src


def test_review_fixes_print_generator_jinja_flow_and_standard_cost_writers():
    assert "frappe.utils.print_format_generator.download_pdf" in consts("PRINT_METHODS", "blind.py")
    assert "frappe.utils.print_format_generator.render_jinja_template" in consts("ACCESS_OWNER_ONLY_METHODS", "guarded_methods.py")
    src = (APP / "access_registry.py").read_text(encoding="utf-8")
    assert '"Flow Provider": None, "Flow Model": None' in src            # refused, not only logged (CODE_BEARING)
    tree = ast.parse((APP / "cost_guard.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "cost_rules")
    body = ast.get_source_segment((APP / "cost_guard.py").read_text(encoding="utf-8"), fn)
    assert '("Item Standard Cost", role, COST_LEVEL)] = ("read", "write")' in body and '("Stock Manager", "Accounts Manager")' in body


def test_the_rename_helper_is_not_a_test_and_d36_04_still_is():
    src = (ROOT / "tests/paris/audit_pos.py").read_text(encoding="utf-8")
    assert "@test\ndef _rename_user(" not in src
    assert "@test\ndef D36_04_a_grant_follows_the_person_not_the_user_id():" in src
