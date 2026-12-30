"""TEAM-1 build step 7 (design 2.4): the purchasing manager's PU2 (an open supplier price rise, the supplier alerts' own Price Change /
Landed Cost rows; cost, the owner's) and PU3 (a return still waiting for its credit note, the supplier alerts' Awaiting Credit Note rows);
the accounts manager's FI9 (from the 5th, last month not closed, the month close's own lock); the staff manager's HR1 (weekly: a branch
under 85 % attendance this month, the attendance sheet's own rate). Runtime: tests/paris/team_runtime_attacks.py."""
import datetime
import importlib.util
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"
CH = (APP / "team_checks.py").read_text(encoding="utf-8")


def L():
    spec = importlib.util.spec_from_file_location("team_logic", APP / "team_logic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fn(src, name):
    s = src[src.index(f"def {name}("):]
    return s[:s.index("\n\n\n")] if "\n\n\n" in s else s


def test_the_managers():
    t = L()
    by = {m["id"]: m["checks"] for m in t.MANAGERS}
    # D-072: step 8 puts PU1 first in purchasing and adds ST2 (weekly); step 7's own checks stay
    assert by["purchasing"][1:] == ("PU2", "PU3", "PU4") and tuple(c for c in by["accounts"] if c != "FI7") == ("FI1", "FI2", "FI3", "FI4", "FI6", "FI9") and by["staff"] == ("HR1",)
    assert "staff" not in t.LEARNING_MANAGERS and t.WEEKLY - {"ST2", "FI7"} == {"ST3", "HR1"}      # review 7: pinned whole (test_team_step8 pins the set with ST2)
    for c in ("PU2", "PU3", "FI9", "HR1"):
        assert f'"{c}": {c.lower()}' in CH and f'"{c}":' in CH.split("NEEDS =")[1]


def test_attendance_rule():
    t = L()
    assert t.attendance_severity(None) is None and t.attendance_severity(85) is None and t.attendance_severity(84.9) == "Medium"
    assert t.attendance_severity(0) == "Medium"
    assert t.attendance_window(datetime.date(2026, 12, 1)) is None and t.attendance_window(datetime.date(2026, 12, 3)) is None
    assert t.attendance_window(datetime.date(2026, 12, 4)) == (datetime.date(2026, 12, 1), datetime.date(2026, 12, 3))


def test_month_close_rule():
    # review 7 #1: every month due since the switch-on, not only last month, so an older open month keeps its card (and on the 1st to 4th
    # the month before last stays due): a month the owner never closed never drops off as "solved"
    t = L()
    d = datetime.date
    assert t.months_to_close(d(2026, 12, 4), d(2026, 11, 20)) == ["2026-10"]
    assert t.months_to_close(d(2026, 12, 5), d(2026, 11, 20)) == ["2026-10", "2026-11"]
    assert t.months_to_close(d(2026, 12, 5), d(2026, 12, 2)) == ["2026-11"]
    assert t.months_to_close(d(2026, 12, 4), d(2026, 12, 2)) == []
    assert t.months_to_close(d(2027, 1, 30), d(2026, 12, 10)) == ["2026-11", "2026-12"]
    assert len(t.months_to_close(d(2027, 6, 30), None)) == 12 and t.months_to_close(d(2027, 6, 30), None)[-1] == "2027-05"
    assert t.months_to_close(d(2027, 6, 30), d(2020, 1, 1))[0] == "2026-06"          # at most 12 months back
    assert not hasattr(t, "month_to_close")


def test_review_7_nothing_closes_as_solved_by_the_calendar():
    hr1 = _fn(CH, "hr1")
    assert "_done([], complete=False)" in hr1                                 # #2: the month's first days close nothing
    assert '"ended"' in hr1 and "L.card_key(" in hr1 and "L.prev_month(" in hr1  # #2: last month's card closes as ended, not solved
    PY = (APP / "team.py").read_text(encoding="utf-8")
    cg = _fn(PY, "_close_gone")
    assert 'res.get("ended")' in cg and "خلص الشهر" in cg
    fi9 = _fn(CH, "fi9")
    assert "L.months_to_close(" in fi9 and 'ctx.get("started_on")' in fi9
    t = L()
    assert t.prev_month("2027-01") == "2026-12" and t.prev_month("2026-12") == "2026-11"


def test_review_7_the_smaller_ones():
    pu2 = _fn(CH, "pu2")
    assert '"charges"' in pu2 and "difference_percent" in pu2 and "r.basis" in pu2 and "is None" in pu2      # #3: no empty item, no 0 %
    pu3 = _fn(CH, "pu3")
    assert 'r.name, "", "Medium"' in pu3                                    # #5: one alert, one card
    hr1 = _fn(CH, "hr1")
    assert '"relieving_date"' in hr1 and 'ctx["companies"]' in hr1.split("for b, rate")[1]                  # #4: who left this month; warehouse company


def test_each_from_its_screens_source():
    pu2 = _fn(CH, "pu2")
    assert '"PARIS Supplier Alert"' in pu2 and '"Open"' in pu2 and '"Price Change", "Landed Cost"' in pu2 and '"difference": [">", 0]' in pu2
    pu3 = _fn(CH, "pu3")
    assert '"Awaiting Credit Note"' in pu3 and "remaining" in pu3 and "return_receipt" in pu3
    for f in (pu2, pu3):
        assert 'ctx["companies"]' in f and "limit_page_length=500" in f and "complete=len(rows) < 500" in f    # a cut list is incomplete
    fi9 = _fn(CH, "fi9")
    assert "MC.is_locked(" in fi9 and '"S"' in fi9
    hr1 = _fn(CH, "hr1")
    assert "AT.branch_month_rates(" in hr1 and "L.attendance_window(" in hr1 and "L.attendance_severity(" in hr1
    assert '"Active"' in hr1 and "paris_branch" in hr1 and 'ctx["companies"]' in hr1


def test_no_name_of_a_person_on_these_cards():
    for n in ("pu2", "pu3", "fi9", "hr1"):
        f = _fn(CH, n)
        assert "people=" not in f and "employee_name" not in f
