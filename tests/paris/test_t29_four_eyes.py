"""T29 (RF29 t1): pure tests (no Frappe) that the four-eyes runtime checks through the owner approvals inbox cover every document source of the
task, and that each of those sources is decided by the document's OWN method (the inbox never writes the document itself).
The proof itself is the real-site HTTP checks in tests/paris/t29_runtime_attacks.py.
Run: python3 -m pytest -q tests/paris/test_t29_four_eyes.py"""
import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
from paris_erp import approvals_logic as L  # noqa: E402

TASK_SOURCES = ("refund", "cash_move", "expense", "purchase_order", "discount")
RUNTIME = ROOT / "tests" / "paris" / "t29_runtime_attacks.py"


def _src():
    return RUNTIME.read_text(encoding="utf-8")


def test_every_task_source_is_a_document_source_with_its_own_approve_method():
    by = L.by_key()
    for k in TASK_SOURCES:
        s = by[k]
        assert s.kind == "doc", k
        assert s.approve is not None, k
        assert s.approve.method == "submit" or s.approve.method.startswith("paris_erp."), k
        assert s.by, f"{k}: the inbox must know who asked (four eyes compares him with the person who taps)"


def test_runtime_file_covers_every_task_source():
    m = re.search(r"^SOURCES = (\(.*?\))$", _src(), re.M)
    assert m, "SOURCES tuple missing in the runtime file"
    assert tuple(ast.literal_eval(m.group(1))) == TASK_SOURCES


def test_runtime_file_has_one_spec_per_source():
    src = _src()
    for k in TASK_SOURCES:
        assert re.search(rf'^\s+"{k}": \(make_{k},', src, re.M), k


def test_runtime_check_names_are_the_ones_of_the_task():
    src = _src()
    for name in ('f"delegate_cannot_approve_his_own_{key}"', 'f"other_delegate_may_approve_{key}"', 'f"own_{key}_left_unchanged_after_the_refusal"'):
        assert name in src, name


def test_an_absent_source_is_never_a_pass():
    src = _src()
    start = src.index("if src is None or not A.present(src):")
    block = src[start:src.index("return", start)]
    assert "_info(" in block and "NOT TESTED" in block
    assert "_out(" not in block and "check(" not in block
