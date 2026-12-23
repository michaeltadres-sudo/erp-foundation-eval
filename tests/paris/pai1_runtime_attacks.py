"""PAI-1 (D-123) "اسأل باريس" stage 1 on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users
with random passwords, TEST items; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
One sale in branch A through the cashier API, then the nine fixed questions answered for the owner: each answer has its title, as-of time and
link, every number in its sentence is one of its figures, today's sales of branch A equal an independent read, and nothing is written.
Scope attacks (ASK-VIEW, default nobody): a user with no role, an accountant with no rule, a branch manager with no rule, a cashier, a
manager selling in his own open shift (blind) even with a Grant rule, Administrator and a non-owner System Manager once an owner is designated
(D-036), an impersonation session of the owner and Guest are refused on the three methods and on the page, the refusal is logged and carries no
figure; an Ask rule refuses with ASK_OWNER; a branch manager granted ASK-VIEW for branch A only sees branch A only (branch B refused, "every
branch" narrowed to A), and the features' own gates still hold for him (margin, cash forecast); an accountant granted ASK-VIEW still meets the
daily report's own gate. Bad input: an unknown question, a list or dict as question or branch, a branch that does not exist.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets
import uuid

import frappe
from frappe.utils import flt

SYS = "paris_pai1"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
COUNTED = ("Sales Invoice", "Purchase Order", "Material Request", "Stock Entry", "Journal Entry", "Payment Entry", "PARIS Permission Rule",
           "PARIS WhatsApp Message", "Notification Log", "PARIS Anomaly", "PARIS Overdue Alert", "Comment", "ToDo")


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


def invalid(fn):
    try:
        fn()
    except frappe.PermissionError as e:
        return False, "a PermissionError: " + _err(e)
    except frappe.ValidationError as e:
        return True, _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a ValidationError: " + _err(e)
    return False, "accepted"


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    frappe.local.message_log = []
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def make_user(key, roles):
    email = f"pai1.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PAI1 {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST PAI1 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST PAI1 ask paris profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, rate, warehouse, qty, cost):
    base = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
    code = f"TEST-PAI1-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST PAI1 {key} {TAG}", "item_group": base.item_group,
                    "stock_uom": base.stock_uom, "is_stock_item": 1, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "price_list": "TEST RETAIL", "item_code": code, "price_list_rate": rate}).insert(ignore_permissions=True)
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                         "items": [{"item_code": code, "qty": qty, "t_warehouse": warehouse, "basic_rate": cost, "cost_center": cc}]})
    se.insert(ignore_permissions=True)
    se.submit()
    return code


def rule(owner_user, user, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": "ASK-VIEW", "decision": decision, "branch": branch,
                            "reason": f"TEST PAI1 rule for run {TAG} ({decision})"})
        r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
        return r.name
    name = as_user(owner_user, mk)
    frappe.db.commit()
    return name


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
    frappe.db.commit()


def counts():
    out = []
    for dt in COUNTED:
        try:
            out.append(frappe.db.count(dt))
        except Exception:  # noqa: BLE001
            out.append(None)
    return tuple(out)


def sales_of(profiles, day):
    """An independent read of the day's invoices of these profiles, summed by the daily report's own rule (drawer amount, returns off)."""
    from paris_erp import daily_report_logic as DL
    if not profiles:
        return 0.0
    inv = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                         fields=["name", "is_return", "grand_total", "rounded_total", "discount_amount", "change_amount", "account_for_change_amount"])
    return DL.sales_block(inv)["net_total"]


def run():
    from paris_erp import ask as A
    from paris_erp import ask_logic as L
    from paris_erp import branch as B
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp.api import pos as POS
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST PAI1 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "plain": make_user("plain", []), "sysmgr": make_user("sys", ["System Manager"]), "mgr_s": make_user("mgrs", ["PARIS Branch Manager"]),
         "owner_t": make_user("ownr", ["System Manager"]), "acc_g": make_user("accg", ["Accounts Manager"])}
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust)
    PB = make_profile("B", wb, [U["mgr_a"]], cust)
    PS = make_profile("S", wa, [U["mgr_s"]], cust)
    I1 = make_item("A", 100, wa, 5, 40)
    had_type = frappe.db.get_single_value("POS Settings", "invoice_type")
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", "Sales Invoice")
    frappe.db.commit()
    _info(f"branches A={wa} B={wb} profiles={PA},{PB},{PS} owner={'designated' if OW.owner_account() else 'Administrator'} today={TODAY}")

    # ---------------------------------------------------------------- three gated GET methods, nothing else reachable by URL
    def get_only(name):
        fn = frappe.get_attr(f"paris_erp.ask.{name}")
        frappe.is_whitelisted(fn)
        m = frappe.allowed_http_methods_for_whitelisted_func.get(fn) or []
        # D-072 (UPG-1664): Frappe v16.68.0 adds the read-only HTTP method QUERY to every GET method and keeps a tuple
        return (set(m) - {"QUERY"} == {"GET"}, str(m))
    for name in ("questions", "branches", "answer"):
        check(f"{name}_is_whitelisted_get_only", lambda name=name: get_only(name))
    for name in ("viewer", "gate", "_require_reader", "refusal", "all_branches", "_sales", "_margin", "_refuse"):
        check(f"not_callable_by_url_{name.strip('_')}", lambda name=name: refused(lambda: frappe.is_whitelisted(frappe.get_attr(f"paris_erp.ask.{name}"))))

    # ---------------------------------------------------------------- one sale in branch A (cashier API), shift opened and closed
    try:
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                             "pos_profile": PA, "user": U["cashier"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
        op.insert(ignore_permissions=True)
        op.submit()
        frappe.db.commit()
        payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": I1, "qty": 1, "discount_percentage": 0}],
                   "payments": [{"mode_of_payment": "Cash", "amount": 100}]}
        inv = as_user(U["cashier"], lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]
        frappe.db.commit()
        total = flt(frappe.db.get_value("Sales Invoice", inv, "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", inv, "grand_total"))
        as_user(U["cashier"], lambda: POS.close_shift(PA, counted=json.dumps({"Cash": flt(500 + total, 2)})))
        frappe.db.commit()
        _info(f"sale {inv} closed")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_sale_in_branch_a", False, _err(e))

    # a manager selling in his own open shift (blind, D-032 (3))
    try:
        ops = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                              "pos_profile": PS, "user": U["mgr_s"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 100}]})
        ops.insert(ignore_permissions=True)
        ops.submit()
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        ops = None
        _out("setup_manager_open_shift", False, _err(e))

    had_owner = OW.owner_account()
    rules = []
    try:
        if not had_owner:
            check("d033_administrator_is_owner_before_designation", lambda: (A.viewer("Administrator")["chain"], ""))
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        OWNER = OW.owner_account()
        check("owner_designated_for_this_block", lambda: (bool(OWNER), ""))

        # ---------------------------------------------------------------- the owner: every question answered, read only
        qs = as_user(OWNER, A.questions)
        check("owner_questions_fixed_list", lambda: ([q["id"] for q in qs] == list(L.IDS) and all(set(q) == {"id", "title", "needs_branch"} for q in qs),
                                                     str([q["id"] for q in qs])))
        brs = as_user(OWNER, A.branches)
        check("owner_branches_every_branch_first", lambda: (brs[0] == {"name": "", "label": "كل الفروع"} and {wa, wb} <= {b["name"] for b in brs}, str(brs[:3])))
        c0 = counts()
        answers = {}
        for q in L.IDS:
            def one(q=q):
                a = as_user(OWNER, lambda: A.answer(q))
                answers[q] = a
                meta = L.question(q)
                ok = (set(a) == {"title", "as_of", "text", "figures", "link"} and a["title"] == meta["title"] and a["link"] == meta["link"]
                      and re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", a["as_of"]) and isinstance(a["text"], str) and a["text"]
                      and all(set(f) == {"label", "value"} for f in a["figures"]) and L.text_matches_figures(a))
                return ok, a["text"][:120]
            check(f"owner_answer_{q}", one)
        check("answers_write_nothing", lambda: (counts() == c0, f"{c0} -> {counts()}"))

        def sales_a():
            a = as_user(OWNER, lambda: A.answer("sales_today", wa))
            label = frappe.db.get_value("Warehouse", wa, "warehouse_name") or wa
            want = L.format_money(sales_of(B.profiles_of_branches([wa]), TODAY))
            return {"label": label, "value": want} in a["figures"] and want in a["text"], f"want {want} got {a['figures']}"
        check("owner_sales_branch_a_equals_independent_read", sales_a)

        def compare_a():
            a = as_user(OWNER, lambda: A.answer("sales_compare", wa))
            want = L.format_money(sales_of(B.profiles_of_branches([wa]), TODAY))
            return {"label": "النهارده", "value": want} in a["figures"] and L.text_matches_figures(a), f"want {want} got {a['figures'][:3]}"
        check("owner_sales_compare_today_branch_a_equals_independent_read", compare_a)

        def where_owner():
            a = as_user(OWNER, lambda: A.answer("where_now"))
            figs = {f["label"]: f["value"] for f in a["figures"]}
            cash_gl = frappe.db.sql("""select coalesce(sum(ge.debit - ge.credit), 0) from `tabGL Entry` ge join `tabAccount` acc on acc.name = ge.account
                                       where ge.is_cancelled = 0 and acc.account_type in ('Cash', 'Bank') and ge.posting_date <= %s""", (TODAY,))[0][0]
            want = L.format_money(cash_gl)
            return figs.get("الفلوس اللي معانا (خزن وبنوك)") == want and L.text_matches_figures(a), f"want {want} got {figs.get('الفلوس اللي معانا (خزن وبنوك)')}"
        check("owner_where_now_cash_equals_independent_gl_read", where_owner)
        check("cashflow_ignores_branch", lambda: (as_user(OWNER, lambda: A.answer("cashflow", wa))["title"] == L.question("cashflow")["title"], ""))

        # ---------------------------------------------------------------- bad input
        check("unknown_question_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer("drop_table"))))
        check("question_as_list_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer(["sales_today"]))))
        check("question_as_dict_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer({"id": "sales_today"}))))
        check("missing_question_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer())))
        check("branch_that_does_not_exist_refused", lambda: refused(lambda: as_user(OWNER, lambda: A.answer("sales_today", "NO-SUCH-WH")), "NOT_YOUR_BRANCH"))
        check("branch_as_list_refused", lambda: refused(lambda: as_user(OWNER, lambda: A.answer("sales_today", [wa])), "NOT_YOUR_BRANCH"))
        check("branch_with_other_case_refused", lambda: refused(lambda: as_user(OWNER, lambda: A.answer("sales_today", wa.upper() if wa.upper() != wa else wa.lower())),
                                                                "NOT_YOUR_BRANCH"))

        # ---------------------------------------------------------------- refused: fixed and by default
        attackers = (("plain", None), ("acc", "NOT_ALLOWED"), ("mgr_a", "NOT_ALLOWED"), ("cashier", None), ("sysmgr", "COMPANY_FIGURES"))
        for key, code in attackers:
            for m, call in (("questions", lambda: A.questions()), ("branches", lambda: A.branches()), ("answer", lambda: A.answer("sales_today"))):
                check(f"{m}_refused_{key}", lambda key=key, code=code, call=call: refused(lambda: as_user(U[key], call), code))
        check("answer_refused_administrator_d036", lambda: refused(lambda: as_user("Administrator", lambda: A.answer("sales_today"))))
        check("answer_refused_guest", lambda: refused(lambda: as_user("Guest", lambda: A.answer("sales_today"))))

        def impersonated():
            def inner():
                frappe.session.data = frappe._dict(dict(frappe.session.data or {}, impersonated_by="Administrator"))
                return refused(lambda: A.answer("sales_today"))
            return as_user(OWNER, inner)
        check("answer_refused_impersonation_of_the_owner", impersonated)

        def logged():
            n0 = frappe.db.count("PARIS Audit Log", {"event": "access_refused", "rule": "ASK-VIEW", "user": U["acc"]})
            refused(lambda: as_user(U["acc"], lambda: A.answer("overdue")))
            n1 = frappe.db.count("PARIS Audit Log", {"event": "access_refused", "rule": "ASK-VIEW", "user": U["acc"]})
            return n1 == n0 + 1, f"{n0} -> {n1}"
        check("refusal_is_logged", logged)

        def no_figure():
            try:
                as_user(U["sysmgr"], lambda: A.answer("sales_today"))
            except frappe.PermissionError as e:
                msgs = " ".join(str(m) for m in (frappe.local.message_log or []))
                return "ج.م" not in str(e) + msgs and not re.search(r"\d{2,}", str(e)), str(e)[:120]
            return False, "not refused"
        check("refusal_carries_no_figure", no_figure)

        # ---------------------------------------------------------------- the owner's rules
        rules.append(rule(OWNER, U["mgr_s"], "Grant"))
        check("blind_manager_refused_even_with_grant", lambda: refused(lambda: as_user(U["mgr_s"], lambda: A.answer("sales_today")), "BLIND_COUNT"))
        rules.append(rule(OWNER, U["cashier"], "Grant"))
        check("cashier_refused_even_with_grant", lambda: refused(lambda: as_user(U["cashier"], lambda: A.answer("sales_today"))))
        rules.append(rule(OWNER, U["sysmgr"], "Grant"))
        check("system_manager_refused_even_with_grant_d036", lambda: refused(lambda: as_user(U["sysmgr"], lambda: A.answer("sales_today")), "COMPANY_FIGURES"))
        rules.append(rule(OWNER, U["acc"], "Ask"))
        check("ask_rule_refused_ask_owner", lambda: refused(lambda: as_user(U["acc"], lambda: A.answer("sales_today")), "ASK_OWNER"))

        rules.append(rule(OWNER, U["mgr_a"], "Grant", branch=wa))
        check("granted_manager_questions", lambda: (len(as_user(U["mgr_a"], A.questions)) == len(L.IDS), ""))
        mb = as_user(U["mgr_a"], A.branches)
        check("granted_manager_sees_only_branch_a", lambda: ([b["name"] for b in mb] == [wa], str(mb)))
        check("granted_manager_branch_b_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("sales_today", wb)), "NOT_YOUR_BRANCH"))
        check("granted_manager_compare_branch_b_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("sales_compare", wb)), "NOT_YOUR_BRANCH"))
        lab_b = frappe.db.get_value("Warehouse", wb, "warehouse_name") or wb
        lab_a = frappe.db.get_value("Warehouse", wa, "warehouse_name") or wa

        def scoped(q):
            def inner():
                try:
                    a = as_user(U["mgr_a"], lambda: A.answer(q))
                except frappe.PermissionError as e:
                    return True, "refused by the feature: " + _err(e)[:80]
                blob = a["text"] + json.dumps(a["figures"], ensure_ascii=False)
                return (lab_b not in blob or lab_b == lab_a), a["text"][:100]
            return inner
        for q in ("sales_today", "overdue", "branch_rank", "dead_stock", "anomalies", "approvals", "reorder", "sales_compare", "where_now"):
            check(f"granted_manager_{q}_never_shows_branch_b", scoped(q))

        def sales_own():
            a = as_user(U["mgr_a"], lambda: A.answer("sales_today"))
            want = L.format_money(sales_of(B.profiles_of_branches([wa]), TODAY))
            return {"label": lab_a, "value": want} in a["figures"], str(a["figures"])
        check("granted_manager_sales_is_branch_a", sales_own)
        check("granted_manager_where_now_has_no_money_figure", lambda: (lambda a: (not [f for f in a["figures"] if "ج.م" in f["value"]], str(a["figures"])[:160]))(
            as_user(U["mgr_a"], lambda: A.answer("where_now"))))
        check("granted_manager_margin_still_refused_by_feature", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("margin"))))
        check("granted_manager_cashflow_still_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("cashflow"))))

        rules.append(rule(OWNER, U["acc_g"], "Grant"))
        check("granted_accountant_questions", lambda: (len(as_user(U["acc_g"], A.questions)) == len(L.IDS), ""))
        check("granted_accountant_branches_chain", lambda: (as_user(U["acc_g"], A.branches)[0]["name"] == "", ""))
        check("granted_accountant_daily_report_gate_still_holds", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("sales_today"))))
        check("granted_accountant_compare_daily_report_gate_still_holds", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("sales_compare"))))
        check("granted_accountant_margin_gate_still_holds", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("margin"))))

        # ---------------------------------------------------------------- the page by URL (renderer)
        def page(user, path="ask"):
            return as_user(user, lambda: A.AskPage(path).render())

        def page_ok(r):
            body = r.get_data(as_text=True)
            return (r.status_code == 200 and "/api/method/paris_erp.ask." in body and 'dir="rtl"' in body and "{{NONCE}}" not in body
                    and "ج.م" not in body and "nonce-" in r.headers.get("Content-Security-Policy", "")
                    and "frame-ancestors 'none'" in r.headers.get("Content-Security-Policy", "")
                    and "no-store" in r.headers.get("Cache-Control", "") and r.headers.get("X-Frame-Options") == "DENY"), r.status_code
        check("page_owner_200_no_data_in_html", lambda: page_ok(page(OWNER)))
        check("page_granted_manager_200", lambda: page_ok(page(U["mgr_a"])))
        for key in ("plain", "sysmgr", "cashier", "mgr_s", "acc"):
            check(f"page_refused_{key}", lambda key=key: (lambda r: (r.status_code == 403 and "paris_erp.ask" not in r.get_data(as_text=True), r.status_code))(page(U[key])))
        check("page_refused_administrator_d036", lambda: (lambda r: (r.status_code == 403, r.status_code))(page("Administrator")))
        check("page_guest_sent_to_login", lambda: (lambda r: (r.status_code == 302 and r.headers.get("Location") == "/login?redirect-to=/ask",
                                                              r.headers.get("Location")))(page("Guest")))
        check("page_trailing_slash_same_rule", lambda: (A.AskPage("/ask/").can_render() and page(U["plain"], "/ask/").status_code == 403, ""))
        check("page_other_paths_not_handled", lambda: (not A.AskPage("ask-x").can_render() and not A.AskPage("ask/answer").can_render(), ""))

        frappe.db.commit()
        http_checks(OWNER, U, wa)
    finally:
        for n in rules:
            try:
                if frappe.db.exists("PARIS Permission Rule", n):
                    drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        if ops is not None:
            try:
                frappe.db.set_value("POS Opening Entry", ops.name, "status", "Closed", update_modified=False)
            except Exception:  # noqa: BLE001
                pass
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        if had_type and had_type != "Sales Invoice":
            frappe.db.set_single_value("POS Settings", "invoice_type", had_type)
        frappe.db.commit()


def http_checks(OWNER, U, wa):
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
    api = url + "/api/method/paris_erp.ask.answer"

    def login(user):
        s = requests.Session()
        r = s.post(url + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        return s, r

    g = requests.get(url + "/ask", allow_redirects=False, timeout=30)
    check("http_guest_page_redirected_to_login", lambda: (g.status_code in (301, 302) and "/login" in g.headers.get("Location", ""), f"{g.status_code} {g.headers.get('Location')}"))
    ga = requests.get(api, params={"question_id": "sales_today"}, timeout=30)
    check("http_guest_answer_refused", lambda: (ga.status_code in (401, 403) and "ج.م" not in ga.text, ga.status_code))
    if OWNER in PW:
        so, lo = login(OWNER)
        po = so.get(url + "/ask", allow_redirects=False, timeout=30)
        check("http_owner_page_200", lambda: (po.status_code == 200 and "paris_erp.ask." in po.text, po.status_code))
        do = so.get(api, params={"question_id": "sales_today", "branch": wa}, timeout=120)
        check("http_owner_answer_200", lambda: (do.status_code == 200 and "ج.م" in do.json()["message"]["text"], f"{do.status_code} {do.text[:160]}"))
        dq = so.get(url + "/api/method/paris_erp.ask.questions", timeout=60)
        # D-072 reason (18 Dec 2026): Michael added the tenth question (sales comparison); the count is now 10; 19 Dec "إحنا فين دلوقتي؟" makes it 11
        check("http_owner_questions_200", lambda: (dq.status_code == 200 and len(dq.json()["message"]) == 11, dq.status_code))
        dp = so.post(api, data={"question_id": "sales_today"}, timeout=60)
        check("http_post_refused_get_only", lambda: (dp.status_code >= 400 and "ج.م" not in dp.text, dp.status_code))
        dx = so.get(api, params={"question_id": "nope"}, timeout=60)
        check("http_unknown_question_417", lambda: (dx.status_code == 417, dx.status_code))
    else:
        _info("NOT TESTED over HTTP for the owner: the designated owner is not a TEST user of this run")
    ss, ls = login(U["sysmgr"])
    ps = ss.get(url + "/ask", allow_redirects=False, timeout=30)
    check("http_system_manager_page_403", lambda: (ps.status_code == 403 and "paris_erp.ask" not in ps.text, ps.status_code))
    ds = ss.get(api, params={"question_id": "sales_today"}, timeout=60)
    check("http_system_manager_answer_403", lambda: (ds.status_code == 403 and "ج.م" not in ds.text, f"{ds.status_code} {ds.text[:120]}"))
    sp, lp = login(U["plain"])
    dpl = sp.get(url + "/api/method/paris_erp.ask.questions", timeout=60)
    check("http_plain_user_questions_403", lambda: (dpl.status_code == 403, dpl.status_code))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_pai1_runtime", "exec"), {"__name__": "__paris_pai1__"})

print("INFO paris_pai1 end of script", flush=True)
