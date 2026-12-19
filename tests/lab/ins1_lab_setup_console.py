"""INS1 lab run, console part (copied from the Insights trial's setup_console.py, 19 Dec 2026; the original is not edited).
Run in `bench --site frontend console` by tests/lab/ins1_lab_run.py, which fills in the tag and the passwords. TEST data only.
Creates the TEST users (no owner is designated here: before a designation Administrator is the owner, D-033). The Insights roles are forced
past validation (TEST ONLY, as in the trial) to see what the add-on would let a person read if the role ever reached him: the dashboards guard
(paris_erp.dash_guard) must refuse him on the request anyway, and the role guard itself is proven in tests/paris/ins1_runtime_attacks.py."""
import json

import frappe

SYS = "paris_ins1_lab"
TAG = "__TAG__"
PW = json.loads('__PW_JSON__')
COMPANY = "TEST PARIS GROUP"
BRANCH_A = "TEST-WH-BR4 - TPG"


def out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip().replace("\n", " "), flush=True)


def err(e):
    return f"{type(e).__name__}: {str(e)[:220]}".replace("\n", " ")


def mkuser(key, roles):
    email = f"ins1l.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"TEST INS1 {key}", "send_welcome_email": 0,
                        "new_password": PW[key]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def force_role(user, role):
    """TEST ONLY: put a role on a user past every validate hook (the way a careless admin script or a direct DB edit would)."""
    frappe.get_doc({"doctype": "Has Role", "parent": user, "parenttype": "User", "parentfield": "roles", "role": role}).db_insert()
    frappe.clear_cache(user=user)


def run():
    frappe.set_user("Administrator")
    import insights

    # ---------------------------------------------------------------- 1. install facts
    out("installed_on_site", "insights" in frappe.get_installed_apps(),
        f"frappe={frappe.__version__} erpnext={__import__('erpnext').__version__} insights={insights.__version__}")
    hk = frappe.get_hooks(app_name="insights")
    core_like = {k: hk.get(k) for k in ("override_doctype_class", "override_whitelisted_methods", "extend_doctype_class",
                                         "doctype_class_override", "before_request", "auth_hooks", "on_session_creation")}
    out("no_core_class_or_method_override", not any(core_like.values()), json.dumps({k: v for k, v in core_like.items() if v}))
    de = hk.get("doc_events", {})
    out("no_wildcard_doc_events", "*" not in de, f"doc_events_on={sorted(str(k) for k in de.keys())}")
    out("hooks_on_core_doctypes_listed", True,
        f"after_request={hk.get('after_request')} perm_query_on={sorted(hk.get('permission_query_conditions', {}).keys())} "
        f"has_permission_on={sorted(hk.get('has_permission', {}).keys())} doctype_js={sorted(hk.get('doctype_js', {}).keys())} "
        f"extend_bootinfo={hk.get('extend_bootinfo')} page_renderer={hk.get('page_renderer')} website_route_rules={len(hk.get('website_route_rules', []))}")
    sch = hk.get("scheduler_events", {})
    out("scheduler_jobs_listed", True, json.dumps(sch))
    cf = frappe.get_all("Custom Field", filters={"module": "Insights"}, fields=["dt", "fieldname"])
    out("custom_fields_on_core_doctypes", True, f"{[(c.dt, c.fieldname) for c in cf]}")
    tel = frappe.db.get_single_value("System Settings", "enable_telemetry")
    out("frappe_telemetry_setting", True, f"System Settings.enable_telemetry={tel} (Insights sends its events and the daily site scan through frappe.utils.telemetry, gated by this)")
    s = frappe.get_single("Insights Settings")
    out("insights_settings_defaults", True,
        f"enable_permissions={s.get('enable_permissions')} telegram_token_set={bool(s.get('telegram_api_token'))} "
        f"allow_subquery={s.get('allow_subquery')} max_export_rows={s.get('max_export_rows')}")
    ds = frappe.get_all("Insights Data Source v3", fields=["name", "is_site_db", "database_type", "type"])
    out("data_sources_after_install", True, json.dumps(ds, default=str))

    # ---------------------------------------------------------------- 2. who gets in by default
    from insights.insights.doctype.insights_team.insights_team import admin_team_members, is_admin
    from insights.permissions import check_app_permission
    holders = frappe.db.sql("select parent, role from `tabHas Role` where role in ('Insights User','Insights Admin') "
                            "and parenttype='User' and parent not like 'ins%%@example.com'")
    others = [h for h in holders if h[0] != "Administrator"]
    sysmgrs = frappe.db.sql("select count(distinct parent) from `tabHas Role` where role='System Manager' and parenttype='User' and parent not like 'ins%%@example.com'")[0][0]
    out("insights_roles_not_auto_granted_beyond_administrator", not others,
        f"holders(non-TEST)={holders} admin_team={admin_team_members()} system_managers_on_site={sysmgrs} got no Insights role")

    # ---------------------------------------------------------------- TEST users
    from paris_erp import branch as B
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST INS1 C {TAG}", "customer_type": "Individual",
                           "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    # INS1: no Insights role in the insert (the dashboards guard refuses an Insights role to a person it does not let in); forced below, TEST ONLY
    U = {"mgr_a": mkuser("mgr_a", ["PARIS Branch Manager"]), "cash_a": mkuser("cash_a", ["PARIS Cashier"]),
         "sysm": mkuser("sysm", ["System Manager"]), "owner": mkuser("owner", ["System Manager", "Accounts Manager"]), "sysi": mkuser("sysi", ["System Manager"]),
         "sysx": mkuser("sysx", ["System Manager", "Auditor", "Stock User"]),
         "iuser": mkuser("iuser", []), "acc": mkuser("acc", ["System Manager", "Accounts Manager"])}
    for key, role in (("owner", "Insights Admin"), ("sysi", "Insights User"), ("sysx", "Insights User"), ("iuser", "Insights User"), ("acc", "Insights User")):
        force_role(U[key], role)
    frappe.db.commit()
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash_acc = get_bank_cash_account("Cash", COMPANY).get("account")
    frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST INS1 A {TAG}", "company": COMPANY, "customer": cust, "warehouse": BRANCH_A,
                    "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                    "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                    "account_for_change_amount": cash_acc, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                    "applicable_for_users": [{"user": U["mgr_a"], "default": 1}, {"user": U["cash_a"], "default": 0}],
                    "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                    "paris_limit_change_reason": f"TEST INS1 profile made for the dashboards guard lab run {TAG}"}).insert(ignore_permissions=True)
    frappe.db.commit()
    B.clear_cache()
    out("test_branch_scope", B.user_branches(U["mgr_a"]) == [BRANCH_A], f"mgr_a branches={B.user_branches(U['mgr_a'])}")

    # D-032 (2): the allow-list for sales-screen users. Does PARIS refuse Insights User to a branch manager / cashier the normal way?
    for key in ("mgr_a", "cash_a"):
        try:
            frappe.get_doc("User", U[key]).add_roles("Insights User")
            frappe.db.commit()
            out(f"d032_refuses_insights_role_for_{key}", False, "add_roles went through")
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            out(f"d032_refuses_insights_role_for_{key}", True, err(e))
    # then force it (TEST ONLY), to see what Insights itself would let such a user read if the role ever reached him
    for key in ("mgr_a", "cash_a"):
        if "Insights User" not in frappe.get_roles(U[key]):
            force_role(U[key], "Insights User")
    frappe.db.commit()
    out("forced_role_for_engine_test", all("Insights User" in frappe.get_roles(U[k]) for k in ("mgr_a", "cash_a")),
        "TEST ONLY: Has Role rows written past validation for mgr_a and cash_a")

    out("system_manager_is_insights_admin_by_code", is_admin(U["sysm"]) and not check_app_permission(U["sysm"]),
        f"is_admin(sysm)={is_admin(U['sysm'])} check_app_permission(sysm)={check_app_permission(U['sysm'])} "
        f"check_app_permission(Administrator)={check_app_permission('Administrator')}")
    print("USERS " + json.dumps(U), flush=True)


run()
