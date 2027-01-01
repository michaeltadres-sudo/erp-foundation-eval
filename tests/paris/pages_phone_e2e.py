"""TRIAL (24 Dec, the owner's trial on his iPhone): every screen a person reaches from his own home page, in a real browser (Chromium,
iPhone-size window 390x844, touch), in Arabic, as the owner and as each lab role. A screen FAILS when it shows a refusal or an error:
a call of the program answered with an error (HTTP 4xx/5xx), Frappe's message box, the page's own «تعذر» text, a PARIS refusal code
([NOT_YOUR_BRANCH] ...), or a page that did not load. The daily report bug of 24 Dec (the page sent an empty branch and was refused)
is caught here, where the server-only tests could not see it.
MENU (24 Dec, look 2 "شريط ثابت" + «رجوع»): on every screen, the fixed bar (when the person has one) and «رجوع» are present and visible in the
390x844 window, «رجوع» goes somewhere on the same site that opens clean, the doors of the menu page open clean too, and a door the person may
not open (USERS_JSON "not_shown") is not shown.
Review of 862faf9 (MENU_STAFF_24dec.md): «رجوع» must land on the screen opened before this one on the same site, or on the person's home when
there is none (L5); "profile": true asserts that Frappe's own Profile tab (/desk/profile, where the desk's sign-out is on a phone) is reachable
from a visible, uncovered element on the desk (M2); every person last presses «خروج», which must be visible and end the session (M3). "bar": true / false / absent (not asserted) per person. "deep": false skips the menu's doors and the «رجوع» presses (the presence of
the bar and «رجوع» is still checked on every screen): the lab runs the deep pass once per job, the scope runs after it repeat the short one.
Re-review of fb17d26 (N1): a «رجوع» covered by anything but a dialog of the screen is a FAIL (a dialog prints its own CHECK line), and
"pos_dock": true checks «رجوع» and «خروج» free on the cashier screen once his shift is open; "tz" runs the browser in the site's time zone.
Usage (Owner Lab): python3 tests/paris/pages_phone_e2e.py BASE_URL USERS_JSON   (USERS_JSON: {"key": {"user", "password", "pages"}} on stdin
instead when the path is "-"; passwords are never printed). Prints "CHECK paris_pages_phone <name>=PASS|FAIL ..." lines."""
import json
import re
import sys
import time

from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
PEOPLE = json.load(sys.stdin if sys.argv[2] == "-" else open(sys.argv[2]))
SYS = "paris_pages_phone"
BAD = []
CODE = re.compile(r"\[(NOT_YOUR_BRANCH|NOT_ALLOWED|BLIND_COUNT|COMPANY_FIGURES|ROLE_SCOPE|ACCESS_OWNER_ONLY|OWNER_ONLY|BAD_PAYLOAD|ASK_OWNER)\]")
ERROR_TEXTS = ("تعذر تحميل", "تعذّر تحميل", "Not Permitted", "غير مسموح", "Something went wrong", "حدث خطأ", "Page Missing", "Server Error")


def out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip()[:600], flush=True)
    if not ok:
        BAD.append(name)


def visit(page, path, errors, width=True):
    errors.clear()
    here = page.url if page.url.startswith(BASE) else None
    try:
        page.goto(BASE + path, wait_until="domcontentloaded", timeout=60000, **({"referer": here} if here else {}))
    except Exception as e:  # noqa: BLE001
        return f"did not load: {type(e).__name__}"
    return problems(page, errors, width)


def problems(page, errors, width=True, settle=12):
    t0 = time.time()
    while time.time() - t0 < settle:        # the screen's own calls (no networkidle: the desk keeps a live connection)
        page.wait_for_timeout(1000)
        try:
            if page.evaluate("() => !(window.frappe && frappe.request && frappe.request.ajax_count > 0)"):
                if time.time() - t0 > 3:
                    break
        except Exception:  # noqa: BLE001
            break
    try:
        body = page.inner_text("body", timeout=5000)
    except Exception:  # noqa: BLE001
        body = ""
    modal = ""
    try:
        m = page.locator(".modal.show .modal-body, .msgprint")
        if m.count() and m.first.is_visible():
            modal = m.first.inner_text()[:200]
    except Exception:  # noqa: BLE001
        pass
    why = []
    if errors:
        why.append("calls with an error: " + ", ".join(sorted(set(errors)))[:300])
    if modal:
        why.append("message box: " + modal.replace("\n", " "))
    c = CODE.search(body)
    if c:
        why.append("refusal on the screen: " + c.group(0))
    for t in ERROR_TEXTS:
        if t in body:
            why.append("error text on the screen: " + t)
    wide = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    if wide and wide > 8:
        if width:
            why.append(f"wider than the phone by {wide}px")
        else:
            print(f"INFO {SYS} {page.url.replace(BASE, '')[:80]} wider than the phone by {wide}px (an ERPNext screen)", flush=True)
    return "; ".join(why)


NAV = r"""(want) => {
  const n = document.getElementById('paris-nav');
  if (!n) return {nav: false};
  const vis = (el) => { if (!el) return null; const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return {x: r.x, y: r.y, w: r.width, h: r.height, shown: r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'
            && r.x >= -1 && r.y >= -1 && r.x + r.width <= innerWidth + 1 && r.y + r.height <= innerHeight + 1}; };
  const back = n.querySelector('[data-pn="back"]');
  const bar = n.querySelector('.pn-bar');
  const seen = (a) => a.getClientRects().length > 0 && getComputedStyle(a).visibility !== 'hidden';
  // the menu's own doors: the bar, and on the program's own phone pages (not the desk) the page itself (home buttons, the doors page)
  const ours = !/^\/(desk|app)(\/|$)/.test(location.pathname);
  const mine = (a) => !!a.closest('#paris-nav') || ours;
  const all = Array.from(document.querySelectorAll('a[href]')).filter(seen);
  const links = all.filter(mine).map(a => a.getAttribute('href'));
  const other = all.filter(a => !mine(a)).map(a => a.getAttribute('href'));
  // review M2: on the desk the dock sits just above Frappe's own phone tab bar when that bar is shown; its floor is that bar's top
  const fm = document.querySelector('frappe-mobile-nav.desk-mobile-nav');
  // (not on a simple screen: its tabs are switched off or swept and the dock covers that row, paris_nav.js)
  const fr = fm && !document.body.classList.contains('paris-simple') && getComputedStyle(fm).display !== 'none' ? fm.getBoundingClientRect() : null;
  const floor = fr && fr.height > 0 && fr.bottom >= innerHeight - 2 ? fr.top : innerHeight;
  return {nav: true, back: vis(back), back_text: back ? back.textContent.trim() : '', bar: vis(bar), bar_links: bar ? bar.querySelectorAll('a[href]').length : 0,
          shown: want.filter(h => links.includes(h)), elsewhere: want.filter(h => other.includes(h)), h: innerHeight, floor: floor};
}"""


def nav_problems(page, who):
    """The fixed bar and «رجوع» of this screen (paris_nav.js), in the 390x844 window."""
    t0 = time.time()
    while time.time() - t0 < 10:            # the bar is drawn once the person's menu has come back
        st = page.evaluate(NAV, list(who.get("not_shown") or []))
        if st.get("nav") and (who.get("bar") is not True or st.get("bar_links")):
            break
        page.wait_for_timeout(500)
    why = []
    if not st.get("nav"):
        return "no menu (#paris-nav) on the screen"
    b = st.get("back") or {}
    if not b.get("shown") or "رجوع" not in st.get("back_text", ""):
        why.append(f"«رجوع» not visible in the phone window: {b}")
    bar = st.get("bar")
    if who.get("bar") is True:
        if not bar or not bar.get("shown") or st.get("bar_links", 0) < 2:
            why.append(f"the fixed bar is not visible: {bar} links={st.get('bar_links')}")
        elif bar["y"] + bar["h"] < st.get("floor", st["h"]) - 2 or bar["y"] + bar["h"] > st.get("floor", st["h"]) + 2:
            why.append(f"the bar is not at the bottom of the screen (just above Frappe's own tab bar when shown): {bar} floor={st.get('floor')}")
    if who.get("bar") is False and bar and bar.get("shown"):
        why.append("a bar is shown to a person whose screen has none")
    if st.get("shown"):
        why.append("a door this person may not open is shown: " + " ".join(st["shown"]))
    if st.get("elsewhere"):                 # the desk's own links (its sidebar, not this menu): reported, not counted here
        print(f"INFO {SYS} {page.url.replace(BASE, '')[:60]}: the desk itself shows a link to " + " ".join(st["elsewhere"]), flush=True)
    return "; ".join(why)


# re-review N1 of fb17d26: what covers «رجوع» (the element at its centre), by kind: a dialog of the screen (Frappe's .modal and its backdrop, the
# cashier screen's .pp-modal) excuses the press; Frappe's own phone tab bar (frappe-mobile-nav) or anything else is a FAIL (it hid «رجوع» and
# «خروج» on the cashier screen while this check skipped the press silently)
COVERED = """() => { const b = document.querySelector('#paris-nav [data-pn="back"]'); if (!b) return {covered: false};
  const r = b.getBoundingClientRect(); const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
  if (e && e.closest('#paris-nav')) return {covered: false};
  const what = e ? (e.tagName + '.' + String(e.className || '')).slice(0, 80) : '';
  const by = !e ? 'nothing' : e.closest('frappe-mobile-nav') ? 'frappe-mobile-nav'
    : e.closest('.modal, .modal-backdrop, .pp-modal') ? 'dialog' : 'other';
  return {covered: true, by: by, what: what, y: r.y}; }"""


# review of ed29522 (F1): a dialog over «رجوع» excuses the press only when the person can still leave it: a close button, or the screen's
# own «الرئيسية» (.pp-leave) inside it, visible on the phone (the shift dialog had neither and kept him there)
WAY_OUT = """() => { const ms = Array.from(document.querySelectorAll('.pp-modal.open, .modal.show'));
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.y >= -1 && r.y + r.height <= innerHeight + 1; };
  return ms.every(m => Array.from(m.querySelectorAll('.pp-x, .pp-leave, .btn-modal-close, .modal-header .close')).some(vis)); }"""


def cover_verdict(c):
    """None (nothing covers «رجوع»), "dialog" (a dialog of the screen is open over it: noted, not pressed through) or "fail"."""
    if not isinstance(c, dict) or not c.get("covered"):
        return None
    return "dialog" if c.get("by") == "dialog" else "fail"


EARLIER = {"u": None}                 # the screen before a repeated one (back_problems; set before each press)
WHO = {"key": ""}                      # the person being checked (for the CHECK lines back_problems prints itself)


NO_BACK = re.compile(r"^/(login|api/|update-password|logout)")


def _path(u):
    return (u or "").replace(BASE, "").split("#")[0]


def back_expected(page, before, prev, earlier=None):
    """Where «رجوع» must land (paris_nav.js backTarget): the screen opened before this one on the same site, else the person's home.
    When the tab shows this same screen twice in a row (prev is this screen), «رجوع» steps over the repeat to the screen before it
    (earlier: the last screen of this tab that is not this one), else the person's home."""
    here = _path(before)
    p = _path(prev) if prev and prev.startswith(BASE + "/") else ""
    if p and same_screen(p, here):
        p = _path(earlier) if earlier and earlier.startswith(BASE + "/") else ""
    if p and not NO_BACK.match(p) and p != here and not same_screen(p, here):
        return p
    try:
        return page.evaluate("() => { const h = document.querySelector('#paris-nav [data-pn=\"home\"]'); return h ? h.getAttribute('href') : null; }")
    except Exception:  # noqa: BLE001
        return None


def same_screen(a, b):
    """The same screen: the same path (the query aside), or a desk path with and without its shell segment (Frappe 16 writes the shell into
    the address of a list or report and drops it for a page: /desk/paris-erp/paris-home and /desk/paris-home are one screen)."""
    a, b = (a or "").split("?")[0].rstrip("/"), (b or "").split("?")[0].rstrip("/")
    if a == b:
        return True
    if not (a.startswith("/desk/") and b.startswith("/desk/")):
        return False
    sa, sb = a[6:].split("/"), b[6:].split("/")
    return (len(sa) == len(sb) + 1 and sa[1:] == sb) or (len(sb) == len(sa) + 1 and sb[1:] == sa)


def back_problems(page, errors, failed=(), prev=None):
    """«رجوع»: goes back to the screen opened before this one on the same site (or to the person's home when there is no previous page), and
    that screen opens clean.
    A screen whose own dialog is open over the bar (the cashier screen's shift dialog) is noted, not pressed through; a screen «رجوع» lands
    on that already failed its own check above is not counted twice."""
    before = page.url
    earlier = EARLIER.get("u")              # the last screen of this tab that is not this one (set by the caller)
    expected = back_expected(page, before, prev, earlier)
    try:
        cov = page.evaluate(COVERED)
    except Exception as e:  # noqa: BLE001
        cov = {"covered": True, "by": "unknown", "what": f"the check could not run: {type(e).__name__}"}
    v = cover_verdict(cov)
    if v == "fail" and "es-toast" in str(cov.get("what")):
        # D-072 (1 Jan 2027, owner-lab 53151246760 and three more): Frappe's own passing alert (frappe.show_alert, the .es-toast box) sat over
        # «رجوع» on the stock ledger report from the new year on. Such an alert goes by itself in a few seconds and the person presses after it:
        # its words are printed, it is waited for (12 s at most), and «رجوع» still fails if the alert stays.
        try:
            words = page.evaluate("() => Array.from(document.querySelectorAll('.es-toast')).map(t => t.innerText).join(' | ')")
        except Exception:  # noqa: BLE001
            words = "?"
        nm = _path(before).strip("/").replace("/", "_").replace("?", "_").replace("=", "_")[:60]
        for _ in range(24):
            time.sleep(0.5)
            try:
                cov = page.evaluate(COVERED)
            except Exception:  # noqa: BLE001
                break
            if cover_verdict(cov) != "fail":
                break
        v = cover_verdict(cov)
        out(f"{WHO['key']}_back_waited_for_a_passing_alert_{nm}", v != "fail", f"alert: {' '.join(str(words).split())[:240]}")
    if v == "fail":
        return f"«رجوع» is covered by {cov.get('by')} ({cov.get('what')}) and cannot be pressed"
    if v == "dialog":
        nm = _path(before).strip("/").replace("/", "_").replace("?", "_").replace("=", "_")[:60]
        try:
            way = page.evaluate(WAY_OUT)
        except Exception:  # noqa: BLE001
            way = False
        if not way:
            return f"a dialog of the screen covers «رجوع» ({cov.get('what')}) and has no way out (no close button, no «الرئيسية»)"
        out(f"{WHO['key']}_back_covered_by_a_dialog_{nm}", True, f"a dialog of the screen is open over «رجوع» ({cov.get('what')}); not pressed")
        return ""
    try:
        page.evaluate("() => { window.__pn_mark = 1; }")
        errors.clear()
        page.locator('#paris-nav [data-pn="back"]').first.click(timeout=5000)
    except Exception as e:  # noqa: BLE001
        return f"«رجوع» could not be pressed: {type(e).__name__}"
    t0 = time.time()
    moved = False
    while time.time() - t0 < 10:
        page.wait_for_timeout(500)
        try:
            if page.url != before or not page.evaluate("() => window.__pn_mark === 1"):
                moved = True
                break
        except Exception:  # noqa: BLE001  (the page is being replaced)
            continue
    if not moved:
        return "«رجوع» did nothing"
    if not page.url.startswith(BASE + "/"):
        return f"«رجوع» left the site: {page.url[:80]}"
    try:
        page.wait_for_load_state("domcontentloaded", timeout=30000)
    except Exception:  # noqa: BLE001
        pass
    why = problems(page, errors, settle=6)
    dest = page.url.replace(BASE, "").split("#")[0]
    if expected:
        same = dest == expected or same_screen(dest, expected)
        home_too = expected.split("?")[0] in ("/desk", "/app") and same_screen(dest, back_expected(page, page.url, None) or "")
        # the tab showed this screen twice in a row (a simple screen's /desk re-routes to his home): «رجوع» steps over the repeat to the
        # screen before it, or to his home when the desk cannot prove that screen is one this tab showed (never another site, never nothing)
        if not home_too and prev and same_screen(_path(prev), _path(before)):
            home_too = same_screen(dest, back_expected(page, page.url, None) or "")
        if not (same or home_too):
            return f"«رجوع» from {_path(before)[:60]} landed on {dest[:60]}, expected {expected[:60]}"
    if why and (dest in failed or dest.split("?")[0] in failed):
        print(f"INFO {SYS} «رجوع» from {before.replace(BASE, '')[:60]} went to {dest[:60]}, which failed its own check above", flush=True)
        return ""
    return f"after «رجوع» to {dest[:60]}: {why}" if why else ""


REACHABLE = """(to) => {
  const els = Array.from(document.querySelectorAll('frappe-mobile-nav-item[to], a[href]')).filter(e => (e.getAttribute('to') || e.getAttribute('href')) === to
    || (e.getAttribute('href') || '').endsWith(to));
  for (const e of els) {
    const r = e.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0 && r.x >= -1 && r.y >= -1 && r.x + r.width <= innerWidth + 1 && r.y + r.height <= innerHeight + 1)) continue;
    const s = getComputedStyle(e); if (s.visibility === 'hidden' || s.display === 'none') continue;
    const x = r.x + r.width / 2, y = r.y + r.height / 2;
    const hit = document.elementFromPoint(x, y);
    const own = hit && (hit === e || e.contains(hit) || (hit.closest && (hit.closest('frappe-mobile-nav-item') === e
      || (!hit.closest('#paris-nav') && hit.closest('frappe-mobile-nav')))));
    if (own) return {ok: true, x: x, y: y};
    return {ok: false, covered_by: hit ? (hit.closest && hit.closest('#paris-nav') ? '#paris-nav' : hit.tagName + '.' + hit.className) : null, y: r.y};
  }
  return {ok: false, found: els.length};
}"""


def profile_problems(page):
    """M2: Frappe's own Profile tab is on the screen, not covered by the PARIS dock (the bar appears once the desk has loaded it), and a press
    on that very point opens /desk/profile (the desk's sign-out on a phone)."""
    st = {}
    t0 = time.time()
    while time.time() - t0 < 12:
        st = page.evaluate(REACHABLE, "/desk/profile")
        if st.get("ok"):
            break
        page.wait_for_timeout(500)
    if not st.get("ok"):
        return f"/desk/profile is not reachable from a visible element: {st}"
    try:
        page.mouse.click(st["x"], st["y"])
    except Exception as e:  # noqa: BLE001
        return f"the Profile tab could not be pressed: {type(e).__name__}"
    t0 = time.time()
    while time.time() - t0 < 15:
        page.wait_for_timeout(500)
        if _path(page.url).split("?")[0] == "/desk/profile":
            return ""
    return f"pressing the Profile tab did not open /desk/profile: {_path(page.url)[:80]}"


OUT = """() => { const b = document.querySelector('#paris-nav [data-pn="out"]'); if (!b) return {found: false};
  const r = b.getBoundingClientRect(); const s = getComputedStyle(b);
  const shown = r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && r.x >= -1 && r.y >= -1
    && r.x + r.width <= innerWidth + 1 && r.y + r.height <= innerHeight + 1;
  const hit = shown ? document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) : null;
  return {found: true, shown: shown, free: !!(hit && b.contains(hit)), text: b.textContent.trim()}; }"""


def signout_problems(page, ctx, home):
    """M3: «خروج» is visible on the person's home and ends his session (Frappe's own sign-out; the desk asks first, the phone pages too)."""
    if home:
        why = visit(page, home, [])
        if why:
            return f"his home did not open: {why}"
    st = {}
    t0 = time.time()
    while time.time() - t0 < 10:
        st = page.evaluate(OUT)
        if st.get("shown"):
            break
        page.wait_for_timeout(500)
    if not (st.get("shown") and st.get("free") and "خروج" in st.get("text", "")):
        return f"«خروج» not visible: {st}"
    page.once("dialog", lambda d: d.accept())
    try:
        page.locator('#paris-nav [data-pn="out"]').first.click(timeout=5000)
        yes = page.locator(".modal.show .btn-modal-primary, .modal.show .modal-footer .btn-primary")   # the desk's own "Are you sure?" (frappe.confirm)
        t0 = time.time()
        while time.time() - t0 < 8 and "/login" not in page.url:
            page.wait_for_timeout(500)
            if yes.count() and yes.first.is_visible():
                yes.first.click(timeout=5000)
                break
    except Exception as e:  # noqa: BLE001
        return f"«خروج» could not be pressed: {type(e).__name__}"
    t0 = time.time()
    who = None
    while time.time() - t0 < 15:
        page.wait_for_timeout(1000)
        r = ctx.request.get(BASE + "/api/method/frappe.auth.get_logged_user")
        who = (r.status, (r.json().get("message") if r.ok else None))
        if not r.ok or who[1] in (None, "Guest"):
            return ""
    return f"still signed in after «خروج»: {who}"


POS_DOCK = """() => { const r = {}; for (const k of ['back', 'out']) {
    const b = document.querySelector('#paris-nav [data-pn="' + k + '"]'); if (!b) { r[k] = {found: false}; continue; }
    const q = b.getBoundingClientRect(); const s = getComputedStyle(b);
    const shown = q.width > 0 && q.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && q.x >= -1 && q.y >= -1
      && q.x + q.width <= innerWidth + 1 && q.y + q.height <= innerHeight + 1;
    const hit = shown ? document.elementFromPoint(q.x + q.width / 2, q.y + q.height / 2) : null;
    r[k] = {found: true, shown: shown, free: !!(hit && b.contains(hit)), text: b.textContent.trim(),
            by: hit && !b.contains(hit) ? (hit.closest('frappe-mobile-nav') ? 'frappe-mobile-nav' : (hit.tagName + '.' + String(hit.className || '')).slice(0, 60)) : null}; }
  return r; }"""


def pos_dock_problems(page, errors):
    """Re-review N1: on the cashier screen (/desk/paris-pos), once the cashier's shift is open (opened from the screen itself when it asks, as
    a cashier does at the start of his day), «رجوع» and «خروج» of the PARIS dock are visible, the element at their centre is theirs (not
    Frappe's own phone tab bar) and Playwright's own actionability check of a press passes. Nothing is pressed for real here."""
    why = visit(page, "/desk/paris-pos", errors)
    if why:
        return f"the cashier screen did not open clean: {why}"
    t0 = time.time()
    while time.time() - t0 < 40 and not page.evaluate("() => !!document.querySelector('#pp-root[data-ready=\"1\"]')"):
        page.wait_for_timeout(500)
    if not page.evaluate("() => !!document.querySelector('#pp-root[data-ready=\"1\"]')"):
        return "the cashier screen did not get ready"
    dlg = page.locator("#pp-shift-open")
    if dlg.count() and dlg.first.is_visible():
        btn = page.locator("#pp-shift-open #pp-open-btn")
        if not btn.count() or btn.first.is_disabled():
            return "the shift dialog does not let him open a shift: " + dlg.first.inner_text()[:200].replace("\n", " ")
        page.fill("#pp-open-cash", "0")
        btn.first.click(timeout=10000)
        t0 = time.time()
        while time.time() - t0 < 30 and dlg.count() and dlg.first.is_visible():
            page.wait_for_timeout(500)
        if dlg.count() and dlg.first.is_visible():
            return "his shift did not open from the screen: " + dlg.first.inner_text()[:200].replace("\n", " ")
    shift = page.evaluate("() => { const e = document.getElementById('pp-shift-name'); return e ? (e.dataset.shift || '') : ''; }")
    if not shift:
        return "no open shift on the cashier screen"
    st = {}
    t0 = time.time()
    while time.time() - t0 < 10:
        st = page.evaluate(POS_DOCK)
        if all((st.get(k) or {}).get("free") for k in ("back", "out")):
            break
        page.wait_for_timeout(500)
    why = []
    for k, word in (("back", "رجوع"), ("out", "خروج")):
        x = st.get(k) or {}
        if not (x.get("shown") and x.get("free") and word in x.get("text", "")):
            why.append(f"«{word}» not free on the cashier screen: {x}")
            continue
        try:
            page.locator(f'#paris-nav [data-pn="{k}"]').first.click(trial=True, timeout=5000)
        except Exception as e:  # noqa: BLE001
            why.append(f"«{word}» cannot be pressed on the cashier screen: {type(e).__name__}")
    return "; ".join(why)


def has_menu(path):
    """The screens that carry the bar: the desk and the program's own phone pages (not another app's website page)."""
    p = path.split("?")[0]
    return p == "/desk" or p.startswith(("/desk/", "/app/", "/paris-")) or p in ("/ask", "/ask-ai", "/stocktake")


def links_of(page):
    """Same-site links of the screen (the screens this person reaches from here)."""
    hrefs = page.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href'))")
    keep = []
    for h in hrefs or []:
        if not h or h.startswith(("#", "javascript:", "mailto:", "tel:")) or "logout" in h:
            continue
        if h.startswith(BASE):
            h = h[len(BASE):]
        if not h.startswith("/") or h.startswith("//"):
            continue
        if re.search(r"\.(png|webmanifest|js|css|ico)$", h) or h.startswith(("/files", "/private", "/assets", "/api")):
            continue
        keep.append(h.split("#")[0])
    return list(dict.fromkeys(keep))


def main():
    with sync_playwright() as p:
        br = p.chromium.launch()
        for key, who in PEOPLE.items():
            WHO["key"] = key
            # the site's own time zone (lab_check passes it): the cashier screen's "today" is then the shift's day, as on a phone in the shop
            ctx = br.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="ar-EG",
                                 **({"timezone_id": who["tz"]} if who.get("tz") else {}))
            r = ctx.request.post(BASE + "/api/method/login", form={"usr": who["user"], "pwd": who["password"]})
            out(f"{key}_signs_in", r.ok, str(r.status))
            if not r.ok:
                ctx.close()
                continue
            page = ctx.new_page()
            errors = []
            page.on("response", lambda resp, e=errors: e.append(f"{resp.status} {resp.url.split('?')[0].replace(BASE, '')}")
                    if resp.status >= 400 and "/api/" in resp.url and "socket.io" not in resp.url else None)
            seen = set()
            todo = list(who.get("pages") or [])
            home = who.get("home")
            limit = int(who.get("limit") or 40)
            failed = set()                  # screens that failed their own check (a «رجوع» landing there is not counted twice)
            first_desk = None              # the first desk screen that opened clean: the Profile check (M2) is made there, at the end
            trail = []                      # the screens this tab showed, in order (for a «رجوع» that steps over a repeated screen)

            def earlier_than(u):
                for t in reversed(trail):
                    if not same_screen(_path(t), _path(u)):
                        return t
                return None
            if home:
                prev = page.url
                why = visit(page, home, errors)
                trail.append(page.url)
                out(f"{key}_home_{home.strip('/').replace('/', '_')}", not why, why or "opens clean")
                if why:
                    failed.update({home, page.url.replace(BASE, "").split("#")[0], page.url.replace(BASE, "").split("#")[0].split("?")[0]})
                nw = nav_problems(page, who) if not why else "skipped"
                if not why:
                    out(f"{key}_home_bar_and_back", not nw, nw or "bar and «رجوع» shown")
                rtl = page.evaluate("() => (document.documentElement.getAttribute('dir') || getComputedStyle(document.body).direction)")
                out(f"{key}_home_right_to_left", rtl == "rtl", str(rtl))
                seen.add(home)
                todo = links_of(page) + todo
                if not why and home.startswith("/desk"):
                    first_desk = home
                if not nw and who.get("deep", True):
                    EARLIER["u"] = earlier_than(page.url)
                    bw = back_problems(page, errors, failed, prev)
                    trail.append(page.url)
                    out(f"{key}_home_back", not bw, bw or f"«رجوع» to {page.url.replace(BASE, '')[:60]}")
            menu_links = set()
            for path in todo:
                if path in seen or len(seen) > (limit if path in menu_links else 40):
                    continue
                seen.add(path)
                ours = not path.startswith("/desk/") or path.startswith("/desk/paris-")
                prev = page.url
                why = visit(page, path, errors, width=ours or path not in menu_links)
                trail.append(page.url)
                name = path.strip('/').replace('/', '_').replace('?', '_').replace('=', '_').replace('%20', '_')[:60]
                out(f"{key}_screen_{name}", not why, why or "opens clean")
                if why:                       # a screen that failed its own check: the bar is not checked on it (reported once, above)
                    failed.update({path, page.url.replace(BASE, "").split("#")[0], page.url.replace(BASE, "").split("#")[0].split("?")[0]})
                    continue
                if not has_menu(path):
                    continue
                nw = nav_problems(page, who)
                out(f"{key}_bar_and_back_{name}", not nw, nw or "bar and «رجوع» shown")
                if first_desk is None and path.startswith("/desk/") and not path.startswith("/desk/paris-pos"):
                    first_desk = path       # not the cashier screen: its own shift dialog and backdrop sit over the whole window
                if path.startswith("/paris-menu") and who.get("deep", True):       # the doors: every entry the menu shows opens clean
                    new = [h for h in links_of(page) if h not in seen and h not in todo]
                    menu_links.update(new)
                    todo.extend(new)
                if not nw and who.get("deep", True):
                    EARLIER["u"] = earlier_than(page.url)
                    bw = back_problems(page, errors, failed, prev)
                    trail.append(page.url)
                    out(f"{key}_back_{name}", not bw, bw or f"«رجوع» to {page.url.replace(BASE, '')[:60]}")
            out(f"{key}_screens_checked", len(seen) >= 1, f"{len(seen)} screens: {' '.join(sorted(seen))[:400]}")
            if who.get("pos_dock"):         # re-review N1: «رجوع» and «خروج» free on the cashier screen with his shift open
                pd = pos_dock_problems(page, errors)
                out(f"{key}_pos_dock_back_and_out_free", not pd, pd or "«رجوع» and «خروج» visible, uncovered and pressable on /desk/paris-pos, shift open")
            if who.get("profile"):
                if not first_desk:
                    out(f"{key}_desk_profile_reachable", False, "no desk screen was opened to check it")
                else:
                    pw = visit(page, first_desk, errors) or profile_problems(page)
                    out(f"{key}_desk_profile_reachable", not pw, pw or f"Profile reachable and opened from {first_desk}")
            sw = signout_problems(page, ctx, home)                 # last: it ends this person's session
            out(f"{key}_signs_out", not sw, sw or "«خروج» visible, the session ended")
            ctx.close()
        br.close()
    print(f"RESULT {SYS}: {'PASS' if not BAD else 'FAILED ' + ', '.join(BAD)}", flush=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
