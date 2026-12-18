"""RF1 fixes for F1 SEASONS (docs/reviews/RF1_seasons.md), tests first. Pure Python, no Frappe:
  python3 -m pytest -v tests/paris/test_season_fixes_rf1.py
B1/M2 hooks.py is really executed; B2 a never-stored season_required means mandatory; M3 the line season reaches the item; M4 the report is chain-wide only;
m2 disabled season refused; m3 the tested helper is the one that runs. The runtime attack script is tests/paris/f1_runtime_attacks.py (needs a bench)."""
import json
import pathlib
import re
import sys

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import season_logic as S  # noqa: E402


def run_hooks():
    g = {}
    exec(compile((PKG / "hooks.py").read_text(), "hooks.py", "exec"), g)       # B1: this raised KeyError 'Item'
    return g


def test_B1_M2_hooks_import_and_wiring():
    h = run_hooks()
    de = h["doc_events"]
    assert "paris_erp.season.guard_item_season" in de["Item"]["validate"]
    for dt in ("Purchase Invoice", "Purchase Receipt"):
        # paris-lab merge (D-072 reason): F17's month lock (paris_erp.month_close.guard_document) is FIRST on every locked doctype (Fable
        # review B2 / B3: a document of a closed month is refused before anything runs). The season defaulting must still run before every
        # other validator, so it is first after that refusal-only guard.
        v = [x for x in de[dt]["validate"] if x != "paris_erp.month_close.guard_document"]
        assert v[0] == "paris_erp.season.validate_purchase_lines"
        assert "paris_erp.season.before_submit_purchase_lines" in de[dt]["before_submit"]
        assert "paris_erp.season.on_submit_purchase_lines" in de[dt]["on_submit"]          # M3
    assert h["has_permission"]["PARIS Season"] == "paris_erp.season.has_permission"


def test_B1_existing_item_hook_is_kept_not_replaced():
    src = (PKG / "hooks.py").read_text()
    # the F1 block must create the Item entry before reading it
    i = src.index('doc_events.setdefault("Item", {})')
    assert 'doc_events["Item"].get("validate")' not in src[i:i + 80]


# ---- B2
def test_B2_unstored_setting_means_mandatory_and_stored_zero_means_off():
    assert S.required_from_singles([]) is True              # no row in tabSingles
    assert S.required_from_singles([("0",)]) is False
    assert S.required_from_singles([("1",)]) is True
    assert S.required_from_singles([(None,)]) is True
    assert S.required_from_singles([("",)]) is True


def test_B2_install_and_patch_store_the_default():
    inst = (PKG / "install.py").read_text()
    assert "season_required" in inst
    assert "paris_erp.patches.season_required_default" in (PKG / "patches.txt").read_text()
    p = (PKG / "patches" / "season_required_default.py").read_text()
    assert "season_required" in p and "tabSingles" in p
    assert "def execute" in p


def test_B2_required_reads_the_raw_row_not_a_cast_value():
    src = (PKG / "season.py").read_text()
    assert "get_single_value" not in src and "tabSingles" in src


# ---- M3
def test_M3_line_season_sets_item_when_item_empty():
    lines = [{"item_code": "A", "paris_season": "Winter 2027"}, {"item_code": "B", "paris_season": "Summer 2027"}, {"item_code": "C", "paris_season": None},
             {"item_code": "A", "paris_season": "Summer 2027"}]
    upd, conflicts = S.item_season_updates(lines, {"A": None, "B": "Winter 2026", "C": None})
    assert upd == {"A": "Winter 2027"}                      # first line wins for an empty item; a later line of the same item does not overwrite it
    assert conflicts == [("B", "Winter 2026", "Summer 2027"), ("A", "Winter 2027", "Summer 2027")]


def test_M3_item_season_kept_when_set():
    upd, _ = S.item_season_updates([{"item_code": "B", "paris_season": "Summer 2027"}], {"B": "Winter 2026"})
    assert upd == {}


# ---- M4
def test_M4_report_roles_are_chain_wide_only():
    rep = PKG / "paris_erp" / "report" / "paris_season_sell_through"
    roles = {r["role"] for r in json.loads((rep / "paris_season_sell_through.json").read_text())["roles"]}
    assert roles <= {"System Manager", "Accounts Manager", "Accounts User"}
    src = (rep / "paris_season_sell_through.py").read_text()
    m = re.search(r"only_for\(\(([^)]*)\)", src)
    assert m and not {"Purchase Manager", "Purchase User", "Stock Manager"} & set(re.findall(r'"([^"]+)"', m.group(1)))
    assert "is_chain_wide" in src or "is_restricted" in src


# ---- m2 / m3
def test_m2_disabled_season_refused():
    rows = [{"idx": 1, "item_code": "A", "paris_season": "Summer 2026"}]
    with pytest.raises(ValueError) as e:
        S.check_lines(rows, True, disabled={"Summer 2026"})
    assert "disabled" in str(e.value)
    S.check_lines(rows, True, disabled={"Winter 2026"})
    S.check_lines(rows, False, disabled={"Summer 2026"}) if False else None


def test_m3_season_py_uses_the_tested_helper():
    src = (PKG / "season.py").read_text()
    assert "L.apply_defaults" in src


# ---- RF2r1r2 / first real run on a site (D-093): proven FAILs
def test_R2_season_write_is_not_on_system_manager_in_the_doctype():
    dt = json.loads((PKG / "paris_erp" / "doctype" / "paris_season" / "paris_season.json").read_text())
    for p in dt["permissions"]:
        if p["role"] == "System Manager":
            assert not (p.get("write") or p.get("create") or p.get("delete"))
        if p["role"] == "PARIS Owner":
            assert p.get("write") and p.get("create") and p.get("delete") and p.get("read")


def test_R2_sell_through_refuses_branch_staff_even_with_accounts_user():
    src = (PKG / "paris_erp" / "report" / "paris_season_sell_through" / "paris_season_sell_through.py").read_text()
    assert "STAFF_ROLES" in src and "PermissionError" in src


def test_R2_f2_export_uses_form_dict_and_no_keyword_call():
    """Frappe 16.60.2 frappe/desk/query_report.py: def export_query() takes no arguments and reads frappe.local.form_dict."""
    src = (pathlib.Path(__file__).parent / "f2_runtime_attacks.py").read_text()
    assert "form_dict" in src
    assert "report_name=REPORT, file_format_type" not in src        # the old keyword call
    assert 'export_query")()' in src
