"""H4 (D-112) R3: the rule that keeps an inter-entity pair of invoices equal on both books (paris_erp/entity_logic.py, pure Python).

A purchase invoice made from a sales invoice of another entity (ERPNext inter-company) is a COUNTERPART: each of its lines must be a line of
that sales invoice, at the same net price, and all counterparts together may not take more of a line than the sales invoice holds (partial
counterparts are allowed). A sales invoice made from a purchase invoice of another entity is a one-to-one counterpart: the same items, the same
quantities and the same net amounts."""
import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("entity_logic", ROOT / "apps/paris_erp/paris_erp/entity_logic.py")
EL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(EL)

ORIGIN = {"r1": {"item_code": "A", "qty": 3, "net_rate": 700.25}, "r2": {"item_code": "B", "qty": 2, "net_rate": 10}}


def line(link, item, qty, rate):
    return {"link": link, "item_code": item, "qty": qty, "net_rate": rate}


def test_full_counterpart_is_clean():
    assert EL.counterpart_line_problems(ORIGIN, [line("r1", "A", 3, 700.25), line("r2", "B", 2, 10)], {}) == []


def test_partial_counterparts_within_the_origin_are_clean():
    assert EL.counterpart_line_problems(ORIGIN, [line("r1", "A", 1, 700.25)], {}) == []
    assert EL.counterpart_line_problems(ORIGIN, [line("r1", "A", 2, 700.25)], {"r1": 1}) == []


def test_a_changed_price_is_a_problem():
    p = EL.counterpart_line_problems(ORIGIN, [line("r1", "A", 3, 840.30)], {})
    assert p and "price" in p[0]


def test_a_price_within_a_cent_is_not_a_problem():
    assert EL.counterpart_line_problems(ORIGIN, [line("r1", "A", 3, 700.254)], {}) == []


def test_more_than_the_origin_holds_is_a_problem():
    assert EL.counterpart_line_problems(ORIGIN, [line("r1", "A", 5, 700.25)], {})
    assert EL.counterpart_line_problems(ORIGIN, [line("r1", "A", 3, 700.25)], {"r1": 3})          # a second full counterpart
    assert EL.counterpart_line_problems(ORIGIN, [line("r1", "A", 2, 700.25), line("r1", "A", 2, 700.25)], {})   # the same line twice in one


def test_a_line_that_is_not_on_the_origin_is_a_problem():
    assert EL.counterpart_line_problems(ORIGIN, [line(None, "A", 1, 99)], {})
    assert EL.counterpart_line_problems(ORIGIN, [line("other-invoice-row", "A", 1, 700.25)], {})


def test_another_item_on_an_origin_line_is_a_problem():
    assert EL.counterpart_line_problems(ORIGIN, [line("r1", "B", 1, 700.25)], {})


def test_one_to_one_counterpart_equal_totals_is_clean():
    o = [{"item_code": "A", "qty": 2, "net_amount": 1600}, {"item_code": "B", "qty": 1, "net_amount": 5}]
    c = [{"item_code": "B", "qty": 1, "net_amount": 5}, {"item_code": "A", "qty": 1, "net_amount": 800}, {"item_code": "A", "qty": 1, "net_amount": 800}]
    assert EL.one_to_one_problems(o, c) == []


def test_one_to_one_counterpart_with_another_amount_or_quantity_is_a_problem():
    o = [{"item_code": "A", "qty": 2, "net_amount": 1600}]
    assert EL.one_to_one_problems(o, [{"item_code": "A", "qty": 2, "net_amount": 1800}])
    assert EL.one_to_one_problems(o, [{"item_code": "A", "qty": 3, "net_amount": 1600}])
    assert EL.one_to_one_problems(o, [{"item_code": "A", "qty": 2, "net_amount": 1600}, {"item_code": "C", "qty": 1, "net_amount": 1}])
    assert EL.one_to_one_problems(o, [])


def test_made_from_is_decided_by_the_older_document():
    assert EL.made_from("2026-12-13 10:00:01.5", "2026-12-13 10:00:00.1") is True      # the counterpart is newer: made from the origin
    assert EL.made_from("2026-12-13 10:00:00.1", "2026-12-13 10:00:01.5") is False


def test_companies_named_reads_every_place_a_method_takes_a_company():
    assert EL.companies_named({"company": "B"}) == ["B"]
    assert EL.companies_named({"args": '{"company": "B", "party": "X"}'}) == ["B"]
    assert EL.companies_named({"args": {"company": "B"}}) == ["B"]
    assert EL.companies_named({"filters": '{"company": "B", "from_date": "2026-01-01"}'}) == ["B"]
    assert EL.companies_named({"filters": '{"company": ["A", "B"]}'}) == ["A", "B"]
    assert EL.companies_named({"filters": [["company", "=", "B"]]}) == ["B"]
    assert EL.companies_named({"filters": [["GL Entry", "company", "in", ["A", "B"]]]}) == ["A", "B"]
    assert EL.companies_named({"company": "A", "filters": {"company": "A"}}) == ["A"]
    assert EL.companies_named({"filters": "not json", "args": None}) == []
    assert EL.companies_named(None) == []
