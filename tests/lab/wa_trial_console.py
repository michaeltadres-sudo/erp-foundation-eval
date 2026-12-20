"""Owner request 19 Dec (track b): a lab trial of the official Frappe WhatsApp app (github.com/frappe/whatsapp, MIT) on the local lab,
TEST data only, against a LOCAL stand-in for Meta's API (container wa-mock): nothing leaves the lab, no Meta account, no cost.
What is tested: it installs on ERPNext 16 with no core change; who can see its records; a text message goes out through it (to the mock) and
is marked Sent; the access token stays out of its logs; a prototype bridge from the PARIS WhatsApp Message queue; then over HTTP
(wa_http.py): the Meta webhook (verify, unsigned or wrongly signed events refused, a signed customer reply "stop" lands as an incoming
message) and D-036 (a System Manager who is not the owner, owner designated).
Usage (lab): bench --site frontend set-config allow_tests 1 (lets the API address point at the mock), then
  docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend console < wa_trial_console.py"""
SRC = r'''
import json
import secrets

import frappe
import requests

SYS = "wa_trial"
TAG = secrets.token_hex(3)
MOCK = "http://wa-mock:8099"


def out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def info(name, detail):
    print(f"INFO {SYS} {name} {detail}", flush=True)


def err(e):
    log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
    return f"{type(e).__name__}: {(str(e) or ' '.join(log))[:240]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        out(name, bool(ok), detail)
    except Exception as e:  # noqa: BLE001
        out(name, False, err(e))


def user(key, roles):
    email = f"wa.{key}.{TAG}@example.com"
    pw = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"WA {key}", "send_welcome_email": 0, "new_password": pw})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email, pw


def mock_log():
    return [json.loads(x) for x in requests.get(MOCK + "/_log", timeout=10).text.splitlines() if x.strip()]


def run():
    requests.get(MOCK + "/_reset", timeout=10)

    # ------------------------------------------------------------------ install: no core change, what it hooks
    check("installed_on_site", lambda: ("whatsapp" in frappe.get_installed_apps(), ""))
    over = frappe.get_hooks("override_doctype_class", app_name="whatsapp") or {}
    ovm = frappe.get_hooks("override_whitelisted_methods", app_name="whatsapp") or {}
    check("no_core_class_or_method_override", lambda: (not over and not ovm, f"{over} {ovm}"))
    info("extends_core_class", json.dumps(frappe.get_hooks("extend_doctype_class", app_name="whatsapp") or {}))
    info("daily_jobs", json.dumps((frappe.get_hooks("scheduler_events", app_name="whatsapp") or {}).get("daily", [])))

    # ------------------------------------------------------------------ who can see its records (customer phones and messages)
    for dt in ("WA Message", "WA Account", "WA Profile", "WA Log", "WA Settings"):
        roles = sorted({p.role for p in frappe.get_all("DocPerm", filters={"parent": dt, "read": 1}, fields=["role"])}
                       | {p.role for p in frappe.get_all("Custom DocPerm", filters={"parent": dt, "read": 1}, fields=["role"])})
        info(f"read_roles {dt}", roles)
    bm, _ = user("bm", ["PARIS Branch Manager"])
    ca, _ = user("cashier", ["PARIS Cashier"])
    acc_mgr, _ = user("acc", ["Accounts Manager"])
    for who, label in ((bm, "branch_manager"), (ca, "cashier"), (acc_mgr, "accounts_manager")):
        check(f"{label}_cannot_read_messages", lambda who=who: (not frappe.has_permission("WA Message", "read", user=who), ""))
        check(f"{label}_cannot_read_the_account_token", lambda who=who: (not frappe.has_permission("WA Account", "read", user=who), ""))
    info("paris_queue_readers", sorted({p.role for p in frappe.get_all("DocPerm", filters={"parent": "PARIS WhatsApp Message", "read": 1},
                                                                       fields=["role"])}))

    # ------------------------------------------------------------------ settings and a TEST account pointing at the local mock
    verify_token = "TEST-verify-" + secrets.token_hex(8)
    secret = "TEST-secret-" + secrets.token_hex(16)
    token = "TEST-token-" + secrets.token_hex(16)
    phone_id = "TEST" + str(secrets.randbelow(10 ** 9))
    st = frappe.get_single("WA Settings")
    st.whatsapp_api_url, st.whatsapp_api_version, st.webhook_verify_token, st.webhook_secret = MOCK, "v26.0", verify_token, secret
    st.save(ignore_permissions=True)
    acc = frappe.get_doc({"doctype": "WA Account", "account_name": f"TEST PARIS {TAG}", "app": "paris_erp", "app_id": "TEST", "business_id": "TEST",
                          "phone_id": phone_id, "display_phone_number": "+20 100 000 0000", "access_token": token, "is_default": 1})
    acc.insert(ignore_permissions=True)
    frappe.db.commit()
    check("account_saved", lambda: (bool(acc.name), acc.name))
    check("token_not_stored_in_plain_text", lambda: (frappe.db.get_value("WA Account", acc.name, "access_token") != token, ""))

    # ------------------------------------------------------------------ one text message out, through the mock
    cust_phone = "+2010" + str(10 ** 7 + secrets.randbelow(9 * 10 ** 7))
    prof = frappe.get_doc({"doctype": "WA Profile", "profile_name": f"TEST Mona {TAG}", "phone_number": cust_phone,
                           "whatsapp_account": acc.name}).insert(ignore_permissions=True)
    before = len(mock_log())
    m = frappe.get_doc({"doctype": "WA Message", "direction": "Outgoing", "to": prof.name, "whatsapp_account": acc.name,
                        "message": f"TEST شكرا لزيارتك {TAG}"})
    m.insert(ignore_permissions=True)
    m.submit()
    frappe.db.commit()
    reqs = mock_log()[before:]
    posts = [r for r in reqs if r["method"] == "POST" and r["path"].endswith("/messages")]
    check("message_marked_sent", lambda: (m.status == "Sent" and (m.message_id or "").startswith("wamid.TEST"), f"{m.status} {m.message_id}"))
    check("one_request_to_the_mock", lambda: (len(posts) == 1, f"posts={len(posts)} all={len(reqs)}"))
    check("request_to_the_account_number", lambda: (bool(posts) and posts[0]["path"] == f"/v26.0/{phone_id}/messages", posts[0]["path"] if posts else ""))
    check("token_only_in_the_header", lambda: (bool(posts) and posts[0]["authorization"] == f"Bearer {token}" and token not in posts[0]["body"], ""))
    body = json.loads(posts[0]["body"]) if posts else {}
    check("payload_is_text_to_the_customer", lambda: (body.get("type") == "text" and cust_phone.lstrip("+") in str(body.get("to")), str(body)[:160]))
    logs = frappe.get_all("WA Log", fields=["request_data", "response_data", "message"], limit=200, order_by="creation desc")
    check("token_not_in_its_logs", lambda: (not any(token in json.dumps(dict(x), default=str) for x in logs), f"rows={len(logs)}"))
    check("customer_phone_in_its_logs_owner_note", lambda: (any(cust_phone.lstrip("+") in json.dumps(dict(x), default=str) for x in logs),
                                                           "the log keeps phone and text (System Manager only, cleared after 60 days)"))

    # ------------------------------------------------------------------ prototype bridge from the PARIS queue (trial code, not in paris_erp)
    def bridge(row):
        r = frappe.get_doc("PARIS WhatsApp Message", row)
        if r.status != "Pending" or r.owner_only:
            return "skipped"
        ph = "+" + "".join(c for c in (r.phone or "") if c.isdigit()).lstrip("0").replace("+", "")
        if ph.startswith("+1") and len(ph) == 12:  # local 01xxxxxxxxx -> +201xxxxxxxxx
            ph = "+20" + ph[1:]
        pname = frappe.db.get_value("WA Profile", {"phone_number": ph, "whatsapp_account": acc.name}) or frappe.get_doc(
            {"doctype": "WA Profile", "profile_name": r.customer_name or ph, "phone_number": ph, "whatsapp_account": acc.name}
        ).insert(ignore_permissions=True).name
        w = frappe.get_doc({"doctype": "WA Message", "direction": "Outgoing", "to": pname, "whatsapp_account": acc.name, "message": r.message,
                            "reference_doctype": "PARIS WhatsApp Message", "reference_docname": r.name})
        w.insert(ignore_permissions=True)
        w.submit()
        r.db_set("status", "Sent" if w.status == "Sent" else "Failed")
        return w.status

    inv = frappe.get_all("Sales Invoice", filters={"docstatus": 1}, pluck="name", limit=1)[0]
    q = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "sales_invoice": inv, "status": "Pending", "phone": "01" + str(10 ** 8 + secrets.randbelow(9 * 10 ** 8)),
                        "customer_name": f"TEST Sara {TAG}", "message": f"TEST كشف حسابك جاهز {TAG}"}).insert(ignore_permissions=True)
    q2 = frappe.db.get_value("PARIS WhatsApp Message", {"owner_only": 1, "status": "Pending"}) or ""   # written by PARIS alone (OWNER_ONLY)
    n0 = len(mock_log())
    res = bridge(q.name)
    res2 = bridge(q2) if q2 else "skipped"
    frappe.db.commit()
    check("bridge_sends_a_pending_customer_row", lambda: (res == "Sent" and frappe.db.get_value("PARIS WhatsApp Message", q.name, "status") == "Sent", res))
    check("bridge_leaves_owner_only_rows", lambda: (res2 == "skipped" and (not q2 or frappe.db.get_value("PARIS WhatsApp Message", q2, "status") == "Pending"), f"{res2} row={'yes' if q2 else 'none in the lab'}"))
    check("bridge_made_one_request", lambda: (len(mock_log()) - n0 == 1, f"{len(mock_log()) - n0}"))
    pend = frappe.db.count("PARIS WhatsApp Message", {"status": "Pending"})
    info("paris_queue_pending_rows_left_untouched", pend)

    # ------------------------------------------------------------------ for the HTTP part
    owner_sm, owner_pw = user("owner", ["System Manager"])
    other_sm, other_pw = user("sm", ["System Manager"])
    bm2, bm2_pw = user("bm2", ["PARIS Branch Manager"])
    frappe.db.commit()
    open("/tmp/wa_http.json", "w").write(json.dumps({"verify": verify_token, "secret": secret, "phone_id": phone_id, "customer": cust_phone.lstrip("+"),
                                                     "owner": owner_sm, "sm": other_sm, "sm_pw": other_pw, "bm": bm2, "bm_pw": bm2_pw,
                                                     "account": acc.name}))
    print(f"CHECK {SYS} done=PASS tag={TAG}", flush=True)


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    out("script_completed", False, err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "wa_trial", "exec"), {"__name__": "__wa_trial__"})
