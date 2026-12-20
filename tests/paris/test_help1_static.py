"""HELP-1 (D-133 (2), Michael 20 Dec 2026): a short Arabic help behind a small (؟) button on every PARIS screen and menu, a one-line hint on its key
fields, no link, no data, right to left, and on the cashier screen it works without internet. Pure / static checks (no Frappe), written first.

What is checked:
- discovery: every desk page of the app, every page served from public/html, every query report, the staff forms listed in FORMS, the exchange
  dialog of the cashier screen and the purchase suggestions (Purchase Order drafts) have ONE help file apps/paris_erp/paris_erp/help/<key>.json;
- each file: 2-4 plain Egyptian Arabic lines, one warning, 1-6 field hints, no URL / path / HTML / template mark, almost no digit, no English word
  except the product name PARIS, no placeholder (the help is static: it can never carry a figure, a name or a document);
- every «label» a help line quotes is a real label of that screen's own code (the help does not invent a button);
- each screen wires its own file: desk pages / forms / reports through Frappe's server-side include (so the text travels with the page script),
  public pages through the {{PARIS_HELP}} placeholder replaced by paris_erp.help_text on the server (escaped, under the page's CSP nonce);
- the shared helper (public/js/paris_help.js) writes text only (no innerHTML), right to left, and never calls the server;
- the cashier screen: its help and the exchange help are inside the page script, and the helper is appended to the page script by the page_js hook,
  so both come from the screen's own offline copy;
- the included text really parses in the browser: the include is simulated and the template literal evaluated by node (when node is present)."""
import ast
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp" / "paris_erp"
MOD = APP / "paris_erp"
HELP = APP / "help"
HELPER = APP / "public" / "js" / "paris_help.js"
PO_JS = APP / "public" / "js" / "paris_purchase_order_help.js"
HOOKS = APP / "hooks.py"

# staff forms (doctype -> help key): the menu's doctype buttons (stocktake, transfers, branch expenses, cheques), the settings, and the PARIS
# forms where staff enter or act on a document. Left out on purpose (docs/features/HELP1.md): logs and system rows, setup lists, and the
# documents worked only from their own page (cash handover, damaged lots, approvals), whose page carries the help.
FORMS = {
    "PARIS Stocktake": "paris_stocktake",
    "PARIS Transfer Suggestion": "paris_transfer_suggestion",
    "PARIS Branch Expense": "paris_branch_expense",
    "PARIS Cheque": "paris_cheque",
    "PARIS Settings": "paris_settings",
    "PARIS Backup Settings": "paris_backup_settings",
    "PARIS Deposit": "paris_deposit",
    "PARIS Online Order": "paris_online_order",
    "PARIS COD Settlement": "paris_cod_settlement",
    "PARIS Employee Advance": "paris_employee_advance",
    "PARIS Obligation": "paris_obligation",
    "PARIS Bank Statement": "paris_bank_statement",
    "PARIS Reconciliation": "paris_reconciliation",
    "PARIS Statement Batch": "paris_statement_batch",
    "PARIS Campaign": "paris_campaign",
}
WWW_RENDERER = {"owner_home": "owner_home.py", "ask": "ask.py", "ask_ai": "ask_ai.py", "advances": "advances.py", "cashflow": "cashflow.py",
                "obligations": "obligations.py", "stocktake": "stocktake_page.py"}
DIALOGS = {"exchange": "paris_pos"}             # a dialog inside a page: its help key -> the page that holds it
PO_KEY = "purchase_suggestions"
KEYS = {"screen", "kind", "target", "title", "lines", "warning", "fields"}
HELPER_INC = '// {% include "paris_erp/public/js/paris_help.js" %}'
ALLOWED_LATIN = {"PARIS"}
DIGITS_ALLOWED = 2
ARABIC = re.compile(r"[\u0600-\u06FF]")


def _scrub(name):
    return name.lower().replace(" ", "_").replace("-", "_")


def pages():
    return sorted(p.name for p in (MOD / "page").iterdir() if p.is_dir() and not p.name.startswith("_"))


def www_pages():
    return sorted(p.stem for p in (APP / "public" / "html").glob("*.html"))


def reports():
    return sorted(p.name for p in (MOD / "report").iterdir() if p.is_dir() and not p.name.startswith("_"))


def expected():
    """help key -> (kind, target)"""
    out = {}
    for p in pages():
        out[p] = ("page", p.replace("_", "-"))
    for w in www_pages():
        out[w] = ("www", w)
    for r in reports():
        out[r] = ("report", json.loads((MOD / "report" / r / f"{r}.json").read_text(encoding="utf-8"))["name"])
    for dt, k in FORMS.items():
        out[k] = ("form", dt)
    for k, page in DIALOGS.items():
        out[k] = ("dialog", page.replace("_", "-"))
    out[PO_KEY] = ("form", "Purchase Order")
    return out


def load(key):
    return json.loads((HELP / f"{key}.json").read_text(encoding="utf-8"))


def texts(h):
    out = [("title", h["title"]), ("warning", h["warning"])] + [(f"line{i}", x) for i, x in enumerate(h["lines"])]
    for i, f in enumerate(h.get("fields") or []):
        out += [(f"field{i}.label", f.get("label", "")), (f"field{i}.hint", f.get("hint", ""))]
    return out


def include_of(key):
    return f'JSON.parse(`{{% include "paris_erp/help/{key}.json" %}}`)'


def hooks_text():
    return HOOKS.read_text(encoding="utf-8")


def _doctype_dir(dt):
    return MOD / "doctype" / _scrub(dt)


def form_js(dt):
    p = _doctype_dir(dt) / f"{_scrub(dt)}.js"
    return p.read_text(encoding="utf-8") if p.exists() else ""


# --------------------------------------------------------------------------------------------------------------------- every screen has its file
def test_every_screen_has_one_help_file_and_no_stray_file():
    exp = expected()
    assert HELP.is_dir(), "apps/paris_erp/paris_erp/help is missing"
    have = sorted(p.stem for p in HELP.glob("*.json"))
    missing = sorted(set(exp) - set(have))
    stray = sorted(set(have) - set(exp))
    assert not missing, f"screens without help: {missing}"
    assert not stray, f"help files for no known screen: {stray}"
    assert len(exp) >= 38, len(exp)


def test_the_queue_list_is_covered():
    """The HELP-1 task names: cashier, owner home, approvals, Ask PARIS, stocktake, exchange, transfers, purchase suggestions, reports, settings."""
    exp = expected()
    for k in ("paris_pos", "owner_home", "paris_home", "paris_approvals", "ask", "ask_ai", "stocktake", "paris_stocktake", "exchange",
              "paris_transfer_suggestion", PO_KEY, "paris_daily_report", "paris_monthly_branch_expenses", "paris_settings"):
        assert k in exp, k


@pytest.mark.parametrize("key", sorted(expected()))
def test_file_shape(key):
    h = load(key)
    kind, target = expected()[key]
    assert set(h) == KEYS, sorted(set(h) ^ KEYS)
    assert h["screen"] == key and h["kind"] == kind and h["target"] == target
    assert isinstance(h["lines"], list) and 2 <= len(h["lines"]) <= 4, len(h["lines"])
    assert all(isinstance(x, str) and 10 <= len(x) <= 170 for x in h["lines"]), [len(x) for x in h["lines"]]
    assert isinstance(h["warning"], str) and 10 <= len(h["warning"]) <= 170
    assert isinstance(h["title"], str) and 2 <= len(h["title"]) <= 40
    assert isinstance(h["fields"], list) and 1 <= len(h["fields"]) <= 6
    for f in h["fields"]:
        assert set(f) <= {"label", "hint", "fieldname"} and f.get("label") and f.get("hint"), f
        assert len(f["hint"]) <= 130 and len(f["label"]) <= 40, f
        if kind != "form":
            assert "fieldname" not in f, f"{key}: a page hint names a visible label, not a field"


@pytest.mark.parametrize("key", sorted(expected()))
def test_plain_arabic_no_link_no_data(key):
    h = load(key)
    digits = 0
    for where, s in texts(h):
        assert ARABIC.search(s), f"{key} {where}: not Arabic"
        assert "\n" not in s and "\r" not in s, f"{key} {where}: one line"
        assert not re.search(r"https?:|www\.|://|\.com\b|\.html\b|/desk|/app\b", s, re.I), f"{key} {where}: a link"
        assert "/" not in s, f"{key} {where}: a path or a slash"
        for bad in ("<", ">", "\\", "`", "${", "{{", "{%", "%}", "{", "}", "&", "%s", "@"):
            assert bad not in s, f"{key} {where}: {bad!r}"
        latin = set(re.findall(r"[A-Za-z]+", s))
        assert latin <= ALLOWED_LATIN, f"{key} {where}: English words {sorted(latin - ALLOWED_LATIN)}"
        digits += len(re.findall(r"[0-9\u0660-\u0669\u06F0-\u06F9]", s))
    assert digits <= DIGITS_ALLOWED, f"{key}: {digits} digits (write numbers in words; help never shows a figure)"


def test_files_are_plain_utf8_json_without_template_marks():
    for p in HELP.glob("*.json"):
        raw = p.read_text(encoding="utf-8")
        for bad in ("`", "${", "{%", "%}", "{{", "\\"):
            assert bad not in raw, f"{p.name}: {bad!r} would break the page script include"


# --------------------------------------------------------------------------------------------------------------------- the help does not invent
def _sources(key):
    kind, target = expected()[key]
    src = []
    if kind == "page":
        d = MOD / "page" / key
        src += [d / f"{key}.js"]
        if key == "paris_home":
            src += [APP / "role_screens_logic.py"]
    elif kind == "dialog":
        page = DIALOGS[key]
        src += [MOD / "page" / page / f"{page}.js"]
    elif kind == "www":
        src += [APP / "public" / "html" / f"{key}.html"]
    elif kind == "report":
        d = MOD / "report" / key
        src += [d / f"{key}.js", d / f"{key}.py"]
    elif kind == "form" and key != PO_KEY:
        d = _doctype_dir(target)
        src += list(d.glob("*.js")) + list(d.glob("*.json"))
    return "\n".join(p.read_text(encoding="utf-8") for p in src if p.exists())


@pytest.mark.parametrize("key", sorted(expected()))
def test_quoted_labels_exist_on_the_screen(key):
    h = load(key)
    src = _sources(key)
    for where, s in texts(h):
        for label in re.findall(r"«([^»]+)»", s):
            assert label in src, f"{key} {where}: «{label}» is not a label of this screen"


def test_form_hints_name_real_fields():
    cf = json.loads((APP / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
    for dt, key in list(FORMS.items()) + [("Purchase Order", PO_KEY)]:
        h = load(key)
        if dt == "Purchase Order":
            names = {"supplier", "schedule_date", "items", "transaction_date", "set_warehouse"} | {x["fieldname"] for x in cf if x["dt"] == dt}
        else:
            meta = json.loads((_doctype_dir(dt) / f"{_scrub(dt)}.json").read_text(encoding="utf-8"))
            names = {f["fieldname"] for f in meta["fields"]}
        for f in h["fields"]:
            assert f.get("fieldname") in names, f"{key}: {f.get('fieldname')} is not a field of {dt}"


# --------------------------------------------------------------------------------------------------------------------- wiring
@pytest.mark.parametrize("page", pages())
def test_desk_page_includes_its_help(page):
    js = (MOD / "page" / page / f"{page}.js").read_text(encoding="utf-8")
    assert include_of(page) in js, f"{page}.js does not include its help"
    if page != "paris_pos":
        assert "paris_help.page(" in js


def test_cashier_help_and_exchange_help_travel_with_the_page_script():
    js = (MOD / "page" / "paris_pos" / "paris_pos.js").read_text(encoding="utf-8")
    assert include_of("paris_pos") in js and include_of("exchange") in js
    assert 'id="pp-help-btn"' in js and 'id="pp-ex-help"' in js
    assert re.search(r"#pp-help-btn\"\)\.addEventListener\(\"click\"", js)
    assert HELPER_INC in js, "the helper must be inside the cashier page script (its offline copy), not a separate asset"


@pytest.mark.parametrize("w", www_pages())
def test_public_page_has_the_placeholder_and_its_renderer_fills_it(w):
    html = (APP / "public" / "html" / f"{w}.html").read_text(encoding="utf-8")
    assert html.count("{{PARIS_HELP}}") == 1, w
    body = html.split("<body", 1)[1]
    assert "{{PARIS_HELP}}" in body, f"{w}: the help goes inside the body"
    # the renderer that reads this file replaces the placeholder with the escaped help, before the nonce
    assert w in WWW_RENDERER, f"{w}: a new public page needs its renderer in WWW_RENDERER and its help"
    src = (APP / WWW_RENDERER[w]).read_text(encoding="utf-8")
    assert re.search(r"help_text\.inject\(\s*[^,]+,\s*[\"']" + re.escape(w) + r"[\"']\s*\)", src), f"{w}: renderer does not inject its help"


@pytest.mark.parametrize("report", reports())
def test_report_includes_its_help(report):
    js = (MOD / "report" / report / f"{report}.js").read_text(encoding="utf-8")
    assert include_of(report) in js and "paris_help.report(" in js and "onload" in js


@pytest.mark.parametrize("dt", sorted(FORMS))
def test_form_includes_its_help(dt):
    js = form_js(dt)
    assert include_of(FORMS[dt]) in js, f"{dt}: no help include in its form script"
    assert f'frappe.ui.form.on("{dt}"' in js and "paris_help.form(" in js


def test_purchase_suggestion_help_only_on_the_programs_drafts():
    h = hooks_text()
    assert re.search(r'doctype_js\[\s*"Purchase Order"\s*\]\s*=\s*"public/js/paris_purchase_order_help\.js"', h)
    js = PO_JS.read_text(encoding="utf-8")
    assert include_of(PO_KEY) in js and "frm.doc.paris_auto_po" in js and "paris_help.form(" in js


def test_every_help_script_carries_the_helper_and_hooks_stay_in_order():
    """D-072 reason (HELP-1 own test, before its first merge): the helper first came as a desk asset (app_include_js / page_js); the lab showed a
    runtime install serves no /assets file (404), so every script now takes the helper through the same server-side include as its text."""
    for p in _scripts_with_includes():
        src = p.read_text(encoding="utf-8")
        assert src.count(HELPER_INC) == 1, f"{p.name}: the helper include, once"
        line = next(x for x in src.split("\n") if "paris_help.js" in x and "{% include" in x)
        assert line == HELPER_INC, f"{p.name}: the helper include stands alone on its own comment line"
        assert src.index(HELPER_INC) < src.index("paris_erp/help/"), f"{p.name}: helper before its help"
    h = hooks_text()
    assert "paris_help.js" not in h, "no /assets helper: it would be a 404 on a runtime install"
    # F36: the simple-screen refusal is still moved to the end of before_request, after every append
    i = h.rfind('before_request.append("paris_erp.role_screens.before_request")')
    assert i > 0 and "before_request.append(" not in h[i + 10:] and "before_request.insert(" not in h[i + 10:]


# --------------------------------------------------------------------------------------------------------------------- the helper itself
def test_helper_text_only_rtl_no_server_call():
    js = HELPER.read_text(encoding="utf-8")
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "fetch(", "frappe.call", "XMLHttpRequest", "$.ajax",
                "localStorage", "{% include", "eval(", "new Function"):
        assert bad not in js, bad
    assert 'setAttribute("dir", "rtl")' in js and 'setAttribute("lang", "ar")' in js
    assert "textContent" in js
    for fn in ("panel", "page", "form", "report", "button"):
        assert re.search(r"\b" + fn + r"\s*[:(]", js), fn
    assert "window.paris_help" in js and "if (window.paris_help) return" in js, "several scripts on one desk define it once"
    head = js.split("\n")
    assert head[0].startswith("//"), "the include comments the helper's FIRST line only: it must be a comment"
    assert "{% include" not in js


def test_server_side_block_is_escaped_rtl_and_nonce_styled():
    import importlib.util
    spec = importlib.util.spec_from_file_location("paris_help_text", APP / "help_text.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    blk = m.html_block("owner_home")
    assert blk.startswith('<details class="paris-help" dir="rtl" lang="ar">')
    assert "<script" not in blk and 'style nonce="{{NONCE}}"' in blk
    assert "href" not in blk and "http" not in blk
    h = load("owner_home")
    assert h["title"] in blk and all(x in blk for x in h["lines"])
    page = "<html><body>{{PARIS_HELP}}<main></main></body></html>"
    out = m.inject(page, "owner_home")
    assert "{{PARIS_HELP}}" not in out and out.count('class="paris-help"') == 1
    assert m.inject("<body>no placeholder</body>", "owner_home") == "<body>no placeholder</body>"
    with pytest.raises(ValueError):
        m.load("../hooks")
    for key in expected():
        assert not m.problems(load(key), key), (key, m.problems(load(key), key))
    bad = dict(load("owner_home"), lines=["https://x.example"])
    assert m.problems(bad, "owner_home")


def test_help_module_is_pure():
    tree = ast.parse((APP / "help_text.py").read_text(encoding="utf-8"))
    mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "frappe" not in mods and not any(x and x.startswith("frappe") for x in mods)


# --------------------------------------------------------------------------------------------------------------------- the include really parses
def _scripts_with_includes():
    out = []
    for p in pages():
        out.append(MOD / "page" / p / f"{p}.js")
    for r in reports():
        out.append(MOD / "report" / r / f"{r}.js")
    for dt in FORMS:
        out.append(_doctype_dir(dt) / f"{_scrub(dt)}.js")
    out.append(PO_JS)
    return out


def _render_include(src):
    """What frappe.model.utils.render_include does with our includes: the file's text in place of the directive."""
    def rep(m):
        app, rel = m.group(1).split("/", 1)
        assert app == "paris_erp"
        return (APP / rel).read_text(encoding="utf-8")
    return re.sub(r"""\{% include\s['"]([^'"]+)['"]\s%\}""", rep, src)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_every_script_still_parses_before_and_after_the_include():
    for p in _scripts_with_includes() + [HELPER]:
        raw = p.read_text(encoding="utf-8")
        for label, text in (("raw", raw), ("rendered", _render_include(raw))):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
                fh.write(text)
            try:
                r = subprocess.run(["node", "--check", fh.name], capture_output=True, text=True, timeout=60)
                assert r.returncode == 0, f"{p.name} ({label}): {r.stderr[:400]}"
            finally:
                os.unlink(fh.name)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_included_template_literal_gives_back_the_same_help():
    for key in expected():
        snippet = "process.stdout.write(JSON.stringify(" + _render_include(include_of(key)) + "));"
        r = subprocess.run(["node", "-e", snippet], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, f"{key}: {r.stderr[:300]}"
        assert json.loads(r.stdout) == load(key), key


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_rendered_scripts_define_the_helper_and_their_screen():
    """Each rendered script, run in node with a stub desk, defines window.paris_help and registers its page / form / report."""
    stub = ("global.window = global; global.__ = (x) => x; const forms = []; global.frappe = {pages: new Proxy({}, {get: (t, k) => (t[k] = t[k] || {})}), "
            "ui: {form: {on: (dt, h) => forms.push(dt)}}, query_reports: {}, provide: () => {}, datetime: {get_today: () => '2026-12-20'}};")
    for p in _scripts_with_includes():
        code = _render_include(p.read_text(encoding="utf-8"))
        probe = ("\n;process.stdout.write(JSON.stringify({helper: typeof window.paris_help === 'object' && typeof window.paris_help.panel === 'function', "
                 "pages: Object.keys(frappe.pages).filter(k => typeof frappe.pages[k].on_page_load === 'function'), forms, "
                 "reports: Object.keys(frappe.query_reports).filter(k => typeof frappe.query_reports[k].onload === 'function')}));")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
            fh.write(stub + "\n" + code + probe)
        try:
            r = subprocess.run(["node", fh.name], capture_output=True, text=True, timeout=60)
        finally:
            os.unlink(fh.name)
        assert r.returncode == 0, f"{p.name}: {r.stderr[:400]}"
        out = json.loads(r.stdout)
        assert out["helper"], p.name
        assert out["pages"] or out["forms"] or out["reports"], (p.name, out)
