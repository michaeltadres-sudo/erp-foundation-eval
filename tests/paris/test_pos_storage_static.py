"""STORE-1 (Michael, 20 Dec 2026: "أيوه ضيفه"): the cashier screen asks the browser to keep its data (the offline sales queue lives in
IndexedDB on the device until it reaches the server) and warns the cashier when the device is short of space. Static checks on paris_pos.js;
the browser check is U01c in tests/paris/pos_ui_e2e.py."""
import pathlib
import re

JS = (pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp/paris_erp/page/paris_pos/paris_pos.js").read_text(encoding="utf-8")


def _fn(name):
    m = re.search(r"(?:async\s+)?function\s+" + name + r"\s*\([^)]*\)\s*\{", JS)
    assert m, f"function {name} missing"
    depth, i = 0, m.end() - 1
    for j in range(i, len(JS)):
        depth += {"{": 1, "}": -1}.get(JS[j], 0)
        if depth == 0:
            return JS[m.start():j + 1]
    raise AssertionError("unbalanced")


def test_asks_the_browser_to_keep_the_data():
    body = _fn("checkStorage")
    assert "navigator.storage" in body and ".persisted()" in body and ".persist()" in body


def test_reads_the_free_space():
    assert ".estimate()" in _fn("checkStorage")


def test_low_space_rule_is_a_floor_and_a_share():
    body = _fn("storageLow")
    assert "STORAGE_MIN_FREE" in body and "STORAGE_MAX_USED" in body
    assert re.search(r"const STORAGE_MIN_FREE\s*=\s*\d+\s*\*\s*1024\s*\*\s*1024", JS)
    assert re.search(r"const STORAGE_MAX_USED\s*=\s*0\.\d+", JS)


def test_warning_box_is_on_the_screen_and_hidden_by_default():
    assert 'id="pp-storage-warn"' in JS and re.search(r'id="pp-storage-warn"[^>]*pp-hidden|pp-hidden[^>]*id="pp-storage-warn"', JS)


def test_warning_shows_for_low_space_and_for_unkept_pending_sales():
    body = _fn("renderStorageWarn")
    assert "storageLow" in body and "pending" in body and "persisted" in body


def test_checked_at_start_and_again_later():
    start = _fn("start")
    assert "checkStorage()" in start and re.search(r"setInterval\(\s*\(\)\s*=>\s*checkStorage\(\)", start)


def test_exposed_for_the_browser_check():
    assert re.search(r"storage:\s*\(\)\s*=>\s*S\.storage", JS) and re.search(r"renderStorage:\s*renderStorageWarn", JS)


def test_never_blocks_selling():
    # the check is advice only: it never throws into start() and never disables a button
    body = _fn("checkStorage")
    assert "catch" in body and "disabled" not in body and "disabled" not in _fn("renderStorageWarn")
