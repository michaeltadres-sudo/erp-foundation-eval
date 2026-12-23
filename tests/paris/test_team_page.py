"""TEAM-1 T2 (D-139): the «فريقك» desk page /desk/paris-team and its link from the owner home (static checks, no site needed). The design's test
plan items for this piece: A9 (a GET changes nothing; every action is a POST from a press), K3 (a stale tap gets the current card: expected_state
is sent), P1 (one column for a 360 to 390 px phone), P3 (no figure kept in the browser), P4 (offline: the last update time, no stored figures);
A3 to A6 are the staff view's (T6): this page is the owner's, every staff workspace is refused it."""
import ast
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
PAGE = ROOT / "paris_erp" / "page" / "paris_team"
sys.path.insert(0, str(ROOT.parent))
from paris_erp import role_screens_logic as RS  # noqa: E402


def _js():
    return (PAGE / "paris_team.js").read_text(encoding="utf-8")


def test_the_page_is_a_standard_desk_page_of_the_app():
    meta = json.loads((PAGE / "paris_team.json").read_text(encoding="utf-8"))
    assert meta["name"] == meta["page_name"] == "paris-team"
    assert meta["module"] == "PARIS ERP" and meta["standard"] == "Yes" and meta["doctype"] == "Page"
    assert (PAGE / "__init__.py").exists()


def test_the_page_calls_only_the_team_endpoints_with_their_methods():
    js = _js()
    calls = re.findall(r'method:\s*"([^"]+)"\s*,\s*type:\s*"(GET|POST)"', js)
    assert calls, "every frappe.call names its method and type"
    assert set(calls) <= {("paris_erp.team.overview", "GET"), ("paris_erp.team.my_cards", "GET"), ("paris_erp.team.act", "POST"),
                          ("paris_erp.team.run_now", "POST")}, calls
    assert ("paris_erp.team.act", "POST") in calls and ("paris_erp.team.overview", "GET") in calls
    assert js.count("frappe.call(") == len(calls)
    assert "frappe.xcall" not in js and "fetch(" not in js and "XMLHttpRequest" not in js


def _fn(js, name):
    body = js[js.index("function " + name + "("):]
    return body[:body.index("\n\t}\n")]


def test_a9_loading_the_page_changes_nothing():
    js = _js()
    for name in ("load", "card", "manager_card", "closed", "offline", "failed", "figures"):
        body = _fn(js, name)
        assert "team.act" not in body and "team.run_now" not in body, name
    # the only callers of the two POSTs are the press handlers
    assert js.count('method: "paris_erp.team.act"') == 1 and "function do_act(" in js
    assert js.count('method: "paris_erp.team.run_now"') == 1 and "function run_now(" in js
    assert len(re.findall(r"\bdo_act\(", js)) == 2       # its definition and the button's press
    # «شفته» and every other action is sent only from a button press
    for fn in ("do_act", "run_now"):
        assert (re.search(r"\.on\(\"click\",[^\n]*" + fn, js) or re.search(r"btn\([^\n]*" + fn, js)
                or re.search(r"set_(primary|secondary)_action\([^\n]*" + fn, js)), fn


def test_k3_a_tap_sends_the_state_it_saw():
    js = _js()
    assert "expected_state: x.state" in js


def test_p3_p4_no_figure_is_kept_in_the_browser_and_offline_says_the_last_update():
    js = _js()
    for word in ("localStorage", "sessionStorage", "indexedDB", "caches.", "document.cookie", "serviceWorker"):
        assert word not in js, word
    assert "آخر تحديث" in js and "navigator.onLine" in js
    off = _fn(js, "offline")
    assert ".remove()" in off and "x." not in off          # offline: the cards are taken off, only the last update time stays
    assert "status === 403" in _fn(js, "failed")              # a refusal is said as such


def test_text_from_the_server_is_escaped_and_links_stay_on_the_site():
    js = _js()
    assert "frappe.utils.escape_html" in js and "innerHTML" not in js
    # every server value put into html goes through esc(): no "+ x." / "+ m." concatenation without it
    assert not re.search(r"\+\s*(x|m|f)\.[a-z_]+\s*\+", js), re.findall(r".{20}\+\s*(?:x|m|f)\.[a-z_]+\s*\+.{10}", js)
    assert "ask_reason(esc(" in js                            # a dialog title is html in Frappe
    assert 'startsWith("/")' in js and 'startsWith("//")' in js
    assert "javascript:" not in js


def test_p1_one_column_for_a_phone():
    js = _js()
    assert "single_column: true" in js and "max-width:" in js and "@media (max-width:" in js
    assert 'dir="rtl"' in js


def test_cost_figures_are_marked_and_no_all_clear_is_made_in_the_page():
    js = _js()
    assert "f.cost" in js                      # a cost figure is shown as such (the server sends it to the owner only)
    assert "كله تمام" not in js                # the words «كله تمام» come from the server's summary only, never decided in the page


def test_the_page_opens_for_the_owner_roles_only():
    meta = json.loads((PAGE / "paris_team.json").read_text(encoding="utf-8"))
    assert {r["role"] for r in meta["roles"]} == {"PARIS Owner", "System Manager"}    # the data is the owner's alone on the server too


def test_staff_workspaces_are_refused_the_page():
    for ws in (RS.CASHIER, RS.MANAGER, RS.KEEPER, RS.ACCOUNTANT, RS.SALES):
        assert not RS.page_allowed(ws, "paris-team"), ws


def test_owner_home_links_the_team_with_its_open_count():
    tree = ast.parse((ROOT / "owner_home.py").read_text(encoding="utf-8"))
    actions = next(n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "ACTIONS")
    pairs = [tuple(e.value for e in t.elts) for t in actions.value.elts]
    assert ("team", "paris-team") in pairs
    src = (ROOT / "owner_home.py").read_text(encoding="utf-8")
    assert "_team_open" in src
    html = (ROOT / "public" / "html" / "owner_home.html").read_text(encoding="utf-8")
    assert 'team: "فريقك"' in html and 'typeof x.n === "number" && x.n > 0' in html and "count(x.n)" in html
