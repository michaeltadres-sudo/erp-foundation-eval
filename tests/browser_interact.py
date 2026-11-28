"""Interactive browser check of POS Awesome as the cashier: open a shift through the API, load the cashier page, tap items and
press PAY, and record every HTTP response with status >= 400 (these are what the cashier sees as 'Not found').
Usage: browser_interact.py BASE_URL USER PASSWORD OUT_PREFIX COMPANY PROFILE"""
import json
import sys

from playwright.sync_api import sync_playwright

base, user, pw, out, company, profile = sys.argv[1:7]
bad = []
A = "/api/method/posawesome.posawesome.api."

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(**p.devices["iPhone 13"])
    pg = ctx.new_page()
    stage = ["load"]

    def on_resp(r):
        if r.status >= 400:
            try:
                body = r.text()[:300].replace("\n", " ")
            except Exception:  # noqa: BLE001
                body = ""
            bad.append(f"[{stage[0]}] {r.status} {r.request.method} {r.url.replace(base, '')[:200]} -> {body}")
    pg.on("response", on_resp)
    print("INFO login", ctx.request.post(base + "/api/method/login", form={"usr": user, "pwd": pw}).status)
    r = ctx.request.post(base + A + "shifts.create_opening_voucher", form={
        "pos_profile": profile, "company": company,
        "balance_details": json.dumps([{"mode_of_payment": "Cash", "amount": 500}, {"mode_of_payment": "TEST Card", "amount": 0}])})
    print("INFO open shift http", r.status, r.text()[:200].replace("\n", " "))
    pg.goto(base + "/app/posapp", wait_until="networkidle")
    pg.wait_for_timeout(8000)
    pg.screenshot(path=f"{out}_1_loaded.png")
    try:
        pg.get_by_text("TEST-M01", exact=False).first.wait_for(timeout=45000)
    except Exception:  # noqa: BLE001
        print("INFO items did not appear; page text:", pg.inner_text("body")[:700].replace("\n", " | "))
        for t in ("Search", "Home"):
            try:
                pg.get_by_text(t, exact=True).first.click(timeout=3000)
                pg.wait_for_timeout(4000)
                print("INFO after tapping", t, ":", pg.inner_text("body")[:500].replace("\n", " | "))
            except Exception as e:  # noqa: BLE001
                print("INFO cannot tap", t, str(e)[:80])
    for n in range(3):
        stage[0] = f"tap item {n+1}"
        try:
            pg.get_by_text("TEST-M01-BLK-M", exact=False).first.click(timeout=8000) if n == 0 else \
                pg.get_by_text("TEST-M01-WHT-L", exact=False).first.click(timeout=8000)
        except Exception as e:  # noqa: BLE001
            print("INFO tap failed", n + 1, str(e)[:150])
        pg.wait_for_timeout(3500)
        pg.screenshot(path=f"{out}_2_tap{n+1}.png")
    stage[0] = "press PAY"
    try:
        pg.get_by_text("PAY", exact=True).first.click(timeout=8000)
    except Exception as e:  # noqa: BLE001
        print("INFO PAY click failed", str(e)[:150])
    pg.wait_for_timeout(5000)
    pg.screenshot(path=f"{out}_3_pay.png")
    dialogs = pg.locator(".modal.show .modal-title, .modal.show .msgprint").all_inner_texts()
    print("INFO final page text:", pg.inner_text("body")[:500].replace("\n", " | "))
    print("INFO dialogs", [d.strip()[:120] for d in dialogs])
    b.close()
for x in bad:
    print("INFO http>=400:", x)
print(f"CHECK interact_no_http_errors={'PASS' if not bad else 'FAIL'} count={len(bad)}")
