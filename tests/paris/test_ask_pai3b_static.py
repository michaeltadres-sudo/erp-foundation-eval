"""PAI-3b (D-136): static checks of the new Ask PARIS readers in ask.py and of the page. Written before the code."""
import ast
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")
PY = os.path.join(APP, "ask.py")
HTML = os.path.join(APP, "public", "html", "ask.html")


def _read(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def _fn(name):
    src = _read(PY)
    tree = ast.parse(src)
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return ast.get_source_segment(src, n)
    raise AssertionError(name)


def test_answer_takes_party_and_period_and_checks_them():
    body = _fn("answer")
    assert re.search(r"def answer\(question_id=None, branch=None, party=None, period=None\)", body)
    assert "L.check_period(" in body and "L.check_party(" in body
    assert "BAD_PERIOD" in body and "BAD_PARTY" in body
    # the gate comes before any reader
    assert body.index("_require_reader(") < body.index("BUILDERS[")


def test_still_three_get_methods():
    src = _read(PY)
    wl = re.findall(r"@frappe\.whitelist\(([^)]*)\)\s*\ndef (\w+)", src)
    assert {n for _a, n in wl} == {"questions", "branches", "answer"}
    assert all(a.strip() == 'methods=["GET"]' for a, _n in wl)


def test_new_readers_and_sources():
    src = _read(PY)
    for qid in ("customer_statement", "supplier_statement", "no_sales", "salesperson_target"):
        assert re.search(rf'"{qid}": _\w+', src), qid
        assert re.search(rf'"{qid}": "paris_erp\.\w+"', src), qid


def test_customer_statement_uses_the_statement_feature_gate():
    body = _fn("_customer_statement")
    assert "S._viewer(" in body                              # F11's own STM-VIEW (D-036 included)
    assert "_branch_of_customer" in body                     # a branch-scoped reader: customers sold in his branches only
    assert "_phone" not in body and "mobile" not in body      # never a phone


def test_supplier_statement_is_for_cost_readers_chain_wide():
    body = _fn("_supplier_statement")
    assert "sees_cost(" in body and 'v.get("chain")' in body
    assert "mobile" not in body and "phone" not in body


def test_salesperson_target_reads_the_sales_team_report_as_the_person():
    body = _fn("_salesperson_target")
    assert "sales_team_report(" in body and "values_shown" in body
    assert "commission" not in body


def test_no_sales_counts_pieces_never_value():
    body = _fn("_no_sales")
    assert "has_permission(" in body and "actual_qty" in body
    assert "stock_value" not in body and "valuation" not in body


def test_new_readers_write_nothing_and_never_elevate():
    for name in ("_customer_statement", "_supplier_statement", "_no_sales", "_salesperson_target", "_find_party"):
        body = _fn(name)
        for bad in ("ignore_permissions", "set_user(", ".insert(", ".save(", ".submit(", "set_value(", "db.sql(", "delete_doc("):
            assert bad not in body, (name, bad)


def test_page_offers_party_and_period_on_the_same_three_methods():
    h = _read(HTML)
    assert set(re.findall(r"get\(\"([a-z_]+)\"", h)) == {"questions", "branches", "answer"}
    assert "p.party" in h and "p.period" in h
    assert "اختار الفترة" in h and "اكتب اسم العميل أو كوده" in h and "اكتب اسم المورد أو كوده" in h
    for qid in ("customer_statement", "supplier_statement", "top_sellers", "no_sales", "salesperson_target"):
        assert qid in h, qid
    assert "innerHTML" not in h and "POST" not in h
    assert 'maxlength="140"' in h or "maxLength = 140" in h
