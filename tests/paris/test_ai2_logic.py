"""AI-2 (D-127 (2), D-126 rules): the cashier pattern watch, pure part. No Frappe."""
import pathlib
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import ai_cashier_logic as L  # noqa: E402


def r(user, branch, invoices=40, returns=1, cancels=0, discount=0, gross=4000, drawer_diffs=0, unusual=0):
    return {"user": user, "branch": branch, "invoices": invoices, "returns": returns, "cancels": cancels, "discount": discount, "gross": gross,
            "drawer_diffs": drawer_diffs, "unusual": unusual}


def test_lead_against_the_other_cashiers_of_the_branch():
    rows = [r("a", "W1", returns=8), r("b", "W1", returns=1), r("c", "W1", returns=2), r("d", "W2", returns=8)]
    found = L.leads(rows)
    assert [f["user"] for f in found] == ["a"]                      # d is alone in W2: nothing to compare
    # Gemini R30 feature 4 claim 4 (D-072 reason: the tuple changed): the count as it is, then the cashier and the others' average in the SAME
    # unit the comparison used (per 100 invoices for returns, cancels and unusual cases): 8 of 40 = 20, the others 2.5 and 5 = 3.75
    assert found[0]["signals"] == [("returns", 8, 20, 3.8)]


def test_small_counts_and_few_invoices_give_no_lead():
    assert L.leads([r("a", "W1", returns=2), r("b", "W1", returns=0)]) == []          # 2 < MIN_COUNT 3
    assert L.leads([r("a", "W1", invoices=5, returns=5), r("b", "W1", returns=0)]) == []


def test_busy_cashier_compared_per_100_invoices():
    assert L.leads([r("a", "W1", invoices=200, returns=6), r("b", "W1", invoices=40, returns=2)]) == []


def test_discount_and_drawer_and_unusual():
    rows = [r("a", "W1", discount=600, drawer_diffs=4, unusual=3), r("b", "W1", discount=100), r("c", "W1", discount=120, drawer_diffs=1)]
    sig = {s[0] for s in L.leads(rows)[0]["signals"]}
    assert sig == {"discount_pct", "drawer_diffs", "unusual"}


def test_at_most_three_strongest_first():
    rows = [r(u, "W1", returns=n) for u, n in (("a", 3), ("b", 12), ("c", 6), ("d", 9), ("e", 0), ("f", 0), ("g", 0), ("h", 0))]
    assert [f["user"] for f in L.leads(rows)] == ["b", "d"]          # c (6) is under twice the others' average
    rows += [r("x", "W2", returns=4), r("x2", "W2", returns=0), r("y", "W3", returns=20), r("y2", "W3", returns=1)]
    got = [f["user"] for f in L.leads(rows)]
    assert len(got) == 3 and set(got[:2]) == {"x", "y"}


def test_pseudonyms_no_digit_and_unmask():
    p = L.pseudonyms(["z@x.com", "a@x.com"])
    assert p["a@x.com"] == "كاشير-أ" and not any(ch.isdigit() for v in p.values() for ch in v)
    assert L.unmask("راجع كاشير-أ وكاشير-ب", p, {"a@x.com": "سميرة", "z@x.com": "منى"}) == "راجع سميرة ومنى"


def test_facts_hold_no_name_and_text_values():
    found = L.leads([r("samira@x.com", "W1", returns=8), r("mona@x.com", "W1", returns=1), r("hoda@x.com", "W1", returns=2)])
    p = L.pseudonyms(["samira@x.com", "mona@x.com", "hoda@x.com"])
    f = L.build_facts(found, p, {"W1": "باريس"}, 28)
    flat = str(f)
    assert "samira" not in flat and "@" not in flat and "كاشير-" in flat
    L.assert_safe(f, names=["Samira Adel"])
    for item in f["حاجات تتراجع"]:
        assert all(isinstance(v, str) for v in item.values())


def test_validator_numbers_and_accusation():
    found = L.leads([r("a", "W1", returns=8), r("b", "W1", returns=1), r("c", "W1", returns=2)])
    f = L.build_facts(found, L.pseudonyms(["a", "b", "c"]), {"W1": "باريس"}, 28)
    # D-072 reason: the others' average is now per 100 invoices (3.8, Gemini R30 claim 4), no longer the raw 1.5
    assert L.check(["- كاشير-أ: المرتجعات 8 يعني 20 لكل مية فاتورة ومتوسط الباقيين 3.8، راجع فواتير المرتجع"], f) == (True, [])
    assert L.check(["- كاشير-أ: المرتجعات 9"], f) == (False, ["9"])
    ok, bad = L.check(["- كاشير-أ سرق فلوس"], f)
    assert not ok and bad == ["سرق"]


def test_ready_lines_pass_the_validator():
    found = L.leads([r("a", "W1", returns=8, discount=600), r("b", "W1", returns=1, discount=100), r("c", "W1", returns=2, discount=120)])
    f = L.build_facts(found, L.pseudonyms(["a", "b", "c"]), {"W1": "باريس"}, 28)
    lines = L.ready_lines(f)
    assert len(lines) == 1 and lines[0].startswith("راجع كاشير-أ في باريس") and L.check(lines, f)[0]


def test_assert_safe_refuses_phone_cost_and_names():
    for bad in ({"x": "01012345678"}, {"x": "تكلفة"}, {"x": "samira adel"}):
        try:
            L.assert_safe(bad, names=["Samira Adel"])
        except ValueError:
            continue
        raise AssertionError(bad)



def test_busy_cashier_shown_in_the_same_unit_as_compared():
    """Gemini R30 feature 4 claim 4: a busy cashier beside quiet ones is shown per 100 invoices next to the others' per-100 average."""
    found = L.leads([r("a", "W1", invoices=200, returns=40), r("b", "W1", invoices=20, returns=1), r("c", "W1", invoices=20, returns=1)])
    sig = found[0]["signals"][0]
    assert sig == ("returns", 40, 20, 5)                 # 40 of 200 = 20 per 100; the others 5 and 5
    f = L.build_facts(found, L.pseudonyms(["a", "b", "c"]), {"W1": "باريس"}, 28)
    item = f["حاجات تتراجع"][0]
    assert item["المرتجعات"] == "40" and item["المرتجعات لكل مية فاتورة"] == "20"
    assert item["متوسط باقي كاشيرية الفرع (المرتجعات لكل مية فاتورة)"] == "5"
    line = L.ready_lines(f)[0]
    assert "لكل مية فاتورة 20" in line and "متوسط باقي الكاشيرية 5" in line and "100" not in line


def test_discount_shown_as_it_was_compared():
    found = L.leads([r("a", "W1", discount=600), r("b", "W1", discount=100), r("c", "W1", discount=120)])
    assert found[0]["signals"][0][0] == "discount_pct" and found[0]["signals"][0][1] == found[0]["signals"][0][2]


def test_accusing_words_by_word_not_inside_another_word():
    """Gemini R30 feature 4 claim 3: «المنصب» holds «نصب» but accuses nobody; the accusing words and their forms are still refused."""
    facts = {"حاجات تتراجع": []}
    assert L.accusing("راجع المنصب بتاع الستارة") == []
    for bad in ("الكاشير سرق", "فيه سرقة", "ده نصاب", "شكله اتسرق", "حرامية", "متهمة", "it looks like theft"):
        assert L.accusing(bad), bad
    assert L.check(["- كاشير-أ: راجع المنصب بتاع الستارة"], facts)[1] != ["نصب"]
