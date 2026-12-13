"""H4 (D-112), R4 code side: D-081 says BELLA runs on its OWN PARIS ERP instance, with no shared database, no automatic sync and no
cross-instance user. The PARIS code (apps/paris_erp) must therefore hold no way to reach another instance: no outbound HTTP / socket client,
no Frappe client for a remote site, no connection to another site's database, and no BELLA-specific link. Pure Python (no Frappe).

Each rule is proven able to fail on a planted sample first (a scanner that cannot fail proves nothing)."""
import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"

OUTBOUND_MODULES = ("requests", "httpx", "urllib3", "aiohttp", "http.client", "urllib.request", "socket", "smtplib", "ftplib", "pymysql", "MySQLdb",
                    "psycopg2", "frappe.frappeclient", "frappe.integrations.utils")
OUTBOUND_CALLS = ("FrappeClient", "make_get_request", "make_post_request", "make_put_request", "make_request", "urlopen", "create_connection")


def outbound_uses(source):
    """Every import of an outbound client module and every call of an outbound helper in one Python source."""
    found = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name in OUTBOUND_MODULES or a.name.split(".")[0] in ("requests", "httpx", "aiohttp", "socket")]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mod = node.module
            if mod in OUTBOUND_MODULES or mod.split(".")[0] in ("requests", "httpx", "aiohttp", "socket"):
                found.append(mod)
            found += [f"{mod}.{a.name}" for a in node.names if a.name in OUTBOUND_CALLS]
        elif isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if name in OUTBOUND_CALLS:
                found.append(name)
            # frappe.init(site=...) / frappe.connect(site=...) open another site's database from inside this one
            if isinstance(f, ast.Attribute) and f.attr in ("init", "connect") and isinstance(f.value, ast.Name) and f.value.id == "frappe":
                if any(k.arg in ("site", "db_name") for k in node.keywords) or node.args:
                    found.append(f"frappe.{f.attr}(site)")
    return found


def bella_links(source):
    return re.findall(r"(?i)\bbella\b", source)


def py_files():
    return sorted(p for p in APP.rglob("*.py") if "__pycache__" not in p.parts)


def test_scanner_can_fail_on_planted_samples():
    assert outbound_uses("import requests\n") == ["requests"]
    assert outbound_uses("from urllib.request import urlopen\nurlopen('x')\n")
    assert outbound_uses("from frappe.frappeclient import FrappeClient\nFrappeClient('https://bella.example', 'u', 'p')\n")
    assert outbound_uses("import frappe\nfrappe.connect(site='bella.local')\n") == ["frappe.connect(site)"]
    assert outbound_uses("from frappe.integrations.utils import make_post_request\n")
    assert bella_links("COMPANY = 'BELLA'\n") and bella_links("x = 'bella_factory'") == []
    # what is NOT outbound: parsing a URL, the site's own database
    assert outbound_uses("from urllib.parse import urlparse, unquote\nimport frappe\nfrappe.db.sql('select 1')\n") == []


def test_paris_erp_has_files_to_scan():
    assert len(py_files()) > 20, "apps/paris_erp not found: the scan would pass on nothing"


def test_d081_no_outbound_client_in_paris_erp():
    bad = {str(p.relative_to(ROOT)): u for p in py_files() if (u := outbound_uses(p.read_text(encoding="utf-8")))}
    assert not bad, f"D-081: PARIS code that can reach another instance: {bad}"


def test_d081_no_bella_link_in_paris_erp():
    bad = {}
    for p in sorted(APP.rglob("*")):
        if p.is_file() and p.suffix in (".py", ".json", ".js", ".txt", ".html") and "__pycache__" not in p.parts:
            if hits := bella_links(p.read_text(encoding="utf-8", errors="ignore")):
                bad[str(p.relative_to(ROOT))] = len(hits)
    assert not bad, f"D-081: BELLA belongs to its own instance; PARIS code names it: {bad}"


def _src(name):
    text = (ROOT / "tests/paris" / name).read_text()
    return text[text.index("SRC = r'''"):text.rindex("'''")]


def test_h4_runtime_halves_run_one_script():
    """h4_runtime_attacks.py (PART reads) and h4b_runtime_attacks.py (PART rest) are one script split for the CI's 300-line view: same SRC."""
    assert _src("h4_runtime_attacks.py") == _src("h4b_runtime_attacks.py")
    assert 'PART = "reads"' in (ROOT / "tests/paris/h4_runtime_attacks.py").read_text()
    assert 'PART = "rest"' in (ROOT / "tests/paris/h4b_runtime_attacks.py").read_text()
