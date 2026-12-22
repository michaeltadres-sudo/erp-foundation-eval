"""AI-1 (D-127 (1), D-126 rules): static checks of ai_brief.py, its PARIS Settings switch, its hooks and its place in the F20 morning summary.
Written before the code."""
import ast
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")
PY = os.path.join(APP, "ai_brief.py")
MS = os.path.join(APP, "morning_summary.py")
HOOKS = os.path.join(APP, "hooks.py")
SETTINGS = os.path.join(APP, "paris_erp", "doctype", "paris_settings", "paris_settings.json")


def _read(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def _funcs(p):
    return {n.name: n for n in ast.walk(ast.parse(_read(p))) if isinstance(n, ast.FunctionDef)}


def _whitelisted(fn):
    for d in fn.decorator_list:
        src = ast.unparse(d)
        if "whitelist" in src:
            return src
    return None


def test_switch_field_off_by_default_owner_level():
    d = json.loads(_read(SETTINGS))
    f = [x for x in d["fields"] if x["fieldname"] == "ai_brief_enabled"]
    assert f, "PARIS Settings needs ai_brief_enabled"
    assert str(f[0].get("default")) == "0" and f[0].get("permlevel") == 1 and f[0]["fieldtype"] == "Check"
    assert "ai_brief_enabled" in d["field_order"]


def test_hooks_wire_the_switch_and_keep_role_screens_last():
    h = _read(HOOKS)
    assert "paris_erp.ai_brief.validate_settings" in h and "paris_erp.ai_brief.on_update_settings" in h
    # the simple-screen refusal stays the last before_request hook (F36)
    tail = h[h.rindex("paris_erp.role_screens.before_request"):]
    assert "before_request.append(" not in tail.split("\n", 2)[-1] and "before_request.insert(" not in tail.split("\n", 2)[-1]


def test_every_whitelisted_method_is_gated_and_post_only():
    fns = _funcs(PY)
    wl = {n: f for n, f in fns.items() if _whitelisted(f)}
    assert wl, "at least the receiving person's own brief"
    for name, f in wl.items():
        assert "POST" in _whitelisted(f) and "GET" not in _whitelisted(f), name
        body = ast.unparse(f)
        assert "_require_reader(" in body, name


def test_key_travels_in_a_header_only_and_no_tool():
    src = _read(PY)
    # D-072: the tests-first version searched the whole source for "key=" and "paris_gemini_api_key", which also hit `sorted(key=...)` and the
    # docstring; the check now reads the string constants (a URL) and still refuses any key in a URL or read outside PAI-2's own reader.
    strings = [n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert not any("key=" in s or "?key" in s for s in strings)          # never a key in a URL
    assert '"tools"' not in src and "functionDeclarations" not in src
    assert "ask_ai._config()" in src                                      # the key is read by PAI-2's own reader only
    assert not any("paris_gemini_api_key" in s and len(s) < 60 for s in strings)


def test_brief_is_read_only_except_the_log():
    src = _read(PY)
    for bad in (".insert(", ".submit(", ".save(", "db.set_value", "db.sql(\"update", "delete_doc", "set_single_value"):
        assert bad not in src, bad


def test_morning_summary_adds_the_section_only_when_switched_on():
    fn = _funcs(MS)["run"]
    body = ast.unparse(fn)
    assert "ai_brief" in body
    assert "enabled()" in body


def test_morning_summary_message_never_sent():
    src = _read(MS)
    assert '"status": "Pending"' in src
    for bad in ("requests.post", "send_whatsapp", "status\": \"Sent"):
        assert bad not in src, bad
