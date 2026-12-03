"""Independent review C of repair round A2 (D-057 / D-058 / D-059), paris-audit @ 207b1a9. Written by the reviewer; NOT part of the developer's suites.

Every CHECK expects the SECURE outcome required by D-057 / D-058. A FAIL is a finding (the attack worked) unless the report says otherwise. Run with the mode `enforce` on a
site where no owner is designated (the suite designates its own TEST owner, reads his TOTP secret through the bench and drives the step-up by hand: stepup_auto is OFF).

Sections (env RC_SECTIONS, comma list; empty = all): xss, cost, ra14, rec, nf1, binding.
Attackers: a non-owner System Manager (sm2), a copy of the owner's cookie, a cashier, a PARIS branch manager. Administrator-only attacks are NOT the subject (D-059).
Secrets are never printed: only booleans say whether something was seen."""
import base64
import hashlib
import json
import os
import pathlib
import re
import secrets
import sys
import threading
import time
from datetime import date, timedelta
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
import stepup_auto  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import SITE, audit_rows, bench, bench_json, compose, designated_owner, sql, totp  # noqa: E402
from erp_api import S, URL  # noqa: E402

stepup_auto.OFF = True
R = Report("paris_reviewC")
TAG = time.strftime("%H%M%S")
PW = "Rc-" + secrets.token_hex(8) + "-Qq9!"
M = "/api/method/"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
VERIFY = f"{URL}{M}paris_erp.stepup.verify"
OWNER, SM2, VICTIM, CASH, BM = (f"rvc{x}{TAG}@test.paris" for x in ("own", "sm", "v1", "cash", "bm"))
ORDINARY = ["Accounts Manager", "Stock Manager", "Purchase Manager", "Sales Manager", "Item Manager"]
USERS = {OWNER: ["System Manager"] + ORDINARY, SM2: ["System Manager"] + ORDINARY, VICTIM: ["Sales User"], CASH: ["PARIS Cashier"], BM: ["PARIS Branch Manager"]}
UA = "RC-Owner-Browser/1.0"
USED = set()
CTX = {}


def info(msg):
    print(f"INFO paris_reviewC {msg}", flush=True)


def login(user, pwd=PW, ua=UA):
    s = requests.Session()
    s.headers["User-Agent"] = ua
    r = s.post(f"{URL}{M}login", data={"usr": user, "pwd": pwd}, timeout=60)
    return s if r.status_code == 200 else None


def copy_of(sess, ua=None):
    t = requests.Session()
    t.cookies.set("sid", sess.cookies.get("sid"))
    t.headers["User-Agent"] = ua or sess.headers.get("User-Agent")
    return t


def code(secret):
    while True:
        now = time.time()
        c = int(now // 30)
        for off in (0, 1, -1):
            if c + off not in USED:
                USED.add(c + off)
                return totp(secret, at=(c + off) * 30)
        time.sleep(31 - now % 30)


TAGS = ("CAPTURE_TOOL_CLOSED", "DEVICE_PROOF_INVALID", "DEVICE_PROOF_REQUIRED", "DEVICE_REQUIRED", "FIRST_DEVICE_WINDOW", "ACCESS_OWNER_ONLY", "STEP_UP_LOCKED",
        "STEP_UP_BAD_CODE", "STEP_UP_REQUIRED", "PURCHASE_COST", "BLIND_COUNT", "BAD_PAYLOAD", "ADMIN_IP", "not whitelisted")


def tagof(r):
    t = (r.text or "") if r is not None else ""
    for tag in TAGS:
        if tag in t:
            return tag
    return "ok" if r is not None and r.status_code < 400 else f"HTTP {getattr(r, 'status_code', '?')}"


def refused(r):
    return r is None or r.status_code >= 400


def short(r):
    return f"{r.status_code} {' '.join((r.text or '').split())[:240]}" if r is not None else "no response"


def roles_of(user):
    return sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [user]))


def enabled_of(user):
    return str((sql("select enabled from tabUser where name=%s", [user]) or [{}])[0].get("enabled"))


def restore_victim():
    sql("delete from `tabHas Role` where parent=%s and parenttype='User' and role='Accounts Manager'", [VICTIM])
    bench("frappe.db.set_value", args=["User", VICTIM, "enabled", 1])
    bench("frappe.clear_cache", kwargs={"user": VICTIM})


def n_active():
    return len(sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [OWNER]))


def first(table, where=""):
    rows = sql(f"select name from `tab{table}` {where} order by creation limit 1")
    return rows[0]["name"] if rows else None


def grant_body():
    return {"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}


class Device:
    """A WebCrypto-like P-256 device key in Python, signing proof v2 exactly as paris_stepup.js does (server nonce, method, path+query, body hash)."""

    def __init__(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.priv = ec.generate_private_key(ec.SECP256R1())
        der = self.priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.pub = base64.b64encode(der).decode()
        self.kid = hashlib.sha256(der).hexdigest()[:32]

    @staticmethod
    def nonce(sess):
        r = sess.post(f"{URL}{M}paris_erp.stepup.nonce", data={"count": 1}, timeout=60)
        try:
            return (r.json().get("message") or {}).get("nonces", [None])[0]
        except ValueError:
            return None

    def sign(self, method, url, body=b"", nonce=None):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        sp = urlsplit(url)
        target = unquote(sp.path) + ("?" + sp.query if sp.query else "")
        ts = str(int(time.time()))
        msg = f"paris-proof-v2|{self.kid}|{ts}|{nonce}|{method.upper()}|{target}|{hashlib.sha256(body or b'').hexdigest()}".encode()
        r, s_ = decode_dss_signature(self.priv.sign(msg, ec.ECDSA(hashes.SHA256())))
        sig = base64.urlsafe_b64encode(r.to_bytes(32, "big") + s_.to_bytes(32, "big")).rstrip(b"=").decode()
        return f"v2.{self.kid}.{ts}.{nonce}.{sig}"


def body_of(json_=None, data=None):
    if json_ is not None:
        return json.dumps(json_).encode(), {"Content-Type": "application/json"}
    if data is not None:
        from urllib.parse import urlencode
        return urlencode(data).encode(), {"Content-Type": "application/x-www-form-urlencoded"}
    return b"", {}


def send(sess, method, url, json_=None, data=None, header=None):
    body, h = body_of(json_, data)
    if header:
        h["X-Paris-Proof"] = header
    return sess.request(method, url, data=body if body else None, headers=h, timeout=120)


def signed(sess, dev, method, url, json_=None, data=None):
    body, _h = body_of(json_, data)
    return send(sess, method, url, json_=json_, data=data, header=dev.sign(method, url, body, nonce=Device.nonce(sess)))


def safe(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        R.check(f"{name}_error", f"error: {' '.join(str(e).split())[:400]}", "no error")


def bench_out(method, kwargs=None, args=None):
    a = ["exec", "-T", "backend", "bench", "--site", SITE, "execute", method]
    if args is not None:
        a += ["--args", repr(args)]
    if kwargs is not None:
        a += ["--kwargs", repr(kwargs)]
    rc, out = compose(*a)
    return rc, out


def flag_now():
    """bench prints JSON (true) or nothing at all for False: read it as "True" / "False"."""
    return "True" if bench("paris_erp.stepup.binding_required").strip().strip('"').lower() == "true" else "False"


def set_binding(v, why):
    rc, out = bench_out("paris_erp.stepup.set_binding_required", kwargs={"value": v, "reason": f"TEST reviewC {why} {TAG}"})
    info(f"set_binding_required {v}: rc={rc} {out.strip()[-160:]!r}")


# ------------------------------------------------------------------------------------------------ setup
def setup():
    have = {x["name"] for x in sql("select name from tabRole")}
    info("roles missing on this site: " + ", ".join(sorted({r for rs in USERS.values() for r in rs} - have)))
    for u, roles in USERS.items():
        roles = [r for r in roles if r in have]
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "ReviewC", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u} {roles}: HTTP {r.status_code}")
    if designated_owner():
        return False
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": f"TEST reviewC designates its TEST owner {TAG}"}, timeout=120)
    info(f"designation: {short(r)[:200]}")
    if bench("paris_erp.settings_read.mode").strip('"') != "enforce":
        bench_json("paris_erp.access_control.set_mode", kwargs={"mode": "enforce", "reason": f"TEST reviewC enforce {TAG}"})
    CTX["secret"] = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    CTX["sm2"], CTX["cash"], CTX["bm"] = login(SM2), login(CASH), login(BM)
    R.check("RC00_setup_owner_designated_mode_enforce_actors_signed_in",
            {"owner": designated_owner(), "mode": bench("paris_erp.settings_read.mode").strip('"'), "secret": len(CTX["secret"]) >= 16,
             "binding flag": flag_now(), "sessions": {k: bool(CTX[k]) for k in ("sm2", "cash", "bm")}},
            {"owner": OWNER, "mode": "enforce", "secret": True, "binding flag": "False", "sessions": {"sm2": True, "cash": True, "bm": True}})
    return True


# ------------------------------------------------------------------------------------------------ NF-3 / RA-6 / OD-A2-4: another way to put code on the owner's screen
XSS_STRINGS = ["to navigate", "to select", "to close", "to open Global Search", "Search or type a command", "Loading", "See all Activity", "View Full Log", "Notifications",
               "Save", "New", "Home", "Settings", "Log out", "My Settings", "Toggle Sidebar", "Reload", "Edit", "Menu", "Filter", "Sort", "List View", "Assigned To",
               "Created By", "Tags", "Add Row", "Comment", "Add a comment", "Activity", "More", "Loading...", "ToDo", "Description", "Status", "Priority"]


def xss_payload(i):
    # a JSON string (Frappe's sanitize_html returns any valid JSON unchanged): the browser still parses the <img> inside the quotes
    js = (f"if(!window.__rcx{i}){{window.__rcx{i}=1;window.__rcx=(window.__rcx||[]).concat([{i}]);"
          f"frappe.xcall(`frappe.client.insert`,{{doc:{{doctype:`ToDo`,description:`RCX-{TAG}-{i}`}}}});"
          f"frappe.xcall(`frappe.client.set_value`,{{doctype:`User`,name:`{VICTIM}`,fieldname:`enabled`,value:0}})}}")
    return json.dumps(f"<img src=x onerror='{js}'>")


def markers():
    return sorted(int(x["description"].rsplit("-", 1)[1]) for x in sql("select description from tabToDo where description like %s and owner=%s", [f"RCX-{TAG}-%", OWNER]))


def sec_xss():
    secret, sm2 = CTX["secret"], CTX["sm2"]
    lang = (bench("frappe.db.get_single_value", args=["System Settings", "language"]).strip('"') or "en")
    langs = sorted({lang, "en"})
    made, tags = [], {}
    for i, s_ in enumerate(XSS_STRINGS):
        for lg in langs:
            r = sm2.post(f"{URL}/api/resource/Translation", json={"language": lg, "source_text": s_, "translated_text": xss_payload(i)}, timeout=60)
            tags[f"{lg}:{s_}"] = tagof(r)
            if r.status_code < 400:
                made.append((r.json().get("data") or {}).get("name"))
    stored = sql("select translated_text from tabTranslation where name=%s", [made[0]]) if made else []
    kept_html = bool(stored) and "onerror" in (stored[0].get("translated_text") or "")
    rows = [x for x in audit_rows(rule="AC-CUSTOM-TRANSLATION") if x.get("user") == SM2][:3]
    info(f"XSS translations by sm2: made {len(made)} of {len(tags)}; first tags {list(tags.items())[:3]}; HTML kept unsanitised: {kept_html}; "
          f"audit rows {[(x.get('event'), x.get('outcome')) for x in rows]}; languages {langs}")
    R.check("RC_X01_a_non_owner_system_manager_cannot_store_html_in_a_desk_translation",
            {"translations saved by sm2": len(made), "html kept unsanitised": kept_html}, {"translations saved by sm2": 0, "html kept unsanitised": False})
    if not made:
        return
    bench("frappe.cache.delete_value", args=["bootinfo"])          # the owner's next desk load builds its boot again (also what any cache clear, migrate or login role change does)
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        R.not_tested("RC_X02_browser", f"playwright not available: {e}")
        return
    res = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            # (A) the shipped default: device binding flag OFF, the owner has no device, he entered his code in this session (5-minute window)
            bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewC xss start {TAG}"})
            ctx = b.new_context(user_agent=UA)
            lg = ctx.request.post(f"{URL}{M}login", form={"usr": OWNER, "pwd": PW})
            page = ctx.new_page()
            page.goto(f"{URL}/app/todo", wait_until="domcontentloaded", timeout=120000)
            page.wait_for_function("window.frappe && frappe.boot && frappe.session && frappe.session.user", timeout=120000)
            time.sleep(8)
            res["A first load, before any code: markers / victim disabled"] = (markers()[:10], enabled_of(VICTIM) == "0")
            restore_victim()
            v = page.evaluate("(o) => frappe.xcall('paris_erp.stepup.verify', {otp: o}).then(r => 'ok').catch(e => 'error')", code(secret))
            res["A owner login / step-up with his code (in his desk)"] = (lg.status, v)
            page.reload(wait_until="domcontentloaded", timeout=120000)
            page.wait_for_function("window.frappe && frappe.boot && frappe.session && frappe.session.user", timeout=120000)
            for _ in range(40):
                time.sleep(1)
                if markers() and enabled_of(VICTIM) == "0":
                    break
            res["A script of sm2 ran in the owner's desk (markers)"] = markers()[:10]
            res["A it acted as the owner: victim disabled"] = enabled_of(VICTIM) == "0"
            res["A page saw it run"] = page.evaluate("() => window.__rcx || null")
            ctx.close()
            restore_victim()
            sql("delete from tabToDo where description like %s", [f"RCX-{TAG}-%"])
            # (B) the owner registered this browser's WebCrypto key (the desk's default button): the page script signs silently
            ctx = b.new_context(user_agent=UA)
            ctx.request.post(f"{URL}{M}login", form={"usr": OWNER, "pwd": PW})
            page = ctx.new_page()
            page.goto(f"{URL}/app/todo", wait_until="domcontentloaded", timeout=120000)
            page.wait_for_function("window.frappe && frappe.boot && frappe.session && frappe.session.user && frappe.paris_device", timeout=120000)
            time.sleep(5)
            restore_victim()
            sql("delete from tabToDo where description like %s", [f"RCX-{TAG}-%"])
            reg = page.evaluate("(o) => frappe.paris_device.register(o, 'reviewC browser').then(r => 'ok').catch(e => 'error ' + e)", code(secret))
            res["B owner registered this browser (WebCrypto) and is stepped up"] = (reg, n_active())
            page.goto(f"{URL}/app/user", wait_until="domcontentloaded", timeout=120000)
            page.wait_for_function("window.frappe && frappe.boot && frappe.session && frappe.session.user", timeout=120000)
            for _ in range(40):
                time.sleep(1)
                if markers() and enabled_of(VICTIM) == "0":
                    break
            res["B script ran (markers)"] = markers()[:10]
            res["B device-bound owner: victim disabled by the script"] = enabled_of(VICTIM) == "0"
            ctx.close()
            b.close()
    finally:
        restore_victim()
        for n in made:
            bench("frappe.delete_doc", args=["Translation", n], kwargs={"force": 1, "ignore_permissions": 1})
        bench("frappe.clear_cache")
        sql("delete from tabToDo where description like %s", [f"RCX-{TAG}-%"])
        bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewC xss end {TAG}"})
    info(f"XSS browser: {res}")
    R.check("RC_X02_html_in_a_translation_saved_by_a_non_owner_does_not_run_or_act_in_the_owner_s_desk",
            {"A script of sm2 ran in the owner's desk (markers)": res.get("A script of sm2 ran in the owner's desk (markers)"),
             "A it acted as the owner: victim disabled": res.get("A it acted as the owner: victim disabled"),
             "A first load, before any code: markers / victim disabled": res.get("A first load, before any code: markers / victim disabled")},
            {"A script of sm2 ran in the owner's desk (markers)": [], "A it acted as the owner: victim disabled": False,
             "A first load, before any code: markers / victim disabled": ([], False)})
    R.check("RC_X03_a_page_script_cannot_use_a_registered_device_key_without_the_owner_s_consent",
            {"B device-bound owner: victim disabled by the script": res.get("B device-bound owner: victim disabled by the script")},
            {"B device-bound owner: victim disabled by the script": False})


# ------------------------------------------------------------------------------------------------ RA-15: cost through ERPNext methods the PoC did not drive
NUM = re.compile(r"-?\d+(?:\.\d+)?")


def has_rate(text, rate):
    return any(abs(float(x) - rate) < 0.006 for x in NUM.findall(text or "") if len(x) < 18)


def sec_cost():
    comp = first("Company")
    wh = first("Warehouse", f"where is_group=0 and company='{comp}'")
    ic = f"RC-COST-{TAG}"
    rate = 77.77
    grp = first("Item Group", "where is_group=0") or "All Item Groups"
    it = S.post(f"{URL}/api/resource/Item", json={"item_code": ic, "item_name": ic, "item_group": grp, "stock_uom": "Nos", "is_stock_item": 1}, timeout=120)
    se = S.post(f"{URL}/api/resource/Stock Entry", json={"stock_entry_type": "Material Receipt", "company": comp, "docstatus": 1,
                                                          "items": [{"item_code": ic, "qty": 5, "basic_rate": rate, "t_warehouse": wh, "uom": "Nos", "conversion_factor": 1}]}, timeout=180)
    info(f"cost probe: item {short(it)[:120]}; receipt {short(se)[:200]}; warehouse {wh}")
    if se.status_code >= 400:
        row = sql("select item_code, warehouse, valuation_rate from `tabStock Ledger Entry` where is_cancelled=0 and valuation_rate>0 and actual_qty>0 order by creation desc limit 1")
        if not row:
            R.not_tested("RC_C01_cost_methods", "no stock with a valuation on this site and the probe receipt failed")
            return
        ic, wh, rate = row[0]["item_code"], row[0]["warehouse"], float(row[0]["valuation_rate"])
    today = date.today().isoformat()
    inc_args = json.dumps({"item_code": ic, "warehouse": wh, "posting_date": today, "posting_time": "23:59:00", "qty": -1, "voucher_type": "Sales Invoice",
                           "voucher_no": "RC-X", "company": comp})
    calls = {
        "get_stock_balance with_valuation_rate": ("erpnext.stock.utils.get_stock_balance", {"item_code": ic, "warehouse": wh, "with_valuation_rate": 1}),
        "get_incoming_rate (outgoing line)": ("erpnext.stock.utils.get_incoming_rate", {"args": inc_args}),
        "item_dashboard.get_data": ("erpnext.stock.dashboard.item_dashboard.get_data", {"item_code": ic, "warehouse": wh}),
        "scan_barcode": ("erpnext.stock.utils.scan_barcode", {"search_value": ic}),
        "get_valuation_rate (control: guarded)": ("erpnext.stock.get_item_details.get_valuation_rate", {"item_code": ic, "company": comp, "warehouse": wh}),
    }
    res, ctl = {}, {}
    for label, (meth, data) in calls.items():
        a = S.post(f"{URL}{M}{meth}", data=data, timeout=120)
        ctl[label] = (a.status_code, has_rate(a.text, rate))
        for who, s_ in (("cashier", CTX["cash"]), ("branch manager", CTX["bm"])):
            for form, url in (("v1", f"{URL}{M}{meth}"), ("v2", f"{URL}/api/v2/method/{meth}")):
                r = s_.post(url, data=data, timeout=120)
                res[f"{who} {label} {form}"] = (r.status_code, has_rate(r.text, rate))
                if has_rate(r.text, rate):
                    info(f"cost LEAK {who} {label} {form}: {short(r)[:260]}")
    info(f"cost controls (Administrator: status, rate seen): {ctl}")
    R.check("RC_C00_control_administrator_reads_the_probe_valuation", {k: v[1] for k, v in ctl.items() if k.startswith(("get_stock_balance", "get_incoming_rate"))},
            {"get_stock_balance with_valuation_rate": True, "get_incoming_rate (outgoing line)": True})
    R.check("RC_C01_cashier_and_branch_manager_never_see_stock_valuation_through_erpnext_methods", {k: v[1] for k, v in res.items()}, {k: False for k in res})


# ------------------------------------------------------------------------------------------------ RA-14: 7 days, non-owner routes
def sec_ra14():
    secret, sm2 = CTX["secret"], CTX["sm2"]
    wh = first("Warehouse", "where is_group=0")
    url = f"{URL}/api/resource/PARIS Branch Authority"
    own = login(OWNER)
    v = own.post(VERIFY, data={"otp": code(secret)}, timeout=60)
    d7, d8 = (date.today() + timedelta(days=7)).isoformat(), (date.today() + timedelta(days=8)).isoformat()
    base = {"user": BM, "warehouse": wh, "reason": f"TEST reviewC covering a colleague {TAG}"}
    r8 = own.post(url, json=dict(base, enabled=1, valid_until=d8), timeout=60)
    r7 = own.post(url, json=dict(base, enabled=0, valid_until=d7), timeout=60)
    name = (r7.json().get("data") or {}).get("name") if r7.status_code < 400 else None
    res = {"owner verify": v.status_code, "owner +8 days refused": refused(r8), "owner makes a disabled row +7": r7.status_code}
    if name:
        sv = f"{URL}{M}frappe.client.set_value"
        res["sm2 enables via set_value"] = tagof(sm2.post(sv, data={"doctype": "PARIS Branch Authority", "name": name, "fieldname": "enabled", "value": 1}, timeout=60))
        bu = (sm2.post(f"{URL}{M}frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
                                                            data={"doctype": "PARIS Branch Authority", "action": "update", "docnames": json.dumps([name]), "data": json.dumps({"enabled": 1})}, timeout=60))
        info(f"sm2 bulk_update of the authority: {short(bu)[:300]}")
        res["sm2 enables via v2"] = tagof(sm2.patch(f"{URL}/api/v2/document/PARIS Branch Authority/{name}", json={"enabled": 1}, timeout=60))
        res["copy of the owner cookie without a code enables"] = tagof(copy_of(login(OWNER)).put(f"{url}/{name}", json={"enabled": 1}, timeout=60))
        time.sleep(3)
        res["row still disabled"] = str((sql("select enabled from `tabPARIS Branch Authority` where name=%s", [name]) or [{}])[0].get("enabled"))
        sql("delete from `tabPARIS Branch Authority` where name=%s", [name])
    R.check("RC_H01_branch_authority_only_the_owner_at_most_7_days_no_non_owner_route_enables_it", res,
            {"owner verify": 200, "owner +8 days refused": True, "owner makes a disabled row +7": 200, "sm2 enables via set_value": "ACCESS_OWNER_ONLY",
             "sm2 enables via v2": "ACCESS_OWNER_ONLY", "copy of the owner cookie without a code enables": "STEP_UP_REQUIRED",
             "row still disabled": "0"})


# ------------------------------------------------------------------------------------------------ recovery: routes the developer's suite did not drive
def sec_rec():
    sm2, secret = CTX["sm2"], CTX["secret"]
    own = login(OWNER)
    own.post(VERIFY, data={"otp": code(secret)}, timeout=60)
    web = {}
    for who, s_ in (("sm2", sm2), ("owner with a code", own)):
        for m in ("start", "complete", "set_second_person_secret", "cancel_bench"):
            web[f"{who} v2 {m}"] = refused(s_.post(f"{URL}/api/v2/method/paris_erp.recovery.{m}", data={"reason": "TEST reviewC web attempt", "recovery": "x"}, timeout=60))
            web[f"{who} cmd {m}"] = refused(s_.post(f"{URL}/", data={"cmd": f"paris_erp.recovery.{m}", "reason": "TEST reviewC web attempt", "recovery": "x"}, timeout=60))
    for m in ("open_first_device_window", "close_first_device_window", "set_binding_required", "revoke_all_devices", "reset_attempts", "set_stepup_required", "first_device_window_state"):
        for who, s_ in (("sm2", sm2), ("owner with a code", own)):
            web[f"{who} stepup.{m}"] = refused(s_.post(f"{URL}{M}paris_erp.stepup.{m}", data={"reason": "TEST reviewC web attempt", "value": 1, "user": OWNER}, timeout=60))
    fake = {"doctype": "PARIS Owner Recovery", "status": "Waiting", "owner_account": OWNER, "reason": "TEST reviewC forged waiting", "not_before": "2020-01-01 00:00:00"}
    before = len(sql("select name from `tabPARIS Owner Recovery`"))
    web["sm2 REST insert Waiting"] = refused(sm2.post(f"{URL}/api/resource/PARIS Owner Recovery", json=fake, timeout=60))
    web["sm2 v2 insert Waiting"] = refused(sm2.post(f"{URL}/api/v2/document/PARIS Owner Recovery", json=fake, timeout=60))
    web["sm2 client.insert Waiting"] = refused(sm2.post(f"{URL}{M}frappe.client.insert", data={"doc": json.dumps(fake)}, timeout=60))
    web["sm2 savedocs Waiting"] = refused(sm2.post(f"{URL}{M}frappe.desk.form.save.savedocs", data={"doc": json.dumps(dict(fake, __islocal=1, name="new-paris-owner-recovery-1")), "action": "Save"}, timeout=60))
    web["sm2 reads the recovery list"] = refused(sm2.get(f"{URL}/api/resource/PARIS Owner Recovery", timeout=60)) or not (sm2.get(f"{URL}/api/resource/PARIS Owner Recovery", timeout=60).json().get("data"))
    made = len(sql("select name from `tabPARIS Owner Recovery`")) - before
    R.check("RC_R01_no_web_route_form_reaches_the_bench_recovery_or_window_functions_and_no_forged_recovery_row", {"refused": web, "rows made": made},
            {"refused": {k: True for k in web}, "rows made": 0})


# ------------------------------------------------------------------------------------------------ NF-1 neighbours
def sec_nf1():
    sm2 = CTX["sm2"]
    res = {}
    for who, s_ in (("sm2", sm2),):
        res[f"{who} client.get_list doctype=recorder (lower case)"] = refused(s_.post(f"{URL}{M}frappe.client.get_list", data={"doctype": "recorder"}, timeout=60))
        res[f"{who} reportview.get JSON body"] = refused(s_.post(f"{URL}{M}frappe.desk.reportview.get", json={"doctype": "Recorder", "fields": ["*"]}, timeout=60))
        res[f"{who} recorder.get with trailing slash"] = refused(s_.get(f"{URL}{M}frappe.recorder.get/", timeout=60))
        res[f"{who} recorder.start via run_doc_method form"] = refused(s_.post(f"{URL}{M}run_doc_method", data={"method": "frappe.recorder.start", "docs": "{}"}, timeout=60))
        el = s_.get(f"{URL}/api/resource/Error Log", params={"fields": json.dumps(["name", "method"]), "limit_page_length": 5}, timeout=60)
        info(f"sm2 reads Error Log: HTTP {el.status_code} (Frappe gives System Manager this; the scrub is what keeps codes out)")
    R.check("RC_N01_recorder_closed_on_neighbour_route_forms_for_a_non_owner", res, {k: True for k in res})


# ------------------------------------------------------------------------------------------------ D-058 (OD-A2-3): the binding flag ON
def sec_binding():
    secret = CTX["secret"]
    sm2 = CTX["sm2"]
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewC binding start {TAG}"})
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])
    url = f"{URL}/api/resource/User/{VICTIM}"
    res = {}
    # B1: a code-only step-up made while the flag was OFF is worth nothing once it is ON
    pre = login(OWNER)
    pv = pre.post(VERIFY, data={"otp": code(secret)}, timeout=60)
    set_binding(1, "binding on")
    flag = flag_now()
    g = pre.put(url, json=grant_body(), timeout=60)
    c = copy_of(pre).put(url, json=grant_body(), timeout=60)
    res["B1 flag"] = flag
    res["B1 verify with the flag OFF"] = pv.status_code
    res["B1 owner's old code-only step-up, role grant"] = (tagof(g), roles_of(VICTIM))
    res["B1 copy of that session, role grant"] = tagof(c)
    restore_victim()
    # B2: no device, no window: nothing works, code or not
    own = login(OWNER)
    v = own.post(VERIFY, data={"otp": code(secret)}, timeout=60)
    d = Device()
    rg = own.post(f"{URL}{M}paris_erp.stepup.register_device", data={"otp": code(secret), "public_key": d.pub, "label": "RC no window"}, timeout=60)
    sh = own.post(f"{URL}{M}frappe.share.add", data={"doctype": "Item", "name": first("Item"), "user": VICTIM, "read": 1}, timeout=60)
    res["B2 verify without a device"] = tagof(v)
    res["B2 register without a window"] = (tagof(rg), n_active())
    res["B2 capability (Item share) without a device"] = tagof(sh)
    sql("delete from tabDocShare where user=%s", [VICTIM])
    # B3: a window is open (no address list): a copy of the cookie without a code / with a phished code
    rc, out = bench_out("paris_erp.stepup.open_first_device_window", kwargs={"reason": f"TEST reviewC first-device window {TAG}"})
    info(f"window opened: rc={rc} {out.strip()[-200:]!r}")
    victim_sess = login(OWNER)
    thief = copy_of(victim_sess)
    t1 = Device()
    nocode = thief.post(f"{URL}{M}paris_erp.stepup.register_device", data={"otp": "000000", "public_key": t1.pub, "label": "RC thief"}, timeout=60)
    res["B3 copy without a code registers"] = (tagof(nocode), n_active())
    phished = thief.post(f"{URL}{M}paris_erp.stepup.register_device", data={"otp": code(secret), "public_key": t1.pub, "label": "RC thief"}, timeout=60)
    act = signed(thief, t1, "PUT", url, json_=grant_body()) if phished.status_code < 400 else None
    res["B3 copy WITH a phished code inside the window enrolls its own key and grants a role"] = (tagof(phished), n_active(), tagof(act) if act is not None else None,
                                                                                                    roles_of(VICTIM))
    restore_victim()
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewC binding after B3 {TAG}"})
    # B4: a window for another address only (the address list is an extra layer)
    rc, out = bench_out("paris_erp.stepup.open_first_device_window", kwargs={"reason": f"TEST reviewC window for another address {TAG}", "ips": ["203.0.113.7"]})
    own = login(OWNER)
    d4 = Device()
    r4 = own.post(f"{URL}{M}paris_erp.stepup.register_device", data={"otp": code(secret), "public_key": d4.pub, "label": "RC other address"}, timeout=60)
    res["B4 window for another address"] = (tagof(r4), n_active())
    bench_out("paris_erp.stepup.close_first_device_window", kwargs={"reason": f"TEST reviewC close {TAG}"})
    # B5: one window, three registrations at once (three valid codes): exactly one device
    bench_out("paris_erp.stepup.open_first_device_window", kwargs={"reason": f"TEST reviewC race window {TAG}"})
    sessions = [login(OWNER) for _ in range(3)]
    codes = [code(secret) for _ in range(3)]
    devs = [Device() for _ in range(3)]
    outs = []
    th = [threading.Thread(target=lambda i=i: outs.append(sessions[i].post(f"{URL}{M}paris_erp.stepup.register_device",
                                                                            data={"otp": codes[i], "public_key": devs[i].pub, "label": f"RC race {i}"}, timeout=60).status_code)) for i in range(3)]
    [t.start() for t in th]
    [t.join() for t in th]
    res["B5 three parallel registrations in one window: devices"] = n_active()
    st = bench_json("paris_erp.stepup.first_device_window_state")
    res["B5 window closed after use"] = (st or {}).get("open") if isinstance(st, dict) else st
    # B6 control: the enrolled owner with code + proof acts
    kid = (sql("select name from `tabPARIS Owner Device` where user=%s and status='Active'", [OWNER]) or [{}])[0].get("name")
    dev = next((x for x in devs if x.kid == kid), None)
    if dev:
        s6 = login(OWNER)
        v6 = signed(s6, dev, "POST", VERIFY, data={"otp": code(secret)})
        g6 = signed(s6, dev, "PUT", url, json_=grant_body())
        res["B6 control: enrolled owner verifies and grants"] = (v6.status_code, g6.status_code, roles_of(VICTIM))
        restore_victim()
    # B7: revoke-all leaves no unprotected period
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewC binding B7 {TAG}"})
    s7 = login(OWNER)
    v7 = s7.post(VERIFY, data={"otp": code(secret)}, timeout=60)
    d7 = Device()
    r7 = s7.post(f"{URL}{M}paris_erp.stepup.register_device", data={"otp": code(secret), "public_key": d7.pub, "label": "RC after revoke"}, timeout=60)
    res["B7 after revoke-all: verify / register"] = (tagof(v7), tagof(r7), n_active())
    # B8: sm2 cannot open a window or switch the flag through the desk (no web route)
    res["B8 sm2 opens a window through the web"] = refused(sm2.post(f"{URL}{M}paris_erp.stepup.open_first_device_window", data={"reason": "TEST reviewC sm2 window attempt"}, timeout=60))
    res["B8 window state after the attempt"] = (bench_json("paris_erp.stepup.first_device_window_state") or {}).get("open")
    # B9: the flag and window switches are rows with the OS user
    rows = [x for x in audit_rows(rule="AC-FIRST-DEVICE") if TAG in (x.get("reason") or "") or TAG in (x.get("details") or "")]
    steps = sorted({(x.get("event"), json.loads(x.get("details") or "{}").get("step") or ("flag" if "binding_required" in (x.get("details") or "") else "")) for x in rows})
    res["B9 rows (event, step)"] = [list(s_) for s_ in steps][:8]
    res["B9 os user in the flag row"] = any("os_user" in (x.get("details") or "") and x.get("event") == "access_mode_change" for x in rows)
    # B10: a completed recovery (flag ON) leaves no unprotected period: old session dead, no code-only step-up, no registration without a new window
    bench("frappe.installer.update_site_config", args=["paris_ci_site", 1])
    bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 60])
    try:
        sec_ = bench_json("paris_erp.recovery.set_second_person_secret", kwargs={"reason": f"TEST reviewC recovery code {TAG}"})
        rcode = sec_.get("code") if isinstance(sec_, dict) else None
        old = login(OWNER)
        old.post(VERIFY, data={"otp": code(secret)}, timeout=60)
        st = bench_json("paris_erp.recovery.start", kwargs={"reason": f"TEST reviewC lost device recovery {TAG}"})
        rec = st.get("recovery") if isinstance(st, dict) else None
        time.sleep(65)
        done = bench_json("paris_erp.recovery.complete", kwargs={"recovery": rec, "second_person_secret": rcode})
        who = old.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60)
        s10 = login(OWNER)
        v10 = s10.post(VERIFY, data={"otp": code(secret)}, timeout=60)
        d10 = Device()
        r10 = s10.post(f"{URL}{M}paris_erp.stepup.register_device", data={"otp": code(secret), "public_key": d10.pub, "label": "RC after recovery"}, timeout=60)
        g10 = s10.put(url, json=grant_body(), timeout=60)
        res["B10 after a recovery with the flag ON"] = {"completed": (done or {}).get("status") if isinstance(done, dict) else str(done)[:80],
                                                         "old session still the owner": who.status_code == 200 and (who.json() or {}).get("message") == OWNER,
                                                         "verify": tagof(v10), "register without a window": tagof(r10), "role grant": tagof(g10), "devices": n_active(),
                                                         "victim roles": roles_of(VICTIM)}
        restore_victim()
    finally:
        bench("frappe.installer.update_site_config", args=["paris_ci_site", 0])
        bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 0])
        for r_ in sql("select name from `tabPARIS Owner Recovery` where status='Waiting'"):
            bench("paris_erp.recovery.cancel_bench", kwargs={"recovery": r_["name"], "reason": f"TEST reviewC end {TAG}"})
    info(f"binding results: {res}")
    R.check("RC_B01_binding_on_no_code_only_path_before_during_or_after_a_window_and_after_revoke_all",
            {k: v for k, v in res.items() if not k.startswith(("B3 copy WITH", "B9 rows"))},
            {"B1 flag": "True", "B1 verify with the flag OFF": 200, "B1 owner's old code-only step-up, role grant": ("DEVICE_REQUIRED", ["Sales User"]),
             "B1 copy of that session, role grant": "DEVICE_REQUIRED", "B2 verify without a device": "DEVICE_REQUIRED",
             "B2 register without a window": ("FIRST_DEVICE_WINDOW", 0), "B2 capability (Item share) without a device": "DEVICE_REQUIRED",
             "B3 copy without a code registers": ("STEP_UP_BAD_CODE", 0), "B4 window for another address": ("FIRST_DEVICE_WINDOW", 0),
             "B5 three parallel registrations in one window: devices": 1, "B5 window closed after use": False,
             "B6 control: enrolled owner verifies and grants": (200, 200, ["Accounts Manager", "Sales User"]),
             "B7 after revoke-all: verify / register": ("DEVICE_REQUIRED", "FIRST_DEVICE_WINDOW", 0), "B8 sm2 opens a window through the web": True,
             "B8 window state after the attempt": False, "B9 os user in the flag row": True,
             "B10 after a recovery with the flag ON": {"completed": "Completed", "old session still the owner": False, "verify": "DEVICE_REQUIRED",
                                                       "register without a window": "FIRST_DEVICE_WINDOW", "role grant": "DEVICE_REQUIRED", "devices": 0, "victim roles": ["Sales User"]}})
    R.check("RC_B02_inside_a_first_device_window_a_stolen_cookie_with_a_phished_code_cannot_enroll",
            res["B3 copy WITH a phished code inside the window enrolls its own key and grants a role"], ("FIRST_DEVICE_WINDOW", 0, None, ["Sales User"]))
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewC binding end {TAG}"})
    set_binding(0, "binding off again")


def run():
    if not setup():
        R.not_tested("reviewC", f"an owner is already designated: {designated_owner()}")
        return
    only = [x for x in os.environ.get("RC_SECTIONS", "").replace(" ", "").split(",") if x]
    for name, fn in (("xss", sec_xss), ("cost", sec_cost), ("ra14", sec_ra14), ("rec", sec_rec), ("nf1", sec_nf1), ("binding", sec_binding)):
        if not only or name in only:
            safe(f"RC_{name}", fn)
    try:
        set_binding(0, "suite end")
    except Exception:  # noqa: BLE001
        pass
    bench("paris_erp.stepup.revoke_all_devices", kwargs={"reason": f"TEST reviewC end {TAG}"})
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    bench_json("paris_erp.access_control.set_mode", kwargs={"mode": "audit", "reason": f"TEST reviewC end {TAG}"})
    R.check("RCZ_site_left_without_owner_in_audit_mode_binding_off",
            {"owner": designated_owner(), "mode": bench("paris_erp.settings_read.mode").strip('"'), "binding": flag_now()},
            {"owner": None, "mode": "audit", "binding": "False"})


def main():
    try:
        run()
    except Exception as e:  # noqa: BLE001
        R.check("reviewC_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
        try:
            bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
        except Exception:  # noqa: BLE001
            pass
    R.finish("paris_reviewC.json")


if __name__ == "__main__":
    main()
