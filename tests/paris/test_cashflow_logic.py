"""F26 (D-085) 30-day cash flow forecast: the pure rules (paris_erp/cashflow_logic.py, no Frappe).
Written before the code (tests first). Covers: plain-text arguments, the owner's minimum balance (default 0, range), the horizon (tomorrow to
day 30), a payment schedule against what is already paid, the average sales per weekday (only days since the first sale), the average daily
expense, the customers' collection rates (on time, and of the overdue part within 30 days) and their defaults, the cheques (open ones only,
late ones on day 1), the day-by-day balance, the lowest balance, the warning under the owner's threshold, money due before tomorrow on day 1,
money after day 30 left out, and the Arabic warning text."""
import datetime as dt
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))

from paris_erp import cashflow_logic as L  # noqa: E402

T = dt.date(2026, 12, 12)          # a Saturday


def D(n):
    return T + dt.timedelta(days=n)


def near(a, b):
    return abs(float(a) - float(b)) < 0.006


# ---------------------------------------------------------------- arguments and the owner's threshold
def test_scalar_arg():
    assert L.scalar_arg(None) is None
    assert L.scalar_arg("  ") is None
    assert L.scalar_arg(" TEST CO ") == "TEST CO"
    for bad in (["like", "%"], {"a": 1}, ("x",), {"x"}):
        with pytest.raises(ValueError):
            L.scalar_arg(bad)


def test_threshold_default_and_range():
    assert L.DEFAULTS == {L.THRESHOLD_FIELD: 0}
    assert L.norm_threshold(None) == 0.0
    assert L.norm_threshold("") == 0.0
    assert L.norm_threshold("25000") == 25000.0
    for bad in (-1, "abc", L.MAX_THRESHOLD + 1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            L.norm_threshold(bad)


def test_horizon_is_tomorrow_to_day_30():
    days = L.horizon_days(T)
    assert len(days) == 30 and days[0] == D(1) and days[-1] == D(30)


# ---------------------------------------------------------------- payment schedule
def test_allocate_no_schedule_uses_the_due_date():
    assert L.allocate(1000, 1000, [], D(9)) == [(D(9), 1000.0)]


def test_allocate_paid_part_consumes_the_earliest_rows():
    rows = [(D(25), 400), (D(7), 400)]
    assert L.allocate(800, 300, rows, D(1)) == [(D(25), 300.0)]
    assert L.allocate(800, 800, rows, D(1)) == [(D(7), 400.0), (D(25), 400.0)]
    assert L.allocate(800, 500, rows, D(1)) == [(D(7), 100.0), (D(25), 400.0)]


def test_allocate_paid_and_rounding_scaled_to_the_outstanding():
    # a schedule that sums to the grand total while the outstanding is on the rounded total: the rows are scaled to the outstanding
    out = L.allocate(999.6, 1000, [(D(3), 499.8), (D(10), 499.8)], D(1))
    assert near(sum(a for _, a in out), 1000) and [d for d, _ in out] == [D(3), D(10)]


def test_allocate_nothing_owed():
    assert L.allocate(500, 0, [(D(3), 500)], D(3)) == []
    assert L.allocate(500, 0.004, [], D(3)) == []
    assert L.allocate(500, -50, [], D(3)) == []          # a return (we are owed): not a due


# ---------------------------------------------------------------- history: sales by weekday, expenses
def test_weekday_average_counts_only_days_since_the_first_sale():
    daily = {D(-14): 600.0, D(-7): 1000.0, D(-3): 70.0}
    avg = L.weekday_average(daily, T)
    assert near(avg[T.weekday()], 800)                  # two Saturdays since the first sale: (600 + 1000) / 2
    assert near(avg[D(-3).weekday()], 35)               # that weekday occurs twice in D(-14)..D(-1)
    assert near(avg[D(-1).weekday()], 0)
    assert set(avg) == set(range(7))


def test_weekday_average_ignores_today_and_older_than_history():
    daily = {T: 5000.0, D(-L.HISTORY_DAYS - 1): 9000.0, D(-7): 700.0}
    avg = L.weekday_average(daily, T)
    assert near(avg[T.weekday()], 700)


def test_weekday_average_no_history():
    assert L.weekday_average({}, T) == {k: 0.0 for k in range(7)}


def test_weekday_average_full_history_divides_by_eight_weeks():
    daily = {D(-7 * k): 100.0 for k in range(1, 9)}
    daily[D(-56)] = 100.0
    assert near(L.weekday_average(daily, T)[T.weekday()], 100)


def test_daily_average_expenses():
    assert near(L.daily_average({D(-10): 300.0, D(-2): 200.0}, T), 50)      # 500 over the 10 days D(-10)..D(-1)
    assert L.daily_average({}, T) == 0.0


# ---------------------------------------------------------------- collection rates
def inv(due, amount, *payments):
    return {"due": due, "amount": amount, "payments": list(payments)}


def test_collection_rates():
    invs = [inv(D(-90), 1000, (D(-90), 400), (D(-75), 300), (D(-30), 100)),   # 400 on time; of the 600 late, 300 within 30 days
            inv(D(-60), 500, (D(-61), 500)),                                  # all on time: no overdue part
            inv(D(-10), 800),                                                 # due too recently: not in the history
            inv(D(-200), 800)]                                                # too old
    r = L.collection_rates(invs, T)
    assert r["invoices"] == 2
    assert near(r["on_time"], 900 / 1500)
    assert near(r["overdue"], 300 / 600)


def test_collection_rates_capped_and_empty():
    r = L.collection_rates([inv(D(-50), 100, (D(-60), 150))], T)
    assert near(r["on_time"], 1) and r["overdue"] is None
    r = L.collection_rates([], T)
    assert r == {"on_time": None, "overdue": None, "invoices": 0}


def test_rates_defaults_are_prudent_and_noted():
    on_time, overdue, notes = L.rates_or_default({"on_time": None, "overdue": None, "invoices": 0})
    assert on_time == 1.0 and overdue == 0.0
    assert notes == ["NO_ON_TIME_HISTORY", "NO_COLLECTION_HISTORY"]
    assert L.rates_or_default({"on_time": 0.4, "overdue": 0.5, "invoices": 3}) == (0.4, 0.5, [])


# ---------------------------------------------------------------- cheques
def test_cheque_flows_open_only():
    rows = [{"direction": "Received", "status": "In Hand", "amount": 700, "cheque_date": D(4)},
            {"direction": "Received", "status": "Deposited", "amount": 100, "cheque_date": D(-2)},
            {"direction": "Received", "status": "Pending Confirmation", "amount": 999, "cheque_date": D(4)},
            {"direction": "Received", "status": "Cleared", "amount": 999, "cheque_date": D(4)},
            {"direction": "Issued", "status": "In Hand", "amount": 250, "cheque_date": D(12)},
            {"direction": "Issued", "status": "Bounced", "amount": 999, "cheque_date": D(12)}]
    flows, pending = L.cheque_flows(rows)
    assert sorted((f["kind"], f["date"], f["amount"]) for f in flows) == [("cheques_in", D(-2), 100.0), ("cheques_in", D(4), 700.0),
                                                                           ("cheques_out", D(12), 250.0)]
    assert pending == 1


# ---------------------------------------------------------------- the forecast
def flow(kind, n, amount):
    return {"kind": kind, "date": D(n), "amount": amount}


def test_forecast_day_by_day():
    dated = [flow("suppliers", -3, 300), flow("suppliers", 5, 500), flow("customers_due", 10, 600), flow("cheques_in", 2, 100),
             flow("cheques_out", 3, 50), flow("suppliers", 31, 9999)]
    avg = {k: 0.0 for k in range(7)}
    avg[T.weekday()] = 800.0
    f = L.forecast(T, 11800, 11500, dated, avg, expense_avg=10, overdue_total=300, rates=(0.4, 0.5))
    days = f["days"]
    assert len(days) == 30 and days[0]["date"] == D(1)
    d1 = days[0]
    assert near(d1["out"]["suppliers"], 300) and near(d1["in"]["customers_overdue"], 5) and near(d1["out"]["expenses"], 10)
    assert near(d1["balance"], 11800 - 300 + 5 - 10)
    assert near(days[9]["in"]["customers_due"], 240)                   # 600 x the on-time rate 0.4
    assert near(days[6]["in"]["sales"], 800) and near(days[5]["in"]["sales"], 0)
    assert near(days[1]["in"]["cheques_in"], 100) and near(days[2]["out"]["cheques_out"], 50)
    assert near(f["totals"]["out"]["suppliers"], 800)                  # day 31 is out of the horizon
    assert near(f["beyond"], 9999)
    bal = 11800.0
    for d in days:
        bal += d["inflow"] - d["outflow"]
        assert near(d["balance"], bal) and near(d["net"], d["inflow"] - d["outflow"])
    low = min(days, key=lambda d: (d["balance"], d["date"]))
    assert f["lowest"] == {"date": low["date"], "balance": low["balance"]}
    assert f["below"] is True and f["first_below"] == D(1)
    assert near(f["end_balance"], days[-1]["balance"])


def test_forecast_no_warning_above_threshold_and_zero_threshold_means_negative():
    f = L.forecast(T, 1000, 0, [], {k: 0.0 for k in range(7)}, 0, 0, (1.0, 0.0))
    assert f["below"] is False and f["first_below"] is None and near(f["lowest"]["balance"], 1000)
    g = L.forecast(T, 100, 0, [flow("suppliers", 4, 150)], {k: 0.0 for k in range(7)}, 0, 0, (1.0, 0.0))
    assert g["below"] is True and g["first_below"] == D(4) and near(g["lowest"]["balance"], -50)
    h = L.forecast(T, 100, 100, [], {k: 0.0 for k in range(7)}, 0, 0, (1.0, 0.0))
    assert h["below"] is False                                       # at the threshold is not under it


def test_forecast_rejects_unknown_kind():
    with pytest.raises(ValueError):
        L.forecast(T, 0, 0, [flow("salaries_guess", 2, 1)], {k: 0.0 for k in range(7)}, 0, 0, (1.0, 0.0))


def test_warning_text_arabic():
    assert "هينزل تحت" in L.warning_text(D(4))
    assert L.warning_text(None) == ""
    assert L.LABELS_AR["title"] == "توقع الكاش ٣٠ يوم"
