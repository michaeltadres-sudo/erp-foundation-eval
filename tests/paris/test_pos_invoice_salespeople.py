"""The «fast» sales invoice, part 3: two salespeople on the same item (design paris-erp/invoice-design.md, F5 gap). The cart merged the same
item_code into one line; now a piece joins a line only when the item, its salesperson and its discount are all the same, and «فصل قطعة» splits a
line. The server already takes several rows of one item: commission per row (sales_team_logic, below) and stock on a real site
(tests/paris/f5_runtime_attacks.py two_salespeople_same_item_*)."""
import importlib.util
import pathlib

from pos_pure_js import js, page, run

_P = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp" / "sales_team_logic.py"
_spec = importlib.util.spec_from_file_location("sales_team_logic_inv", _P)
SL = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SL)


def L(code, sp=None, disc=0, discAmt=0, qty=1):
    return {"item_code": code, "sp": sp, "disc": disc, "discAmt": discAmt, "qty": qty, "price": 100}


def _fn(name):
    s = page()
    i = s.index(f"function {name}(")
    return s[i:s.find("\n\t}\n", i)]


def test_same_item_same_salesperson_no_discount_merges():
    assert run(f"mergeIndex({js([L('A'), L('B')])}, 'B', null, null)") == 1
    assert run(f"mergeIndex({js([L('A', sp='SA1')])}, 'A', null, 'SA1')") == 0         # the line's own salesperson is the invoice's


def test_another_salesperson_or_a_discount_makes_a_line_of_its_own():
    assert run(f"mergeIndex({js([L('A', sp='SA1')])}, 'A', null, 'SA2')") == -1
    assert run(f"mergeIndex({js([L('A', disc=10)])}, 'A', null, null)") == -1
    assert run(f"mergeIndex({js([L('A', discAmt=20)])}, 'A', null, null)") == -1
    assert run(f"mergeIndex({js([L('A', sp='SA1'), L('A')])}, 'A', null, null)") == 1


def test_split_line_gives_one_piece_a_line_of_its_own():
    got = run(f"""(() => {{ const ls = {js([L('A', sp='SA1', disc=5, qty=3)])}; const i = splitLine(ls, 0, 'k2');
        return [i, ls.map((l) => [l.item_code, l.qty, l.sp, l.disc, l.k || null])]; }})()""")
    assert got == [1, [["A", 2, "SA1", 5, None], ["A", 1, "SA1", 5, "k2"]]]
    assert run(f"splitLine({js([L('A')])}, 0, 'k')") == -1


def test_each_line_keeps_its_salesperson_in_the_payload_and_lines_have_a_key():
    bp = _fn("buildPayload")
    assert "sales_person: lineSp(c, l)" in bp
    ai = _fn("addItem")
    assert "mergeIndex(" in ai and "newKey()" in ai
    s = page()
    assert "function lineByKey(" in s and "S.sel === l.k" in _fn("renderCart")


def test_salespeople_on_the_copy_once_or_under_each_line():
    assert run("spPlacement(['منى', 'منى', null])") == {"once": "منى", "perLine": False}
    assert run("spPlacement(['منى', 'أحمد'])") == {"once": "", "perLine": True}
    one = run("receiptHtml({lines: [{title: 'X', qty: 1, price: 10, unit: 10, sp: 'منى'}, {title: 'Y', qty: 1, price: 10, unit: 10, sp: 'منى'}], total: 20})")
    two = run("receiptHtml({lines: [{title: 'X', qty: 1, price: 10, unit: 10, sp: 'منى'}, {title: 'X', qty: 1, price: 10, unit: 10, sp: 'أحمد'}], total: 20})")
    assert one.count("البيّاع: منى") == 1
    assert two.count("البيّاع: منى") == 1 and two.count("البيّاع: أحمد") == 1 and two.index("البيّاع: منى") < two.index("الإجمالي")


def test_server_rows_of_one_item_keep_each_salesperson():
    assert SL.resolve_lines(["SA1", "SA2"], None, {"SA1", "SA2"}, True) == ["SA1", "SA2"]
    assert SL.resolve_lines([None, "SA2"], "SA1", {"SA1", "SA2"}, True) == ["SA1", "SA2"]


def test_commission_of_two_salespeople_on_one_item_in_one_invoice():
    sales = [{"sales_person": "SA1", "branch": "W", "qty": 1, "net_amount": 100, "posting_date": "2026-12-25", "invoice": "S1", "row": "r1", "item_code": "A"},
             {"sales_person": "SA2", "branch": "W", "qty": 1, "net_amount": 90, "posting_date": "2026-12-25", "invoice": "S1", "row": "r2", "item_code": "A"}]
    rules = [{"sales_person": "SA1", "basis": "Per Piece", "rate": 5, "valid_from": "2026-12-01", "creation": "1"},
             {"sales_person": "SA2", "basis": "Percent", "rate": 10, "valid_from": "2026-12-01", "creation": "1"}]
    rep = SL.report(sales, [], rules, {})
    rows = {r["sales_person"]: (r["pieces_sold"], r["sales_value"], r["commission_due"]) for r in rep["rows"]}
    assert rows == {"SA1": (1, 100.0, 5.0), "SA2": (1, 90.0, 9.0)}
    assert SL.totals_match(rep)
