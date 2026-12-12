"""F36 (D-089) simple screens per role on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users
with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: the hooks are registered; the screen of each role (cashier, branch manager, stock keeper, accountant, salesperson; owner, System Manager and
Administrator keep the full desk); the screen's buttons exist, can be opened and stay inside the role's scope, the branch is preselected; and the
server refuses what the screen hides, by every route: direct desk URL (doctype, report, page, workspace), REST (/api/resource, v1, v2), /api/method
and the legacy cmd= route with doctype / parent_doctype / ref_doctype, report_name, getpage, get_desktop_page, the has_permission and list hooks,
a shared document, global search and the desk boot; each refusal with a positive control. D-097: the owner gives one person the full desk.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
import frappe.client  # noqa: F401
import frappe.share  # noqa: F401

SYS = "paris_f36"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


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


def passes(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return False, _err(e)
    return True, ""


def as_user(user, fn):
    from paris_erp import branch as B
    from paris_erp import role_screens as RS
    frappe.set_user(user)
    B.clear_cache()
    RS.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()
        RS.clear_cache()


def make_user(key, roles):
    email = f"f36.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F36 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F36 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F36 role screens profile {key} for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def route(user, path, fd=None, method="GET"):
    """Run the F36 before_request hook as `user` on a request (path, form_dict), the way Frappe runs it."""
    from paris_erp import role_screens as RS

    def go():
        old_req, old_fd = getattr(frappe.local, "request", None), getattr(frappe.local, "form_dict", None)
        frappe.local.request = frappe._dict(path=path, method=method, headers={})
        frappe.local.form_dict = frappe._dict(fd or {})
        try:
            RS.before_request()
        finally:
            frappe.local.request, frappe.local.form_dict = old_req, old_fd
    return as_user(user, go)


def run():
    from paris_erp import owner as OW
    from paris_erp import role_screens as RS
    from paris_erp import role_screens_logic as L
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- hooks
    hooks = frappe.get_hooks()
    check("hook_before_request_last", lambda: (hooks.get("before_request") or [None])[-1] == "paris_erp.role_screens.before_request")
    check("hook_after_auth", lambda: "paris_erp.role_screens.after_auth" in (hooks.get("auth_hooks") or []))
    check("hook_has_permission_every_doctype", lambda: "paris_erp.role_screens.has_permission" in (hooks.get("has_permission") or {}).get("*", []))
    check("hook_list_conditions_every_doctype", lambda: "paris_erp.role_screens.query_conditions" in (hooks.get("permission_query_conditions") or {}).get("*", []))
    check("hook_global_search_override", lambda: "paris_erp.role_screens.global_search" in ((hooks.get("override_whitelisted_methods") or {}).get(RS.SEARCH) or []))
    check("hook_boot_session", lambda: "paris_erp.role_screens.boot_session" in (hooks.get("boot_session") or []))
    check("roles_exist", lambda: all(frappe.db.exists("Role", r) for r in RS.NEW_ROLES))
    check("home_page_exists", lambda: bool(frappe.db.exists("Page", "paris-home")))
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F36 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"cash": make_user("cash", ["PARIS Cashier"]), "mgr": make_user("mgr", ["PARIS Branch Manager"]), "keep": make_user("keep", ["PARIS Stock Keeper"]),
         "acc": make_user("acc", ["Accounts User"]), "sales": make_user("sales", ["PARIS Salesperson"]), "sys": make_user("sys", ["System Manager"]),
         "owner_t": make_user("ownr", ["System Manager"]), "plain": make_user("plain", ["Sales User"]),
         "sales2": make_user("sales2", ["PARIS Salesperson", "Sales User"])}       # Sales User's DocPerm reads Customer: the F36 layer alone refuses it
    make_profile("A", wa, [U["cash"], U["mgr"]], cust)
    make_profile("B", wb, [], cust)
    frappe.db.commit()
    # ---------------------------------------------------------------- the screen of each role
    want = {"cash": L.CASHIER, "mgr": L.MANAGER, "keep": L.KEEPER, "acc": L.ACCOUNTANT, "sales": L.SALES, "sys": None, "plain": None}
    for k, w in want.items():
        check(f"screen_{k}", lambda k=k, w=w: (lambda got: (got == w, str(got)))(as_user(U[k], lambda: RS.workspace(U[k]))))
    check("screen_administrator_full_desk", lambda: RS.workspace("Administrator") is None and RS.held("Administrator") == ())
    ws_c = as_user(U["cash"], RS.my_workspace)
    keys_c = [b["key"] for b in ws_c["buttons"]]
    check("cashier_screen_simple_arabic_guide", lambda: (ws_c["simple"] and len(ws_c["guide"]) >= 3 and ws_c["title"] == L.TITLE[L.CASHIER], str(ws_c["title"])))
    check("cashier_branch_preselected", lambda: (ws_c["branch"] == wa and ws_c["branches"] == [wa], str(ws_c["branches"])))
    check("cashier_has_the_sales_screen_button", lambda: ("pos" in keys_c, str(keys_c)))
    check("cashier_no_manager_or_accounts_buttons", lambda: (not set(keys_c) & {"approvals", "handover", "expenses", "invoices", "journals", "ledger"}, str(keys_c)))
    ws_m = as_user(U["mgr"], RS.my_workspace)
    keys_m = [b["key"] for b in ws_m["buttons"]]
    check("manager_branch_preselected_own_branch_only", lambda: (ws_m["branches"] == [wa], str(ws_m["branches"])))
    # feature detection: a button whose target is not on this site (another branch not merged yet) is not shown; when it is, it is shown
    for key, kind, target in (("approvals", "Page", "paris-approvals"), ("expenses", "DocType", "PARIS Branch Expense"), ("stocktake", "DocType", "PARIS Stocktake"),
                              ("handover", "Page", "paris-cash-handover")):
        present = bool(frappe.db.exists(kind, target))
        if key == "approvals" and present:
            continue          # D-097 APR-VIEW: the owner's by default, so not shown to a manager without a rule (checked below with a rule)
        check(f"manager_button_{key}_shown_iff_target_exists", lambda key=key, present=present: ((key in keys_m) == present, f"present={present} keys={keys_m}"))
    if not frappe.db.exists("Page", "paris-approvals"):
        check("manager_approvals_hidden_when_inbox_missing", lambda: ("approvals" not in keys_m, str(keys_m)))
    ws_a = as_user(U["acc"], RS.my_workspace)
    keys_a = [b["key"] for b in ws_a["buttons"]]
    check("accountant_has_ledger_and_invoices", lambda: ({"ledger", "invoices", "journals"} <= set(keys_a), str(keys_a)))
    check("accountant_no_sales_screen", lambda: ("pos" not in keys_a, str(keys_a)))
    ws_k = as_user(U["keep"], RS.my_workspace)
    check("keeper_screen_no_sales_or_money_buttons", lambda: (not {b["key"] for b in ws_k["buttons"]} & {"pos", "invoices", "handover", "journals"}, str(ws_k["buttons"])))
    ws_s = as_user(U["sales"], RS.my_workspace)
    has_f5 = False
    try:
        has_f5 = frappe.get_attr("paris_erp.sales_team.my_sales") in frappe.whitelisted
    except Exception:  # noqa: BLE001
        has_f5 = False
    check("salesperson_my_sales_button_iff_f5_present", lambda: (("my_sales" in [b["key"] for b in ws_s["buttons"]]) == has_f5, f"f5={has_f5}"))
    check("salesperson_screen_has_guide", lambda: len(ws_s["guide"]) >= 3)
    ws_sys = as_user(U["sys"], RS.my_workspace)
    check("system_manager_full_desk_no_buttons", lambda: ws_sys["full_desk"] and not ws_sys["buttons"])
    check("guest_refused_screen", lambda: as_user("Guest", lambda: refused(RS.my_workspace)))
    check("plain_sales_user_refused_screen_positive_none_hidden", lambda: as_user(U["plain"], lambda: refused(RS.my_workspace)))

    def every_button_in_scope(k, ws):
        bad = []
        for b in ws["buttons"]:
            try:
                if b["kind"] == "page":
                    route(U[k], "/desk/" + b["route"])
                elif b["kind"] == "doctype":
                    route(U[k], "/desk/" + b["route"])
                    target = [x for x in L.BUTTONS if x["key"] == b["key"]][0]["target"]
                    route(U[k], "/api/method/frappe.desk.reportview.get", {"doctype": target})
                elif b["kind"] == "report":
                    route(U[k], "/desk/" + b["route"])
            except Exception as e:  # noqa: BLE001
                bad.append(f"{b['key']}: {_err(e)}")
        return not bad, "; ".join(bad)
    for k, ws in (("cash", ws_c), ("mgr", ws_m), ("acc", ws_a), ("keep", ws_k), ("sales", ws_s)):
        check(f"{k}_every_shown_button_opens_on_the_server", lambda k=k, ws=ws: every_button_in_scope(k, ws))
    # ---------------------------------------------------------------- hidden = refused: direct desk URLs
    check("url_cashier_journal_entry_refused", lambda: refused(lambda: route(U["cash"], "/desk/journal-entry"), "ROLE_SCOPE"))
    check("url_cashier_journal_entry_new_app_refused", lambda: refused(lambda: route(U["cash"], "/app/journal-entry/new"), "ROLE_SCOPE"))
    check("url_cashier_supplier_list_report_view_refused", lambda: refused(lambda: route(U["cash"], "/desk/supplier/view/report"), "ROLE_SCOPE"))
    check("url_cashier_sales_invoice_positive", lambda: passes(lambda: route(U["cash"], "/desk/sales-invoice")))
    check("url_cashier_home_positive", lambda: passes(lambda: route(U["cash"], "/desk/paris-home")))
    check("url_cashier_pos_page_positive", lambda: passes(lambda: route(U["cash"], "/desk/paris-pos")))
    check("url_keeper_pos_page_refused", lambda: refused(lambda: route(U["keep"], "/desk/paris-pos"), "ROLE_SCOPE"))
    check("url_cashier_ledger_report_refused", lambda: refused(lambda: route(U["cash"], "/desk/query-report/General Ledger"), "ROLE_SCOPE"))
    check("url_accountant_ledger_report_positive", lambda: passes(lambda: route(U["acc"], "/desk/query-report/General Ledger")))
    check("url_manager_stock_balance_refused", lambda: refused(lambda: route(U["mgr"], "/desk/query-report/Stock Balance"), "ROLE_SCOPE"))
    check("url_keeper_stock_balance_positive", lambda: passes(lambda: route(U["keep"], "/desk/query-report/Stock Balance")))
    wsp = frappe.get_all("Workspace", pluck="name", limit=1)
    if wsp:
        slug = wsp[0].lower().replace(" ", "-")
        check("url_cashier_erpnext_workspace_refused", lambda: refused(lambda: route(U["cash"], "/desk/" + slug), "ROLE_SCOPE"))
        check("url_system_manager_workspace_positive", lambda: passes(lambda: route(U["sys"], "/desk/" + slug)))
    check("url_system_manager_journal_entry_positive", lambda: passes(lambda: route(U["sys"], "/desk/journal-entry")))
    check("url_plain_user_untouched_positive", lambda: passes(lambda: route(U["plain"], "/desk/journal-entry")))
    # ---------------------------------------------------------------- REST
    check("rest_cashier_journal_entry_refused", lambda: refused(lambda: route(U["cash"], "/api/resource/Journal Entry"), "ROLE_SCOPE"))
    check("rest_v1_cashier_purchase_invoice_refused", lambda: refused(lambda: route(U["cash"], "/api/v1/resource/Purchase Invoice"), "ROLE_SCOPE"))
    check("rest_v2_cashier_supplier_refused", lambda: refused(lambda: route(U["cash"], "/api/v2/document/Supplier"), "ROLE_SCOPE"))
    check("rest_v2_doctype_meta_cashier_refused", lambda: refused(lambda: route(U["cash"], "/api/v2/doctype/Journal Entry/meta"), "ROLE_SCOPE"))
    check("rest_v2_method_doctype_cashier_refused", lambda: refused(lambda: route(U["cash"], "/api/v2/method/Journal Entry/get_balance"), "ROLE_SCOPE"))
    check("rest_cashier_sales_invoice_positive", lambda: passes(lambda: route(U["cash"], "/api/resource/Sales Invoice")))
    check("rest_keeper_sales_invoice_refused", lambda: refused(lambda: route(U["keep"], "/api/resource/Sales Invoice"), "ROLE_SCOPE"))
    check("rest_keeper_stock_entry_positive", lambda: passes(lambda: route(U["keep"], "/api/resource/Stock Entry")))
    check("rest_accountant_journal_entry_positive", lambda: passes(lambda: route(U["acc"], "/api/resource/Journal Entry")))
    check("rest_accountant_crm_refused", lambda: refused(lambda: route(U["acc"], "/api/resource/Lead"), "ROLE_SCOPE"))
    check("rest_salesperson_sales_invoice_refused", lambda: refused(lambda: route(U["sales"], "/api/resource/Sales Invoice"), "ROLE_SCOPE"))
    check("rest_paris_doctype_left_to_its_rules_positive", lambda: passes(lambda: route(U["cash"], "/api/resource/PARIS Cash Move")))
    # ---------------------------------------------------------------- /api/method and the legacy cmd= route
    for name, m, fd in (("reportview_get", "frappe.desk.reportview.get", {"doctype": "Journal Entry"}),
                        ("client_get_list", "frappe.client.get_list", {"doctype": "Supplier"}),
                        ("client_get_count", "frappe.client.get_count", {"doctype": "Purchase Invoice"}),
                        ("getdoctype", "frappe.desk.form.load.getdoctype", {"doctype": "Journal Entry"}),
                        ("getdoc", "frappe.desk.form.load.getdoc", {"doctype": "Journal Entry", "name": "x"}),
                        ("search_link", "frappe.desk.search.search_link", {"doctype": "Supplier", "txt": "a"}),
                        ("child_through_parent", "frappe.client.get_list", {"doctype": "Journal Entry Account", "parent_doctype": "Journal Entry"}),
                        ("run_doc_method", "run_doc_method", {"dt": "Journal Entry", "dn": "x", "method": "get_balance"}),
                        ("export", "frappe.desk.reportview.export_query", {"doctype": "Supplier"})):
        check(f"method_{name}_cashier_refused", lambda m=m, fd=fd: refused(lambda: route(U["cash"], "/api/method/" + m, fd), "ROLE_SCOPE"))
    check("method_legacy_cmd_cashier_refused", lambda: refused(lambda: route(U["cash"], "/", {"cmd": "frappe.client.get_list", "doctype": "Journal Entry"}), "ROLE_SCOPE"))
    check("method_reportview_cashier_customer_positive", lambda: passes(lambda: route(U["cash"], "/api/method/frappe.desk.reportview.get", {"doctype": "Customer"})))
    check("method_reportview_system_manager_positive", lambda: passes(lambda: route(U["sys"], "/api/method/frappe.desk.reportview.get", {"doctype": "Journal Entry"})))
    # ---------------------------------------------------------------- reports, pages, workspaces
    check("report_run_cashier_ledger_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.desk.query_report.run", {"report_name": "General Ledger"}), "ROLE_SCOPE"))
    check("report_script_manager_ledger_refused", lambda: refused(lambda: route(U["mgr"], "/api/method/frappe.desk.query_report.get_script", {"report_name": "General Ledger"}), "ROLE_SCOPE"))
    check("report_run_accountant_ledger_positive", lambda: passes(lambda: route(U["acc"], "/api/method/frappe.desk.query_report.run", {"report_name": "General Ledger"})))
    check("report_prepared_cashier_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.core.doctype.prepared_report.prepared_report.make_prepared_report", {"report_name": "Accounts Receivable"}), "ROLE_SCOPE"))
    check("page_getpage_keeper_pos_refused", lambda: refused(lambda: route(U["keep"], "/api/method/frappe.desk.desk_page.getpage", {"name": "paris-pos"}), "ROLE_SCOPE"))
    check("page_getpage_cashier_permission_manager_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.desk.desk_page.getpage", {"name": "permission-manager"}), "ROLE_SCOPE"))
    check("page_getpage_cashier_pos_positive", lambda: passes(lambda: route(U["cash"], "/api/method/frappe.desk.desk_page.getpage", {"name": "paris-pos"})))
    check("page_getpage_cashier_home_positive", lambda: passes(lambda: route(U["cash"], "/api/method/frappe.desk.desk_page.getpage", {"name": "paris-home"})))
    check("workspace_page_cashier_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.desk.desktop.get_desktop_page", {"page": '{"name": "Accounting"}'}), "ROLE_SCOPE"))
    check("workspace_page_system_manager_positive", lambda: passes(lambda: route(U["sys"], "/api/method/frappe.desk.desktop.get_desktop_page", {"page": '{"name": "Accounting"}'})))
    # ---------------------------------------------------------------- the document and list hooks (every in-process route)
    S2, PL = U["sales2"], U["plain"]
    check("screen_salesperson_with_sales_user_is_simple", lambda: as_user(S2, lambda: RS.held(S2) == (L.SALES,)))
    check("doc_hook_customer_refused_despite_docperm", lambda: as_user(S2, lambda: (frappe.has_permission("Customer", "read", user=S2),
                                                                                    frappe.has_permission("Customer", "read", doc=cust, user=S2)) == (True, False)))
    check("doc_hook_plain_sales_user_customer_positive", lambda: as_user(PL, lambda: frappe.has_permission("Customer", "read", doc=cust, user=PL)))
    check("client_get_customer_refused", lambda: as_user(S2, lambda: refused(lambda: frappe.client.get("Customer", cust))))
    check("client_get_customer_plain_positive", lambda: as_user(PL, lambda: frappe.client.get("Customer", cust)["name"] == cust))
    check("list_hook_customer_empty", lambda: as_user(S2, lambda: (lambda r: (r == [], str(r)))(frappe.get_list("Customer", filters={"name": cust}, pluck="name"))))
    check("list_hook_plain_customer_positive", lambda: as_user(PL, lambda: (lambda r: (r == [cust], str(r)))(frappe.get_list("Customer", filters={"name": cust}, pluck="name"))))
    check("list_hook_count_customer_zero", lambda: as_user(S2, lambda: frappe.client.get_count("Customer", filters={"name": cust}) == 0))
    check("rest_salesperson_customer_refused", lambda: refused(lambda: route(S2, "/api/resource/Customer"), "ROLE_SCOPE"))
    check("list_hook_condition_text", lambda: RS.query_conditions(S2, "Customer") == "1=0" and RS.query_conditions(PL, "Customer") == "")
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F36 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F36 role screens profile {key} for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def route(user, path, fd=None, method="GET"):
    """Run the F36 before_request hook as `user` on a request (path, form_dict), the way Frappe runs it."""
    from paris_erp import role_screens as RS

    def go():
        old_req, old_fd = getattr(frappe.local, "request", None), getattr(frappe.local, "form_dict", None)
        frappe.local.request = frappe._dict(path=path, method=method, headers={})
        frappe.local.form_dict = frappe._dict(fd or {})
        try:
            RS.before_request()
        finally:
            frappe.local.request, frappe.local.form_dict = old_req, old_fd
    return as_user(user, go)


def run():
    from paris_erp import owner as OW
    from paris_erp import role_screens as RS
    from paris_erp import role_screens_logic as L
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- hooks
    hooks = frappe.get_hooks()
    check("hook_before_request_last", lambda: (hooks.get("before_request") or [None])[-1] == "paris_erp.role_screens.before_request")
    check("hook_after_auth", lambda: "paris_erp.role_screens.after_auth" in (hooks.get("auth_hooks") or []))
    check("hook_has_permission_every_doctype", lambda: "paris_erp.role_screens.has_permission" in (hooks.get("has_permission") or {}).get("*", []))
    check("hook_list_conditions_every_doctype", lambda: "paris_erp.role_screens.query_conditions" in (hooks.get("permission_query_conditions") or {}).get("*", []))
    check("hook_global_search_override", lambda: "paris_erp.role_screens.global_search" in ((hooks.get("override_whitelisted_methods") or {}).get(RS.SEARCH) or []))
    check("hook_boot_session", lambda: "paris_erp.role_screens.boot_session" in (hooks.get("boot_session") or []))
    check("roles_exist", lambda: all(frappe.db.exists("Role", r) for r in RS.NEW_ROLES))
    check("home_page_exists", lambda: bool(frappe.db.exists("Page", "paris-home")))
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F36 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"cash": make_user("cash", ["PARIS Cashier"]), "mgr": make_user("mgr", ["PARIS Branch Manager"]), "keep": make_user("keep", ["PARIS Stock Keeper"]),
         "acc": make_user("acc", ["Accounts User"]), "sales": make_user("sales", ["PARIS Salesperson"]), "sys": make_user("sys", ["System Manager"]),
         "owner_t": make_user("ownr", ["System Manager"]), "plain": make_user("plain", ["Sales User"]),
         "sales2": make_user("sales2", ["PARIS Salesperson", "Sales User"])}       # Sales User's DocPerm reads Customer: the F36 layer alone refuses it
    make_profile("A", wa, [U["cash"], U["mgr"]], cust)
    make_profile("B", wb, [], cust)
    frappe.db.commit()
    # ---------------------------------------------------------------- the screen of each role
    want = {"cash": L.CASHIER, "mgr": L.MANAGER, "keep": L.KEEPER, "acc": L.ACCOUNTANT, "sales": L.SALES, "sys": None, "plain": None}
    for k, w in want.items():
        check(f"screen_{k}", lambda k=k, w=w: (lambda got: (got == w, str(got)))(as_user(U[k], lambda: RS.workspace(U[k]))))
    check("screen_administrator_full_desk", lambda: RS.workspace("Administrator") is None and RS.held("Administrator") == ())
    ws_c = as_user(U["cash"], RS.my_workspace)
    keys_c = [b["key"] for b in ws_c["buttons"]]
    check("cashier_screen_simple_arabic_guide", lambda: (ws_c["simple"] and len(ws_c["guide"]) >= 3 and ws_c["title"] == L.TITLE[L.CASHIER], str(ws_c["title"])))
    check("cashier_branch_preselected", lambda: (ws_c["branch"] == wa and ws_c["branches"] == [wa], str(ws_c["branches"])))
    check("cashier_has_the_sales_screen_button", lambda: ("pos" in keys_c, str(keys_c)))
    check("cashier_no_manager_or_accounts_buttons", lambda: (not set(keys_c) & {"approvals", "handover", "expenses", "invoices", "journals", "ledger"}, str(keys_c)))
    ws_m = as_user(U["mgr"], RS.my_workspace)
    keys_m = [b["key"] for b in ws_m["buttons"]]
    check("manager_branch_preselected_own_branch_only", lambda: (ws_m["branches"] == [wa], str(ws_m["branches"])))
    # feature detection: a button whose target is not on this site (another branch not merged yet) is not shown; when it is, it is shown
    for key, kind, target in (("approvals", "Page", "paris-approvals"), ("expenses", "DocType", "PARIS Branch Expense"), ("stocktake", "DocType", "PARIS Stocktake"),
                              ("handover", "Page", "paris-cash-handover")):
        present = bool(frappe.db.exists(kind, target))
        if key == "approvals" and present:
            continue          # D-097 APR-VIEW: the owner's by default, so not shown to a manager without a rule (checked below with a rule)
        check(f"manager_button_{key}_shown_iff_target_exists", lambda key=key, present=present: ((key in keys_m) == present, f"present={present} keys={keys_m}"))
    if not frappe.db.exists("Page", "paris-approvals"):
        check("manager_approvals_hidden_when_inbox_missing", lambda: ("approvals" not in keys_m, str(keys_m)))
    ws_a = as_user(U["acc"], RS.my_workspace)
    keys_a = [b["key"] for b in ws_a["buttons"]]
    check("accountant_has_ledger_and_invoices", lambda: ({"ledger", "invoices", "journals"} <= set(keys_a), str(keys_a)))
    check("accountant_no_sales_screen", lambda: ("pos" not in keys_a, str(keys_a)))
    ws_k = as_user(U["keep"], RS.my_workspace)
    check("keeper_screen_no_sales_or_money_buttons", lambda: (not {b["key"] for b in ws_k["buttons"]} & {"pos", "invoices", "handover", "journals"}, str(ws_k["buttons"])))
    ws_s = as_user(U["sales"], RS.my_workspace)
    has_f5 = False
    try:
        has_f5 = frappe.get_attr("paris_erp.sales_team.my_sales") in frappe.whitelisted
    except Exception:  # noqa: BLE001
        has_f5 = False
    check("salesperson_my_sales_button_iff_f5_present", lambda: (("my_sales" in [b["key"] for b in ws_s["buttons"]]) == has_f5, f"f5={has_f5}"))
    check("salesperson_screen_has_guide", lambda: len(ws_s["guide"]) >= 3)
    ws_sys = as_user(U["sys"], RS.my_workspace)
    check("system_manager_full_desk_no_buttons", lambda: ws_sys["full_desk"] and not ws_sys["buttons"])
    check("guest_refused_screen", lambda: as_user("Guest", lambda: refused(RS.my_workspace)))
    check("plain_sales_user_refused_screen_positive_none_hidden", lambda: as_user(U["plain"], lambda: refused(RS.my_workspace)))

    def every_button_in_scope(k, ws):
        bad = []
        for b in ws["buttons"]:
            try:
                if b["kind"] == "page":
                    route(U[k], "/desk/" + b["route"])
                elif b["kind"] == "doctype":
                    route(U[k], "/desk/" + b["route"])
                    target = [x for x in L.BUTTONS if x["key"] == b["key"]][0]["target"]
                    route(U[k], "/api/method/frappe.desk.reportview.get", {"doctype": target})
                elif b["kind"] == "report":
                    route(U[k], "/desk/" + b["route"])
            except Exception as e:  # noqa: BLE001
                bad.append(f"{b['key']}: {_err(e)}")
        return not bad, "; ".join(bad)
    for k, ws in (("cash", ws_c), ("mgr", ws_m), ("acc", ws_a), ("keep", ws_k), ("sales", ws_s)):
        check(f"{k}_every_shown_button_opens_on_the_server", lambda k=k, ws=ws: every_button_in_scope(k, ws))
    # ---------------------------------------------------------------- hidden = refused: direct desk URLs
    check("url_cashier_journal_entry_refused", lambda: refused(lambda: route(U["cash"], "/desk/journal-entry"), "ROLE_SCOPE"))
    check("url_cashier_journal_entry_new_app_refused", lambda: refused(lambda: route(U["cash"], "/app/journal-entry/new"), "ROLE_SCOPE"))
    check("url_cashier_supplier_list_report_view_refused", lambda: refused(lambda: route(U["cash"], "/desk/supplier/view/report"), "ROLE_SCOPE"))
    check("url_cashier_sales_invoice_positive", lambda: passes(lambda: route(U["cash"], "/desk/sales-invoice")))
    check("url_cashier_home_positive", lambda: passes(lambda: route(U["cash"], "/desk/paris-home")))
    check("url_cashier_pos_page_positive", lambda: passes(lambda: route(U["cash"], "/desk/paris-pos")))
    check("url_keeper_pos_page_refused", lambda: refused(lambda: route(U["keep"], "/desk/paris-pos"), "ROLE_SCOPE"))
    check("url_cashier_ledger_report_refused", lambda: refused(lambda: route(U["cash"], "/desk/query-report/General Ledger"), "ROLE_SCOPE"))
    check("url_accountant_ledger_report_positive", lambda: passes(lambda: route(U["acc"], "/desk/query-report/General Ledger")))
    check("url_manager_stock_balance_refused", lambda: refused(lambda: route(U["mgr"], "/desk/query-report/Stock Balance"), "ROLE_SCOPE"))
    check("url_keeper_stock_balance_positive", lambda: passes(lambda: route(U["keep"], "/desk/query-report/Stock Balance")))
    wsp = frappe.get_all("Workspace", pluck="name", limit=1)
    if wsp:
        slug = wsp[0].lower().replace(" ", "-")
        check("url_cashier_erpnext_workspace_refused", lambda: refused(lambda: route(U["cash"], "/desk/" + slug), "ROLE_SCOPE"))
        check("url_system_manager_workspace_positive", lambda: passes(lambda: route(U["sys"], "/desk/" + slug)))
    check("url_system_manager_journal_entry_positive", lambda: passes(lambda: route(U["sys"], "/desk/journal-entry")))
    check("url_plain_user_untouched_positive", lambda: passes(lambda: route(U["plain"], "/desk/journal-entry")))
    # ---------------------------------------------------------------- REST
    check("rest_cashier_journal_entry_refused", lambda: refused(lambda: route(U["cash"], "/api/resource/Journal Entry"), "ROLE_SCOPE"))
    check("rest_v1_cashier_purchase_invoice_refused", lambda: refused(lambda: route(U["cash"], "/api/v1/resource/Purchase Invoice"), "ROLE_SCOPE"))
    check("rest_v2_cashier_supplier_refused", lambda: refused(lambda: route(U["cash"], "/api/v2/document/Supplier"), "ROLE_SCOPE"))
    check("rest_v2_doctype_meta_cashier_refused", lambda: refused(lambda: route(U["cash"], "/api/v2/doctype/Journal Entry/meta"), "ROLE_SCOPE"))
    check("rest_v2_method_doctype_cashier_refused", lambda: refused(lambda: route(U["cash"], "/api/v2/method/Journal Entry/get_balance"), "ROLE_SCOPE"))
    check("rest_cashier_sales_invoice_positive", lambda: passes(lambda: route(U["cash"], "/api/resource/Sales Invoice")))
    check("rest_keeper_sales_invoice_refused", lambda: refused(lambda: route(U["keep"], "/api/resource/Sales Invoice"), "ROLE_SCOPE"))
    check("rest_keeper_stock_entry_positive", lambda: passes(lambda: route(U["keep"], "/api/resource/Stock Entry")))
    check("rest_accountant_journal_entry_positive", lambda: passes(lambda: route(U["acc"], "/api/resource/Journal Entry")))
    check("rest_accountant_crm_refused", lambda: refused(lambda: route(U["acc"], "/api/resource/Lead"), "ROLE_SCOPE"))
    check("rest_salesperson_sales_invoice_refused", lambda: refused(lambda: route(U["sales"], "/api/resource/Sales Invoice"), "ROLE_SCOPE"))
    check("rest_paris_doctype_left_to_its_rules_positive", lambda: passes(lambda: route(U["cash"], "/api/resource/PARIS Cash Move")))
    # ---------------------------------------------------------------- /api/method and the legacy cmd= route
    for name, m, fd in (("reportview_get", "frappe.desk.reportview.get", {"doctype": "Journal Entry"}),
                        ("client_get_list", "frappe.client.get_list", {"doctype": "Supplier"}),
                        ("client_get_count", "frappe.client.get_count", {"doctype": "Purchase Invoice"}),
                        ("getdoctype", "frappe.desk.form.load.getdoctype", {"doctype": "Journal Entry"}),
                        ("getdoc", "frappe.desk.form.load.getdoc", {"doctype": "Journal Entry", "name": "x"}),
                        ("search_link", "frappe.desk.search.search_link", {"doctype": "Supplier", "txt": "a"}),
                        ("child_through_parent", "frappe.client.get_list", {"doctype": "Journal Entry Account", "parent_doctype": "Journal Entry"}),
                        ("run_doc_method", "run_doc_method", {"dt": "Journal Entry", "dn": "x", "method": "get_balance"}),
                        ("export", "frappe.desk.reportview.export_query", {"doctype": "Supplier"})):
        check(f"method_{name}_cashier_refused", lambda m=m, fd=fd: refused(lambda: route(U["cash"], "/api/method/" + m, fd), "ROLE_SCOPE"))
    check("method_legacy_cmd_cashier_refused", lambda: refused(lambda: route(U["cash"], "/", {"cmd": "frappe.client.get_list", "doctype": "Journal Entry"}), "ROLE_SCOPE"))
    check("method_reportview_cashier_customer_positive", lambda: passes(lambda: route(U["cash"], "/api/method/frappe.desk.reportview.get", {"doctype": "Customer"})))
    check("method_reportview_system_manager_positive", lambda: passes(lambda: route(U["sys"], "/api/method/frappe.desk.reportview.get", {"doctype": "Journal Entry"})))
    # ---------------------------------------------------------------- reports, pages, workspaces
    check("report_run_cashier_ledger_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.desk.query_report.run", {"report_name": "General Ledger"}), "ROLE_SCOPE"))
    check("report_script_manager_ledger_refused", lambda: refused(lambda: route(U["mgr"], "/api/method/frappe.desk.query_report.get_script", {"report_name": "General Ledger"}), "ROLE_SCOPE"))
    check("report_run_accountant_ledger_positive", lambda: passes(lambda: route(U["acc"], "/api/method/frappe.desk.query_report.run", {"report_name": "General Ledger"})))
    check("report_prepared_cashier_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.core.doctype.prepared_report.prepared_report.make_prepared_report", {"report_name": "Accounts Receivable"}), "ROLE_SCOPE"))
    check("page_getpage_keeper_pos_refused", lambda: refused(lambda: route(U["keep"], "/api/method/frappe.desk.desk_page.getpage", {"name": "paris-pos"}), "ROLE_SCOPE"))
    check("page_getpage_cashier_permission_manager_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.desk.desk_page.getpage", {"name": "permission-manager"}), "ROLE_SCOPE"))
    check("page_getpage_cashier_pos_positive", lambda: passes(lambda: route(U["cash"], "/api/method/frappe.desk.desk_page.getpage", {"name": "paris-pos"})))
    check("page_getpage_cashier_home_positive", lambda: passes(lambda: route(U["cash"], "/api/method/frappe.desk.desk_page.getpage", {"name": "paris-home"})))
    check("workspace_page_cashier_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.desk.desktop.get_desktop_page", {"page": '{"name": "Accounting"}'}), "ROLE_SCOPE"))
    check("workspace_page_system_manager_positive", lambda: passes(lambda: route(U["sys"], "/api/method/frappe.desk.desktop.get_desktop_page", {"page": '{"name": "Accounting"}'})))
    # ---------------------------------------------------------------- the document and list hooks (every in-process route)
    dt_out, name_out = a_row_outside(["CRM", "Projects", "Manufacturing", "Support", "Quality Management", "Assets", "Selling", "Buying"], U["acc"])
    _info(f"row outside the accountant's scope: {dt_out} {name_out}")
    if dt_out:
        check("doc_hook_accountant_outside_refused", lambda: (RS.has_permission(frappe.get_doc(dt_out, name_out), "read", U["acc"]) is False))
        check("doc_hook_full_check_accountant_outside_refused", lambda: as_user(U["acc"], lambda: not frappe.has_permission(dt_out, "read", doc=name_out, user=U["acc"])))
        check("list_hook_accountant_outside_empty", lambda: as_user(U["acc"], lambda: (lambda r: (r == [], str(r)[:80]))(frappe.get_list(dt_out, pluck="name", limit=5))))
        check("list_hook_condition_text", lambda: RS.query_conditions(U["acc"], dt_out) == "1=0" and RS.query_conditions(U["sys"], dt_out) == "")
    comp = frappe.get_doc("Company", COMPANY)
    check("doc_hook_cashier_company_positive", lambda: RS.has_permission(comp, "read", U["cash"]) is True)
    check("doc_hook_cashier_journal_entry_refused", lambda: RS.has_permission(frappe._dict(doctype="Journal Entry", name="x"), "read", U["cash"]) is False)
    check("doc_hook_never_none", lambda: RS.has_permission(frappe._dict(doctype="ToDo", name="x"), "read", U["cash"]) is True)
    check("list_hook_cashier_sales_invoice_positive", lambda: RS.query_conditions(U["cash"], "Sales Invoice") == "")
    # a document shared with a simple-screen person: Frappe opens a shared document even when a hook refuses; the request routes do not
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    supp = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F36 S {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    frappe.share.add("Supplier", supp, U["cash"], read=1, flags={"ignore_share_permission": True})
    frappe.db.commit()
    check("shared_doc_cashier_getdoc_route_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.desk.form.load.getdoc", {"doctype": "Supplier", "name": supp}), "ROLE_SCOPE"))
    check("shared_doc_cashier_rest_refused", lambda: refused(lambda: route(U["cash"], f"/api/resource/Supplier/{supp}"), "ROLE_SCOPE"))
    check("shared_doc_cashier_form_url_refused", lambda: refused(lambda: route(U["cash"], f"/desk/supplier/{supp}"), "ROLE_SCOPE"))
    check("shared_doc_cashier_client_get_refused", lambda: refused(lambda: route(U["cash"], "/api/method/frappe.client.get", {"doctype": "Supplier", "name": supp}), "ROLE_SCOPE"))
    check("shared_doc_accountant_positive", lambda: passes(lambda: route(U["acc"], f"/api/resource/Supplier/{supp}")))
    # ---------------------------------------------------------------- global search, sidebar, boot
    check("global_search_cashier_nothing", lambda: as_user(U["cash"], lambda: RS.global_search(text=COMPANY) == []))
    check("global_search_system_manager_positive", lambda: as_user(U["sys"], lambda: isinstance(RS.global_search(text=COMPANY), list)))

    def boot_of(user):
        b = frappe._dict(user=frappe._dict(can_read=["Journal Entry", "Sales Invoice", "ToDo", "Supplier"], can_create=["Journal Entry", "Sales Invoice"]))
        as_user(user, lambda: RS.boot_session(b))
        return b
    bc = boot_of(U["cash"])
    check("boot_cashier_simple_lists_filtered", lambda: (bc.paris_workspace["simple"] and bc.user.can_read == ["Sales Invoice", "ToDo"] and bc.user.can_create == ["Sales Invoice"], str(bc.user)))
    bs = boot_of(U["sys"])
    check("boot_system_manager_untouched_positive", lambda: (not bs.paris_workspace["simple"] and "Journal Entry" in bs.user.can_read, str(bs.user)))
    # ---------------------------------------------------------------- D-097: the owner gives one person the full desk; D-036 untouched
    had_owner = OW.owner_account()
    rule = None
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        OWNER = OW.owner_account()
        check("owner_screen_is_owner_full_desk", lambda: as_user(OWNER, lambda: RS.workspace(OWNER) == L.OWNER and RS.held(OWNER) == ()))
        check("owner_route_positive", lambda: passes(lambda: route(OWNER, "/desk/journal-entry")))
        check("full_desk_not_by_default", lambda: refused(lambda: route(U["acc"], "/api/resource/Lead"), "ROLE_SCOPE"))
        check("full_desk_rule_by_non_owner_refused", lambda: as_user(U["sys"], lambda: refused(lambda: frappe.get_doc({"doctype": "PARIS Permission Rule", "user": U["acc"], "action": L.FULL_DESK_ACTION,
                                                                                                                          "decision": "Grant", "reason": "TEST F36 not the owner"}).insert())))

        def grant():
            r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": U["acc"], "action": L.FULL_DESK_ACTION, "decision": "Grant",
                                "reason": f"TEST F36 full desk for the accountant {TAG}"})
            r.insert()
            frappe.db.commit()
            return r.name
        rule = as_user(OWNER, grant)
        check("full_desk_granted_accountant_screen_none", lambda: as_user(U["acc"], lambda: RS.workspace(U["acc"]) is None))
        check("full_desk_granted_route_positive", lambda: passes(lambda: route(U["acc"], "/api/resource/Lead")))
        as_user(OWNER, lambda: (frappe.db.set_value("PARIS Permission Rule", rule, "decision", "Block"), frappe.db.commit()))
        check("full_desk_blocked_back_to_screen", lambda: refused(lambda: route(U["acc"], "/api/resource/Lead"), "ROLE_SCOPE"))
    finally:
        if rule:
            try:
                as_user(frappe.db.get_single_value("PARIS Settings", "owner_account") or "Administrator", lambda: frappe.delete_doc("PARIS Permission Rule", rule))
            except Exception as e:  # noqa: BLE001
                _info(f"rule not removed: {_err(e)}")
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f36_runtime", "exec"), {"__name__": "__paris_f36__"})

print("INFO paris_f36 end of script", flush=True)
