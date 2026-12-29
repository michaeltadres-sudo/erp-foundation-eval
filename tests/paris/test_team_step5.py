"""TEAM-1 build step 5 (design 2.4, the sales manager): SA1 a branch's net sales yesterday under 60 % (Medium) or 40 % (High) of the
same weekday's average over the 4 weeks before, with at least 3 of those days sold and an average of 2,000 or more; SA2 a branch day
whose discounts are 15 % or more of what was sold before the discounts, with sales of 2,000 or more (D1). Both from the daily report's own
calculators (daily_report_logic.sales_block and discount_block, on the trusted rows). Once SA2 is built, the per-invoice unusual
discount of F15 is left to it (RI1's COVERED_BY). Runtime: tests/paris/team_runtime_attacks.py."""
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


def test_the_sales_manager():
    t = L()
    assert {m["id"]: m["checks"] for m in t.MANAGERS}["sales"] == ("SA1", "SA2")
    assert '"SA1": sa1' in CH and '"SA2": sa2' in CH


def test_sa1_the_drop_against_the_same_weekday():
    t = L()
    assert t.sales_drop_severity(500, [2000, 2100, 1900, 2000]) == "High"          # 25 % of 2,000
    assert t.sales_drop_severity(1000, [2000, 2100, 1900, 2000]) == "Medium"       # 50 %
    assert t.sales_drop_severity(1500, [2000, 2100, 1900, 2000]) is None           # 75 %
    assert t.sales_drop_severity(100, [2000, 2000]) is None                         # fewer than 3 past days sold
    assert t.sales_drop_severity(100, [1500, 1500, 1500, 1500]) is None             # average under 2,000
    assert t.sales_drop_severity(100, [3000, 0, 3000, 3000]) == "High"             # a closed day is not counted as a day sold


def test_sa2_the_day_discount():
    t = L()
    assert t.discount_severity(500, 2500) == "Medium"          # 500 of 3,000 before discounts = 16.7 %
    assert t.discount_severity(300, 2700) is None              # 10 %
    assert t.discount_severity(500, 1500) is None              # sales under 2,000
    assert t.discount_pct(500, 2500) == 16.7


def test_both_read_the_daily_reports_calculators():
    sa1 = _fn(CH, "sa1")
    assert "DRL.sales_block(" in sa1 and "net_total" in sa1 and "L.sales_drop_severity(" in sa1 and "add_days(" in sa1
    sa2 = _fn(CH, "sa2")
    assert "DRL.discount_block(" in sa2 and "DR._trusted_children(" in sa2 and '"Sales Invoice Item"' in sa2 and "L.discount_severity(" in sa2
    assert "started_on" in sa2
    t = L()
    # D-072 (review 1 #2): SA2 sees the day, F15's unusual discount one invoice; RI1 keeps the rule and leaves out only a branch day SA2 raised
    assert "high_discount" in t.ri1_rules(["high_discount"], {"SA2", "RI1"})


def test_review_1_fixes():
    sa1 = _fn(CH, "sa1")
    assert '"POS Closing Entry"' in sa1 and '"PARIS Sync Issue"' in sa1 and "complete" in sa1 and "notes" in sa1     # 1: a branch not closed
    ri1 = _fn(CH, "ri1")
    assert 'L.card_key("SA2"' in ri1 and '"high_discount"' in ri1                                                  # 2
    sa2 = _fn(CH, "sa2")
    assert "قبل الخصم" in sa2 and 'add_days(ctx["today"], -1)' in sa2 and "_where(br)" in sa2                       # 3, 4, 7
    assert '"SA1": "paris_erp.daily_report"' in CH and '"SA2": "paris_erp.daily_report"' in CH                       # 6
