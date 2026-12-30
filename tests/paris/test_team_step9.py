"""TEAM-1 build step 9 (design 2.4): the accounts manager's FI7 (weekly: last week's flagged margins, from the margin screen's own report;
cost, the owner's alone; one one-off card per week with a count only, never an item's margin on the card).
Runtime: tests/paris/team_runtime_attacks.py."""
import importlib.util
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"
CH = (APP / "team_checks.py").read_text(encoding="utf-8")


def L():
    spec = importlib.util.spec_from_file_location("team_logic", APP / "team_logic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fn(src, name):
    s = src[src.index(f"def {name}("):]
    return s[:s.index("\n\n\n")] if "\n\n\n" in s else s


def test_the_manager():
    t = L()
    by = {m["id"]: m["checks"] for m in t.MANAGERS}
    assert by["accounts"] == ("FI1", "FI2", "FI3", "FI4", "FI6", "FI7", "FI9")
    assert t.WEEKLY == {"ST2", "ST3", "HR1", "FI7"}
    assert '"FI7": fi7' in CH and '"FI7":' in CH.split("NEEDS =")[1]


def test_from_the_margin_screens_report():
    fi7 = _fn(CH, "fi7")
    assert 'MG.build(None, "last_week", ' in fi7 and '"item"' in fi7 and 'rep["flagged"]' in fi7
    assert '"O"' in fi7 and 'rep["current"][0]' in fi7                # one card per week, kept as a one-off fact
    assert "margin_pct" not in fi7 and "amount=" not in fi7 and "people=" not in fi7     # a count only: no cost figure on the card
    assert 'rep["notes"]' in fi7 and "complete=" in fi7                 # uncosted sales: an incomplete week
