"""PBT (D-072: Michael 18-19 Dec 2026 adds the branch target) on a real site: piped into `bench --site frontend console` by paris-features.yml
(fake data only, TEST users with random passwords, TEST branches made here; only CHECK / INFO lines are printed; an unexpected error prints a
FAIL line, never a traceback).
PARIS Branch Target is the owner's alone. The owner creates, reads, lists, counts, changes and deletes a target (desk getdoc, frappe.client,
reportview); set_by / set_on are the server's (a forged value is ignored); every create / change / delete is exactly one PARIS Audit Log row
that carries no figure; an overlapping period of the same branch, bad dates, a period longer than 120 days, a target of 0, negative pieces, a
warehouse that is not a PARIS branch (no enabled POS Profile, a group, an unknown name) are refused; a target is never shared (the owner
included) and keeps no Version row; its Deleted Document copy keeps no figure. A branch manager, an accountant, a cashier, a plain user, a
non-owner System Manager, a non-owner holder of the PARIS Owner role and Administrator (owner designated, D-036) cannot read, list, count,
create, change, delete, share or export a target, by API (frappe.client, REST through the request guard), reportview or desk getdoc; the
target is unchanged after every attack. Before an owner is designated, Administrator is the owner (D-033). Over HTTP (when a web server is
reachable from the console): the REST list, frappe.client.get, the desk page and a REST insert are refused for the non-owners.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
from frappe.utils import add_days, flt, now_datetime

SYS = "paris_pbt"
COMPANY = "TEST PARIS GROUP"
DT = "PARIS Branch Target"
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
        frappe.db.rollback()
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return False, "not a PermissionError: " + _err(e)
    frappe.db.rollback()
    return False, "not refused"


def invalid(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return False, "a PermissionError: " + _err(e)
    except frappe.ValidationError as e:
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return False, "not a ValidationError: " + _err(e)
    frappe.db.rollback()
    return False, "accepted"


def empty_or_refused(fn, empty):
    """A read that must give nothing: refused (PermissionError) or an answer that holds nothing."""
    try:
        r = fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return True, "refused: " + _err(e)[:120]
    frappe.db.rollback()
    return empty(r), f"answer {str(r)[:160]}"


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
        frappe.local.form_dict = frappe._dict()


def make_user(key, roles):
    email = f"pbt.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PBT {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key, is_group=0):
    parent = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 1}, pluck="name", order_by="lft asc", limit=1)[0]
    return frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"TEST PBT {key} {TAG}", "company": COMPANY, "parent_warehouse": parent,
                           "is_group": is_group}).insert(ignore_permissions=True).name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST PBT {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST PBT branch target profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def target(branch, start, end, value, pieces=0, occasion=None, **extra):
    d = {"doctype": DT, "branch": branch, "occasion": occasion or f"TEST PBT عيد {TAG}", "from_date": str(start), "to_date": str(end),
         "target_value": value, "target_pieces": pieces, "note": f"TEST PBT {TAG}"}
    d.update(extra)
    return d


def insert_as(user, values):
    def go():
        return frappe.get_doc(values).insert().name
    name = as_user(user, go)
    frappe.db.commit()
    return name


def audit_rows(name):
    return frappe.db.sql("""select event, sensitivity, details, branch from `tabPARIS Audit Log` where reference_doctype = %s and reference_name = %s
                            order by creation asc, name asc""", (DT, name), as_dict=True)


def stored(name):
    r = frappe.db.sql("""select branch, occasion, from_date, to_date, target_value, target_pieces, note, set_by, set_on, modified from `tabPARIS Branch Target`
                         where name = %s""", (name,), as_dict=True)
    return {k: str(v) for k, v in r[0].items()} if r else None


def run():
    from paris_erp import branch_target as T
    from paris_erp import clock
    from paris_erp import owner as OW
    TODAY = clock.today()
    T0 = now_datetime()
    frappe.set_user("Administrator")
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST PBT C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"mgr": make_user("mgr", ["PARIS Branch Manager"]), "acc": make_user("acc", ["Accounts Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "plain": make_user("plain", []), "sysmgr": make_user("sys", ["System Manager"]), "powner": make_user("powner", ["PARIS Owner"]),
         "owner_t": make_user("ownr", ["System Manager"])}
    WA, WB, WN = make_warehouse("A"), make_warehouse("B"), make_warehouse("N")
    WG = make_warehouse("G", is_group=1)
    PA = make_profile("A", WA, [U["cashier"], U["mgr"]], cust)
    PB = make_profile("B", WB, [U["mgr"]], cust)
    frappe.db.commit()
    _info(f"branches A={WA} B={WB} not a branch={WN} group={WG} owner={'designated' if OW.owner_account() else 'Administrator'} today={TODAY}")
    check("setup_two_branches_and_a_plain_warehouse", lambda: (T.is_branch(WA) and T.is_branch(WB) and not T.is_branch(WN) and not T.is_branch(WG), ""))

    had_owner = OW.owner_account()
    made = []
    try:
        # ---------------------------------------------------------------- D-033: before an owner is designated, Administrator is the owner
        if not had_owner:
            def admin_owner():
                n = frappe.get_doc(target(WA, add_days(TODAY, 300), add_days(TODAY, 305), 1000)).insert().name
                frappe.db.commit()
                frappe.delete_doc(DT, n)
                frappe.db.commit()
                return not frappe.db.exists(DT, n), n
            check("d033_administrator_is_the_owner_before_designation", admin_owner)
            # refused by the document hook (Frappe's "not allowed via controller permission check"), before the controller's own [OWNER_ONLY]
            check("d033_system_manager_refused_before_designation", lambda: refused(lambda: insert_as(U["sysmgr"], target(WA, add_days(TODAY, 310),
                                                                                                                       add_days(TODAY, 311), 10))))
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        else:
            _info("NOT TESTED D-033 here: an owner is already designated on this site")
        OWNER = OW.owner_account()

        # ---------------------------------------------------------------- the owner: create, read, change, delete
        forged = target(WA, add_days(TODAY, -5), add_days(TODAY, 18), 50000, 100, set_by=U["plain"], set_on="2020-01-01 00:00:00")
        T1 = insert_as(OWNER, forged)
        made.append(T1)
        s1 = stored(T1)
        check("owner_creates_a_target", lambda: (bool(s1) and flt(s1["target_value"]) == 50000 and s1["target_pieces"] == "100", str(s1)[:200]))
        check("set_by_and_set_on_are_the_servers", lambda: (s1["set_by"] == OWNER and s1["set_on"] >= str(T0)[:19], f"{s1['set_by']} {s1['set_on']}"))
        check("create_is_one_audit_row_without_figures", lambda: (lambda r: (len(r) == 1 and r[0].event == "branch_target_set" and r[0].sensitivity == "owner"
                                                                             and r[0].branch == WA and "50000" not in (r[0].details or ""), str(r)[:240]))(audit_rows(T1)))
        T2 = insert_as(OWNER, target(WB, add_days(TODAY, -5), add_days(TODAY, 18), 30000))
        made.append(T2)
        check("owner_second_branch_same_days_allowed", lambda: (bool(stored(T2)), T2))

        check("owner_reads_by_frappe_client_get", lambda: (lambda d: (flt(d.get("target_value")) == 50000, str(d.get("name"))))(
            as_user(OWNER, lambda: frappe.client.get(DT, T1))))

        def owner_getdoc():
            from frappe.desk.form import load
            as_user(OWNER, lambda: load.getdoc(DT, T1))
            docs = frappe.response.get("docs") or []
            return bool(docs) and docs[-1].get("name") == T1, str(len(docs))
        check("owner_reads_by_desk_getdoc", owner_getdoc)
        check("owner_lists", lambda: (lambda n: ({T1, T2} <= set(n), str(n)[:120]))(as_user(OWNER, lambda: frappe.get_list(DT, pluck="name", limit_page_length=0))))
        check("owner_counts", lambda: (lambda c: (c == frappe.db.count(DT) and c >= 2, f"{c} of {frappe.db.count(DT)}"))(as_user(OWNER, lambda: frappe.client.get_count(DT))))

        def owner_reportview():
            from frappe.desk import reportview

            def go():
                frappe.local.form_dict = frappe._dict(doctype=DT, fields=json.dumps([f"`tab{DT}`.`name`", f"`tab{DT}`.`target_value`"]))
                return reportview.get()
            r = as_user(OWNER, go)
            blob = json.dumps(r, default=str)
            return T1 in blob and "50000" in blob, blob[:160]
        check("owner_reads_by_reportview", owner_reportview)

        def owner_change():
            def go():
                d = frappe.get_doc(DT, T1)
                d.target_value = 60000
                d.set_by = U["plain"]
                d.save()
            as_user(OWNER, go)
            frappe.db.commit()
            s, r = stored(T1), audit_rows(T1)
            ok = (flt(s["target_value"]) == 60000 and s["set_by"] == OWNER and len(r) == 2 and r[1].event == "branch_target_changed"
                  and json.loads(r[1].details).get("fields") == ["target_value"] and "60000" not in (r[1].details or ""))
            return ok, f"{s['set_by']} {len(r)} {str(r[-1:])[:200]}"
        check("owner_changes_one_audit_row_set_by_forced", owner_change)

        def owner_noop():
            as_user(OWNER, lambda: frappe.get_doc(DT, T1).save())
            frappe.db.commit()
            return len(audit_rows(T1)) == 2, str(len(audit_rows(T1)))
        check("owner_save_without_change_writes_no_row", owner_noop)

        # ---------------------------------------------------------------- the rules
        check("overlap_same_branch_refused", lambda: invalid(lambda: insert_as(OWNER, target(WA, add_days(TODAY, 10), add_days(TODAY, 30), 5000)), "OVERLAP"))
        check("overlap_on_the_last_day_refused", lambda: invalid(lambda: insert_as(OWNER, target(WA, add_days(TODAY, 18), add_days(TODAY, 25), 5000)), "OVERLAP"))
        T3 = insert_as(OWNER, target(WA, add_days(TODAY, 19), add_days(TODAY, 25), 5000))
        made.append(T3)
        check("next_period_same_branch_allowed", lambda: (bool(stored(T3)), T3))

        def move_into():
            def go():
                d = frappe.get_doc(DT, T3)
                d.from_date = str(add_days(TODAY, 15))
                d.save()
            as_user(OWNER, go)
        check("change_into_an_overlap_refused", lambda: invalid(move_into, "OVERLAP"))
        check("bad_dates_refused", lambda: invalid(lambda: insert_as(OWNER, target(WA, add_days(TODAY, 60), add_days(TODAY, 59), 5000)), "BAD_DATES"))
        check("period_of_121_days_refused", lambda: invalid(lambda: insert_as(OWNER, target(WA, add_days(TODAY, 200), add_days(TODAY, 320), 5000)), "PERIOD_TOO_LONG"))
        check("target_of_zero_refused", lambda: invalid(lambda: insert_as(OWNER, target(WA, add_days(TODAY, 200), add_days(TODAY, 201), 0))))
        check("target_negative_refused", lambda: invalid(lambda: insert_as(OWNER, target(WA, add_days(TODAY, 200), add_days(TODAY, 201), -5)), "BAD_TARGET"))
        check("negative_pieces_refused", lambda: invalid(lambda: insert_as(OWNER, target(WA, add_days(TODAY, 200), add_days(TODAY, 201), 10, -3))))
        check("warehouse_not_a_branch_refused", lambda: invalid(lambda: insert_as(OWNER, target(WN, add_days(TODAY, 200), add_days(TODAY, 201), 10)), "BAD_BRANCH"))
        check("group_warehouse_refused", lambda: invalid(lambda: insert_as(OWNER, target(WG, add_days(TODAY, 200), add_days(TODAY, 201), 10))))
        check("unknown_warehouse_refused", lambda: invalid(lambda: insert_as(OWNER, target(f"NO-SUCH-WH-{TAG}", add_days(TODAY, 200), add_days(TODAY, 201), 10))))
        check("no_occasion_refused", lambda: invalid(lambda: insert_as(OWNER, target(WA, add_days(TODAY, 200), add_days(TODAY, 201), 10, occasion="  "))))

        # ---------------------------------------------------------------- never shared, no change history
        check("owner_share_refused", lambda: refused(lambda: as_user(OWNER, lambda: frappe.share.add(DT, T1, user=U["acc"], read=1))))
        check("docshare_insert_refused_even_ignore_permissions", lambda: refused(lambda: frappe.get_doc({"doctype": "DocShare", "share_doctype": DT, "share_name": T1,
                                                                                                         "user": U["acc"], "read": 1}).insert(ignore_permissions=True),
                                                                                  "PBT_NO_SHARE"))
        check("version_row_refused", lambda: refused(lambda: frappe.get_doc({"doctype": "Version", "ref_doctype": DT, "docname": T1,
                                                                             "data": json.dumps({"changed": [["target_value", 1, 2]]})}).insert(ignore_permissions=True),
                                                     "PBT_NO_HISTORY"))
        check("no_version_rows_kept", lambda: (frappe.db.count("Version", {"ref_doctype": DT}) == 0, str(frappe.db.count("Version", {"ref_doctype": DT}))))
        check("no_docshare_rows", lambda: (frappe.db.count("DocShare", {"share_doctype": DT}) == 0, ""))

        # ---------------------------------------------------------------- the attacks: nobody but the owner
        before = stored(T1)
        n_before = frappe.db.count(DT)
        routes = (("rest_list", f"/api/resource/{DT}", {}), ("rest_doc", f"/api/resource/{DT}/{T1}", {}),
                  ("rest_v2", f"/api/v2/document/{DT}/{T1}", {}), ("rest_quoted", "/api/resource/PARIS%20Branch%20Target", {}),
                  ("client_get", "/api/method/frappe.client.get", {"doctype": DT, "name": T1}),
                  ("client_get_list", "/api/method/frappe.client.get_list", {"doctype": DT}),
                  ("client_get_count", "/api/method/frappe.client.get_count", {"doctype": DT}),
                  ("client_get_value", "/api/method/frappe.client.get_value", {"doctype": DT, "fieldname": "target_value", "filters": T1}),
                  ("reportview", "/api/method/frappe.desk.reportview.get", {"doctype": DT}),
                  ("reportview_count", "/api/method/frappe.desk.reportview.get_count", {"doctype": DT}),
                  ("export", "/api/method/frappe.desk.reportview.export_query", {"doctype": DT, "file_format_type": "CSV"}),
                  ("data_export", "/api/method/frappe.core.doctype.data_export.exporter.export_data", {"doctype": DT, "with_data": "1"}),
                  ("getdoc", "/api/method/frappe.desk.form.load.getdoc", {"doctype": DT, "name": T1}),
                  ("desk_page", "/app/paris-branch-target", {}), ("desk_form", f"/app/paris-branch-target/{T1}", {}),
                  ("desk16_page", "/desk/paris-branch-target", {}), ("desk16_new", "/desk/paris-branch-target/new", {}),
                  ("share", "/api/method/frappe.share.add", {"doctype": DT, "name": T1, "user": U["plain"]}),
                  ("fields_in_text", "/api/method/frappe.client.get_list", {"doctype": "Warehouse", "fields": json.dumps([f"`tab{DT}`.`target_value`"])}),
                  ("insert", "/api/method/frappe.client.insert", {"doc": json.dumps({"doctype": DT, "branch": WA})}))
        attackers = [(k, U[k]) for k in ("mgr", "acc", "cashier", "plain", "sysmgr", "powner")]
        for key, user in attackers:
            check(f"{key}_list_hook_closed", lambda user=user: (T.q_target(user) == "1=0", ""))
            check(f"{key}_read_frappe_client_refused", lambda user=user: refused(lambda: as_user(user, lambda: frappe.client.get(DT, T1))))

            def getdoc(user=user):
                from frappe.desk.form import load
                frappe.response["docs"] = []
                r = refused(lambda: as_user(user, lambda: load.getdoc(DT, T1)))
                return r[0] and not frappe.response.get("docs"), r[1]
            check(f"{key}_desk_getdoc_refused", getdoc)
            check(f"{key}_list_gives_nothing", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.get_list(DT, pluck="name", limit_page_length=0)),
                                                                                  lambda r: T1 not in (r or []) and T2 not in (r or [])))
            check(f"{key}_count_gives_nothing", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.client.get_count(DT)), lambda r: not r))

            def rv(user=user):
                from frappe.desk import reportview

                def go():
                    frappe.local.form_dict = frappe._dict(doctype=DT, fields=json.dumps([f"`tab{DT}`.`name`", f"`tab{DT}`.`target_value`"]))
                    return reportview.get()
                return empty_or_refused(lambda: as_user(user, go), lambda r: T1 not in json.dumps(r, default=str) and "60000" not in json.dumps(r, default=str))
            check(f"{key}_reportview_gives_nothing", rv)
            check(f"{key}_create_refused", lambda user=user: refused(lambda: insert_as(user, target(WB, add_days(TODAY, 400), add_days(TODAY, 401), 7))))

            def change(user=user):
                def go():
                    d = frappe.get_doc(DT, T1)
                    d.target_value = 1
                    d.save()
                return as_user(user, go)
            check(f"{key}_change_refused", lambda change=change: refused(change))
            check(f"{key}_delete_refused", lambda user=user: refused(lambda: as_user(user, lambda: frappe.delete_doc(DT, T1))))
            check(f"{key}_share_refused", lambda user=user: refused(lambda: as_user(user, lambda: frappe.share.add(DT, T1, user=user, read=1))))
            check(f"{key}_export_permission_false", lambda user=user: (not frappe.has_permission(DT, "export", doc=T1, user=user)
                                                                       and not frappe.has_permission(DT, "read", doc=T1, user=user), ""))
            for label, path, fd in routes:
                check(f"{key}_route_{label}_refused", lambda user=user, path=path, fd=fd: refused(lambda: T.refuse_request(user, path, fd), "OWNER_ONLY"))
            check(f"{key}_route_other_doctype_open", lambda user=user: (T.refuse_request(user, "/api/resource/Item", {}) is None, ""))

        # Administrator once an owner is designated (D-036): he skips the permission hooks; the controller and the request guard refuse him
        check("administrator_list_hook_closed", lambda: (T.q_target("Administrator") == "1=0", ""))
        check("administrator_lists_nothing", lambda: (lambda r: (T1 not in r and T2 not in r, str(r)[:100]))(frappe.get_list(DT, pluck="name", limit_page_length=0)))
        check("administrator_counts_nothing", lambda: (lambda c: (not c, str(c)))(frappe.client.get_count(DT)))
        check("administrator_create_refused", lambda: refused(lambda: frappe.get_doc(target(WB, add_days(TODAY, 400), add_days(TODAY, 401), 7)).insert(), "OWNER_ONLY"))
        check("administrator_create_refused_ignore_permissions", lambda: refused(lambda: frappe.get_doc(target(WB, add_days(TODAY, 400), add_days(TODAY, 401), 7)).insert(
            ignore_permissions=True), "OWNER_ONLY"))

        def admin_change():
            d = frappe.get_doc(DT, T1)
            d.target_value = 2
            d.flags.ignore_permissions = True
            d.save()
        check("administrator_change_refused", lambda: refused(admin_change, "OWNER_ONLY"))
        check("administrator_delete_refused", lambda: refused(lambda: frappe.delete_doc(DT, T1, ignore_permissions=True), "OWNER_ONLY"))
        check("administrator_rename_refused", lambda: refused(lambda: frappe.rename_doc(DT, T1, f"PBT-X-{TAG}", force=True)))
        check("administrator_share_refused", lambda: refused(lambda: frappe.share.add(DT, T1, user=U["plain"], read=1)))
        for label, path, fd in routes:
            check(f"administrator_route_{label}_refused", lambda path=path, fd=fd: refused(lambda: T.refuse_request("Administrator", path, fd), "OWNER_ONLY"))
        for label, path, fd in routes:
            check(f"owner_route_{label}_open", lambda path=path, fd=fd: (T.refuse_request(OWNER, path, fd) is None, ""))
        check("request_guard_registered", lambda: ("paris_erp.branch_target.before_request" in frappe.get_hooks("before_request")
                                                   and "paris_erp.branch_target.after_auth" in frappe.get_hooks("auth_hooks")
                                                   and "paris_erp.branch_target.has_permission" in frappe.get_hooks("has_permission").get(DT, [])
                                                   and "paris_erp.branch_target.q_target" in frappe.get_hooks("permission_query_conditions").get(DT, []), ""))
        check("attacks_changed_nothing", lambda: (stored(T1) == before and frappe.db.count(DT) == n_before and frappe.db.count("DocShare", {"share_doctype": DT}) == 0,
                                                  f"{before} -> {stored(T1)}"[:240]))

        http_checks(OWNER, U, T1, WA)
        check("http_changed_nothing", lambda: (stored(T1) == before and frappe.db.count(DT) == n_before, f"{n_before} -> {frappe.db.count(DT)}"))

        # ---------------------------------------------------------------- the owner deletes: one audit row, no figure left in Deleted Document
        def owner_delete():
            as_user(OWNER, lambda: frappe.delete_doc(DT, T3))
            frappe.db.commit()
            r = audit_rows(T3)
            dd = frappe.get_all("Deleted Document", filters={"deleted_doctype": DT, "deleted_name": T3}, pluck="data")
            data = json.loads(dd[0]) if dd else {}
            ok = (not frappe.db.exists(DT, T3) and len(r) == 2 and r[-1].event == "branch_target_deleted" and "5000" not in (r[-1].details or "")
                  and bool(dd) and not data.get("target_value") and not data.get("branch") and not data.get("occasion"))
            return ok, f"{len(r)} rows; {str(data)[:160]}"
        check("owner_deletes_one_audit_row_no_figure_in_deleted_document", owner_delete)
        made.remove(T3)
    finally:
        for n in made:
            try:
                if frappe.db.exists(DT, n):
                    as_user(OW.owner_account() or "Administrator", lambda n=n: frappe.delete_doc(DT, n))
                    frappe.db.commit()
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                _info(f"target {n} not removed: {_err(e)}")
        for p in (PA, PB):          # the TEST branches of this run stop being branches
            try:
                frappe.db.set_value("POS Profile", p, "disabled", 1, update_modified=False)
            except Exception as e:  # noqa: BLE001
                _info(f"profile {p} not disabled: {_err(e)}")
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


def http_checks(OWNER, U, T1, WA):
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

    def login(user):
        s = requests.Session()
        s.post(url + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        return s
    rest = url + "/api/resource/" + DT
    for key in ("sysmgr", "acc", "mgr", "plain", "powner"):
        s = login(U[key])
        r1 = s.get(rest, params={"fields": json.dumps(["name", "target_value"])}, timeout=60)
        check(f"http_{key}_rest_list_refused", lambda r1=r1: (r1.status_code == 403 and T1 not in r1.text and "60000" not in r1.text, r1.status_code))
        r2 = s.get(url + "/api/method/frappe.client.get", params={"doctype": DT, "name": T1}, timeout=60)
        check(f"http_{key}_client_get_refused", lambda r2=r2: (r2.status_code == 403 and "60000" not in r2.text, r2.status_code))
        r3 = s.get(url + "/app/paris-branch-target", allow_redirects=False, timeout=60)
        check(f"http_{key}_desk_page_refused", lambda r3=r3: (r3.status_code == 403, r3.status_code))
        r5 = s.get(url + "/desk/paris-branch-target", allow_redirects=False, timeout=60)          # Frappe 16's desk path (/app redirects to it)
        check(f"http_{key}_desk16_page_refused", lambda r5=r5: (r5.status_code == 403, r5.status_code))
        r4 = s.post(rest, json={"branch": WA, "occasion": "x", "from_date": "2099-01-01", "to_date": "2099-01-02", "target_value": 5}, timeout=60)
        check(f"http_{key}_rest_insert_refused", lambda r4=r4: (r4.status_code == 403, r4.status_code))
    if OWNER in PW:
        so = login(OWNER)
        ro = so.get(rest, params={"fields": json.dumps(["name", "target_value"]), "limit_page_length": 0}, timeout=60)
        check("http_owner_rest_list_200", lambda: (ro.status_code == 200 and T1 in ro.text, ro.status_code))
        rp = so.get(url + "/app/paris-branch-target", allow_redirects=False, timeout=60)          # the link of the question: /app redirects to /desk
        check("http_owner_desk_link_redirects_to_desk", lambda: (rp.status_code in (301, 302) and "/desk/paris-branch-target" in rp.headers.get("Location", ""),
                                                                f"{rp.status_code} {rp.headers.get('Location')}"))
        rd = so.get(url + "/desk/paris-branch-target/new", allow_redirects=False, timeout=60)
        check("http_owner_desk_form_200", lambda: (rd.status_code == 200, rd.status_code))
    else:
        _info("NOT TESTED over HTTP for the owner: the designated owner is not a TEST user of this run")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_pbt_runtime", "exec"), {"__name__": "__paris_pbt__"})

print("INFO paris_pbt end of script", flush=True)
