"""F35 (D-089) the owner home screen on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users
with random passwords, TEST items; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
A real day in branch A through the cashier API (two sales, one return, a shift closed with a counted shortage of 7), then the home answer as
deltas and against independent reads (sales per branch today and the same day last week, cash and bank balances, the cash differences, open
shifts, approvals waiting); features absent on this branch are skipped cleanly; the answer is computed once per request and holds no cost.
Scope attacks (D-036 / D-097 fixed guard: the owner only): Administrator and a non-owner System Manager once an owner is designated, an
accountant, a branch manager, a cashier, a user with the owner's figures grant, a user with no role, Guest and an impersonation session of the
owner are refused on the data call (API), on the page (URL) and on the login redirect, and the refusal is logged; a positive control for each.
Over HTTP (the real web server): the page and the data call for the owner, a System Manager and Guest.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import uuid

import frappe
from frappe.utils import add_days, flt, getdate

SYS = "paris_f35"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        import traceback
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        where = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]
        msg = f"{' '.join(log)} at {' < '.join(reversed(where))}"
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def as_user(user, fn):
    from paris_erp import branch as B
    from paris_erp import owner_home as OH
    frappe.set_user(user)
    B.clear_cache()
    OH.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()
        OH.clear_cache()


def make_user(key, roles):
    email = f"f35.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F35 {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F35 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F35 owner home profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, rate, warehouse, qty, cost):
    base = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
    code = f"TEST-F35-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST F35 {key} {TAG}", "item_group": base.item_group,
                    "stock_uom": base.stock_uom, "is_stock_item": 1, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "price_list": "TEST RETAIL", "item_code": code, "price_list_rate": rate}).insert(ignore_permissions=True)
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                         "items": [{"item_code": code, "qty": qty, "t_warehouse": warehouse, "basic_rate": cost, "cost_center": cc}]})
    se.insert(ignore_permissions=True)
    se.submit()
    return code


def home(user):
    from paris_erp import owner_home as OH
    return as_user(user, lambda: OH.get_home())


def row_of(h, wh):
    for r in h["sales"]["rows"]:
        if r["b"] == wh:
            return r
    return None


def sales_of(profiles, day):
    if not profiles:
        return 0.0
    return round(sum(flt(x) for x in frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                                                    pluck="grand_total")), 2)


def run():
    from paris_erp import blind
    from paris_erp import branch as B
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import owner_home as OH
    from paris_erp import owner_home_logic as L
    from paris_erp.api import pos as POS
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F35 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "plain": make_user("plain", []), "sysmgr": make_user("sys", ["System Manager"]), "granted": make_user("grant", ["PARIS Branch Manager"]),
         "owner_t": make_user("ownr", ["System Manager"])}
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"], U["granted"]], cust)
    PB = make_profile("B", wb, [U["mgr_a"]], cust)
    I1 = make_item("A", 100, wa, 5, 40)
    had_type = frappe.db.get_single_value("POS Settings", "invoice_type")
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", "Sales Invoice")
    frappe.db.commit()
    OWNER0 = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} profiles={PA},{PB} owner={'designated' if OW.owner_account() else 'Administrator'} today={TODAY}")

    # ---------------------------------------------------------------- one gated GET call, nothing else reachable
    def whitelisted():
        fn = frappe.get_attr("paris_erp.owner_home.get_home")
        frappe.is_whitelisted(fn)
        return ("GET" in (frappe.allowed_http_methods_for_whitelisted_func.get(fn) or []) and
                "POST" not in (frappe.allowed_http_methods_for_whitelisted_func.get(fn) or []), str(frappe.allowed_http_methods_for_whitelisted_func.get(fn)))
    check("data_call_is_whitelisted_get_only", whitelisted)
    for name in ("paris_erp.owner_home.build", "paris_erp.owner_home.on_login", "paris_erp.owner_home_logic.sales_card", "paris_erp.owner_home.manifest"):
        check(f"not_callable_by_url_{name.split('.')[-1]}", lambda name=name: refused(lambda: frappe.is_whitelisted(frappe.get_attr(name))))

    before = home(OWNER0)
    check("owner_baseline_answer", lambda: (isinstance(before.get("sales"), dict) and row_of(before, wa) is not None and row_of(before, wb) is not None,
                                            f"rows={len(before['sales']['rows'])}"))

    # ---------------------------------------------------------------- a real day in branch A through the cashier API
    inv1 = inv2 = ret = closing = None
    mid = None
    try:
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                             "pos_profile": PA, "user": U["cashier"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
        op.insert(ignore_permissions=True)
        op.submit()
        frappe.db.commit()

        def sell(items, pay):
            payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": items, "payments": [{"mode_of_payment": "Cash", "amount": pay}]}
            return as_user(U["cashier"], lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]

        inv1 = sell([{"item_code": I1, "qty": 2, "discount_percentage": 0}], 200)
        inv2 = sell([{"item_code": I1, "qty": 1, "discount_percentage": 0}], 100)
        frappe.db.commit()
        row1 = frappe.get_all("Sales Invoice Item", filters={"parent": inv1, "item_code": I1}, pluck="name")[0]
        rp = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "original_invoice": inv1, "lines": [{"row": row1, "qty": 1}]}
        rr = as_user(U["cashier"], lambda: POS.submit_return(json.dumps(rp)))
        ret = rr.get("invoice") or rr.get("return_invoice") or rr.get("name")
        frappe.db.commit()
        _info(f"sales {inv1} {inv2} return {ret}")
        mid = home(OWNER0)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_day_in_branch_a", False, _err(e))

    def gt(n):
        return flt(frappe.db.get_value("Sales Invoice", n, "grand_total")) if n else 0.0

    check("open_shift_counted_while_selling", lambda: (mid is not None and mid["cash"]["open"] == before["cash"]["open"] + 1,
                                                       f"{before['cash']['open']} -> {(mid or {}).get('cash', {}).get('open')}"))
    try:
        expected = 500 + sum(flt(frappe.db.get_value("Sales Invoice", n, "rounded_total")) or gt(n) for n in (inv1, inv2, ret) if n)
        r = as_user(U["cashier"], lambda: POS.close_shift(PA, counted=json.dumps({"Cash": flt(expected - 7, 2)})))
        closing = r["closing"]
        frappe.db.commit()
        _info(f"closing {closing} differences {r.get('differences')}")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_closing_with_shortage", False, _err(e))

    after = home(OWNER0)
    ra, rb, r0 = row_of(after, wa), row_of(after, wb), row_of(before, wa)
    net = gt(inv1) + gt(inv2) + gt(ret)
    check("sales_branch_a_net_delta", lambda: (abs((ra["t"] - r0["t"]) - net) < 0.01, f"{r0['t']} -> {ra['t']} want +{net}"))
    check("sales_branch_a_count_delta_sales_only", lambda: (ra["c"] - r0["c"] == 2, f"{r0['c']} -> {ra['c']}"))
    check("sales_branch_a_equals_independent_read", lambda: (abs(ra["t"] - sales_of(B.profiles_of_branches([wa]), TODAY)) < 0.01,
                                                             f"{ra['t']} vs {sales_of(B.profiles_of_branches([wa]), TODAY)}"))
    wk = add_days(TODAY, -7)
    check("same_day_last_week_equals_independent_read", lambda: (all(abs(r["w"] - sales_of(B.profiles_of_branches([r["b"]]), wk)) < 0.01
                                                                     for r in after["sales"]["rows"]) and after["wk"] == str(wk), f"wk={after['wk']}"))
    check("branch_with_no_sale_listed", lambda: (rb is not None and abs(rb["t"] - sales_of(B.profiles_of_branches([wb]), TODAY)) < 0.01, str(rb)))
    check("total_is_sum_of_branches", lambda: (abs(after["sales"]["t"] - sum(r["t"] for r in after["sales"]["rows"])) < 0.01, str(after["sales"]["t"])))
    check("pct_vs_last_week", lambda: (ra["p"] == L.pct(ra["t"], ra["w"]), f"{ra['p']}"))

    def diff_ok():
        d = after["cash"]["diff"]
        delta = round(d["t"] - before["cash"]["diff"]["t"], 2)
        return abs(delta + 7) < 0.02 and d["short"] >= 1 and d["closings"] == before["cash"]["diff"]["closings"] + 1, f"{before['cash']['diff']} -> {d}"
    check("cash_difference_minus_seven_shown", diff_ok)

    def diff_independent():
        heads = frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": TODAY}, fields=["name", "status"])
        names = [h.name for h in heads if (h.status or "") != "Failed"]
        cash = set(frappe.get_all("Mode of Payment", filters={"type": "Cash"}, pluck="name"))
        rows = frappe.get_all("POS Closing Entry Detail", filters={"parent": ["in", names or ["-"]], "parenttype": "POS Closing Entry"},
                              fields=["mode_of_payment", "expected_amount", "closing_amount"])
        t = round(sum(flt(r.closing_amount) - flt(r.expected_amount) for r in rows if r.mode_of_payment in cash), 2)
        return abs(t - after["cash"]["diff"]["t"]) < 0.02, f"independent {t} home {after['cash']['diff']['t']}"
    check("cash_difference_equals_independent_read", diff_independent)
    check("open_shift_gone_after_closing", lambda: (after["cash"]["open"] == before["cash"]["open"], f"{before['cash']['open']} -> {after['cash']['open']}"))

    def balances_ok():
        from erpnext.accounts.utils import get_balance_on
        accs = frappe.get_all("Account", filters={"company": COMPANY, "account_type": "Cash", "is_group": 0}, pluck="name")
        want = round(sum(flt(get_balance_on(account=a, company=COMPANY, date=TODAY)) for a in accs), 2)
        got = [c for c in after["cash"]["co"] if c["c"] == COMPANY]
        return bool(got) and abs(got[0]["cash"] - want) < 0.05, f"home {got} independent {want}"
    check("cash_position_equals_ledger_balance", balances_ok)

    def approvals_ok():
        inbox = "approvals_inbox" not in after["off"]
        if inbox:
            return after["appr"]["src"] == "inbox", "F29 inbox present"
        want = frappe.db.count("PARIS Cash Move", {"docstatus": 0, "approval_status": "Pending"}) + frappe.db.count("PARIS Return Approval", {"status": "Pending"})
        return after["appr"]["n"] == want and after["appr"]["src"] == "built_in", f"home {after['appr']['n']} independent {want}"
    check("approvals_count_equals_independent_read", approvals_ok)

    fake = None
    try:
        fake = frappe.get_doc({"doctype": "PARIS Return Approval", "status": "Pending", "company": COMPANY, "original_branch": wa, "receiving_branch": wa,
                               "amount": 123.45, "reason": f"TEST F35 {TAG}", "approver_role": "Owner", "requested_on": "2000-01-01 08:00:00"})
        fake.name = f"TEST-F35-RA-{TAG}"
        fake.db_insert()
        frappe.db.commit()
        h2 = home(OWNER0)
        if "approvals_inbox" in h2["off"]:
            check("pending_return_approval_shown_first", lambda: (h2["appr"]["n"] == after["appr"]["n"] + 1 and h2["appr"]["top"][0].get("r") == fake.name
                                                                  and h2["appr"]["top"][0]["a"] == 123.45, str(h2["appr"]["top"][:1])))
    finally:
        if fake is not None:
            frappe.db.delete("PARIS Return Approval", {"name": fake.name})
            frappe.db.commit()

    def detection():
        import importlib.util
        bad = []
        for key, mod, fn in OH.PROVIDERS:
            present = importlib.util.find_spec(mod) is not None and hasattr(__import__(mod, fromlist=[fn]), fn)
            in_alerts = any(a["k"] == key for a in after["alerts"])
            if present != in_alerts or present == (key in after["off"]):
                bad.append(key)
        return not bad and any(a["k"] == "backup" for a in after["alerts"]), f"off={after['off']} alerts={[a['k'] for a in after['alerts']]} bad={bad}"
    check("absent_features_skipped_cleanly_present_ones_shown", detection)
    check("backup_line_always_present", lambda: ([a for a in after["alerts"] if a["k"] == "backup"][0]["lvl"] in ("ok", "bad"), str([a for a in after["alerts"] if a["k"] == "backup"])))
    check("quick_actions_point_inside_the_site", lambda: (all(x["u"].startswith("/") and not x["u"].startswith("//") for x in after["actions"])
                                                          and any(x["k"] == "desk" for x in after["actions"]), str(after["actions"])))
    check("no_cost_in_answer", lambda: (not [k for k in L.keys_of(after) if any(w in k for w in L.COST_WORDS)], ""))
    check("answer_is_compact", lambda: (len(json.dumps(after, separators=(",", ":"))) < 8000, f"{len(json.dumps(after, separators=(',', ':')))} bytes"))

    def memo():
        def inner():
            a1 = OH.get_home()
            a2 = OH.get_home()
            OH.clear_cache()
            a3 = OH.get_home()
            return a1 is a2 and a3 is not a1, "computed once per request"
        return as_user(OWNER0, inner)
    check("computed_once_per_request", memo)

    # ---------------------------------------------------------------- the owner only (D-036 / D-097 fixed guard)
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            # before an owner is designated Administrator is the owner (D-033): positive control, then designate the TEST owner for the attacks
            check("d033_administrator_is_owner_before_designation", lambda: isinstance(home("Administrator").get("sales"), dict))
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        OWNER = OW.owner_account()
        check("owner_designated_for_this_block", lambda: bool(OWNER))
        check("owner_reads_positive_control", lambda: (isinstance(home(OWNER)["sales"]["rows"], list), ""))
        # a figures grant (D-034) is real for the branch figures, and opens nothing here
        fg = None
        try:
            fg = frappe.get_doc({"doctype": "PARIS Figures Grant", "user": U["granted"], "reason": f"TEST F35 grant {TAG}", "granted_by": OWNER,
                                 "user_creation": frappe.db.get_value("User", U["granted"], "creation"), "duration": None})
            fg.name = U["granted"]
            fg.db_insert()
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"figures grant not made: {_err(e)}")
        check("granted_user_has_a_real_figures_grant_positive_control", lambda: blind.has_figures_grant(U["granted"]))
        for key in ("sysmgr", "acc", "mgr_a", "cashier", "plain", "granted"):
            check(f"api_refused_{key}", lambda key=key: refused(lambda: home(U[key]), "OWNER_ONLY"))
        check("api_refused_administrator_d036", lambda: refused(lambda: home("Administrator"), "OWNER_ONLY"))
        check("api_refused_guest", lambda: refused(lambda: home("Guest"), "OWNER_ONLY"))

        def impersonated():
            def inner():
                frappe.session.data = frappe._dict(dict(frappe.session.data or {}, impersonated_by="Administrator"))
                return refused(lambda: OH.get_home(), "OWNER_ONLY")
            return as_user(OWNER, inner)
        check("api_refused_impersonation_of_the_owner", impersonated)

        def memo_never_leaks():
            def warm():
                OH.get_home()
                return frappe.local.paris_owner_home
            memo_val = as_user(OWNER, warm)

            def other():
                frappe.local.paris_owner_home = memo_val
                return refused(lambda: OH.get_home(), "OWNER_ONLY")
            return as_user(U["sysmgr"], other)
        check("owner_answer_in_memory_never_served_to_another_user", memo_never_leaks)

        def refusal_logged():
            n0 = frappe.db.count("PARIS Audit Log", {"event": "access_refused", "rule": "OWNER-HOME", "user": U["acc"]})
            refused(lambda: home(U["acc"]))
            n1 = frappe.db.count("PARIS Audit Log", {"event": "access_refused", "rule": "OWNER-HOME", "user": U["acc"]})
            return n1 == n0 + 1, f"{n0} -> {n1}"
        check("refusal_is_logged", refusal_logged)

        def no_figure_in_refusal():
            try:
                home(U["sysmgr"])
            except frappe.PermissionError as e:
                total = str(int(after["sales"]["t"])) if after["sales"]["t"] >= 1000 else "<no big total>"
                msgs = [str(m) for m in (frappe.local.message_log or [])]       # only the refusal itself (frappe.throw keeps its own message)
                return (total not in str(e) and len(msgs) <= 1 and all("OWNER_ONLY" in m and total not in m for m in msgs)), str(e)[:120]
            return False, "not refused"
        check("refusal_carries_no_figure", no_figure_in_refusal)

        # ---------------------------------------------------------------- the page by URL (renderer)
        def page(user, path="paris-home"):
            return as_user(user, lambda: OH.OwnerHomePage(path).render())
        check("page_owner_200_no_data_in_html", lambda: (lambda r: (r.status_code == 200 and "paris_erp.owner_home.get_home" in r.get_data(as_text=True)
                                                                    and 'dir="rtl"' in r.get_data(as_text=True)
                                                                    and "{{NONCE}}" not in r.get_data(as_text=True)
                                                                    and "nonce-" in r.headers.get("Content-Security-Policy", "")
                                                                    and "no-store" in r.headers.get("Cache-Control", "")
                                                                    and r.headers.get("X-Frame-Options") == "DENY", r.status_code))(page(OWNER)))
        for key in ("sysmgr", "acc", "mgr_a", "cashier", "granted"):
            check(f"page_refused_{key}", lambda key=key: (lambda r: (r.status_code == 403 and "get_home" not in r.get_data(as_text=True), r.status_code))(page(U[key])))
        check("page_refused_administrator_d036", lambda: (lambda r: (r.status_code == 403, r.status_code))(page("Administrator")))
        check("page_guest_sent_to_login", lambda: (lambda r: (r.status_code == 302 and r.headers.get("Location") == "/login?redirect-to=/paris-home",
                                                              r.headers.get("Location")))(page("Guest")))
        check("page_trailing_slash_same_rule", lambda: (lambda r: (r.status_code == 403, r.status_code))(page(U["sysmgr"], "/paris-home/")))
        check("page_other_paths_not_handled", lambda: (not OH.OwnerHomePage("paris-home-x").can_render() and not OH.OwnerHomePage("paris-home.json").can_render(), ""))

        def manifest_public_no_data():
            r = page("Guest", "paris-home.webmanifest")
            m = json.loads(r.get_data(as_text=True))
            return (r.status_code == 200 and m["dir"] == "rtl" and m["lang"] == "ar" and m["start_url"] == "/paris-home"
                    and set(m) <= {"name", "short_name", "lang", "dir", "start_url", "scope", "display", "background_color", "theme_color", "icons"}), str(m)[:160]
        check("manifest_public_and_holds_no_data", manifest_public_no_data)
        check("icon_is_a_png", lambda: (lambda r: (r.status_code == 200 and r.get_data()[:8] == b"\x89PNG\r\n\x1a\n" and r.mimetype == "image/png",
                                                   len(r.get_data())))(page("Guest", "paris-home-192.png")))

        # ---------------------------------------------------------------- opens on login: the owner only
        class LM:
            def __init__(self, user):
                self.user = user

        def landing(user):
            frappe.local.flags.home_page = None
            OH.on_login(LM(user))
            v = frappe.local.flags.home_page
            frappe.local.flags.home_page = None
            return v
        check("login_owner_lands_on_home", lambda: (landing(OWNER) == "paris-home", str(landing(OWNER))))
        for key in ("sysmgr", "mgr_a", "cashier", "acc"):
            check(f"login_{key}_not_redirected", lambda key=key: (landing(U[key]) is None, str(landing(U[key]))))
        check("login_administrator_not_redirected_d036", lambda: (landing("Administrator") is None, ""))

        # ---------------------------------------------------------------- over HTTP (the real web server)
        frappe.db.commit()
        http_checks(OWNER, U)
    finally:
        frappe.db.delete("PARIS Figures Grant", {"name": U["granted"]})
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        if had_type and had_type != "Sales Invoice":
            frappe.db.set_single_value("POS Settings", "invoice_type", had_type)
        frappe.db.commit()


def http_checks(OWNER, U):
    try:
        import requests
    except ImportError:
        _info("NOT TESTED over HTTP: requests missing")
        return
    url = None
    for u in ("http://frontend:8080", "http://localhost:8000", "http://backend:8000"):
        try:
            if "pong" in requests.get(u + "/api/method/ping", timeout=10).text:
                url = u
                break
        except Exception:  # noqa: BLE001
            continue
    if not url:
        _info("NOT TESTED over HTTP: no web server reachable from the console")
        return
    _info(f"web server {url}")
    api = url + "/api/method/paris_erp.owner_home.get_home"

    def login(user):
        s = requests.Session()
        r = s.post(url + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        return s, r

    g = requests.get(url + "/paris-home", allow_redirects=False, timeout=30)
    check("http_guest_page_redirected_to_login", lambda: (g.status_code in (301, 302) and "/login" in g.headers.get("Location", ""), f"{g.status_code} {g.headers.get('Location')}"))
    ga = requests.get(api, timeout=30)
    check("http_guest_data_refused", lambda: (ga.status_code in (401, 403) and '"sales"' not in ga.text, ga.status_code))
    m = requests.get(url + "/paris-home.webmanifest", timeout=30)
    check("http_manifest_public", lambda: (m.status_code == 200 and m.json().get("dir") == "rtl", m.status_code))
    if OWNER in PW:
        so, lo = login(OWNER)
        check("http_owner_login_lands_on_home", lambda: (lo.status_code == 200 and lo.json().get("home_page") == "paris-home", f"{lo.status_code} {lo.text[:160]}"))
        po = so.get(url + "/paris-home", allow_redirects=False, timeout=30)
        check("http_owner_page_200", lambda: (po.status_code == 200 and "get_home" in po.text, po.status_code))
        do = so.get(api, timeout=120)
        check("http_owner_data_200", lambda: (do.status_code == 200 and isinstance(do.json()["message"]["sales"]["rows"], list), f"{do.status_code} {do.text[:160]}"))
        dp = so.post(api, timeout=60)
        check("http_post_refused_get_only", lambda: (dp.status_code >= 400, dp.status_code))
    else:
        _info("NOT TESTED over HTTP for the owner: the designated owner is not a TEST user of this run")
    ss, ls = login(U["sysmgr"])
    check("http_system_manager_login_not_sent_home", lambda: (ls.status_code == 200 and ls.json().get("home_page") != "paris-home", f"{ls.status_code} {ls.json().get('home_page') if ls.status_code == 200 else ls.text[:120]}"))
    ps = ss.get(url + "/paris-home", allow_redirects=False, timeout=30)
    check("http_system_manager_page_403", lambda: (ps.status_code == 403 and "get_home" not in ps.text, ps.status_code))
    ds = ss.get(api, timeout=60)
    check("http_system_manager_data_403", lambda: (ds.status_code == 403 and "OWNER_ONLY" in ds.text and '"sales"' not in ds.text, f"{ds.status_code} {ds.text[:120]}"))
    sm, lm = login(U["mgr_a"])
    dm = sm.get(api, timeout=60)
    check("http_branch_manager_data_403", lambda: (dm.status_code == 403 and '"sales"' not in dm.text, dm.status_code))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f35_runtime", "exec"), {"__name__": "__paris_f35__"})

print("INFO paris_f35 end of script", flush=True)
