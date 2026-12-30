"""CI: from 1 Jan 2027 a posting of today needs that year's fiscal year; the test company's setup makes last, this and next year besides
the wizard's 2026 (fake company only)."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_ci_has_the_fiscal_years_around_today():
    sh = (ROOT / "scripts/erpnext_setup.sh").read_text(encoding="utf-8")
    assert "TZ=Africa/Cairo date +%Y" in sh and "'doctype': 'Fiscal Year'" in sh and '$((Y - 1)) "$Y" $((Y + 1))' in sh
