"""TEAM-1 T6 step 1 (D-139, design 2.4): sales SA1, staff HR1 and HR2, risk RI4 and RI6. Pure rules, tests first."""
import datetime as dt
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
sys.path.insert(0, str(ROOT.parent))
from paris_erp import team_logic as L  # noqa: E402


def test_sa1_same_weekdays_of_the_four_weeks_before():
    assert L.same_weekdays(dt.date(2026, 12, 22), 4) == [dt.date(2026, 12, 15), dt.date(2026, 12, 8), dt.date(2026, 12, 1), dt.date(2026, 11, 24)]


def test_sa1_limits():
    assert L.sales_drop(1199, [3000, 3000, 3000, None]) == ("High", 3000.0, 60.0)            # under 40%
    assert L.sales_drop(1200, [3000, 3000, 3000])[0] == "Medium"                              # 40% exactly: Medium
    assert L.sales_drop(1799, [3000, 3000, 3000])[0] == "Medium"
    assert L.sales_drop(1800, [3000, 3000, 3000]) is None                                     # 60% exactly: fine
    assert L.sales_drop(100, [3000, 3000, None, None]) is None                                # fewer than 3 past days
    assert L.sales_drop(100, [1999, 1999, 1999]) is None                                      # average under 2,000


def test_sa1_headline():
    h = L.sales_drop_headline(1199, 3000, 60.0)
    assert "1,199" in h and "60%" in h


def test_hr1_attendance_under_85():
    assert L.attendance_low(84.9) == "Medium" and L.attendance_low(85) is None and L.attendance_low(None) is None
    assert "84.9%" in L.attendance_headline(84.9)


def test_hr2_from_day_three_and_daily():
    assert L.CHECKS["HR2"]["when"] == "D"
    assert L.targets_missing(dt.date(2026, 12, 2), 4) is None and L.targets_missing(dt.date(2026, 12, 3), 4) == "Low"
    assert L.targets_missing(dt.date(2026, 12, 20), 0) is None


def test_ri4_and_ri6_headlines_and_counts():
    assert "3" in L.sync_headline(3)
    rows = [{"event": "pos_exception"}, {"event": "backoffice_discount_refused"}, {"event": "permission_refused"}, {"event": "login"},
            {"event": "limit_change"}]
    assert L.exception_counts(rows, {"pos_exception", "limit_change", "backoffice_discount_refused"}) == (2, 2)
    assert L.exceptions_headline(2, 2) == "امبارح 2 استثناء و2 محاولة اترفضت"
    assert L.exceptions_headline(0, 1) == "امبارح محاولة واحدة اترفضت"


def test_piece_six_checks_are_built_up_to_piece_six():
    assert {"SA1", "HR1", "HR2", "RI4", "RI6"} <= set(L.built_checks(6))


# ---------------------------------------------------------------- review fixes (23 Dec)
def test_ri6_leaves_out_routine_events_and_the_owners_own_rows():
    labels = {"pos_exception", "exchange", "stepup_verified", "privileged_login", "credential_self", "return_approval_used", "limit_change"}
    rows = [{"event": "pos_exception", "employee": "a@x"}, {"event": "exchange", "employee": "a@x"}, {"event": "stepup_verified", "employee": "o@x"},
            {"event": "limit_change", "employee": "o@x"}, {"event": "permission_refused", "employee": "b@x"},
            {"event": "privileged_login", "employee": "a@x"}, {"event": "credential_self", "employee": "a@x"}, {"event": "return_approval_used", "employee": "a@x"}]
    assert L.exception_counts(rows, labels, owner="o@x") == (1, 1)
    assert {"exchange", "stepup_verified", "privileged_login", "credential_self", "return_approval_used"} <= set(L.RI6_ROUTINE)


def test_t6_headlines_name_their_figures():
    assert L.sync_headline(3) == "3 مشكلة مزامنة مفتوحة على الكاشير ده بعد ما النت رجع"
    assert L.targets_headline(4) == "4 بياع من غير هدف الشهر ده"
    assert L.attendance_headline(84.9) == "حضور الفرع الشهر ده 84.9%"


def test_t6_routes_are_fixed_paths():
    assert L.route("daily_report") == "/desk/paris-daily-report" and L.route("attendance") == "/desk/paris-attendance"
    assert L.route("sales_targets") == "/app/paris-sales-target" and L.route("sync_issues") == "/app/paris-sync-issue"
    assert L.route("exceptions") == "/app/paris-exceptions-digest"


# ---------------------------------------------------------------- step 2: SA2, RI3 and «one problem, one card»
def test_sa2_discount_share_of_the_list_value():
    assert L.discount_share(150, 850) == 15.0 and L.discount_share(0, 0) == 0.0
    assert L.discount_flag(353, 2000) == "Medium"                 # 15.0% of 2,353 with sales of 2,000
    assert L.discount_flag(352, 2000) is None                     # 14.97%
    assert L.discount_flag(900, 1999) is None                     # sales under 2,000
    assert "15%" in L.discount_headline(15.0, 353)


def test_ri3_single_return_and_the_day():
    assert L.return_single(999.99) is None and L.return_single(1000) == "High"
    assert L.return_day(4, 199, 1000) is None
    assert L.return_day(5, 10, 1000) == "Medium"                  # 5 returns
    assert L.return_day(1, 200, 1000) == "Medium"                 # 20% of sales
    assert L.return_day(1, 199.99, 1000) is None
    assert "1,000" in L.return_single_headline(1000) and "5" in L.return_day_headline(5, 300, 30.0)


def test_ownership_order():
    ids = ["EX1", "RI1", "SA2", "RI3", "FI2", "FI1", "ST1", "ST2"]
    got = L.ownership_order(ids)
    assert got[:7] == ["ST1", "FI1", "FI2", "RI3", "SA2", "RI1", "EX1"] and got[7:] == ["ST2"]


def test_ri1_held_by_an_owner_card_never_by_a_lower_one():
    # D-072: replaces the first «covered» test of this piece after its review (findings are added to the holding card; narrower rules)
    docs = {("Sales Invoice", "A"): ("C-RI3", "High"), ("POS Closing Entry", "C"): ("C-FI1", "Medium"), ("Sales Invoice", "R"): ("C-RI3D", "Medium")}
    keys = {("SA2", "WH|2026-12-22"): ("C-SA2", "Medium"), ("RI3", "day|WH|2026-12-22"): ("C-RI3D", "Medium")}
    H = L.holder_of
    assert H("high_discount", "WH", "2026-12-22", [("Sales Invoice", "Z")], "Medium", docs, keys) == "C-SA2"
    assert H("high_discount", "WH2", "2026-12-22", [("Sales Invoice", "Z")], "Medium", docs, keys) is None
    assert H("many_cancels", "WH", "2026-12-22", [("Sales Invoice", "Z")], "Medium", docs, keys) is None        # cancels are not RI3's
    assert H("return_no_original", "WH2", "2026-12-22", [("Sales Invoice", "A")], "High", docs, keys) == "C-RI3"
    assert H("return_no_original", "WH2", "2026-12-22", [("Sales Invoice", "R")], "High", docs, keys) is None   # a Medium card never holds a High one
    assert H("return_no_original", "WH2", "2026-12-22", [("Sales Invoice", "A"), ("Sales Invoice", "B")], "Medium", docs, keys) is None
    assert H("cash_diff_repeat", "WH2", "2026-12-22", [("POS Closing Entry", "C")], "Medium", docs, keys) == "C-FI1"
    assert H("price_edited", "WH2", "2026-12-22", [], "High", docs, keys) is None


# ---------------------------------------------------------------- step 3: the staff view (design 2.7)
def test_staff_sources_exclude_owner_only_cost_and_learning_checks():
    for cid, src in L.STAFF_SOURCE.items():
        m = L.CHECKS[cid]
        assert not m["owner_only"] and not m["learning"], cid
        assert src is None or (isinstance(src, tuple) and len(src) == 2), cid
    for cid in ("EX1", "FI5", "FI7", "FI9", "PU2", "PU5", "RI2", "RI5", "RI6", "SG1", "SG2", "CU2", "MK1"):
        assert cid not in L.STAFF_SOURCE, cid
    assert L.STAFF_SOURCE["ST6"] == ("damaged", "DMG-VIEW") and L.STAFF_SOURCE["ST4"] is None


def test_staff_may_see_only_a_branch_card_not_about_them_and_not_cost():
    ok = {"check_id": "ST4", "branch": "A", "is_cost": 0}
    assert L.staff_may_see(ok, "m@x", ["A"], people=[])
    assert not L.staff_may_see(dict(ok, branch=None), "m@x", ["A"], people=[])           # chain-wide
    assert not L.staff_may_see(dict(ok, branch="B"), "m@x", ["A"], people=[])            # another branch
    assert not L.staff_may_see(dict(ok, is_cost=1), "m@x", ["A"], people=[])             # its existence reveals cost
    assert not L.staff_may_see(ok, "m@x", ["A"], people=["m@x"])                          # about him
    assert not L.staff_may_see(dict(ok, check_id="FI5"), "m@x", ["A"], people=[])        # owner only


def test_the_staff_card_holds_no_cost_figure_and_no_people():
    row = {"name": "C1", "check_id": "ST6", "manager": "stock", "branch": "A", "severity": "Medium", "headline": "h", "state": "new",
           "figures": '[{"label": "قطع", "value": 3, "cost": false}, {"label": "القيمة", "value": 900, "cost": true}]',
           "evidence": '[{"doctype": "PARIS Damaged Lot", "name": "L1"}]', "route": "damaged", "amount": 900, "quantity": 3}
    out = L.staff_card(row)
    assert [f["label"] for f in out["figures"]] == ["قطع"] and "people" not in out and "amount" not in out
    assert out["route"] == "/desk/paris-damaged" and out["evidence"] == [{"doctype": "PARIS Damaged Lot", "name": "L1"}]


def test_staff_review_fixes():
    ok = {"check_id": "ST4", "branch": "A", "is_cost": 0}
    assert not L.staff_may_see(ok, "MgrB@x.com", ["A"], people=["mgrb@x.com "])          # a person id compared without case or spaces
    row = {"name": "C1", "check_id": "FI1", "branch": "A", "figures": "[]", "route": "closings",
           "evidence": '[{"doctype": "POS Closing Entry", "name": "P1"}, {"doctype": "PARIS Anomaly", "name": "AN1"}]'}
    assert L.staff_card(row)["evidence"] == [{"doctype": "POS Closing Entry", "name": "P1"}]   # a held anomaly is RI1's (ANM-VIEW), not FI1's
    assert L.staff_card(dict(row, check_id="RI1"))["evidence"][-1]["doctype"] == "PARIS Anomaly"
    docs = {("POS Closing Entry", "C"): ("C-FI1", "Medium", 0)}
    assert L.holder_of("cash_diff_repeat", "W", "2026-12-22", [("POS Closing Entry", "C")], "Medium", docs, {}, is_cost=True) is None
    assert L.holder_of("cash_diff_repeat", "W", "2026-12-22", [("POS Closing Entry", "C")], "Medium", docs, {}) == "C-FI1"
    assert L.STAFF_STOCK == ("ST1", "ST2", "ST3", "ST4", "ST5", "ST6")
