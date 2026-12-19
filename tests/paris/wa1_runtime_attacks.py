"""WA-1 runtime: D-036 for the WhatsApp add-on, on a real site (piped into bench --site frontend console). TEST data only.
The add-on need not be installed: the guard reads only the route (doctype names, method names), so each route is given to refuse_request as
Frappe would see it. Users: a System Manager who is not the owner (closed), the owner, an accountant System Manager (D-036 leaves accountants
open), a branch manager (not D-036's business: his role has no WA permission), and the same System Manager before any owner is designated.
Prints one line per check: CHECK paris_wa1 <name>=PASS|FAIL."""
SRC = r'''
import secrets

import frappe

SYS = "paris_wa1"
TAG = secrets.token_hex(3)


def out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def user(key, roles):
    email = f"wa1.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"WA1 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def refused(usr, path, fd):
    from paris_erp import whatsapp_guard as G
    try:
        G.refuse_request(usr, path, frappe._dict(fd))
        return False, "open"
    except frappe.PermissionError as e:
        return "[COMPANY_FIGURES]" in str(e), str(e)[:120]
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {str(e)[:120]}"


ROUTES = [
    ("resource_wa_message", "/api/resource/WA Message", {}),
    ("resource_v2_wa_log", "/api/v2/document/WA Log/x", {}),
    ("get_list_wa_profile", "/api/method/frappe.client.get_list", {"doctype": "WA Profile"}),
    ("reportview_wa_message", "/api/method/frappe.desk.reportview.get", {"doctype": "WA Message"}),
    ("getdoc_wa_account", "/api/method/frappe.desk.form.load.getdoc", {"doctype": "WA Account", "name": "x"}),
    ("cmd_get_count_wa_log", "/", {"cmd": "frappe.client.get_count", "doctype": "WA Log"}),
    ("child_table_parent_wa_template", "/api/method/frappe.client.get_list", {"doctype": "WA Template Variable", "parent": "WA Template"}),
    ("export_wa_message", "/api/method/frappe.desk.reportview.export_query", {"doctype": "WA Message"}),
    ("print_wa_message", "/printview", {"doctype": "WA Message", "name": "x"}),
    ("addon_method", "/api/method/whatsapp.whatsapp.api.whatsapp.send", {}),
    ("addon_method_by_cmd", "/", {"cmd": "whatsapp.whatsapp.doctype.wa_message.wa_message.send_template"}),
    ("json_doc_wa_message", "/api/method/frappe.client.save", {"doc": '{"doctype": "WA Message", "name": "x"}'}),
]


def run():
    from paris_erp import owner as OW
    had = frappe.db.get_single_value("PARIS Settings", "owner_account")
    own = user("owner", ["System Manager"])
    sm = user("sm", ["System Manager"])
    acc = user("acc", ["System Manager", "Accounts Manager"])
    bm = user("bm", ["PARIS Branch Manager"])
    try:
        frappe.db.set_single_value("PARIS Settings", "owner_account", "", update_modified=False)
        frappe.clear_cache()
        ok, d = refused(sm, "/api/resource/WA Message", {})
        out("no_owner_designated_open", not ok and d == "open", d)
        frappe.db.set_single_value("PARIS Settings", "owner_account", own, update_modified=False)
        frappe.clear_cache()
        out("owner_designated", OW.owner_account() == own, str(OW.owner_account()))
        for key, path, fd in ROUTES:
            ok, d = refused(sm, path, fd)
            out(f"system_manager_not_owner_refused_{key}", ok, d)
        for key, path, fd in ROUTES[:3]:
            ok, d = refused("Administrator", path, fd)
            out(f"administrator_refused_{key}", ok, d)
        for key, path, fd in ROUTES[:3]:
            ok, d = refused(own, path, fd)
            out(f"owner_open_{key}", d == "open", d)
        ok, d = refused(acc, "/api/resource/WA Message", {})
        out("accountant_system_manager_follows_d036_open", d == "open", d)
        ok, d = refused(bm, "/api/resource/WA Message", {})
        out("branch_manager_not_this_guards_business", d == "open", d)
        for key, path, fd in (("item_list_control", "/api/resource/Item", {}),
                              ("paris_whatsapp_queue_not_this_guard", "/api/resource/PARIS WhatsApp Message", {}),
                              ("stocktake_method_control", "/api/method/paris_erp.stocktake.my_counts", {}),
                              ("webhook_path_guest", "/api/method/whatsapp.whatsapp.webhook.handler", {})):
            usr = "Guest" if key == "webhook_path_guest" else sm
            ok, d = refused(usr, path, fd)
            out(f"open_{key}", d == "open", d)
        from paris_erp import hooks
        out("hooked_before_request", "paris_erp.whatsapp_guard.before_request" in hooks.before_request)
        out("hooked_after_auth", "paris_erp.whatsapp_guard.after_auth" in hooks.auth_hooks)
    finally:
        frappe.db.set_single_value("PARIS Settings", "owner_account", had or "", update_modified=False)
        frappe.db.commit()
        frappe.clear_cache()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    out("script_completed", False, f"{type(_e).__name__}: {str(_e)[:200]}")
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_wa1", "exec"), {"__name__": "__paris_wa1__"})
