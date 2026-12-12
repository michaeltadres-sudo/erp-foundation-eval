"""F35 (D-089) the owner's home screen: pure tests of paris_erp.owner_home_logic and static checks of the Frappe side and the page
(no Frappe needed). The runtime attacks are in tests/paris/f35_runtime_attacks.py."""
import ast
import importlib.util
import json
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp" / "paris_erp"


def _logic():
    spec = importlib.util.spec_from_file_location("owner_home_logic", APP / "owner_home_logic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


L = _logic()


# ---------------------------------------------------------------- arithmetic
def test_pct_change_and_no_base():
    assert L.pct(110, 100) == 10.0
    assert L.pct(90, 100) == -10.0
    assert L.pct(50, 0) is None          # nothing sold last week: no percentage (not infinity, not 100 %)
    assert L.pct(0, 0) is None
    assert L.pct(-10, -20) == 50.0        # a net return day compared with a worse one: better


def test_sales_card_net_of_returns_and_every_branch_listed():
    branches = [("WH-A", "فرع أ"), ("WH-B", "فرع ب"), ("WH-C", "فرع ج")]
    today = [{"branch": "WH-A", "is_return": 0, "total": 1000, "n": 4}, {"branch": "WH-A", "is_return": 1, "total": -100, "n": 1},
             {"branch": "WH-B", "is_return": 0, "total": 300, "n": 2}]
    week = [{"branch": "WH-A", "is_return": 0, "total": 450, "n": 3}, {"branch": "WH-C", "is_return": 0, "total": 200, "n": 1}]
    c = L.sales_card(branches, today, week)
    rows = {r["b"]: r for r in c["rows"]}
    assert rows["WH-A"]["t"] == 900.0 and rows["WH-A"]["c"] == 4          # the return is taken off, it is not a sale
    assert rows["WH-A"]["w"] == 450.0 and rows["WH-A"]["p"] == 100.0
    assert rows["WH-C"]["t"] == 0.0 and rows["WH-C"]["p"] == -100.0        # a branch with no sale today is still shown
    assert rows["WH-B"]["p"] is None
    assert c["t"] == 1200.0 and c["w"] == 650.0 and c["c"] == 6
    assert [r["b"] for r in c["rows"]][0] == "WH-A"                         # biggest first


def test_sales_card_unknown_branch_kept_and_empty():
    c = L.sales_card([], [{"branch": "X", "is_return": 0, "total": 5, "n": 1}, {"branch": None, "total": 99, "n": 1}], [])
    assert c["t"] == 5.0 and c["rows"][0]["n"] == "X"
    e = L.sales_card([("A", "a")], [], [])
    assert e["t"] == 0.0 and e["p"] is None and e["rows"][0]["c"] == 0


def test_cash_card_per_company():
    c = L.cash_card([{"company": "PARIS", "type": "Cash", "balance": 100}, {"company": "PARIS", "type": "Bank", "balance": 1000},
                     {"company": "BELLA", "type": "Cash", "balance": 50.5}, {"company": "BELLA", "type": "Receivable", "balance": 7}])
    assert c["cash"] == 150.5 and c["bank"] == 1000.0
    assert [x["c"] for x in c["co"]] == ["BELLA", "PARIS"]


def test_diff_card_short_and_over():
    rows = [{"branch": "A", "closing": "C1", "expected": 1000, "counted": 993},
            {"branch": "B", "closing": "C2", "expected": 500, "counted": 520},
            {"branch": "B", "closing": "C3", "expected": 200, "counted": 200}]
    d = L.diff_card(rows, {"A": "فرع أ"})
    assert d["t"] == 13.0 and d["n"] == 2 and d["short"] == 1 and d["closings"] == 3
    assert d["rows"][0]["b"] == "B" and d["rows"][1]["n"] == "فرع أ"
    assert L.diff_card([])["n"] == 0


def test_approvals_card_built_in_and_inbox_wins():
    items = [{"k": "cash_move", "t": "x", "a": 50, "at": "2026-12-12 10:00"}, {"k": "return", "t": "y", "a": 900, "at": "2026-12-12 09:00"},
             {"k": "return", "t": "z", "a": 1, "at": "2026-12-12 11:00"}, {"k": "return", "t": "w", "a": 2, "at": "2026-12-12 12:00"}]
    a = L.approvals_card(items)
    assert a["n"] == 4 and len(a["top"]) == 3 and a["top"][0]["t"] == "y" and a["src"] == "built_in"   # oldest first
    b = L.approvals_card(items, {"n": 9, "top": [{"t": "inbox 1"}]})
    assert b["n"] == 9 and b["src"] == "inbox" and b["top"] == [{"t": "inbox 1"}]
    c = L.approvals_card(items, {"rows": []})                                   # an answer without a count is not trusted
    assert c["src"] == "built_in"


def test_alert_levels():
    assert L.alert("overdue", 0)["lvl"] == "ok"
    assert L.alert("overdue", 3, 1200)["lvl"] == "warn" and L.alert("overdue", 3, 1200)["a"] == 1200.0
    assert L.alert("handover", 2, late=1)["lvl"] == "bad"
    assert L.alert("backup", 0, ok=False)["lvl"] == "bad" and L.alert("backup", 0, ok=True)["lvl"] == "ok"
    with pytest.raises(ValueError):
        L.alert("salaries", 1)
    s = L.sort_alerts([L.alert("overdue", 1), L.alert("backup", 0, ok=False), L.alert("cheques", 0)])
    assert [a["k"] for a in s] == ["backup", "overdue", "cheques"]


def test_backup_state():
    assert L.backup_state(None, 1000) == {"ok": False, "age_h": None}
    assert L.backup_state(0, 10 ** 9)["ok"] is False
    now = 1_800_000_000
    assert L.backup_state(now - 3600 * 5, now) == {"ok": True, "age_h": 5}
    assert L.backup_state(now - 3600 * 27, now) == {"ok": False, "age_h": 27}


def test_no_cost_in_answer():
    L.assert_no_cost({"sales": {"t": 1}, "alerts": [{"k": "dead_stock", "n": 2}]})
    with pytest.raises(ValueError):
        L.assert_no_cost({"alerts": [{"k": "dead_stock", "n": 2, "fifo_cost": 9}]})


# ---------------------------------------------------------------- static: the Frappe side
def _tree(name):
    return ast.parse((APP / name).read_text(encoding="utf-8"))


def _fn(tree, name):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return n
    raise AssertionError(f"{name} not found")


def _calls(n):
    out = set()
    for c in ast.walk(n):
        if isinstance(c, ast.Call):
            f = c.func
            out.add(f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
    return out


def test_one_whitelisted_read_get_only_gated():
    tree = _tree("owner_home.py")
    wl = []
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef):
            for d in n.decorator_list:
                if isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "whitelist":
                    wl.append((n, d))
    assert [n.name for n, _ in wl] == ["get_home"], "one server call for the page"
    n, d = wl[0]
    kw = {k.arg: k.value for k in d.keywords}
    assert "allow_guest" not in kw
    assert [e.value for e in kw["methods"].elts] == ["GET"]
    assert "has_permission" in _calls(n)


def test_gate_is_the_owner_check():
    gate = _fn(_tree("owner_home.py"), "has_permission")
    assert "is_owner" in _calls(gate)
    src = (APP / "owner_home.py").read_text(encoding="utf-8")
    assert "owner_account" not in src          # the owner is never compared by name: owner.is_owner only (R12-1)


def test_hooks_register_page_and_login():
    h = (APP / "hooks.py").read_text(encoding="utf-8")
    assert re.search(r'page_renderer\s*=\s*\[[^\]]*"paris_erp\.owner_home\.OwnerHomePage"', h)
    assert re.search(r'on_login\s*=\s*\[[^\]]*"paris_erp\.access_control\.on_login"[^\]]*"paris_erp\.owner_home\.on_login"', h), \
        "the access check runs first, the home page after it"


def test_page_is_arabic_rtl_and_escapes_data():
    page = (APP / "public" / "html" / "owner_home.html").read_text(encoding="utf-8")
    assert '<html lang="ar" dir="rtl">' in page
    assert 'name="viewport"' in page and "width=device-width" in page
    assert 'rel="manifest"' in page
    assert "innerHTML" not in page and "insertAdjacentHTML" not in page and "document.write" not in page, "data is written as text only"
    assert "paris_erp.owner_home.get_home" in page and 'cache: "no-store"' in page
    assert page.count("fetch(") == 1, "one server call"
    assert "localStorage" not in page and "sessionStorage" not in page and "indexedDB" not in page, "no owner figures kept on the phone"
    assert 'nonce="{{NONCE}}"' in page


def test_manifest_shape():
    tree = _tree("owner_home.py")
    fn = _fn(tree, "manifest")
    src = ast.get_source_segment((APP / "owner_home.py").read_text(encoding="utf-8"), fn)
    for k in ('"dir": "rtl"', '"lang": "ar"', '"start_url": "/paris-home"', '"display": "standalone"', '"scope": "/paris-home"'):
        assert k in src, k
