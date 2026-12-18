"""WP6E (Michael's decision of 18 Dec 2026: close review 11 T01 / T02 and review 13 X01 now, on test copies, before WP6) on a real site: piped into
`bench --site frontend console` by paris-features.yml (fake data only, TEST users with random passwords; only CHECK / INFO lines are printed; an
unexpected error prints a FAIL line, never a traceback).
T01: an Email Template / Address Template / Terms and Conditions whose text carries Jinja is code (access_registry.CODE_BEARING): writing, changing or
deleting one is the designated owner's alone, Administrator and every other System Manager refused over HTTP; a plain one stays an ordinary document.
X01: a Notification's preview methods (run_doc_method with a document body (v1 docs, v2 document), its deprecated alias runserverobj, by name, the
v1 resource route with run_method, the v2 document route) are
the owner's alone: Administrator and a non-owner System Manager refused, the refusal logged with no figure; the owner previews.
T02: once an owner is designated, the Stock Ledger / Stock Balance reports (reference doctype Stock Ledger Entry, a volume doctype) are closed to
Administrator and a non-owner System Manager on every report route and on a Prepared Report's attachment; an accountant and the owner keep them;
a stock report over Item stays open.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets

import frappe

SYS = "paris_wp6e"
TAG = secrets.token_hex(3)
PW = {}
SQL_TOTAL = "select count(*), sum(paid_amount) from `tabSales Invoice` where docstatus = 1"
JIN = "W6E[{{ frappe.db.sql(\"" + SQL_TOTAL + "\") }}]W6E"
PREVIEW_RULE = "WP6E-TEMPLATE-PREVIEW"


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


def not_refused_by(fn, code):
    """The rule under test does not refuse (another PARIS rule may still answer: that is reported, not failed)."""
    try:
        fn()
    except frappe.PermissionError as e:
        return code not in str(e), "other rule: " + _err(e)[:160]
    except Exception as e:  # noqa: BLE001
        return True, "not a refusal: " + _err(e)[:120]
    return True, "passed"


def brief(r):
    """Status and the refusal code / exception type of an HTTP answer: never the body (a developer-mode body carries a server traceback)."""
    t = r.text or ""
    m = re.search(r"\[[A-Z][A-Z_]+\]", t) or re.search(r"(PermissionError|ValidationError|AccessRefused|DoesNotExistError)", t)
    return f"{r.status_code} {m.group(0) if m else ''}".strip()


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
    email = f"wp6e.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"WP6E {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def nbody(message=JIN, condition=None):
    return json.dumps({"doctype": "Notification", "__islocal": 1, "name": f"new-notification-{TAG}", "subject": "W6E " + JIN, "document_type": "ToDo",
                       "event": "New", "channel": "System Notification", "message": message, "condition": condition})


def run():
    from paris_erp import access_control as AC
    from paris_erp import blind as BL
    from paris_erp import owner as OW
    from paris_erp import template_guard as TG  # noqa: F401  (imported: the module loads on a real site)

    _info(f"access control mode: {AC.mode()}")
    had_owner = OW.owner_account() if frappe.db.get_single_value("PARIS Settings", "owner_account") else None
    U = {"sysmgr": make_user("sysmgr", ["System Manager"]), "owner_t": make_user("owner", ["System Manager"]),
         "acc": make_user("acc", ["Accounts Manager", "Accounts User", "System Manager"])}
    frappe.db.commit()
    made = []
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        OWNER = OW.owner_account()
        _info(f"owner designated: {'TEST owner of this run' if OWNER == U['owner_t'] else 'an existing owner'}")

        # ---------------------------------------------------------------- T01: Jinja templates are code
        def tdoc(dt, **kw):
            base = {"Email Template": {"name": f"TEST W6E ET {TAG}", "subject": "W6E"}, "Address Template": {"country": "Egypt"},
                    "Terms and Conditions": {"title": f"TEST W6E TC {TAG}"}}[dt]
            return frappe.get_doc({"doctype": dt, **base, **kw})
        check("t01_email_template_jinja_response_is_code", lambda: (AC.code_bearing(tdoc("Email Template", response=JIN)), ""))
        check("t01_email_template_jinja_subject_is_code", lambda: (AC.code_bearing(tdoc("Email Template", subject="{{ frappe.session.user }}", response="x")), ""))
        check("t01_email_template_jinja_html_is_code", lambda: (AC.code_bearing(tdoc("Email Template", use_html=1, response_html="{% for x in [1] %}{% endfor %}")), ""))
        check("t01_address_template_jinja_is_code", lambda: (AC.code_bearing(tdoc("Address Template", template=JIN)), ""))
        check("t01_terms_jinja_is_code", lambda: (AC.code_bearing(tdoc("Terms and Conditions", terms=JIN)), ""))
        check("t01_plain_email_template_is_ordinary", lambda: (not AC.code_bearing(tdoc("Email Template", response="Hello, your order is ready.")), ""))
        check("t01_plain_terms_is_ordinary", lambda: (not AC.code_bearing(tdoc("Terms and Conditions", terms="Payment within 30 days.")), ""))
        rule = AC.rule_of("Email Template")
        check("t01_rule_enforced_for_jinja", lambda: (rule is not None and AC.enforced(rule, tdoc("Email Template", response=JIN)), str(rule and rule.rule_id)))
        check("t01_rule_not_enforced_for_plain", lambda: (not AC.enforced(rule, tdoc("Email Template", response="Hello")), ""))

        def stored_then_plain():
            d = tdoc("Email Template", response=JIN)
            d.insert(ignore_permissions=True)          # bench console: the owner's own channel
            made.append(("Email Template", d.name))
            frappe.db.commit()
            d2 = frappe.get_doc("Email Template", d.name)
            d2.response = "now plain"
            return AC.code_bearing(d2), "stored Jinja still counts when the new text is plain"
        check("t01_removing_the_jinja_of_a_stored_template_is_code", stored_then_plain)

        # ---------------------------------------------------------------- T02: Stock Ledger / Stock Balance closed to the owner-only figures users
        for rep, want in (("Stock Ledger", True), ("Stock Balance", True), ("Stock Projected Qty", False), ("Accounts Receivable", True)):
            if frappe.db.exists("Report", rep):
                check(f"t02_company_report_blocked_{rep.lower().replace(' ', '_')}", lambda rep=rep, want=want: (BL._company_report_blocked(rep) == want, ""))
            else:
                _info(f"NOT TESTED: report {rep} is not installed")
        check("t02_owner_only_figures_administrator", lambda: (BL.owner_only_figures("Administrator"), ""))
        check("t02_owner_only_figures_sysmgr", lambda: (BL.owner_only_figures(U["sysmgr"]), ""))

        def call(user, path, fd, cmd, http="POST"):
            return as_user(user, lambda: BL.apply_rules(user, path, frappe._dict(fd), cmd, http))
        rm = "frappe.desk.query_report.run"
        for who in ("Administrator", "sysmgr"):
            u = who if who == "Administrator" else U[who]
            for rep in ("Stock Ledger", "Stock Balance"):
                for m in (rm, "frappe.desk.query_report.export_query", "frappe.core.doctype.prepared_report.prepared_report.make_prepared_report"):
                    nm = f"t02_{who.lower()}_{rep.lower().replace(' ', '_')}_{m.rsplit('.', 1)[1]}_refused"
                    check(nm, lambda u=u, rep=rep, m=m: refused(lambda: call(u, "/api/method/" + m, {"report_name": rep, "filters": "{}"}, m), "COMPANY_FIGURES"))
        check("t02_owner_stock_ledger_not_closed", lambda: not_refused_by(lambda: call(OWNER, "/api/method/" + rm, {"report_name": "Stock Ledger"}, rm), "COMPANY_FIGURES"))
        check("t02_accountant_stock_ledger_not_closed", lambda: not_refused_by(lambda: call(U["acc"], "/api/method/" + rm, {"report_name": "Stock Ledger"}, rm), "COMPANY_FIGURES"))
        check("t02_sysmgr_projected_qty_not_closed", lambda: not_refused_by(lambda: call(U["sysmgr"], "/api/method/" + rm, {"report_name": "Stock Projected Qty"}, rm), "COMPANY_FIGURES"))

        pr = frappe.get_doc({"doctype": "Prepared Report", "report_name": "Stock Ledger", "status": "Completed", "filters": "{}"})
        pr.flags.ignore_permissions = True
        pr.set_new_name()
        pr.db_insert()
        made.append(("Prepared Report", pr.name))
        frappe.db.commit()
        da = "frappe.core.doctype.prepared_report.prepared_report.download_attachment"
        for who in ("Administrator", "sysmgr"):
            u = who if who == "Administrator" else U[who]
            check(f"t02_{who.lower()}_prepared_report_attachment_refused", lambda u=u: refused(lambda: call(u, "/api/method/" + da, {"dn": pr.name}, da, "GET"), "COMPANY_FIGURES"))
        check("t02_owner_prepared_report_attachment_not_closed", lambda: not_refused_by(lambda: call(OWNER, "/api/method/" + da, {"dn": pr.name}, da, "GET"), "COMPANY_FIGURES"))

        # ---------------------------------------------------------------- X01: Notification preview is the owner's alone
        rdm = "run_doc_method"
        routes = {
            "run_doc_method_body": ("/api/method/run_doc_method", {"method": "preview_message", "docs": nbody(), "args": "{}"}, rdm),
            "handler_spelling": ("/api/method/frappe.handler.run_doc_method", {"method": "preview_meets_condition", "docs": nbody(condition="1")}, "frappe.handler.run_doc_method"),
            "v2_method_document_body": ("/api/v2/method/run_doc_method", {"method": "preview_message", "document": nbody()}, rdm),
            "deprecated_alias": ("/api/method/runserverobj", {"method": "preview_message", "docs": nbody()}, "frappe.handler.runserverobj"),
            "by_name": ("/api/method/run_doc_method", {"method": "preview_subject", "dt": "Notification", "dn": "x"}, rdm),
            "v1_resource_run_method": ("/api/resource/Notification/x", {"run_method": "preview_message"}, ""),
            "v2_document_method": ("/api/v2/document/Notification/x/method/preview_message", {}, ""),
            "case_and_spaces": ("/api/method/run_doc_method", {"method": "preview_message", "dt": "  notification "}, rdm),
        }
        for who in ("Administrator", "sysmgr"):
            u = who if who == "Administrator" else U[who]
            for key, (path, fd, cmd) in routes.items():
                check(f"x01_{who.lower()}_{key}_refused", lambda u=u, path=path, fd=fd, cmd=cmd: refused(lambda: call(u, path, fd, cmd), "OWNER_TEMPLATE"))
        check("x01_owner_previews", lambda: not_refused_by(lambda: call(OWNER, *routes["run_doc_method_body"]), "OWNER_TEMPLATE"))
        check("x01_other_doc_method_untouched", lambda: not_refused_by(lambda: call(U["sysmgr"], "/api/method/run_doc_method", {"method": "get_title", "dt": "ToDo", "dn": "x"}, rdm), "OWNER_TEMPLATE"))

        def logged():
            f = {"rule": PREVIEW_RULE, "user": U["sysmgr"]}
            n0 = frappe.db.count("PARIS Audit Log", f)
            refused(lambda: call(U["sysmgr"], *routes["run_doc_method_body"]))
            n1 = frappe.db.count("PARIS Audit Log", f)
            return n1 == n0 + 1, f"{n0} -> {n1}"
        check("x01_refusal_is_logged", logged)

        def no_figure():
            try:
                call(U["sysmgr"], *routes["run_doc_method_body"])
            except frappe.PermissionError as e:
                return not re.search(r"\d{2,}", str(e).replace("18 Dec 2026", "")), str(e)[:120]
            return False, "not refused"
        check("x01_refusal_carries_no_figure", no_figure)

        frappe.db.commit()
        http_checks(OWNER, U)
    finally:
        for dt, n in made:
            try:
                frappe.db.delete(dt, {"name": n})
            except Exception as e:  # noqa: BLE001
                _info(f"{dt} {n} not removed: {_err(e)}")
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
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

    def login(user):
        s = requests.Session()
        s.post(url + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        return s

    ss = login(U["sysmgr"])
    for dt, body, key in (("Email Template", {"name": f"TEST W6E H1 {TAG}", "subject": "W6E", "response": JIN}, "name"),
                          ("Terms and Conditions", {"title": f"TEST W6E H2 {TAG}", "terms": JIN}, "title")):
        r = ss.post(f"{url}/api/resource/{dt}", json={"doctype": dt, **body}, timeout=120)
        nm = dt.lower().replace(" ", "_")
        check(f"http_sysmgr_{nm}_with_jinja_refused", lambda r=r: (r.status_code >= 400, brief(r)))
        if r.status_code < 400:
            frappe.db.delete(dt, {key: body[key]})
            frappe.db.commit()
        plain = {**body, key: body[key] + " plain", ("response" if dt == "Email Template" else "terms"): "Plain text, no code."}
        rp = ss.post(f"{url}/api/resource/{dt}", json={"doctype": dt, **plain}, timeout=120)
        check(f"http_sysmgr_plain_{nm}_allowed", lambda rp=rp: (rp.status_code == 200, brief(rp)))
        if rp.status_code == 200:
            name = rp.json()["data"]["name"]
            rj = ss.put(f"{url}/api/resource/{dt}/{name}", json={("response" if dt == "Email Template" else "terms"): JIN}, timeout=120)
            check(f"http_sysmgr_adding_jinja_to_plain_{nm}_refused", lambda rj=rj: (rj.status_code >= 400, brief(rj)))
            rd = ss.delete(f"{url}/api/resource/{dt}/{name}", timeout=120)
            check(f"http_sysmgr_deletes_plain_{nm}", lambda rd=rd: (rd.status_code in (200, 202), brief(rd)))
            frappe.db.delete(dt, {"name": name})
            frappe.db.commit()

    for dt, body, fld in (("Email Template", {"name": f"TEST W6E H3 {TAG}", "subject": "W6E", "response": "{{ 1 + 1 }}"}, "name"),
                          ("Terms and Conditions", {"title": f"TEST W6E H4 {TAG}", "terms": "{{ 1 + 1 }}"}, "title"),
                          ("Address Template", {"country": "Egypt", "template": "{{ address_line1 }}"}, "country")):
        if dt == "Address Template" and frappe.db.exists("Address Template", "Egypt"):
            _info("NOT TESTED: an Address Template for the test country already exists")
            continue
        r = ss.post(f"{url}/api/resource/{dt}", json={"doctype": dt, **body}, timeout=120)
        nm = dt.lower().replace(" ", "_")
        check(f"http_sysmgr_{nm}_harmless_jinja_refused_owner_only", lambda r=r: (r.status_code == 403 and "ACCESS_OWNER_ONLY" in r.text, brief(r)))
        if r.status_code < 400:
            frappe.db.delete(dt, {fld: body[fld]})
            frappe.db.commit()

    t = ss.post(f"{url}/api/resource/ToDo", json={"doctype": "ToDo", "description": f"TEST W6E {TAG}"}, timeout=60)
    todo = t.json()["data"]["name"] if t.status_code == 200 else "x"
    for m in ("preview_message", "preview_subject", "preview_meets_condition"):
        r = ss.post(f"{url}/api/method/run_doc_method", data={"method": m, "docs": nbody(condition="frappe.db.sql('select 1')"),
                                                              "args": json.dumps({"preview_document": todo})}, timeout=120)
        hit = re.search(r"W6E\[(.*?)\]W6E", r.text or "")
        check(f"http_sysmgr_{m}_refused", lambda r=r, hit=hit: (r.status_code >= 400 and not (hit and re.search(r"\d", hit.group(1))), brief(r)))
    rv = ss.post(f"{url}/api/v2/method/run_doc_method", json={"method": "preview_message", "document": json.loads(nbody()), "kwargs": {"preview_document": todo}}, timeout=120)
    hv = re.search(r"W6E\[(.*?)\]W6E", rv.text or "")
    check("http_sysmgr_v2_method_document_refused", lambda: (rv.status_code >= 400 and not (hv and re.search(r"\d", hv.group(1))), brief(rv)))
    r1 = ss.post(f"{url}/api/resource/Notification/x", data={"run_method": "preview_message", "preview_document": todo}, timeout=60)
    check("http_sysmgr_v1_run_method_refused", lambda: (r1.status_code >= 400 and "W6E[" not in r1.text, brief(r1)))
    r2 = ss.post(f"{url}/api/v2/document/Notification/x/method/preview_message", json={"preview_document": todo}, timeout=60)
    check("http_sysmgr_v2_preview_refused", lambda: (r2.status_code >= 400 and "W6E[" not in r2.text, brief(r2)))
    rr = ss.get(f"{url}/api/method/frappe.desk.query_report.run", params={"report_name": "Stock Ledger", "filters": "{}"}, timeout=120)
    check("http_sysmgr_stock_ledger_report_refused", lambda: (rr.status_code >= 400 and '"result"' not in rr.text, brief(rr)))
    rp = ss.post(f"{url}/api/resource/Prepared Report", json={"doctype": "Prepared Report", "report_name": "Stock Ledger", "filters": "{}"}, timeout=120)
    check("http_sysmgr_prepared_stock_ledger_refused", lambda: (rp.status_code >= 400, brief(rp)))
    if rp.status_code < 400:
        frappe.db.delete("Prepared Report", {"name": rp.json()["data"]["name"]})
    if OWNER in PW:
        so = login(OWNER)
        ro = so.post(f"{url}/api/method/run_doc_method", data={"method": "preview_message", "docs": nbody(message="Plain preview"),
                                                               "args": json.dumps({"preview_document": todo})}, timeout=120)
        check("http_owner_preview_not_refused_by_the_rule", lambda: ("OWNER_TEMPLATE" not in ro.text, brief(ro)))
    else:
        _info("NOT TESTED over HTTP for the owner: the designated owner is not a TEST user of this run")
    if todo != "x":
        frappe.db.delete("ToDo", {"name": todo})
    frappe.db.commit()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_wp6e_runtime", "exec"), {"__name__": "__paris_wp6e__"})

print("INFO paris_wp6e end of script", flush=True)
