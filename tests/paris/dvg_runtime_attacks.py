"""DVG (D-098, Michael 11 Dec): the change history (Version rows) of PARIS Settings is the owner's alone. Piped into `bench --site frontend console`
by paris-features.yml (fake data only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line,
never a traceback).
Proven leak this answers (F9 CI): a System Manager who is not the owner, with the owner designated, read every Version row of PARIS Settings through
frappe.get_list("Version", filters={"ref_doctype": "PARIS Settings"}, fields=["data"]).
Checks, with an owner designated and Version rows written by the owner's own changes of PARIS Settings (with fresh reasons):
- a non-owner System Manager: 0 rows by get_list / get_all through frappe.client.get_list, by frappe.desk.reportview.get, by a filter the route guard
  cannot read (like); refused by name (frappe.client.get, getdoc of the Version); no count or group-by count; no version in the PARIS Settings form's
  docinfo (getdoc / get_docinfo, and any other whitelisted docinfo / activity getter of this Frappe); the route guard refuses each route;
- Administrator: the same (lists by the query condition, names and routes by the route guard D-036, docinfo by the wrapper);
- an accountant (Accounts Manager, reads PARIS Settings): no version in the form's docinfo, the document itself still opens;
- positive controls: the owner reads the rows and sees them in the docinfo; Version rows of an ordinary doctype (Customer) stay readable to the
  System Manager; the route guard passes a Customer history request;
- the other PARIS doctypes with track_changes 1: decided by test whether their history shows anything the non-owner System Manager cannot read in the
  document itself (INFO line per doctype; FAIL when a history is visible while the document is not).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import cint

SYS = "paris_dvg"
SETTINGS = "PARIS Settings"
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


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def make_user(key, roles):
    email = f"dvg.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"DVG {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def empty_or_refused(fn, names):
    """A list call that answers no row of `names` (or is refused) passes; the detail says which."""
    try:
        rows = fn()
    except frappe.PermissionError as e:
        return True, "refused: " + _err(e)
    got = {r.get("name") if isinstance(r, dict) else r for r in (rows or [])}
    leaked = sorted(got & set(names))
    return not leaked, f"rows={len(rows or [])} leaked={leaked}"


def with_form(fd, fn):
    old = frappe.local.form_dict
    frappe.local.form_dict = frappe._dict(fd)
    try:
        return fn()
    finally:
        frappe.local.form_dict = old


def route_call(cmd, **kw):
    """The method a request to /api/method/<cmd> runs: the override_whitelisted_methods hook first (as frappe.handler.execute_cmd), then frappe.call
    with the form. The response is reset first so that only this call's docinfo is read."""
    target = cmd
    for hook in reversed(frappe.get_hooks("override_whitelisted_methods", {}).get(cmd, [])):
        target = hook
        break
    frappe.local.response = frappe._dict({"docs": []})
    fn = frappe.get_attr(target)
    result = with_form(dict(kw, cmd=cmd), lambda: frappe.call(fn, **kw))
    return result, frappe.local.response


def dumped(*objs):
    return json.dumps([o for o in objs], default=str)


def run():
    from paris_erp import owner as OW
    try:
        from paris_erp import version_guard as VG
    except ImportError as e:      # tests first: before the guard exists every check that needs it fails on its own line
        VG = None
        _info(f"no guard module yet: {_err(e)}")
    frappe.set_user("Administrator")
    U = {"sysmgr": make_user("sys", ["System Manager"]), "acc": make_user("acc", ["Accounts Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST DVG C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True)
    cust.customer_name = f"TEST DVG C {TAG} renamed"
    cust.save(ignore_permissions=True)
    V_CU = frappe.get_all("Version", filters={"ref_doctype": "Customer", "docname": cust.name}, pluck="name")
    if not V_CU:
        v = frappe.get_doc({"doctype": "Version", "ref_doctype": "Customer", "docname": cust.name, "data": json.dumps({"changed": [["customer_name", "a", "b"]]})})
        v.insert(ignore_permissions=True)
        V_CU = [v.name]
        _info("Customer wrote no Version row of its own here: a fake one is used for the control")
    frappe.db.commit()
    had_owner = frappe.db.get_single_value(SETTINGS, "owner_account")
    days0 = cint(frappe.db.get_single_value(SETTINGS, "mutual_approval_window_days"))
    R1 = f"TEST DVG first change of run {TAG} history marker {secrets.token_hex(4)}"
    R2 = f"TEST DVG second change of run {TAG} {secrets.token_hex(4)}"
    try:
        if not had_owner:
            frappe.db.set_single_value(SETTINGS, "owner_account", U["owner_t"], update_modified=False)     # for this run only
            frappe.clear_document_cache(SETTINGS, SETTINGS)
            frappe.db.commit()
        OWNER = OW.owner_account()
        check("owner_designated_for_this_run", lambda: (bool(OWNER) and OWNER != "Administrator", str(OWNER)))
        _info(f"owner={'the run owner' if OWNER == U['owner_t'] else 'already designated'} guarded={list(getattr(VG, 'GUARDED', ()))}")
        before = set(frappe.get_all("Version", filters={"ref_doctype": SETTINGS}, pluck="name"))

        def owner_change(days, reason):
            s = frappe.get_single(SETTINGS)
            s.mutual_approval_window_days = days
            s.limit_change_reason = reason
            s.save(ignore_permissions=True)
            return True
        check("owner_changes_settings_first", lambda: as_user(OWNER, lambda: owner_change(max(1, days0) + 1, R1)))
        check("owner_changes_settings_second", lambda: as_user(OWNER, lambda: owner_change(max(1, days0) + 2, R2)))
        frappe.db.commit()
        V_PS = sorted(set(frappe.get_all("Version", filters={"ref_doctype": SETTINGS}, pluck="name")) - before)
        all_ps = frappe.get_all("Version", filters={"ref_doctype": SETTINGS}, pluck="name")
        check("owner_changes_wrote_version_rows", lambda: (len(V_PS) >= 2 and bool(frappe.get_all("Version", filters={"name": ["in", V_PS], "data": ["like", f"%{R1}%"]})),
                                                            f"new={len(V_PS)} stored={len(all_ps)}"))

        def lst(user, filters, fields=("name", "data"), fn="get_list"):
            return as_user(user, lambda: getattr(frappe, fn)("Version", filters=filters, fields=list(fields), limit_page_length=0)) if fn == "get_list" \
                else as_user(user, lambda: frappe.client.get_list("Version", filters=filters, fields=list(fields), limit_page_length=0))
        # ------------------------------------------------------------ positive controls first
        if OWNER == U["owner_t"]:
            check("owner_reads_settings_history_positive_control", lambda: (set(V_PS) <= {x.name for x in lst(OWNER, {"ref_doctype": SETTINGS})},
                                                                              f"rows={len(lst(OWNER, {'ref_doctype': SETTINGS}))}"))
            check("owner_reads_by_name_positive_control", lambda: as_user(OWNER, lambda: frappe.client.get("Version", V_PS[0])["ref_doctype"] == SETTINGS))
            check("owner_route_passes_positive_control", lambda: VG.refuse_request(OWNER, "/api/resource/Version", {
                "filters": json.dumps([["ref_doctype", "=", SETTINGS]]), "fields": json.dumps(["data"])}) is None)

            def owner_docinfo():
                _, resp = as_user(OWNER, lambda: route_call("frappe.desk.form.load.getdoc", doctype=SETTINGS, name=SETTINGS))
                return R1 in dumped(resp.get("docinfo")), f"docinfo keys={sorted((resp.get('docinfo') or {}).keys())[:12]}"
            check("owner_sees_history_in_form_positive_control", owner_docinfo)

            def owner_timeline():
                res, resp = as_user(OWNER, lambda: route_call("frappe.desk.form.activity.get_activity_timeline", doctype=SETTINGS, name=SETTINGS))
                text = dumped(res, resp)
                return any(n in text for n in V_PS), f"names={sum(n in text for n in V_PS)}"
            if frappe.get_hooks("override_whitelisted_methods", {}).get("frappe.desk.form.activity.get_activity_timeline") or _has("frappe.desk.form.activity", "get_activity_timeline"):
                check("owner_sees_history_in_timeline_positive_control", owner_timeline)
        check("customer_history_readable_to_sysmgr_positive_control", lambda: set(V_CU) <= {x.name for x in lst(U["sysmgr"], {"ref_doctype": "Customer"})})
        check("customer_history_by_name_to_sysmgr_positive_control", lambda: as_user(U["sysmgr"], lambda: frappe.client.get("Version", V_CU[0])["ref_doctype"] == "Customer"))
        check("customer_history_count_to_sysmgr_positive_control", lambda: (lambda n: (cint(n) >= 1, str(n)))(
            as_user(U["sysmgr"], lambda: frappe.client.get_count("Version", filters={"ref_doctype": "Customer"}))))
        check("route_guard_passes_customer_history_positive_control", lambda: VG.refuse_request(U["sysmgr"], "/api/resource/Version", {
            "filters": json.dumps([["ref_doctype", "=", "Customer"]]), "fields": json.dumps(["data"])}) is None)
        check("route_guard_passes_customer_version_by_name_positive_control", lambda: VG.refuse_request(U["sysmgr"], f"/api/resource/Version/{V_CU[0]}", {}) is None)
        check("accountant_still_opens_settings_positive_control", lambda: (lambda r: (any(getattr(d, "name", None) == SETTINGS or (isinstance(d, dict) and d.get("name") == SETTINGS)
                                                                                      for d in (r[1].get("docs") or [])), "docs"))(
            as_user(U["acc"], lambda: route_call("frappe.desk.form.load.getdoc", doctype=SETTINGS, name=SETTINGS))))
        # ------------------------------------------------------------ a non-owner System Manager
        sm = U["sysmgr"]
        check("sysmgr_get_list_settings_history_empty", lambda: empty_or_refused(lambda: lst(sm, {"ref_doctype": SETTINGS}), all_ps))
        check("sysmgr_client_get_list_settings_history_empty", lambda: empty_or_refused(lambda: lst(sm, {"ref_doctype": SETTINGS}, fn="client"), all_ps))
        check("sysmgr_get_list_by_docname_empty", lambda: empty_or_refused(lambda: lst(sm, {"docname": SETTINGS}), all_ps))
        check("sysmgr_get_list_like_filter_empty", lambda: empty_or_refused(lambda: lst(sm, [["ref_doctype", "like", "%ARIS Sett%"]]), all_ps))
        check("sysmgr_get_list_unfiltered_has_no_settings_row", lambda: empty_or_refused(lambda: lst(sm, {"name": ["in", V_PS]}), all_ps))
        def reportview_rows(user, filters):
            fd = {"doctype": "Version", "fields": json.dumps(["name", "data"]), "filters": json.dumps(filters)}
            r = as_user(user, lambda: with_form(fd, lambda: frappe.call(frappe.get_attr("frappe.desk.reportview.get"), **fd)))
            if isinstance(r, dict):
                return [dict(zip([k.split(".")[-1].strip("`") for k in (r.get("keys") or [])], v)) for v in (r.get("values") or [])]
            return list(r or [])
        check("customer_history_by_reportview_positive_control", lambda: (lambda rows: (set(V_CU) <= {x.get("name") for x in rows}, f"rows={len(rows)}"))(
            reportview_rows(U["sysmgr"], {"ref_doctype": "Customer"})))
        check("sysmgr_reportview_get_empty", lambda: empty_or_refused(lambda: reportview_rows(sm, {"ref_doctype": SETTINGS}), all_ps))
        check("sysmgr_refused_by_name_client_get", lambda: as_user(sm, lambda: refused(lambda: frappe.client.get("Version", V_PS[0]))))
        check("sysmgr_refused_by_name_getdoc", lambda: as_user(sm, lambda: refused(lambda: route_call("frappe.desk.form.load.getdoc", doctype="Version", name=V_PS[0]))))
        check("sysmgr_refused_get_value_by_name", lambda: as_user(sm, lambda: (lambda rr: (rr[0] or not frappe.client.get_value("Version", "data", V_PS[0]), rr[1]))(
            refused(lambda: frappe.client.get_value("Version", "data", V_PS[0])))))

        def count_none(user):
            def go():
                n = cint(frappe.client.get_count("Version", filters={"ref_doctype": SETTINGS}))
                return n == 0, f"count={n}"
            try:
                return as_user(user, go)
            except frappe.PermissionError as e:
                return True, "refused: " + _err(e)
        check("sysmgr_count_of_settings_history_zero", lambda: count_none(sm))

        def group_none(user):
            errors = []
            for spec in ([{"COUNT": "*", "as": "n"}], ["count(name) as n"], ["count(*) as n"]):
                def go(spec=spec):
                    rows = frappe.get_list("Version", filters={"ref_doctype": ["in", [SETTINGS, "Customer"]]}, fields=["ref_doctype"] + spec,
                                           group_by="ref_doctype", limit_page_length=0)
                    bad = [r for r in rows if r.get("ref_doctype") == SETTINGS]
                    good = [r for r in rows if r.get("ref_doctype") == "Customer"]
                    return not bad and bool(good), f"spec={spec} rows={[dict(r) for r in rows][:4]}"
                try:
                    return as_user(user, go)
                except frappe.PermissionError as e:
                    return True, "refused: " + _err(e)
                except Exception as e:  # noqa: BLE001  (a syntax this Frappe does not take: the next one)
                    errors.append(_err(e)[:80])
            return False, f"no aggregate syntax ran: {errors}"
        check("sysmgr_group_by_count_has_no_settings_group", lambda: group_none(sm))

        def frappe_group_by_count(user):
            fn = frappe.get_attr("frappe.desk.listview.get_group_by_count")

            def n_of(ref_dt):
                rows = as_user(user, lambda: frappe.call(fn, doctype="Version", current_filters=json.dumps([["Version", "ref_doctype", "=", ref_dt]]), field="ref_doctype"))
                return sum(cint((r or {}).get("count")) for r in (rows or []) if isinstance(r, dict)), rows
            control = n_of("Customer")
            try:
                n, rows = n_of(SETTINGS)
            except frappe.PermissionError as e:
                return control[0] > 0, "refused: " + _err(e)
            return n == 0 and control[0] > 0, f"settings={rows} customer_count={control[0]}"
        check("sysmgr_listview_group_by_count_zero", lambda: frappe_group_by_count(sm))

        def docinfo_clean(user, cmd, **kw):
            def go():
                res, resp = route_call(cmd, **kw)
                text = dumped(res, resp)
                vs = (resp.get("docinfo") or {}).get("versions")
                hit = [n for n in V_PS if n in text]
                at = text.find(hit[0]) if hit else -1
                return (R1 not in text and not vs and not hit,
                        f"versions={len(vs or [])} marker={'yes' if R1 in text else 'no'} names={len(hit)} near={text[max(0, at - 160):at + 40] if hit else ''}")
            try:
                return as_user(user, go)
            except frappe.PermissionError as e:
                return True, "refused: " + _err(e)
        check("sysmgr_form_getdoc_shows_no_history", lambda: docinfo_clean(sm, "frappe.desk.form.load.getdoc", doctype=SETTINGS, name=SETTINGS))
        check("sysmgr_form_get_docinfo_shows_no_history", lambda: docinfo_clean(sm, "frappe.desk.form.load.get_docinfo", doctype=SETTINGS, name=SETTINGS))
        check("accountant_form_getdoc_shows_no_history", lambda: docinfo_clean(U["acc"], "frappe.desk.form.load.getdoc", doctype=SETTINGS, name=SETTINGS))
        check("administrator_form_getdoc_shows_no_history", lambda: docinfo_clean("Administrator", "frappe.desk.form.load.getdoc", doctype=SETTINGS, name=SETTINGS))
        # any other whitelisted getter of the form modules that takes a doctype and a name (Frappe 16 activity / docinfo helpers): no history either
        import inspect
        seen = []
        for mod in ("frappe.desk.form.load", "frappe.desk.form.activity", "frappe.desk.form.utils"):
            try:
                m = frappe.get_module(mod)
            except Exception:  # noqa: BLE001
                continue
            for fname, fn in sorted(vars(m).items()):
                if not callable(fn) or getattr(fn, "__module__", "") != mod or fn not in frappe.whitelisted or not fname.startswith(("get", "load")):
                    continue
                if f"{mod}.{fname}" in ("frappe.desk.form.load.getdoc", "frappe.desk.form.load.get_docinfo"):
                    continue
                try:
                    params = list(inspect.signature(fn).parameters)
                except (TypeError, ValueError):
                    continue
                if "doctype" not in params or not ({"name", "docname"} & set(params)):
                    continue
                kw = {"doctype": SETTINGS, ("name" if "name" in params else "docname"): SETTINGS}
                kw.update({p: v for p, v in (("start", 0), ("limit", 20), ("page_length", 20)) if p in params})
                seen.append(f"{mod}.{fname}")
                check(f"sysmgr_{mod.rsplit('.', 1)[1]}_{fname}_shows_no_history", lambda c=f"{mod}.{fname}", kw=kw: docinfo_clean(sm, c, **kw))
        _info(f"other form getters with doctype and name: {seen}")
        # ------------------------------------------------------------ the route guard (Administrator skips the has_permission hook: D-036)
        routes = (("rest_name", f"/api/resource/Version/{V_PS[0]}", {}),
                  ("v2_document", f"/api/v2/document/Version/{V_PS[0]}", {}),
                  ("client_get", "/api/method/frappe.client.get", {"doctype": "Version", "name": V_PS[0]}),
                  ("client_get_value", "/api/method/frappe.client.get_value", {"doctype": "Version", "fieldname": "data", "filters": V_PS[0]}),
                  ("getdoc_version", "/api/method/frappe.desk.form.load.getdoc", {"doctype": "Version", "name": V_PS[0]}),
                  ("printview", "/printview", {"doctype": "Version", "name": V_PS[0]}),
                  ("rest_filter", "/api/resource/Version", {"filters": json.dumps([["ref_doctype", "=", SETTINGS]]), "fields": json.dumps(["data"])}),
                  ("client_get_list", "/api/method/frappe.client.get_list", {"doctype": "Version", "filters": json.dumps({"ref_doctype": SETTINGS})}),
                  ("reportview", "/api/method/frappe.desk.reportview.get", {"doctype": "Version", "filters": json.dumps({"ref_doctype": SETTINGS})}),
                  ("count", "/api/method/frappe.client.get_count", {"doctype": "Version", "filters": json.dumps({"docname": SETTINGS})}),
                  ("cmd_form", "/", {"cmd": "frappe.client.get_list", "doctype": "Version", "filters": json.dumps([["ref_doctype", "=", SETTINGS]])}))
        for who in ("sysmgr", "Administrator"):
            user = U["sysmgr"] if who == "sysmgr" else "Administrator"
            for label, path, fd in routes:
                check(f"route_{label}_refused_{who}", lambda user=user, path=path, fd=fd: refused(lambda: VG.refuse_request(user, path, fd), "VERSION_HISTORY"))
        # Administrator by list: the query condition applies to him too
        check("administrator_get_list_settings_history_empty", lambda: empty_or_refused(lambda: lst("Administrator", {"ref_doctype": SETTINGS}), all_ps))
        check("administrator_count_of_settings_history_zero", lambda: count_none("Administrator"))
        check("administrator_still_reads_customer_history_positive_control", lambda: set(V_CU) <= {x.name for x in lst("Administrator", {"ref_doctype": "Customer"})})
        # the has_permission hook as such (Administrator skips it in Frappe; the route guard is his)
        check("hook_refuses_sysmgr", lambda: VG.version_permission(frappe.get_doc("Version", V_PS[0]), "read", user=sm) is False)
        check("hook_no_objection_customer_positive_control", lambda: VG.version_permission(frappe.get_doc("Version", V_CU[0]), "read", user=sm) is True)
        # ------------------------------------------------------------ shares: a DocShare opens a document past the hook (F9 / F11 lesson); none of this history
        import frappe.share

        def share_customer_version():
            frappe.share.add("Version", V_CU[0], sm, read=1, notify=0)
            ok = bool(frappe.db.exists("DocShare", {"share_doctype": "Version", "share_name": V_CU[0], "user": sm}))
            frappe.share.remove("Version", V_CU[0], sm)
            return ok, "shared then removed"
        check("share_of_customer_version_works_positive_control", share_customer_version)
        check("share_of_settings_version_refused_administrator", lambda: refused(lambda: frappe.share.add("Version", V_PS[0], sm, read=1, notify=0), "VERSION_HISTORY"))
        check("docshare_insert_of_settings_version_refused", lambda: refused(lambda: frappe.get_doc({"doctype": "DocShare", "share_doctype": "Version", "share_name": V_PS[0],
                                                                                                         "user": sm, "read": 1}).insert(ignore_permissions=True), "VERSION_HISTORY"))
        if OWNER == U["owner_t"]:
            check("share_of_settings_version_refused_owner_too", lambda: as_user(OWNER, lambda: refused(lambda: frappe.share.add("Version", V_PS[0], sm, read=1, notify=0))))
        check("no_share_of_settings_history_stored", lambda: (not frappe.db.exists("DocShare", {"share_doctype": "Version", "share_name": ["in", V_PS]}), "none"))
        check("sysmgr_unfiltered_list_after_share_attempts_has_no_settings_row", lambda: empty_or_refused(lambda: lst(sm, {}, fields=("name",)), all_ps))
        # ------------------------------------------------------------ the other PARIS doctypes that keep a history: decided by test
        for dt in sorted(frappe.get_all("DocType", filters={"module": "PARIS ERP", "track_changes": 1, "istable": 0}, pluck="name")):
            if dt == SETTINGS:
                continue
            v = frappe.get_doc({"doctype": "Version", "ref_doctype": dt, "docname": f"TEST-DVG-{TAG}", "data": json.dumps({"changed": [["x", "a", "b"]], "note": f"TEST DVG {TAG}"})})
            v.insert(ignore_permissions=True)
            frappe.db.commit()
            history = v.name in {x.name for x in _safe(lambda dt=dt: lst(sm, {"ref_doctype": dt}))}
            doc_read = bool(as_user(sm, lambda dt=dt: frappe.has_permission(dt, "read")))
            try:
                as_user(sm, lambda dt=dt: frappe.get_list(dt, fields=["name"], limit_page_length=1))
                list_ok = True
            except frappe.PermissionError:
                list_ok = False
            hidden = [f.fieldname for f in frappe.get_meta(dt).fields if cint(f.permlevel) > 0]
            guarded = dt in getattr(VG, "GUARDED", ())
            _info(f"history {dt}: sysmgr_reads_history={int(history)} sysmgr_reads_document={int(doc_read and list_ok)} higher_level_fields={hidden} guarded={int(guarded)}")
            check(f"history_of_{dt.lower().replace(' ', '_')}_shows_nothing_the_document_hides",
                  lambda history=history, doc_read=doc_read, list_ok=list_ok, hidden=hidden: (
                      (not history) or (doc_read and list_ok and not hidden), f"history={int(history)} doc={int(doc_read and list_ok)} hidden={hidden}"))
            frappe.delete_doc("Version", v.name, ignore_permissions=True, force=True)
            frappe.db.commit()
    finally:
        try:
            if had_owner or OW.owner_account() == U["owner_t"]:
                as_user(OW.owner_account(), lambda: owner_change_back(days0))
        except Exception as e:  # noqa: BLE001
            _info(f"settings restored by the bench path: {_err(e)}")
            frappe.db.set_single_value(SETTINGS, "mutual_approval_window_days", days0, update_modified=False)
        if not had_owner:
            frappe.db.set_single_value(SETTINGS, "owner_account", None, update_modified=False)
            frappe.clear_document_cache(SETTINGS, SETTINGS)
        frappe.db.commit()


def owner_change_back(days0):
    s = frappe.get_single(SETTINGS)
    if cint(s.mutual_approval_window_days) == cint(days0):
        return
    s.mutual_approval_window_days = days0
    s.limit_change_reason = f"TEST DVG run {TAG} puts the window back {secrets.token_hex(3)}"
    s.save(ignore_permissions=True)


def _has(mod, fname):
    try:
        return callable(getattr(frappe.get_module(mod), fname, None))
    except Exception:  # noqa: BLE001
        return False


def _safe(fn):
    try:
        return fn() or []
    except frappe.PermissionError:
        return []


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_dvg_runtime", "exec"), {"__name__": "__paris_dvg__"})

print("INFO paris_dvg end of script", flush=True)
