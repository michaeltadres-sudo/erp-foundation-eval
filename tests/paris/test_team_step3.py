"""TEAM-1 build step 3 (design 2.13 T1, the rest of it): the stock manager's open transfer suggestions (ST3, weekly on Saturday) and the
risk manager's unusual cases (RI1, the F15 table, one card per branch, rule and day, except a rule whose own check is built: returns are
RI3's, a repeated drawer difference FI1's and a branch-day discount SA2's) and the program's health (RI5, the backup's age as the owner home
reads it; never dismissed). Each from the table or calculator its own screen reads. Still not built and said so: ST2 (dead stock, its
calculator is heavy and weekly) and RI2 (the cashier comparison, AI-2 is not in this copy). Runtime: tests/paris/team_runtime_attacks.py."""
import importlib.util
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"
CH = (APP / "team_checks.py").read_text(encoding="utf-8")
PY = (APP / "team.py").read_text(encoding="utf-8")


def L():
    spec = importlib.util.spec_from_file_location("team_logic", APP / "team_logic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fn(src, name):
    s = src[src.index(f"def {name}("):]
    return s[:s.index("\n\n\n")] if "\n\n\n" in s else s


def test_the_new_checks_belong_to_their_managers():
    t = L()
    by = {m["id"]: m["checks"] for m in t.MANAGERS}
    assert "ST3" in by["stock"] and "RI1" in by["risk"] and "RI5" in by["risk"]
    assert "RI5" in t.NO_DISMISS


def test_weekly_checks_run_on_saturday_or_when_he_asks():
    t = L()
    assert {"ST3"} <= t.WEEKLY            # D-072: step 7 adds HR1 (weekly); ST3 stays weekly
    assert t.due("ST3", 5, "morning") and not t.due("ST3", 0, "morning") and t.due("ST3", 2, "now")   # Monday is 0, Saturday 5
    assert t.due("RI1", 0, "morning") and t.due("EX2", 3, "morning")
    rr = _fn(PY, "run_round")
    # D-072 (review 1 #6): the weekly day is now the transfer screen's own setting, passed as weekly_day
    assert "L.due(check_id, getdate(ctx[\"today\"]).weekday(), kind, weekly_day=wday)" in rr


def test_ri1_leaves_to_each_built_check_its_own_rule():
    t = L()
    # review 1 #4: many cancellations stay RI1's (RI3 reads returns only; a group made only of returns is left to RI3 in ri1 itself)
    # D-072 (step 5 review #2): the unusual discount of one invoice stays RI1's; ri1 leaves out only a branch day SA2 raised
    assert t.COVERED_BY == {"cash_diff_repeat": "FI1"}
    rules = ["dup_invoice", "high_discount", "many_cancels", "return_no_original", "below_cost", "price_edited", "cash_diff_repeat"]
    assert t.ri1_rules(rules, {"RI3", "RI1"}) == rules
    assert t.ri1_rules(rules, {"RI3", "FI1", "SA2"}) == ["dup_invoice", "high_discount", "many_cancels", "return_no_original", "below_cost", "price_edited"]
    assert t.ri1_severity("price_edited") == "High" and t.ri1_severity("after_close") == "High" and t.ri1_severity("dup_invoice") == "Medium"


def test_the_checks_read_their_screens_sources():
    ri1 = _fn(CH, "ri1")
    assert '"PARIS Anomaly"' in ri1 and "AL.RULE" in ri1 and "L.ri1_rules(" in ri1 and "started_on" in ri1
    assert 'AL.RULE[r.rule]["cost"]' in ri1 and "amount=None" in ri1           # a cost rule's figure stays off the card
    st3 = _fn(CH, "st3")
    assert '"PARIS Transfer Suggestion"' in st3 and '"status": "Open"' in st3
    ri5 = _fn(CH, "ri5")
    # D-072 (review 1 #1): the backup run table is read in SQL (by finished_at), so its name is written tabPARIS Backup Run
    assert "OH._backup()" in ri5 and '"Critical"' in ri5 and "tabPARIS Backup Run" in ri5 and "'Failed'" in ri5
    assert "MON-1" in ri5                                                    # the health events are not in this copy: said in the notes
    for c in ("ST3", "RI1", "RI5"):
        assert f'"{c}": {c.lower()}' in CH
    assert '"RI1": "PARIS Anomaly"' in CH and '"ST3": "PARIS Transfer Suggestion"' in CH
    assert '"PARIS Anomaly"' in PY[PY.index("EVIDENCE_DOCTYPES = ("):].split(")")[0]
    assert '"PARIS Transfer Suggestion"' in PY[PY.index("EVIDENCE_DOCTYPES = ("):].split(")")[0]


def test_review_1_fixes():
    t = L()
    # 3: a return with no original invoice at all is High, one from another branch Medium
    assert t.ri1_severity("return_no_original", ["Return of an invoice of another branch."]) == "Medium"
    assert t.ri1_severity("return_no_original", ["Return of an invoice of another branch.", "Return without an original invoice."]) == "High"
    assert t.ri1_severity("price_edited", []) == "High" and t.ri1_severity("dup_invoice", ["x"]) == "Medium"
    # 1, 2: the backup's own record decides (PARIS backup on), the files only when it is off; failures counted after the last good one
    import datetime as D
    now = D.datetime(2026, 12, 29, 12, 0)
    ok = now - D.timedelta(hours=5)
    assert t.backup_cards(True, ok, now, 0, None) == []
    assert [c[0] for c in t.backup_cards(True, now - D.timedelta(hours=30), now, 0, None)] == ["backup_age"]
    assert t.backup_cards(True, None, now, 0, None)[0][1] == "مفيش نسخة احتياطية سليمة خالص"
    assert [c[0] for c in t.backup_cards(True, ok, now, 2, None)] == ["backup_failed"]
    assert "بعد آخر نسخة سليمة" in t.backup_cards(True, ok, now, 2, None)[0][1]
    assert "بعد آخر نسخة سليمة" not in t.backup_cards(True, None, now, 2, None)[1][1]
    assert t.backup_cards(False, None, now, 0, {"ok": True, "age_h": 3}) == []
    assert [c[0] for c in t.backup_cards(False, None, now, 0, {"ok": False, "age_h": None})] == ["backup_age"]
    ri5 = _fn(CH, "ri5")
    assert "order by `finished_at` desc" in ri5 and "BL.is_late" not in ri5 and "t.backup_cards" not in ri5 and "L.backup_cards(" in ri5
    assert "`finished_at` > %s" in ri5 and "started_on" in ri5
    # 4: a many-cancellations group made only of returns is RI3's
    ri1 = _fn(CH, "ri1")
    assert '"many_cancels"' in ri1 and "is_return" in ri1 and "docstatus" in ri1
    assert "one problem, one card" in ri1                                       # 5: said where it is deferred
    # 6: ST3 runs on the transfer screen's own day
    assert t.due("ST3", 2, "morning", weekly_day=2) and not t.due("ST3", 5, "morning", weekly_day=2)
    assert "_transfer_day()" in _fn(PY, "run_round") and "trs_run_weekday" in _fn(PY, "_transfer_day")
    # 7: the day is the day the case was found
    assert "اتلقت يوم" in ri1
