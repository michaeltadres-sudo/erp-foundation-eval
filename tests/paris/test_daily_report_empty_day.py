"""The owner's remark (24 Dec, coordinator queue item 4): the daily report opens on today, and on a day with no sale it showed only zeros.
Now, when no branch shown sold anything that day, the server also says the last earlier day that had a sale in those same branches
(last_sales_day, read with the same branch scope as the report, never another branch), and the page says so in one line with a button
that opens that day. Runtime: tests/paris/daily_report_empty_day_runtime_attacks.py."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
DR = (APP / "daily_report.py").read_text(encoding="utf-8")
JS = (APP / "paris_erp/page/paris_daily_report/paris_daily_report.js").read_text(encoding="utf-8")


def test_the_server_says_the_last_day_with_a_sale():
    g = DR[DR.index("def get_daily_report("):]
    g = g[:g.index("\n\n\n")] if "\n\n\n" in g else g
    assert '"last_sales_day"' in g and "_last_sales_day(shown, d)" in g
    f = DR[DR.index("def _last_sales_day("):DR.index("def get_daily_report(")]
    assert "profiles_of_branches(" in f and '"<"' in f and "docstatus" in f and "is_return" in f


def test_the_page_offers_that_day():
    assert "last_sales_day" in JS and "آخر يوم فيه بيع" in JS and "مفيش بيع" in JS
    assert "day.set_value(" in JS


def test_the_damaged_goods_filter_reads_in_arabic():
    """Coordinator queue item 4 (24 Dec): the damaged goods page's status filter showed the English status names; the values sent stay the
    server's own."""
    js = (APP / "paris_erp/page/paris_damaged/paris_damaged.js").read_text(encoding="utf-8")
    f = js[js.index('fieldname: "status"'):js.index("change: () => load()", js.index('fieldname: "status"'))]
    for value, label in (("Recorded", "متسجلة"), ("Claimed from supplier", "مطالبة من المورد"), ("To sell as defective", "تتباع كمعيب"), ("Written off", "اتشطبت")):
        assert f'{{ label: "{label}", value: "{value}" }}' in f, value
    assert '{ label: "كل الحالات", value: "" }' in f
