"""INS1 runtime: the dashboards add-on Insights follows the owner's permission screen (DASH-VIEW), on a real site (piped into bench --site
frontend console by paris-features.yml). TEST data only (users with random passwords, two TEST POS Profiles); the add-on need NOT be installed:
the request guard reads only the route (page path, method name, doctype names), so each route is given to dash_guard.refuse_request as Frappe
would see it; the document guards are called with the document they would get. Users: the owner (designated for this run if none is), a branch
manager on branch A (no rule / Grant for A / Ask / Block / a rule for every branch / rule removed), a cashier and a manager selling in his own
open shift (refused even with a Grant), a System Manager who is no accountant and Administrator once an owner is designated (D-036, refused
even with a Grant), an accountant System Manager (rule decides), a user with no role, Guest; unrelated routes stay open.
Prints one line per check: CHECK paris_ins1 <name>=PASS|FAIL (an unexpected error prints a FAIL line, never a traceback)."""
SRC = r'''
import secrets
import types

import frappe

SYS = "paris_ins1"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip().replace("\n", " "), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:220]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))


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


def outcome(user, path, fd):
    """"open", or the refusal code of the request guard (anything else is an error string)."""
    from paris_erp import dash_guard as G

    def go():
        try:
            G.refuse_request(user, path, frappe._dict(fd))
            return "open"
        except frappe.PermissionError as e:
            msg = str(e)
            for code in ("ASK_OWNER", "COMPANY_FIGURES", "BLIND_COUNT", "NOT_ALLOWED"):
                if f"[{code}]" in msg:
                    return code
            return "PermissionError " + msg[:100]
        except Exception as e:  # noqa: BLE001
            return _err(e)
    r = as_user(user if user != "Guest" else "Guest", go)
    frappe.db.rollback()
    frappe.local.paris_deferred_logs = []
    frappe.local.paris_permission_asks = []
    return r


def refused(fn, needle=None):
    try:
        fn()
    except frappe.PermissionError as e:
        return (needle is None or needle in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def make_user(key, roles):
    email = f"ins1.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"INS1 {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST INS1 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST INS1 dashboards guard profile {key} for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def rule(owner_user, user, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": "DASH-VIEW", "decision": decision, "branch": branch,
                            "reason": f"TEST INS1 dashboards rule for run {TAG} ({decision})"})
        r.insert(ignore_permissions=True)      # the rule's own owner-only check still runs
        return r.name
    name = as_user(owner_user, mk)
    frappe.db.commit()
    return name


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
    frappe.db.commit()


ROUTES = [
    ("page", "/insights", {}),
    ("page_deep", "/insights/workbook/1", {}),
    ("page_www", "/_insights", {}),
    ("method", "/api/method/insights.api.get_user_info", {}),
    ("guest_method", "/api/method/insights.api.view.get_chart_data", {"chart": "x"}),
    ("method_by_cmd", "/", {"cmd": "insights.api.run_doc_method"}),
    ("resource", "/api/resource/Insights Workbook", {}),
    ("v2_document", "/api/v2/document/Insights Chart v3/x", {}),
    ("client_get_list", "/api/method/frappe.client.get_list", {"doctype": "Insights Query v3"}),
    ("reportview", "/api/method/frappe.desk.reportview.get", {"doctype": "Insights Dashboard v3"}),
    ("getdoc", "/api/method/frappe.desk.form.load.getdoc", {"doctype": "Insights Workbook", "name": "x"}),
    ("run_doc_method_docs", "/api/method/run_doc_method", {"method": "execute", "docs": '{"doctype": "Insights Query v3", "name": "x"}'}),
    ("child_parent", "/api/method/frappe.client.get_list", {"doctype": "Has Role", "parent": "Insights Chart v3"}),
    ("export", "/api/method/frappe.desk.reportview.export_query", {"doctype": "Insights Alert"}),
    ("print", "/printview", {"doctype": "Insights Workbook", "name": "x"}),
]
UNRELATED = [
    ("item_resource", "/api/resource/Item", {}),
    ("item_list", "/api/method/frappe.client.get_list", {"doctype": "Item"}),
    ("ask_questions", "/api/method/paris_erp.ask.questions", {}),
    ("desk_page", "/app/item", {}),
]


def all_routes(user, want, prefix, routes=ROUTES):
    for key, path, fd in routes:
        r = outcome(user, path, fd)
        _out(f"{prefix}_{key}", r == want, f"got={r}")


def ensure_roles():
    made = []
    for r in ("Insights User", "Insights Admin"):
        if not frappe.db.exists("Role", r):
            frappe.get_doc({"doctype": "Role", "role_name": r, "desk_access": 1}).insert(ignore_permissions=True)
            made.append(r)
    frappe.db.commit()
    return made


def with_request(fn, path="/api/resource/Insights Team"):
    had = getattr(frappe.local, "request", None)
    frappe.local.request = types.SimpleNamespace(method="POST", path=path, headers={})
    try:
        return fn()
    finally:
        frappe.local.request = had
        frappe.local.paris_deferred_logs = []


def run():
    from paris_erp import dash_guard as G
    from paris_erp import dash_guard_logic as L
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa = whs[-2]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST INS1 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"owner_t": make_user("ownr", ["System Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "mgr_s": make_user("mgrs", ["PARIS Branch Manager"]), "sysmgr": make_user("sys", ["System Manager"]),
         "acc_sm": make_user("accsm", ["System Manager", "Accounts Manager"]), "plain": make_user("plain", [])}
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust)
    PS = make_profile("S", wa, [U["mgr_s"]], cust)
    made_roles = ensure_roles()
    frappe.db.commit()
    from paris_erp import clock
    ops = None
    try:
        ops = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": clock.today(), "company": COMPANY,
                              "pos_profile": PS, "user": U["mgr_s"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 100}]})
        ops.insert(ignore_permissions=True)
        ops.submit()
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        ops = None
        _out("setup_manager_open_shift", False, _err(e))
    _info(f"branch A={wa} profiles={PA},{PS} owner={'designated' if OW.owner_account() else 'none'} roles_made={made_roles}")

    # ---------------------------------------------------------------- wiring
    check("hooked_before_request", lambda: ("paris_erp.dash_guard.before_request" in frappe.get_hooks("before_request"), ""))
    check("hooked_after_auth", lambda: ("paris_erp.dash_guard.after_auth" in frappe.get_hooks("auth_hooks"), ""))
    check("f36_role_screens_still_last", lambda: (frappe.get_hooks("before_request")[-1] == "paris_erp.role_screens.before_request",
                                                  str(frappe.get_hooks("before_request")[-3:])))
    check("guard_functions_not_callable_by_url", lambda: (all(getattr(G, n) not in frappe.whitelisted for n in
                                                               ("gate", "refuse_request", "has_permission", "query_conditions", "guard_user_roles")), ""))

    had_owner = OW.owner_account()
    rules = []
    try:
        if not had_owner:
            all_routes("Administrator", "open", "before_designation_administrator_is_owner_open", ROUTES[:4])
            r = outcome(U["sysmgr"], "/insights", {})
            _out("before_designation_system_manager_no_rule_refused", r == "NOT_ALLOWED", f"got={r}")
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        OWNER = OW.owner_account()
        check("owner_designated_for_this_block", lambda: (bool(OWNER), ""))

        # ---------------------------------------------------------------- the owner and Guest
        all_routes(OWNER, "open", "owner_open")
        all_routes("Guest", "NOT_ALLOWED", "guest_refused")
        all_routes(U["mgr_a"], "open", "unrelated_open_branch_manager_no_rule", UNRELATED)
        all_routes(U["cashier"], "open", "unrelated_open_cashier", UNRELATED)
        all_routes("Guest", "open", "unrelated_open_guest", UNRELATED[2:])

        # ---------------------------------------------------------------- a branch manager: no rule / Grant / Ask / Block / every branch / removed
        all_routes(U["mgr_a"], "NOT_ALLOWED", "branch_manager_no_rule_refused")
        n = rule(OWNER, U["mgr_a"], "Grant", wa)
        rules.append(n)
        all_routes(U["mgr_a"], "open", "branch_manager_grant_branch_a_open")
        drop_rule(OWNER, n)
        rules.remove(n)
        all_routes(U["mgr_a"], "NOT_ALLOWED", "branch_manager_grant_removed_refused_again", ROUTES[:6])
        n = rule(OWNER, U["mgr_a"], "Ask", wa)
        rules.append(n)
        all_routes(U["mgr_a"], "ASK_OWNER", "branch_manager_ask_refused_ask_owner", ROUTES[:6])
        drop_rule(OWNER, n)
        rules.remove(n)
        n = rule(OWNER, U["mgr_a"], "Block", wa)
        rules.append(n)
        all_routes(U["mgr_a"], "NOT_ALLOWED", "branch_manager_block_refused", ROUTES[:6])
        n2 = rule(OWNER, U["mgr_a"], "Grant")             # a rule for every branch: the branch's own Block wins (D-097 specific beats general)
        rules.append(n2)
        all_routes(U["mgr_a"], "NOT_ALLOWED", "branch_manager_branch_block_beats_general_grant", ROUTES[:3])
        drop_rule(OWNER, n)
        rules.remove(n)
        all_routes(U["mgr_a"], "open", "branch_manager_general_grant_open", ROUTES[:6])
        drop_rule(OWNER, n2)
        rules.remove(n2)

        # ---------------------------------------------------------------- fixed refusals: no grant opens them
        for key, code in (("cashier", "BLIND_COUNT"), ("mgr_s", "BLIND_COUNT"), ("sysmgr", "COMPANY_FIGURES")):
            if key == "mgr_s" and ops is None:
                continue
            n = rule(OWNER, U[key], "Grant")
            rules.append(n)
            all_routes(U[key], code, f"{key}_refused_even_with_grant", ROUTES[:8])
            drop_rule(OWNER, n)
            rules.remove(n)
        all_routes("Administrator", "COMPANY_FIGURES", "administrator_refused_owner_designated", ROUTES[:8])
        # a person with no PARIS role is branch-restricted with no branch: blind.is_blind counts him blind (same answer as "اسأل باريس")
        all_routes(U["plain"], "BLIND_COUNT", "no_role_refused_blind", ROUTES[:4])

        # ---------------------------------------------------------------- an accountant System Manager (D-036 leaves him open): the rule decides
        all_routes(U["acc_sm"], "NOT_ALLOWED", "accountant_sm_no_rule_refused", ROUTES[:4])
        n = rule(OWNER, U["acc_sm"], "Grant")
        rules.append(n)
        all_routes(U["acc_sm"], "open", "accountant_sm_granted_open", ROUTES[:6])

        # refusals are recorded (fixed refusals in their own commit)
        def logged():
            before = frappe.db.count("PARIS Audit Log", {"event": "access_refused", "rule": "DASH-VIEW"})
            as_user(U["sysmgr"], lambda: refused(lambda: G.refuse_request(U["sysmgr"], "/insights", frappe._dict())))
            after = frappe.db.count("PARIS Audit Log", {"event": "access_refused", "rule": "DASH-VIEW"})
            return after == before + 1, f"{before}->{after}"
        check("fixed_refusal_logged", logged)

        # ---------------------------------------------------------------- no widening: visibility, run as owner, shares, alerts, owner-only doctypes
        for dt in ("Insights Chart v3", "Insights Dashboard v3"):
            k = dt.split()[1].lower()
            for label, doc in (("everyone", {"visibility": "Everyone"}), ("public", {"visibility": "Public"}), ("roles", {"visibility": "Roles"}),
                               ("run_as_owner", {"visibility": "Private", "run_as_owner": 1})):
                d = frappe._dict(doctype=dt, name="x", **doc)
                check(f"granted_cannot_widen_{k}_{label}", lambda d=d: as_user(U["acc_sm"], lambda: refused(lambda: G.guard_visibility(d), "[OWNER_ONLY]")))
                check(f"owner_may_widen_{k}_{label}", lambda d=d: (as_user(OWNER, lambda: G.guard_visibility(d)) is None, ""))
            d = frappe._dict(doctype=dt, name="x", visibility="Private", run_as_owner=0)
            check(f"granted_private_{k}_saves", lambda d=d: (as_user(U["acc_sm"], lambda: G.guard_visibility(d)) is None, ""))
        sh = frappe._dict(doctype="DocShare", share_doctype="Insights Workbook", share_name="x", user=U["mgr_a"], everyone=0)
        check("granted_cannot_share_insights_doc", lambda: as_user(U["acc_sm"], lambda: refused(lambda: G.guard_share(sh), "[OWNER_ONLY]")))
        she = frappe._dict(doctype="DocShare", share_doctype="Insights Workbook", share_name="x", everyone=1)
        check("administrator_cannot_share_insights_doc_to_everyone", lambda: refused(lambda: G.guard_share(she), "[OWNER_ONLY]"))
        check("owner_may_share_insights_doc", lambda: (as_user(OWNER, lambda: G.guard_share(sh)) is None, ""))
        shi = frappe._dict(doctype="DocShare", share_doctype="Item", share_name="x", user=U["mgr_a"])
        check("share_of_other_doctype_not_this_guard", lambda: (as_user(U["acc_sm"], lambda: G.guard_share(shi)) is None, ""))
        al = frappe._dict(doctype="Insights Alert", name="x", disabled=0)
        check("alert_enabled_refused_even_owner", lambda: as_user(OWNER, lambda: refused(lambda: G.guard_alert(al), "[NOT_ALLOWED]")))
        check("alert_disabled_saves", lambda: (as_user(U["acc_sm"], lambda: G.guard_alert(frappe._dict(doctype="Insights Alert", disabled=1))) is None, ""))
        for dt in L.OWNER_ONLY_WRITE:
            d = frappe._dict(doctype=dt, name="x")
            check(f"granted_cannot_write_{dt.lower().replace(' ', '_')}",
                  lambda d=d: as_user(U["acc_sm"], lambda: with_request(lambda: refused(lambda: G.guard_owner_only(d), "[OWNER_ONLY]"))))
            check(f"owner_writes_{dt.lower().replace(' ', '_')}", lambda d=d: (as_user(OWNER, lambda: with_request(lambda: G.guard_owner_only(d))) is None, ""))

        # ---------------------------------------------------------------- the Insights roles: only to the owner or a person the guard lets in
        def give(target, role):
            def go():
                u = frappe.get_doc("User", target)
                u.append("roles", {"role": role})
                u.save(ignore_permissions=True)
            return as_user(OWNER, go)

        def take(target, role):
            u = frappe.get_doc("User", target)
            u.set("roles", [r for r in u.roles if r.role != role])
            u.save(ignore_permissions=True)

        check("role_refused_to_person_without_grant", lambda: refused(lambda: give(U["plain"], "Insights User"), "DASH-VIEW"))
        frappe.db.rollback()
        check("role_refused_to_d036_system_manager", lambda: refused(lambda: give(U["sysmgr"], "Insights Admin"), "COMPANY_FIGURES"))
        frappe.db.rollback()

        def granted_gets_role():
            give(U["acc_sm"], "Insights User")
            ok = "Insights User" in frappe.get_roles(U["acc_sm"])
            as_user(OWNER, lambda: take(U["acc_sm"], "Insights User"))
            frappe.db.commit()
            return ok, ""
        check("role_given_to_granted_person", granted_gets_role)
        check("owner_gives_himself_insights_admin", lambda: (give(OWNER, "Insights Admin") is None, ""))
        frappe.db.rollback()
        hr = frappe._dict(doctype="Has Role", parenttype="User", parent=U["plain"], role="Insights Admin")
        check("has_role_alone_refused_without_grant", lambda: refused(lambda: G.guard_has_role(hr), "DASH-VIEW"))

        # ---------------------------------------------------------------- the owner's private content: hook shapes (tables exist only with the add-on)
        check("query_conditions_other_doctype_empty", lambda: (G.query_conditions(U["acc_sm"], "Item") == "", ""))
        check("query_conditions_owner_empty", lambda: (G.query_conditions(OWNER, "Insights Workbook") == "", ""))
        check("query_conditions_names_owner_and_user", lambda: ((lambda c: frappe.db.escape(OWNER) in c and frappe.db.escape(U["acc_sm"]) in c)(
            G.query_conditions(U["acc_sm"], "Insights Workbook")), ""))
        if "insights" in frappe.get_installed_apps():
            _info("the add-on is installed here: content checks run in tests/lab/ins1_lab_run.py")
    finally:
        for n in list(rules):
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
        frappe.db.commit()
        check("owner_account_restored", lambda: ((OW.owner_account() or "") == (had_owner or ""), ""))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_ins1", "exec"), {"__name__": "__paris_ins1__"})
