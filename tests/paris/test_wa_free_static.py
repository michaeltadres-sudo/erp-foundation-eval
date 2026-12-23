"""WA-FREE (D-140): static checks of paris_erp/wa_free.py (no Frappe)."""
import ast
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
SRC = (ROOT / "wa_free.py").read_text(encoding="utf-8")
TREE = ast.parse(SRC)


def _fn(name):
    return next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == name)


def test_no_network_library_and_no_real_gateway_yet():
    """Nothing can leave the server: only the test gateway exists until the owner confirms the real one."""
    for bad in ("requests", "urllib", "http.client", "socket", "httpx", "aiohttp"):
        assert f"import {bad}" not in SRC and f"from {bad}" not in SRC
    g = ast.get_source_segment(SRC, _fn("_gateway"))
    assert 'if provider == "mock"' in g and "raise ValueError" in g
    opts = next(f for f in json.loads((ROOT / "paris_erp/doctype/paris_settings/paris_settings.json").read_text())["fields"]
                if f["fieldname"] == "wa_free_provider")["options"]
    assert opts.split("\n") == ["", "mock"]


def test_sender_takes_only_internal_pending_rows():
    body = ast.get_source_segment(SRC, _fn("run"))
    assert 'filters={"status": "Pending", "wa_route": "internal"}' in body
    assert body.index("L.decide(") < body.index("gw.send(")
    assert body.index('"attempts": tries') < body.index("gw.send(")            # the try is counted (and committed) before the call


def test_every_endpoint_is_gated_and_none_is_public():
    for n in TREE.body:
        if isinstance(n, ast.FunctionDef) and any(isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "whitelist" for d in n.decorator_list):
            seg = ast.get_source_segment(SRC, n)
            assert "allow_guest" not in seg and "_require_reader(" in seg, n.name


def test_recipients_doctype_has_no_role_and_is_locked():
    d = json.loads((ROOT / "paris_erp/doctype/paris_wa_recipient/paris_wa_recipient.json").read_text())
    # D-072 (CI 51306942190): Frappe gives a doctype with no permission rows a System Manager row of its own, so "no role" was not closed;
    # the one row is for the Administrator role only (the technical account), read only
    assert d["permissions"] == [{"role": "Administrator", "read": 1, "write": 0, "create": 0, "delete": 0}]
    py = (ROOT / "paris_erp/doctype/paris_wa_recipient/paris_wa_recipient.py").read_text()
    assert "paris_wa_free_write" in py and "def on_trash" in py and "def before_rename" in py


def test_settings_are_owner_level():
    fields = {f["fieldname"]: f for f in json.loads((ROOT / "paris_erp/doctype/paris_settings/paris_settings.json").read_text())["fields"]}
    for k in ("wa_free_on", "wa_free_provider", "wa_free_daily_cap", "wa_free_link_only", "wa_free_instance", "wa_free_token"):
        assert fields[k]["permlevel"] == 1
    assert fields["wa_free_token"]["fieldtype"] == "Password" and fields["wa_free_on"]["default"] == "0"


def test_hooks_wire_the_guard_the_settings_and_the_minute_job():
    h = (ROOT / "hooks.py").read_text(encoding="utf-8")
    assert '"paris_erp.wa_free.guard_message"' in h and '"paris_erp.wa_free.validate_settings"' in h
    assert 'setdefault("* * * * *", []).append("paris_erp.wa_free.run")' in h
    assert 'has_permission["PARIS WA Recipient"]' in h and 'permission_query_conditions["PARIS WA Recipient"]' in h
