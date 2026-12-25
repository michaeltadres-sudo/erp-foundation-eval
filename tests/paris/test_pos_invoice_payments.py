"""The «fast» sales invoice, part 4: several ways to pay at once (design paris-erp/invoice-design.md). The screen's pure arithmetic runs in
node; the server's own rule (pos_logic.settle: change in cash only, PAYMENT_TOO_HIGH) is unchanged and checked here too; the lab gets fake
TEST ways for a wallet and InstaPay (lab/lab_seed.py), real accounts and numbers are for before opening and never in the repo."""
import importlib.util
import pathlib
import re

from pos_pure_js import js, page, run

ROOT = pathlib.Path(__file__).resolve().parents[2]
_P = ROOT / "apps" / "paris_erp" / "paris_erp" / "pos_logic.py"
_spec = importlib.util.spec_from_file_location("pos_logic_inv", _P)
PL = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(PL)


def P(type_, amount):
    return {"type": type_, "amount": amount}


def _fn(name):
    s = page()
    i = s.index(f"function {name}(")
    return s[i:s.find("\n\t}\n", i)]


def test_cash_700_and_card_550_leave_nothing():
    r = run(f"payCalc(1250, {js([P('Cash', 700), P('Bank', 550)])}, 0)")
    assert (r["paid"], r["change"], r["unpaid"], r["tooHigh"]) == (1250, 0, 0, False)


def test_three_ways_at_once():
    r = run(f"payCalc(1250, {js([P('Cash', 500), P('Bank', 400), P('Bank', 350)])}, 0)")
    assert (r["paid"], r["change"], r["unpaid"], r["tooHigh"]) == (1250, 0, 0, False)
    r = run(f"payCalc(1250, {js([P('Cash', 500), P('Bank', 400)])}, 100)")        # + a gift card or points
    assert (r["paid"], r["unpaid"]) == (1000, 250)


def test_card_above_the_total_stops_change_comes_from_cash_only():
    assert run(f"payCalc(1250, {js([P('Bank', 1300)])}, 0)")["tooHigh"] is True
    assert run(f"payCalc(1250, {js([P('Bank', 1300), P('Cash', 10)])}, 0)")["tooHigh"] is True
    r = run(f"payCalc(1250, {js([P('Cash', 1300)])}, 0)")
    assert (r["change"], r["tooHigh"]) == (50, False)
    r = run(f"payCalc(1250, {js([P('Bank', 1000), P('Cash', 300)])}, 0)")
    assert (r["change"], r["tooHigh"]) == (50, False)
    assert run(f"payCalc(1250, {js([P('Cash', 10)])}, 1260)")["tooHigh"] is True    # a gift card above the total
    assert run(f"payCalc(1250, {js([P('Cash', 100)])}, 1200)")["tooHigh"] is False   # its excess is within the cash: given back in cash


def test_the_server_rule_is_unchanged():
    ok = PL.settle(1250, [{"mode_of_payment": "Cash", "type": "Cash", "amount": 700}, {"mode_of_payment": "TEST Card", "type": "Bank", "amount": 550}])
    assert (ok["code"], ok["unpaid"], ok["change"]) == (None, 0.0, 0.0)
    assert PL.settle(1250, [{"mode_of_payment": "TEST Card", "type": "Bank", "amount": 1300}])["code"] == "PAYMENT_TOO_HIGH"
    assert PL.settle(1250, [{"mode_of_payment": "Cash", "type": "Cash", "amount": 1300}])["change"] == 50.0
    assert PL.settle(1250, [{"mode_of_payment": "Cash", "type": "Cash", "amount": 1000}])["unpaid"] == 250.0


def test_unpaid_is_credit():
    r = run(f"payCalc(1250, {js([P('Cash', 1000)])}, 0)")
    assert (r["unpaid"], r["change"]) == (250, 0)
    up = _fn("updatePay")
    assert "pp-credit-warn" in up and "credit_limit" in up          # within / above the limit: the screen warns, the server decides (P11, U12)


def test_arabic_names_for_the_ways():
    cases = [("Cash", "Cash", "كاش"), ("TEST Card", "Bank", "فيزا (تجربة)"), ("TEST Wallet", "Bank", "محفظة (تجربة)"),
             ("TEST InstaPay", "Bank", "إنستاباي (تجربة)"), ("Gift Card", "General", "كارت هدية"), ("Vodafone Cash", "Bank", "فودافون كاش"),
             ("Orange Cash", "Bank", "أورنج كاش"), ("Bank Misr POS", "Bank", "بطاقة — Bank Misr POS"), ("Something", "General", "Something")]
    for mode, type_, want in cases:
        assert run(f"modeAr({js(mode)}, {js(type_)})") == want, mode


def test_the_screen_and_the_paper_use_the_arabic_names():
    assert "modeAr(" in _fn("modeLabel")
    s = page()
    assert "rc-row\"><span>${esc(p.mode_of_payment)}" not in s
    assert "label: modeLabel(" in _fn("rcPayments")


def test_lab_has_fake_wallet_and_instapay_on_every_branch():
    seed = (ROOT / "lab/lab_seed.py").read_text(encoding="utf-8")
    for mop in ("TEST Wallet", "TEST InstaPay"):
        assert f'"{mop}"' in seed, mop
    assert re.search(r"EXTRA_MODES\s*=\s*\(", seed) and "def payment_modes(" in seed
    pm = seed[seed.index("def payment_modes("):seed.index("\n\n\n", seed.index("def payment_modes("))]
    assert "for _code, _w, prof" in pm and 'append("payments"' in pm and "mode_of_payment" in pm
    assert re.search(r"^\s+payment_modes\(\)", seed, re.M)            # called by main() after the profiles
    for m in re.findall(r'\("(TEST [A-Za-z]+)", "(TEST [A-Za-z ]+ Clearing)"', seed):
        assert m[0].startswith("TEST ") and m[1].startswith("TEST ")


def test_a_new_way_fills_itself_with_what_is_left():
    rp = _fn("addWay")
    assert "unpaid" in rp and "auto = false" in rp
