"""TEAM-1 build step 10 = the design's T4 part that needs no sending line (design 2.9): the morning message and the urgent rule, built as
text only. «No line, no row»: while no sending number is linked nothing is queued, so the owner gets a PREVIEW of the morning message on
his own call (team.morning_preview, GET, owner only, writes nothing, sends nothing). Tests L5 to L8 of the design.
Runtime: tests/paris/team_runtime_attacks.py."""
import importlib.util
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"
PY = (APP / "team.py").read_text(encoding="utf-8")


def L():
    spec = importlib.util.spec_from_file_location("team_logic", APP / "team_logic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fn(src, name):
    s = src[src.index(f"def {name}("):]
    return s[:s.index("\n\n\n")] if "\n\n\n" in s else s


def _c(i, sev="Medium", mgr="stock", check="ST4", amount=0):
    return {"name": f"c{i:03d}", "severity": sev, "manager": mgr, "check_id": check, "amount": amount, "first_seen": f"2026-12-{(i % 28) + 1:02d}",
            "headline": f"مشكلة رقم {i}"}


def test_l5_ranking():
    t = L()
    cards = [_c(1, "High", "stock"), _c(2, "High", "stock"), _c(3, "High", "stock"), _c(4, "Critical", "stock", "RI5"), _c(5, "Medium", "stock", "ST1"),
             _c(6, "Low", "sales", "SA2")]
    top = t.rank(cards, 3)
    assert [c["name"] for c in top] == ["c004", "c005", "c001"]                 # Critical, then ST1, then by severity
    top = t.rank(cards, 6)
    assert [c["name"] for c in top] == ["c004", "c005", "c001", "c002", "c006"]  # two per manager; Critical and ST1 not counted
    tie = t.rank([_c(9, "High", "sales", amount=5), _c(8, "High", "sales", amount=5)], 2)
    assert [c["name"] for c in tie] == ["c009", "c008"] or [c["name"] for c in tie] == ["c008", "c009"]
    assert t.rank([_c(9, "High", "sales", amount=5), _c(8, "High", "sales", amount=5)], 2) == tie      # ties: always the same order


def test_l6_urgent_rule_as_a_full_table():
    t = L()
    # {ST1, Critical, High, Medium} x {quiet, day} x {cap free, cap used}; quiet hours are 00:00 to before 08:00
    # review 10 #9: what waits at night waits for the morning message ("morning"); after the fifth, ONE merged message, then the morning
    want = {
        ("ST1", "quiet", "free"): "morning", ("ST1", "quiet", "used"): "morning", ("ST1", "day", "free"): "send", ("ST1", "day", "used"): "send",
        ("Critical", "quiet", "free"): "send", ("Critical", "quiet", "used"): "merge", ("Critical", "day", "free"): "send", ("Critical", "day", "used"): "merge",
        ("High", "quiet", "free"): "morning", ("High", "quiet", "used"): "morning", ("High", "day", "free"): "send", ("High", "day", "used"): "merge",
        ("Medium", "quiet", "free"): "morning", ("Medium", "quiet", "used"): "morning", ("Medium", "day", "free"): "morning", ("Medium", "day", "used"): "morning",
    }
    for (kind, when, cap), result in want.items():
        card = {"check_id": "ST1", "severity": "Medium"} if kind == "ST1" else {"check_id": "FI1", "severity": kind}
        hm = "03:00" if when == "quiet" else "14:00"
        sent = 0 if cap == "free" else 5
        assert t.urgent_decision(card, hm, sent) == result, (kind, when, cap)
    assert t.is_quiet("23:59") is False and t.is_quiet("00:00") is True and t.is_quiet("07:59") is True and t.is_quiet("08:00") is False
    assert t.is_quiet("7:59") is True and t.is_quiet("8:00") is False                               # review 10 #10: read as a time
    assert t.urgent_decision({"check_id": "FI1", "severity": "High"}, "14:00", 6, merged_sent=True) == "morning"     # the merged one went
    assert t.urgent_decision({"check_id": "ST1", "severity": "Medium"}, "14:00", 9, merged_sent=True) == "send"     # ST1 outside the cap
    assert t.urgent_decision({"check_id": "FI1", "severity": "High"}, "14:00", 4) == "send"          # the fifth still goes alone
    assert t.URGENT_CAP == 5


def _msg(t, n, incomplete=(), f20="PARIS - ملخص صباح 2026-12-30\nمبيعات امبارح: 41,300"):
    return t.morning_message(f20, [_c(i, "High" if i % 2 else "Medium", ("stock", "sales", "accounts")[i % 3]) for i in range(n)], incomplete)


def test_l7_message_sizes_counts_and_what_was_not_checked():
    t = L()
    m0 = _msg(t, 0)
    assert "كله تمام" in m0["text"] and m0["push"] == "فريقك راجع: كله تمام" and m0["shown"] == 0
    m0i = _msg(t, 0, incomplete=["مدير المبيعات"])
    assert "كله تمام" not in m0i["text"] and "ما قدرتش أراجع: مدير المبيعات" in m0i["text"]
    assert m0i["push"] == "فريقك راجع، وفي حاجة ما قدرش يراجعها"
    m1 = _msg(t, 1)
    assert "محتاجينك في 1:" in m1["text"] and m1["rest"] == 0 and m1["push"] == "فريقك راجع: في حاجات محتاجاك"
    m3 = _msg(t, 3)
    assert m3["shown"] == 3 and m3["rest"] == 0 and "محتاجينك في 3:" in m3["text"]
    m60 = _msg(t, 60, incomplete=["مدير المخزن"])
    assert m60["shown"] == 3 and m60["rest"] == 57 and "وفي 57 حاجة تانية على الشاشة" in m60["text"]
    assert "ما قدرتش أراجع: مدير المخزن" in m60["text"]
    for m in (m0, m0i, m1, m3, m60):
        assert len(m["text"]) < t.MESSAGE_MAX == 1000
    long = t.morning_message("PARIS\n" + "\n".join("سطر طويل " * 12 for _ in range(7)), [dict(_c(i, "High", "stock"), headline="ح" * 200) for i in range(3)], [])
    assert len(long["text"]) < 1000 and long["shown"] + long["rest"] == 3           # cards dropped from the end, the count corrected
    # review 10 #7: a headline longer than a line is never cut: that card stays on the screen and is counted
    lng = t.morning_message("PARIS", [dict(_c(1, "High"), headline="ح" * 250), _c(2, "High", "sales")], [])
    assert "ح" * 201 not in lng["text"] and "ح" * 200 not in lng["text"] and lng["shown"] == 1 and lng["rest"] == 1
    # review 10 #8: F20 alone too long: its last lines leave (said so), the team part stays
    big = t.morning_message("PARIS\n" + "\n".join(f"سطر رقم {i} " + "ك" * 80 for i in range(15)), [_c(1, "High")], [])
    assert not big["fallback"] and len(big["text"]) < 1000 and "محتاجينك في 1:" in big["text"] and "الملخص كامل على الشاشة" in big["text"]
    assert "لا توجد أرقام متاحة" not in t.morning_message("PARIS\nلا توجد أرقام متاحة من البنود المختارة.", [], [])["text"]      # #12


def test_l8_forbidden_content_falls_back_to_the_notice():
    t = L()
    for bad in ("اتصل على 01012345678", "اتصل على ٠١٠١٢٣٤٥٦٧٨", "ابعت لـ a.b@example.com", "010-1234-5678", "010 1234 5678", "٠١٠ ١٢٣٤ ٥٦٧٨",
                "+20 10 1234 5678", "۰۱۰۱۲۳۴۵۶۷۸"):                                                     # review 10 #5
        m = t.morning_message("PARIS", [dict(_c(1, "High"), headline=bad)], [])
        assert m["fallback"] and m["text"] == t.NOTICE_TEXT and bad not in m["text"]
    m = t.morning_message("PARIS", [_c(1, "High")], [], names=["مشكلة رقم"])        # a known person's name
    assert m["fallback"]
    assert t.has_forbidden("41,300 جنيه") is False and t.has_forbidden("1,234,567") is False      # amounts are written with commas
    assert t.has_forbidden("وردية مفتوحة من يوم 2026-12-28 في فرع أ، 3 قطع") is False               # a date is no phone
    assert t.has_forbidden("فرع عليوة", names=["علي"]) is False and t.has_forbidden("الزبون علي اتصل", names=["علي"])     # #6: whole words
    assert t.has_forbidden("010 1234 5678") == "phone" and t.has_forbidden("a@b.co") == "email" and t.has_forbidden("x علي", names=["علي"]) == "name"
    # review 10 #4: a cost card's own words never go in the message (level a): a fixed line in their place
    m = t.morning_message("PARIS", [dict(_c(1, "High", "purchasing", "PU2"), headline="سعر الشراء عند س زاد 12% في ص")], [])
    assert "12%" not in m["text"] and t.COST_LINE in m["text"] and {"PU2", "FI7", "PU5"} <= t.COST_CHECKS


def test_review_10_the_preview():
    mp = _fn(PY, "morning_preview")
    assert "frappe.ValidationError" in mp and "clear_messages" in mp                 # #1: damaged F20 settings: «could not check», no crash
    assert mp.index("names = ") < mp.index("MS.build(")                            # #2: the names are read before F20 is built
    assert "L.NOTICE_TEXT" in mp                                                   # #2: F20's name refusal gives the notice text (the design's fallback)
    assert '"Supplier"' in mp and "supplier_name" in mp                            # #3: supplier names too
    assert 'ov["last_round"]' in mp and "today" in mp                              # #11: «كله تمام» only after today's round


def test_the_preview_is_the_owners_reads_and_sends_nothing():
    mp = _fn(PY, "morning_preview")
    assert "_owner_only()" in mp and "L.morning_message(" in mp and "MS.build(" in mp
    assert "insert" not in mp and "_insert(" not in mp and "enqueue" not in mp and "set_value" not in mp
    assert '"dead_stock"' in mp and '"stocktake"' in mp                   # level (a): the value lines of F20 are left out
    assert "overview()" in mp and "LEARNING_MANAGERS" in mp               # what he sees on the screen, the learning managers' cards not counted
    assert '@frappe.whitelist(methods=["GET"])\ndef morning_preview(' in PY


def test_review_10_a_suppliers_name_never_goes_in_the_message():
    # the supplier cards' headlines name the supplier; the message carries a fixed line in their place, so the name check never has to fall back
    t = L()
    for check in ("PU1", "PU3", "PU4"):
        m = t.morning_message("PARIS", [dict(_c(1, "High", "purchasing", check), headline="طلب من المورد الفلاني")], [], names=["الفلاني"])
        assert not m["fallback"] and "الفلاني" not in m["text"] and t.MESSAGE_LINES[check] in m["text"]
