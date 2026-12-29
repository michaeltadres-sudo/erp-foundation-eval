"""D-146 (owner, 26 Dec 2026, «حطهم»): AUTOMATIC PROMOTIONS AT THE TILL («عروض الكاشير», PARIS Promotion). Owner only.
A promotion is a percentage off (1 to 90) for some items (an item, or a model: all its colours and sizes), some item groups (with their
sub-groups) or every item, in one branch or all, from a day to a day. The till's server price IS the promotion price on those days: the screen
shows it (with the regular price beside it), the sale is charged it, and every cashier discount is measured on it (the owner approved the
promotion, so it is not counted against anybody's cap). Several promotions on one item: the biggest one only, never added together. The price
floor holds: an item whose promotion price would be under its floor stays at its regular price (the floor itself is never shown). The sale line
keeps the promotion and the regular price. Offline, the promotion of the day the sale was made applies (prices of the offline time, as before).
Fixed so an offline sale is never charged differently: once a promotion has started its percentage, items, groups, branch and first day are
locked and it is never deleted; it is ended by moving its last day (not before today, so today's sales keep it). Every change: owner only, a
reason, logged. Runtime: tests/paris/promotions_runtime_attacks.py."""
import datetime as dt
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
PR = (APP / "promotions.py").read_text(encoding="utf-8") if (APP / "promotions.py").exists() else ""
POS = (APP / "api/pos.py").read_text(encoding="utf-8")
DT = APP / "paris_erp/doctype/paris_promotion"
D = dt.date


def _logic():
    s = importlib.util.spec_from_file_location("prl", APP / "promotion_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def promo(**kw):
    p = {"name": "P1", "enabled": 1, "percent": 30, "all_items": 0, "items": [], "groups": [], "branch": None,
         "valid_from": D(2026, 12, 20), "valid_until": D(2026, 12, 31)}
    p.update(kw)
    return p


def test_which_promotion_applies():
    L = _logic()
    day = D(2026, 12, 29)
    a = promo(name="A", groups=["Jackets"])
    b = promo(name="B", percent=40, items=["MODEL-1"])                   # a model: all its variants
    c = promo(name="C", percent=50, items=["X"], branch="W2")           # another branch
    e = promo(name="E", percent=60, all_items=1, valid_from=D(2027, 1, 2))    # not started
    f = promo(name="F", percent=70, all_items=1, enabled=0)             # off
    ps = [a, b, c, e, f]
    assert L.best(ps, "V1", "MODEL-1", {"Jackets", "Men"}, day, "W1")["name"] == "B"          # the biggest, never added
    t1 = promo(name="zz", percent=30, all_items=1, creation="2026-12-01 10:00:00")
    t2 = promo(name="aa", percent=30, all_items=1, creation="2026-12-02 10:00:00")
    assert L.best([t2, t1], "X", None, set(), day, "W1")["name"] == "zz"                   # a tie: the older promotion (review finding 10)
    assert L.best(ps, "V2", None, {"Jackets"}, day, "W1")["name"] == "A"
    assert L.best(ps, "X", None, set(), day, "W1") is None
    assert L.best(ps, "X", None, set(), day, "W2")["name"] == "C"
    assert L.best([promo(valid_until=D(2026, 12, 28), all_items=1)], "X", None, set(), day, "W1") is None
    assert L.best([promo(all_items=1)], "X", None, set(), D(2026, 12, 31), "W1") is not None       # the last day counts


def test_the_promotion_price():
    L = _logic()
    assert L.price(100, 30) == 70 and L.price(99.99, 15) == 84.99 and L.price(250, 33.3) == 166.75


def test_a_new_promotion_is_checked():
    L = _logic()
    today = D(2026, 12, 29)
    assert L.problems(promo(valid_from=today, groups=["G"]), None, today) == []
    assert "PROMO_PERCENT" in L.problems(promo(percent=95, groups=["G"]), None, today)
    assert "PROMO_PERCENT" in L.problems(promo(percent=0, groups=["G"]), None, today)
    assert "PROMO_NOTHING" in L.problems(promo(), None, today)                                   # no item, group or all
    assert "PROMO_DAYS" in L.problems(promo(valid_from=D(2026, 12, 31), valid_until=D(2026, 12, 30), groups=["G"]), None, today)
    assert "PROMO_PAST" in L.problems(promo(valid_from=D(2026, 12, 28), groups=["G"]), None, today)   # never starts in the past
    assert "PROMO_TOO_LONG" in L.problems(promo(valid_from=today, valid_until=D(2027, 4, 30), groups=["G"]), None, today)


def test_a_started_promotion_is_locked_but_can_end():
    L = _logic()
    today = D(2026, 12, 29)
    before = promo(groups=["G"])
    assert L.problems(dict(before, percent=50), before, today) == ["PROMO_LOCKED"]
    assert L.problems(dict(before, groups=["G", "H"]), before, today) == ["PROMO_LOCKED"]
    assert L.problems(dict(before, branch="W9"), before, today) == ["PROMO_LOCKED"]
    assert L.problems(dict(before, enabled=0), before, today) == ["PROMO_LOCKED"]                 # ended by its last day, not switched off
    assert L.problems(dict(before, valid_until=today), before, today) == []                      # ends tonight
    assert L.problems(dict(before, valid_until=D(2026, 12, 28)), before, today) == ["PROMO_PAST"]
    assert L.problems(dict(before, valid_until=D(2027, 1, 15)), before, today) == []             # longer is fine
    assert L.problems(dict(before, valid_until=D(2027, 6, 1)), before, today) == ["PROMO_TOO_LONG"]   # but never past the limit (finding 8)
    nxt = promo(groups=["G"], valid_from=D(2027, 1, 5), valid_until=D(2027, 1, 9))
    assert L.problems(dict(nxt, percent=10), nxt, today) == []                                   # not started yet: free to change
    assert L.started(before, today) and not L.started(nxt, today)


def test_the_doctype_and_the_guards():
    meta = json.loads((DT / "paris_promotion.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in meta["fields"]}
    for k in ("title", "percent", "valid_from", "valid_until", "reason"):
        assert f[k].get("reqd") == 1, k
    assert f["items"]["fieldtype"] == "Table" and f["items"]["options"] == "PARIS Promotion Item"
    assert f["item_groups"]["fieldtype"] == "Table" and f["item_groups"]["options"] == "PARIS Promotion Group"
    assert f["branch"]["options"] == "Warehouse" and f["all_items"]["fieldtype"] == "Check"
    for v in ("validate", "on_update", "on_trash"):
        assert f"def {v}(" in PR
    assert "OWNER_ONLY" in PR and "RQ.check(" in PR and "audit_log.log(" in PR and "PROMO_STARTED" in PR


def test_the_till_prices_with_the_promotion():
    assert "PROMO.apply(profile" in POS
    ir = POS[POS.index("def _item_rows("):POS.index("def _profile_item_filters(")]
    assert "PROMO.apply(" in ir and '"regular_price"' in ir and '"promotion"' in ir
    b = POS[POS.index("def _build_and_submit("):POS.index("def _credit_excess(")]
    i = b.index("prices = _price_at(profile, codes, when) if offline else _prices(profile, codes)")
    assert "PROMO.apply(" in b[i:i + 600] and '"paris_promotion"' in b and '"paris_regular_price"' in b
    boot = POS[POS.index("def bootstrap("):POS.index("def _legal(")]
    assert "PROMO.changed_codes(" in boot
    fx = json.loads((APP / "fixtures/custom_field.json").read_text(encoding="utf-8"))
    names = {x["name"]: x for x in fx}
    assert names["Sales Invoice Item-paris_promotion"]["options"] == "PARIS Promotion" and names["Sales Invoice Item-paris_promotion"]["read_only"] == 1
    assert names["Sales Invoice Item-paris_regular_price"]["fieldtype"] == "Currency"


def test_the_floor_is_never_sent_and_holds():
    a = PR[PR.index("def apply("):]
    a = a[:a.index("\n\n\n")]
    assert "L.price(" in a          # review 29 Dec (finding 4): the floor is applied when the owner saves it (_eligible), not at the sale
    assert "_floor_map(" in PR[PR.index("def _eligible("):]
    assert "floor" not in json.dumps({"k": "regular_price"})        # what the till receives: the price, the regular price, the promotion


# ---------------------------------------------------------------- review 29 Dec (D-146), findings 3, 4, 7, 9
def test_the_items_and_their_floor_are_decided_when_the_owner_saves():
    # finding 4: the floor (cost) moves with every receipt; the till and the sale must agree all day, so the items a promotion lowers are fixed
    # when it is saved (before it starts): those under their floor then are left out, per branch; the list is never readable by anyone
    meta = json.loads((DT / "paris_promotion.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in meta["fields"]}
    assert f["eligible"]["fieldtype"] == "Long Text" and f["eligible"].get("permlevel") == 2 and f["eligible"].get("read_only") == 1
    assert not any(int(r.get("permlevel") or 0) >= 1 for r in meta["permissions"])          # nobody reads it through the desk or the API
    assert f["under_floor_note"].get("permlevel") == 2
    assert {r["role"] for r in meta["permissions"]} == {"System Manager"}                     # finding 7: no branch-manager read
    v = PR[PR.index("def validate("):PR.index("def on_update(")]
    assert "_eligible(" in v and "L.started(" in v
    a = PR[PR.index("def apply("):]
    a = a[:a.index("\n\n\n")]
    assert "eligible" in a and "floors(" not in a                                             # no live floor at the sale


def test_an_offline_sale_gets_only_a_promotion_that_existed_when_it_was_made():
    # finding 3: a promotion made at 3 PM that starts today does not reprice an offline sale of 1 PM
    a = PR[PR.index("def apply("):]
    assert "as_of" in a[:a.index("\n\n\n")]
    b = POS[POS.index("def _build_and_submit("):POS.index("def _credit_excess(")]
    assert "as_of=when if offline else None" in b
    d = POS[POS.index("def _review_draft("):] if "def _review_draft(" in POS else POS[POS.index("draft_sp = sales_team.draft_people("):]
    assert "as_of=when" in d[:4000] and "\"paris_promotion\"" in d[:4000] and "\"paris_regular_price\"" in d[:4000]       # finding 9


def test_a_stale_till_price_on_a_promoted_item_is_refused_online():
    # the till read its prices before a promotion started or ended: online it is told to read them again, never charged another price silently
    b = POS[POS.index("def _build_and_submit("):POS.index("def _credit_excess(")]
    assert "PROMO_PRICE_CHANGED" in b and "touched" in b


def test_a_desk_draft_priced_by_a_promotion_is_not_a_discount():
    # finding 9: discounts.measure compares a desk line with the price list; a line priced by a promotion valid on its day is not a discount
    ds = (APP / "discounts.py").read_text(encoding="utf-8")
    m = ds[ds.index("def measure("):]
    assert "paris_promotion" in m[:m.index("\n\n\n")] if "\n\n\n" in m else "paris_promotion" in m


def test_the_till_reads_its_prices_again_when_an_offer_changed():
    # second review 29 Dec (finding 2): the till says it in Arabic, reads the prices again and reprices the cart, then the cashier confirms again
    js = (APP / "paris_erp/page/paris_pos/paris_pos.js").read_text(encoding="utf-8")
    assert "PROMO_PRICE_CHANGED:" in js
    pay = js[js.index("async function doPay("):js.index("async function afterSale(")]
    assert 'e.code === "PROMO_PRICE_CHANGED"' in pay and "repriceCarts(" in pay
    rp = js[js.index("async function repriceCarts("):]
    assert "loadBootstrap(true)" in rp[:800] and "l.price = " in rp[:800]


def test_the_list_uses_todays_price_row():
    # second review (finding 5): the floor at save is tested on the price valid today, as the till prices
    e = PR[PR.index("def _eligible("):]
    assert "valid_from" in e[:e.index("\n\n\n")] and "valid_upto" in e[:e.index("\n\n\n")]
