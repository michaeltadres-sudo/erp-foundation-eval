"""MON-1 (D-133 (3)): the pure part of the program's health watch (paris_erp/health_logic.py, no Frappe).
Run: python3 -m pytest -q tests/paris/test_mon1_health_logic.py
Thresholds, levels, one alert per problem plus one recovery note, the after-the-fact gap ("the checks did not run"), the morning line and the
owner's threshold settings. Each rule has a case that fires and a case that stays quiet."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import health_logic as H  # noqa: E402

TH = H.defaults()
T0 = 1_800_000_000


def ev(readings, th=TH):
    return H.evaluate(readings, th)


# ---------------------------------------------------------------- the checks table
def test_every_check_has_label_unit_direction_and_owner():
    codes = [c[0] for c in H.CHECKS]
    assert len(codes) == len(set(codes))
    for code, label, unit, direction, warn, bad, by, where in H.CHECKS:
        assert label and unit in H.UNITS and direction in ("max", "min") and by in ("MON-1", "B1", "B3", "B4") and where in ("app", "outside", "both")
        if direction == "max":
            assert warn <= bad, code
        else:
            assert warn >= bad, code


def test_queue_text_checks_are_all_present():
    need = {"site_up", "response_ms", "scheduler_age_min", "workers", "queue_wait_s", "disk_free_pct", "ram_free_pct", "replica_lag_s", "backup_age_h",
            "binlog_age_min", "failed_jobs_1h", "errors_1h"}
    assert need <= set(H.CODES)


def test_backup_binlog_standby_alerts_stay_with_their_own_features():
    by = {c[0]: c[6] for c in H.CHECKS}
    assert by["backup_age_h"] == "B1" and by["binlog_age_min"] == "B3" and by["replica_lag_s"] == "B4"
    assert by["disk_free_pct"] == "MON-1"


# ---------------------------------------------------------------- levels
@pytest.mark.parametrize("code,value,want", [
    ("response_ms", 300, "ok"), ("response_ms", 1500, "warn"), ("response_ms", 3999, "warn"), ("response_ms", 4000, "bad"),
    ("disk_free_pct", 50, "ok"), ("disk_free_pct", 20, "warn"), ("disk_free_pct", 10, "bad"), ("disk_free_pct", 3, "bad"),
    ("workers", 2, "ok"), ("workers", 1, "warn"), ("workers", 0, "bad"),
    ("site_up", 1, "ok"), ("site_up", 0, "bad"),
    ("failed_jobs_1h", 0, "ok"), ("failed_jobs_1h", 1, "warn"), ("failed_jobs_1h", 7, "bad"),
    ("scheduler_age_min", 2, "ok"), ("scheduler_age_min", 45, "bad"),
])
def test_level(code, value, want):
    assert H.level(code, value, TH) == want


def test_off_and_unknown():
    r = ev({"replica_lag_s": None, "disk_free_pct": H.UNKNOWN, "ram_free_pct": (40, "from /proc/meminfo")})
    assert r["replica_lag_s"]["level"] == "off"
    assert r["disk_free_pct"]["level"] == "unknown"
    assert r["ram_free_pct"]["level"] == "ok" and r["ram_free_pct"]["note"] == "from /proc/meminfo"
    assert "response_ms" not in r          # not read here: not judged


def test_bad_value_types_are_unknown_not_a_crash():
    r = ev({"disk_free_pct": "abc", "errors_1h": [1], "response_ms": float("nan")})
    assert {v["level"] for v in r.values()} == {"unknown"}


def test_unknown_code_is_ignored():
    assert "rm_rf" not in ev({"rm_rf": 1})


def test_summary_is_the_worst_level():
    assert H.summary(ev({"disk_free_pct": 50, "response_ms": 100})) == "ok"
    assert H.summary(ev({"disk_free_pct": 15, "response_ms": 100})) == "warn"
    assert H.summary(ev({"disk_free_pct": 5, "response_ms": 2000})) == "bad"
    assert H.summary(ev({"replica_lag_s": None})) == "ok"
    assert H.summary(ev({"disk_free_pct": H.UNKNOWN})) == "unknown"


# ---------------------------------------------------------------- one alert per problem, one recovery note
def run_seq(seq, confirm=2, th=TH):
    state, out = {}, []
    for i, readings in enumerate(seq):
        events, state = H.step(state, ev(readings, th), T0 + 300 * i, confirm_runs=confirm)
        out.append(events)
    return out, state


def test_problem_alerts_once_after_confirm_runs_then_recovers_once():
    seq = [{"disk_free_pct": 5}] * 6 + [{"disk_free_pct": 50}] * 4
    out, state = run_seq(seq)
    flat = [(i, e[0], e[1]) for i, evs in enumerate(out) for e in evs]
    assert flat == [(1, "raise", "disk_free_pct"), (7, "clear", "disk_free_pct")]
    assert state["alerted"] == {}


def test_one_bad_reading_does_not_alert():
    out, _ = run_seq([{"response_ms": 9000}, {"response_ms": 100}, {"response_ms": 9000}, {"response_ms": 100}])
    assert not any(out)


def test_confirm_runs_one_alerts_at_once():
    out, _ = run_seq([{"workers": 0}], confirm=1)
    assert out == [[("raise", "workers", out[0][0][2])]]


def test_warn_does_not_alert_but_does_not_clear_an_alert_early():
    seq = [{"disk_free_pct": 5}, {"disk_free_pct": 5}, {"disk_free_pct": 15}, {"disk_free_pct": 5}, {"disk_free_pct": 15}, {"disk_free_pct": 15}]
    out, state = run_seq(seq)
    flat = [(i, e[0]) for i, evs in enumerate(out) for e in evs]
    assert flat == [(1, "raise"), (5, "clear")]         # a warn reading is "not bad": two in a row clear the alert


def test_unknown_neither_raises_nor_clears():
    seq = [{"disk_free_pct": 5}, {"disk_free_pct": 5}] + [{"disk_free_pct": H.UNKNOWN}] * 5
    out, state = run_seq(seq)
    assert [e[0] for evs in out for e in evs] == ["raise"]
    assert "disk_free_pct" in state["alerted"]
    out2, _ = run_seq([{"workers": H.UNKNOWN}] * 5)
    assert not any(out2)


def test_switched_off_check_drops_its_alert_silently():
    seq = [{"workers": 0}, {"workers": 0}, {"workers": None}]
    out, state = run_seq(seq)
    assert [e[0] for evs in out for e in evs] == ["raise"]
    assert state["alerted"] == {}


def test_delegated_checks_never_alert_here():
    out, state = run_seq([{"backup_age_h": 99, "binlog_age_min": 99, "replica_lag_s": 999}] * 4)
    assert not any(out) and state["alerted"] == {}


def test_two_problems_two_alerts_independent():
    seq = [{"disk_free_pct": 5, "workers": 2}, {"disk_free_pct": 5, "workers": 0}, {"disk_free_pct": 5, "workers": 0}, {"disk_free_pct": 50, "workers": 0},
           {"disk_free_pct": 50, "workers": 0}]
    out, state = run_seq(seq)
    flat = [(i, e[0], e[1]) for i, evs in enumerate(out) for e in evs]
    assert flat == [(1, "raise", "disk_free_pct"), (2, "raise", "workers"), (4, "clear", "disk_free_pct")]
    assert set(state["alerted"]) == {"workers"}


def test_state_survives_json_and_garbage():
    import json

    _, state = run_seq([{"disk_free_pct": 5}] * 2)
    again = json.loads(json.dumps(state))
    events, _ = H.step(again, ev({"disk_free_pct": 5}), T0 + 9999)
    assert events == []                                  # already alerted: no second alert
    events, st = H.step("garbage", ev({"disk_free_pct": 5}), T0)
    assert events == [] and st["bad"] == {"disk_free_pct": 1}
    events, st = H.step({"bad": "x", "alerted": [1]}, ev({"disk_free_pct": 5}), T0)
    assert st["bad"] == {"disk_free_pct": 1}


def test_raise_event_text_has_label_value_and_limit():
    out, _ = run_seq([{"disk_free_pct": 5}] * 2)
    text = out[1][0][2]
    assert "المساحة" in text and "5%" in text and "10%" in text


def test_clear_event_text_says_back_to_normal():
    out, _ = run_seq([{"disk_free_pct": 5}] * 2 + [{"disk_free_pct": 60}] * 2)
    assert "رجع طبيعي" in out[3][0][2] and "60%" in out[3][0][2]


# ---------------------------------------------------------------- the checks did not run at all (scheduler or server stopped)
def test_gap_after_a_long_silence():
    g = H.gap_event(T0, T0 + 47 * 60, gap_minutes=20)
    assert g[0] == "gap" and g[1] == "health_gap" and "47" in g[2]
    assert H.gap_event(T0, T0 + 6 * 60, gap_minutes=20) is None
    assert H.gap_event(None, T0, gap_minutes=20) is None           # first run ever: no gap
    assert H.gap_event(T0 + 600, T0, gap_minutes=20) is None       # clock went back: no gap


def test_gap_text_shows_hours_for_long_stops():
    g = H.gap_event(T0, T0 + 5 * 3600 + 120, gap_minutes=20)
    assert "5 ساعة" in g[2]


# ---------------------------------------------------------------- formatting
@pytest.mark.parametrize("value,unit,want", [(2500, "ms", "2.5 ثانية"), (8, "pct", "8%"), (25, "min", "25 دقيقة"), (90, "min", "1.5 ساعة"),
                                             (9, "h", "9 ساعة"), (30, "s", "30 ثانية"), (1200, "s", "20 دقيقة"), (3, "count", "3"),
                                             (1, "flag", "شغال"), (0, "flag", "واقف")])
def test_fmt(value, unit, want):
    assert H.fmt(value, unit) == want


def test_fmt_never_long_digit_run():
    import re

    for unit in H.UNITS:
        assert not re.search(r"\d{7,}", H.fmt(10 ** 9, unit))


# ---------------------------------------------------------------- the morning line
def test_morning_line_all_good():
    line = H.morning_line(0, [], ev({"disk_free_pct": 60, "response_ms": 300}))
    assert line.startswith("• حالة البرنامج") and "سليم" in line and "\n" not in line


def test_morning_line_problems_now_and_yesterday():
    line = H.morning_line(3, [12, 47], ev({"disk_free_pct": 5, "workers": 0, "response_ms": 2000}))
    assert "3 تنبيه" in line and "47 دقيقة" in line and "المساحة" in line and "عمال" in line and "\n" not in line


def test_morning_line_unknown_is_said():
    line = H.morning_line(0, [], ev({"disk_free_pct": H.UNKNOWN}))
    assert "مقدرتش" in line or "غير معروف" in line


def test_morning_line_fits_the_morning_summary_rules():
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
    from paris_erp import morning_summary_logic as M

    line = H.morning_line(99, [10 ** 6], ev({c: 0 for c in H.CODES}))
    assert M.assert_no_personal(line)
    assert len(line) <= 200


# ---------------------------------------------------------------- the owner's thresholds
def test_defaults_shape():
    d = H.defaults()
    assert d["confirm_runs"] == 2 and d["gap_minutes"] == 20
    for code in H.CODES:
        assert set(d[code]) == {"warn", "bad"}


def test_clean_thresholds_accepts_and_merges():
    c = H.clean_thresholds({"disk_free_pct": {"warn": 30, "bad": 15}, "confirm_runs": "3"})
    assert c["disk_free_pct"] == {"warn": 30, "bad": 15} and c["confirm_runs"] == 3 and c["response_ms"] == TH["response_ms"]


@pytest.mark.parametrize("bad", [
    {"disk_free_pct": {"warn": 5, "bad": 15}},             # min: warn must be >= bad
    {"response_ms": {"warn": 5000, "bad": 1000}},          # max: warn must be <= bad
    {"response_ms": {"warn": -1, "bad": 1000}},
    {"response_ms": {"warn": "x", "bad": 1000}},
    {"disk_free_pct": {"warn": 101, "bad": 10}},
    {"confirm_runs": 0}, {"confirm_runs": 11}, {"gap_minutes": 5}, {"gap_minutes": 99999},
    {"response_ms": [1, 2]},
])
def test_clean_thresholds_refuses(bad):
    with pytest.raises(ValueError):
        H.clean_thresholds(bad)


def test_clean_thresholds_drops_unknown_keys():
    c = H.clean_thresholds({"evil": {"warn": 1, "bad": 2}, "__class__": 1})
    assert "evil" not in c and "__class__" not in c


def test_rows_for_the_page():
    rows = H.rows(ev({"disk_free_pct": 5, "replica_lag_s": None}), TH)
    by = {r["code"]: r for r in rows}
    assert by["disk_free_pct"]["level"] == "bad" and by["disk_free_pct"]["value_text"] == "5%" and by["disk_free_pct"]["label"]
    assert by["replica_lag_s"]["level"] == "off" and by["replica_lag_s"]["alert_by"] == "B4"
    assert [r["code"] for r in rows] == [c for c in H.CODES if c in by]


def test_heartbeat_status_parse_is_strict():
    ok = H.parse_status('{"at": 1800000000, "name": "standby", "summary": "bad", "problems": ["site_up"], "x": "y"}', now=T0 + 120)
    assert ok == {"at": 1800000000, "age_min": 2, "name": "standby", "summary": "bad", "problems": ["site_up"]}
    for junk in ("", "not json", "[]", '{"at": "x"}', '{"at": 1, "problems": "rm -rf"}', "{" + " " * 70000 + "}"):
        assert H.parse_status(junk, now=T0) is None
    s = H.parse_status('{"at": 1800000000, "problems": ["site_up", "<script>", 5]}', now=T0)
    assert s["problems"] == ["site_up"]
