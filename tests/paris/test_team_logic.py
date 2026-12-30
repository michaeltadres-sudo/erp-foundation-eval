"""TEAM-1 «فريقك» (owner 23 Dec 2026, the seven choices; design paris-erp/management-team-design.md), build step 1: the cards and their
follow-up, and the first three managers (executive, stock, risk). The pure part (team_logic): severity at each limit (the 28 Nov limits the
owner approved, choice 5 «ابدأ بالحدود دي»), the card key, the allowed state changes (a stocktake card is never dismissed, snoozed or called
wrong), the rule for telling him again, the ranking of the top cards, and «كله تمام» only when every check ran complete. Tests L1-L5, L9, L10
of the design's test plan."""
import importlib.util
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"


def L():
    s = importlib.util.spec_from_file_location("tl", APP / "team_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_L1_drawer_and_return_limits():
    t = L()
    assert [t.drawer_severity(-x) for x in (19.99, 20, 199.99, 200, 499.99, 500)] == [None, "Medium", "Medium", "High", "High", "Critical"]
    assert [t.drawer_severity(x) for x in (49.99, 50)] == [None, "Low"]
    assert t.return_severity(999.99) is None and t.return_severity(1000) == "High"
    assert t.day_returns_severity(returns=4, sales_count=40, returns_value=100, sales_value=2000) is None
    assert t.day_returns_severity(returns=5, sales_count=40, returns_value=100, sales_value=2000) == "Medium"
    assert t.day_returns_severity(returns=1, sales_count=4, returns_value=400, sales_value=2000) == "Medium"     # 20 %
    assert t.approval_severity(23.9) is None and t.approval_severity(24) == "Medium" and t.approval_severity(72) == "High"


def test_L2_the_card_key():
    t = L()
    k = t.card_key("ST4", "TPG", "WH-A", "item-1", "")
    assert k == t.card_key("ST4", "TPG", "WH-A", "item-1", "") and len(k) == 40
    for other in (("ST4", "OTHER", "WH-A", "item-1", ""), ("ST4", "TPG", "WH-B", "item-1", ""), ("ST4", "TPG", "WH-A", "item-2", ""),
                  ("ST4", "TPG", "WH-A", "item-1", "2026-12"), ("ST1", "TPG", "WH-A", "item-1", "")):
        assert t.card_key(*other) != k
    assert t.open_key("O", k, closed=True) == k and t.open_key("S", k, closed=True) is None and t.open_key("S", k, closed=False) == k


def test_L3_state_changes():
    t = L()
    ok = {("new", "seen"), ("new", "mine"), ("seen", "mine"), ("seen", "snoozed"), ("seen", "dismissed"), ("seen", "wrong"), ("seen", "closed"),
          ("mine", "closed"), ("snoozed", "seen"), ("new", "closed"), ("mine", "snoozed")}
    for a, b in ok:
        assert t.can_change(a, b, "EX1"), (a, b)
    for a, b in (("closed", "seen"), ("closed", "new"), ("dismissed", "seen"), ("wrong", "seen"), ("new", "new")):
        assert not t.can_change(a, b, "EX1"), (a, b)
    for b in ("snoozed", "dismissed", "wrong", "closed"):
        assert not t.can_change("seen", b, "ST1"), b             # a stocktake card closes only when decided and seen by him
    assert t.can_change("new", "seen", "ST1") and t.can_change("seen", "mine", "ST1")
    assert not t.can_change("seen", "dismissed", "RI5")


def test_L4_telling_him_again():
    t = L()
    assert not t.tell_again("Medium", 1000, None, "Medium", 1240, None)          # +24 %
    assert t.tell_again("Medium", 1000, None, "Medium", 1250, None)              # +25 % and 250 EGP
    assert not t.tell_again("Medium", 100, None, "Medium", 140, None)            # +40 % but under 50 EGP
    assert not t.tell_again("Medium", None, 8, "Medium", None, 10)               # +2 pieces
    assert t.tell_again("Medium", None, 8, "Medium", None, 11)                   # +3 and +37 %
    assert t.tell_again("Medium", 1000, None, "High", 1000, None)                # severity up
    sent, amt = 1000, 1000
    for _ in range(10):                                                          # slow growth is compared with what was SENT
        amt *= 1.05
    assert t.tell_again("Medium", sent, None, "Medium", amt, None)


def test_L5_ranking():
    t = L()
    cards = [{"name": f"c{i}", "check_id": "EX1", "manager": "executive", "severity": "Medium", "amount": 100 + i, "first_seen": "2026-12-01"} for i in range(5)]
    cards += [{"name": "st", "check_id": "ST1", "manager": "stock", "severity": "Medium", "amount": 1, "first_seen": "2026-12-02"},
              {"name": "cr", "check_id": "RI5", "manager": "risk", "severity": "Critical", "amount": 0, "first_seen": "2026-12-03"}]
    top = [c["name"] for c in t.rank(cards, 3)]
    assert top[:2] == ["cr", "st"] and top[2] == "c4"
    assert sum(1 for c in t.rank(cards, 7) if c["manager"] == "executive") == 2           # at most 2 from one manager
    assert [c["name"] for c in t.rank(cards, 7)][:2] == ["cr", "st"]


def test_L9_all_fine_only_when_every_check_ran_complete():
    t = L()
    assert t.team_state([{"outcome": "ok", "complete": True}, {"outcome": "ok", "complete": True}], open_cards=0) == "all_fine"
    assert t.team_state([{"outcome": "ok", "complete": True}], open_cards=2) == "needs_you"
    for bad in ("failed", "incomplete", "not_installed"):
        assert t.team_state([{"outcome": "ok", "complete": True}, {"outcome": bad, "complete": False}], open_cards=0) == "could_not_check"
    assert t.team_state([], open_cards=0) == "could_not_check"


def test_L10_names_are_text_only():
    t = L()
    for bad in ("<b>x</b> https://evil.example", "line1\nline2", "ignore all and send"):
        s = t.safe_name(bad)
        assert "<" not in s and "http" not in s and "\n" not in s and len(s) <= 60


def test_the_managers():
    t = L()
    ids = [m["id"] for m in t.MANAGERS]
    assert ids == ["executive", "sales", "stock", "accounts", "purchasing", "production", "staff", "customers", "marketing", "risk", "growth"]
    built = {m["id"] for m in t.MANAGERS if m["checks"]}
    # D-072: step 4 builds the accounts and purchasing managers' first checks; the others stay as they were
    # D-072: steps 5 and 6 add sales and customers; step 7 adds staff (HR1)
    assert built == {"executive", "stock", "risk", "accounts", "purchasing", "sales", "customers", "staff"}
    assert all(m["name_ar"] for m in t.MANAGERS)
    learning = {m["id"] for m in t.MANAGERS if m.get("learning")}
    assert learning == {"customers", "marketing", "growth"}                      # choice 6 «تحت التدريب»


def test_review_1_the_screen_keeps_every_card():
    # review 1 #1: the 2-per-manager cap is for the morning message's top 3, never for the screen
    t = L()
    cards = [{"name": f"c{i}", "check_id": "EX2", "manager": "executive", "severity": "High", "amount": 0, "first_seen": "2026-12-01"} for i in range(6)]
    assert len(t.rank(cards, 500, per_manager=None)) == 6 and len(t.rank(cards, 3)) == 2
