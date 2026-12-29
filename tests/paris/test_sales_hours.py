"""D-146 (owner, 26 Dec 2026, «حطهم»): SALES BY HOUR and the first CHARTS («البيع بالساعة», /desk/paris-sales-hours). Read only.
For a range of days (at most 62, never after today): the invoices and the net sales in each hour of the day (0 to 23), the busiest hour,
and the net sales of each day as a line. The gate is the daily report's own (paris_erp.daily_report.has_permission: the same action, the
branch rule, the blind count, D-036), so it shows no branch and no figure the daily report would not. The page draws
the two charts with Frappe's own chart. Runtime: tests/paris/sales_hours_runtime_attacks.py."""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
SH = (APP / "sales_hours.py").read_text(encoding="utf-8") if (APP / "sales_hours.py").exists() else ""
PAGE = APP / "paris_erp/page/paris_sales_hours"


def _logic():
    s = importlib.util.spec_from_file_location("shl", APP / "sales_hours_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_the_hours_and_the_days():
    L = _logic()
    rows = [{"hour": 13, "is_return": 0, "total": 100}, {"hour": 13, "is_return": 0, "total": 50}, {"hour": 20, "is_return": 1, "total": -30},
            {"hour": 9, "is_return": 0, "total": 10}]
    h = L.by_hour(rows)
    assert len(h) == 24 and [x["hour"] for x in h] == list(range(24))
    assert h[13] == {"hour": 13, "invoices": 2, "returns": 0, "net": 150.0} and h[20] == {"hour": 20, "invoices": 0, "returns": 1, "net": -30.0}
    assert L.busiest(h) == 13 and L.busiest(L.by_hour([])) is None
    d = L.by_day([{"day": "2026-12-02", "total": 5}, {"day": "2026-12-02", "total": 5}], "2026-12-01", "2026-12-03")
    assert d == [{"day": "2026-12-01", "net": 0.0}, {"day": "2026-12-02", "net": 10.0}, {"day": "2026-12-03", "net": 0.0}]


def test_the_range():
    L = _logic()
    assert L.parse_range("2026-12-01", "2026-12-31", "2026-12-31") == ("2026-12-01", "2026-12-31")
    assert L.parse_range(None, None, "2026-12-31") == ("2026-12-25", "2026-12-31")          # the last 7 days by default
    for a, b in (("2026-12-10", "2026-12-01"), ("2026-10-01", "2026-12-31"), ("2026-12-01", "2027-01-01"), ("x", "2026-12-01")):
        try:
            L.parse_range(a, b, "2026-12-31")
        except ValueError:
            continue
        raise AssertionError((a, b))


def test_the_server_uses_the_daily_reports_gate_and_shows_no_cost():
    assert '@frappe.whitelist(methods=["GET"])\ndef get_sales_by_hour(' in SH
    g = SH[SH.index("def get_sales_by_hour("):]
    assert "DR.has_permission(" in g and g.index("DR.has_permission(") < g.index("frappe.db.sql(")
    assert "profiles_of_branches(" in g and "docstatus = 1" in g
    for bad in ("valuation", "incoming_rate", "buying", "margin", "cost"):
        assert bad not in SH.lower(), bad


def test_the_page_and_the_menu():
    meta = json.loads((PAGE / "paris_sales_hours.json").read_text(encoding="utf-8"))
    assert meta["name"] == "paris-sales-hours" and {r["role"] for r in meta["roles"]} == {"System Manager"}
    js = (PAGE / "paris_sales_hours.js").read_text(encoding="utf-8")
    assert 'frappe.xcall("paris_erp.sales_hours.get_sales_by_hour"' in js and '"GET"' in js
    assert "new frappe.Chart(" in js and "escape_html" in js and "أكتر ساعة بيع" in js
    menu = (APP / "menu_logic.py").read_text(encoding="utf-8")
    line = [x for x in menu.splitlines() if '"paris-sales-hours"' in x][0]
    assert '"reports", "s"' in line and "(O,)" in line


def test_an_offline_sale_counts_at_the_hour_it_was_made():
    # review 29 Dec (D-146, finding 11): a synced offline sale's posting time is the sync time; its own hour is paris_offline_created_at
    g = SH[SH.index("def get_sales_by_hour("):]
    assert "paris_offline_created_at" in g and "coalesce(" in g


def test_an_offline_sale_counts_on_the_day_it_was_made():
    # second review 29 Dec (finding 6): the day too, not only the hour, and the range is on that day
    g = SH[SH.index("def get_sales_by_hour("):]
    assert "date(coalesce(paris_offline_created_at" in g
