"""End-to-end test of the PARIS cashier screen (desk page /desk/paris-pos, docs/PARIS_POS_UI.md) in a real browser,
as the cashier, at 1366x768 (U01-U19), then again on a phone-size screen, 390x844 (U20, OPS-1). Every check asserts on the SERVER state read through ERPNext's REST API as Administrator
(not only on what the screen shows). TEST data only: branch TEST-WH-BR3, POS Profile "TEST POS UI".
Evidence: "CHECK paris_pos_ui <name>=PASS|FAIL|NOT TESTED ..." lines, "PAGETEXT <step>: ..." lines, and screenshots in
evidence/pos_ui_*.png. A step that raises is recorded as FAIL with the exception, so a missing screen gives FAIL lines.
Usage: pos_ui_e2e.py [BASE_URL]   (default http://localhost:8080)"""
import datetime
import json
import pathlib
import re
import sys
import time
import traceback
import uuid

import requests
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import EVID, Report  # noqa: E402
from erp_api import COMPANY, URL, call, get_doc, get_list, onhand  # noqa: E402
from pos_ui_setup import (CASHIER_ROLES, CREDIT, CREDIT_LIMIT, CREDIT_MOBILE, LOYAL, MAX_DISC, MOVE_REASON_OUT, ensure_cashier,  # noqa: E402
                          ensure_paris_pos, insert, put)


def put_profile_users(profile, users):
    put(f"POS Profile/{profile}", {"applicable_for_users": [{"user": u, "default": 1 if u == CASHIER else 0} for u in users]})

BASE = sys.argv[1] if len(sys.argv) > 1 else URL
R = Report("paris_pos_ui")
PROFILE, BRANCH = "TEST POS UI", "TEST-WH-BR3"
CASHIER, PW = "pos.ui.cashier@test.example", "Test-UI-" + uuid.uuid4().hex[:10]
PAGE = "/desk/paris-pos"
API = "paris_erp.api.pos."
T = 20000          # ms: UI wait per step (kept short so a red run reports quickly)
OPENING_CASH = 500
ST = {}            # state shared between steps


def info(msg):
    print(f"INFO paris_pos_ui {msg}", flush=True)


# ---------------------------------------------------------------- server-side reads (Administrator, REST)
def invoices(filters, fields=("name", "docstatus", "grand_total", "rounded_total", "outstanding_amount", "change_amount", "customer",
                              "paris_customer_name", "paris_customer_phone", "paris_invoice_note", "is_return", "return_against",
                              "paris_client_uuid", "loyalty_points", "pos_profile")):
    return get_list("Sales Invoice", list(fields), filters)


def inv_items(name):
    return get_doc("Sales Invoice", name)["items"]


def inv_payments(name):
    return {p["mode_of_payment"]: p["amount"] for p in get_doc("Sales Invoice", name)["payments"] if p["amount"]}


def shift_invoices():
    return invoices({"pos_profile": PROFILE, "docstatus": 1, "owner": CASHIER})


def open_shift():
    rows = get_list("POS Opening Entry", ["name", "status", "user", "period_start_date"], {"pos_profile": PROFILE, "docstatus": 1, "status": "Open"})
    return rows[0] if rows else None


# ---------------------------------------------------------------- browser helpers
def shot(pg, step):
    try:
        pg.screenshot(path=str(EVID / f"pos_ui_{step}.png"), full_page=False)
    except Exception as e:  # noqa: BLE001
        info(f"screenshot {step} failed: {e}")


def page_text(pg, step, limit=900):
    try:
        txt = " ".join(pg.inner_text("#pp-root", timeout=3000).split())
    except Exception:  # noqa: BLE001
        try:
            txt = " ".join(pg.inner_text("body", timeout=3000).split())
        except Exception as e:  # noqa: BLE001
            txt = f"(no text: {e})"
    print(f"PAGETEXT {step}: {txt[:limit]}", flush=True)
    return txt


def msg(pg):
    """The screen's last message box: (code, text)."""
    el = pg.locator("#pp-msg")
    if not el.count():
        return None, ""
    return el.get_attribute("data-code"), " ".join(el.inner_text().split())


def wait_msg(pg, code, timeout=T):
    pg.wait_for_selector(f"#pp-msg[data-code='{code}']", timeout=timeout)
    return msg(pg)


def numpad(pg, mode, digits):
    pg.click(f".pp-np-mode[data-mode='{mode}']")
    pg.click(".pp-np-key[data-key='C']")
    for d in str(digits):
        pg.click(f".pp-np-key[data-key='{d}']")


def scan(pg, code, delay=8):
    """A keyboard-wedge scanner: the digits arrive a few ms apart, then Enter. Nothing is focused on purpose."""
    pg.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
    pg.keyboard.type(code, delay=delay)
    pg.keyboard.press("Enter")


def lines(pg):
    return pg.evaluate("""() => [...document.querySelectorAll('#pp-cart .pp-line')].map(l => ({item: l.dataset.item,
        qty: +l.dataset.qty, disc: +l.dataset.disc, note: l.dataset.note || ''}))""")


def pay(pg, amounts, *, gift=None, loyalty=None, whatsapp=False, expect="created"):
    """Open the payment dialog, enter the amounts {mode: amount} and confirm. Returns the done dialog's dataset."""
    pg.click("#pp-pay-btn")
    pg.wait_for_selector("#pp-pay.open", timeout=T)
    for mode, amount in amounts.items():
        way(pg, mode)
        pg.fill(f".pp-pay-amt[data-mode='{mode}']", str(amount))
    if gift or loyalty:
        redeem(pg)
    if gift:
        pg.fill("#pp-gc-code", gift[0])
        pg.click("#pp-gc-check")
        pg.wait_for_selector("#pp-gc-balance[data-balance]", timeout=T)
        pg.fill("#pp-gc-amt", str(gift[1]))
    if loyalty:
        pg.wait_for_selector("#pp-loy-available[data-points]", timeout=T)
        pg.fill("#pp-loy-points", str(loyalty))
    if whatsapp:
        pg.check("#pp-pay-whatsapp")
    pg.click("#pp-pay-confirm")
    if expect is None:
        return None
    pg.wait_for_selector(f"#pp-done.open[data-status='{expect}']", timeout=T)
    return pg.evaluate("() => ({...document.querySelector('#pp-done').dataset})")


def way(pg, mode):
    """The «fast» invoice (24 Dec): the payment shows cash first; another way gets its amount box when its chip is tapped."""
    if not pg.locator(f".pp-pay-amt[data-mode='{mode}']").count():
        pg.click(f".pp-way[data-mode='{mode}']")
        pg.wait_for_selector(f".pp-pay-amt[data-mode='{mode}']", timeout=T)


def redeem(pg):
    """The gift card and the points sit under «كارت هدية أو نقاط» in the payment."""
    if not pg.is_visible("#pp-gc-code") and not pg.is_visible("#pp-loy-points"):
        pg.click("#pp-redeem-btn")
        pg.wait_for_selector("#pp-loy-points", state="visible", timeout=T)


def more(pg):
    """On a phone, return, exchange, cash in/out, close shift and sync sit in «المزيد» (on a computer they are a row of the header)."""
    if pg.is_visible("#pp-more-btn") and not pg.is_visible("#pp-more.open"):
        pg.click("#pp-more-btn")
        pg.wait_for_selector("#pp-more.open", timeout=T)


def payable(x):
    """The screen's whole-pound total (ERPNext's rounding for EGP: .5 goes to the even pound)."""
    t = round(x + 1e-9, 2)
    f = int(t // 1)
    if round(t - f, 2) == 0.5:
        return f if f % 2 == 0 else f + 1
    return int(round(t))


def new_sale_ready(pg):
    if pg.locator("#pp-done.open").count():
        pg.click("#pp-done-new")
    pg.wait_for_selector("#pp-done.open", state="detached", timeout=T) if pg.locator("#pp-done.open").count() else None


def cached_item(pg, code):
    return pg.evaluate("(c) => window.parisPOS && window.parisPOS.item(c)", code)


def queue(pg):
    """The queue as stored in IndexedDB (read from the database, not from the screen's memory)."""
    return pg.evaluate("() => window.parisPOS.queueAll()")


def pick_variant(model, used, need=1):
    """A variant of the model with at least `need` on hand in the branch that no other step used."""
    for c in ("BLK", "WHT", "NVY", "RED", "BEG"):
        for s in ("S", "M", "L", "XL", "2XL", "3XL"):
            sku = f"{model}-{c}-{s}"
            if sku not in used and onhand(sku, BRANCH) >= need:
                used.add(sku)
                return sku
    raise RuntimeError(f"no {model} variant with {need} on hand in {BRANCH}")


USED = set()
PRICE = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
BARCODE = {b["parent"]: b["barcode"] for b in get_list("Item Barcode", ["parent", "barcode"], {"parenttype": "Item"}, parent="Item")}

# ---------------------------------------------------------------- steps
STEPS = []


def step(fn):
    STEPS.append(fn)
    return fn


@step
def U01_login_and_open_screen(pg):
    pg.goto(BASE + "/login")
    pg.fill("#login_email", CASHIER)
    pg.fill("#login_password", PW)
    pg.press("#login_password", "Enter")        # Frappe 16's login button has no stable class; Enter submits the form
    try:
        pg.wait_for_url(re.compile(r".*/(app|desk)(/.*)?$"), timeout=60000)
    except Exception as e:  # noqa: BLE001
        info(f"login form did not redirect ({str(e)[:120]}); logging in through /api/method/login in the same browser context")
        pg.context.request.post(BASE + "/api/method/login", form={"usr": CASHIER, "pwd": PW}).ok or info("API login failed too")
    pg.goto(BASE + PAGE)
    pg.wait_for_selector("#pp-root[data-ready='1']", timeout=60000)
    shot(pg, "01_open")
    page_text(pg, "U01_open")
    vp = pg.viewport_size
    rtl = pg.evaluate("() => getComputedStyle(document.querySelector('#pp-root')).direction")
    R.check("U01_login_and_open_screen", (vp["width"], vp["height"], rtl, pg.get_attribute("#pp-net", "data-online")), (1366, 768, "rtl", "1"))
    sw = pg.evaluate("""async () => { const r = await fetch('/paris-pos-sw.js', {cache: 'no-store'});
        return {status: r.status, type: r.headers.get('content-type'), redirected: r.redirected, head: (await r.text()).slice(0, 60)}; }""")
    info(f"service worker script: {sw}; page path {pg.evaluate('() => location.pathname')}")
    R.check("U01b_service_worker_script_served", (sw["status"], "javascript" in (sw["type"] or ""), sw["redirected"]), (200, True, False))


@step
def U02_open_shift(pg):
    pg.wait_for_selector("#pp-shift-open.open", timeout=T)
    pg.fill("#pp-open-cash", str(OPENING_CASH))
    pg.click("#pp-open-btn")
    pg.wait_for_selector("#pp-shift-open.open", state="detached", timeout=T)
    pg.wait_for_selector("#pp-shift-name[data-shift]", timeout=T)
    sh = open_shift()
    ST["shift"] = sh
    bal = get_doc("POS Opening Entry", sh["name"])["balance_details"] if sh else []
    cash = sum(b["opening_amount"] for b in bal if b["mode_of_payment"] == "Cash")
    shot(pg, "02_shift")
    R.check("U02_open_shift", (bool(sh), (sh or {}).get("user"), cash, pg.get_attribute("#pp-shift-name", "data-shift") == (sh or {}).get("name")),
            (True, CASHIER, OPENING_CASH, True))


@step
def U03_scan_barcode_fast_keys(pg):
    sku = pick_variant("TEST-M02", USED)
    ST["scan_sku"] = sku
    scan(pg, BARCODE[sku])
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    # Typing the same digits slowly (a person, ~120 ms apart) must NOT add an item.
    pg.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
    pg.keyboard.type(BARCODE[sku], delay=120)
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(600)
    got = [(x["item"], x["qty"]) for x in lines(pg)]
    shot(pg, "03_scan")
    page_text(pg, "U03_scan")
    R.check("U03_scan_barcode_fast_keys", got, [(sku, 1)])


@step
def U04_search_by_name_or_code(pg):
    sku = pick_variant("TEST-M03", USED)
    pg.fill("#pp-search", sku)
    pg.wait_for_selector(f".pp-result[data-item='{sku}']", timeout=T)
    pg.click(f".pp-result[data-item='{sku}']")
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    pg.fill("#pp-search", "TEST Model 03")
    pg.wait_for_selector(".pp-result", timeout=T)
    n = pg.locator(".pp-result").count()
    pg.fill("#pp-search", "")
    ST["search_sku"] = sku
    R.check("U04_search_by_name_or_code", (sku in [x["item"] for x in lines(pg)], n > 0), (True, True))


@step
def U05_add_from_grid_zero_stock_disabled(pg):
    tile = pg.locator(".pp-model[data-template='TEST-M01']")
    tile.wait_for(timeout=T)
    img_ok = pg.evaluate("""() => { const i = document.querySelector(".pp-model[data-template='TEST-M01'] img");
                                    return !!i && i.complete && i.naturalWidth > 0; }""")
    # Model 10 has no stock in any branch: every cell is disabled.
    pg.click(".pp-model[data-template='TEST-M10']")
    pg.wait_for_selector("#pp-grid.open .pp-cell", timeout=T)
    m10 = pg.evaluate("() => [...document.querySelectorAll('#pp-grid .pp-cell')].map(c => c.disabled)")
    pg.click("#pp-grid-close")
    sku = pick_variant("TEST-M01", USED)
    tile.click()
    pg.wait_for_selector(f"#pp-grid.open .pp-cell[data-item='{sku}']", timeout=T)
    stock_shown = pg.get_attribute(f"#pp-grid .pp-cell[data-item='{sku}']", "data-stock")
    pg.click(f"#pp-grid .pp-cell[data-item='{sku}']")
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    shot(pg, "05_grid")
    if pg.locator("#pp-grid.open").count():
        pg.click("#pp-grid-close")
    ST["grid_sku"] = sku
    R.check("U05_add_from_grid_zero_stock_disabled", (img_ok, len(m10) > 0 and all(m10), float(stock_shown or -1)),
            (True, True, float(onhand(sku, BRANCH))))


@step
def U06_discount_over_limit_refused_then_within(pg):
    sku = ST["grid_sku"]
    pg.click(f"#pp-cart .pp-line[data-item='{sku}']")
    numpad(pg, "disc", MAX_DISC + 5)
    code, text = wait_msg(pg, "DISCOUNT_OVER_LIMIT")
    over = next(x for x in lines(pg) if x["item"] == sku)["disc"]
    numpad(pg, "disc", 10)
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}'][data-disc='10']", timeout=T)
    numpad(pg, "qty", 2)
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}'][data-qty='2']", timeout=T)
    shot(pg, "06_discount")
    info(f"discount message: {text}")
    R.check("U06_discount_over_limit_refused_then_within", (code, str(MAX_DISC) in text, bool(re.search("[؀-ۿ]", text)), over),
            ("DISCOUNT_OVER_LIMIT", True, True, 0))


@step
def U07_notes_on_line_and_invoice(pg):
    sku = ST["search_sku"]
    pg.click(f"#pp-cart .pp-line[data-item='{sku}'] .pp-line-note-btn")
    pg.wait_for_selector("#pp-note.open", timeout=T)
    pg.fill("#pp-note-text", "TEST line note: hem 2 cm")
    pg.click("#pp-note-save")
    pg.fill("#pp-inv-note", "TEST invoice note")
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}'][data-note]", timeout=T)
    R.check("U07_notes_on_line_and_invoice_in_cart", next(x for x in lines(pg) if x["item"] == sku)["note"], "TEST line note: hem 2 cm")


@step
def U08_tabs_park_one_finish_another(pg):
    """Tab A (the cart so far) is parked; tab B is sold; tab A must come back unchanged."""
    before = lines(pg)
    tab_a = pg.get_attribute(".pp-tab.active", "data-tab")
    pg.click("#pp-tab-new")
    pg.wait_for_function("(a) => document.querySelector('.pp-tab.active') && document.querySelector('.pp-tab.active').dataset.tab !== a", arg=tab_a, timeout=T)
    tab_b = pg.get_attribute(".pp-tab.active", "data-tab")
    sku = pick_variant("TEST-M04", USED)
    scan(pg, BARCODE[sku])
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    # loyal customer: this sale earns points that U10 redeems
    pg.click("#pp-cust-btn")
    pg.wait_for_selector("#pp-cust.open", timeout=T)
    pg.fill("#pp-cust-search", LOYAL)
    pg.click(f".pp-cust-row[data-name='{LOYAL}']")
    pg.wait_for_selector("#pp-cust.open", state="detached", timeout=T)
    price = PRICE[sku]
    done = pay(pg, {"Cash": price})
    ST["inv_b"] = done.get("invoice")
    shot(pg, "08_tab_b_paid")
    pg.click("#pp-done-new")
    # the paid tab is gone, tab A is still there with the same lines
    pg.click(f".pp-tab[data-tab='{tab_a}']")
    after = lines(pg)
    tabs_left = pg.evaluate("() => [...document.querySelectorAll('.pp-tab')].map(t => t.dataset.tab)")
    inv = invoices({"name": ST["inv_b"]}) if ST["inv_b"] else []
    items = [(i["item_code"], i["qty"]) for i in inv_items(ST["inv_b"])] if inv else []
    R.check("U08_tabs_park_one_finish_another",
            (after == before, tab_b in tabs_left, inv[0]["docstatus"] if inv else None, items, inv[0]["customer"] if inv else None),
            (True, False, 1, [(sku, 1)], get_list("Customer", ["name"], {"customer_name": LOYAL})[0]["name"]))


@step
def U09_tab_survives_reload(pg):
    before = lines(pg)
    pg.reload()
    pg.wait_for_selector("#pp-root[data-ready='1']", timeout=60000)
    after = lines(pg)
    R.check("U09_parked_cart_survives_reload", (after == before, len(after) >= 3), (True, True))


@step
def U10_split_payment_with_change(pg):
    """Tab A: cash + card + gift card + loyalty points, cash over-paid so change is due."""
    # A TEST gift card bought by the cashier in this shift (API as the cashier; the screen only redeems in v1).
    c = requests.Session()
    c.post(BASE + "/api/method/login", data={"usr": CASHIER, "pwd": PW}, timeout=60).raise_for_status()
    r = c.post(f"{BASE}/api/method/{API}gift_card_issue", data={"pos_profile": PROFILE, "amount": 100, "client_uuid": str(uuid.uuid4())},
               timeout=120)
    info(f"gift card issue: http {r.status_code} {r.text[:200]}")
    gc = (r.json().get("message") or {}).get("card_code") if r.ok else None
    ST["gift_card"] = gc
    pg.click("#pp-cust-btn")
    pg.wait_for_selector("#pp-cust.open", timeout=T)
    pg.fill("#pp-cust-search", LOYAL)
    pg.click(f".pp-cust-row[data-name='{LOYAL}']")
    pg.wait_for_selector("#pp-cust.open", state="detached", timeout=T)
    ls = lines(pg)
    total = sum(round(PRICE[x["item"]] * (1 - x["disc"] / 100.0), 2) * x["qty"] for x in ls)
    total = round(total)
    card, gift_amt, points = 100, 50, 5
    cash = total - card - gift_amt - points + 30          # 30 change
    done = pay(pg, {"Cash": cash, "TEST Card": card}, gift=(gc, gift_amt), loyalty=points)
    shown_change = done.get("change")
    ST["inv_a"] = done.get("invoice")
    shot(pg, "10_split_paid")
    page_text(pg, "U10_done")
    inv = invoices({"name": ST["inv_a"]})[0] if ST["inv_a"] else {}
    pays = inv_payments(ST["inv_a"]) if inv else {}
    bal = c.post(f"{BASE}/api/method/{API}gift_card_balance", data={"pos_profile": PROFILE, "card_code": gc}, timeout=60).json().get("message", {})
    notes = {(i["item_code"], i.get("paris_line_note")) for i in inv_items(ST["inv_a"])} if inv else set()
    discs = {i["item_code"]: (i["qty"], i["discount_percentage"]) for i in inv_items(ST["inv_a"])} if inv else {}
    R.check("U10_split_payment_with_change",
            (inv.get("docstatus"), pays.get("Cash"), pays.get("TEST Card"), pays.get("Gift Card"), inv.get("loyalty_points"),
             inv.get("change_amount"), float(shown_change or -1), bal.get("balance")),
            (1, cash, card, gift_amt, points, 30.0, 30.0, 50.0))
    R.check("U10_line_discount_qty_and_notes_on_server",
            (discs.get(ST["grid_sku"]), (ST["search_sku"], "TEST line note: hem 2 cm") in notes, inv.get("paris_invoice_note")),
            ((2.0, 10.0), True, "TEST invoice note"))


@step
def U11_print_receipt_80mm(pg):
    pg.click("#pp-done-print")
    pg.wait_for_selector("#pp-receipt[data-invoice]", state="attached", timeout=T)
    rc = pg.evaluate("""() => { const r = document.querySelector('#pp-receipt');
        return {inv: r.dataset.invoice, text: r.innerText, width: r.dataset.width, printed: window.__pp_print_calls || 0}; }""")
    print("PAGETEXT U11_receipt: " + " ".join(rc["text"].split())[:600], flush=True)
    R.check("U11_print_receipt_80mm", (rc["inv"], rc["width"], LOYAL in rc["text"], rc["printed"] >= 1), (ST.get("inv_a"), "80mm", True, True))
    pg.click("#pp-done-new")


@step
def U12_credit_refused_without_phone_then_accepted(pg):
    """Nothing paid: refused for the walk-in (no name/phone), refused for a brand-new customer (no credit limit until a
    manager sets one, owner decision 1), accepted for the TEST credit customer (name + mobile + limit)."""
    sku = pick_variant("TEST-M05", USED)
    scan(pg, BARCODE[sku])
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    uuid_before = pg.evaluate("() => window.parisPOS.activeCart().uuid")
    pay(pg, {"Cash": 0}, expect=None)
    pg.wait_for_selector("#pp-pay-error[data-code='CREDIT_PHONE_REQUIRED']", timeout=T)
    err = " ".join(pg.inner_text("#pp-pay-error").split())
    refused_server = invoices({"paris_client_uuid": uuid_before})
    shot(pg, "12_credit_refused")
    info(f"credit refusal message: {err}")
    pg.click("#pp-pay-cancel")
    # a new customer: a bad mobile is refused on the screen; a good one is accepted but has no credit yet
    pg.click("#pp-cust-btn")
    pg.wait_for_selector("#pp-cust.open", timeout=T)
    new_name, new_phone = "TEST UI New " + uuid.uuid4().hex[:4], "0101" + str(int(time.time()))[-7:]
    pg.fill("#pp-cust-new-name", new_name)
    pg.fill("#pp-cust-new-phone", "0123")
    pg.click("#pp-cust-new-use")
    pg.wait_for_selector("#pp-cust-error[data-code='BAD_PHONE']", timeout=T)
    pg.fill("#pp-cust-new-phone", new_phone)
    pg.click("#pp-cust-new-use")
    pg.wait_for_selector("#pp-cust.open", state="detached", timeout=T)
    pay(pg, {"Cash": 0}, expect=None)
    pg.wait_for_selector("#pp-pay-error[data-code='CREDIT_LIMIT']", timeout=T)
    refused_new = invoices({"paris_client_uuid": uuid_before})
    pg.click("#pp-pay-cancel")
    # the credit customer, found by mobile
    pg.click("#pp-cust-btn")
    pg.wait_for_selector("#pp-cust.open", timeout=T)
    pg.fill("#pp-cust-search", CREDIT_MOBILE)
    pg.click(f".pp-cust-row[data-name='{CREDIT}']")
    pg.wait_for_selector("#pp-cust.open", state="detached", timeout=T)
    done = pay(pg, {"Cash": 0}, whatsapp=False)
    ST["credit_inv"], ST["credit_name"], ST["credit_phone"] = done.get("invoice"), CREDIT, CREDIT_MOBILE
    inv = invoices({"name": done.get("invoice")})[0] if done.get("invoice") else {}
    ST["credit_customer"] = inv.get("customer")
    shot(pg, "12_credit_ok")
    R.check("U12_credit_refused_without_phone_then_accepted",
            (len(refused_server), "CREDIT_PHONE_REQUIRED", bool(re.search("[\u0600-\u06FF]", err)), len(refused_new), inv.get("docstatus"),
             inv.get("paris_customer_name"), inv.get("paris_customer_phone"), inv.get("outstanding_amount"),
             inv.get("paris_client_uuid") == uuid_before),
            (0, "CREDIT_PHONE_REQUIRED", True, 0, 1, CREDIT, CREDIT_MOBILE, float(round(PRICE[sku])), True))


@step
def U13_whatsapp_button_queues_stub(pg):
    pg.click("#pp-done-whatsapp")
    pg.wait_for_selector("#pp-done-whatsapp[data-status='Pending']", timeout=T)
    msgs = get_list("PARIS WhatsApp Message", ["name", "status", "phone"], {"sales_invoice": ST["credit_inv"]})
    R.check("U13_whatsapp_button_queues_stub", [(m["status"], m["phone"]) for m in msgs], [("Pending", ST["credit_phone"])])


@step
def U14_customer_balance_shown(pg):
    pg.click("#pp-done-new")
    pg.click("#pp-cust-btn")
    pg.wait_for_selector("#pp-cust.open", timeout=T)
    pg.fill("#pp-cust-search", ST["credit_phone"])
    pg.click(f".pp-cust-row[data-customer='{ST['credit_customer']}']")
    pg.wait_for_selector("#pp-cust-balance[data-live='1']", timeout=T)
    shown = (float(pg.get_attribute("#pp-cust-balance", "data-value")), float(pg.get_attribute("#pp-cust-limit", "data-value")))
    live = call(API + "customer_balance", customer=ST["credit_customer"], pos_profile=PROFILE)
    R.check("U14_customer_balance_and_limit_shown", shown, (live["outstanding"], live["credit_limit"]))
    ST["credit_outstanding"] = live["outstanding"]


@step
def U15_return_by_invoice_number_and_date(pg):
    """A walk-in cash sale, then one piece of it comes back: found by number, then today's list by date."""
    sku = pick_variant("TEST-M07", USED)
    scan(pg, BARCODE[sku])
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    if pg.locator("#pp-cust-info .pp-phone").count():      # the cart may still carry the customer picked in U14
        pg.click("#pp-cust-btn")
        pg.wait_for_selector("#pp-cust.open", timeout=T)
        pg.click("#pp-cust-walkin")
    done = pay(pg, {"Cash": PRICE[sku]})
    sold = done.get("invoice")
    pg.click("#pp-done-new")
    stock_before = onhand(sku, BRANCH)
    pg.click("#pp-return-btn")
    pg.wait_for_selector("#pp-ret.open", timeout=T)
    pg.fill("#pp-ret-inv", sold)
    pg.click("#pp-ret-find")
    pg.wait_for_selector(f".pp-ret-invoice[data-invoice='{sold}']", timeout=T)
    pg.click(f".pp-ret-invoice[data-invoice='{sold}']")
    row = pg.get_attribute(".pp-ret-qty", "data-row")
    pg.fill(f".pp-ret-qty[data-row='{row}']", "1")
    pg.click("#pp-ret-submit")
    pg.wait_for_selector("#pp-ret-result[data-return]", timeout=T)
    ret = pg.get_attribute("#pp-ret-result", "data-return")
    shot(pg, "15_return")
    r = invoices({"name": ret})[0] if ret else {}
    items = [(i["item_code"], i["qty"]) for i in inv_items(ret)] if r else []
    pg.fill("#pp-ret-inv", "")
    pg.fill("#pp-ret-date", datetime.date.today().isoformat())
    pg.click("#pp-ret-find")
    pg.wait_for_selector(".pp-ret-invoice", timeout=T)
    by_date = pg.locator(".pp-ret-invoice").count()
    pg.click("#pp-ret-close")
    R.check("U15_return_by_invoice_number_and_date",
            (r.get("docstatus"), r.get("is_return"), r.get("return_against"), items, onhand(sku, BRANCH) - stock_before, by_date >= 4),
            (1, 1, sold, [(sku, -1.0)], 1, True))


@step
def U15b_return_of_loyalty_sale_after_points_redeemed(pg):
    """Invoice B earned loyalty points that U10 then redeemed. Plain ERPNext refuses such a return ("Loyalty Points
    earned has been redeemed"); the PARIS return path adjusts the points itself (contract: submit_return)."""
    inv_b = ST["inv_b"]
    sku = inv_items(inv_b)[0]["item_code"]
    pg.click("#pp-return-btn")
    pg.wait_for_selector("#pp-ret.open", timeout=T)
    pg.fill("#pp-ret-inv", inv_b)
    pg.click("#pp-ret-find")
    pg.wait_for_selector(f".pp-ret-invoice[data-invoice='{inv_b}']", timeout=T)
    pg.click(f".pp-ret-invoice[data-invoice='{inv_b}']")
    row = pg.get_attribute(".pp-ret-qty", "data-row")
    pg.fill(f".pp-ret-qty[data-row='{row}']", "1")
    pg.click("#pp-ret-submit")
    pg.wait_for_selector("#pp-ret-result[data-return], #pp-ret-error[data-code]", timeout=T)
    ret = pg.get_attribute("#pp-ret-result", "data-return")
    err = " ".join(pg.inner_text("#pp-ret-error").split()) if pg.locator("#pp-ret-error[data-code]").count() else ""
    shot(pg, "15b_return_loyalty")
    pg.click("#pp-ret-close")
    info(f"loyalty return: {ret or err}")
    r = invoices({"name": ret})[0] if ret else {}
    items = [(i["item_code"], i["qty"]) for i in inv_items(ret)] if r else []
    R.check("U15b_return_of_loyalty_sale_after_points_redeemed", (r.get("docstatus"), r.get("return_against"), items, err),
            (1, inv_b, [(sku, -1.0)], ""))


@step
def U16_cash_out_needs_reason(pg):
    shift = ST["shift"]["name"]
    before = get_list("PARIS Cash Move", ["name"], {"pos_opening_entry": shift})
    pg.click("#pp-cash-btn")
    pg.wait_for_selector("#pp-cashm.open", timeout=T)
    pg.check("input[name='pp-dir'][value='out']")
    pg.fill("#pp-cash-amt", "40")
    pg.select_option("#pp-cash-reason", "")            # no reason chosen
    pg.click("#pp-cash-submit")
    pg.wait_for_selector("#pp-cash-error[data-code='REASON_REQUIRED']", timeout=T)
    err = " ".join(pg.inner_text("#pp-cash-error").split())
    mid = get_list("PARIS Cash Move", ["name"], {"pos_opening_entry": shift})
    pg.select_option("#pp-cash-reason", MOVE_REASON_OUT)
    pg.fill("#pp-cash-note", "TEST cleaning supplies")
    pg.click("#pp-cash-submit")
    pg.wait_for_selector("#pp-cashm[data-done]", timeout=T)
    after = get_list("PARIS Cash Move", ["name", "direction", "amount", "reason", "docstatus"], {"pos_opening_entry": shift})
    pg.click("#pp-cash-close")
    info(f"cash move refusal message: {err}")
    R.check("U16_cash_out_without_reason_refused",
            (len(mid) - len(before), bool(re.search("[؀-ۿ]", err)), [(m["direction"], m["amount"], m["reason"], m["docstatus"]) for m in after]),
            (0, True, [("Out", 40.0, MOVE_REASON_OUT, 1)]))


@step
def U17_offline_sale_queue_survives_reload_and_syncs_once(pg):
    ctx = pg.context
    sku = pick_variant("TEST-M06", USED)
    ST["offline_sku"], ST["offline_stock_before"] = sku, onhand(sku, BRANCH)      # read by U17d (OPS-1)
    # the page must be controlled by its service worker before the internet goes, or a reload cannot work offline
    try:
        pg.wait_for_function("() => !!(navigator.serviceWorker && navigator.serviceWorker.controller)", timeout=30000)
    except Exception:  # noqa: BLE001
        pass
    diag = pg.evaluate("""async () => ({path: location.pathname, sw: window.parisPOS.sw(), controller: navigator.serviceWorker && navigator.serviceWorker.controller
        ? navigator.serviceWorker.controller.scriptURL : null,
        regs: navigator.serviceWorker ? (await navigator.serviceWorker.getRegistrations()).map(r => r.scope) : [],
        caches: await Promise.all((await caches.keys()).map(async k => [k, (await (await caches.open(k)).keys()).length])),
        page_cached: !!(await caches.match('/desk/paris-pos'))})""")
    info(f"service worker before going offline: {diag}")
    ctx.set_offline(True)
    pg.wait_for_selector("#pp-net[data-online='0']", timeout=T)
    scan(pg, BARCODE[sku])
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    # redemption is disabled while offline, with the reason shown
    pg.click("#pp-pay-btn")
    pg.wait_for_selector("#pp-pay.open", timeout=T)
    gc_dis = pg.is_disabled("#pp-gc-code") and pg.is_disabled("#pp-loy-points")
    note = " ".join(pg.inner_text("#pp-redeem-offline-note").split()) if pg.locator("#pp-redeem-offline-note").count() else ""
    shot(pg, "17_offline_pay")
    R.check("U17a_redemption_disabled_offline", (gc_dis, bool(re.search("[؀-ۿ]", note))), (True, True))
    pg.click("#pp-pay-cancel")
    u = pg.evaluate("() => window.parisPOS.activeCart().uuid")
    ST["offline_uuid"] = u
    done = pay(pg, {"Cash": PRICE[sku] + 50}, expect="queued")
    q1 = [x for x in queue(pg) if x["client_uuid"] == u]
    on_server_offline = invoices({"paris_client_uuid": u})
    pg.click("#pp-done-new")
    # reload while still offline: the page comes from the service worker cache, the queue from IndexedDB
    reload_ok, err = True, ""
    try:
        pg.reload(wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_selector("#pp-root[data-ready='1']", timeout=60000)
    except Exception as e:  # noqa: BLE001
        reload_ok, err = False, str(e)[:300]
    info("offline reload served by: " + str(pg.evaluate("() => navigator.serviceWorker && navigator.serviceWorker.controller ? 'service worker ' + navigator.serviceWorker.controller.scriptURL : 'no service worker'") if reload_ok else "-"))
    shot(pg, "17_offline_reloaded")
    page_text(pg, "U17_offline_reloaded")
    q2 = [x for x in queue(pg) if x["client_uuid"] == u] if reload_ok else []
    R.check("U17b_offline_sale_queued_and_survives_reload",
            (done.get("status"), [x["status"] for x in q1], len(on_server_offline), reload_ok, [x["status"] for x in q2], err),
            ("queued", ["pending"], 0, True, ["pending"], ""))
    ctx.set_offline(False)
    pg.wait_for_selector("#pp-net[data-online='1']", timeout=60000)
    pg.wait_for_function("(u) => window.parisPOS.state.queue.some(x => x.client_uuid === u && x.status === 'synced')",
                         arg=u, timeout=60000, polling=1000)
    # A lost answer: the screen did not hear back and sends the same invoice again. The server must not create a second one.
    pg.evaluate("(u) => window.parisPOS.markPendingForRetry(u)", u)
    pg.click("#pp-sync-btn")
    pg.wait_for_function("(u) => window.parisPOS.state.queue.some(x => x.client_uuid === u && x.status === 'synced' && x.attempts >= 2)",
                         arg=u, timeout=60000, polling=1000)
    rows = invoices({"paris_client_uuid": u})
    shot(pg, "17_synced")
    if pg.locator("#pp-sync-close").count():
        pg.click("#pp-sync-close")
    R.check("U17c_offline_invoice_synced_exactly_once", ([(r["docstatus"], r["grand_total"]) for r in rows],
                                                          [x["status"] for x in queue(pg) if x["client_uuid"] == u]),
            ([(1, float(PRICE[sku]))], ["synced"]))


@step
def U17d_offline_sale_moves_stock_and_cash_once(pg):
    """OPS-1: after the offline sale syncs (and its lost-answer resend), the branch stock went down by exactly one piece and
    the invoice carries the cash taken and the change given, read on the server."""
    u, sku = ST["offline_uuid"], ST["offline_sku"]
    rows = invoices({"paris_client_uuid": u})
    pays = inv_payments(rows[0]["name"]) if len(rows) == 1 else {}
    R.check("U17d_offline_sale_moves_stock_and_cash_once",
            (len(rows), ST["offline_stock_before"] - onhand(sku, BRANCH), pays.get("Cash"), rows[0].get("change_amount") if rows else None),
            (1, 1, float(PRICE[sku] + 50), 50.0))


@step
def U18_offline_credit_over_limit_warns_and_logs(pg):
    """Owner decision 28 Nov: offline credit is allowed with name + phone; over the cached limit the screen warns but does
    not block; at sync the invoice is posted and a credit_limit_exceeded review item is shown."""
    ctx = pg.context
    ctx.set_offline(True)
    pg.wait_for_selector("#pp-net[data-online='0']", timeout=T)
    pg.click("#pp-cust-btn")
    pg.wait_for_selector("#pp-cust.open", timeout=T)
    pg.fill("#pp-cust-search", ST["credit_phone"])
    pg.click(f".pp-cust-row[data-customer='{ST['credit_customer']}']")
    pg.wait_for_selector("#pp-cust.open", state="detached", timeout=T)
    asof = pg.get_attribute("#pp-cust-asof", "data-asof") if pg.locator("#pp-cust-asof").count() else None
    remaining = CREDIT_LIMIT - ST["credit_outstanding"]
    sku = pick_variant("TEST-M09", USED, need=4)
    n = int(remaining // PRICE[sku]) + 1
    for _ in range(n):
        scan(pg, BARCODE[sku])
        pg.wait_for_timeout(150)
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}'][data-qty='{n}']", timeout=T)
    u = pg.evaluate("() => window.parisPOS.activeCart().uuid")
    pg.click("#pp-pay-btn")
    pg.wait_for_selector("#pp-pay.open", timeout=T)
    pg.fill(".pp-pay-amt[data-mode='Cash']", "0")
    pg.wait_for_selector("#pp-credit-warn[data-over='1']", timeout=T)
    warn = " ".join(pg.inner_text("#pp-credit-warn").split())
    shot(pg, "18_offline_credit_warn")
    pg.click("#pp-pay-confirm")
    pg.wait_for_selector("#pp-done.open[data-status='queued']", timeout=T)
    pg.click("#pp-done-new")
    ctx.set_offline(False)
    pg.wait_for_selector("#pp-net[data-online='1']", timeout=60000)
    pg.wait_for_function("(u) => window.parisPOS.state.queue.some(x => x.client_uuid === u && x.status !== 'pending')",
                         arg=u, timeout=60000, polling=1000)
    q = [x for x in queue(pg) if x["client_uuid"] == u][0]
    pg.click("#pp-sync-btn")
    pg.wait_for_selector(f"#pp-sync-panel .pp-q[data-uuid='{u}']", timeout=T)
    issue_ui = pg.get_attribute(f"#pp-sync-panel .pp-q[data-uuid='{u}']", "data-code")
    shot(pg, "18_review_issue")
    page_text(pg, "U18_sync_panel")
    if pg.locator("#pp-sync-close").count():
        pg.click("#pp-sync-close")
    rows = invoices({"paris_client_uuid": u})
    issues = get_list("PARIS Sync Issue", ["issue_type"], {"client_uuid": u})
    info(f"offline credit warning: {warn}")
    R.check("U18_offline_credit_over_limit_warns_posts_and_logs",
            (bool(asof), bool(re.search("[؀-ۿ]", warn)), q["status"], q.get("code"), [r["docstatus"] for r in rows],
             [i["issue_type"] for i in issues], issue_ui),
            (True, True, "synced", "CREDIT_LIMIT_EXCEEDED", [1], ["credit_limit_exceeded"], "CREDIT_LIMIT_EXCEEDED"))


@step
def U18c_return_of_another_branch_with_manager_approval(pg):
    """Owner decision D-025 #2 on the screen: a sale of another branch (TEST-WH-BR4) is not found; the cashier asks this
    branch's manager; after the manager approves, the cashier loads that one sale by the approval number and returns a
    piece: the stock comes back into this branch (BR3) and the refund is in this shift."""
    other_wh, other_profile = "TEST-WH-BR4", "TEST POS UI OTHER"
    other, mgr = "pos.ui.other@test.example", "pos.ui.manager@test.example"
    pw2 = "Test-UI-" + uuid.uuid4().hex[:10]
    ensure_cashier(other, pw2)
    ensure_cashier(mgr, pw2, roles=CASHIER_ROLES + ["PARIS Branch Manager"])
    comp = get_doc("Company", COMPANY)
    cash_acc = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]
    if not get_list("POS Profile", ["name"], {"name": other_profile}):
        insert({"doctype": "POS Profile", "__newname": other_profile, "company": COMPANY, "customer": "TEST Walk-in Customer",
                "warehouse": f"{other_wh} - {comp['abbr']}", "currency": "EGP", "selling_price_list": "TEST RETAIL",
                "write_off_account": comp["write_off_account"], "write_off_cost_center": comp["cost_center"], "cost_center": comp["cost_center"],
                "account_for_change_amount": cash_acc, "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}],
                "applicable_for_users": [{"user": other, "default": 1}]})
    users = [u["user"] for u in get_doc("POS Profile", PROFILE)["applicable_for_users"]]
    if mgr not in users:      # the manager of THIS branch: listed on its POS Profile (D-025 #3)
        put_profile_users(PROFILE, users + [mgr])
    so = requests.Session()
    so.post(BASE + "/api/method/login", data={"usr": other, "pwd": pw2}, timeout=60).raise_for_status()
    so.post(f"{BASE}/api/resource/POS Opening Entry", json={"doctype": "POS Opening Entry", "period_start_date": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                                            "posting_date": datetime.date.today().isoformat(), "company": COMPANY, "pos_profile": other_profile,
                                                            "user": other, "docstatus": 1,
                                                            "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]}, timeout=120)
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": f"{other_wh} - {comp['abbr']}", "actual_qty": [">=", 1]})
    sku = next(b["item_code"] for b in sorted(bins, key=lambda b: b["item_code"]) if b["item_code"] in PRICE and b["item_code"] not in USED)
    USED.add(sku)
    r = so.post(f"{BASE}/api/method/{API}submit_invoice", data={"payload": json.dumps({
        "client_uuid": str(uuid.uuid4()), "pos_profile": other_profile, "items": [{"item_code": sku, "qty": 1, "discount_percentage": 0}],
        "payments": [{"mode_of_payment": "Cash", "amount": PRICE[sku]}]})}, timeout=300)
    sold = (r.json().get("message") or {}).get("invoice") if r.ok else None
    info(f"U18c other-branch sale: http {r.status_code} {sold or r.text[:200]}")
    here0, there0 = onhand(sku, BRANCH), onhand(sku, other_wh)
    pg.click("#pp-return-btn")
    pg.wait_for_selector("#pp-ret.open", timeout=T)
    pg.fill("#pp-ret-inv", sold or "x")
    pg.click("#pp-ret-find")
    pg.wait_for_selector("#pp-ret-request", timeout=T)
    found_before = pg.locator(".pp-ret-invoice").count()
    pg.fill("#pp-ret-req-reason", "TEST customer bought it in BR4")
    pg.click("#pp-ret-request")
    pg.wait_for_selector("#pp-ret-result[data-approval]", timeout=T)
    approval = pg.get_attribute("#pp-ret-result", "data-approval")
    sm = requests.Session()
    sm.post(BASE + "/api/method/login", data={"usr": mgr, "pwd": pw2}, timeout=60).raise_for_status()
    d = sm.post(f"{BASE}/api/method/{API}decide_return_approval", data={"approval": approval, "approve": 1, "note": "TEST receipt seen"}, timeout=120)
    info(f"U18c manager decision: http {d.status_code} {d.text[:200]}")
    pg.click("#pp-ret-load")
    pg.wait_for_selector(f".pp-ret-invoice[data-invoice='{sold}']", timeout=T)
    pg.click(f".pp-ret-invoice[data-invoice='{sold}']")
    row = pg.get_attribute(".pp-ret-qty", "data-row")
    pg.fill(f".pp-ret-qty[data-row='{row}']", "1")
    pg.click("#pp-ret-submit")
    pg.wait_for_selector("#pp-ret-result[data-return], #pp-ret-error[data-code]", timeout=T)
    ret = pg.get_attribute("#pp-ret-result", "data-return")
    shot(pg, "18c_cross_branch_return")
    page_text(pg, "U18c_cross_branch_return")
    pg.click("#pp-ret-close")
    rdoc = get_doc("Sales Invoice", ret) if ret else {}
    ap = get_doc("PARIS Return Approval", approval) if approval else {}
    R.check("U18c_return_of_another_branch_with_manager_approval",
            (bool(sold), found_before, d.status_code, rdoc.get("return_against"), rdoc.get("pos_profile"), onhand(sku, BRANCH) - here0, onhand(sku, other_wh) - there0,
             (ap.get("status"), ap.get("decided_by"), ap.get("requested_by"), ap.get("return_invoice") == ret)),
            (True, 0, 200, sold, PROFILE, 1, 0, ("Used", mgr, CASHIER, True)))


@step
def U18d_manager_discount_above_the_cashier_cap_needs_a_reason(pg):
    """D-029 #1 in the screen: for a user with the manager cap, a discount above the cashier cap opens a reason box in
    the payment dialog; paying without a clear reason is refused on the screen, with one it is posted and the reason is
    the one in the owner's exceptions log. (The screen's user is made a branch manager for this step only.)"""
    put(f"User/{CASHIER}", {"roles": [{"role": r} for r in CASHIER_ROLES + ["PARIS Branch Manager"]]})
    put(f"POS Profile/{PROFILE}", {"paris_max_discount_percent_manager": MAX_DISC + 10,
                                   "paris_limit_change_reason": "TEST U18d the screen user gets the manager discount cap"})
    reason = "TEST U18d long-time customer, last piece in her size"
    try:
        pg.reload()
        pg.wait_for_function(f"() => window.parisPOS && window.parisPOS.state.boot && window.parisPOS.state.boot.profile.max_discount_percent_for_me > {MAX_DISC}",
                             timeout=60000)
        new_sale_ready(pg)
        sku = pick_variant("TEST-M09", USED, need=1)
        scan(pg, BARCODE[sku])
        pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
        pg.click(f"#pp-cart .pp-line[data-item='{sku}']")
        disc = MAX_DISC + 5
        numpad(pg, "disc", disc)
        pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}'][data-disc='{disc}']", timeout=T)
        pg.click("#pp-pay-btn")
        pg.wait_for_selector("#pp-pay.open", timeout=T)
        box = pg.is_visible("#pp-disc-reason")
        pg.click("#pp-pay-confirm")
        pg.wait_for_selector("#pp-pay-error:not(.pp-hidden)", timeout=T)
        refused = pg.get_attribute("#pp-pay-error", "data-code")
        pg.fill("#pp-disc-reason", "aaaaaaaaaa")
        pg.click("#pp-pay-confirm")
        pg.wait_for_function("() => ['REASON_QUALITY'].includes(document.querySelector('#pp-pay-error').dataset.code)", timeout=T)
        placeholder = pg.get_attribute("#pp-pay-error", "data-code")
        shot(pg, "18d_discount_reason")
        pg.fill("#pp-disc-reason", reason)
        pg.click("#pp-pay-confirm")
        pg.wait_for_selector("#pp-done.open[data-status='created']", timeout=T)
        done = pg.evaluate("() => ({...document.querySelector('#pp-done').dataset})")
        inv = done.get("invoice")
        logs = get_list("PARIS Audit Log", ["user", "reason", "event"], {"reference_name": inv or "-", "event": "exceptional_discount"})
        pg.click("#pp-done-new")
    finally:
        put(f"User/{CASHIER}", {"roles": [{"role": r} for r in CASHIER_ROLES]})
        pg.reload()
        pg.wait_for_function("() => window.parisPOS && window.parisPOS.state.boot", timeout=60000)
    R.check("U18d_manager_discount_above_the_cashier_cap_needs_a_reason", (box, refused, placeholder, bool(inv), [(x["user"], x["reason"]) for x in logs]),
            (True, "DISCOUNT_REASON_REQUIRED", "REASON_QUALITY", True, [(CASHIER, reason)]))


@step
def U18e_fast_invoice_example_line_and_invoice_discounts_two_ways(pg):
    """The «fast» invoice (design 24 Dec 2026), the design's example with this site's TEST prices: 4 % off piece A, 20 off piece B (a fixed
    amount per piece), piece C, 22 off the invoice; cash + card leave 0; the address is kept; the copy equals the saved invoice."""
    new_sale_ready(pg)
    a, b, c = (pick_variant(m, USED) for m in ("TEST-M06", "TEST-M07", "TEST-M08"))
    for sku in (a, b, c):
        scan(pg, BARCODE[sku])
        pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    pg.click(f"#pp-cart .pp-line[data-item='{a}']")
    numpad(pg, "disc", 4)
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{a}'][data-disc='4']", timeout=T)
    pg.click(f"#pp-cart .pp-line[data-item='{b}']")
    numpad(pg, "disc_amt", 20)
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{b}'][data-disc-amt='20']", timeout=T)
    pg.click("#pp-invdisc-btn")
    numpad(pg, "inv_amt", 22)
    expected = payable(round(PRICE[a] * 0.96, 2) + PRICE[b] - 20 + PRICE[c] - 22)
    pg.wait_for_selector(f"#pp-total[data-value='{expected}']", timeout=T)
    pg.click("#pp-cust-btn")
    pg.wait_for_selector("#pp-cust.open", timeout=T)
    pg.fill("#pp-cust-addr", "TEST عنوان العميل U18e")
    pg.fill("#pp-cust-new-name", "TEST UI Address " + uuid.uuid4().hex[:4])
    pg.fill("#pp-cust-new-phone", "0102" + str(int(time.time()))[-7:])
    pg.click("#pp-cust-new-use")
    pg.wait_for_selector("#pp-cust.open", state="detached", timeout=T)
    pg.click("#pp-pay-btn")
    pg.wait_for_selector("#pp-pay.open", timeout=T)
    pg.fill(".pp-pay-amt[data-mode='Cash']", str(expected - 150))
    way(pg, "TEST Card")
    pg.fill(".pp-pay-amt[data-mode='TEST Card']", "150")
    left = pg.get_attribute("#pp-pay-remaining", "data-value")
    shot(pg, "18e_fast_invoice")
    pg.click("#pp-pay-confirm")
    pg.wait_for_selector("#pp-done.open[data-status='created']", timeout=T)
    inv_name = pg.get_attribute("#pp-done", "data-invoice")
    rc = pg.evaluate("() => ({text: document.querySelector('#pp-receipt').innerText, inv: document.querySelector('#pp-receipt').dataset.invoice})")
    pg.click("#pp-done-new")
    inv = invoices({"name": inv_name}, fields=("name", "rounded_total", "grand_total", "outstanding_amount", "paris_customer_address")) if inv_name else []
    inv = inv[0] if inv else {}
    text = " ".join(rc["text"].split())
    R.check("U18e_fast_invoice_example_line_and_invoice_discounts_two_ways",
            (float(left or -1), inv.get("rounded_total") or inv.get("grand_total"), inv.get("outstanding_amount"), inv_payments(inv_name) if inv_name else None,
             inv.get("paris_customer_address"), rc["inv"] == inv_name, f"{expected:,}" in text, "خصم الفاتورة" in text, a in text),
            (0.0, float(expected), 0.0, {"Cash": float(expected - 150), "TEST Card": 150.0}, "TEST عنوان العميل U18e", True, True, True, False))


def hassal_free(p, width):
    """«حصّل»: shown, inside the width, and the element at its centre is the button itself (no bar, no dock over it)."""
    loc = p.locator("#pp-pay-btn")
    bb = loc.bounding_box() if loc.count() and loc.is_visible() else None
    if not bb:
        return "not shown"
    own = p.evaluate("""() => { const b = document.querySelector('#pp-pay-btn').getBoundingClientRect();
        const e = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
        const d = document.querySelector('#paris-nav .pn-dock'); const dr = d && d.offsetHeight ? d.getBoundingClientRect() : null;
        return {own: !!e && !!e.closest('#pp-pay-btn'), dock_below: !dr || dr.top >= b.bottom - 0.5, in_view: b.bottom <= window.innerHeight + 0.5}; }""")
    bad = [k for k, v in own.items() if not v]
    if bb["x"] < -1 or bb["x"] + bb["width"] > width + 1:
        bad.append("width")
    return bad


@step
def U18f_layout_350_390_1366_bar_does_not_cover_hassal(pg):
    """The «fast» invoice: the total and «حصّل» stay in view and the bottom bar never covers «حصّل», on a 350 px and a 390 px phone and on the
    shop computer (1366 px). The same cashier, his shift open; one piece in the cart of each phone (its own browser storage)."""
    new_sale_ready(pg)
    sku = pick_variant("TEST-M02", USED)
    scan(pg, BARCODE[sku])
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    out = {"1366": (hassal_free(pg, 1366), overflow(pg))}
    br = pg.context.browser
    for w, h in ((350, 740), (390, 844)):
        ctx = br.new_context(viewport={"width": w, "height": h}, is_mobile=True, has_touch=True, device_scale_factor=2, locale="ar-EG", timezone_id="Africa/Cairo")
        try:
            ph = ctx.new_page()
            ph.set_default_timeout(T)
            ctx.request.post(BASE + "/api/method/login", form={"usr": CASHIER, "pwd": PW})
            ph.goto(BASE + PAGE)
            ph.wait_for_selector("#pp-root[data-ready='1']", timeout=60000)
            ph.fill("#pp-search", sku)
            ph.wait_for_selector(f".pp-result[data-item='{sku}']", timeout=T)
            ph.click(f".pp-result[data-item='{sku}']")
            ph.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
            ph.fill("#pp-search", "")
            shot(ph, f"18f_phone_{w}")
            out[str(w)] = (hassal_free(ph, w), overflow(ph))
        finally:
            ctx.close()
    # the computer's cart is emptied again for the next step
    pg.click(f"#pp-cart .pp-line[data-item='{sku}']")
    pg.click(".pp-np-key[data-key='del']")
    R.check("U18f_layout_350_390_1366_bar_does_not_cover_hassal", out, {"1366": ([], 0), "350": ([], 0), "390": ([], 0)})


C128 = ("212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 "
        "223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 "
        "132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 "
        "331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 "
        "241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 "
        "131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112").split(" ")


def code128_widths(text):
    """Code 128 bar/space widths: digits in code set C (pairs; an odd last digit in set B), anything else in set B."""
    if text.isdigit():
        even = text[:len(text) - len(text) % 2]
        vals = [105] + [int(even[i:i + 2]) for i in range(0, len(even), 2)]
        if len(text) % 2:
            vals += [100, ord(text[-1]) - 32]
    else:
        vals = [104] + [ord(c) - 32 for c in text]
    vals.append(sum(v * (i or 1) for i, v in enumerate(vals)) % 103)
    vals.append(106)
    return "".join(C128[v] for v in vals)


def barcode_y4m(text, path, w=640, h=480, module=2, frames=30):
    """A still video for Chromium's fake camera: the barcode, black on white, in the middle of the frame (Y4M, 4:2:0)."""
    widths = [int(c) for c in code128_widths(text)]
    run = []
    bar = True
    for n in widths:
        run += [bar] * (n * module)
        bar = not bar
    x0 = (w - len(run)) // 2
    row = bytearray([235]) * w
    for i, b in enumerate(run):
        if b:
            row[x0 + i] = 16
    white = bytearray([235]) * w
    y = b"".join(bytes(row) if h // 3 <= r < 2 * h // 3 else bytes(white) for r in range(h))
    uv = bytes([128]) * ((w // 2) * (h // 2))
    with open(path, "wb") as f:
        f.write(f"YUV4MPEG2 W{w} H{h} F10:1 Ip A1:1 C420jpeg\n".encode())
        for _ in range(frames):
            f.write(b"FRAME\n" + y + uv + uv)
    return len(run), x0


@step
def U18g_phone_camera_scan(pg):
    """Selling from the phone (owner 26 Dec): the cashier taps the camera button by the search box and the phone's camera reads the piece's
    barcode into the invoice, the same way a scanner gun does. Chromium's fake camera shows a still barcode; the line must be the piece's, once.
    NOT TESTED here: a real phone camera, light, focus, a crumpled tag."""
    sku = pick_variant("TEST-M09", USED)
    code = BARCODE[sku]
    vid = "/tmp/paris_cam_barcode.y4m"
    # camScan draws the camera twice the window's width and reads 90 % of it: the code fills about 75 % of what is read (zxing-cpp reads this
    # frame at 330 to 380 px windows; a real phone still has to be tried)
    module = max(2, int(0.75 * 0.9 * 640 / (sum(int(c) for c in code128_widths(code)) + 20)))
    span, x0 = barcode_y4m(code, vid, module=module)
    info(f"camera barcode {code} {span}px at x={x0}")
    br = pg.context.browser.browser_type.launch(args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                                      f"--use-file-for-fake-video-capture={vid}"])
    try:
        ctx = br.new_context(viewport=PHONE, is_mobile=True, has_touch=True, device_scale_factor=2, locale="ar-EG", timezone_id="Africa/Cairo",
                             permissions=["camera"])
        ctx.add_init_script("try { localStorage.setItem('scanner_keep_open', '1'); } catch (e) {}")
        ph = ctx.new_page()
        ph.set_default_timeout(T)
        ph.on("pageerror", lambda e: print(f"INFO paris_pos_ui camera pageerror: {str(e)[:400]}", flush=True))
        r = ctx.request.post(BASE + "/api/method/login", form={"usr": CASHIER, "pwd": PW})
        info(f"camera login http {r.status}")
        ph.goto(BASE + PAGE)
        ph.wait_for_selector("#pp-root[data-ready='1']", timeout=60000)
        R.check("U18g_camera_button_fits", (overflow(ph), off_screen(ph, ["#pp-cam-btn"]),
                ph.evaluate("() => parseFloat(getComputedStyle(document.querySelector('#pp-search')).paddingLeft) > document.querySelector('#pp-cam-btn').offsetWidth")),
                (0, [], True))
        ph.click("#pp-cam-btn")
        ph.wait_for_selector(".barcode-scanner", timeout=T)
        title = ph.evaluate("() => (document.querySelector('.modal.show .modal-title') || {}).textContent || ''")
        try:
            ph.wait_for_selector(".scanner-keep-open", timeout=T)
        except Exception:  # noqa: BLE001
            pass
        english = ph.evaluate("() => [...document.querySelectorAll('.barcode-scanner, .modal.show .modal-title')].map(e => e.innerText + ' ' + [...e.querySelectorAll('[title]')].map(t => t.title).join(' ')).join(' ')")
        R.check("U18g_camera_labels_arabic", (title.strip(), [w for w in ("Scan", "Zoom", "Keep", "Flash", "Camera", "QRCode") if w in english]), ("امسح الباركود", []))
        try:
            ph.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=45000)
        except Exception:  # noqa: BLE001
            pass
        shot(ph, "18g_camera")
        page_text(ph, "U18g_camera")
        got1 = [(x["item"], x["qty"]) for x in lines(ph)]
        R.check("U18g_phone_camera_scan", got1, [(sku, 1)])
        ph.wait_for_timeout(3000)        # the same tag still in front of the camera, the window kept open: never a second piece
        R.check("U18g_same_piece_not_added_twice", [(x["item"], x["qty"]) for x in lines(ph)], [(sku, 1)])
        # printing from the phone (step 2): the customer's copy drawn as a picture at the paper's width, with writing on it
        rc = {"shop": BRANCH, "kindLabel": "فاتورة بيع", "number": "ACC-SINV-2026-00042", "invoice": "ACC-SINV-2026-00042", "total": 850,
              "lines": [{"title": "جاكيت أسود L", "qty": 1, "price": 850, "unit": 850}], "payments": [{"label": "نقدي", "amount": 850}],
              "receipt": {"width": "80"}}
        pic = ph.evaluate("(rc) => window.parisPOS.receiptPicture(rc)", rc)
        R.check("U18h_receipt_picture", (pic["width"], pic["height"] > 300, pic["dark"] > 2000), (576, True, True))
        ph.keyboard.press("Escape")
        ph.wait_for_timeout(1500)
        R.check("U18g_camera_stops", ph.evaluate("() => [...document.querySelectorAll('.barcode-scanner video')].filter(v => v.srcObject && v.srcObject.active).length"), 0)
        ctx.close()
    finally:
        br.close()


@step
def U19_close_shift(pg):
    """Blind count (owner decision D-025 #6): the closing screen asks for the counted cash first and shows no expected
    amount; after the closing it shows the expected amount and the difference, as the server recorded them."""
    shift = ST["shift"]
    start = get_doc("POS Opening Entry", shift["name"])["period_start_date"]
    end = (datetime.datetime.now() + datetime.timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    sess = call("erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices", start=start, end=end, pos_profile=PROFILE, user=CASHIER)
    paid_cash = sum(p["amount"] for p in sess["payments"] if p["mode_of_payment"] == "Cash")
    moves = sum((1 if m["direction"] == "In" else -1) * m["amount"] for m in get_list("PARIS Cash Move", ["direction", "amount"],
                                                                                         {"pos_opening_entry": shift["name"], "docstatus": 1}))
    gift = sum(e["amount"] for e in get_list("PARIS Gift Card Entry", ["amount"], {"pos_opening_entry": shift["name"], "mode_of_payment": "Cash",
                                                                                     "entry_type": ["in", ["Issue", "Top Up"]]}))
    expected = round(OPENING_CASH + paid_cash + moves + gift, 2)
    pg.click("#pp-close-btn")
    pg.wait_for_selector("#pp-close.open .pp-close-count[data-mode='Cash']", timeout=T)
    before = {"expected_element": pg.locator("#pp-close-expected-Cash").count(), "blind_note": pg.locator("#pp-close-blind").count(),
              "expected_in_text": any(x in pg.inner_text("#pp-close") for x in {f"{expected:g}", f"{expected:,.2f}".rstrip("0").rstrip("."),
                                                                                      f"{expected:,.0f}" if expected == int(expected) else "-"})}
    page_text(pg, "U19_before_count")
    pg.fill(".pp-close-count[data-mode='Cash']", str(expected - 20))
    pg.click("#pp-close-submit")
    pg.wait_for_selector("#pp-close-result[data-closing]", timeout=60000)
    name = pg.get_attribute("#pp-close-result", "data-closing")
    shown = float(pg.get_attribute("#pp-close-expected-Cash", "data-value"))
    shown_diff = float(pg.get_attribute("#pp-close-diff-Cash", "data-value"))
    shot(pg, "19_closed")
    page_text(pg, "U19_closed")
    cl = get_doc("POS Closing Entry", name) if name else {}
    cash_row = next((r for r in cl.get("payment_reconciliation", []) if r["mode_of_payment"] == "Cash"), {})
    R.check("U19_close_shift_expected_and_counted",
            (before, shown, shown_diff, cl.get("docstatus"), cash_row.get("expected_amount"), cash_row.get("closing_amount"), cash_row.get("difference"),
             bool(cl.get("paris_cash_difference_je")), get_doc("POS Opening Entry", shift["name"])["status"], open_shift()),
            ({"expected_element": 0, "blind_note": 1, "expected_in_text": False}, expected, -20.0, 1, expected, expected - 20, -20.0, True, "Closed", None))


PHONE = {"width": 390, "height": 844}


def overflow(pg):
    """Horizontal overflow of the page and of the cashier screen, in CSS pixels (0 = none)."""
    return pg.evaluate("""() => { const r = document.querySelector('#pp-root'); const w = window.innerWidth;
        return Math.max(0, document.documentElement.scrollWidth - w, r ? r.scrollWidth - r.clientWidth : 0); }""")


def off_screen(pg, sels):
    """The selectors whose element, scrolled into view, is hidden or sticks out of the phone's width (empty = all fit)."""
    bad = []
    for sel in sels:
        loc = pg.locator(sel).first
        try:
            loc.scroll_into_view_if_needed(timeout=5000)
            bb = loc.bounding_box()
        except Exception:  # noqa: BLE001
            bb = None
        if not bb or not loc.is_visible() or bb["x"] < -1 or bb["x"] + bb["width"] > PHONE["width"] + 1 or bb["width"] < 20:
            bad.append(sel)
    return bad


def phone_sell(pg, sku, cash, fit=None):
    """On the phone the cashier finds the piece with the search box (no scanner) and pays cash. `fit` collects the payment
    dialog's controls that do not fit the phone's width."""
    pg.fill("#pp-search", sku)
    pg.wait_for_selector(f".pp-result[data-item='{sku}']", timeout=T)
    pg.click(f".pp-result[data-item='{sku}']")
    pg.wait_for_selector(f"#pp-cart .pp-line[data-item='{sku}']", timeout=T)
    pg.fill("#pp-search", "")
    pg.click("#pp-pay-btn")
    pg.wait_for_selector("#pp-pay.open", timeout=T)
    if fit is not None:
        shot(pg, "20_phone_pay")
        fit.extend(off_screen(pg, [".pp-pay-amt[data-mode='Cash']", "#pp-pay-confirm"]))
        fit.append(overflow(pg))
    pg.fill(".pp-pay-amt[data-mode='Cash']", str(cash))
    pg.click("#pp-pay-confirm")


@step
def U20_phone_size_sell_offline_sync_close(pg):
    """OPS-1: the same cashier on a phone-size screen (390x844, touch): nothing sticks out sideways, the main buttons fit,
    one sale online, one sale with the internet off that syncs once when it comes back (stock down by one each), and the
    shift closes. Separate checks so each gap is named."""
    br = pg.context.browser
    ctx = br.new_context(viewport=PHONE, is_mobile=True, has_touch=True, device_scale_factor=2, locale="ar-EG", timezone_id="Africa/Cairo")
    ctx.add_init_script("window.print = () => {};")
    ph = ctx.new_page()
    ph.set_default_timeout(T)
    ph.on("pageerror", lambda e: print(f"INFO paris_pos_ui phone pageerror: {str(e)[:400]}", flush=True))
    try:
        r = ctx.request.post(BASE + "/api/method/login", form={"usr": CASHIER, "pwd": PW})
        info(f"phone login http {r.status}")
        ph.goto(BASE + PAGE)
        ph.wait_for_selector("#pp-root[data-ready='1']", timeout=60000)
        ph.wait_for_selector("#pp-shift-open.open", timeout=T)
        shot(ph, "20_phone_open")
        R.check("U20a_phone_shift_dialog_fits", (overflow(ph), off_screen(ph, ["#pp-open-cash", "#pp-open-btn"])), (0, []))
        ph.fill("#pp-open-cash", "300")
        ph.click("#pp-open-btn")
        ph.wait_for_selector("#pp-shift-open.open", state="detached", timeout=T)
        ph.wait_for_selector("#pp-shift-name[data-shift]", timeout=T)
        shot(ph, "20_phone_main")
        page_text(ph, "U20_phone_main")
        key = ["#pp-search", "#pp-cust-btn", "#pp-pay-btn", "#pp-more-btn", "#pp-net"]
        main_fit = off_screen(ph, key)
        more(ph)                       # the «fast» invoice (24 Dec): on a phone these sit in «المزيد», one tap away; each must fit there
        more_fit = off_screen(ph, ["#pp-sync-btn", "#pp-return-btn", "#pp-cash-btn", "#pp-close-btn", "#pp-exchange-btn", "#pp-reprint-btn"])
        ph.click("#pp-more-btn")
        R.check("U20b_phone_main_screen_fits", (overflow(ph), main_fit, more_fit), (0, [], []))
        # one sale online
        s1 = pick_variant("TEST-M07", USED)
        b1 = onhand(s1, BRANCH)
        pay_fit = []
        phone_sell(ph, s1, PRICE[s1], fit=pay_fit)
        ph.wait_for_selector("#pp-done.open[data-status='created']", timeout=T)
        pay_fit.extend(off_screen(ph, ["#pp-done-new"]))
        inv1 = ph.get_attribute("#pp-done", "data-invoice")
        ph.click("#pp-done-new")
        R.check("U20c_phone_online_sale", ((invoices({"name": inv1}) or [{}])[0].get("docstatus"), b1 - onhand(s1, BRANCH), overflow(ph), pay_fit),
                (1, 1, 0, [0]))
        # one sale with the internet off, then back online
        s2 = pick_variant("TEST-M07", USED)
        b2 = onhand(s2, BRANCH)
        try:
            ph.wait_for_function("() => !!(navigator.serviceWorker && navigator.serviceWorker.controller)", timeout=30000)
        except Exception:  # noqa: BLE001
            pass
        ctx.set_offline(True)
        ph.wait_for_selector("#pp-net[data-online='0']", timeout=T)
        u = ph.evaluate("() => window.parisPOS.activeCart().uuid")
        phone_sell(ph, s2, PRICE[s2])
        ph.wait_for_selector("#pp-done.open[data-status='queued']", timeout=T)
        queued_on_server = len(invoices({"paris_client_uuid": u}))
        ph.click("#pp-done-new")
        shot(ph, "20_phone_offline")
        ctx.set_offline(False)
        ph.wait_for_selector("#pp-net[data-online='1']", timeout=60000)
        ph.wait_for_function("(u) => window.parisPOS.state.queue.some(x => x.client_uuid === u && x.status === 'synced')",
                             arg=u, timeout=60000, polling=1000)
        ph.evaluate("(u) => window.parisPOS.markPendingForRetry(u)", u)
        more(ph)
        ph.click("#pp-sync-btn")
        ph.wait_for_function("(u) => window.parisPOS.state.queue.some(x => x.client_uuid === u && x.status === 'synced' && x.attempts >= 2)",
                             arg=u, timeout=60000, polling=1000)
        sync_fit = off_screen(ph, ["#pp-sync-close"]) if ph.locator("#pp-sync-close").count() else []
        shot(ph, "20_phone_synced")
        if ph.locator("#pp-sync-close").count():
            ph.click("#pp-sync-close")
        rows = invoices({"paris_client_uuid": u})
        R.check("U20d_phone_offline_sale_syncs_once",
                (queued_on_server, [(r["docstatus"], r["grand_total"]) for r in rows], b2 - onhand(s2, BRANCH), sync_fit),
                (0, [(1, float(PRICE[s2]))], 1, []))
        # close the phone shift (blind count, the exact expected cash)
        sh = open_shift()
        start = get_doc("POS Opening Entry", sh["name"])["period_start_date"]
        end = (datetime.datetime.now() + datetime.timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        sess = call("erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices", start=start, end=end, pos_profile=PROFILE, user=CASHIER)
        expected = round(300 + sum(p["amount"] for p in sess["payments"] if p["mode_of_payment"] == "Cash"), 2)
        more(ph)
        ph.click("#pp-close-btn")
        ph.wait_for_selector("#pp-close.open .pp-close-count[data-mode='Cash']", timeout=T)
        close_fit = off_screen(ph, [".pp-close-count[data-mode='Cash']", "#pp-close-submit"])
        ph.fill(".pp-close-count[data-mode='Cash']", f"{expected:g}")
        ph.click("#pp-close-submit")
        ph.wait_for_selector("#pp-close-result[data-closing]", timeout=60000)
        name = ph.get_attribute("#pp-close-result", "data-closing")
        shot(ph, "20_phone_closed")
        cl = get_doc("POS Closing Entry", name) if name else {}
        row = next((x for x in cl.get("payment_reconciliation", []) if x["mode_of_payment"] == "Cash"), {})
        R.check("U20e_phone_close_shift", (close_fit, cl.get("docstatus"), row.get("expected_amount"), row.get("difference"), open_shift()),
                ([], 1, expected, 0.0, None))
    finally:
        try:
            ctx.set_offline(False)
            ctx.close()
        except Exception:  # noqa: BLE001
            pass


def main():
    info(f"setup: {ensure_paris_pos(PROFILE, BRANCH, CASHIER, PW)} company {COMPANY}")
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1366, "height": 768}, locale="ar-EG", timezone_id="Africa/Cairo")
        ctx.add_init_script("window.__pp_print_calls = 0; window.print = () => { window.__pp_print_calls++; };")
        pg = ctx.new_page()
        pg.set_default_timeout(T)
        pg.on("console", lambda m: print(f"INFO paris_pos_ui console {m.type}: {m.text[:300]}", flush=True) if m.type in ("error", "warning") else None)
        pg.on("pageerror", lambda e: print(f"INFO paris_pos_ui pageerror: {str(e)[:400]}", flush=True))

        def on_resp(r):
            if r.status >= 400 and "/api/" in r.url:
                body = ""
                try:
                    body = r.text()[:400]
                except Exception:  # noqa: BLE001
                    pass
                print(f"INFO paris_pos_ui http {r.status} {r.request.method} {r.url.replace(BASE, '')[:120]} -> {' '.join(body.split())[:300]}", flush=True)
        pg.on("response", on_resp)
        for fn in STEPS:
            t0 = time.time()
            try:
                fn(pg)
            except Exception as e:  # noqa: BLE001
                print(traceback.format_exc()[-1200:], flush=True)
                shot(pg, f"fail_{fn.__name__}")
                page_text(pg, f"{fn.__name__}_failed")
                R.check(fn.__name__, f"exception: {type(e).__name__}: {str(e)[:300]}", "no exception")
                if pg.context and fn.__name__.startswith(("U17", "U18")):
                    pg.context.set_offline(False)
                # leave the screen as the next step expects it: no dialog open (the failure itself is already recorded)
                try:
                    pg.evaluate("() => document.querySelectorAll('#pp-root .pp-modal').forEach(m => m.id !== 'pp-shift-open' && m.remove())")
                except Exception:  # noqa: BLE001
                    pass
            info(f"{fn.__name__} took {time.time() - t0:.1f}s")
        b.close()
    R.summary = {"profile": PROFILE, "branch": BRANCH, "cashier": CASHIER, "state": {k: v for k, v in ST.items() if isinstance(v, (str, int, float))}}
    print("INFO paris_pos_ui state " + json.dumps(R.summary["state"], ensure_ascii=False), flush=True)
    R.finish("paris_pos_ui.json")


if __name__ == "__main__":
    main()
