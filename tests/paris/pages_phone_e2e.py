"""TRIAL (24 Dec, the owner's trial on his iPhone): every screen a person reaches from his own home page, in a real browser (Chromium,
iPhone-size window 390x844, touch), in Arabic, as the owner and as each lab role. A screen FAILS when it shows a refusal or an error:
a call of the program answered with an error (HTTP 4xx/5xx), Frappe's message box, the page's own «تعذر» text, a PARIS refusal code
([NOT_YOUR_BRANCH] ...), or a page that did not load. The daily report bug of 24 Dec (the page sent an empty branch and was refused)
is caught here, where the server-only tests could not see it.
MENU (24 Dec, look 2 "شريط ثابت" + «رجوع»): on every screen, the fixed bar (when the person has one) and «رجوع» are present and visible in the
390x844 window, «رجوع» goes somewhere on the same site that opens clean, the doors of the menu page open clean too, and a door the person may
not open (USERS_JSON "not_shown") is not shown. "bar": true / false / absent (not asserted) per person. "deep": false skips the menu's doors and the «رجوع» presses (the presence of
the bar and «رجوع» is still checked on every screen): the lab runs the deep pass once per job, the scope runs after it repeat the short one.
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
  return {nav: true, back: vis(back), back_text: back ? back.textContent.trim() : '', bar: vis(bar), bar_links: bar ? bar.querySelectorAll('a[href]').length : 0,
          shown: want.filter(h => links.includes(h)), elsewhere: want.filter(h => other.includes(h)), h: innerHeight};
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
        elif bar["y"] + bar["h"] < st["h"] - 2:
            why.append(f"the bar is not at the bottom of the screen: {bar}")
    if who.get("bar") is False and bar and bar.get("shown"):
        why.append("a bar is shown to a person whose screen has none")
    if st.get("shown"):
        why.append("a door this person may not open is shown: " + " ".join(st["shown"]))
    if st.get("elsewhere"):                 # the desk's own links (its sidebar, not this menu): reported, not counted here
        print(f"INFO {SYS} {page.url.replace(BASE, '')[:60]}: the desk itself shows a link to " + " ".join(st["elsewhere"]), flush=True)
    return "; ".join(why)


COVERED = """() => { const b = document.querySelector('#paris-nav [data-pn="back"]'); if (!b) return false;
  const r = b.getBoundingClientRect(); const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
  return !!(e && !e.closest('#paris-nav')); }"""


def back_problems(page, errors, failed=()):
    """«رجوع»: goes back on the same site (or to the person's home when there is no previous page), and that screen opens clean.
    A screen whose own dialog is open over the bar (the cashier screen's shift dialog) is noted, not pressed through; a screen «رجوع» lands
    on that already failed its own check above is not counted twice."""
    before = page.url
    try:
        if page.evaluate(COVERED):
            print(f"INFO {SYS} {before.replace(BASE, '')[:80]}: a dialog of the screen is open over the bar; «رجوع» not pressed", flush=True)
            return ""
    except Exception:  # noqa: BLE001
        pass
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
    if why and (dest in failed or dest.split("?")[0] in failed):
        print(f"INFO {SYS} «رجوع» from {before.replace(BASE, '')[:60]} went to {dest[:60]}, which failed its own check above", flush=True)
        return ""
    return f"after «رجوع» to {dest[:60]}: {why}" if why else ""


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
            ctx = br.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="ar-EG")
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
            if home:
                why = visit(page, home, errors)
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
                if not nw and who.get("deep", True):
                    bw = back_problems(page, errors, failed)
                    out(f"{key}_home_back", not bw, bw or f"«رجوع» to {page.url.replace(BASE, '')[:60]}")
            menu_links = set()
            for path in todo:
                if path in seen or len(seen) > (limit if path in menu_links else 40):
                    continue
                seen.add(path)
                ours = not path.startswith("/desk/") or path.startswith("/desk/paris-")
                why = visit(page, path, errors, width=ours or path not in menu_links)
                name = path.strip('/').replace('/', '_').replace('?', '_').replace('=', '_').replace('%20', '_')[:60]
                out(f"{key}_screen_{name}", not why, why or "opens clean")
                if why:                       # a screen that failed its own check: the bar is not checked on it (reported once, above)
                    failed.update({path, page.url.replace(BASE, "").split("#")[0], page.url.replace(BASE, "").split("#")[0].split("?")[0]})
                    continue
                if not has_menu(path):
                    continue
                nw = nav_problems(page, who)
                out(f"{key}_bar_and_back_{name}", not nw, nw or "bar and «رجوع» shown")
                if path.startswith("/paris-menu") and who.get("deep", True):       # the doors: every entry the menu shows opens clean
                    new = [h for h in links_of(page) if h not in seen and h not in todo]
                    menu_links.update(new)
                    todo.extend(new)
                if not nw and who.get("deep", True):
                    bw = back_problems(page, errors, failed)
                    out(f"{key}_back_{name}", not bw, bw or f"«رجوع» to {page.url.replace(BASE, '')[:60]}")
            out(f"{key}_screens_checked", len(seen) >= 1, f"{len(seen)} screens: {' '.join(sorted(seen))[:400]}")
            ctx.close()
        br.close()
    print(f"RESULT {SYS}: {'PASS' if not BAD else 'FAILED ' + ', '.join(BAD)}", flush=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
