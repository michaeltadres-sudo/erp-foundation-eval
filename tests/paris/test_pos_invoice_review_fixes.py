"""The independent review of the «fast» sales invoice (PASS WITH FIXES, 25 Dec 2026), items 1-5:
1 two ways to pay never show the same Arabic name (our own Mode of Payment.paris_label_ar wins over the guess; a name two ways still share
  says the raw mode name too, on the chips, the rows, the customer copy and the close-shift table);
2 the manager's PIN is never kept in the screen's state nor reachable from window.parisPOS; a redraw that empties a typed PIN says so;
3 before opening: the empty legal settings of the customer copy are listed (per company: tax number and commercial register; per branch
  warehouse: address and phone), on the owner home's alerts and the owner lab check, with no new permission;
4 the last customer copy (name, mobile, address) lives for the tab and the shift only (sessionStorage), never in localStorage;
5 the return copy carries the customer's address when the original invoice has one.
The screen's pure parts run in node (pos_pure_js); the rest are static checks of the files. Fake data only."""
import importlib.util
import json
import pathlib
import re

from pos_pure_js import js, page, run

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
POS = (APP / "api/pos.py").read_text(encoding="utf-8")
SEED = (ROOT / "lab/lab_seed.py").read_text(encoding="utf-8")


def _fn(name, src=None):
    s = src or page()
    i = s.index(f"function {name}(")
    return s[i:s.find("\n\t}\n", i)]


def _py(name, src=POS):
    i = src.index(f"def {name}(")
    j = src.find("\n\n\n", i)
    return src[i:j if j > 0 else None]


def M(mode, type_, label=None):
    d = {"mode_of_payment": mode, "type": type_}
    if label is not None:
        d["label_ar"] = label
    return d


# ---------------------------------------------------------------- 1. one Arabic name per way
def test_our_own_label_wins_over_the_guess():
    assert run("modeAr('Bank Transfer', 'Bank', 'تحويل بنكي')") == "تحويل بنكي"           # not «بطاقة — Bank Transfer»
    assert run("modeAr('Vodafone Cash', 'Bank', 'فودافون كاش (فرع ١)')") == "فودافون كاش (فرع ١)"
    assert run("modeAr('Cash', 'Cash', 'نقدي')") == "نقدي"
    assert run("modeAr('Bank Transfer', 'Bank', '   ')") == "بطاقة — Bank Transfer"           # an empty label is no label
    assert run("modeAr('Bank Transfer', 'Bank', null)") == "بطاقة — Bank Transfer"
    # a TEST way still says so, once
    assert run("modeAr('TEST Wallet', 'Bank', 'محفظة')") == "محفظة (تجربة)"
    assert run("modeAr('TEST Wallet', 'Bank', 'محفظة (تجربة)')") == "محفظة (تجربة)"


def test_two_ways_with_the_same_arabic_name_each_say_their_raw_name():
    modes = [M("Cash", "Cash"), M("Vodafone Wallet", "Bank"), M("Etisalat Wallet Pay", "General"), M("TEST Card", "Bank"),
             M("Visa", "Bank"), M("Visa POS 2", "Bank"), M("Gift Card", "General")]
    # «Etisalat Wallet Pay» is guessed «اتصالات كاش»; «Vodafone Wallet» «فودافون كاش»: distinct, kept short
    labels = run(f"modeLabels({js(modes)})")
    assert labels["Cash"] == "كاش"
    assert labels["Vodafone Wallet"] == "فودافون كاش"
    assert labels["Visa"] == "فيزا — Visa" and labels["Visa POS 2"] == "فيزا — Visa POS 2"
    assert labels["TEST Card"] == "فيزا (تجربة)"                                          # «فيزا (تجربة)» is not «فيزا»: distinct
    assert labels["Gift Card"] == "كارت هدية"
    assert len(set(labels.values())) == len(labels)


def test_two_wallets_and_two_cards_are_told_apart():
    modes = [M("Wallet A", "Bank"), M("Wallet B", "Bank"), M("Card X", "Bank"), M("Card Y", "Bank"), M("Cash", "Cash")]
    labels = run(f"modeLabels({js(modes)})")
    assert labels == {"Wallet A": "محفظة — Wallet A", "Wallet B": "محفظة — Wallet B", "Card X": "فيزا — Card X", "Card Y": "فيزا — Card Y",
                      "Cash": "كاش"}
    # with our own labels set, the names differ and stay short
    modes = [M("Wallet A", "Bank", "محفظة فودافون"), M("Wallet B", "Bank", "محفظة اتصالات"), M("Card X", "Bank", "فيزا البنك الأهلي"),
             M("Card Y", "Bank", "فيزا بنك مصر"), M("Cash", "Cash")]
    labels = run(f"modeLabels({js(modes)})")
    assert labels == {"Wallet A": "محفظة فودافون", "Wallet B": "محفظة اتصالات", "Card X": "فيزا البنك الأهلي", "Card Y": "فيزا بنك مصر",
                      "Cash": "كاش"}
    # a label set to the same name on two ways is still told apart
    modes = [M("Wallet A", "Bank", "محفظة"), M("Wallet B", "Bank", "محفظة")]
    assert run(f"modeLabels({js(modes)})") == {"Wallet A": "محفظة — Wallet A", "Wallet B": "محفظة — Wallet B"}
    # two cash ways: each its raw name too
    assert run(f"modeLabels({js([M('Cash', 'Cash'), M('Cash Drawer 2', 'Cash')])})") == {"Cash": "كاش — Cash", "Cash Drawer 2": "كاش — Cash Drawer 2"}


def test_unknown_bank_ways_and_a_repeated_mode():
    modes = [M("Bank Misr POS", "Bank"), M("Bank Transfer", "Bank"), M("Bank Transfer", "Bank")]
    labels = run(f"modeLabels({js(modes)})")
    # each already says its raw name; the same mode listed twice is one way, not a clash
    assert labels == {"Bank Misr POS": "بطاقة — Bank Misr POS", "Bank Transfer": "بطاقة — Bank Transfer"}
    assert run("modeLabels(null)") == {} and run("modeLabels([])") == {}


def test_the_screen_uses_one_label_everywhere():
    s = page()
    ml = _fn("modeLabel")
    assert "modeLabels(" in ml and "modeAr(" in ml                    # the bootstrap's labels first, the guess for a way it does not list
    rp = _fn("renderPay")
    assert "modeAr(" not in rp, "the way chips use modeLabel too"
    assert rp.count("modeLabel(") >= 2                                 # the chips and the rows
    assert re.search(r'class="pp-way[^`]*data-mode="\$\{esc\(x\.mode_of_payment\)\}"', rp), "each chip keeps its own data-mode"
    assert 'data-mode="${esc(r.mode)}"' in rp, "each row keeps its own data-mode"
    assert "label: modeLabel(" in _fn("rcPayments")                    # the customer copy
    oc = s[s.index("async function openClose("):s.index("// ------------------------------------------------------------------ offline queue sync")]
    assert "modeLabel(" in oc and 'data-mode="${esc(x.mode_of_payment)}"' in oc   # the close-shift count table
    assert s.count("modeAr(") == ml.count("modeAr(") + _block_count("modeAr("), "modeAr is called only inside modeLabel (and the pure block)"


def _block_count(needle):
    s = page()
    b = s.split("// INV pure begin", 1)[1].split("// INV pure end", 1)[0]
    return b.count(needle)


def test_the_field_is_ours_and_sent_in_the_bootstrap():
    cf = json.loads((APP / "fixtures/custom_field.json").read_text(encoding="utf-8"))
    f = [x for x in cf if x["name"] == "Mode of Payment-paris_label_ar"]
    assert len(f) == 1
    f = f[0]
    assert (f["dt"], f["fieldname"], f["fieldtype"], f["module"]) == ("Mode of Payment", "paris_label_ar", "Data", "PARIS ERP")
    assert int(f.get("permlevel", 0)) == 0 and not int(f.get("reqd", 0))
    b = _py("bootstrap")
    assert '"label_ar"' in b and "_mode_labels(profile)" in b
    ml = _py("_mode_labels")
    assert "has_field" in ml and "paris_label_ar" in ml                # a site before the fixture still answers (no label)
    # the money rules read the types only, unchanged
    assert _py("_mode_types").count("paris_label_ar") == 0


def test_lab_sets_clearly_test_labels():
    pl = _py("payment_labels", SEED)
    for mop in ("TEST Card", "TEST Wallet", "TEST InstaPay"):
        assert f'"{mop}"' in pl, mop
    labels = re.findall(r'"(TEST [A-Za-z]+)":\s*"([^"]+)"', pl)
    assert len(labels) == 3 and all("تجربة" in ar for _m, ar in labels), labels
    assert len({ar for _m, ar in labels}) == 3
    assert "paris_label_ar" in pl and "has_field" in pl
    assert re.search(r"^\s+payment_labels\(\)", SEED, re.M)            # called by main()
    i, j = SEED.index("def main("), SEED.index('if __name__ == "__main__"')
    m = SEED[i:j]
    assert m.index("payment_modes()") < m.index("payment_labels()")


# ---------------------------------------------------------------- 2. the manager's PIN
def test_no_pin_in_the_screens_state():
    s = page()
    assert "apprPin" not in s, "the PIN is read from its box at the sale only, never kept in S.pay"
    fp = s[s.index("const freshPay = "):s.index("\n", s.index("discReason", s.index("const freshPay = ")))]
    assert "pinTyped: false" in fp
    w = s[s.index("window.parisPOS = {"):s.index("};", s.index("window.parisPOS = {"))]
    assert "pp-appr-pin" not in w and "pin" not in w.lower().replace("pending", ""), w


def test_input_keeps_only_a_typed_flag():
    bp = _fn("bindPay")
    i = bp.index('t.id === "pp-appr-pin"')
    seg = bp[i:bp.index("} else if", i)]
    assert "pinTyped = !!t.value" in seg and "apprAgain = false" in seg
    assert "= t.value" not in seg.replace("!!t.value", ""), "the PIN's value is never copied anywhere"


def test_a_redraw_that_empties_a_typed_pin_asks_again():
    r = run("pinLost({pinTyped: true, apprAgain: false}, false)")
    assert (r["pinTyped"], r["apprAgain"], r["apprWhy"]) == (False, True, "redraw")
    r = run("pinLost({pinTyped: false, apprAgain: false}, true)")         # a value still in the box that the redraw will empty
    assert (r["apprAgain"], r["apprWhy"]) == (True, "redraw")
    r = run("pinLost({pinTyped: false, apprAgain: false}, false)")        # nothing typed: nothing to ask
    assert r["apprAgain"] is False and "apprWhy" not in r
    r = run("pinLost({pinTyped: false, apprAgain: true, apprWhy: 'disc'}, false)")   # the discount note stays the discount note
    assert (r["apprAgain"], r["apprWhy"]) == (True, "disc")
    rp = _fn("renderPay")
    assert rp.index("pinLost(") < rp.index("m.innerHTML"), "checked before the box is drawn again"
    assert "اكتب الرقم السري تاني" in rp and "الخصم اتغيّر: المدير يكتب الرقم السري تاني." in rp
    assert 'id="pp-appr-again"' in rp


def test_a_changed_discount_still_clears_the_pin_and_asks_again():
    dc = _fn("discountChanged")
    assert "pinTyped = false" in dc and "apprAgain = true" in dc and 'pin.value = ""' in dc and 'apprWhy = "disc"' in dc
    # the PIN goes to the server once, from its box, with this sale only
    bp = _fn("buildPayload")
    assert "approval_pin = { user: au.value.trim(), pin: ap.value }" in bp


# ---------------------------------------------------------------- 3. before opening: empty legal settings
def _readiness():
    spec = importlib.util.spec_from_file_location("legal_readiness_logic_t", APP / "legal_readiness_logic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)                                         # pure: no Frappe
    return m


def test_missing_legal_settings_are_listed_per_company_and_branch():
    R = _readiness()
    comps = [{"name": "TEST Co A", "tax_id": "TEST-1", "paris_commercial_register": ""},
             {"name": "TEST Co B", "tax_id": " ", "paris_commercial_register": None},
             {"name": "TEST Co C", "tax_id": "TEST-2", "paris_commercial_register": "TEST-CR"}]
    whs = [{"name": "TEST-WH-1", "company": "TEST Co A", "address_line_1": "TEST street", "phone_no": ""},
           {"name": "TEST-WH-2", "company": "TEST Co A", "city": "TEST city", "mobile_no": "000-1"},
           {"name": "TEST-WH-3", "company": "TEST Co C"}]
    rows = R.missing_rows(comps, whs)
    assert rows == [
        {"kind": "company", "name": "TEST Co A", "missing": ["paris_commercial_register"]},
        {"kind": "company", "name": "TEST Co B", "missing": ["tax_id", "paris_commercial_register"]},
        {"kind": "warehouse", "name": "TEST-WH-1", "company": "TEST Co A", "missing": ["phone"]},
        {"kind": "warehouse", "name": "TEST-WH-3", "company": "TEST Co C", "missing": ["address", "phone"]},
    ]
    assert R.missing_rows(comps[2:], whs[1:2]) == []
    assert R.missing_rows([], []) == []


def test_readiness_reads_the_same_fields_the_copy_prints():
    R = _readiness()
    src = (APP / "legal_readiness.py").read_text(encoding="utf-8")
    legal = _py("_legal")
    for f in ("tax_id", "paris_commercial_register", "address_line_1", "address_line_2", "city", "phone_no", "mobile_no"):
        assert f in legal and f in R.COMPANY_FIELDS + R.ADDRESS_FIELDS + R.PHONE_FIELDS, f
    assert R.COMPANY_FIELDS == ("tax_id", "paris_commercial_register")
    assert "POS Profile" in _py("collect", src) and '"disabled": 0' in _py("collect", src)   # the branches that print copies
    assert "L.missing_rows(" in _py("missing_list", src)


def test_readiness_endpoint_is_the_owners_only_and_a_read():
    src = (APP / "legal_readiness.py").read_text(encoding="utf-8")
    logic = (APP / "legal_readiness_logic.py").read_text(encoding="utf-8")
    assert "frappe" not in logic.split('"""', 2)[2], "the logic is pure"
    wl = re.findall(r'@frappe\.whitelist\(([^)]*)\)\s*\ndef (\w+)\(', src)
    assert [n for _a, n in wl] == ["missing"]
    assert "allow_guest" not in wl[0][0] and '"GET"' in wl[0][0]
    body = _py("missing", src)
    assert "owner_home.has_permission(throw=True" in body                # the owner home's own gate: nothing opened to anyone
    assert "ignore_permissions" not in src and ".save(" not in src and ".insert(" not in src and "set_value" not in src and "db.sql" not in src


def test_owner_home_shows_the_count():
    L = (APP / "owner_home_logic.py").read_text(encoding="utf-8")
    keys = re.search(r"ALERT_KEYS = \(([^)]*)\)", L).group(1)
    assert '"legal"' in keys
    oh = (APP / "owner_home.py").read_text(encoding="utf-8")
    assert '("legal", "paris_erp.legal_readiness", "missing_list")' in oh
    html = (APP / "public/html/owner_home.html").read_text(encoding="utf-8")
    assert re.search(r'legal: "[^"]*ناقص[^"]*"', html)
    spec = importlib.util.spec_from_file_location("owner_home_logic_t", APP / "owner_home_logic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.alert("legal", 0)["lvl"] == "ok" and m.alert("legal", 2)["lvl"] == "warn"


def test_lab_check_runs_it():
    lc = (ROOT / "lab/lab_check.py").read_text(encoding="utf-8")
    assert "paris_erp.legal_readiness.missing" in lc
    assert "legal_settings_ready_before_opening" in lc and "legal_readiness_refused_to_a_non_owner" in lc


# ---------------------------------------------------------------- 4. the last customer copy
def test_last_copy_lives_in_the_session_and_goes_at_shift_close():
    store = ("(() => { const d = {}; return { getItem: (k) => (k in d ? d[k] : null), setItem: (k, v) => { d[k] = String(v); }, "
             "removeItem: (k) => { delete d[k]; }, _d: d }; })()")
    r = run(f"(() => {{ const s = {store}, l = {store}; const rc = {{ customer: {{ name: 'TEST', phone: '01000000000', address: 'TEST' }} }}; "
            "const ok = rcKeep(s, 'k', rc); const back = rcRead(s, 'k'); l.setItem('k', 'old'); rcDrop([s, l, null], 'k'); "
            "return { ok, back, after: rcRead(s, 'k'), legacy: l.getItem('k') }; })()")
    assert r["ok"] is True and r["back"]["customer"]["address"] == "TEST" and r["after"] is None and r["legacy"] is None
    r = run("rcKeep({ setItem: () => { throw new Error('full'); } }, 'k', {})")
    assert r is False                                                  # a full store: the reprint uses the copy in memory
    assert run("rcRead({ getItem: () => '{bad' }, 'k')") is None
    s = page()
    kr = _fn("keepReceipt")
    assert "localStorage" not in kr and "rcKeep(" in kr and "sessionStorage" in s
    rl = _fn("reprintLast")
    assert "localStorage" not in rl and "rcRead(" in rl
    oc = s[s.index("async function openClose("):s.index("// ------------------------------------------------------------------ offline queue sync")]
    i = oc.index("S.boot.open_shift = null;")
    assert "forgetReceipt()" in oc[i - 200:i + 400]
    fr = _fn("forgetReceipt")
    assert "S.lastReceipt = null" in fr and "rcDrop(" in fr and "localStorage" in fr   # a copy an older screen kept is removed too
    st = s[s.index("async function start("):]
    assert "forgetLegacyReceipt()" in st


# ---------------------------------------------------------------- 5. the return copy's address
def test_return_copy_has_the_customer_address_when_the_sale_had_one():
    f = _py("find_invoice_for_return")
    assert "paris_customer_address" in f and '"customer_address": inv.paris_customer_address' in f
    i = f.index("if approval:")
    j = f.index("filters = {", i)
    assert "address" not in f[i:j], "an approved cross-branch return still shows no customer data"
    s = page()
    seg = s[s.index('kindLabel: "مرتجع"'):s.index("keepReceipt(rrc)")]
    assert "address: st.inv.customer_address" in seg
    html = run("receiptHtml({kindLabel: 'مرتجع', customer: {name: 'TEST', phone: '', address: 'TEST شارع'}, lines: [], total: 0})")
    assert "TEST شارع" in html
