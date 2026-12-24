"""TRIAL (24 Dec, the owner's trial on his iPhone): every screen a person reaches from his own home page, in a real browser (Chromium,
iPhone-size window 390x844, touch), in Arabic, as the owner and as each lab role. A screen FAILS when it shows a refusal or an error:
a call of the program answered with an error (HTTP 4xx/5xx), Frappe's message box, the page's own «تعذر» text, a PARIS refusal code
([NOT_YOUR_BRANCH] ...), or a page that did not load. The daily report bug of 24 Dec (the page sent an empty branch and was refused)
is caught here, where the server-only tests could not see it.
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


def visit(page, path, errors):
    errors.clear()
    try:
        page.goto(BASE + path, wait_until="domcontentloaded", timeout=60000)
    except Exception as e:  # noqa: BLE001
        return f"did not load: {type(e).__name__}"
    t0 = time.time()
    while time.time() - t0 < 12:            # the screen's own calls (no networkidle: the desk keeps a live connection)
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
        why.append(f"wider than the phone by {wide}px")
    return "; ".join(why)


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
            if home:
                why = visit(page, home, errors)
                out(f"{key}_home_{home.strip('/').replace('/', '_')}", not why, why or "opens clean")
                rtl = page.evaluate("() => (document.documentElement.getAttribute('dir') || getComputedStyle(document.body).direction)")
                out(f"{key}_home_right_to_left", rtl == "rtl", str(rtl))
                seen.add(home)
                todo = links_of(page) + todo
            for path in todo:
                if path in seen or len(seen) > 40:
                    continue
                seen.add(path)
                why = visit(page, path, errors)
                out(f"{key}_screen_{path.strip('/').replace('/', '_').replace('?', '_')[:60]}", not why, why or "opens clean")
            out(f"{key}_screens_checked", len(seen) >= 1, f"{len(seen)} screens: {' '.join(sorted(seen))[:400]}")
            ctx.close()
        br.close()
    print(f"RESULT {SYS}: {'PASS' if not BAD else 'FAILED ' + ', '.join(BAD)}", flush=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
