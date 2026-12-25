"""The «fast» sales invoice, part 1: the selling screen's layout (design paris-erp/invoice-design.md, 24 Dec 2026). Static checks of
paris_pos.js / paris_pos.css plus the cash buttons in node. The real look at 350 / 390 / 1366 px is checked by the screen's e2e
(tests/paris/pos_ui_e2e.py U21), not here."""
import pathlib
import re

from pos_pure_js import css, js, page, run

ROOT = pathlib.Path(__file__).resolve().parents[2]
E2E = [ROOT / "tests/paris/pos_ui_e2e.py", ROOT / "tests/paris/pages_phone_e2e.py", ROOT / "lab/lab_check.py"]
DYNAMIC = ("pp-close-expected-", "pp-close-diff-")          # built from the mode's name (idOf)


def _fn(name):
    s = page()
    i = s.index(f"function {name}(")
    j = s.find("\n\t}\n", i)
    return s[i:j]


def test_every_element_id_the_e2e_tests_use_is_still_on_the_screen():
    s = page()
    used = set()
    for f in E2E:
        used |= set(re.findall(r"#(pp-[a-z0-9-]+)", f.read_text(encoding="utf-8")))
    missing = []
    for i in sorted(used):
        if i.startswith(DYNAMIC):
            assert i[:i.rindex("-") + 1] in s, i
            continue
        if f'id="{i}"' not in s and f'"{i}"' not in s:
            missing.append(i)
    assert not missing, missing


def test_the_classes_the_e2e_tests_use_are_still_on_the_screen():
    s = page()
    for c in ("pp-line", "pp-np-mode", "pp-np-key", "pp-pay-amt", "pp-result", "pp-model", "pp-cell", "pp-tab", "pp-cust-row", "pp-line-note-btn",
              "pp-ret-invoice", "pp-ret-qty", "pp-close-count", "pp-modal", "pp-leave", "pp-q", "pp-x"):
        assert re.search(r"[\"' ]" + c + r"[\"' ]", s), c


def test_payment_is_inline_not_a_dialog():
    s = page()
    sk = _fn("skeleton")
    assert 'id="pp-pay"' in sk and 'class="pp-paypanel' in sk                 # a part of the screen, not created by modal()
    assert not re.search(r'modal\(\s*"pp-pay"', s)
    op = _fn("openPay")
    assert 'classList.add("open")' in op and "renderPay()" in op


def test_hassal_is_sticky_in_the_screen_above_the_bar():
    sk = _fn("skeleton")
    bar = sk[sk.index('class="pp-paybar"'):]
    assert 'id="pp-pay-btn"' in bar and 'id="pp-pay-confirm"' in bar and 'id="pp-pay-cancel"' in bar and "حصّل" in bar
    c = css()
    rule = re.search(r"\.pp-paybar\s*\{([^}]*)\}", c).group(1)
    # the bar is the last row of #pp-root (a flex column), never fixed to the window: paris_nav.js ends #pp-root above the dock
    assert "flex: none" in rule and "position: fixed" not in rule
    assert re.search(r"#pp-root\s*\{[^}]*flex-direction:\s*column", c)
    nav = (ROOT / "apps/paris_erp/paris_erp/public/js/paris_nav.js").read_text(encoding="utf-8")
    assert "body.pn-has-dock #pp-root{bottom:var(--pn-dock,64px)}" in nav
    assert re.search(r"\.pp-main\s*\{[^}]*overflow-y:\s*auto", c)          # the lines scroll, the bar stays


def test_total_always_in_view_with_pieces_and_discount():
    sk = _fn("skeleton")
    assert 'class="pp-sum"' in sk and 'id="pp-sum-total"' in sk and 'id="pp-sum-sub"' in sk
    rs = _fn("renderSummary")
    assert "t.payable" in rs and "t.qty" in rs and "الخصم" in rs
    assert re.search(r"\.pp-sum\s*\{[^}]*position:\s*sticky", css())


def test_more_holds_what_is_not_used_in_every_sale():
    sk = _fn("skeleton")
    more = sk[sk.index('id="pp-more"'):sk.index("</nav>", sk.index('id="pp-more"'))]
    for i in ("pp-return-btn", "pp-exchange-btn", "pp-cash-btn", "pp-close-btn", "pp-sync-btn", "pp-reprint-btn"):
        assert f'id="{i}"' in more, i
    assert 'id="pp-more-btn"' in sk and "المزيد" in sk and 'id="pp-more-badge"' in sk       # the pending count beside it
    # on a computer it is a row of the header; on a phone a sheet opened by «المزيد»
    c = css()
    assert re.search(r"@media \(max-width: 999px\)[\s\S]*#pp-more\s*\{[^}]*display:\s*none", c)
    assert re.search(r"#pp-more\.open\s*\{", c)


def test_scan_box_with_the_list_of_models():
    sk = _fn("skeleton")
    assert 'id="pp-search"' in sk and 'id="pp-models-btn"' in sk and "أو اختار من القايمة" in sk and 'id="pp-models"' in sk


def test_lines_show_name_price_before_and_after_stepper_and_one_edit_button():
    rc = _fn("renderCart")
    for x in ("pp-lname", "<s", "pp-step-btn", "pp-line-edit", "pp-line-note-btn", "data-key", "data-item", "data-qty", "data-disc", "itemTitle("):
        assert x in rc, x
    lp = _fn("linePanel")
    assert "numpadHtml(LINE_MODES" in lp and "pp-lsp-pick" in lp and "pp-split" in lp
    nh = _fn("numpadHtml")
    assert "pp-np-mode" in nh and "pp-np-key" in nh and 'data-key="del"' in nh


def test_customer_strip_and_the_two_invoice_buttons():
    sk = _fn("skeleton")
    assert 'id="pp-cust-btn"' in sk and 'id="pp-cust-info"' in sk
    assert 'id="pp-invdisc-btn"' in sk and "خصم الفاتورة" in sk and 'id="pp-sp-btn"' in sk


def test_payment_parts():
    rp = _fn("renderPay")
    for x in ("pp-way", "pp-cashq", "pp-pay-add", "طريقة تانية", "pp-pay-paid", "pp-pay-change", "pp-pay-remaining", "pp-pay-whatsapp", "pp-redeem-btn",
              "modeLabel("):                     # review item 1 (D-072): the chips' Arabic names through modeLabel (modeAr + one name per way)
        assert x in rp, x
    assert "modeAr(" in _fn("modeLabel")
    cb = _fn("cashButtons")                       # drawn again live as the amounts change (updatePay)
    assert "pp-cash-q" in cb and "cashChoices(" in cb and "cashButtons(" in _fn("updatePay")


def test_phone_and_shop_computer_layouts():
    c = css()
    assert re.search(r"\.pp-main\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s+\d+px", c)     # lines | customer + payment
    assert re.search(r"@media \(max-width: 999px\)[\s\S]*\.pp-main\s*\{[^}]*display:\s*flex", c)         # one column on a phone
    assert "@media (max-width: 380px)" in c                                                              # 350 px phones


def test_cash_buttons_exact_then_round_ups():
    assert run("cashChoices(1250)") == [1250, 1300, 1400, 1500]
    assert run("cashChoices(1272)") == [1272, 1300, 1400, 1500]
    assert run("cashChoices(1250.4)") == [1251, 1300, 1400, 1500]
    assert run("cashChoices(300)") == [300, 400, 500]
    assert run("cashChoices(0)") == [0]
    assert run("cashChoices(-5)") == [0]


def test_kept_functions():
    s = page()
    for f in ("function cartTotals(", "function discountCheck(", "function localChecks(", "function buildPayload(", "function syncNow(", "DB.qPut("):
        assert f in s, f
    assert 'pos("submit_invoice"' in s
    assert run("payable(100.5)") == 100 and run("payable(101.5)") == 102 and run(f"cartTotals({js({'lines': [], 'invDisc': 0})}).payable") == 0
