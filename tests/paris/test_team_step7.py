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
    assert by["purchasing"] == ("PU2", "PU3", "PU4") and by["accounts"][-1] == "FI9" and by["staff"] == ("HR1",)
    assert "staff" not in t.LEARNING_MANAGERS and "HR1" in t.WEEKLY and "FI9" not in t.WEEKLY
    for c in ("PU2", "PU3", "FI9", "HR1"):
        assert f'"{c}": {c.lower()}' in CH and f'"{c}":' in CH.split("NEEDS =")[1]


def test_attendance_rule():
    t = L()
    assert t.attendance_severity(None) is None and t.attendance_severity(85) is None and t.attendance_severity(84.9) == "Medium"
    assert t.attendance_severity(0) == "Medium"
    assert t.attendance_window(datetime.date(2026, 12, 1)) is None and t.attendance_window(datetime.date(2026, 12, 3)) is None
    assert t.attendance_window(datetime.date(2026, 12, 4)) == (datetime.date(2026, 12, 1), datetime.date(2026, 12, 3))


def test_month_close_rule():
    t = L()
    assert t.month_to_close(datetime.date(2026, 12, 4)) is None
    assert t.month_to_close(datetime.date(2026, 12, 5)) == "2026-11"
    assert t.month_to_close(datetime.date(2027, 1, 30)) == "2026-12"


def test_each_from_its_screens_source():
    pu2 = _fn(CH, "pu2")
    assert '"PARIS Supplier Alert"' in pu2 and '"Open"' in pu2 and '"Price Change", "Landed Cost"' in pu2 and '"difference": [">", 0]' in pu2
    pu3 = _fn(CH, "pu3")
    assert '"Awaiting Credit Note"' in pu3 and "remaining" in pu3 and "return_receipt" in pu3
    for f in (pu2, pu3):
        assert 'ctx["companies"]' in f and "limit_page_length=500" in f and "complete=len(rows) < 500" in f    # a cut list is incomplete
    fi9 = _fn(CH, "fi9")
    assert "MC.is_locked(" in fi9 and "L.month_to_close(" in fi9 and '"S"' in fi9
    hr1 = _fn(CH, "hr1")
    assert "AT.branch_month_rates(" in hr1 and "L.attendance_window(" in hr1 and "L.attendance_severity(" in hr1
    assert '"Active"' in hr1 and "paris_branch" in hr1 and 'ctx["companies"]' in hr1


def test_no_name_of_a_person_on_these_cards():
    for n in ("pu2", "pu3", "fi9", "hr1"):
        f = _fn(CH, n)
        assert "people=" not in f and "employee_name" not in f
