"""TEAM-1 build step 4 (design 2.13 T3, first part): the accounts manager (FI1 a drawer difference at a closing, as the morning summary
reads it but per closing, repeated in the week said so; FI3 cheques due inside the owner's window, issued ones High; FI4 the overdue
customers of each branch; FI6 an obligation due or late) and the purchasing manager (PU4 an automatic draft purchase order waiting over
2 days). Each reads the core its own screen reads (no gated function is called as Administrator). Once FI1 is built, the F15 rule of a
repeated drawer difference is left to it (RI1's COVERED_BY). Runtime: tests/paris/team_runtime_attacks.py."""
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


def test_the_managers_get_their_checks():
    t = L()
    by = {m["id"]: m["checks"] for m in t.MANAGERS}
    # D-072: step 6 adds FI2 to the accounts manager
    # D-072: step 7 appends FI9 to accounts and puts PU2, PU3 before PU4; the step-4 checks stay
    assert by["accounts"][:5] == ("FI1", "FI2", "FI3", "FI4", "FI6") and "PU4" in by["purchasing"]
    for c in ("FI1", "FI3", "FI4", "FI6", "PU4"):
        assert f'"{c}": {c.lower()}' in CH


def test_each_check_reads_its_screens_core():
    fi1 = _fn(CH, "fi1")
    assert '"POS Closing Entry"' in fi1 and "DR._trusted_children(" in fi1 and "L.drawer_severity(" in fi1 and "started_on" in fi1
    assert "تاني عجز" in fi1                                                   # repeated in the week: said so
    fi3 = _fn(CH, "fi3")
    assert "CQ._open_rows(None)" in fi3 and "CQL.due(" in fi3 and "CQ.settings().days_ahead" in fi3 and '"Issued"' in fi3
    fi4 = _fn(CH, "fi4")
    assert "OV.overdue_rows(" in fi4 and "overdue_amount" in fi4
    fi6 = _fn(CH, "fi6")
    assert '"PARIS Obligation"' in fi6 and '"status": "Open"' in fi6 and "OB.default_days()" in fi6
    pu4 = _fn(CH, "pu4")
    assert "AP.open_drafts()" in pu4 and "add_days" in pu4
    for gated in ("due_list(", "overdue_list(", "upcoming(", "status_card("):
        assert gated not in CH, gated                                          # never a gated function as Administrator


def test_ri1_leaves_the_repeated_drawer_difference_to_fi1():
    t = L()
    assert "cash_diff_repeat" not in t.ri1_rules(["cash_diff_repeat", "dup_invoice"], {"FI1", "RI1"})


def test_review_1_fixes():
    fi6 = _fn(CH, "fi6")
    assert "OBL.effective_days(r.reminder_days, default)" in fi6 and "OBL.MAX_REMINDER_DAYS" in fi6        # 3: each obligation's own days
    assert '"overdue": "/app/query-report/PARIS Overdue Receivables"' in CH                                # 4: the PARIS figures
    fi4 = _fn(CH, "fi4")
    assert "new or up 10 %" in fi4                                                                       # 4: the tell-again rule says when
    fi3 = _fn(CH, "fi3")
    assert "_where(br)" in fi3 and "فات معاده" in fi3 and "_where(br)" in _fn(CH, "fi4")                  # 6: wording
    assert "من غير فرع" in _fn(CH, "_where")
