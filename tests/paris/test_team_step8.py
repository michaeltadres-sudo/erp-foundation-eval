"""TEAM-1 build step 8 (design 2.4): the purchasing manager's PU1 (items that run out before new goods can arrive, one card per supplier, from
the purchase suggestions' own lines; High when one runs out within 7 days) and the stock manager's ST2 (weekly: dead or slow stock per
branch with its top 5 models, from the dead stock screen's own rows; no value on the card). Runtime: tests/paris/team_runtime_attacks.py."""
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
    t = L()
    by = {m["id"]: m["checks"] for m in t.MANAGERS}
    assert by["purchasing"] == ("PU1", "PU2", "PU3", "PU4") and by["stock"] == ("ST1", "ST2", "ST3", "ST4", "ST5", "ST6")
    assert t.WEEKLY == {"ST2", "ST3", "HR1"}
    for c in ("PU1", "ST2"):
        assert f'"{c}": {c.lower()}' in CH and f'"{c}":' in CH.split("NEEDS =")[1]


def test_runout():
    t = L()
    assert t.runout_days(10, 0) is None and t.runout_days(10, None) is None      # nothing sold: never runs out
    assert t.runout_days(0, 7) == 0 and t.runout_days(-3, 7) == 0
    assert t.runout_days(14, 7) == 14 and t.runout_days(5, 7) == 5               # velocity is pieces a week
    def line(sup, avail, vel, lead, sugg=1, amount=10):
        return {"supplier": sup, "available": avail, "velocity": vel, "lead_days": lead, "suggested": sugg, "amount": amount, "model": "M", "item_code": "I"}
    got = t.runout_by_supplier([line("A", 3, 7, 10), line("A", 20, 7, 10), line("A", 1, 7, 10, sugg=0), line(None, 0, 7, 10),
                                line("B", 9, 7, 14, amount=5), line("C", 9, 0, 14)])
    assert set(got) == {"A", "B"}                       # no supplier, nothing to order, nothing sold: no card
    assert got["A"]["items"] == 1 and got["A"]["min_days"] == 3 and t.runout_severity(got["A"]["min_days"]) == "High"
    assert got["B"]["min_days"] == 9 and t.runout_severity(9) == "Medium" and got["B"]["amount"] == 5


def test_dead_top():
    t = L()
    rows = [{"branch": "W", "chain": False, "model": f"M{i}", "qty": i} for i in range(1, 8)] + [{"branch": "*", "chain": True, "model": "X", "qty": 99}]
    got = t.dead_by_branch(rows)
    assert set(got) == {"W"} and got["W"]["items"] == 7 and got["W"]["qty"] == 28
    assert got["W"]["top"] == ["M7", "M6", "M5", "M4", "M3"]                    # the five with the most pieces


def test_each_from_its_screens_source():
    pu1 = _fn(CH, "pu1")
    assert "AP.compute(AP.settings())" in pu1 and "L.runout_by_supplier(" in pu1 and "L.runout_severity(" in pu1
    st2 = _fn(CH, "st2")
    assert "DS.compute(DS.branches(), DS.settings()" in st2 and "want_value" not in st2 and "L.dead_by_branch(" in st2
    for f in (pu1, st2):
        assert "people=" not in f


def test_the_branch_company_is_checked():
    st2 = _fn(CH, "st2")
    assert 'ctx["companies"]' in st2
