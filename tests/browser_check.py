"""Open the trial system in a real headless browser as the cashier and record what the browser sees:
failed requests (with the server's message), console errors, error dialogs, and a screenshot.
Usage: browser_check.py BASE_URL PAGE_PATH USER PASSWORD OUT_PREFIX"""
import json
import sys

from playwright.sync_api import sync_playwright

base, path, user, pw, out = sys.argv[1:6]
failures, console = [], []

with sync_playwright() as p:
    b = p.chromium.launch()
    for label, ctx_args in (("desktop", {"viewport": {"width": 1366, "height": 768}}),
                            ("iphone", dict(p.devices["iPhone 13"]))):
        ctx = b.new_context(**ctx_args)
        pg = ctx.new_page()
        pg.on("console", lambda m, l=label: console.append(f"{l} {m.type}: {m.text[:300]}") if m.type in ("error", "warning") else None)

        def on_resp(r, l=label):
            if r.status >= 400 and "/api/" in r.url:
                try:
                    body = r.text()
                except Exception:  # noqa: BLE001
                    body = ""
                msg = ""
                try:
                    j = json.loads(body)
                    msg = (j.get("exc_type") or "") + " " + str(j.get("_server_messages") or j.get("message") or "")[:400]
                except Exception:  # noqa: BLE001
                    msg = body[:200]
                failures.append(f"{l} {r.status} {r.request.method} {r.url.replace(base, '')[:160]} -> {msg}")

        pg.on("response", on_resp)
        pg.goto(base + "/login", wait_until="networkidle")
        pg.fill("#login_email", user)
        pg.fill("#login_password", pw)
        pg.click(".btn-login")
        pg.wait_for_load_state("networkidle")
        pg.goto(base + path, wait_until="networkidle")
        pg.wait_for_timeout(8000)
        dialogs = pg.locator(".modal.show .modal-title, .modal.show .msgprint").all_inner_texts()
        print(f"INFO browser {label} url={pg.url.replace(base, '')} dialogs={[d.strip()[:200] for d in dialogs]}")
        pg.screenshot(path=f"{out}_{label}.png", full_page=False)
        ctx.close()
    b.close()

for f in failures:
    print("INFO browser failed request:", f)
for c in console[:25]:
    print("INFO browser console:", c)
print(f"CHECK browser no_failed_requests={'PASS' if not failures else 'FAIL'} count={len(failures)}")
