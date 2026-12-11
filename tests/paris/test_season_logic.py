"""F1 SEASONS (D-076, owner decision D-079). Pure-Python tests on paris_erp/season_logic.py (no Frappe):
  python3 -m pytest -v tests/paris/test_season_logic.py
plus static checks of the wiring (fixtures, doctype permissions, hooks, report) read from the files.
Written first; they fail until season_logic.py and the wiring exist."""
import json
import pathlib
import sys

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import season_logic as S  # noqa: E402


# ---- names: 'Summer YYYY' / 'Winter YYYY' (D-079)
def test_name_parse_ok():
    assert S.parse_name("Summer 2027") == ("Summer", 2027)
    assert S.parse_name("Winter 2027") == ("Winter", 2027)


@pytest.mark.parametrize("bad", ["", None, "summer 2027", "Summer2027", "Summer 27", "Autumn 2027", "Summer 2027 ", "Winter 20277", "صيفي 2027", "Summer 1999"])
def test_name_parse_rejects(bad):
    with pytest.raises(ValueError):
        S.parse_name(bad)


def test_name_built_from_type_and_year():
    assert S.make_name("Summer", 2027) == "Summer 2027"
    assert S.make_name("Winter", 2028) == "Winter 2028"
    with pytest.raises(ValueError):
        S.make_name("Spring", 2027)


def test_arabic_label():
    assert S.arabic_label("Summer 2027") == "صيفي 2027"
    assert S.arabic_label("Winter 2027") == "شتوي 2027"


def test_master_consistency():
    S.check_master("Summer 2027", "Summer", 2027, "2027-04-01", "2027-09-30")
    for args in (("Summer 2027", "Winter", 2027, "2027-04-01", "2027-09-30"),       # type differs from the name
                 ("Summer 2027", "Summer", 2028, "2027-04-01", "2027-09-30"),       # year differs from the name
                 ("Summer 2027", "Summer", 2027, "2027-10-01", "2027-09-30"),       # end before start
                 ("Summer 2027", "Summer", 2027, None, "2027-09-30")):              # dates are required
        with pytest.raises(ValueError):
            S.check_master(*args)


def test_winter_may_cross_new_year():
    S.check_master("Winter 2027", "Winter", 2027, "2027-10-01", "2028-03-31")


# ---- purchase lines: default from item, mandatory (D-079)
def test_default_from_item_only_when_empty():
    rows = [{"item_code": "A", "paris_season": None}, {"item_code": "B", "paris_season": "Winter 2027"}, {"item_code": "C", "paris_season": ""}]
    items = {"A": "Summer 2027", "B": "Summer 2027", "C": None}
    out = S.apply_defaults(rows, items)
    assert [r["paris_season"] for r in rows] == ["Summer 2027", "Winter 2027", ""] or [r["paris_season"] for r in rows] == ["Summer 2027", "Winter 2027", None]
    assert out == 1          # one line was filled; the typed value of B is kept (the buyer may change it)


def test_missing_season_lines_reported_by_row():
    rows = [{"idx": 1, "item_code": "A", "paris_season": "Summer 2027"}, {"idx": 2, "item_code": "B", "paris_season": None}, {"idx": 3, "item_code": "C", "paris_season": "  "}]
    assert S.missing_rows(rows) == [2, 3]


def test_required_by_default_and_owner_can_switch_off():
    assert S.is_required(None) is True           # no setting value stored: mandatory (D-079)
    assert S.is_required(1) is True
    assert S.is_required(0) is False


def test_check_lines_blocks_when_required():
    rows = [{"idx": 1, "item_code": "A", "paris_season": None}]
    with pytest.raises(ValueError) as e:
        S.check_lines(rows, required=True)
    assert "1" in str(e.value)
    S.check_lines(rows, required=False)
    S.check_lines([{"idx": 1, "item_code": "A", "paris_season": "Winter 2027"}], required=True)


def test_check_lines_ignores_rows_without_item():
    S.check_lines([{"idx": 1, "item_code": None, "paris_season": None}], required=True)


# ---- sell-through
def test_sell_through_percent():
    assert S.sell_through(30, 70) == 30.0        # sold 30, still on hand 70: 30 of 100 received/available
    assert S.sell_through(0, 0) == 0.0
    assert S.sell_through(10, 0) == 100.0


def test_report_rows_group_by_season_and_item_group():
    sales = [{"season": "Summer 2027", "item_group": "Shirts", "qty": 5, "amount": 100.0}, {"season": "Summer 2027", "item_group": "Shirts", "qty": 3, "amount": 60.0},
             {"season": "Winter 2027", "item_group": "Coats", "qty": 1, "amount": 90.0}]
    stock = [{"season": "Summer 2027", "item_group": "Shirts", "qty": 12}, {"season": None, "item_group": "Shirts", "qty": 4}]
    rows = S.build_report(sales, stock)
    by = {(r["season"], r["item_group"]): r for r in rows}
    assert by[("Summer 2027", "Shirts")]["sold_qty"] == 8 and by[("Summer 2027", "Shirts")]["sales_amount"] == 160.0
    assert by[("Summer 2027", "Shirts")]["stock_qty"] == 12
    assert by[("Summer 2027", "Shirts")]["sell_through_pct"] == 40.0
    assert by[("Winter 2027", "Coats")]["stock_qty"] == 0
    assert by[(S.NO_SEASON, "Shirts")]["stock_qty"] == 4        # items with no season are shown, not dropped
    assert "cost" not in " ".join(next(iter(rows)).keys()).lower()


def test_report_columns_have_no_cost_for_users_without_pur_view():
    assert not [c for c in S.columns(False) if "cost" in c["fieldname"] or "value" in c["fieldname"]]
    assert any(c["fieldname"] == "stock_value" for c in S.columns(True))


# ---- wiring read from the files
def test_custom_fields_on_item_and_purchase_lines():
    d = {x["dt"]: x for x in json.loads((PKG / "fixtures" / "custom_field.json").read_text()) if x["fieldname"] == "paris_season"}
    assert set(d) == {"Item", "Purchase Invoice Item", "Purchase Receipt Item"}
    for x in d.values():
        assert x["fieldtype"] == "Link" and x["options"] == "PARIS Season" and x["module"] == "PARIS ERP"
    assert d["Item"]["reqd"] == 0 and d["Purchase Invoice Item"]["reqd"] == 0     # mandatory by the validation (owner can switch it), not by the schema
    assert d["Purchase Invoice Item"].get("allow_on_submit", 0) == 0 and d["Purchase Receipt Item"].get("allow_on_submit", 0) == 0


def test_season_doctype_permissions_branch_staff_cannot_edit():
    dt = json.loads((PKG / "paris_erp" / "doctype" / "paris_season" / "paris_season.json").read_text())
    assert dt["name"] == "PARIS Season"
    names = {f["fieldname"] for f in dt["fields"]}
    assert {"season_name", "season_type", "year", "start_date", "end_date"} <= names
    writers = {p["role"] for p in dt["permissions"] if p.get("write") or p.get("create") or p.get("delete")}
    assert not writers & {"PARIS Cashier", "PARIS Branch Manager", "Sales User", "Sales Manager", "Stock User", "Purchase User"}
    # RF2r1r2 / first real run (D-093): a doc-less has_permission check never runs the hooks, so a branch manager who also holds System Manager could create/edit/delete seasons.
    # Old assertion `"System Manager" in writers` changed: write now sits on PARIS Owner (the owner; Administrator bypasses), System Manager only reads. Staff refusal is not weakened, it is stricter.
    assert "System Manager" not in writers and "PARIS Owner" in writers
    assert any(p["role"] == "PARIS Cashier" and p.get("read") for p in dt["permissions"])       # a cashier reads the season of a tag, never edits it


def test_item_season_edit_is_not_a_branch_right():
    """Item.paris_season is a field of Item: branch staff have no Item write (permission matrix); the doctype hook refuses a changed season for them anyway."""
    src = (PKG / "season.py").read_text()
    assert "STAFF_ROLES" in src and "def guard_item_season" in src


def test_hooks_wired():
    h = (PKG / "hooks.py").read_text()
    for dt in ("Purchase Invoice", "Purchase Receipt"):
        assert f'"{dt}"' in h
    assert "paris_erp.season.validate_purchase_lines" in h and "paris_erp.season.before_submit_purchase_lines" in h
    assert "paris_erp.season.guard_item_season" in h
    assert "PARIS Season" in h          # branch staff cannot write: has_permission / write guard


def test_season_has_no_cost_field_and_report_hides_cost():
    rep = PKG / "paris_erp" / "report" / "paris_season_sell_through" / "paris_season_sell_through.py"
    src = rep.read_text()
    assert "sees_cost" in src and "season_logic" in src
    dt = (PKG / "paris_erp" / "doctype" / "paris_season" / "paris_season.json").read_text().lower()
    assert "rate" not in dt and "cost" not in dt
    rj = json.loads(rep.with_suffix(".json").read_text())
    roles = {r["role"] for r in rj["roles"]}
    assert not roles & {"PARIS Cashier", "PARIS Branch Manager", "Sales User", "Stock User"}
