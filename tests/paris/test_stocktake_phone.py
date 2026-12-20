"""STK-PHONE (Michael 19 Dec 2026, after the Hasr trial): a phone counting screen with the camera on top of the F4 stocktake. Pure-Python
tests (no Frappe): python3 -m pytest -q tests/paris/test_stocktake_phone.py
- stocktake_logic.check_uuid: the id a phone gives each scan, so a scan sent twice (offline queue, lost answer) is counted once.
- Static checks of the wiring: the count entry keeps the id (and still no system quantity); add_count takes it; my_counts lists the counter's
  open counts; the /stocktake page (renderer, CSP nonce, camera only on this origin) uses only the counting methods, never a system quantity,
  queues scans with their id; the camera decoder is vendored (no outside script), with its licence.
Written first; they fail until the code exists. The runtime proof on a real site is tests/paris/stkphone_runtime_attacks.py."""
import ast
import json
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
DOCTYPES = PKG / "paris_erp" / "doctype"
HTML = PKG / "public" / "html" / "stocktake.html"
PAGE = PKG / "stocktake_page.py"
ZX = PKG / "public" / "vendor" / "zxing"
sys.path.insert(0, str(APP))
from paris_erp import stocktake_logic as L  # noqa: E402


# ---------------------------------------------------------------- the scan id
@pytest.mark.parametrize("v", ["a1b2c3d4", "3f2a-41c9-8e2d-77aa01bb", "X" * 64, "abc_DEF-0123"])
def test_uuid_accepted(v):
    assert L.check_uuid(v) == v


@pytest.mark.parametrize("v", [None, ""])
def test_uuid_absent_is_none(v):
    assert L.check_uuid(v) is None


@pytest.mark.parametrize("v", ["short", "X" * 65, "a b c d e f g h", "abc;drop table", "ééééééééé", 12345678, True, ["a1b2c3d4"], "a1b2c3d4\n"])
def test_uuid_refused(v):
    with pytest.raises(ValueError):
        L.check_uuid(v)


# ---------------------------------------------------------------- server wiring
def _dt(name):
    return json.loads((DOCTYPES / name / f"{name}.json").read_text())


def test_count_entry_keeps_the_scan_id_and_no_system_quantity():
    d = _dt("paris_stocktake_count")
    by = {f["fieldname"]: f for f in d["fields"]}
    assert "client_uuid" in by and by["client_uuid"]["fieldtype"] == "Data" and by["client_uuid"].get("read_only") == 1
    assert by["client_uuid"].get("search_index") == 1
    assert "client_uuid" in d["field_order"]
    assert d["modified"] > "2026-12-12 15:00:00.000000"          # bumped so migrate syncs the new field
    assert not set(by) & {"system_qty", "diff_qty", "actual_qty", "expected_qty", "valuation_rate", "value"}


def _fn(path, name):
    tree = ast.parse(path.read_text())
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


def test_add_count_takes_the_scan_id_and_answers_a_repeat_once():
    f = _fn(PKG / "stocktake.py", "add_count")
    assert "client_uuid" in [a.arg for a in f.args.args]
    body = ast.unparse(f)
    assert "check_uuid" in body and "duplicate" in body
    assert body.index("_d036(") < body.index("'duplicate': 1")          # the D-036 gate before any answer, a repeat included


def test_my_counts_is_gated_and_shows_no_quantity():
    f = _fn(PKG / "stocktake.py", "my_counts")
    body = ast.unparse(f)
    assert any("whitelist" in ast.unparse(d) for d in f.decorator_list)
    assert "_d036(" in body and "has_permission('STK-COUNT')" in body and "_named(" in body
    assert not re.search(r"system|actual_qty|valuation|diff", body)


# ---------------------------------------------------------------- the page
def _html():
    return HTML.read_text(encoding="utf-8")


def test_page_files_and_hook():
    assert HTML.is_file() and PAGE.is_file()
    assert 'page_renderer.append("paris_erp.stocktake_page.StocktakePage")' in (PKG / "hooks.py").read_text()


def test_page_renderer_headers_and_gate():
    p = PAGE.read_text()
    assert 'PATH = "stocktake"' in p and 'DECODER = "stocktake/decoder.js"' in p and "application/javascript" in p
    assert "Content-Security-Policy" in p and "nonce-" in p and "frame-ancestors 'none'" in p
    assert "Permissions-Policy" in p and "camera=(self)" in p
    assert "_d036_blind" in p and "STK-COUNT" in p
    assert "no-store" in p and "X-Frame-Options" in p


def test_rtl_arabic_phone_page():
    h = _html()
    assert '<html lang="ar" dir="rtl">' in h
    assert "width=device-width" in h
    assert "min-height:48px" in h


def test_no_outside_resource_and_nonce_on_every_script_and_style():
    h = _html()
    assert not re.search(r"https?://", h)
    assert not re.search(r"(src|href)\s*=\s*[\"']//", h)
    for tag in re.findall(r"<(?:script|style)\b[^>]*>", h, re.I):
        assert 'nonce="{{NONCE}}"' in tag, tag
    srcs = re.findall(r"<script\b[^>]*\bsrc=\"([^\"]+)\"", h)
    assert srcs == ["/stocktake/decoder.js"]          # served by the page renderer: an app installed at runtime has no /assets build


def test_page_uses_only_the_counting_methods():
    h = _html()
    called = set(re.findall(r"paris_erp\.stocktake\.([a-z_]+)", h))
    assert called == {"my_counts", "add_count", "void_count", "count_items"}
    for word in ("system_qty", "actual_qty", "valuation", "diff_qty", "submit", "approve", "set_reason", "get_stocktake"):
        assert word not in h, word


def test_page_queues_scans_with_their_id_and_uses_the_back_camera():
    h = _html()
    assert "client_uuid" in h and "localStorage" in h
    assert "crypto.getRandomValues" in h or "crypto.randomUUID" in h
    assert "getUserMedia" in h and "environment" in h
    assert "BarcodeDetector" in h and "ZXing" in h
    assert "X-Frappe-CSRF-Token" in h


def test_decoder_vendored_with_its_licence():
    js = ZX / "index.min.js"
    assert js.is_file() and js.stat().st_size > 100000
    lic = (ZX / "LICENSE").read_text()
    assert "Apache License" in lic
    assert "zxing" in (ZX / "README.md").read_text().lower()
    assert not re.search(r"https?://[^\s\"']*\.(js|css)\b", js.read_text(encoding="utf-8", errors="ignore")[:5000])
