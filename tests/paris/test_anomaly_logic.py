"""F15 (D-083) pure rules for 'الحاجات الغريبة': deterministic, no Frappe. Written before the code (tests first)."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "apps", "paris_erp"))

from paris_erp import anomaly_logic as A  # noqa: E402

T0 = dt.datetime(2026, 12, 10, 12, 0, 0)


def inv(name, minutes=0, **kw):
    row = {"name": name, "customer": "C1", "walk_in": False, "pos_profile": "P1", "branch": "WA", "grand_total": 500.0,
           "items": [("IT1", 1), ("IT2", 2)], "created": T0 + dt.timedelta(minutes=minutes), "owner": "cash1@x", "docstatus": 1, "is_return": 0,
           "additional_discount_percentage": 0, "line_discounts": [0, 0]}
    row.update(kw)
    return row


def test_rules_have_defaults_and_ten_rules():
    ids = [r["id"] for r in A.RULES]
    assert ids == ["dup_invoice", "high_discount", "many_cancels", "return_no_original", "below_cost", "price_edited",
                   "cash_diff_repeat", "stock_adjust", "after_close", "outside_hours"]
    assert {r["id"] for r in A.RULES if r["cost"]} == {"below_cost", "stock_adjust"}
    for r in A.RULES:
        assert r["label_ar"] and r["label_en"]


def test_settings_fields_and_defaults():
    f = A.settings_fields()
    assert "anomaly_dup_invoice_on" in f and "anomaly_dup_invoice_threshold" in f and "anomaly_work_start" in f and "anomaly_work_end" in f
    s = A.read_settings({})
    assert s["rules"]["dup_invoice"] == {"on": True, "threshold": 10.0}
    assert s["work_start"] == 8 * 60 and s["work_end"] == 23 * 60
    s = A.read_settings({"anomaly_dup_invoice_on": 0, "anomaly_dup_invoice_threshold": 3, "anomaly_work_start": 420})
    assert s["rules"]["dup_invoice"] == {"on": False, "threshold": 3.0} and s["work_start"] == 420


def test_bad_threshold_falls_back_to_bounds():
    s = A.read_settings({"anomaly_high_discount_threshold": -5, "anomaly_many_cancels_threshold": 10 ** 9})
    assert s["rules"]["high_discount"]["threshold"] >= 0
    assert s["rules"]["many_cancels"]["threshold"] <= 1000


def test_duplicate_invoices_within_minutes():
    out = A.dup_invoice([inv("S1"), inv("S2", 4), inv("S3", 30)], 10)
    assert len(out) == 1
    f = out[0]
    assert f["rule"] == "dup_invoice" and [d[1] for d in f["documents"]] == ["S1", "S2"] and f["actor"] == "cash1@x" and f["branch"] == "WA"
    assert "cash1@x" in f["people"]


def test_duplicate_needs_same_items_amount_customer_and_till():
    rows = [inv("S1"), inv("S2", 2, grand_total=501), inv("S3", 3, items=[("IT1", 1)]), inv("S4", 4, customer="C2"), inv("S5", 5, pos_profile="P2")]
    assert A.dup_invoice(rows, 10) == []


def test_duplicate_item_order_does_not_matter_and_returns_cancelled_skipped():
    assert len(A.dup_invoice([inv("S1"), inv("S2", 1, items=[("IT2", 2), ("IT1", 1)])], 10)) == 1
    assert A.dup_invoice([inv("S1"), inv("S2", 1, is_return=1)], 10) == []
    assert A.dup_invoice([inv("S1"), inv("S2", 1, docstatus=2)], 10) == []


def test_duplicate_walk_in_single_line_not_flagged():
    rows = [inv("S1", walk_in=True, items=[("IT1", 1)]), inv("S2", 1, walk_in=True, items=[("IT1", 1)])]
    assert A.dup_invoice(rows, 10) == []
    rows = [inv("S1", walk_in=True), inv("S2", 1, walk_in=True)]
    assert len(A.dup_invoice(rows, 10)) == 1


def test_high_discount_compounds_invoice_and_line():
    assert A.high_discount([inv("S1", additional_discount_percentage=10, line_discounts=[12, 0])], 20)   # 1 - .9*.88 = 20.8 %
    assert A.high_discount([inv("S1", additional_discount_percentage=10, line_discounts=[5, 0])], 20) == []
    assert A.high_discount([inv("S1", line_discounts=[50], is_return=1)], 20) == []
    assert A.high_discount([inv("S1", line_discounts=[50], docstatus=2)], 20)        # a cancel later does not erase it


def test_high_discount_counts_a_flat_amount():
    # review F15 #8: 400 off a 1000 invoice is 40 % although no percentage field is set
    assert A.high_discount([inv("S1", line_discounts=[0], list_total=1000, after_discount=600)], 20)
    assert A.high_discount([inv("S1", line_discounts=[0], list_total=1000, after_discount=900)], 20) == []
    assert A.high_discount([inv("S1", line_discounts=[0], list_total=0, after_discount=0)], 20) == []      # no list price: nothing to compare


def test_defaults_cover_every_setting():
    # review F15 #2: a fresh site stores every rule on, at its documented threshold
    d = A.defaults()
    assert set(d) == set(A.settings_fields())
    assert all(d[f"anomaly_{r['id']}_on"] == 1 for r in A.RULES)
    s = A.read_settings(d)
    assert all(s["rules"][r["id"]]["on"] for r in A.RULES)


def test_many_cancels_per_user_and_day():
    ev = [{"kind": "cancel", "doctype": "Sales Invoice", "name": f"S{i}", "user": "acc@x", "branch": "WA", "day": "2026-12-10", "shift": None}
          for i in range(3)]
    out = A.many_cancels(ev, 3)
    assert len(out) == 1 and out[0]["actor"] == "acc@x" and len(out[0]["documents"]) == 3
    assert A.many_cancels(ev[:2], 3) == []


def test_many_cancels_per_shift():
    ev = [{"kind": "return", "doctype": "Sales Invoice", "name": f"R{i}", "user": f"c{i}@x", "branch": "WA", "day": "2026-12-10", "shift": "OP1"}
          for i in range(3)]
    out = A.many_cancels(ev, 3)
    assert len(out) == 1 and set(out[0]["people"]) == {"c0@x", "c1@x", "c2@x"}


def test_return_without_original_or_other_branch():
    rows = [{"name": "R1", "branch": "WA", "owner": "c@x", "return_against": None, "original_branch": None, "approval_used": False},
            {"name": "R2", "branch": "WA", "owner": "c@x", "return_against": "S9", "original_branch": "WB", "approval_used": False},
            {"name": "R3", "branch": "WA", "owner": "c@x", "return_against": "S8", "original_branch": "WA", "approval_used": False},
            {"name": "R4", "branch": "WA", "owner": "c@x", "return_against": "S7", "original_branch": "WB", "approval_used": True}]
    assert [f["documents"][0][1] for f in A.return_no_original(rows)] == ["R1", "R2"]


def line(inv_name="S1", **kw):
    row = {"invoice": inv_name, "branch": "WA", "owner": "c@x", "item_code": "IT1", "net_rate": 80.0, "incoming_rate": 100.0, "is_return": 0,
           "is_free": 0, "price_list_rate": 100.0, "rate": 100.0, "discount_percentage": 0}
    row.update(kw)
    return row


def test_below_cost_is_a_cost_rule_and_ignores_free_returns_and_unknown_cost():
    out = A.below_cost([line(), line(item_code="IT2")], 0)
    assert len(out) == 1 and out[0]["cost"] and len(out[0]["documents"]) == 1
    assert "100" not in out[0]["evidence"] and "80" not in out[0]["evidence"]         # the evidence text holds no figure
    assert A.below_cost([line(is_free=1), line(is_return=1), line(incoming_rate=0), line(net_rate=100)], 0) == []
    assert A.below_cost([line(net_rate=95)], 10) == []                                  # within the owner's tolerance


def test_price_edited_against_the_price_list():
    assert A.price_edited([line(rate=90)], 1)
    assert A.price_edited([line(rate=90, discount_percentage=10)], 1) == []
    assert A.price_edited([line(rate=99.995)], 0) == []                                 # rounding
    assert A.price_edited([line(price_list_rate=0, rate=5)], 1) == []
    assert not A.price_edited([line(rate=90)], 1)[0]["cost"]


def test_cash_difference_repeated_keys_on_latest_closing():
    cl = [{"name": f"CL{i}", "user": "c@x", "branch": "WA", "day": f"2026-12-0{i + 4}", "difference": d} for i, d in enumerate([5, 0, -3, 0.001])]
    out = A.cash_diff_repeat(cl, 2, "2026-12-10")
    assert len(out) == 1 and out[0]["key"].startswith("cash_diff_repeat:c@x:CL2")
    assert A.cash_diff_repeat(cl, 3, "2026-12-10") == []
    old = [{"name": "CL0", "user": "c@x", "branch": "WA", "day": "2026-11-01", "difference": 5}] + cl[2:]
    assert A.cash_diff_repeat(old, 2, "2026-12-10") == []                                # outside the 7 days


def test_stock_adjustments_listed_but_not_opening_or_setup():
    docs = [{"doctype": "Stock Reconciliation", "name": "SR1", "branch": "WA", "owner": "s@x", "value": 50, "is_opening": 0, "during_setup": 0},
            {"doctype": "Stock Reconciliation", "name": "SR2", "branch": "WA", "owner": "s@x", "value": 50, "is_opening": 1, "during_setup": 0},
            {"doctype": "Stock Entry", "name": "SE1", "branch": "WA", "owner": "s@x", "value": 5, "is_opening": 0, "during_setup": 1},
            {"doctype": "Stock Entry", "name": "SE2", "branch": None, "owner": "s@x", "value": 5, "is_opening": 0, "during_setup": 0}]
    out = A.stock_adjust(docs, 0)
    assert [f["documents"][0][1] for f in out] == ["SR1", "SE2"] and all(f["cost"] for f in out)
    assert out[1]["branch"] is None                     # several warehouses: no branch, chain-wide readers only
    assert [f["documents"][0][1] for f in A.stock_adjust(docs, 10)] == ["SR1"]


def test_after_close():
    closings = [{"name": "CL1", "pos_profile": "P1", "period_start": T0 - dt.timedelta(hours=10), "period_end": T0 + dt.timedelta(hours=2),
                 "closed_at": T0 + dt.timedelta(hours=3)}]
    ev = [{"doctype": "Sales Invoice", "name": "S1", "kind": "cancel", "user": "acc@x", "pos_profile": "P1", "branch": "WA",
           "posted": T0, "at": T0 + dt.timedelta(hours=5)},
          {"doctype": "Sales Invoice", "name": "S2", "kind": "cancel", "user": "acc@x", "pos_profile": "P1", "branch": "WA",
           "posted": T0, "at": T0 + dt.timedelta(hours=1)},
          {"doctype": "Sales Invoice", "name": "S3", "kind": "cancel", "user": "acc@x", "pos_profile": "P2", "branch": "WB",
           "posted": T0, "at": T0 + dt.timedelta(hours=5)}]
    out = A.after_close(ev, closings)
    assert [f["documents"][0][1] for f in out] == ["S1"] and set(out[0]["people"]) == {"acc@x"}


def test_outside_hours_and_midnight_window():
    acts = [{"doctype": "Sales Invoice", "name": "S1", "user": "c@x", "branch": "WA", "at": T0.replace(hour=2)},
            {"doctype": "Sales Invoice", "name": "S2", "user": "c@x", "branch": "WA", "at": T0.replace(hour=12)},
            {"doctype": "Sales Invoice", "name": "S3", "user": "Administrator", "branch": "WA", "at": T0.replace(hour=2)}]
    out = A.outside_hours(acts, 480, 1380)
    assert len(out) == 1 and out[0]["documents"] == [["Sales Invoice", "S1"]]
    # a window that crosses midnight: 10:00 to 03:00 (02:00 is inside, 03:00 is not)
    assert [d[1] for f in A.outside_hours(acts, 600, 180) for d in f["documents"]] == []
    late = [dict(acts[0], at=T0.replace(hour=3))]
    assert A.outside_hours(late, 600, 180)


def test_keys_are_stable_and_change_with_the_facts():
    a = A.dup_invoice([inv("S1"), inv("S2", 4)], 10)[0]["key"]
    b = A.dup_invoice([inv("S2", 4), inv("S1")], 10)[0]["key"]
    assert a == b and len(a) <= 140
    k1 = A.price_edited([line(rate=90)], 1)[0]["key"]
    k2 = A.price_edited([line(rate=80)], 1)[0]["key"]
    assert k1 != k2          # a later edit of the evidence is a new row, the first one stays


def viewer(**kw):
    v = {"user": "mgr@x", "owner": False, "may_view": True, "chain": False, "branches": {"WA"}, "sees_cost": False}
    v.update(kw)
    return v


def finding(**kw):
    f = {"rule": "high_discount", "branch": "WA", "people": ["c@x"], "cost": False, "actor": "c@x"}
    f.update(kw)
    return f


def test_visibility_rules():
    assert A.visible(finding(), viewer())
    assert not A.visible(finding(branch="WB"), viewer())                       # another branch
    assert not A.visible(finding(branch=None), viewer())                       # chain-wide item
    assert not A.visible(finding(people=["MGR@x"]), viewer())                  # about himself, any case
    assert not A.visible(finding(cost=True), viewer())                         # cost rule
    assert A.visible(finding(cost=True, branch=None), viewer(chain=True, sees_cost=True))
    assert not A.visible(finding(people=["mgr@x"]), viewer(chain=True, sees_cost=True))     # accountants too
    assert not A.visible(finding(), viewer(may_view=False))
    assert A.visible(finding(people=["mgr@x"], cost=True, branch=None), viewer(owner=True, may_view=False, branches=set()))


def test_owner_message_has_only_a_count():
    msg = A.owner_message(7, "2026-12-10")
    assert "7" in msg and "2026-12-10" in msg and len(msg) < 300
    assert A.owner_message(0, "2026-12-10") is None


def test_run_rules_respects_on_off():
    data = {"invoices": [inv("S1"), inv("S2", 4)]}
    s = A.read_settings({"anomaly_dup_invoice_on": 0})
    assert A.run_rules(data, s, "2026-12-10") == []
    s = A.read_settings({})
    assert [f["rule"] for f in A.run_rules(data, s, "2026-12-10")] == ["dup_invoice"]
