"""STK-PHONE: the phone counting screen /stocktake in a real browser (Chromium, 390x844 touch, Arabic), as a named counter.
Checks read the SERVER through bench console (PARIS Stocktake Count rows), not only the screen. TEST data only.
Steps: setup in bench console (a TEST branch, a branch manager with a random password, an item with a barcode, an open count naming him);
then the browser: the page fits the phone (no sideways scroll, controls inside the width), the decoder is served under the CSP (window.ZXing),
the camera (a fake device playing a video of the barcode) reads the label and counts it, a typed scan is counted, two scans made with the internet off wait on the phone and are counted once each
when it is back, the same scan sent again is not counted again, the last entry can be taken back.
Usage (the lab or CI): python3 tests/paris/stocktake_phone_e2e.py [BASE_URL] [COMPOSE_FILE]
Evidence: "CHECK paris_stk_phone_ui <name>=PASS|FAIL ..." lines and screenshots evidence/stk_phone_*.png."""
import json
import pathlib
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"
COMPOSE = sys.argv[2] if len(sys.argv) > 2 else "frappe_docker/pwd.yml"
EVID = pathlib.Path("evidence")
EVID.mkdir(exist_ok=True)
SYS = "paris_stk_phone_ui"
T = 20000
RES = {"pass": 0, "fail": 0}

SETUP = r'''
import json, secrets
import frappe
TAG = secrets.token_hex(3)
COMPANY = "TEST PARIS GROUP"
from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
from paris_erp import stocktake as S
wh = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"STKUI {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
pw = "T-" + secrets.token_hex(10) + "-Aa9!"
u = frappe.get_doc({"doctype": "User", "email": f"stkui.{TAG}@example.com", "first_name": "STKUI", "send_welcome_email": 0, "new_password": pw})
u.append("roles", {"role": "PARIS Branch Manager"})
u.insert(ignore_permissions=True)
base = frappe.get_all("Customer", fields=["name"], limit=1)[0].name
comp = frappe.get_doc("Company", COMPANY)
cash = get_bank_cash_account("Cash", COMPANY).get("account")
frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST STKUI {TAG}", "company": COMPANY, "customer": base, "warehouse": wh, "currency": "EGP",
                "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account, "write_off_cost_center": comp.cost_center,
                "cost_center": comp.cost_center, "allow_partial_payment": 1, "account_for_change_amount": cash,
                "payments": [{"mode_of_payment": "Cash", "default": 1}], "applicable_for_users": [{"user": u.name, "default": 1}],
                "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                "paris_limit_change_reason": f"TEST STKUI phone stocktake browser run {TAG}"}).insert(ignore_permissions=True)
group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
d12 = f"65{secrets.randbelow(10 ** 10):010d}"
bc = d12 + str((10 - sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(d12)) % 10) % 10)          # a valid EAN-13 the camera can read
code = f"TEST-STKUI-{TAG}"
frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": "TEST فستان للجرد", "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                "valuation_rate": 50, "barcodes": [{"barcode": bc}]}).insert(ignore_permissions=True)
frappe.db.commit()
frappe.set_user(u.name)
st = S.open_count(wh, [u.name], note="TEST STKUI")["name"]
frappe.set_user("Administrator")
frappe.db.commit()
print("SETUPJSON " + json.dumps({"user": u.name, "pw": pw, "st": st, "bc": bc, "code": code}), flush=True)
'''


L_CODES = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"]
G_CODES = ["0100111", "0110011", "0011011", "0100001", "0011101", "0111001", "0000101", "0010001", "0001001", "0010111"]
PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]


def ean13_modules(code):
    """The 95 bars and spaces of an EAN-13 (1 = bar)."""
    first, left, right = int(code[0]), code[1:7], code[7:]
    bits = "101"
    for i, ch in enumerate(left):
        bits += (L_CODES if PARITY[first][i] == "L" else G_CODES)[int(ch)]
    bits += "01010"
    for ch in right:
        bits += "".join("1" if b == "0" else "0" for b in L_CODES[int(ch)])
    return bits + "101"


def barcode_video(code, path, w=640, h=480, frames=20):
    """A Y4M video of the barcode, played by Chromium as the fake camera (--use-file-for-fake-video-capture)."""
    bits, mod = ean13_modules(code), 4
    x0 = (w - len(bits) * mod) // 2
    row = bytearray(b"\xff" * w)
    for i, b in enumerate(bits):
        if b == "1":
            row[x0 + i * mod: x0 + (i + 1) * mod] = b"\x00" * mod
    white = bytearray(b"\xff" * w)
    y = b"".join(bytes(row) if h // 4 <= r < 3 * h // 4 else bytes(white) for r in range(h))
    uv = bytes([128]) * ((w // 2) * (h // 2) * 2)
    with open(path, "wb") as fh:
        fh.write(f"YUV4MPEG2 W{w} H{h} F10:1 Ip A1:1 C420jpeg\n".encode())
        for _ in range(frames):
            fh.write(b"FRAME\n" + y + uv)


def console(src):
    p = subprocess.run(["docker", "compose", "-f", COMPOSE, "exec", "-T", "backend", "bench", "--site", "frontend", "console"],
                       input="exec(" + json.dumps(src) + ")\n", capture_output=True, text=True, timeout=600)
    return p.stdout + p.stderr


def entries(st):
    out = console("import frappe, json\nprint('ROWS ' + json.dumps(frappe.get_all('PARIS Stocktake Count', filters={'stocktake': %r}, "
                  "fields=['qty', 'voided', 'client_uuid'], limit_page_length=0)), flush=True)" % st)
    line = next(x for x in out.splitlines() if "ROWS " in x)
    return json.loads(line.split("ROWS ", 1)[1])


def check(name, actual, expected):
    ok = actual == expected
    RES["pass" if ok else "fail"] += 1
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} expected={expected} actual={actual}", flush=True)


def shot(pg, name):
    try:
        pg.screenshot(path=str(EVID / f"stk_phone_{name}.png"))
    except Exception:  # noqa: BLE001
        pass


def fits(pg, sels):
    bad = []
    for s in sels:
        loc = pg.locator(s).first
        loc.scroll_into_view_if_needed(timeout=5000)
        bb = loc.bounding_box()
        if not bb or bb["x"] < -1 or bb["x"] + bb["width"] > 391:
            bad.append(s)
    over = pg.evaluate("() => Math.max(0, document.documentElement.scrollWidth - window.innerWidth)")
    return over, bad


def drained(pg, seconds=60):
    """The phone's queue is empty (polled with evaluate: the page's CSP has no 'unsafe-eval', which wait_for_function would need)."""
    end = time.time() + seconds
    while time.time() < end:
        if pg.evaluate("() => window.parisStocktake.queue().filter(x => x.status === 'pending').length") == 0:
            return True
        time.sleep(0.5)
    return False


def main():
    out = console(SETUP)
    line = next((x for x in out.splitlines() if "SETUPJSON " in x), None)
    if not line:
        print(out[-2000:])
        check("setup", "failed", "ok")
        return
    D = json.loads(line.split("SETUPJSON ", 1)[1])
    video = str(pathlib.Path("/tmp/stk_barcode.y4m"))
    barcode_video(D["bc"], video)
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                                    f"--use-file-for-fake-video-capture={video}"])
        ctx = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="ar-EG", timezone_id="Africa/Cairo")
        ctx.grant_permissions(["camera"], origin=BASE)
        pg = ctx.new_page()
        pg.set_default_timeout(T)
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)[:200]))
        pg.on("console", lambda m: errors.append(m.text[:200]) if m.type == "error" else None)
        r = ctx.request.post(BASE + "/api/method/login", form={"usr": D["user"], "pwd": D["pw"]})
        check("login", r.status, 200)
        resp = pg.goto(BASE + "/stocktake")
        check("page_200", resp.status, 200)
        pg.wait_for_selector("#counts li button", timeout=T)
        shot(pg, "1_pick")
        check("decoder_loaded_under_csp", pg.evaluate("() => !!(window.ZXing && ZXing.BrowserMultiFormatReader)"), True)
        check("pick_screen_fits", fits(pg, ["#counts li button"]), (0, []))
        pg.click("#counts li button")
        pg.wait_for_selector("#count:not(.hidden)")
        check("count_screen_fits", fits(pg, ["#cam", "#code", "#qty", "#add", "#undo", "#find"]), (0, []))
        # the camera (a fake device playing a video of the item's barcode) reads the label and the piece is counted
        pg.click("#cam")
        pg.wait_for_selector("#flash.ok", timeout=30000)
        pg.click("#cam")
        time.sleep(1)
        cam = pg.evaluate("() => ({hidden_after_close: document.getElementById('video').classList.contains('hidden'), text: document.getElementById('flash').textContent})")
        shot(pg, "2_camera")
        n_cam = len(entries(D["st"]))
        check("camera_reads_the_barcode_and_counts", (n_cam >= 1, "فستان" in cam["text"], cam["hidden_after_close"]), (True, True, True))
        # a typed scan (or a Bluetooth scanner ending with Enter)
        time.sleep(1.6)
        pg.fill("#code", D["bc"])
        pg.press("#code", "Enter")
        time.sleep(2)
        shot(pg, "3_counted")
        check("typed_scan_counted_on_server", len(entries(D["st"])), n_cam + 1)
        base_n = n_cam + 1
        # internet off: two scans wait on the phone
        ctx.set_offline(True)
        pg.evaluate("() => window.dispatchEvent(new Event('offline'))")
        for _ in range(2):
            pg.fill("#code", D["bc"])
            pg.press("#code", "Enter")
            time.sleep(1.7)
        q = pg.evaluate("() => window.parisStocktake.queue().filter(x => x.status === 'pending').length")
        shot(pg, "4_offline")
        check("offline_scans_wait_on_the_phone", (q, len(entries(D["st"]))), (2, base_n))
        ctx.set_offline(False)
        pg.evaluate("() => { window.dispatchEvent(new Event('online')); window.parisStocktake.send(); }")
        drained(pg)
        check("back_online_each_scan_counted_once", len([e for e in entries(D["st"]) if not e["voided"]]), base_n + 2)
        # the same scan sent again (a lost answer): not counted again
        pg.evaluate("""() => { const q = window.parisStocktake.queue(); const last = q[q.length - 1]; last.status = 'pending';
            localStorage.setItem('paris_stk_queue_v1', JSON.stringify(q)); window.parisStocktake.send(); }""")
        drained(pg)
        check("resent_scan_not_counted_again", len([e for e in entries(D["st"]) if not e["voided"]]), base_n + 2)
        # take the last entry back
        pg.click("#undo")
        pg.wait_for_selector("#flash.ok", timeout=T)
        time.sleep(1)
        shot(pg, "5_undo")
        check("undo_last_entry", len([e for e in entries(D["st"]) if not e["voided"]]), base_n + 1)
        check("no_system_quantity_on_the_page", any(w in pg.content() for w in ("system_qty", "actual_qty", "valuation")), False)
        check("no_script_errors", [e for e in errors if "favicon" not in e], [])
        b.close()
    print(f"INFO {SYS} pass={RES['pass']} fail={RES['fail']}", flush=True)


if __name__ == "__main__":
    main()
    sys.exit(1 if RES["fail"] else 0)
