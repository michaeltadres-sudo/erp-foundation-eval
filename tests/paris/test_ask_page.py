"""PAI-1 "اسأل باريس": the /ask phone page (static checks, docs/JULES_TASK_01.md)."""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")
HTML = os.path.join(APP, "public", "html", "ask.html")
PY = os.path.join(APP, "ask.py")
HOOKS = os.path.join(APP, "hooks.py")


def _html():
    with open(HTML, encoding="utf-8") as fh:
        return fh.read()


def test_files_exist_and_hooked():
    assert os.path.isfile(HTML) and os.path.isfile(PY)
    with open(HOOKS, encoding="utf-8") as fh:
        assert 'page_renderer.append("paris_erp.ask.AskPage")' in fh.read()


def test_rtl_arabic_phone_page():
    h = _html()
    assert '<html lang="ar" dir="rtl">' in h
    assert 'name="viewport"' in h and "width=device-width" in h
    assert "min-height:44px" in h or "min-height:48px" in h


def test_no_external_resource():
    h = _html()
    assert not re.search(r"(src|href)\s*=\s*[\"'](https?:)?//", h, re.I)
    assert not re.search(r"https?://", h)
    assert "@import" not in h and "url(" not in h
    assert "<link" not in h.lower()


def test_scripts_and_styles_carry_the_nonce_and_no_data():
    h = _html()
    scripts = re.findall(r"<script\b[^>]*>", h, re.I)
    styles = re.findall(r"<style\b[^>]*>", h, re.I)
    assert scripts and all('nonce="{{NONCE}}"' in s and "src=" not in s for s in scripts)
    assert styles and all('nonce="{{NONCE}}"' in s for s in styles)
    assert "ج.م" not in h                            # no money figure in the page itself
    assert not re.search(r"\b\d{1,3}(,\d{3})+\b", h)
    assert "on" + "click=" not in h.lower() and "javascript:" not in h.lower()


def test_text_only_never_html():
    h = _html()
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert bad not in h, bad
    assert "textContent" in h


def test_calls_only_the_three_methods_by_get():
    h = _html()
    methods = set(re.findall(r"get\(\"([a-z_]+)\"", h))
    assert methods == {"questions", "branches", "answer"}
    assert '"/api/method/paris_erp.ask."' in h
    assert len(re.findall(r"/api/method/", h)) == 1
    assert 'method: "GET"' in h and "POST" not in h
    assert 'cache: "no-store"' in h and 'credentials: "same-origin"' in h
    assert "localStorage" not in h and "sessionStorage" not in h and "indexedDB" not in h


def test_error_words_and_controls():
    h = _html()
    assert "مش مسموح لك تشوف ده" in h and "حصلت مشكلة، جرّب تاني" in h
    assert "status === 403" in h
    assert ">رجوع<" in h and "آخر تحديث: " in h and "افتح التقرير" in h and "اختار الفرع" in h
    # the raw server message is never shown
    assert "_server_messages" not in h and "exc_type" not in h and ".exception" not in h


def test_report_link_is_same_site_only():
    h = _html()
    assert 'link.charAt(0) === "/"' in h and 'link.charAt(1) !== "/"' in h


def test_server_methods_are_get_only():
    with open(PY, encoding="utf-8") as fh:
        src = fh.read()
    wl = re.findall(r"@frappe\.whitelist\(([^)]*)\)\s*\ndef (\w+)", src)
    assert {name for _a, name in wl} == {"questions", "branches", "answer"}
    assert all(a.strip() == 'methods=["GET"]' for a, _n in wl)
    assert "allow_guest" not in src and "ignore_permissions" not in src and ".insert(" not in src and ".save(" not in src
    assert "set_user(" not in src and "frappe.session.user =" not in src         # never elevated


def test_methods_pass_the_static_audit_gate_check():
    """paris-audit static (every_whitelisted_method_has_a_permission_gate) must not list ask.py: each method calls a recognised gate name."""
    import subprocess
    import sys
    root = os.path.join(HERE, "..", "..", "apps", "paris_erp")
    out = subprocess.run([sys.executable, os.path.join(HERE, "audit_static.py"), root], capture_output=True, text=True).stdout
    line = next(ln for ln in out.splitlines() if "every_whitelisted_method_has_a_permission_gate" in ln)
    assert "ask.py" not in line, line
