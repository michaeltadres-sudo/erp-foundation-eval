"""Interactive browser check of POS Awesome as the cashier, done the way the person testing does it on an iPhone:
log in through the login page, open /app/posapp, open the shift through the opening dialog (API only as a fallback),
unlock the terminal with the cashier PIN if asked, tap items, open the cart and press PAY.
Every request the page makes is printed with its HTTP status (all URLs, not only /api), together with what the
"Not found" style dialogs say after each step. A second round reloads the page with the same browser storage
(as a phone does when the tab is reopened) and repeats the taps.
Usage: browser_interact.py BASE_URL USER PASSWORD OUT_PREFIX COMPANY PROFILE [PIN]"""
import json
import re
import sys
import time
from collections import Counter

from playwright.sync_api import sync_playwright

base, user, pw, out, company, profile = sys.argv[1:7]
pin = sys.argv[7] if len(sys.argv) > 7 else "4826"
A = "/api/method/posawesome.posawesome.api."
stage = ["start"]
bad, api_calls, console_seen, asset_ok = [], [], set(), Counter()
t0 = time.time()


def short(url):
    u = url.replace(base, "")
    return u if len(u) <= 180 else u[:180] + "..."


def say(*a):
    print(f"INFO [{time.time() - t0:6.1f}s] [{stage[0]}]", *a, flush=True)


def on_resp(r):
    url, st, meth = r.url, r.status, r.request.method
    if not url.startswith(base):
        say(f"NET external {st} {meth} {url[:120]}")
        return
    path = url.replace(base, "")
    if path.startswith("/api/"):
        api_calls.append((stage[0], st, meth, path.split("?")[0]))
        say(f"NET {st} {meth} {short(url)}")
    elif st < 400:
        asset_ok[path.split("?")[0].rsplit(".", 1)[-1][:6]] += 1
    if st >= 400:
        body = ""
        try:
            body = r.text()
        except Exception:  # noqa: BLE001
            pass
        msg = body[:300].replace("\n", " ")
        try:
            j = json.loads(body)
            msg = f"exc_type={j.get('exc_type')} msg={str(j.get('_server_messages') or j.get('message') or j.get('exception') or '')[:400]}"
        except Exception:  # noqa: BLE001
            pass
        post = (r.request.post_data or "")[:300].replace("\n", " ")
        line = f"[{stage[0]}] {st} {meth} {short(url)} type={r.request.resource_type} post={post!r} -> {msg}"
        bad.append(line)
        say("HTTP>=400", line)


def on_failed(req):
    say(f"NET failed {req.method} {short(req.url)} {req.failure}")


def on_console(m):
    if m.type in ("error", "warning"):
        key = m.text[:160]
        if key not in console_seen:
            console_seen.add(key)
            say(f"console {m.type}: {m.text[:300]}")


def dialogs(pg):
    """Frappe msgprint dialogs (the 'Not found' popup) and Vuetify dialogs that are open now."""
    res = pg.evaluate("""() => {
      const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
      const out = [];
      document.querySelectorAll('.modal.show, .modal.in').forEach(m => {
        const t = (m.querySelector('.modal-title') || {}).innerText || '';
        const body = (m.querySelector('.msgprint') || m.querySelector('.modal-body') || {}).innerText || '';
        out.push({kind: 'frappe', title: t.trim(), lines: body.split('\\n').filter(x => x.trim()).length, text: body.trim().slice(0, 300)});
      });
      document.querySelectorAll('.v-overlay--active .v-card').forEach(c => { if (vis(c)) out.push({kind: 'vuetify', text: c.innerText.trim().slice(0, 200)}); });
      return out;
    }""")
    return res


def report_dialogs(pg, label):
    d = dialogs(pg)
    say(f"DIALOGS after {label}: {json.dumps(d)[:900]}")
    return d


def body_text(pg, n=600):
    try:
        return pg.inner_text("body")[:n].replace("\n", " | ")
    except Exception as e:  # noqa: BLE001
        return f"(no text: {e})"


def visible(pg, text, timeout=1500):
    try:
        pg.get_by_text(text, exact=False).first.wait_for(state="visible", timeout=timeout)
        return True
    except Exception:  # noqa: BLE001
        return False


def tap(pg, loc, label):
    try:
        loc.scroll_into_view_if_needed(timeout=4000)
    except Exception:  # noqa: BLE001
        pass
    for how in ("tap", "click", "force", "js"):
        try:
            if how == "tap":
                loc.tap(timeout=5000)
            elif how == "click":
                loc.click(timeout=4000)
            elif how == "force":
                loc.click(force=True, timeout=4000)
            else:
                loc.evaluate("e => e.click()")
            say(f"tapped {label} ({how})")
            return True
        except Exception as e:  # noqa: BLE001
            say(f"cannot {how} {label}: {str(e).splitlines()[0][:140]}")
    return False


def open_shift(pg, ctx):
    stage[0] = "opening dialog"
    if not visible(pg, "Create POS Opening Shift", 20000):
        say("no opening dialog shown; page:", body_text(pg, 400))
        return "none"
    pg.screenshot(path=f"{out}_0_opening.png")
    say("opening dialog text:", body_text(pg, 500))
    try:  # first amount field of the payment methods table
        f = pg.locator(".v-dialog input[type=number], .v-dialog .v-data-table input").first
        f.fill("500", timeout=5000)
    except Exception as e:  # noqa: BLE001
        say("cannot fill opening amount", str(e)[:120])
    tap(pg, pg.get_by_role("button", name=re.compile(r"^\s*Submit\s*$", re.I)).first, "opening Submit")
    pg.wait_for_timeout(8000)
    if visible(pg, "Create POS Opening Shift", 1000):
        report_dialogs(pg, "opening submit")
        say("opening dialog still open; using the API fallback")
        r = ctx.request.post(base + A + "shifts.create_opening_voucher", form={
            "pos_profile": profile, "company": company,
            "balance_details": json.dumps([{"mode_of_payment": "Cash", "amount": 500}, {"mode_of_payment": "TEST Card", "amount": 0}])})
        say("open shift by API http", r.status, r.text()[:200].replace("\n", " "))
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_timeout(10000)
        return "api"
    return "ui"


def unlock(pg):
    stage[0] = "unlock"
    if not visible(pg, "Unlock POS", 8000):
        say("no terminal lock dialog")
        return False
    say("lock dialog:", body_text(pg, 400))
    try:
        pg.get_by_text("TEST Cashier", exact=False).first.click(timeout=4000)
    except Exception as e:  # noqa: BLE001
        say("cannot pick cashier", str(e)[:100])
    try:
        pg.get_by_label("Cashier PIN").last.fill(pin, timeout=5000)
    except Exception:  # noqa: BLE001
        try:
            pg.locator(".v-overlay--active input[type=password]").last.fill(pin, timeout=5000)
        except Exception as e:  # noqa: BLE001
            say("cannot type PIN", str(e)[:100])
    tap(pg, pg.get_by_role("button", name=re.compile("Unlock POS", re.I)).last, "Unlock POS")
    pg.wait_for_timeout(5000)
    report_dialogs(pg, "unlock")
    return True


def cart_state(pg):
    return pg.evaluate("""() => {
      const pill = document.querySelector('.mobile-pos-dock__pill');
      const t = document.body.innerText;
      const totals = (t.match(/(Grand Total|Total|Net Total)[^\\n]{0,40}\\n?[^\\n]{0,30}/g) || []).slice(0, 4);
      return {pill: pill ? pill.innerText : null, totals};
    }""")


def tap_items(pg, round_name, codes):
    for n, code in enumerate(codes):
        stage[0] = f"{round_name} tap item {n + 1} {code}"
        if visible(pg, "Browse", 500):
            try:
                pg.locator(".mobile-pos-dock__item", has_text="Browse").first.click(timeout=3000)
            except Exception:  # noqa: BLE001
                pass
        card = pg.locator(f'[data-testid="pos-item-card-{code}"]')
        loc = card.first if card.count() else pg.locator("tr", has_text=code).first
        say("item element: card" if card.count() else "item element: table row")
        tap(pg, loc, code)
        pg.wait_for_timeout(6000)
        say("cart:", cart_state(pg))
        report_dialogs(pg, f"tap {n + 1}")
        pg.screenshot(path=f"{out}_{round_name}_tap{n + 1}.png")


def press_pay(pg, round_name):
    stage[0] = f"{round_name} PAY"
    dock_pay = pg.locator(".mobile-pos-dock__item--pay")
    if dock_pay.count() and dock_pay.first.is_visible():
        say("PAY via the mobile dock button")
        tap(pg, dock_pay.first, "dock Pay")
    else:
        try:
            pg.locator(".mobile-pos-dock__item--cart").first.click(timeout=3000)
            pg.wait_for_timeout(2000)
        except Exception:  # noqa: BLE001
            pass
        tap(pg, pg.get_by_role("button", name=re.compile(r"^\s*PAY\s*$", re.I)).first, "PAY")
    pg.wait_for_timeout(9000)
    say("after PAY page:", body_text(pg, 500))
    d = report_dialogs(pg, "PAY")
    pg.screenshot(path=f"{out}_{round_name}_pay.png")
    return d


def close_frappe_dialogs(pg):
    pg.evaluate("() => { try { if (window.cur_dialog) cur_dialog.hide(); document.querySelectorAll('.modal.show .btn-modal-close').forEach(b => b.click()); } catch (e) {} }")


with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(**p.devices["iPhone 13"])
    pg = ctx.new_page()
    pg.on("response", on_resp)
    pg.on("requestfailed", on_failed)
    pg.on("console", on_console)

    stage[0] = "login page"
    pg.goto(base + "/login", wait_until="domcontentloaded")
    try:
        pg.fill("#login_email", user, timeout=15000)
        pg.fill("#login_password", pw)
        pg.click(".btn-login", timeout=5000)
        pg.wait_for_timeout(5000)
        say("logged in through the login page; url", short(pg.url))
    except Exception as e:  # noqa: BLE001
        say("login page failed, API login:", str(e)[:120],
            ctx.request.post(base + "/api/method/login", form={"usr": user, "pwd": pw}).status)

    stage[0] = "load posapp"
    pg.goto(base + "/app/posapp", wait_until="domcontentloaded")
    pg.wait_for_timeout(12000)
    shift = open_shift(pg, ctx)
    say("shift opened via", shift)
    unlock(pg)
    stage[0] = "wait items"
    try:
        pg.locator('[data-testid^="pos-item-card-TEST-M01"], tr:has-text("TEST-M01")').first.wait_for(timeout=45000)
    except Exception:  # noqa: BLE001
        say("items did not appear; page:", body_text(pg, 700))
    report_dialogs(pg, "page ready")
    pg.screenshot(path=f"{out}_1_loaded.png")
    codes = pg.evaluate("""() => Array.from(document.querySelectorAll('[data-testid^="pos-item-card-"]'))
        .map(e => e.getAttribute('data-testid').replace('pos-item-card-', '')).filter(c => c.startsWith('TEST-')).slice(0, 3)""")
    if not codes:
        codes = ["TEST-M01-BLK-M", "TEST-M01-BLK-L", "TEST-M01-BLK-M"]
    say("items to tap:", codes)

    tap_items(pg, "round1", codes)
    press_pay(pg, "round1")

    stage[0] = "round2 reload"
    close_frappe_dialogs(pg)
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_timeout(12000)
    unlock(pg)
    report_dialogs(pg, "reload")
    tap_items(pg, "round2", codes[:2])
    press_pay(pg, "round2")
    b.close()

print("INFO summary assets served OK by type:", dict(asset_ok))
print("INFO summary api calls by status:", dict(Counter(s for _, s, _, _ in api_calls)))
for k, v in Counter((s, pth) for _, s, _, pth in api_calls if s >= 400).items():
    print(f"INFO summary failing api {k[0]} x{v} {k[1]}")
for x in bad:
    print("INFO http>=400:", x)
n404 = sum(1 for x in bad if " 404 " in x)
print(f"CHECK interact_no_http_404={'PASS' if n404 == 0 else 'FAIL'} count={n404}")
print(f"CHECK interact_no_http_errors={'PASS' if not bad else 'FAIL'} count={len(bad)}")
