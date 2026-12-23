"""PAI-2 (D-126): static checks of ask_ai.py, its page /ask-ai, its PARIS Settings switch and its hooks. Written before the code."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")
PY = os.path.join(APP, "ask_ai.py")
HTML = os.path.join(APP, "public", "html", "ask_ai.html")
ASK_HTML = os.path.join(APP, "public", "html", "ask.html")
HOOKS = os.path.join(APP, "hooks.py")
SETTINGS = os.path.join(APP, "paris_erp", "doctype", "paris_settings", "paris_settings.json")


def _read(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def _code(p):
    """the source without comments and docstrings (so a word in an explanation does not count)."""
    import ast
    import io
    import tokenize
    src = _read(p)
    tree = ast.parse(src)
    doc_lines = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr) \
                and isinstance(getattr(n.body[0], "value", None), ast.Constant) and isinstance(n.body[0].value.value, str):
            doc_lines.update(range(n.body[0].lineno, n.body[0].end_lineno + 1))
    out = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT or tok.start[0] in doc_lines:
            continue
        out.append(tok.string)
    return " ".join(out)


def test_two_methods_each_gated_post_for_the_question():
    src = _read(PY)
    wl = re.findall(r"@frappe\.whitelist\(([^)]*)\)\s*\ndef (\w+)\(", src)
    assert dict((n, a.strip()) for a, n in wl) == {"ask": 'methods=["POST"]', "status": 'methods=["GET"]'}
    for name in ("ask", "status"):
        body = src.split(f"def {name}(", 1)[1].split("\ndef ", 1)[0]
        assert "_require_reader(" in body, name
    assert "allow_guest" not in src and "ignore_permissions" not in src
    assert "set_user(" not in src and "frappe.session.user =" not in src


def test_no_write_path_and_no_tool():
    code = _code(PY)
    for bad in (r"\.insert\s*\(", r"\.save\s*\(", r"\.submit\s*\(", r"\.cancel\s*\(", r"set_value\s*\(", r"set_single_value\s*\(", r"db\s*\.\s*sql\s*\(",
                r"delete_doc\s*\(", r"enqueue\s*\(", r"run_doc_method", r"get_attr\s*\(", r"\beval\s*\(", r"\bexec\s*\("):
        assert not re.search(bad, code), bad
    assert '"tools"' not in code and "'tools'" not in code and "functionDeclarations" not in code


def test_key_only_from_site_config_in_a_header_never_logged():
    src = _read(PY)
    code = _code(PY)
    assert 'frappe.conf.get("paris_gemini_api_key")' in src
    assert '"x-goog-api-key"' in code
    assert "?key" not in code and "&key" not in code
    assert re.search(r"requests\s*\.\s*post\s*\(.*timeout\s*=", code, re.S)
    for line in src.splitlines():
        if re.search(r"\b(log|log_error|msgprint|throw|_info|print)\s*\(", line):
            assert not re.search(r"\bkey\b", line), line


def test_settings_switch_off_by_default_owner_level():
    d = json.loads(_read(SETTINGS))
    f = [x for x in d["fields"] if x["fieldname"] == "ask_ai_enabled"]
    assert len(f) == 1 and f[0]["fieldtype"] == "Check" and str(f[0].get("default")) == "0" and f[0].get("permlevel") == 1
    assert "ask_ai_enabled" in d["field_order"]
    assert not [x for x in d["fields"] if "gemini" in x["fieldname"] or "api_key" in x["fieldname"]]      # the key is never a stored field


def test_hooks():
    h = _read(HOOKS)
    assert "paris_erp.ask_ai.validate_settings" in h and "paris_erp.ask_ai.on_update_settings" in h
    assert 'page_renderer.append("paris_erp.ask_ai.AskAiPage")' in h


def test_ai_page_text_only_csrf_post_no_external():
    h = _read(HTML)
    assert '<html lang="ar" dir="rtl">' in h and "width=device-width" in h
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "localStorage", "sessionStorage"):
        assert bad not in h, bad
    assert "textContent" in h
    assert not re.search(r"https?://", h) and "<link" not in h.lower() and "url(" not in h
    scripts = re.findall(r"<script\b[^>]*>", h, re.I)
    assert scripts and all('nonce="{{NONCE}}"' in s and "src=" not in s for s in scripts)
    assert "{{CSRF}}" in h and "X-Frappe-CSRF-Token" in h
    assert "paris_erp.ask_ai.ask" in h and "paris_erp.ask_ai.status" in h
    assert "ج.م" not in h and "_server_messages" not in h and "exc_type" not in h
    assert 'maxlength="300"' in h


def test_stage_one_page_only_gains_a_same_site_link():
    h = _read(ASK_HTML)
    assert '"/ask-ai"' in h
    assert "POST" not in h and len(re.findall(r"/api/method/", h)) == 1


def test_voice_button_uses_the_phones_own_speech_recognition():
    """Michael 18 Dec: ask by voice too, at no cost. The browser's own speech recognition (Safari on iPhone: webkitSpeechRecognition, Egyptian
    Arabic) fills the question box; nothing is sent until he presses اسأل; no audio is sent to the server or to Google; hidden where unsupported."""
    h = _read(HTML)
    assert 'id="mic"' in h and re.search(r'<button[^>]*id="mic"[^>]*hidden', h)
    assert "window.SpeechRecognition || window.webkitSpeechRecognition" in h
    assert 'lang = "ar-EG"' in h and "interimResults = false" in h
    assert "box.value" in h
    script = h.split("<script", 1)[1]
    mic_part = script.split("onresult", 1)[1].split("};", 1)[0]
    assert "call(" not in mic_part and "fetch(" not in mic_part          # the words only fill the box
    assert "MediaRecorder" not in h and "getUserMedia" not in h            # no audio recorded or uploaded by the page
    assert "microphone=(self)" in _read(PY)                                 # the page allows its own microphone, nothing else


def test_page_asks_not_to_write_names_and_server_removes_known_names():
    """Review note 1 (19 Dec): the question is sent to Google as typed; the page says not to write names, and the server removes the names of
    customers, suppliers, employees, sales people and contacts it knows before sending."""
    h = _read(HTML)
    assert "ما تكتبش أسماء" in h
    src = _read(PY)
    assert "X.scrub_names(" in src and "_known_names(" in src
    for dt in ('"Customer"', '"Supplier"', '"Employee"', '"Sales Person"', '"Contact"'):
        assert dt in src, dt
