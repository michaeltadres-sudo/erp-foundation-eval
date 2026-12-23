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
