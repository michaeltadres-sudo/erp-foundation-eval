"""F30 SUPPLIER SCORECARD (D-086): the pure rules of supplier_score_logic.py (no Frappe). Run: python3 -m pytest -q tests/paris/test_supplier_score_logic.py
Written first (red until supplier_score_logic.py exists). Fake data only.
Covered: settings defaults / validation; each metric with its numerator and denominator; missing data is "no data" (None), never a fake 0;
F13 / F31 absent -> "غير متاح"; the score (weights, renormalised over the metrics that have data); the cost view (margin, balance, claims) only
for a cost viewer and the score of a non-cost viewer computed without the margin; deterministic ranking and ties; the lot ledger attribution."""
import json
import pathlib
import random
import sys

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import lot_ledger as LL  # noqa: E402
from paris_erp import supplier_score_logic as L  # noqa: E402

S27 = "Summer 2027"
W27 = "Winter 2027"


def cfg(**kw):
    return L.norm_settings(dict(kw))


# ------------------------------------------------------------------ settings
def test_defaults_when_missing_or_blank():
    c = cfg()
    assert c == {k: float(v) for k, v in L.DEFAULTS.items()}
    assert cfg(ssc_w_sell="", ssc_margin_target=None) == c


def test_documented_defaults():
    assert L.DEFAULTS == {"ssc_w_sell": 35, "ssc_w_margin": 25, "ssc_w_return": 15, "ssc_w_ontime": 15, "ssc_w_defect": 10,
                          "ssc_margin_target": 40, "ssc_return_cap": 20, "ssc_grace_days": 0}


@pytest.mark.parametrize("bad", [{"ssc_w_sell": -1}, {"ssc_w_sell": "abc"}, {"ssc_w_margin": 101}, {"ssc_margin_target": 0},
                                 {"ssc_return_cap": 0}, {"ssc_return_cap": 150}, {"ssc_grace_days": -2}, {"ssc_grace_days": 61},
                                 {"ssc_w_sell": 0, "ssc_w_margin": 0, "ssc_w_return": 0, "ssc_w_ontime": 0, "ssc_w_defect": 0}])
def test_bad_settings_refused(bad):
    with pytest.raises(ValueError):
        cfg(**bad)


def test_stored_text_numbers_accepted():
    assert cfg(ssc_w_sell="50", ssc_grace_days="3")["ssc_w_sell"] == 50.0


# ------------------------------------------------------------------ fractions: numerator / denominator, no fake 0
def test_fraction_has_numerator_and_denominator():
    f = L.fraction(3, 4)
    assert f == {"num": 3, "den": 4, "value": 0.75, "status": "ok"}


def test_fraction_without_denominator_is_no_data_not_zero():
    f = L.fraction(0, 0)
    assert f["value"] is None and f["status"] == "no_data" and f["value"] != 0


def test_not_available_label():
    f = L.not_available()
    assert f["status"] == "not_available" and f["label"] == "غير متاح" and f["value"] is None


# ------------------------------------------------------------------ attribution through the lot ledger (F2)
def buy(inv, qty, price, supplier="SUP-A", season=S27, item="M1", wh="Main", date="2027-03-01"):
    return dict(type="purchase", invoice=inv, date=date, qty=qty, price=price, item=item, wh=wh, season=season, supplier=supplier)


def sell(sid, qty, price, item="M1", wh="Main", **kw):
    return dict(type="sale", id=sid, line=sid + "-1", qty=qty, price=price, item=item, wh=wh, customer="Walk-in", **kw)


def ledger(*events):
    led = LL.Ledger().apply(list(events))
    return led.lots, led.cons, led.returned_to_supplier


def test_aggregate_from_real_ledger():
    lots, cons, ret = ledger(buy("PR-1", 10, 100), sell("S1", 4, 250), dict(type="purchase_return", invoice="PR-1", qty=2, item="M1", wh="Main"),
                             buy("PR-2", 5, 80, supplier="SUP-B", item="M2"), sell("S2", 5, 60, item="M2"))
    agg = L.aggregate(lots, cons, ret)
    a = agg[("SUP-A", S27)]
    assert (a["received"], a["returned"], a["sold"], a["revenue"], a["cost"]) == (10, 2, 4, 1000, 400)
    b = agg[("SUP-B", S27)]
    assert (b["received"], b["returned"], b["sold"], b["revenue"], b["cost"]) == (5, 0, 5, 300, 400)


def test_sale_return_lowers_sold():
    lots, cons, ret = ledger(buy("PR-1", 10, 100), sell("S1", 4, 250), dict(type="sale_return", against_line="S1-1", qty=1, item="M1", wh="Main"))
    assert L.aggregate(lots, cons, ret)[("SUP-A", S27)]["sold"] == 3


def test_internal_unknown_and_surplus_are_not_a_supplier():
    lots, cons, ret = ledger(dict(type="count", item="M1", wh="Main", qty=5), sell("S1", 2, 100),
                             dict(type="count_to", item="M9", wh="Main", qty_after=4, opening=True, ref="SR-1", price=10))
    assert L.aggregate(lots, cons, ret) == {}


def test_internal_sale_not_counted_as_sold():
    lots, cons, ret = ledger(buy("PR-1", 10, 100), sell("S1", 3, 100, internal=True), sell("S2", 2, 200))
    assert L.aggregate(lots, cons, ret)[("SUP-A", S27)]["sold"] == 2


def test_company_warehouses_filter():
    lots, cons, ret = ledger(buy("PR-1", 10, 100, wh="Main"), buy("PR-2", 7, 100, wh="Other co"))
    agg = L.aggregate(lots, cons, ret, whs={"Main"})
    assert agg[("SUP-A", S27)]["received"] == 10


def test_negative_stock_sale_has_no_supplier():
    lots, cons, ret = ledger(sell("S1", 2, 100))
    assert L.aggregate(lots, cons, ret) == {}


# ------------------------------------------------------------------ on time against the PO date
def line(sup, season, posted, schedule):
    return {"supplier": sup, "season": season, "posting_date": posted, "schedule_date": schedule}


def test_on_time_counts_and_grace():
    lines = [line("SUP-A", S27, "2027-03-01", "2027-03-01"), line("SUP-A", S27, "2027-03-05", "2027-03-03"),
             line("SUP-A", S27, "2027-03-02", None)]
    assert L.on_time(lines) == {("SUP-A", S27): {"on_time": 1, "lines": 2, "undated": 1}}
    assert L.on_time(lines, grace_days=2)[("SUP-A", S27)]["on_time"] == 2


# ------------------------------------------------------------------ rows and score
def agg_row(received=10, returned=0, sold=5, revenue=1000.0, cost=600.0):
    return {"received": received, "returned": returned, "sold": sold, "revenue": revenue, "cost": cost}


def test_row_metrics_have_num_den():
    rows = L.build_rows({("SUP-A", S27): agg_row(received=10, returned=2, sold=4)}, {("SUP-A", S27): {"on_time": 3, "lines": 4, "undated": 0}})
    m = rows[0]["metrics"]
    assert m["sell_through"] == {"num": 4, "den": 8, "value": 0.5, "status": "ok"}         # sold / (received - returned)
    assert m["return_rate"] == {"num": 2, "den": 10, "value": 0.2, "status": "ok"}
    assert m["on_time"] == {"num": 3, "den": 4, "value": 0.75, "status": "ok"}
    assert m["margin"] == {"num": 400.0, "den": 1000.0, "value": 0.4, "status": "ok"}


def test_missing_on_time_is_no_data():
    rows = L.build_rows({("SUP-A", S27): agg_row()}, {})
    assert rows[0]["metrics"]["on_time"]["status"] == "no_data" and rows[0]["metrics"]["on_time"]["value"] is None


def test_no_sales_margin_is_no_data_not_zero():
    rows = L.build_rows({("SUP-A", S27): agg_row(sold=0, revenue=0, cost=0)}, {})
    assert rows[0]["metrics"]["margin"]["value"] is None
    assert rows[0]["metrics"]["sell_through"]["value"] == 0.0           # a real 0: pieces received, none sold


def test_all_returned_sell_through_is_no_data():
    rows = L.build_rows({("SUP-A", S27): agg_row(received=4, returned=4, sold=0, revenue=0, cost=0)}, {})
    assert rows[0]["metrics"]["sell_through"]["status"] == "no_data"


def test_supplier_with_only_on_time_lines_gets_a_row():
    rows = L.build_rows({}, {("SUP-C", S27): {"on_time": 1, "lines": 1, "undated": 0}})
    assert rows[0]["supplier"] == "SUP-C" and rows[0]["metrics"]["sell_through"]["status"] == "no_data"


def test_f13_f31_absent_show_not_available():
    rows = L.build_rows({("SUP-A", S27): agg_row()}, {}, price_changes=None, defects=None)
    m = rows[0]["metrics"]
    assert m["price_changes"]["status"] == "not_available" and m["price_changes"]["label"] == "غير متاح"
    assert m["defect_rate"]["status"] == "not_available" and m["defect_rate"]["label"] == "غير متاح"


def test_f13_f31_present_counts():
    rows = L.build_rows({("SUP-A", S27): agg_row(received=10)}, {}, price_changes={("SUP-A", S27): 2}, defects={("SUP-A", S27): 1})
    m = rows[0]["metrics"]
    assert m["price_changes"] == {"value": 2, "status": "ok"}
    assert m["defect_rate"] == {"num": 1, "den": 10, "value": 0.1, "status": "ok"}
    rows = L.build_rows({("SUP-B", S27): agg_row()}, {}, price_changes={}, defects={})
    assert rows[0]["metrics"]["price_changes"] == {"value": 0, "status": "ok"}              # F13 on the site, no change: a real 0


def test_score_formula():
    c = cfg()
    rows = L.build_rows({("SUP-A", S27): agg_row(received=10, returned=2, sold=4, revenue=1000, cost=800)},
                        {("SUP-A", S27): {"on_time": 3, "lines": 4, "undated": 0}})
    s = L.score(rows[0], c, with_cost=True)
    # sell 0.5, margin 0.2/0.4 = 0.5, returns 1 - 0.2/0.2 = 0, on time 0.75; defects not available (weight left out)
    expect = 100 * (35 * 0.5 + 25 * 0.5 + 15 * 0 + 15 * 0.75) / (35 + 25 + 15 + 15)
    assert s["value"] == round(expect, 1)
    assert [u["metric"] for u in s["used"]] == ["sell_through", "margin", "return_rate", "on_time"]
    assert s["basis"] == "with_margin"


def test_score_without_cost_leaves_margin_out():
    c = cfg()
    rows = L.build_rows({("SUP-A", S27): agg_row(received=10, returned=0, sold=10, revenue=1000, cost=2000)}, {})
    s = L.score(rows[0], c, with_cost=False)
    assert "margin" not in [u["metric"] for u in s["used"]] and s["basis"] == "without_margin"
    assert s["value"] == 100.0           # sell 1, returns 1 (no margin: the loss would have lowered it)
    assert L.score(rows[0], c, with_cost=True)["value"] < 100.0


def test_negative_margin_goodness_is_zero_and_above_target_is_one():
    c = cfg()
    assert L.goodness("margin", -0.5, c) == 0.0
    assert L.goodness("margin", 0.9, c) == 1.0
    assert L.goodness("return_rate", 0.5, c) == 0.0
    assert L.goodness("sell_through", 1.3, c) == 1.0


def test_defects_in_score_only_when_available():
    c = cfg()
    rows = L.build_rows({("SUP-A", S27): agg_row()}, {}, defects={("SUP-A", S27): 0})
    assert "defect_rate" in [u["metric"] for u in L.score(rows[0], c, with_cost=True)["used"]]


def test_zero_weight_metric_left_out():
    c = cfg(ssc_w_margin=0)
    rows = L.build_rows({("SUP-A", S27): agg_row()}, {})
    assert "margin" not in [u["metric"] for u in L.score(rows[0], c, with_cost=True)["used"]]


def test_no_data_at_all_gives_no_score():
    c = cfg()
    rows = L.build_rows({("SUP-A", S27): agg_row(received=3, returned=3, sold=0, revenue=0, cost=0)}, {})
    rows[0]["metrics"]["return_rate"] = L.fraction(0, 0)
    s = L.score(rows[0], c, with_cost=True)
    assert s["value"] is None and s["used"] == []


# ------------------------------------------------------------------ the scorecard: cost view, ranking
def data():
    agg = {("SUP-B", S27): agg_row(sold=8), ("SUP-A", S27): agg_row(sold=8), ("SUP-C", W27): agg_row(received=0, returned=0, sold=0, revenue=0, cost=0),
           ("SUP-D", S27): agg_row(sold=2)}
    return agg, {}


def test_ties_ranked_by_supplier_then_season():
    agg, ot = data()
    out = L.scorecard(agg, ot, cfg(), with_cost=True)
    assert [r["supplier"] for r in out] == ["SUP-A", "SUP-B", "SUP-D", "SUP-C"]
    assert [r["rank"] for r in out] == [1, 2, 3, None]
    assert out[0]["score"]["value"] == out[1]["score"]["value"]


def test_order_of_input_does_not_matter():
    agg, ot = data()
    a = L.scorecard(agg, ot, cfg(), with_cost=True)
    items = list(agg.items())
    random.Random(7).shuffle(items)
    b = L.scorecard(dict(items), ot, cfg(), with_cost=True)
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def test_non_cost_view_has_no_money_anywhere():
    agg, ot = data()
    out = L.scorecard(agg, ot, cfg(), with_cost=False, balances={"SUP-A": 1500.0}, claims={("SUP-A", S27): 120.0})
    text = json.dumps(out, ensure_ascii=False, default=str)
    for word in L.COST_KEYS:
        assert f'"{word}"' not in text, word
    assert all(r["score"]["basis"] == "without_margin" for r in out if r["score"]["value"] is not None)


def test_cost_view_has_margin_balance_claims():
    agg, ot = data()
    out = L.scorecard(agg, ot, cfg(), with_cost=True, balances={"SUP-A": 1500.0}, claims={("SUP-A", S27): 120.0})
    a = [r for r in out if r["supplier"] == "SUP-A"][0]
    assert a["balance"] == 1500.0 and a["claims"] == 120.0 and a["metrics"]["margin"]["status"] == "ok"
    d = [r for r in out if r["supplier"] == "SUP-D"][0]
    assert d["balance"] is None and d["claims"] == 0                 # no GL row: no data; claims are a real 0 (the ledger ran)


def test_season_and_supplier_filter():
    agg, ot = data()
    out = L.scorecard(agg, ot, cfg(), with_cost=True, season=W27)
    assert [r["supplier"] for r in out] == ["SUP-C"]
    out = L.scorecard(agg, ot, cfg(), with_cost=True, supplier="SUP-D")
    assert [r["supplier"] for r in out] == ["SUP-D"]


def test_labels_arabic():
    for k in ("title", "supplier", "season", "score", "rank", "sell_through", "margin", "return_rate", "defect_rate", "on_time", "price_changes",
              "balance", "claims", "no_data", "not_available"):
        assert L.LABELS_AR[k]
    assert L.LABELS_AR["not_available"] == "غير متاح"
