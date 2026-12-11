"""F2 SUP-PL (top-15 #3): supplier profit / loss and claim report, P-09 rules, docs/PARIS_FIFO_SUPPLIER_CLAIM_STUDY.md (section refs in brackets).
Pure Python (no Frappe): python3 -m pytest -v tests/paris/test_supplier_claim_logic.py. Written first; red until lot_ledger.py exists.
Worked examples: the study's fake example 1.6 (A 10 at 200, 4 sold at 350, B 10 at 150, 6 sold at 180 -> claim 120, compensation 300) and 'bought at 400 then at 200'."""
import json
import pathlib
import sys

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import lot_ledger as LL  # noqa: E402

MAIN, BR1, BR2 = "Main", "BR1", "BR2"


def buy(inv, date, qty, price, item="M1", wh=MAIN, season="Summer 2027", supplier="SUP-A", **kw):
    return dict(type="purchase", invoice=inv, date=date, qty=qty, price=price, item=item, wh=wh, season=season, supplier=supplier, **kw)


def sell(sid, qty, price, item="M1", wh=MAIN, customer="Walk-in", **kw):
    return dict(type="sale", id=sid, line=sid + "-1", qty=qty, price=price, item=item, wh=wh, customer=customer, **kw)


def ledger(*events):
    return LL.Ledger().apply(list(events))


def claims(led, **kw):
    return led.claim_rows("owner", **kw)


# ---- study 1.6 [FT-04 / FT-05]
def study_example():
    return [buy("PI-A", "2027-03-01", 10, 200), sell("S1", 4, 350), buy("PI-B", "2027-04-01", 10, 150), sell("S2", 6, 180)]


def test_study_example_claim_is_120_on_lot_A():
    rows = claims(ledger(*study_example()))
    assert len(rows) == 1
    r = rows[0]
    assert (r["invoice"], r["qty"], r["lot_cost"], r["sale_price"], r["difference"], r["claim"]) == ("PI-A", 6, 200, 180, 20, 120)


def test_sales_above_lot_cost_are_not_claims():
    led = ledger(buy("PI-A", "2027-03-01", 10, 200), sell("S1", 4, 350))
    assert claims(led) == []


def test_fifo_oldest_lot_first_even_after_cheaper_lot_arrives():
    led = ledger(buy("PI-A", "2027-03-01", 2, 200), buy("PI-B", "2027-04-01", 5, 150), sell("S1", 3, 170))
    rows = {r["invoice"]: r for r in claims(led)}
    assert rows["PI-A"]["qty"] == 2 and rows["PI-A"]["claim"] == 60       # lot A: 2 x (200-170)
    assert "PI-B" not in rows                                              # the third piece came from B at 150: sold above cost


def test_400_then_200_loss_on_the_dear_lot_is_not_hidden():
    led = ledger(buy("PI-1", "2027-03-01", 10, 400), buy("PI-2", "2027-04-01", 10, 200), sell("S1", 3, 250))
    r = claims(led)
    assert len(r) == 1 and r[0]["invoice"] == "PI-1" and r[0]["lot_cost"] == 400 and r[0]["claim"] == 3 * 150
    assert r[0]["last_purchase_price"] == 200                              # owner version: last purchase price beside the lot cost (P-09 13:48)


def test_moving_average_would_hide_it():
    # control: the average of 10@400 and 10@200 is 300 and a sale at 250 would show a loss of 50 per piece, FIFO shows 150 on the old lot
    assert (10 * 400 + 10 * 200) / 20 == 300


# ---- P-09 rule: only sales to customers at a loss or at cost
def test_sale_exactly_at_cost_is_included_with_difference_zero():       # D-F4 (assumed: include)
    r = claims(ledger(buy("PI-A", "2027-03-01", 5, 100), sell("S1", 2, 100)))
    assert len(r) == 1 and r[0]["difference"] == 0 and r[0]["claim"] == 0


def test_gift_or_zero_price_sale_excluded_by_default():                  # D-F4 (assumed: exclude, listed)
    led = ledger(buy("PI-A", "2027-03-01", 5, 100), sell("S1", 2, 0))
    assert claims(led) == []
    assert [x["reason"] for x in led.excluded_rows()] == ["zero price (gift)"]


def test_internal_wholesale_to_another_entity_excluded_and_original_lot_follows():
    ev = [buy("PI-A", "2027-03-01", 10, 200),
          sell("INT1", 4, 150, wh=MAIN, customer="DONNA", internal=True, to_wh="DONNA-WH"),     # internal wholesale at a loss
          sell("EXT1", 3, 120, wh="DONNA-WH", customer="Walk-in")]                              # the buyer sells externally at a loss
    led = ledger(*ev)
    r = claims(led)
    assert [(x["invoice"], x["qty"], x["claim"], x["sale_price"]) for x in r] == [("PI-A", 3, 240, 120)]
    assert [x["reason"] for x in led.excluded_rows()] == ["internal customer"]


def test_branch_transfer_is_not_a_sale_and_keeps_lot_identity():          # FT-07 / FT-08
    ev = [buy("PI-A", "2027-03-01", 4, 200), buy("PI-B", "2027-04-01", 10, 150),
          dict(type="transfer", item="M1", frm=MAIN, to=BR1, qty=6),
          sell("S1", 5, 140, wh=BR1)]
    led = ledger(*ev)
    assert led.stock(BR1, "M1") == [("PI-A", 0), ("PI-B", 1)] or led.stock(BR1, "M1") == [("PI-B", 1)]
    got = {x["invoice"]: (x["qty"], x["claim"]) for x in claims(led)}
    assert got == {"PI-A": (4, 4 * 60), "PI-B": (1, 10)}                    # not one blended 183.33 lot
    assert led.stock(MAIN, "M1") == [("PI-B", 8)] and led.stock(BR1, "M1") == [("PI-B", 1)]


def test_same_price_rebuy_is_a_separate_lot_FT06():
    led = ledger(buy("PI-A", "2027-03-01", 3, 100), buy("PI-B", "2027-04-01", 3, 100), sell("S1", 4, 90))
    assert {x["invoice"]: x["qty"] for x in claims(led)} == {"PI-A": 3, "PI-B": 1}
    assert led.price_drops() == []                                          # E-5: no drop row


# ---- returns [R-4, E-2, D-F5]
def test_sales_return_reverses_the_claim_row_and_piece_goes_back_to_old_lot():
    ev = [buy("PI-A", "2027-03-01", 2, 200), buy("PI-B", "2027-04-01", 5, 150), sell("S1", 2, 170),
          dict(type="sale_return", against_line="S1-1", qty=1, wh=BR1)]
    led = ledger(*ev)
    assert [(x["invoice"], x["qty"]) for x in claims(led)] == [("PI-A", 1)]
    assert led.stock(BR1, "M1") == [("PI-A", 1)]                            # cross-branch return keeps the original lot id (E-3)


def test_partial_return_of_two_lot_line_is_pro_rata_D_F5():
    ev = [buy("PI-A", "2027-03-01", 2, 200), buy("PI-B", "2027-04-01", 2, 190), sell("S1", 4, 100),
          dict(type="sale_return", against_line="S1-1", qty=2, wh=MAIN)]
    got = {x["invoice"]: x["qty"] for x in claims(ledger(*ev))}
    assert got == {"PI-A": 1, "PI-B": 1}


def test_full_return_leaves_no_claim():
    ev = [buy("PI-A", "2027-03-01", 2, 200), sell("S1", 2, 100), dict(type="sale_return", against_line="S1-1", qty=2, wh=MAIN)]
    assert claims(ledger(*ev)) == []


def test_purchase_return_removes_from_its_own_lot_and_is_not_a_sale():
    ev = [buy("PI-A", "2027-03-01", 5, 200), buy("PI-B", "2027-04-01", 5, 150), dict(type="purchase_return", item="M1", wh=MAIN, qty=2, invoice="PI-B"), sell("S1", 5, 100)]
    led = ledger(*ev)
    assert led.stock(MAIN, "M1") == [("PI-B", 3)]
    assert {x["invoice"]: x["qty"] for x in claims(led)} == {"PI-A": 5}


# ---- counts, negative stock [R-7, O-9]
def test_count_shortage_is_shrinkage_never_claimed_and_surplus_has_no_supplier():
    ev = [buy("PI-A", "2027-03-01", 5, 200), dict(type="count", item="M1", wh=MAIN, qty=-2), dict(type="count", item="M1", wh=MAIN, qty=1), sell("S1", 4, 100)]
    led = ledger(*ev)
    r = claims(led)
    assert [(x["invoice"], x["qty"]) for x in r] == [("PI-A", 3)]           # 2 shrunk, 3 left of A, then the surplus piece is not a supplier lot
    assert any(x["reason"] == "count surplus (no supplier)" for x in led.excluded_rows())
    assert led.shrinkage == [("PI-A", 2)]


def test_sale_beyond_stock_flagged_never_claimed():
    led = ledger(buy("PI-A", "2027-03-01", 1, 200), sell("S1", 3, 100))
    assert [(x["invoice"], x["qty"]) for x in claims(led)] == [("PI-A", 1)]
    assert led.problems == [("negative stock", "S1-1", 2)]


# ---- opening lots [D-F10]
def test_opening_lot_with_unknown_invoice_is_excluded_and_listed():
    led = ledger(buy("OPEN-1", "2027-01-01", 5, 100, supplier="UNKNOWN"), sell("S1", 2, 50))
    assert claims(led) == []
    assert [x["reason"] for x in led.excluded_rows()] == ["unknown supplier (opening lot)"]


# ---- season from the purchase invoice [P-09 rule 4]
def test_season_comes_from_the_lot_not_from_the_sale_date():
    ev = [buy("PI-W", "2027-09-01", 2, 300, season="Winter 2027"), buy("PI-S", "2027-03-01", 2, 100, season="Summer 2027"),
          sell("S1", 1, 50, item="M2"), ]
    ev = [buy("PI-S", "2027-03-01", 2, 100, season="Summer 2027", item="M2"), buy("PI-W", "2027-09-01", 2, 300, season="Winter 2027", item="M3"),
          sell("S1", 2, 50, item="M2"), sell("S2", 2, 100, item="M3")]
    led = ledger(*ev)
    assert {x["invoice"] for x in claims(led, season="Summer 2027")} == {"PI-S"}
    assert {x["invoice"] for x in claims(led, season="Winter 2027")} == {"PI-W"}
    assert claims(led, season="Winter 2027")[0]["season"] == "Winter 2027"


def test_supplier_filter_and_per_supplier_grouping():
    led = ledger(buy("PI-A", "2027-03-01", 2, 100, supplier="SUP-A"), buy("PI-B", "2027-03-01", 2, 100, item="M2", supplier="SUP-B"),
                 sell("S1", 2, 50), sell("S2", 2, 50, item="M2"))
    assert {x["supplier"] for x in claims(led)} == {"SUP-A", "SUP-B"}
    assert {x["supplier"] for x in claims(led, supplier="SUP-B")} == {"SUP-B"}


# ---- the two versions [6.5]
OWNER_COLS = {"supplier", "model", "item", "size", "colour", "season", "invoice", "invoice_date", "qty", "lot_cost", "last_purchase_price", "effective_price", "sale_price",
              "difference", "claim", "revenue", "margin", "branch", "customer"}
SUPPLIER_COLS = {"model", "item", "size", "colour", "season", "invoice", "invoice_date", "qty", "purchase_price", "sale_price", "difference", "claim"}


def versions_ledger():
    return ledger(buy("PI-A", "2027-03-01", 10, 200, size="M", colour="Red", model="STYLE-9"), buy("PI-B", "2027-04-01", 10, 150, size="M", colour="Red", model="STYLE-9"),
                  sell("S1", 6, 180, wh=MAIN, customer="CUST-77"))


def test_owner_version_columns_include_lot_cost_and_last_purchase_price():
    r = versions_ledger().claim_rows("owner")[0]
    assert OWNER_COLS <= set(r)
    assert r["lot_cost"] == 200 and r["last_purchase_price"] == 150 and r["branch"] == MAIN and r["customer"] == "CUST-77"
    assert r["revenue"] == 6 * 180 and r["margin"] == 6 * (180 - 200)


def test_supplier_version_has_exactly_the_allowed_columns_and_no_profit():
    r = versions_ledger().claim_rows("supplier")[0]
    assert set(r) == SUPPLIER_COLS
    assert (r["invoice"], r["invoice_date"], r["purchase_price"], r["sale_price"], r["qty"], r["claim"]) == ("PI-A", "2027-03-01", 200, 180, 6, 120)
    for bad in ("margin", "revenue", "profit", "branch", "customer", "lot_cost", "last_purchase_price", "supplier", "wh"):
        assert bad not in r
    assert "oldest first" in LL.CONVENTION_LINE


def test_supplier_version_leaks_nothing_of_the_other_suppliers_or_internal_rows():
    led = ledger(buy("PI-A", "2027-03-01", 4, 200), buy("PI-X", "2027-03-01", 4, 90, item="M2", supplier="SUP-B"),
                 sell("S1", 2, 150), sell("S2", 2, 50, item="M2"), sell("S3", 2, 100, customer="DONNA", internal=True))
    text = json.dumps(led.claim_rows("supplier", supplier="SUP-A"))
    assert "PI-X" not in text and "DONNA" not in text and "S3" not in text and "SUP-B" not in text


def test_unknown_version_refused():
    with pytest.raises(ValueError):
        LL.Ledger().claim_rows("public")


# ---- price-drop compensation table [6.4]
def test_study_price_drop_300():
    led = ledger(*study_example())
    d = led.price_drops()
    assert len(d) == 1
    r = d[0]
    assert (r["old_invoice"], r["old_price"], r["new_invoice"], r["new_price"], r["remaining_qty"], r["difference"], r["compensation"], r["status"]) == ("PI-A", 200, "PI-B", 150, 6, 50, 300, "Proposed")
    assert r["later"] == {"sold_qty": 6, "sold_avg_price": 180, "returned_to_supplier": 0, "in_stock": 0}


def test_price_drop_400_to_200_across_all_warehouses():
    led = ledger(buy("PI-1", "2027-03-01", 10, 400), dict(type="transfer", item="M1", frm=MAIN, to=BR1, qty=4), buy("PI-2", "2027-04-01", 10, 200))
    r = led.price_drops()[0]
    assert r["remaining_qty"] == 10 and r["compensation"] == 2000


def test_price_drop_rules_rise_other_supplier_stack():
    led = ledger(buy("PI-1", "2027-03-01", 5, 100), buy("PI-2", "2027-04-01", 5, 150),               # rise: nothing
                 buy("PI-3", "2027-05-01", 5, 90, supplier="SUP-B"),                                 # other supplier: nothing
                 buy("PI-4", "2027-06-01", 5, 80))                                                    # same supplier: vs PI-1 (100) and PI-2 (150)
    d = {(r["old_invoice"], r["new_invoice"]): r["compensation"] for r in led.price_drops()}
    assert d == {("PI-1", "PI-4"): 5 * 20, ("PI-2", "PI-4"): 5 * 70}


def test_price_drop_ignores_lots_with_no_pieces_left_and_other_models():
    led = ledger(buy("PI-1", "2027-03-01", 2, 100), sell("S1", 2, 500), buy("PI-2", "2027-04-01", 2, 50), buy("PI-3", "2027-04-02", 2, 10, item="M9", model="OTHER"))
    assert led.price_drops() == []


def test_model_key_links_recoded_items():                                # D-F11
    led = ledger(buy("PI-1", "2027-03-01", 2, 100, item="M1-OLD", model="STYLE-1"), buy("PI-2", "2027-04-01", 2, 60, item="M1-NEW", model="STYLE-1"))
    assert led.price_drops()[0]["compensation"] == 80


def test_agreed_compensation_changes_claim_price_no_double_recovery_R9_FT29():
    ev = [buy("PI-1", "2027-03-01", 10, 400), buy("PI-2", "2027-04-01", 10, 200),
          dict(type="agree_compensation", old_invoice="PI-1", item="M1", qty=10, new_price=200), sell("S1", 3, 250)]
    led = ledger(*ev)
    assert claims(led) == []                                              # 250 > effective 200
    assert led.price_drops()[0]["status"] == "Agreed"
    ev2 = ev[:2] + [sell("S0", 2, 150)] + ev[2:3] + [sell("S1", 3, 250)]  # two pieces sold BEFORE the agreement keep the old price
    r = claims(ledger(*ev2))
    assert [(x["qty"], x["effective_price"], x["claim"]) for x in r] == [(2, 400, 500)]


def test_rejected_compensation_leaves_claim_at_old_price():
    led = ledger(*study_example(), dict(type="reject_compensation", old_invoice="PI-A", item="M1"))
    assert led.price_drops()[0]["status"] == "Rejected"
    assert claims(led)[0]["claim"] == 120


def test_partial_agreement_applies_to_that_many_pieces():
    ev = [buy("PI-1", "2027-03-01", 10, 400), buy("PI-2", "2027-04-01", 10, 200), dict(type="agree_compensation", old_invoice="PI-1", item="M1", qty=4, new_price=200),
          sell("S1", 6, 250)]
    r = claims(ledger(*ev))
    assert [(x["qty"], x["effective_price"], x["claim"]) for x in r] == [(2, 400, 300)]       # 4 pieces at 200 (no claim), 2 at 400


# ---- input hygiene and determinism
def test_replay_is_deterministic():
    a, b = ledger(*study_example()), ledger(*study_example())
    assert a.claim_rows("owner") == b.claim_rows("owner") and a.price_drops() == b.price_drops()
    assert LL.snapshot_hash(a.claim_rows("supplier")) == LL.snapshot_hash(b.claim_rows("supplier"))


def test_unknown_event_type_refused():
    with pytest.raises(ValueError):
        ledger(dict(type="mystery"))


def test_negative_or_zero_quantity_refused():
    with pytest.raises(ValueError):
        ledger(buy("PI-A", "2027-03-01", 0, 100))


# ---- events from stock ledger rows (adapter, pure part)
def test_events_from_ledger_rows():
    rows = [
        dict(seq=1, voucher_type="Purchase Invoice", voucher_no="PI-A", detail="d1", item="M1", wh=MAIN, qty=10, supplier="SUP-A", posting_date="2027-03-01", net_rate=200, season="Summer 2027",
             is_return=0, internal_supplier=0, inter_company_ref=None),
        dict(seq=2, voucher_type="Sales Invoice", voucher_no="SI-1", detail="s1", item="M1", wh=MAIN, qty=-3, net_rate=150, customer="C1", is_return=0, internal_customer=0, return_against=None),
        dict(seq=3, voucher_type="Sales Invoice", voucher_no="SI-2", detail="s2", item="M1", wh=BR1, qty=1, is_return=1, return_against="SI-1", against_detail="s1", customer="C1"),
        dict(seq=4, voucher_type="Stock Entry", voucher_no="SE-1", detail="t1", item="M1", wh=MAIN, qty=-2, se_type="Material Transfer", s_warehouse=MAIN, t_warehouse=BR1),
        dict(seq=5, voucher_type="Stock Entry", voucher_no="SE-1", detail="t1", item="M1", wh=BR1, qty=2, se_type="Material Transfer", s_warehouse=MAIN, t_warehouse=BR1),
        dict(seq=6, voucher_type="Stock Entry", voucher_no="SE-2", detail="c1", item="M1", wh=MAIN, qty=-1, se_type="Material Issue"),
    ]
    ev = LL.events_from_ledger(rows)
    assert [e["type"] for e in ev] == ["purchase", "sale", "sale_return", "transfer", "count"]       # the transfer's two legs make ONE event
    assert ev[0]["price"] == 200 and ev[0]["season"] == "Summer 2027" and ev[0]["invoice"] == "PI-A"
    assert ev[2]["against_line"] == "s1" and ev[1]["line"] == "s1" and ev[1]["price"] == 150
    led = LL.Ledger().apply(ev)
    assert sum(n for _, n in led.stock(BR1, "M1")) == 3       # 2 transferred + 1 returned, all slots of lot PI-A
    assert {i for i, _ in led.stock(BR1, "M1")} == {"PI-A"}


# ---- access (static: Frappe is not available here)
REP = PKG / "paris_erp" / "report" / "paris_supplier_claim"


def test_report_files_exist_and_roles_are_owner_chain_only():
    j = json.loads((REP / "paris_supplier_claim.json").read_text())
    assert j["report_type"] == "Script Report" and j["module"] == "PARIS ERP"
    roles = {r["role"] for r in j["roles"]}
    assert roles <= {"System Manager", "Accounts Manager"}
    assert not roles & {"PARIS Cashier", "PARIS Branch Manager", "Sales User", "Stock User", "Purchase User", "Stock Manager", "Purchase Manager"}


def test_report_code_demands_owner_and_pur_view_and_holds_no_secret():
    src = (REP / "paris_supplier_claim.py").read_text()
    assert "is_owner" in src and "sees_cost" in src and "PermissionError" in src
    assert "lot_ledger" in src
    assert "Repost Item Valuation" in src or "provisional" in src.lower()


def test_cost_census_words_cover_the_lot_ledger():                      # study 2.6: stock_queue / fifo / queue
    src = (PKG / "cost_guard.py").read_text()
    assert "stock_queue" in src.split("CENSUS_WORDS")[1].split("\n")[0]
