"""TEAM-1 build step 6 (design 2.4): the stock manager's ST5 (a branch transfer not confirmed 3 days after it was sent, the branch desk's
own query) and ST6 (a damaged lot still Recorded, with no decision, 7 days after it was recorded); the accounts manager's FI2 (a cash
handover not confirmed past the owner's own late hours, and one confirmed with a difference); the customers manager's CU1 (reservations
past their pickup date, a count per branch, no customer's name or phone on the card). Each from the table or core its own screen reads.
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


def test_the_managers():
    by = {m["id"]: m["checks"] for m in L().MANAGERS}
    # D-072: step 7 appends FI9 to accounts
    # D-072: step 8 adds ST2 to the stock manager
    assert tuple(c for c in by["stock"] if c != "ST2") == ("ST1", "ST3", "ST4", "ST5", "ST6") and by["accounts"][:5] == ("FI1", "FI2", "FI3", "FI4", "FI6") and by["customers"] == ("CU1",)
    for c in ("ST5", "ST6", "FI2", "CU1"):
        assert f'"{c}": {c.lower()}' in CH


def test_each_from_its_screens_source():
    st5 = _fn(CH, "st5")
    assert "paris_receipt_status" in st5 and "'Pending'" in st5 and "'Material Transfer'" in st5 and "add_days(" in st5
    st6 = _fn(CH, "st6")
    assert '"PARIS Damaged Lot"' in st6 and '"Recorded"' in st6 and "recorded_on" in st6
    fi2 = _fn(CH, "fi2")
    assert "HL.pending(" in fi2 and "HO._rows(" in fi2 and "HO.settings().late_hours" in fi2 and '"Confirmed with Difference"' in fi2
    assert "started_on" in fi2
    cu1 = _fn(CH, "cu1")
    assert '"PARIS Deposit"' in cu1 and '"Open"' in cu1 and "pickup_date" in cu1
    assert "customer_name" not in cu1 and "phone" not in cu1                     # a count, no customer on the card


def test_review_1_fixes():
    fi2 = _fn(CH, "fi2")
    assert '"company"' in fi2 and 'f"late|{r[\'name\']}"' in fi2 and 'f"diff|{r.name}"' in fi2                    # 1, 2
    assert ">= 500" in fi2                                                                                       # 6: a cut list is incomplete
    assert "se.owner" in _fn(CH, "st5")                                                                          # 4: about a person
    PY = (APP / "team.py").read_text(encoding="utf-8")
    ov = _fn(PY, "overview")
    assert 'm.get("learning")' in ov and '"learning"' in _fn(PY, "_card_out")                                    # 3: still «تحت التدريب»
    assert "LEARNING_MANAGERS" in _fn(PY, "owner_home_card") and "LEARNING_MANAGERS" in ov                       # not counted as waiting for him
    JS = (APP / "paris_erp/page/paris_team/paris_team.js").read_text(encoding="utf-8")
    assert "c.learning" in JS and "تحت التدريب" in JS
