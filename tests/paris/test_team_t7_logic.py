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
    assert L.rank_headline(1, 1) == "ترتيب الفروع الشهر اللي فات: فرع طلع وفرع نزل"
    assert L.rank_headline(0, 0) == "ترتيب الفروع الشهر اللي فات: نفس الترتيب"
    assert L.rank_headline(2, 1) == "ترتيب الفروع الشهر اللي فات: 2 فروع طلعت وفرع نزل"


def test_t7_routes():
    assert L.route("deposits") == "/app/paris-deposit" and L.route("branch_rank") == "/desk/paris-branch-rank"
