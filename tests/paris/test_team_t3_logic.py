"""TEAM-1 T3 (D-139, design 2.4): the pure grouping rules of the finance and purchasing managers' first checks (paris_erp.team_logic, no Frappe).
FI3 cheques due inside the owner's window, by direction and branch (High when we pay); FI4 overdue customers by branch; FI6 an obligation due
inside its reminder days (High once late). The cards carry counts and amounts only: no customer, supplier or cheque party in a headline."""
import datetime as dt
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import team_logic as L  # noqa: E402

TODAY = dt.date(2026, 12, 22)


def chq(name, direction, branch, amount, date, status="In Hand"):
    return {"name": name, "direction": direction, "branch": branch, "amount": amount, "cheque_date": date, "status": status, "party_name": "Secret Co"}


def test_fi3_cheques_grouped_by_direction_and_branch():
    rows = [chq("C1", "Received", "WA", 1000, dt.date(2026, 12, 20)), chq("C2", "Received", "WA", 500, dt.date(2026, 12, 25)),
            chq("C3", "Issued", "WA", 2000, dt.date(2026, 12, 23)), chq("C4", "Received", "WB", 300, dt.date(2026, 12, 24))]
    g = {(x["direction"], x["branch"]): x for x in L.cheque_groups(rows, TODAY)}
    assert set(g) == {("Received", "WA"), ("Issued", "WA"), ("Received", "WB")}
    a = g[("Received", "WA")]
    assert a["count"] == 2 and a["amount"] == 1500 and a["late"] == 1 and a["names"] == ["C1", "C2"] and a["first"] == dt.date(2026, 12, 20)
    assert a["severity"] == "Medium" and g[("Issued", "WA")]["severity"] == "High"
    assert a["identity"] == "Received|WA"
    assert "Secret" not in L.cheque_headline(a)


def test_fi3_a_cheque_without_branch_has_its_own_group():
    g = L.cheque_groups([chq("C1", "Issued", None, 10, TODAY)], TODAY)
    assert g[0]["identity"] == "Issued|-" and g[0]["branch"] is None


def test_fi4_overdue_customers_by_branch():
    rows = [{"customer": "A", "branch": "WA", "overdue_amount": 1000, "max_days_overdue": 10, "invoices": ["S1", "S2"]},
            {"customer": "B", "branch": "WA", "overdue_amount": 500, "max_days_overdue": 40, "invoices": ["S3"]},
            {"customer": "C", "branch": None, "overdue_amount": 50, "max_days_overdue": 2, "invoices": ["S4"]}]
    g = {x["branch"]: x for x in L.overdue_groups(rows)}
    assert g["WA"]["customers"] == 2 and g["WA"]["amount"] == 1500 and g["WA"]["max_days"] == 40 and g["WA"]["invoices"] == ["S1", "S2", "S3"]
    assert g[None]["identity"] == "-" and g["WA"]["identity"] == "WA"
    assert "A" not in L.overdue_headline(g["WA"]).split()


def test_fi6_obligation_due_inside_its_days_and_late_is_high():
    base = {"name": "OB1", "kind": "Rent", "title": "إيجار الفرع", "branch": "WA", "company": "Co", "amount": 5000, "reminder_days": 0}
    assert L.obligation_due(dict(base, due_date=dt.date(2026, 12, 30)), TODAY, 7) is None            # 8 days ahead, 7 days window
    got = L.obligation_due(dict(base, due_date=dt.date(2026, 12, 29)), TODAY, 7)
    assert got["severity"] == "Medium" and got["days_left"] == 7 and got["identity"] == "OB1|2026-12-29"
    late = L.obligation_due(dict(base, due_date=dt.date(2026, 12, 20)), TODAY, 7)
    assert late["severity"] == "High" and late["days_left"] == -2
    own = L.obligation_due(dict(base, due_date=dt.date(2027, 1, 5), reminder_days=30), TODAY, 7)    # its own days win
    assert own is not None and own["severity"] == "Medium"
    assert L.obligation_due(dict(base, due_date=None), TODAY, 7) is None


def test_fi6_headline_names_the_kind_in_arabic_and_the_date():
    got = L.obligation_due({"name": "OB2", "kind": "Electricity", "title": "كهربا <b>x</b>", "due_date": dt.date(2026, 12, 21), "amount": 0,
                            "reminder_days": 0}, TODAY, 7)
    h = L.obligation_headline(got)
    assert "كهربا" in h and "2026-12-21" in h and "<" not in h


def test_t3_routes_are_fixed_paths():
    for k in ("cheques", "overdue", "obligations"):
        assert L.route(k) and L.route(k).startswith("/") and not L.route(k).startswith("//"), k


# ---------------------------------------------------------------- step 2: handover, transfers, damaged, month close, purchasing
NOW = dt.datetime(2026, 12, 22, 10, 0, 0)


def test_fi2_late_handover_and_a_difference_not_booked():
    late = {"name": "H1", "status": "Pending", "sent_on": NOW - dt.timedelta(hours=30), "amount": 900}
    young = {"name": "H2", "status": "Pending", "sent_on": NOW - dt.timedelta(hours=3), "amount": 100}
    diff = {"name": "H3", "status": "Confirmed with Difference", "difference": -50, "difference_status": "Not Booked", "amount": 1000,
            "sent_on": NOW - dt.timedelta(days=2)}
    booked = dict(diff, name="H4", difference_status="Booked to Employee")
    got = {x["identity"]: x for x in (L.handover_problem(r, NOW, 24) for r in (late, young, diff, booked)) if x}
    assert set(got) == {"late|H1", "diff|H3"}
    assert got["late|H1"]["severity"] == "High" and got["late|H1"]["hours"] == 30 and got["late|H1"]["amount"] == 900
    assert got["diff|H3"]["amount"] == 50 and "فرق" in got["diff|H3"]["headline"]


def test_st5_transfer_unconfirmed_after_three_days():
    assert L.days_waiting(dt.date(2026, 12, 19), NOW.date()) == 3
    assert L.late_after(dt.date(2026, 12, 19), NOW.date(), 3) and not L.late_after(dt.date(2026, 12, 20), NOW.date(), 3)
    assert not L.late_after(None, NOW.date(), 3)


def test_st6_damaged_lots_waiting_by_branch():
    rows = [{"name": "D1", "branch": "WA", "qty": 2, "value": 100, "recorded_on": NOW - dt.timedelta(days=9)},
            {"name": "D2", "branch": "WA", "qty": 1, "value": 50, "recorded_on": NOW - dt.timedelta(days=8)},
            {"name": "D3", "branch": "WA", "qty": 5, "value": 500, "recorded_on": NOW - dt.timedelta(days=2)}]
    g = L.damaged_groups(rows, NOW, 7)
    assert len(g) == 1 and g[0]["lots"] == 2 and g[0]["qty"] == 3 and g[0]["value"] == 150 and g[0]["names"] == ["D1", "D2"] and g[0]["days"] == 9


def test_fi9_last_month_open_from_day_five():
    assert L.month_to_close(dt.date(2026, 12, 4)) is None
    assert L.month_to_close(dt.date(2026, 12, 5)) == (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    assert L.month_to_close(dt.date(2027, 1, 20)) == (dt.date(2026, 12, 1), dt.date(2026, 12, 31))


def test_pu4_draft_order_waiting_over_two_days():
    assert L.waiting_over(NOW - dt.timedelta(days=2, minutes=1), NOW, 2) and not L.waiting_over(NOW - dt.timedelta(days=1, hours=23), NOW, 2)


def test_t3_step2_cadence_fi9_runs_daily_and_routes():
    assert "D" in L.CHECKS["FI9"]["when"]          # a monthly run on day 1 could never see day 5: it runs daily and makes a card from day 5
    for k in ("handover", "transfers_in", "damaged", "month_close", "supplier_alerts", "purchase_orders"):
        assert L.route(k) and L.route(k).startswith("/") and not L.route(k).startswith("//"), k


# ---------------------------------------------------------------- step 3: the drawer at closing, the cash forecast
def test_fi1_drawer_difference_limits():
    assert L.drawer_severity(-19.99) is None and L.drawer_severity(-20) == "Medium" and L.drawer_severity(-199.99) == "Medium"
    assert L.drawer_severity(-200) == "High" and L.drawer_severity(-499) == "High" and L.drawer_severity(-500) == "Critical"
    assert L.drawer_severity(49.99) is None and L.drawer_severity(50) == "Low" and L.drawer_severity(5000) == "Low"
    assert L.drawer_severity(0) is None


def test_fi1_headline_says_short_or_over_and_a_second_short_this_week():
    assert "عجز" in L.drawer_headline(-30, False) and "تاني عجز الأسبوع ده" not in L.drawer_headline(-30, False)
    assert "تاني عجز الأسبوع ده" in L.drawer_headline(-30, True)
    assert "زيادة" in L.drawer_headline(60, False) and "تاني عجز" not in L.drawer_headline(60, True)


def test_fi5_forecast_under_the_limit_is_critical_inside_seven_days():
    f = {"below": True, "first_below": "2026-12-27", "lowest": {"date": "2026-12-28", "balance": -100}}
    assert L.forecast_severity(f, TODAY) == "Critical"
    assert L.forecast_severity(dict(f, first_below="2027-01-10"), TODAY) == "High"
    assert L.forecast_severity({"below": False, "first_below": None}, TODAY) is None


# ---------------------------------------------------------------- step 4: margins, items that run out
def test_pu1_items_at_their_reorder_point_by_supplier():
    lines = [{"item_code": "I1", "supplier": "S1", "at_reorder_point": True, "available": 3, "velocity": 7, "amount": 100, "suggested": 5},
             {"item_code": "I2", "supplier": "S1", "at_reorder_point": True, "available": 20, "velocity": 7, "amount": 50, "suggested": 2},
             {"item_code": "I3", "supplier": "S1", "at_reorder_point": False, "available": 1, "velocity": 7, "amount": 10, "suggested": 1},
             {"item_code": "I4", "supplier": None, "at_reorder_point": True, "available": 0, "velocity": 0, "amount": 0, "suggested": 3}]
    g = {x["supplier"]: x for x in L.reorder_groups(lines, {"S1": ["PO1"]})}
    assert g["S1"]["items"] == 2 and g["S1"]["min_days"] == 3 and g["S1"]["value"] == 150 and g["S1"]["drafts"] == 1
    assert g["S1"]["severity"] == "High" and g["S1"]["identity"] == "S1"
    assert g[None]["identity"] == "-" and g[None]["min_days"] == 0 and g[None]["severity"] == "High"


def test_pu1_more_than_a_week_of_cover_is_medium():
    g = L.reorder_groups([{"item_code": "I1", "supplier": "S1", "at_reorder_point": True, "available": 20, "velocity": 7, "amount": 1,
                           "suggested": 1}], {})
    assert g[0]["severity"] == "Medium" and g[0]["min_days"] == 20


def test_fi7_last_week_is_the_monday_week_before():
    assert L.last_week_ref(dt.date(2026, 12, 23)) == dt.date(2026, 12, 16)


# ---------------------------------------------------------------- review of T3 (independent reviewer, 23 Dec)
def test_fi9_months_to_check_keep_an_older_open_month_on_days_one_to_four():
    # review High: on days 1 to 4 the check returned «ok» and closed every open month card; an older month still open dropped away
    got = L.months_to_check(dt.date(2027, 1, 2), dt.datetime(2026, 10, 15, 9, 0), 3)
    # December is not due before 5 January; October (it ended after the switch-on) and November still are
    assert got == [(dt.date(2026, 10, 1), dt.date(2026, 10, 31)), (dt.date(2026, 11, 1), dt.date(2026, 11, 30))]
    got5 = L.months_to_check(dt.date(2027, 1, 5), dt.datetime(2026, 10, 15, 9, 0), 3)
    assert got5[-1] == (dt.date(2026, 12, 1), dt.date(2026, 12, 31)) and len(got5) == 3
    assert L.months_to_check(dt.date(2026, 12, 23), None, 3)[-1] == (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    assert len(L.months_to_check(dt.date(2026, 12, 23), None, 3)) == 3
    assert L.months_to_check(dt.date(2026, 12, 3), dt.datetime(2026, 12, 1, 8, 0), 3) == []     # switched on this month: nothing to close yet


def test_fi2_lateness_uses_the_same_hours_as_its_screen():
    # review Low: the screen rounds to one decimal (2.95 h is 3.0 h, late at 3 h); the card floored it
    r = {"name": "H9", "status": "Pending", "sent_on": NOW - dt.timedelta(hours=2, minutes=57), "amount": 10}
    assert L.handover_problem(r, NOW, 3) is not None


# ---------------------------------------------------------------- FI8: branch expenses against last month at the same day
def test_fi8_the_same_days_of_last_month():
    assert L.month_to_date(dt.date(2026, 12, 23)) == (dt.date(2026, 12, 1), dt.date(2026, 12, 23))
    assert L.same_days_last_month(dt.date(2026, 12, 23)) == (dt.date(2026, 11, 1), dt.date(2026, 11, 23))
    assert L.same_days_last_month(dt.date(2026, 3, 31)) == (dt.date(2026, 2, 1), dt.date(2026, 2, 28))


def test_fi8_over_125_percent_of_last_month():
    assert L.expense_rise(1251, 1000) == 25.1 and L.expense_rise(1250, 1000) is None
    assert L.expense_rise(500, 0) is None and L.expense_rise(0, 0) is None
