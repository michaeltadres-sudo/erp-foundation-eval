"""AI-2 static checks: the switch (off, owner level), the hooks, the owner-only POST method, no direct network call, no writes. Pure Python."""
import json
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"


def test_switch_field_off_and_owner_level():
    s = json.loads((PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in s["fields"]}["ai_cashier_watch_enabled"]
    assert f["fieldtype"] == "Check" and str(f.get("default")) == "0" and f.get("permlevel") == 1


def test_hooks_wire_the_switch_guard():
    h = (PKG / "hooks.py").read_text(encoding="utf-8")
    assert "paris_erp.ai_cashier.validate_settings" in h and "paris_erp.ai_cashier.on_update_settings" in h


def test_watch_is_post_only_and_owner_only():
    s = (PKG / "ai_cashier.py").read_text(encoding="utf-8")
    m = re.search(r'@frappe.whitelist\(methods=\["POST"\]\)\ndef watch\(', s)
    assert m and "has_permission()" in s[m.end():m.end() + 200]
    gate = re.search(r"def has_permission\(what=None\):(.*?)\n\n\n", s, re.S).group(1)
    assert "is_owner(frappe.session.user)" in gate and "PR." not in gate          # fixed: the owner alone, never configurable


def test_network_only_through_the_pai2_caller_and_no_writes():
    s = (PKG / "ai_cashier.py").read_text(encoding="utf-8")
    assert "import requests" not in s and "ask_ai._post" in s
    for w in (".insert(", ".submit(", "set_value(", ".save(", "delete_doc"):
        assert w not in s, w



def test_watch_needs_the_owner_himself_and_reads_cost_rule_only_when_present():
    """Gemini R30 feature 4 claims 1 and 2: an API key, a token or an impersonation is refused while the access guard enforces; the anomaly
    filter on cost_rule is used only when the field exists."""
    src = (PKG / "ai_cashier.py").read_text(encoding="utf-8")
    gate = src[src.index("def has_permission"):src.index("def enabled")]
    assert "_owner_himself" in gate and 'AC.mode() == "enforce"' in gate
    col = src[src.index("def collect"):src.index("def _people_names")]
    assert 'has_field("cost_rule")' in col
