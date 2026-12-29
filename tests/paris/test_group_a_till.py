"""Group A, the till and the bar (static checks of the shipped files; the server parts have runtime scripts):
- D-145 (1): the till offers the cashier's OWN shift from an earlier day a «close it» button instead of a disabled open form;
- trial remarks of 26 Dec (his phone): no server English text on the screen for anyone; a NOT_A_CASHIER refusal carries its own
  «sign out and enter as the cashier» button; a dialog with a way home leaves the PARIS bar visible; where the PARIS bar shows, Frappe's own phone
  tab bar is hidden (one bar, not two) and the dock goes back to the bottom;
- D-148: the till asks the server for the owner's own drawers and never offers him a cashier's.
NOT TESTED here: how the screens look in a real browser (pos_ui_e2e / pages_phone_e2e)."""
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"
POS = (APP / "paris_erp/page/paris_pos/paris_pos.js").read_text(encoding="utf-8")
CSS = (APP / "paris_erp/page/paris_pos/paris_pos.css").read_text(encoding="utf-8")
NAV = (APP / "public/js/paris_nav.js").read_text(encoding="utf-8")


def test_old_own_shift_gets_a_close_button():
    assert "SHIFT_OLD_MINE" in POS and 'id="pp-close-old-btn"' in POS
    assert "sh.user === S.user && oldDay < today);" in POS and "S.boot.server_time" in POS
    i = POS.index('"#pp-close-old-btn"')
    assert "openClose()" in POS[i:i + 300]


def test_no_server_english_text_on_the_screen():
    assert "<small>${esc(code)}" not in POS                 # the server's detail is no longer drawn
    assert POS.count('console.warn("PARIS", code') == 2      # it goes to the console (showMsg and boxError)


def test_not_a_cashier_refusal_gives_a_way_out():
    assert 'code === "NOT_A_CASHIER"' in POS and "pp-signout" in POS and "اخرج وادخل بحساب الكاشير" in POS
    assert '"/api/method/logout"' in POS and 'location.href = "/login"' in POS


def test_dialog_with_a_way_home_keeps_the_bar():
    assert '(opts && opts.leave ? " pp-keepbar" : "")' in POS
    assert ".pp-modal.pp-keepbar { bottom: var(--pn-dock, 0px); }" in CSS


def test_one_bar_on_the_phone():
    assert 'document.body.classList.toggle("pn-bar-on", on && hasBar);' in NAV
    assert "body.pn-bar-on frappe-mobile-nav{display:none !important}" in NAV
    i = NAV.index("body.pn-bar-on.has-mobile-nav #paris-nav.pn-desk .pn-dock{bottom:0;padding-bottom:env(safe-area-inset-bottom)}")
    j = NAV.index("body.has-mobile-nav:not(.paris-simple) #paris-nav.pn-desk .pn-dock{padding-bottom:0}")
    k = NAV.index("body.has-mobile-nav:not(.paris-simple) #paris-nav.pn-desk .pn-dock{bottom:var(--desk-mobile-nav-height,57px)}")
    assert i > j and i > k                                    # same specificity: the override comes later


def test_owner_is_offered_his_own_drawer_only():
    assert '"paris_erp.owner_till.my_drawers"' in POS and '"paris_erp.owner_till.make_drawer"' in POS
    i = POS.index("async function chooseProfile()")
    assert "const own = await ownerDrawer();" in POS[i:i + 120]


def test_the_profile_stays_reachable_when_frappes_phone_bar_is_hidden():
    """owner-lab run 52535349440 (D-072 not needed: a new check): with one bar on the phone (Frappe's own tab bar hidden under ours, trial
    remark of 26 Dec), Frappe's Profile tab (/desk/profile, the desk's sign-out and the person's own page) went out of reach. Our dock
    carries it then, on the phone only."""
    nav = (APP / "public/js/paris_nav.js").read_text(encoding="utf-8")
    b = nav[nav.index("function build()"):nav.index("function active(")]
    assert 'profileLink("pn-tab pn-me")' in b
    # owner-lab 52546079142: a simple screen (branch manager, cashier, accountant) opens no /desk/profile («غير مسموح»), so the tab is
    # never offered there (the menu shows only what a person can already open); the owner and a full desk keep it
    assert "!simpleScreen()" in b[b.index("profileLink(\"pn-tab pn-me\")") - 60:b.index("profileLink(\"pn-tab pn-me\")")]
    sf = nav[nav.index("function simpleScreen("):nav.index("\n\t}", nav.index("function simpleScreen("))]
    assert "paris_workspace" in sf and ".simple" in sf
    f = nav[nav.index("function profileLink("):nav.index("function build()")]
    assert '"/desk/profile"' in f and 'data-pn", "me"' in f
    assert "#paris-nav .pn-tab.pn-me{display:none" in nav
    phone = nav[nav.index("body.pn-bar-on frappe-mobile-nav{display:none !important}") - 40:]
    assert "body.pn-bar-on #paris-nav .pn-tab.pn-me{display:flex" in phone[:600]
    assert "me:" in nav[nav.index("var ICONS"):nav.index("var ICONS") + 3000]


def test_the_owner_drawer_guard_runs_before_erpnexts_own_checks():
    """paris-features 52551692542: a non-owner disabling the owner's drawer while his shift is open met ERPNext's "ongoing POS sessions"
    check first; the owner's guard now runs in before_validate, so every change by anyone else is refused as OWNER_ONLY whatever ERPNext
    would say."""
    hooks = (APP / "hooks.py").read_text(encoding="utf-8")
    pp = hooks[hooks.index('"POS Profile": {'):hooks.index('"User": {', hooks.index('"POS Profile": {'))]
    assert '"before_validate": "paris_erp.owner_till.guard_drawer"' in pp
    ot = (APP / "owner_till.py").read_text(encoding="utf-8")
    g = ot[ot.index("def guard_drawer("):ot.index("def validate_profile(")]
    assert "OWNER_ONLY" in g and "owner_himself()" in g
