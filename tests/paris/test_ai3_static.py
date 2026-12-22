"""AI-3 static checks: the switch (off, owner level), the hooks, the POST-only gated method, no direct network call. Pure Python."""
import json
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"


def test_switch_field_off_and_owner_level():
    s = json.loads((PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in s["fields"]}["ai_deadstock_enabled"]
    assert f["fieldtype"] == "Check" and str(f.get("default")) == "0" and f.get("permlevel") == 1


def test_hooks_wire_the_switch_guard():
    h = (PKG / "hooks.py").read_text(encoding="utf-8")
    assert "paris_erp.ai_deadstock.validate_settings" in h and "paris_erp.ai_deadstock.on_update_settings" in h
    assert h.rstrip().splitlines()[-1].strip().endswith('"paris_erp.ai_deadstock.on_update_settings"]')


def test_plan_is_post_only_and_gated_by_the_f19_rule():
    s = (PKG / "ai_deadstock.py").read_text(encoding="utf-8")
    m = re.search(r'@frappe.whitelist\(methods=\["POST"\]\)\ndef plan\(', s)
    assert m and "DS.has_permission(\"DSA-VIEW\"" in s[m.end():]
    assert "allow_guest" not in s


def test_network_only_through_the_pai2_caller_and_no_writes():
    s = (PKG / "ai_deadstock.py").read_text(encoding="utf-8")
    assert "import requests" not in s and "ask_ai._post" in s
    for w in (".insert(", ".submit(", "set_value(", ".save(", "delete_doc"):
        assert w not in s, w


def test_price_is_the_valid_selling_price_of_the_branch():
    """Gemini R30 feature 5 claim 1: the price read for the floor check is the branch list's selling price valid today, for no single customer,
    in the stock unit (not any one Item Price row)."""
    src = (ROOT / "ai_deadstock.py").read_text(encoding="utf-8")
    body = src[src.index("def _price"):src.index("def _markdown_ok")]
    for w in ("valid_from", "valid_upto", "customer", "uom", "selling"):
        assert w in body, w
