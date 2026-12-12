"""F22 (D-085) automatic purchase order suggestions: the pure rules (paris_erp/auto_po_logic.py, no Frappe) and the static wiring.
Written before the code (tests first). Covers: the owner's settings (defaults, ranges, owner day, supplier lead times, a damaged row), plain-text
arguments, size / colour, net sales over N weeks (returns, POS invoices not yet consolidated), the suggested quantity (velocity x (lead time +
cover), min / max from the item's reorder rows, stock + in transit + open purchase orders subtracted, whole pieces), the season (ended, ends before
the goods arrive, horizon capped at the season end), dead stock excluded (own rule and F19's list), the reorder point (the daily "when needed"
check), which run happens today (owner day = weekly, other days = daily check when on), the draft plan per supplier (weekly: every line; daily:
only the lines at the reorder point; no supplier = no draft), the view (no cost for a non-cost reader), the branch rows of a branch-scoped
person, the Excel table (Arabic, cost columns for cost readers only), the owner message (no figure) and the mark rule of a PARIS draft."""
import datetime as dt
import json
import pathlib
import sys

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))

from paris_erp import auto_po_logic as L  # noqa: E402

TODAY = dt.date(2026, 12, 16)      # a Wednesday
CFG = L.norm_settings({})


def d(n):
    return TODAY - dt.timedelta(days=n)


def facts(**kw):
    f = {"item_code": "X-S", "model": "X", "item_name": "X S", "size": "S", "colour": "Red", "supplier": "SA", "item_lead_days": 0,
         "season": None, "season_start": None, "season_end": None, "min_qty": 0, "max_qty": None, "sold": 0, "last_sale": None,
         "on_hand": 0, "in_transit": 0, "on_order": 0, "rate": 40}
    f.update(kw)
    return f


# ---------------------------------------------------------------- settings
def test_defaults():
    assert CFG["apo_velocity_weeks"] == 4 and CFG["apo_cover_weeks"] == 1 and CFG["apo_default_lead_days"] == 7
    assert CFG["apo_dead_days"] == 60 and CFG["apo_daily_check"] == 1 and CFG["apo_weekday"] == "Wednesday"
    assert CFG["apo_supplier_lead_days"] == {} and CFG["apo_receive_warehouse"] is None


def test_blank_is_default_not_zero():
    c = L.norm_settings({"apo_velocity_weeks": "", "apo_cover_weeks": None, "apo_weekday": " "})
    assert c["apo_velocity_weeks"] == 4 and c["apo_cover_weeks"] == 1 and c["apo_weekday"] == "Wednesday"


@pytest.mark.parametrize("field,value", [("apo_velocity_weeks", 0), ("apo_velocity_weeks", 27), ("apo_cover_weeks", 13),
                                         ("apo_default_lead_days", -1), ("apo_default_lead_days", 121), ("apo_dead_days", 13),
                                         ("apo_daily_check", 2), ("apo_velocity_weeks", 2.5), ("apo_cover_weeks", "abc")])
def test_ranges(field, value):
    with pytest.raises(ValueError):
        L.norm_settings({field: value})


def test_weekday_checked():
    assert L.norm_settings({"apo_weekday": "Saturday"})["apo_weekday"] == "Saturday"
    with pytest.raises(ValueError):
        L.norm_settings({"apo_weekday": "Funday"})


def test_supplier_lead_lines():
    c = L.norm_settings({"apo_supplier_lead_days": "Supplier A | 3\r\n\nSupplier B|10\n"})
    assert c["apo_supplier_lead_days"] == {"Supplier A": 3, "Supplier B": 10}
    for bad in ("Supplier A", "Supplier A | x", "Supplier A | 200", " | 3", "A | 3\nA | 4"):
        with pytest.raises(ValueError):
            L.norm_settings({"apo_supplier_lead_days": bad})


def test_receive_warehouse_text():
    assert L.norm_settings({"apo_receive_warehouse": " Store - T "})["apo_receive_warehouse"] == "Store - T"


def test_scalar_arg():
    assert L.scalar_arg(" SA ") == "SA" and L.scalar_arg("") is None and L.scalar_arg(None) is None and L.scalar_arg(5) == "5"
    for bad in (["like", "%"], {"a": 1}, True):
        with pytest.raises(ValueError):
            L.scalar_arg(bad)


def test_size_colour():
    assert L.size_colour([("Colour", "Red"), ("مقاس", "XL")]) == ("XL", "Red")
    assert L.size_colour([]) == (None, None)


# ---------------------------------------------------------------- sales
def test_net_sales_window_returns_and_pending_pos():
    moves = [{"item_code": "A", "branch": "W1", "date": d(3), "actual_qty": -5, "voucher_type": "Sales Invoice"},
             {"item_code": "A", "branch": "W1", "date": d(2), "actual_qty": 2, "voucher_type": "Sales Invoice"},      # a customer return
             {"item_code": "A", "branch": "W2", "date": d(40), "actual_qty": -9, "voucher_type": "POS Invoice"},      # outside 4 weeks
             {"item_code": "A", "branch": "W2", "date": d(10), "actual_qty": -4, "voucher_type": "Delivery Note"},
             {"item_code": "A", "branch": "W1", "date": d(1), "actual_qty": -50, "voucher_type": "Stock Entry"},       # not a sale
             {"item_code": "B", "branch": "W1", "date": d(1), "actual_qty": 3, "voucher_type": "Sales Invoice"}]      # only a return
    pending = [{"item_code": "A", "branch": "W2", "date": d(0), "qty": 1}, {"item_code": "A", "branch": "W2", "date": d(0), "qty": -1}]
    s = L.sales(moves, pending, TODAY, 4)
    assert s["by_branch"][("A", "W1")] == 3 and s["by_branch"][("A", "W2")] == 5
    assert s["chain"]["A"] == 8 and s["chain"].get("B", 0) == 0
    assert s["last_sale"]["A"] == TODAY and s["last_sale"].get("B") is None


# ---------------------------------------------------------------- the suggestion
def test_velocity_times_lead_plus_cover():
    # 8 sold in 4 weeks = 2 / week; lead 7 + cover 7 = 14 days -> target 4; nothing on hand -> 4
    r = L.suggest(facts(sold=8, last_sale=d(2)), CFG, TODAY)
    assert r["velocity"] == 2 and r["lead_days"] == 7 and r["horizon_days"] == 14 and r["target"] == 4 and r["suggested"] == 4
    assert r["reason"] == "ORDER"


def test_stock_transit_and_open_orders_subtracted():
    r = L.suggest(facts(sold=8, last_sale=d(2), on_hand=1, in_transit=1, on_order=1), CFG, TODAY)
    assert r["available"] == 3 and r["suggested"] == 1
    r = L.suggest(facts(sold=8, last_sale=d(2), on_hand=3, on_order=2), CFG, TODAY)
    assert r["suggested"] == 0 and r["reason"] == "ENOUGH"


def test_whole_pieces_rounded_up():
    r = L.suggest(facts(sold=5, last_sale=d(2)), CFG, TODAY)      # 1.25 / week x 2 weeks = 2.5 -> 3
    assert r["target"] == 3 and r["suggested"] == 3 and isinstance(r["suggested"], int)


def test_supplier_lead_time_beats_item_and_default():
    cfg = L.norm_settings({"apo_supplier_lead_days": "SA | 21"})
    assert L.suggest(facts(sold=4, last_sale=d(2), item_lead_days=14), cfg, TODAY)["lead_days"] == 21
    assert L.suggest(facts(sold=4, last_sale=d(2), item_lead_days=14), CFG, TODAY)["lead_days"] == 14
    assert L.suggest(facts(sold=4, last_sale=d(2), supplier="SB"), cfg, TODAY)["lead_days"] == 7
    assert L.suggest(facts(sold=4, last_sale=d(2), supplier="SA"), cfg, TODAY)["target"] == 4        # 1 / week x 28 days


def test_cover_weeks_setting():
    cfg = L.norm_settings({"apo_cover_weeks": 3, "apo_default_lead_days": 0})
    assert L.suggest(facts(sold=8, last_sale=d(2)), cfg, TODAY)["target"] == 6


def test_min_and_max():
    r = L.suggest(facts(sold=0, min_qty=6, on_hand=2, last_sale=d(5)), CFG, TODAY)
    assert r["target"] == 6 and r["suggested"] == 4
    r = L.suggest(facts(sold=40, last_sale=d(1), min_qty=2, max_qty=12), CFG, TODAY)      # 10 / week x 2 = 20, capped at 12
    assert r["target"] == 12 and r["suggested"] == 12


def test_no_sales_no_min_nothing():
    r = L.suggest(facts(sold=0, on_hand=0), CFG, TODAY)
    assert r["suggested"] == 0 and r["reason"] == "ENOUGH" and not r["at_reorder_point"]


def test_season_ended_skipped():
    r = L.suggest(facts(sold=20, last_sale=d(1), season="Summer 2026", season_end=d(1)), CFG, TODAY)
    assert r["suggested"] == 0 and r["reason"] == "SEASON_ENDED"


def test_season_ends_before_arrival_skipped():
    r = L.suggest(facts(sold=20, last_sale=d(1), season="Winter 2026", season_end=TODAY + dt.timedelta(days=5)), CFG, TODAY)
    assert r["suggested"] == 0 and r["reason"] == "SEASON_ENDS_BEFORE_ARRIVAL"


def test_season_end_caps_the_horizon():
    # 7 / week, lead 7, cover 7 -> 14 days = 14; season ends in 10 days -> 10 days = 10
    r = L.suggest(facts(sold=28, last_sale=d(1), season_end=TODAY + dt.timedelta(days=10)), CFG, TODAY)
    assert r["horizon_days"] == 10 and r["target"] == 10


def test_dead_stock_excluded_own_rule():
    r = L.suggest(facts(sold=0, min_qty=5, on_hand=3, last_sale=d(61)), CFG, TODAY)
    assert r["suggested"] == 0 and r["reason"] == "DEAD"
    r = L.suggest(facts(sold=0, min_qty=5, on_hand=3, last_sale=None), CFG, TODAY)
    assert r["reason"] == "DEAD"
    r = L.suggest(facts(sold=0, min_qty=5, on_hand=3, last_sale=d(59)), CFG, TODAY)        # boundary: not dead yet
    assert r["reason"] == "ORDER" and r["suggested"] == 2
    r = L.suggest(facts(sold=0, min_qty=5, on_hand=0, last_sale=None), CFG, TODAY)         # nothing on hand: a new item, not dead
    assert r["reason"] == "ORDER" and r["suggested"] == 5


def test_dead_stock_excluded_f19_list():
    r = L.suggest(facts(sold=8, last_sale=d(1)), CFG, TODAY, dead_items={"X-S"})
    assert r["suggested"] == 0 and r["reason"] == "DEAD"


def test_reorder_point():
    # 14 / 4 weeks = 3.5 / week; lead 7 -> reorder point 4 (whole); available 4 -> at the point
    r = L.suggest(facts(sold=14, last_sale=d(1), on_hand=4), CFG, TODAY)
    assert r["reorder_point"] == 4 and r["at_reorder_point"] and r["suggested"] == 3
    r = L.suggest(facts(sold=14, last_sale=d(1), on_hand=5), CFG, TODAY)
    assert not r["at_reorder_point"] and r["suggested"] == 2
    r = L.suggest(facts(min_qty=6, on_hand=6, last_sale=d(3)), CFG, TODAY)             # the min is the point
    assert r["reorder_point"] == 6 and not r["at_reorder_point"] and r["suggested"] == 0
    r = L.suggest(facts(min_qty=6, on_hand=5, last_sale=d(3)), CFG, TODAY)
    assert r["at_reorder_point"] and r["suggested"] == 1


def test_no_supplier_flagged():
    r = L.suggest(facts(sold=8, last_sale=d(1), supplier=None), CFG, TODAY)
    assert r["suggested"] == 4 and r["no_supplier"]


def test_amount_is_qty_times_rate():
    r = L.suggest(facts(sold=8, last_sale=d(1), rate=40), CFG, TODAY)
    assert r["rate"] == 40 and r["amount"] == 160


# ---------------------------------------------------------------- runs and drafts
def test_run_kind():
    assert L.run_kind(TODAY, CFG) == "weekly"
    assert L.run_kind(TODAY + dt.timedelta(days=1), CFG) == "daily"
    assert L.run_kind(TODAY + dt.timedelta(days=1), L.norm_settings({"apo_daily_check": 0})) is None
    assert L.run_kind(TODAY + dt.timedelta(days=3), L.norm_settings({"apo_weekday": "Saturday"})) == "weekly"


def test_draft_plan_weekly_and_daily():
    lines = [L.suggest(facts(item_code="A", sold=14, last_sale=d(1), on_hand=4), CFG, TODAY),                 # at the point, 3
             L.suggest(facts(item_code="B", sold=14, last_sale=d(1), on_hand=5), CFG, TODAY),                 # not at the point, 2
             L.suggest(facts(item_code="C", sold=8, last_sale=d(1), supplier="SB", on_hand=4), CFG, TODAY),   # enough
             L.suggest(facts(item_code="D", sold=8, last_sale=d(1), supplier=None), CFG, TODAY)]             # no supplier
    weekly = L.draft_plan(lines, "weekly")
    assert sorted(weekly) == ["SA"] and [x["item_code"] for x in weekly["SA"]] == ["A", "B"]
    daily = L.draft_plan(lines, "daily")
    assert sorted(daily) == ["SA"] and [x["item_code"] for x in daily["SA"]] == ["A"]
    assert L.draft_plan(lines, "manual") == weekly
    with pytest.raises(ValueError):
        L.draft_plan(lines, "other")


# ---------------------------------------------------------------- views
def test_view_without_cost():
    r = L.suggest(facts(sold=8, last_sale=d(1)), CFG, TODAY)
    v = L.view_lines([r], cost=False)[0]
    assert "rate" not in v and "amount" not in v and v["suggested"] == 4
    assert L.view_lines([r], cost=True)[0]["amount"] == 160


def test_branch_rows():
    rows = L.branch_rows([{"item_code": "A", "model": "M", "size": "S", "colour": None, "branch": "W1", "sold": 8, "on_hand": 1},
                          {"item_code": "B", "model": "M", "size": "M", "colour": None, "branch": "W1", "sold": 0, "on_hand": 3}], CFG)
    assert len(rows) == 1 and rows[0]["item_code"] == "A" and rows[0]["velocity"] == 2 and rows[0]["need"] == 1
    for k in ("rate", "amount", "suggested", "on_order", "in_transit", "supplier"):
        assert k not in rows[0]


def test_excel_table_arabic_and_cost():
    r = L.suggest(facts(sold=8, last_sale=d(1)), CFG, TODAY)
    title, header, rows, total = L.excel_table("SA", [r], cost=False, day=TODAY, cfg=CFG)
    assert "SA" in title[0] and "مسودة" in " ".join(title) and "الكمية المقترحة" in header
    assert not any("سعر" in h or "قيمة" in h for h in header) and rows[0][header.index("الكمية المقترحة")] == 4
    assert total[header.index("الكمية المقترحة")] == 4
    title, header, rows, total = L.excel_table("SA", [r], cost=True, day=TODAY, cfg=CFG)
    assert rows[0][header.index("السعر")] == 40 and total[header.index("القيمة")] == 160


def test_owner_message_has_no_figure():
    m = L.owner_message("daily", TODAY)
    assert str(TODAY) in m and "مسود" in m
    assert not any(ch.isdigit() for ch in m.replace(str(TODAY), ""))


def test_mark_rule():
    assert L.mark_problem(is_new=True, sanctioned=True, mark="weekly:x", db_mark=None, amended_mark=None) is None
    assert L.mark_problem(is_new=True, sanctioned=False, mark="weekly:x", db_mark=None, amended_mark=None) == "APO_MARK"
    assert L.mark_problem(is_new=True, sanctioned=False, mark="weekly:x", db_mark=None, amended_mark="weekly:x") is None      # an amendment
    assert L.mark_problem(is_new=True, sanctioned=False, mark=None, db_mark=None, amended_mark=None) is None
    assert L.mark_problem(is_new=True, sanctioned=False, mark=None, db_mark=None, amended_mark="weekly:x") == "APO_MARK"      # amendment drops it
    assert L.mark_problem(is_new=False, sanctioned=False, mark="weekly:x", db_mark="weekly:x", amended_mark=None) is None      # an edit
    assert L.mark_problem(is_new=False, sanctioned=False, mark=None, db_mark="weekly:x", amended_mark=None) == "APO_MARK"      # cleared
    assert L.mark_problem(is_new=False, sanctioned=False, mark="weekly:x", db_mark=None, amended_mark=None) == "APO_MARK"      # added


# ---------------------------------------------------------------- wiring (read from the files)
def test_wiring_hooks():
    src = (PKG / "hooks.py").read_text()
    assert "paris_erp.auto_po.scheduled_daily" in src
    assert "paris_erp.auto_po.validate_purchase_order" in src and "paris_erp.auto_po.before_submit_purchase_order" in src
    assert "paris_erp.auto_po.validate_settings" in src and "paris_erp.permission_rules.flush_asks" in src


def test_wiring_custom_field():
    cf = {x["name"]: x for x in json.loads((PKG / "fixtures" / "custom_field.json").read_text())}
    f = cf["Purchase Order-paris_auto_po"]
    assert f["read_only"] == 1 and f["no_copy"] == 1 and f["allow_on_submit"] == 0 and f["module"] == "PARIS ERP"


def test_wiring_settings_owner_level():
    s = json.loads((PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text())
    fields = {f["fieldname"]: f for f in s["fields"]}
    for k in list(L.DEFAULTS) + list(L.TEXT_FIELDS):
        assert fields[k]["permlevel"] == 1, k
        assert k in s["field_order"]
    assert fields["apo_weekday"]["default"] == "Wednesday"


def test_wiring_install_defaults():
    assert "auto_po_logic" in (PKG / "install.py").read_text()


def test_wiring_permission_rules_present():
    assert (PKG / "permission_rules.py").exists()
    assert (PKG / "paris_erp" / "doctype" / "paris_permission_rule" / "paris_permission_rule.json").exists()
