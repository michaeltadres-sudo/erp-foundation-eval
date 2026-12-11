"""OFF-1 / D-090 pure rules of the cashier's exact-mobile customer lookup (paris_erp/customer_lookup_logic.py, no Frappe).
Written BEFORE the code. Runs with: python3 -m pytest -v tests/paris/test_customer_lookup.py"""
import datetime
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import customer_lookup_logic as L  # noqa: E402

D = datetime.date


@pytest.mark.parametrize("raw,want", [("01012345678", "01012345678"), (" 0101 234-5678 ", "01012345678"),
                                      ("٠١٠١٢٣٤٥٦٧٨", "01012345678")])
def test_CL1_exact_mobile_is_normalised(raw, want):
    assert L.exact_mobile(raw) == want


@pytest.mark.parametrize("raw", ["", None, "0101", "0101234567", "010123456789", "0101234567%", "%", "_", "01012345678 OR 1=1",
                                 "Ahmed", "01312345678", ["01012345678"], {"a": 1}, 1012345678, True, "*", "0101234567*"])
def test_CL2_partial_wildcard_name_or_non_text_is_refused(raw):
    assert L.exact_mobile(raw) is None


def test_CL3_no_debt():
    assert L.debt_summary([], D(2026, 12, 11)) == {"outstanding": 0.0, "oldest_unpaid_days": None, "overdue": False, "overdue_days": 0}


def test_CL4_oldest_unpaid_age_and_overdue_warning():
    rows = [(D(2026, 11, 30), D(2026, 12, 30), 50.0), (D(2026, 11, 1), D(2026, 12, 1), 100.5), (D(2026, 12, 10), D(2026, 12, 10), 20.0)]
    r = L.debt_summary(rows, D(2026, 12, 11))
    assert r == {"outstanding": 170.5, "oldest_unpaid_days": 40, "overdue": True, "overdue_days": 10}


def test_CL5_not_overdue_before_due_date_and_paid_rows_ignored():
    rows = [(D(2026, 12, 1), D(2026, 12, 20), 30.0), (D(2026, 10, 1), D(2026, 10, 5), 0.0)]
    r = L.debt_summary(rows, D(2026, 12, 11))
    assert (r["outstanding"], r["oldest_unpaid_days"], r["overdue"], r["overdue_days"]) == (30.0, 10, False, 0)


def test_CL6_no_due_date_counts_posting_date_as_due():
    r = L.debt_summary([(D(2026, 12, 1), None, 10.0)], D(2026, 12, 11))
    assert r["overdue"] is True and r["overdue_days"] == 10


def test_CL7_loyalty_value():
    assert L.loyalty_value(50, 0.5) == 25.0 and L.loyalty_value(0, 3) == 0.0 and L.loyalty_value(-5, 1) == 0.0


def test_CL8_result_has_exactly_the_d090_fields():
    r = L.shape("CUST-1", "Fake Name", "01012345678", L.debt_summary([], D(2026, 12, 11)), 10, 5.0, "LP")
    assert set(r) == {"customer", "customer_name", "mobile", "outstanding", "oldest_unpaid_days", "overdue", "overdue_days",
                      "loyalty_program", "loyalty_points", "loyalty_value"}


def test_CL9_rate_limit_window():
    assert L.within_limit(1, 6) and L.within_limit(6, 6) and not L.within_limit(7, 6) and not L.within_limit(1, 0)


def test_CL10_limits_default_and_config_can_only_lower():
    assert L.limits({}) == (6, 60)
    assert L.limits({"paris_customer_lookup_per_minute": 2, "paris_customer_lookup_per_hour": 10}) == (2, 10)
    assert L.limits({"paris_customer_lookup_per_minute": 500, "paris_customer_lookup_per_hour": 9999}) == (6, 60)
    assert L.limits({"paris_customer_lookup_per_minute": "x"}) == (6, 60)


def test_CL11_mask_for_log():
    assert L.mask_mobile("01012345678") == "0101****678"
    assert L.mask_mobile("abc") == "***"
