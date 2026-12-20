"""HELP-1 (D-133 (2)) on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only; it writes nothing; only
CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).

What the site really serves:
- every help file loads and passes paris_erp.help_text.problems (2-4 lines, a warning, field hints, no link / HTML / placeholder / English word);
- every desk page script as Frappe builds it (Page.load_assets: the server-side include done) carries its help text and no include directive left;
  the cashier page script also carries the exchange help and the shared helper (page_js hook), so the help comes from the screen's offline copy;
- every staff form script (FormMeta __js) and every PARIS query report script carries its help; the Purchase Order script carries the purchase
  suggestion help;
- the hooks seen by the site: the helper is a desk asset, page_js / doctype_js entries are live, role_screens.before_request is still last;
- every public page rendered by its own page renderer for the owner (Administrator while no owner is designated, D-033): HTTP 200 and exactly
  the static help block of its file (byte for byte: the help holds no figure, no name, nothing of the person who opens it); the page that refuses
  the owner is reported NOT TESTED, never PASS;
- over HTTP (when a web server answers from the console): the helper file is served; Guest gets no help text from a public page (redirect).

Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import os

import frappe

SYS = "paris_help1"


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def run():
    from paris_erp import help_text as H

    frappe.set_user("Administrator")
    keys = sorted(f[:-5] for f in os.listdir(H.DIR) if f.endswith(".json"))
    _info(f"help files: {len(keys)}")
    docs = {}
    for k in keys:
        docs[k] = H.load(k)
    check("help_files_count_at_least_38", lambda: (len(keys) >= 38, len(keys)))
    bad = {k: H.problems(d, k) for k, d in docs.items() if H.problems(d, k)}
    check("help_files_all_valid", lambda: (not bad, json.dumps(bad, ensure_ascii=False)[:300]))

    def has_help(text, key):
        d = docs[key]
        return d["title"] in text and all(x in text for x in d["lines"]) and d["warning"] in text

    # ------------------------------------------------------------------ desk pages
    pages = [k for k, d in docs.items() if d["kind"] == "page"]
    for key in sorted(pages):
        name = docs[key]["target"]

        def page_ok(name=name, key=key):
            if not frappe.db.exists("Page", name):
                return (False, "page not on the site")
            p = frappe.get_doc("Page", name)
            p.load_assets()
            s = p.script or ""
            extra = ""
            if name == "paris-pos":
                ok_extra = has_help(s, "exchange") and "window.paris_help" in s and 'id="pp-help-btn"' in s
                extra = f" exchange+helper={ok_extra}"
                if not ok_extra:
                    return (False, extra)
            return (has_help(s, key) and "{% include" not in s, f"{len(s)} chars{extra}")
        check(f"page_{key}_script_has_help", page_ok)

    # ------------------------------------------------------------------ forms
    from frappe.desk.form.meta import get_meta
    forms = [k for k, d in docs.items() if d["kind"] == "form"]
    for key in sorted(forms):
        dt = docs[key]["target"]

        def form_ok(dt=dt, key=key):
            m = get_meta(dt, cached=False)
            js = m.get("__js") or ""
            return (has_help(js, key) and "{% include" not in js and "paris_help.form(" in js, f"{len(js)} chars")
        check(f"form_{key}_script_has_help", form_ok)

    # ------------------------------------------------------------------ reports
    from frappe.model.utils import render_include
    reports = [k for k, d in docs.items() if d["kind"] == "report"]
    for key in sorted(reports):
        rname = docs[key]["target"]

        def report_ok(rname=rname, key=key):
            try:
                from frappe.desk.query_report import get_script
                s = (get_script(rname) or {}).get("script") or ""
                how = "get_script"
            except Exception as e:  # noqa: BLE001  (the report's own gate may refuse Administrator, D-036): read the file through the same include
                path = frappe.get_app_path("paris_erp", "paris_erp", "report", key, key + ".js")
                with open(path, encoding="utf-8") as fh:
                    s = render_include(fh.read())
                how = "render_include (" + type(e).__name__ + ")"
            return (has_help(s, key) and "{% include" not in s and "paris_help.report(" in s, how)
        check(f"report_{key}_script_has_help", report_ok)

    # ------------------------------------------------------------------ hooks as the site sees them
    check("hook_helper_is_a_desk_asset", lambda: ("/assets/paris_erp/js/paris_help.js" in frappe.get_hooks("app_include_js"), ""))
    check("hook_page_js_cashier", lambda: (any("paris_help.js" in x for x in (frappe.get_hooks("page_js") or {}).get("paris-pos", [])), ""))
    check("hook_doctype_js_purchase_order",
          lambda: (any("paris_purchase_order_help.js" in x for x in (frappe.get_hooks("doctype_js") or {}).get("Purchase Order", [])), ""))
    check("hook_role_screens_guard_still_last",
          lambda: ((frappe.get_hooks("before_request") or [None])[-1] == "paris_erp.role_screens.before_request", str((frappe.get_hooks("before_request") or [])[-1:])))

    # ------------------------------------------------------------------ public pages, rendered for the owner
    from paris_erp import owner as OW
    who = None
    try:
        who = OW.owner_account()
    except Exception:  # noqa: BLE001
        who = None
    who = who or "Administrator"
    _info(f"public pages rendered as {'the designated owner' if who != 'Administrator' else 'Administrator (no owner designated)'}")
    renderers = {"owner_home": ("paris_erp.owner_home", "OwnerHomePage"), "ask": ("paris_erp.ask", "AskPage"), "ask_ai": ("paris_erp.ask_ai", "AskAiPage"),
                 "advances": ("paris_erp.advances", "AdvancesPage"), "cashflow": ("paris_erp.cashflow", "CashflowPage"),
                 "obligations": ("paris_erp.obligations", "ObligationsPage"), "stocktake": ("paris_erp.stocktake_page", "StocktakePage")}
    wwws = sorted(k for k, d in docs.items() if d["kind"] == "www")
    check("www_every_public_page_has_a_renderer_here", lambda: (set(wwws) == set(renderers), str(sorted(set(wwws) ^ set(renderers)))))
    for key in wwws:
        mod, cls = renderers.get(key, (None, None))
        if not mod:
            continue
        m = frappe.get_attr(mod + "." + cls)
        path = frappe.get_module(mod).PATH
        try:
            frappe.set_user(who)
            page = m(path)
            if not page.can_render():
                _out(f"www_{key}_renders_static_help", False, f"path {path} not served")
                continue
            r = page.render()
            body = r.get_data(as_text=True) if hasattr(r, "get_data") else str(r)
            status = getattr(r, "status_code", 200)
        except Exception as e:  # noqa: BLE001
            _out(f"www_{key}_renders_static_help", False, _err(e))
            continue
        finally:
            frappe.set_user("Administrator")
        if status != 200:
            _info(f"NOT TESTED www_{key}_renders_static_help: the page answered {status} to {'the owner' if who != 'Administrator' else 'Administrator'}")
            continue
        nonce = None
        csp = r.headers.get("Content-Security-Policy", "") if hasattr(r, "headers") else ""
        if "'nonce-" in csp:
            nonce = csp.split("'nonce-", 1)[1].split("'", 1)[0]
        blk = H.html_block(key).replace("{{NONCE}}", nonce or "")
        _out(f"www_{key}_renders_static_help", blk in body and "{{PARIS_HELP}}" not in body and body.count('class="paris-help"') == 1,
             f"status={status} nonce={'yes' if nonce else 'no'}")

    # ------------------------------------------------------------------ over HTTP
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
    a = requests.get(url + "/assets/paris_erp/js/paris_help.js", timeout=30)
    check("http_helper_served", lambda: (a.status_code == 200 and "paris_help" in a.text, a.status_code))
    g = requests.get(url + "/paris-home", allow_redirects=False, timeout=30)
    check("http_guest_gets_no_help_page", lambda: (g.status_code in (301, 302) and "paris-help" not in g.text, g.status_code))


try:
    run()
except Exception as _e:  # noqa: BLE001
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_help1_runtime", "exec"), {"__name__": "__paris_help1__"})

print("INFO paris_help1 end of script", flush=True)
