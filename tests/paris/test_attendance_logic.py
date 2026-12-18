"""F32 (D-086) staff attendance from the phone: the pure rules (apps/paris_erp/paris_erp/attendance_logic.py), no Frappe needed.
Branch verification (Wi-Fi / IP range, GPS radius or both; one reading at the moment of check-in / out; bad, missing and spoofed values refused),
the owner's branch rule and the shift checks, late / early leave / overtime of a day (shift over midnight included), the month's scheduled days
(weekly days off, holidays, joining / leaving, today only when there is a record), the monthly sheet row and the branch rate F33 reads,
and the correction window."""
import importlib.util
import math
import pathlib
from datetime import date, datetime, time

import pytest

_P = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp/attendance_logic.py"
_spec = importlib.util.spec_from_file_location("attendance_logic", _P)
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

CAIRO = (30.0444, 31.2357)


def code_of(fn):
    with pytest.raises(L.Refused) as e:
        fn()
    return e.value.code


# ---------------------------------------------------------------- IP / Wi-Fi ranges
def test_ranges_parse_and_match():
    r = L.parse_ranges("41.33.10.0/24, 156.200.1.7\n2001:db8:10::/48")
    assert r == ["41.33.10.0/24", "156.200.1.7/32", "2001:db8:10::/48"]
    assert L.ip_in("41.33.10.99", r) and L.ip_in("156.200.1.7", r) and L.ip_in("2001:db8:10::5", r)
    assert not L.ip_in("41.33.11.1", r) and not L.ip_in("156.200.1.8", r)


@pytest.mark.parametrize("text", ["", None, "0.0.0.0/0", "10.0.0.0/8", "::/0", "2001:db8::/32", "not-an-ip", "300.1.1.1",
                                  ", ".join(f"10.1.{i}.0/24" for i in range(11))])
def test_ranges_refused(text):
    assert code_of(lambda: L.parse_ranges(text)) == "BAD_PAYLOAD"


@pytest.mark.parametrize("ip", [None, "", "abc", "1.2.3", "999.1.1.1"])
def test_ip_in_never_true_for_bad_ip(ip):
    assert L.ip_in(ip, ["10.1.1.0/24"]) is False


def test_client_ip_takes_the_hop_our_proxy_added():
    # an attacker sends X-Forwarded-For: <branch ip>; a proxy that appends puts the real peer LAST: the last entry is used
    assert L.client_ip("41.33.10.5, 197.1.2.3", "172.18.0.4") == "197.1.2.3"
    assert L.client_ip("197.1.2.3", "172.18.0.4") == "197.1.2.3"
    assert L.client_ip(None, "172.18.0.4") == "172.18.0.4"
    assert L.client_ip("garbage", "172.18.0.4") == "172.18.0.4"
    assert L.client_ip("", None) is None


# ---------------------------------------------------------------- GPS
def test_distance_known_values():
    assert L.distance_m(*CAIRO, *CAIRO) == 0
    d = L.distance_m(30.0444, 31.2357, 30.0534, 31.2357)       # 0.009 degree of latitude ~ 1 km
    assert 990 < d < 1010
    assert 120_000 < L.distance_m(30.0444, 31.2357, 31.2001, 29.9187) < 190_000      # Cairo - Alexandria


@pytest.mark.parametrize("lat,lon,acc,code", [
    (None, 31.2, 10, "NO_LOCATION"), (30.0, None, 10, "NO_LOCATION"), ("", "", 10, "NO_LOCATION"),
    ("abc", 31.2, 10, "BAD_LOCATION"), (200, 31.2, 10, "BAD_LOCATION"), (30.0, 181, 10, "BAD_LOCATION"),
    (float("nan"), 31.2, 10, "BAD_LOCATION"), (30.0, float("inf"), 10, "BAD_LOCATION"), (0, 0, 10, "BAD_LOCATION"),
    ([30.0], 31.2, 10, "BAD_LOCATION"), (True, 31.2, 10, "BAD_LOCATION"),
    (30.0, 31.2, None, "LOW_ACCURACY"), (30.0, 31.2, "x", "LOW_ACCURACY"), (30.0, 31.2, -5, "LOW_ACCURACY"),
    (30.0, 31.2, 0, "LOW_ACCURACY"), (30.0, 31.2, 250, "LOW_ACCURACY"),
])
def test_coords_refused(lat, lon, acc, code):
    assert code_of(lambda: L.coords(lat, lon, acc, max_accuracy=100)) == code


def test_coords_accepts_strings_from_the_phone():
    assert L.coords("30.0444", "31.2357", "12.5", max_accuracy=100) == (30.0444, 31.2357, 12.5)


# ---------------------------------------------------------------- the owner's branch rule
def gps_rule(**kw):
    r = {"method": "GPS Radius", "latitude": CAIRO[0], "longitude": CAIRO[1], "radius_m": 100}
    r.update(kw)
    return r


def test_rule_normalised():
    r = L.check_rule(gps_rule())
    assert r["method"] == "GPS Radius" and r["radius_m"] == 100 and r["max_accuracy_m"] == L.ACC_DEFAULT and r["ip_ranges"] == []
    r = L.check_rule({"method": "IP Range", "ip_ranges": "41.33.10.0/24"})
    assert r["ip_ranges"] == ["41.33.10.0/24"] and r["latitude"] is None
    r = L.check_rule(gps_rule(method="IP Range and GPS", ip_ranges="41.33.10.0/24", max_accuracy_m=50))
    assert r["max_accuracy_m"] == 50 and r["ip_ranges"]


@pytest.mark.parametrize("rule", [
    {"method": "Anywhere"}, {"method": None}, {"method": "IP Range"}, {"method": "IP Range", "ip_ranges": "0.0.0.0/0"},
    gps_rule(radius_m=5), gps_rule(radius_m=5000), gps_rule(radius_m=None), gps_rule(latitude=None), gps_rule(latitude=0, longitude=0),
    gps_rule(latitude=95), gps_rule(max_accuracy_m=1000), gps_rule(max_accuracy_m=1),
    gps_rule(method="IP Range and GPS"),
])
def test_rule_refused(rule):
    assert code_of(lambda: L.check_rule(rule)) == "BAD_PAYLOAD"


def test_verify_gps():
    r = L.check_rule(gps_rule())
    ok = L.verify(r, None, 30.0450, 31.2357, 15)           # ~67 m
    assert ok["ok"] and ok["method"] == "GPS Radius" and 50 < ok["distance_m"] < 80 and ok["code"] is None
    out = L.verify(r, "41.33.10.5", 30.0534, 31.2357, 15)  # ~1 km
    assert not out["ok"] and out["code"] == "OUTSIDE" and 990 < out["distance_m"] < 1010
    bad = L.verify(r, None, None, None, None)
    assert not bad["ok"] and bad["code"] == "NO_LOCATION" and bad["distance_m"] is None
    poor = L.verify(r, None, 30.0444, 31.2357, 900)
    assert not poor["ok"] and poor["code"] == "LOW_ACCURACY"


def test_verify_ip():
    r = L.check_rule({"method": "IP Range", "ip_ranges": "41.33.10.0/24"})
    assert L.verify(r, "41.33.10.5", None, None, None) == {"ok": True, "method": "IP Range", "distance_m": None, "code": None}
    out = L.verify(r, "41.33.99.5", 30.0444, 31.2357, 10)
    assert not out["ok"] and out["code"] == "OUTSIDE_NETWORK"
    assert L.verify(r, None, None, None, None)["code"] == "OUTSIDE_NETWORK"


def test_verify_both_needs_both():
    r = L.check_rule(gps_rule(method="IP Range and GPS", ip_ranges="41.33.10.0/24"))
    assert L.verify(r, "41.33.10.5", 30.0445, 31.2357, 10)["ok"]
    assert L.verify(r, "41.33.99.5", 30.0445, 31.2357, 10)["code"] == "OUTSIDE_NETWORK"
    assert L.verify(r, "41.33.10.5", 30.0534, 31.2357, 10)["code"] == "OUTSIDE"
    assert L.verify(r, "41.33.10.5", None, None, None)["code"] == "NO_LOCATION"


def test_verify_without_rule_is_refused():
    assert L.verify(None, "1.1.1.1", 30, 31, 10)["code"] == "NOT_SET_UP"
    assert L.verify({}, "1.1.1.1", 30, 31, 10)["code"] == "NOT_SET_UP"


# ---------------------------------------------------------------- shift
def test_shift_checks():
    s = L.check_shift("10:00", "22:00", 10, "Friday, sunday")
    assert s == {"shift_start": "10:00:00", "shift_end": "22:00:00", "grace_minutes": 10, "weekly_off": "Friday, Sunday"}
    assert L.check_shift("14:00", "02:00", None, "")["grace_minutes"] == L.GRACE_DEFAULT
    for bad in (("25:00", "22:00", 5, ""), ("10:00", "10:00", 5, ""), ("10:00", "22:00", -1, ""), ("10:00", "22:00", 500, ""),
                ("10:00", "22:00", 5, "Funday"), ("", "22:00", 5, ""), ("10:00", "22:00", 5, "Mon,Tue,Wed,Thu,Fri,Sat,Sun")):
        assert code_of(lambda b=bad: L.check_shift(*b)) == "BAD_PAYLOAD", bad


def test_day_figures_regular_shift():
    shift = {"shift_start": "10:00:00", "shift_end": "22:00:00", "grace_minutes": 10}
    d = date(2026, 12, 3)
    on_time = L.day_figures(d, shift, datetime(2026, 12, 3, 10, 9), datetime(2026, 12, 3, 22, 0))
    assert on_time == {"late_minutes": 0, "early_leave_minutes": 0, "overtime_minutes": 0, "worked_minutes": 711, "complete": 1}
    late = L.day_figures(d, shift, datetime(2026, 12, 3, 10, 35), datetime(2026, 12, 3, 21, 30))
    assert late["late_minutes"] == 35 and late["early_leave_minutes"] == 30 and late["overtime_minutes"] == 0
    ot = L.day_figures(d, shift, datetime(2026, 12, 3, 9, 50), datetime(2026, 12, 3, 23, 15))
    assert ot["late_minutes"] == 0 and ot["overtime_minutes"] == 75 and ot["worked_minutes"] == 805
    open_day = L.day_figures(d, shift, datetime(2026, 12, 3, 10, 20), None)
    assert open_day["late_minutes"] == 20 and open_day["complete"] == 0 and open_day["worked_minutes"] == 0


def test_day_figures_over_midnight_and_no_shift():
    shift = {"shift_start": "16:00:00", "shift_end": "01:00:00", "grace_minutes": 0}
    f = L.day_figures(date(2026, 12, 3), shift, datetime(2026, 12, 3, 16, 5), datetime(2026, 12, 4, 1, 30))
    assert f["late_minutes"] == 5 and f["overtime_minutes"] == 30 and f["early_leave_minutes"] == 0 and f["worked_minutes"] == 565
    n = L.day_figures(date(2026, 12, 3), None, datetime(2026, 12, 3, 11, 0), datetime(2026, 12, 3, 15, 0))
    assert n == {"late_minutes": 0, "early_leave_minutes": 0, "overtime_minutes": 0, "worked_minutes": 240, "complete": 1}


def test_shift_window():
    a, b = L.shift_window(date(2026, 12, 3), "22:00", "06:00")
    assert a == datetime(2026, 12, 3, 22, 0) and b == datetime(2026, 12, 4, 6, 0)


# ---------------------------------------------------------------- the month
def test_month_range():
    assert L.month_range("2026-02") == (date(2026, 2, 1), date(2026, 2, 28))
    assert L.month_range("2028-02") == (date(2028, 2, 1), date(2028, 2, 29))
    assert L.month_range("2026-12") == (date(2026, 12, 1), date(2026, 12, 31))
    for bad in ("2026-13", "26-01", "abc", "", None, "2026-1-1"):
        assert code_of(lambda b=bad: L.month_range(b)) == "BAD_PAYLOAD"


def test_scheduled_days():
    days = L.scheduled_days(date(2026, 12, 1), date(2026, 12, 31), "Friday", holidays=[date(2026, 12, 25)],
                            joined=date(2026, 12, 3), relieved=date(2026, 12, 20), until=date(2026, 12, 15))
    # 3..15 Dec = 13 days, minus the Fridays 4 and 11
    assert len(days) == 11 and date(2026, 12, 4) not in days and days[0] == date(2026, 12, 3) and days[-1] == date(2026, 12, 15)
    assert L.scheduled_days(date(2026, 12, 1), date(2026, 12, 31), "", until=date(2026, 11, 30)) == []
    assert len(L.scheduled_days(date(2026, 12, 1), date(2026, 12, 31), "", holidays=[date(2026, 12, 25)])) == 30


def rec(day, late=0, ot=0, worked=480, early=0, complete=1, corrected=0):
    return {"att_date": day, "late_minutes": late, "overtime_minutes": ot, "worked_minutes": worked, "early_leave_minutes": early,
            "complete": complete, "corrected": corrected}


def test_sheet_row():
    sched = [date(2026, 12, d) for d in (1, 2, 3, 5, 6)]      # 4 Dec is a day off
    recs = [rec(date(2026, 12, 1), late=20), rec(date(2026, 12, 2), ot=60, corrected=1), rec(date(2026, 12, 4), worked=300),
            rec(date(2026, 12, 6), complete=0, worked=0)]
    row = L.sheet_row(sched, recs, today=date(2026, 12, 6))
    assert row["scheduled_days"] == 5 and row["present_days"] == 4 and row["present_scheduled_days"] == 3
    assert row["absent_days"] == 2 and row["absent_dates"] == ["2026-12-03", "2026-12-05"]
    assert row["late_days"] == 1 and row["late_minutes"] == 20 and row["overtime_minutes"] == 60 and row["worked_minutes"] == 1260
    assert row["off_day_worked"] == 1 and row["corrected_days"] == 1 and row["open_days"] == 0      # today's open day is not "open" yet
    assert row["rate"] == 60.0


def test_sheet_row_today_without_record_is_not_absent():
    sched = [date(2026, 12, 1), date(2026, 12, 2)]
    row = L.sheet_row(sched, [rec(date(2026, 12, 1), complete=0, worked=0)], today=date(2026, 12, 2))
    assert row["scheduled_days"] == 1 and row["absent_days"] == 0 and row["open_days"] == 1 and row["rate"] == 100.0


def test_rate():
    assert L.rate(0, 0) is None and L.rate(3, 4) == 75.0 and L.rate(2, 3) == 66.7 and L.rate(5, 4) == 100.0
    assert L.branch_rate([(3, 4), (1, 4)]) == 50.0 and L.branch_rate([]) is None and L.branch_rate([(0, 0)]) is None


# ---------------------------------------------------------------- corrections
def test_correction_window():
    now = datetime(2026, 12, 10, 12, 0)
    d = date(2026, 12, 9)
    L.correction_window(d, datetime(2026, 12, 9, 10, 0), datetime(2026, 12, 9, 22, 0), now)
    L.correction_window(d, datetime(2026, 12, 9, 16, 0), datetime(2026, 12, 10, 1, 0), now)        # over midnight
    L.correction_window(d, datetime(2026, 12, 9, 10, 0), None, now)
    for ci, co, day in ((datetime(2026, 12, 8, 10, 0), None, d),                    # check-in on another day
                        (datetime(2026, 12, 9, 10, 0), datetime(2026, 12, 9, 9, 0), d),      # out before in
                        (datetime(2026, 12, 9, 1, 0), datetime(2026, 12, 10, 1, 0), d),       # 24 hours
                        (datetime(2026, 12, 10, 13, 0), None, date(2026, 12, 10)),          # in the future
                        (datetime(2026, 12, 11, 9, 0), None, date(2026, 12, 11)),           # a future day
                        (None, None, d)):
        assert code_of(lambda a=ci, b=co, c=day: L.correction_window(c, a, b, now)) == "BAD_PAYLOAD", (ci, co, day)


def test_no_coordinates_are_kept_by_verify():
    r = L.check_rule(gps_rule())
    res = L.verify(r, "41.33.10.5", 30.0450, 31.2357, 15)
    assert set(res) == {"ok", "method", "distance_m", "code"}
    assert not any(isinstance(v, float) and not math.isclose(v, round(v)) for v in res.values() if v is not None)


def test_shift_times_accept_time_objects():
    assert L.check_shift(time(9, 30), time(17, 0), 5, None)["shift_start"] == "09:30:00"
