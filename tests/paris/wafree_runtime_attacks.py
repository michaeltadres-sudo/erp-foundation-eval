"""WA-FREE (D-140) internal WhatsApp alerts on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only,
TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
The gateway is the TEST gateway "mock": nothing leaves the test machine (the messages are kept in the cache and read back here).
Proves: off by default, owner-level settings, only the test gateway exists; only the program's code marks a row internal (a hand-made or edited
route is refused); once-only key; consent only by the person himself (owner, branch manager), never a cashier, Administrator or someone for
another; the recipients table is not readable or writable by REST; the sender sends only internal rows of people who agreed and did not stop,
to the agreed number, with the stop link; a customer row is never touched; a skipped or failed alert gives the owner the program's own
notification; the daily cap holds the rest; a failed try waits, then gives up, with no duplicate; link-only text carries no figure; the stop link
works only for its own person; the owner's list shows the last 3 digits only.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
from frappe.utils import add_to_date, now_datetime

SYS = "paris_wafree"
TAG = secrets.token_hex(3)
WA = "PARIS WhatsApp Message"
REC = "PARIS WA Recipient"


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


def empty_or_refused(fn):
    try:
        r = fn()
    except frappe.PermissionError as e:
        return True, _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return (not r), str(r)[:120]


def as_user(user, fn):
    frappe.set_user(user)
    frappe.local.message_log = []
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")


def make_user(key, roles):
    email = f"wafree.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"WAF {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def setv(**kw):
    for k, v in kw.items():
        frappe.db.set_single_value("PARIS Settings", k, v, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()


def mobile():
    return "010" + str(10000000 + secrets.randbelow(89999999))


def run():
    from paris_erp import owner as OW
    from paris_erp import wa_free as W
    from paris_erp import wa_free_logic as WL
    frappe.set_user("Administrator")
    U = {"owner_t": make_user("ownr", ["System Manager"]), "mgr": make_user("mgr", ["PARIS Branch Manager"]),
         "mgr2": make_user("mgr2", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"])}
    frappe.db.commit()
    keep = {k: frappe.db.get_single_value("PARIS Settings", k) for k in ("wa_free_on", "wa_free_provider", "wa_free_daily_cap", "wa_free_link_only")}
    had_owner = OW.owner_account()
    had_sched = frappe.db.get_single_value("System Settings", "enable_scheduler")
    frappe.db.set_single_value("System Settings", "enable_scheduler", 0)       # the minute job must not race this run
    frappe.db.commit()
    had_rec = None
    try:
        if not had_owner:
            setv(owner_account=U["owner_t"])
        OWNER = OW.owner_account()
        had_rec = frappe.db.get_value(REC, {"user": OWNER}, ["name", "phone", "consent_on", "stopped_on", "stop_reason", "key_version"], as_dict=True)
        for why in ("no_recipient", "no_consent", "stopped", "bad_phone", "not_allowed", "gateway"):
            frappe.cache.delete_value(f"paris_wa_free_fallback|{why}|{frappe.utils.getdate()}")
        check("owner_designated_for_this_block", lambda: (bool(OWNER) and OWNER != "Administrator", ""))

        meta = frappe.get_meta("PARIS Settings")
        check("settings_off_by_default_and_owner_level", lambda: (str(meta.get_field("wa_free_on").default) == "0"
              and all(meta.get_field(f).permlevel == 1 for f in ("wa_free_on", "wa_free_provider", "wa_free_daily_cap", "wa_free_link_only",
                                                                    "wa_free_instance", "wa_free_token")), ""))
        check("only_the_test_gateway_exists", lambda: (meta.get_field("wa_free_provider").options.split("\n") == ["", "mock"], ""))
        check("token_is_a_password_field", lambda: meta.get_field("wa_free_token").fieldtype == "Password")
        check("recipients_table_closed_to_frappes_own_routes", lambda: (
            not frappe.has_permission(REC, "read", user=U["sysmgr"]) and not frappe.has_permission(REC, "write", user=U["sysmgr"]),
            str([(p.role, p.read, p.write) for p in frappe.get_meta(REC).permissions])))

        def sysmgr_switch():
            d = frappe.get_doc("PARIS Settings")
            d.wa_free_on = 1
            d.limit_change_reason = f"TEST WAF a system manager tries to switch WhatsApp on {TAG}"
            d.save()
        check("system_manager_cannot_change_the_whatsapp_settings", lambda: refused(lambda: as_user(U["sysmgr"], sysmgr_switch)))
        frappe.db.rollback()
        check("settings_still_off_after_the_attempt", lambda: (str(frappe.db.get_single_value("PARIS Settings", "wa_free_on") or 0) in ("0", "None"), ""))

        # ---------------------------------------------------------------- only the program's code marks a row internal
        def handmade():
            frappe.get_doc({"doctype": WA, "status": "Pending", "phone": "01000000000", "customer_name": "TEST", "message": f"TEST {TAG}",
                            "wa_route": "internal", "recipient_user": OWNER}).insert(ignore_permissions=True)
        check("handmade_internal_row_refused", lambda: refused(handmade, "WA_LOCKED"))
        frappe.db.rollback()
        n_own = W.queue_internal(OWNER, f"TEST WAF owner alert 500 جنيه {TAG}", "waf", "d1", TAG)
        frappe.db.commit()
        check("queue_internal_makes_a_pending_internal_row", lambda: (n_own and frappe.db.get_value(WA, n_own, ["status", "wa_route", "recipient_user"]) == ("Pending", "internal", OWNER), ""))
        check("queue_internal_once_only", lambda: (W.queue_internal(OWNER, "again", "waf", "d1", TAG) is None, ""))

        n_rr = W.queue_internal(U["mgr2"], f"TEST WAF reroute {TAG}", "waf", "rr", TAG)
        frappe.db.commit()

        def reroute():
            d = frappe.get_doc(WA, n_rr)
            d.recipient_user = U["cashier"]
            d.save(ignore_permissions=True)
        check("rerouting_an_internal_row_refused", lambda: refused(reroute, "WA_LOCKED"))
        frappe.db.rollback()
        cust = frappe.get_doc({"doctype": WA, "status": "Pending", "phone": mobile(), "customer_name": f"TEST customer {TAG}", "message": f"TEST invoice {TAG}"})
        cust.flags.ignore_mandatory = cust.flags.ignore_links = True
        cust.insert(ignore_permissions=True)
        frappe.db.commit()

        # ---------------------------------------------------------------- consent: the person himself
        check("cashier_cannot_agree", lambda: refused(lambda: as_user(U["cashier"], lambda: W.my_consent(mobile())), "WA_NOT_ALLOWED"))
        check("administrator_cannot_agree", lambda: refused(lambda: W.my_consent(mobile()), "WA_NOT_ALLOWED"))
        check("bad_number_refused", lambda: invalid(lambda: as_user(U["mgr"], lambda: W.my_consent("12345"))))
        frappe.db.rollback()
        P_OWN, P_MGR = mobile(), mobile()
        check("owner_agrees_himself", lambda: as_user(OWNER, lambda: W.my_consent(P_OWN))["ok"])
        check("manager_agrees_himself", lambda: as_user(U["mgr"], lambda: W.my_consent(P_MGR))["ok"])
        frappe.db.commit()
        check("recipient_rows_not_listed_by_rest", lambda: empty_or_refused(lambda: as_user(U["sysmgr"], lambda: frappe.get_list(REC, pluck="name"))))

        def forge():
            d = frappe.get_doc({"doctype": REC, "user": U["mgr2"], "phone": "201000000000", "consent_on": now_datetime()})
            d.insert(ignore_permissions=True)
        check("recipient_row_cannot_be_written_by_hand", lambda: refused(forge, "WA_LOCKED"))
        frappe.db.rollback()
        lst = as_user(OWNER, W.recipients)
        check("owners_list_shows_last_3_digits_only", lambda: (all(len(r["phone_end"]) == 3 for r in lst["recipients"])
              and P_OWN not in str(lst) and P_MGR not in str(lst) and P_OWN[1:] not in str(lst), ""))
        check("owners_list_refused_to_others", lambda: refused(lambda: as_user(U["sysmgr"], W.recipients), "OWNER_ONLY"))

        # ---------------------------------------------------------------- the sender
        frappe.cache.delete_value(W.MOCK_KEY)
        setv(wa_free_on=0, wa_free_provider="mock", wa_free_daily_cap=20, wa_free_link_only=0)
        check("off_sends_nothing", lambda: (W.run() is None and not W.mock_sent(), ""))
        setv(wa_free_on=1, wa_free_provider="")
        check("no_gateway_sends_nothing", lambda: (W.run() is None and not W.mock_sent(), ""))
        n_cash = W.queue_internal(U["cashier"], f"TEST WAF cashier {TAG}", "waf", "d1", TAG)
        n_mgr = W.queue_internal(U["mgr"], f"TEST WAF manager {TAG}", "waf", "d1", TAG)
        frappe.db.commit()
        notes0 = frappe.db.count("Notification Log", {"for_user": OWNER, "subject": ["like", "A WhatsApp alert could not be sent%"]})
        setv(wa_free_provider="mock")
        r1 = W.run()
        frappe.db.commit()
        sent = W.mock_sent()
        check("sender_ran", lambda: (bool(r1), str(r1)))
        check("owner_alert_sent_to_his_agreed_number", lambda: (frappe.db.get_value(WA, n_own, "status") == "Sent"
              and any(m["to"] == WL.normalize_phone(P_OWN) and TAG in m["text"] for m in sent), str(sent)[:200]))
        check("manager_alert_sent_to_his_number", lambda: (frappe.db.get_value(WA, n_mgr, "status") == "Sent"
              and any(m["to"] == WL.normalize_phone(P_MGR) for m in sent), ""))
        check("every_message_has_the_stop_link", lambda: (sent and all(WL.STOP_AR in m["text"] and "wa_free.stop_link?key=" in m["text"] for m in sent), ""))
        check("customer_row_never_touched", lambda: (frappe.db.get_value(WA, cust.name, ["status", "attempts"]) in (("Pending", 0), ("Pending", None))
              and not any(m["to"] == WL.normalize_phone(cust.phone) for m in sent), ""))
        check("no_consent_is_skipped", lambda: (frappe.db.get_value(WA, n_cash, ["status", "error"]) == ("Failed", "no_recipient"), ""))
        check("skip_gives_the_owner_the_programs_notification", lambda: (frappe.db.count("Notification Log", {"for_user": OWNER,
              "subject": ["like", "A WhatsApp alert could not be sent%"]}) > notes0, ""))
        check("sent_once_only", lambda: (sum(1 for m in sent if m["idem"] == n_own) == 1, ""))
        W.run()
        frappe.db.commit()
        check("a_second_run_sends_nothing_again", lambda: (len(W.mock_sent()) == len(sent), ""))

        def resend():
            d = frappe.get_doc(WA, n_mgr)
            d.status = "Pending"
            d.save(ignore_permissions=True)
        check("a_sent_alert_cannot_be_set_pending_again_by_hand", lambda: refused(resend, "WA_LOCKED"))
        frappe.db.rollback()
        frappe.db.set_value("User", U["mgr2"], "enabled", 1)
        as_user(U["mgr2"], lambda: W.my_consent(mobile()))
        frappe.db.commit()
        frappe.db.set_value("User", U["mgr2"], "enabled", 0)
        n_dis = W.queue_internal(U["mgr2"], f"TEST WAF disabled {TAG}", "waf", "dis", TAG)
        frappe.db.commit()
        W.run()
        frappe.db.commit()
        check("a_disabled_account_gets_nothing", lambda: (frappe.db.get_value(WA, n_dis, ["status", "error"]) == ("Failed", "not_allowed"), ""))

        # ---------------------------------------------------------------- the stop link and stopping
        rec_m = frappe.get_doc(REC, {"user": U["mgr"]})
        key_m = W._stop_key(rec_m)
        as_user(OWNER, lambda: W.stop_link(key_m))
        check("stop_link_of_another_person_stops_nothing", lambda: (not frappe.db.get_value(REC, {"user": U["mgr"]}, "stopped_on"), ""))
        as_user(U["mgr"], lambda: W.stop_link(key_m + "x"))
        check("a_wrong_stop_key_stops_nothing", lambda: (not frappe.db.get_value(REC, {"user": U["mgr"]}, "stopped_on"), ""))
        as_user(U["mgr"], lambda: W.stop_link(key_m))
        frappe.db.commit()
        check("own_stop_link_stops_him", lambda: bool(frappe.db.get_value(REC, {"user": U["mgr"]}, "stopped_on")))
        n_mgr2 = W.queue_internal(U["mgr"], f"TEST WAF manager after stop {TAG}", "waf", "d2", TAG)
        frappe.db.commit()
        W.run()
        frappe.db.commit()
        check("stopped_person_gets_nothing", lambda: (frappe.db.get_value(WA, n_mgr2, ["status", "error"]) == ("Failed", "stopped"), ""))
        as_user(U["mgr"], lambda: W.my_consent(P_MGR))
        frappe.db.commit()
        check("agreeing_again_makes_a_new_stop_link", lambda: (W._stop_key(frappe.get_doc(REC, {"user": U["mgr"]})) != key_m, ""))

        # ---------------------------------------------------------------- the daily cap
        setv(wa_free_daily_cap=200)
        W.run()                       # any older queued alert goes first, so the cap below counts only this block's
        frappe.db.commit()
        sent_today = frappe.db.count(WA, {"status": "Sent", "wa_route": "internal", "sent_on": [">=", str(frappe.utils.getdate())]})
        setv(wa_free_daily_cap=sent_today + 1)
        c1 = W.queue_internal(OWNER, f"TEST WAF cap 1 {TAG}", "waf", "d3", TAG)
        c2 = W.queue_internal(OWNER, f"TEST WAF cap 2 {TAG}", "waf", "d4", TAG)
        frappe.db.commit()
        W.run()
        frappe.db.commit()
        check("cap_sends_up_to_the_cap", lambda: (frappe.db.get_value(WA, c1, "status") == "Sent", ""))
        check("cap_holds_the_rest_queued", lambda: (frappe.db.get_value(WA, c2, ["status", "attempts"]) in (("Pending", 0), ("Pending", None)), ""))
        setv(wa_free_daily_cap=200)

        # ---------------------------------------------------------------- a failing gateway: wait, retry, give up, no duplicate
        W.run()          # sends c2 now
        frappe.db.commit()
        f1 = W.queue_internal(OWNER, f"TEST WAF failing {TAG}", "waf", "d5", TAG)
        frappe.db.commit()
        before = len(W.mock_sent())
        frappe.flags.paris_wa_mock_fail = True
        try:
            W.run()
            frappe.db.commit()
            row = frappe.db.get_value(WA, f1, ["status", "attempts", "next_try"], as_dict=True)
            check("failed_try_waits_queued", lambda: (row.status == "Pending" and row.attempts == 1 and row.next_try, str(row)))
            W.run()
            frappe.db.commit()
            check("no_try_before_its_time", lambda: (frappe.db.get_value(WA, f1, "attempts") == 1, ""))
            for _i in range(WL.MAX_TRIES):
                frappe.db.set_value(WA, f1, "next_try", add_to_date(now_datetime(), minutes=-1), update_modified=False)
                frappe.db.commit()
                W.run()
                frappe.db.commit()
            row = frappe.db.get_value(WA, f1, ["status", "attempts", "error"], as_dict=True)
            check("gives_up_after_the_last_try", lambda: (row.status == "Failed" and row.attempts == WL.MAX_TRIES and "gave up" in (row.error or ""), str(row)))
        finally:
            frappe.flags.paris_wa_mock_fail = False
        check("a_failing_gateway_sent_nothing", lambda: (len(W.mock_sent()) == before, ""))

        # ---------------------------------------------------------------- link-only text
        setv(wa_free_link_only=1)
        l1 = W.queue_internal(OWNER, f"TEST WAF short 1,234 جنيه في فرع ب {TAG}", "waf", "d6", TAG)
        frappe.db.commit()
        W.run()
        frappe.db.commit()
        last = [m for m in W.mock_sent() if m["idem"] == l1]
        check("link_only_carries_no_figure", lambda: (last and "1,234" not in last[0]["text"] and "فرع" not in last[0]["text"] and WL.LINK_ONLY_AR in last[0]["text"], str(last)[:160]))
        setv(wa_free_link_only=0)

        # ---------------------------------------------------------------- the owner stops someone
        check("owner_stops_a_person", lambda: as_user(OWNER, lambda: W.remove(U["mgr"]))["ok"] and bool(frappe.db.get_value(REC, {"user": U["mgr"]}, "stopped_on")))
        check("others_cannot_stop_a_person", lambda: refused(lambda: as_user(U["sysmgr"], lambda: W.remove(OWNER)), "OWNER_ONLY"))
        frappe.db.commit()
    finally:
        for u in [x for x in U.values()] + ([OW.owner_account()] if OW.owner_account() else []):
            name = frappe.db.get_value(REC, {"user": u}, "name")
            if name and not (had_rec and had_rec.name == name):
                frappe.db.set_value(REC, name, {"stopped_on": now_datetime(), "stop_reason": "the test run ended"}, update_modified=False)
        if had_rec:
            frappe.db.set_value(REC, had_rec.name, {k: had_rec[k] for k in ("phone", "consent_on", "stopped_on", "stop_reason", "key_version")}, update_modified=False)
        setv(**{k: (v if v is not None else (20 if k == "wa_free_daily_cap" else (None if k == "wa_free_provider" else 0))) for k, v in keep.items()})
        if not had_owner:
            setv(owner_account=None)
        frappe.db.set_single_value("System Settings", "enable_scheduler", had_sched or 0)
        frappe.db.commit()
        frappe.cache.delete_value(W.MOCK_KEY)


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_wafree_runtime", "exec"), {"__name__": "__paris_wafree__"})

print("INFO paris_wafree end of script", flush=True)
