"""TEAM-1 T7 step 1 (D-139, design 2.4, 2.13 T7): customers CU1, strategy SG1, and learning mode (learning cards are never sent). Tests first."""
import datetime as dt
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
sys.path.insert(0, str(ROOT.parent))
from paris_erp import team_logic as L  # noqa: E402


def test_learning_checks_of_the_design():
    assert set(L.LEARNING) == {"CU2", "MK1", "MK3", "SG2"}
    assert all(L.CHECKS[c]["learning"] for c in L.LEARNING) and not L.CHECKS["SG1"]["learning"] and not L.CHECKS["CU1"]["learning"]


def test_cu1_reservations_past_their_pickup_date_by_branch():
    today = dt.date(2026, 12, 23)
    rows = [{"name": "D1", "branch": "A", "pickup_date": dt.date(2026, 12, 22), "deposit_amount": 100},
            {"name": "D2", "branch": "A", "pickup_date": "2026-12-20", "deposit_amount": 50},
            {"name": "D3", "branch": "B", "pickup_date": dt.date(2026, 12, 23), "deposit_amount": 70},       # due today: not late yet
            {"name": "D4", "branch": "B", "pickup_date": None, "deposit_amount": 70}]
    got = L.late_reservations(rows, today)
    assert got == [{"branch": "A", "count": 2, "deposits": 150.0, "names": ["D1", "D2"], "oldest": dt.date(2026, 12, 20)}]
    assert L.reservations_headline(2, 150) == "2 حجز عدى معاد استلامه، وعليهم عربون 150"


def test_sg1_who_rose_and_who_fell():
    rank = {"A": {"position": 1}, "B": {"position": 2}, "C": {"position": 3}}
    prev = {"A": {"position": 2}, "B": {"position": 1}, "C": {"position": 3}}
    assert L.rank_moves(rank, prev) == (["A"], ["B"])
    assert L.rank_moves(rank, rank) == ([], [])
    # D-072 (review of this piece): the headline names the month; a month with no move makes no card (sg1)
    assert L.rank_headline(1, 1, "2026-11") == "ترتيب الفروع شهر 2026-11: فرع طلع وفرع نزل"
    assert L.rank_headline(2, 1, "2026-11") == "ترتيب الفروع شهر 2026-11: 2 فروع طلعت وفرع نزل"


def test_t7_routes():
    assert L.route("deposits") == "/app/paris-deposit" and L.route("branch_rank") == "/desk/paris-branch-rank"


# ---------------------------------------------------------------- review fixes (23 Dec)
def test_catch_up_is_due_when_no_good_run_since_its_period_began():
    d = dt.date(2026, 3, 2)
    assert L.catch_up_due("M", d, dt.datetime(2026, 2, 25, 9, 0))               # a tap on Feb 25, Mar 1 missed: runs Mar 2
    assert not L.catch_up_due("M", d, dt.datetime(2026, 3, 1, 8, 0))
    assert L.catch_up_due("M", d, None)
    sat = dt.date(2026, 12, 19)                                                # a Saturday
    assert L.catch_up_due("W", dt.date(2026, 12, 21), dt.datetime(2026, 12, 18, 9, 0))
    assert not L.catch_up_due("W", dt.date(2026, 12, 21), dt.datetime(2026, 12, 19, 8, 0))
    assert L.catch_up_due("W", sat, dt.datetime(2026, 12, 18, 9, 0))


def test_late_reservations_skip_a_date_that_cannot_be_read():
    assert L.late_reservations([{"name": "X", "branch": "A", "pickup_date": "not a date", "deposit_amount": 1}], dt.date(2026, 12, 23)) == []


def test_learning_results_never_change_the_morning_state():
    res = [{"check_id": "FI1", "outcome": "ok", "complete": True}, {"check_id": "CU2", "outcome": "cards", "complete": True},
           {"check_id": "MK1", "outcome": "failed", "complete": False}]
    assert L.without_learning(res) == [res[0]]
