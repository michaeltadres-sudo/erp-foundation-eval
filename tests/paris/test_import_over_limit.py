"""CI run 52569676256 (sahl rehearsal): ERPNext's Journal Entry refuses a customer's opening balance above his credit limit (check_credit_limit
on submit), so a real move from Sahl would stop on every customer who already owes more than his limit. The opening entry is posted first and
the limit added after it, logged like any limit (credit_guard._log_change), never skipped."""
import pathlib

S = (pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp/data_import.py").read_text(encoding="utf-8")


def test_the_opening_entry_comes_before_the_limit():
    p = S[S.index("def _create_parties("):]
    p = p[:p.index("\n\n\n")]
    assert p.index("_opening_je(") < p.index("_add_limit(")
    a = S[S.index("def _add_limit("):]
    a = a[:a.index("\n\n\n")]
    assert "_log_change(" in a and "SETUP_REASON" in a and '"Customer Credit Limit"' in a
