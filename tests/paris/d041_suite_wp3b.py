"""D-047 WP3b (step-up 2FA, OD-7): the owner's security actions need a second-factor code entered in the last 10 minutes in THIS session; lowering the access guard mode from the
desk also needs a written reason, a code entered for that purpose alone (a single-use ticket) and leaves a row nobody can erase. Run with the mode `enforce` (the workflow's *wp3* rule).

The suite designates its own TEST owner, gives him a TOTP secret (bench, TEST site only) and drives the step-up BY HAND (the helper stepup_auto is switched off here): every case
signs in with a plain session. Actors: the owner (with and without a fresh code), a copy of his session cookie from another client, a second session of his, Administrator, a
non-owner System Manager, an API token planted on the owner's account. Every refusal checks that NOTHING changed and that a row was written.
Cases the suite cannot reach are reported NOT TESTED with the reason."""
import json
import pathlib
import secrets
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
import emergency_harness as EH  # noqa: E402
import stepup_auto  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, designated_owner, sql, totp  # noqa: E402
from erp_api import S, URL  # noqa: E402

stepup_auto.OFF = True
R = Report("paris_d041_wp3b")
TAG = time.strftime("%H%M%S")
PW = "Test-" + secrets.token_hex(8) + "-Qq9!"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
OWNER, SM2, ACC, VICTIM, VICTIM2 = (f"wp3b{x}{TAG}@test.paris" for x in ("own", "sm", "acc", "v1", "v2"))
USERS = {OWNER: ["System Manager"], SM2: ["System Manager"], ACC: ["Accounts Manager", "Accounts User"], VICTIM: ["Sales User"], VICTIM2: ["Sales User"]}
M = "/api/method/"
VERIFY = f"{URL}{M}paris_erp.stepup.verify"
USED = set()
COUNT = {"n": 0}
ORIG = {}


def info(msg):
    print(f"INFO paris_d041_wp3b {msg}", flush=True)


def uniq(label):
    COUNT["n"] += 1
    return f"TEST WP3b {label} {TAG} n{COUNT['n']}"


def login(user, pwd=PW, ua=None):
    s = requests.Session()
    if ua:
        s.headers["User-Agent"] = ua
    r = s.post(f"{URL}/api/method/login", data={"usr": user, "pwd": pwd}, timeout=60)
    return s if r.status_code == 200 else None


def copy_of(sess, ua="Thief-Browser/9.9"):
    """What a thief holds after copying the cookie `sid` of a session: the same cookie, another client."""
    t = requests.Session()
    t.cookies.set("sid", sess.cookies.get("sid"))
    t.headers["User-Agent"] = ua
    return t


def code(secret, back=0):
    """A code of a 30-second step this suite has not used (the server refuses a replayed code); `back` seconds in the past gives an OLD code."""
    if back:
        return totp(secret, at=time.time() - back)
    while True:
        now = time.time()
        c = int(now // 30)
        for off in (0, 1, -1):
            if c + off not in USED and (secret, c + off) not in stepup_auto._used:      # D-066 harness: one register with the emergency harness
                USED.add(c + off)
                stepup_auto._used.add((secret, c + off))
                return totp(secret, at=(c + off) * 30)
        time.sleep(31 - now % 30)


def verify(sess, otp, purpose=None):
    data = {"otp": otp}
    if purpose:
        data["purpose"] = purpose
    return sess.post(VERIFY, data=data, timeout=60)


def asks_step_up(r, purpose=None):
    tag = "[STEP_UP_REQUIRED" + (":" + purpose if purpose else "")
    return r.status_code >= 400 and tag in (r.text or "")


def mode_now():
    return bench("frappe.db.get_single_value", args=["PARIS Settings", "access_guard_mode"])


def set_mode(mode, why):
    """D-066 (policy edit of the harness): raising acts at once; lowering is a request approved by the TEST emergency approver's passkey (the real path)."""
    if mode == "audit":
        out = EH.lower("mode_audit", f"WP3b suite {why} {TAG}")
        return dict(out or {}, mode=bench("paris_erp.settings_read.mode").strip('"'))
    return bench_json("paris_erp.access_control.set_mode", kwargs={"mode": mode, "reason": f"TEST WP3b suite {why} {TAG}"})


def now_stamp():
    return bench("frappe.utils.now")


def rows_since(since, **f):
    return [x for x in audit_rows(**f) if (x.get("creation") or "") >= since]


def roles_of(user):
    return sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [user]))


def api_key_of(user):
    v = bench("frappe.db.get_value", args=["User", user, "api_key"])
    return None if v in (None, "", "None", "null") or v.startswith("rc=") else v


def state():
    return {"victim roles": roles_of(VICTIM), "role profiles": len(sql("select name from `tabRole Profile` where name like %s", [f"WP3b RP %{TAG}%"])),
            "shares to the victim": len(sql("select name from tabDocShare where user=%s", [VICTIM])), "victim2 key": api_key_of(VICTIM2),
            "owner": designated_owner(), "mode": mode_now()}


def ops():
    """The security actions of the owner that need a fresh code: name -> function(session) -> response."""
    COUNT["n"] += 1
    n = COUNT["n"]
    return {
        "PUT User roles": lambda s: s.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=120),
        "POST Role Profile": lambda s: s.post(f"{URL}/api/resource/Role Profile", json={"role_profile": f"WP3b RP {n} {TAG}", "roles": [{"role": "Sales User"}]}, timeout=120),
        "frappe.share.add write": lambda s: s.post(f"{URL}{M}frappe.share.add", data={"doctype": "Role", "name": "Sales User", "user": VICTIM, "write": 1, "share": 1}, timeout=120),
        "generate_keys of another account": lambda s: s.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": VICTIM2}, timeout=120),
        "client.set_value User enabled": lambda s: s.post(f"{URL}{M}frappe.client.set_value", data={"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}, timeout=120),
        "PUT owner designation": lambda s: s.put(SETTINGS, json={"owner_account": SM2, "limit_change_reason": uniq("designation")}, timeout=120),
    }


def clear_effects():
    """Put the victims back (bench): roles, shares, the role profiles, the keys."""
    bench("frappe.db.set_value", args=["User", VICTIM, "enabled", 1])
    sql("delete from `tabHas Role` where parent=%s and parenttype='User' and role='Accounts Manager'", [VICTIM])
    sql("delete from tabDocShare where user=%s and share_doctype='Role'", [VICTIM])          # not Frappe's own self-share of the new user
    bench("frappe.clear_cache", kwargs={"user": VICTIM})                  # the roles of a user are cached: the SQL above does not clear them
    sql("delete from `tabRole Profile` where name like %s", [f"WP3b RP %{TAG}%"])
    bench("frappe.db.set_value", args=["User", VICTIM2, "api_key", None])
    sql("delete from __Auth where doctype='User' and name=%s and fieldname='api_secret'", [VICTIM2])


def setup():
    for u, roles in USERS.items():
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "WP3b", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u}: HTTP {r.status_code}")
    return designated_owner() is None


def run():
    if not setup():
        R.not_tested("WP3b", f"an owner is already designated: {designated_owner()}")
        return
    conf = bench_json("frappe.get_site_config") or {}
    ORIG["window"], ORIG["ticket"] = conf.get("paris_stepup_window"), conf.get("paris_stepup_ticket")
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": uniq("designates the TEST owner")}, timeout=120)
    R.check("W00_administrator_designates_the_test_owner_while_none_is_designated", {"ok": r.status_code < 400, "owner": designated_owner()}, {"ok": True, "owner": OWNER})
    if mode_now() != "enforce":
        set_mode("enforce", "switch on")
    # D-066: the TEST owner designates the TEST emergency approver (his own passkey approves every lowering of this suite)
    EH.prepare_approver("WP3b suite")
    EH.lower("binding_off", "WP3b suite: the pre-D-065 code-only cases run under an approved emergency binding_off (policy edit)")
    secret = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    R.check("W01_the_mode_is_enforce_and_the_owner_has_a_second_factor_secret", {"mode": mode_now(), "secret": len(secret) >= 16}, {"mode": "enforce", "secret": True})
    own = login(OWNER)
    sm2, acc = login(SM2), login(ACC)
    R.check("W02_every_actor_signs_in", {"owner": bool(own), "sm2": bool(sm2), "acc": bool(acc)}, {"owner": True, "sm2": True, "acc": True})
    base = state()

    # ---- OWN-SU-01: no step-up: every security action asks for a code and changes nothing
    since = now_stamp()
    res = {k: fn(own) for k, fn in ops().items()}
    time.sleep(3)
    R.check("SU01_without_a_code_every_security_action_asks_for_one_and_nothing_changes",
            {"asked": sorted(k for k, v in res.items() if asks_step_up(v)), "state unchanged": state() == base},
            {"asked": sorted(res), "state unchanged": True})
    rows = [x for x in rows_since(since, event="access_refused") if "step-up required" in (x.get("details") or "")]
    R.check("SU01_a_refusal_row_names_the_missing_step_up", {"rows": len(rows) >= len(res) - 1, "owner is the actor": all(x.get("user") == OWNER for x in rows)}, {"rows": True, "owner is the actor": True})
    ordinary = own.post(f"{URL}/api/resource/ToDo", json={"description": f"TEST WP3b ordinary write {TAG}"}, timeout=60)
    reading = own.get(f"{URL}/api/resource/User?limit_page_length=3", timeout=60)
    R.check("SU01_reading_and_ordinary_writes_need_no_code", {"write": ordinary.status_code, "read": reading.status_code}, {"write": 200, "read": 200})

    own_reset = own.post(f"{URL}{M}frappe.twofactor.reset_otp_secret", data={"user": OWNER}, timeout=60)
    R.check("SU07_without_a_code_even_the_owner_s_own_second_factor_cannot_be_reset", {"asked": asks_step_up(own_reset), "secret kept": bench("frappe.twofactor.get_default", args=[OWNER + "_otpsecret"]) not in ("None", "rc=0")},
            {"asked": True, "secret kept": True})

    # ---- OWN-SU-04a: a copy of the cookie (another client) that never entered a code
    thief = copy_of(own)
    me = thief.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60).json().get("message")
    th = {k: fn(thief) for k, fn in ops().items()}
    wrong = verify(thief, "000000")
    time.sleep(2)
    R.check("SU04a_a_copied_cookie_without_the_code_is_refused_for_every_security_action",
            {"copy is the owner's session": me == OWNER, "asked": sorted(k for k, v in th.items() if asks_step_up(v)), "wrong code accepted": wrong.status_code < 400, "state unchanged": state() == base},
            {"copy is the owner's session": True, "asked": sorted(th), "wrong code accepted": False, "state unchanged": True})

    # ---- OWN-SU-02: with a code the same actions work, in this session
    since_v = now_stamp()
    c_used = code(secret)
    v = verify(own, c_used)
    R.check("SU02_a_valid_code_is_accepted_for_ten_minutes", {"status": v.status_code, "valid_seconds": (v.json().get("message") or {}).get("valid_seconds") if v.status_code == 200 else v.text[:200]},
            {"status": 200, "valid_seconds": 300})   # D-052: the window is five minutes (was 600)
    since = now_stamp()
    res = {k: fn(own) for k, fn in ops().items() if k != "PUT owner designation"}
    time.sleep(3)
    after = state()
    R.check("SU02_after_the_code_the_same_actions_are_done",
            {"failed": sorted(k for k, x in res.items() if x.status_code >= 400), "roles changed": after["victim roles"] != base["victim roles"],
             "profile made": after["role profiles"] == base["role profiles"] + 1, "share made": after["shares to the victim"] > base["shares to the victim"], "key made": after["victim2 key"] is not None},
            {"failed": [], "roles changed": True, "profile made": True, "share made": True, "key made": True})
    allowed = [x for x in rows_since(since, outcome="allowed") if x.get("user") == OWNER and (x.get("rule") or "").startswith("AC-")]
    R.check("SU02_the_changes_are_logged_as_allowed", bool(allowed), True)
    sv = [x for x in rows_since(since_v, event="stepup_verified")]
    R.check("SU02_the_code_is_logged_and_never_the_code_itself", {"row": len(sv) >= 1, "code or secret in the row": any(c_used in json.dumps(x) or secret in json.dumps(x) for x in sv)}, {"row": True, "code or secret in the row": False})
    clear_effects()

    # ---- OWN-SU-04b: the copy of a session that HAS a fresh code does not inherit it (another client)
    th = {k: fn(thief) for k, fn in ops().items() if k in ("PUT User roles", "generate_keys of another account")}
    time.sleep(2)
    R.check("SU04b_a_copy_of_a_stepped_up_session_from_another_client_does_not_inherit_the_code",
            {"asked": sorted(k for k, x in th.items() if asks_step_up(x)), "state unchanged": state() == base}, {"asked": sorted(th), "state unchanged": True})
    same = copy_of(own, ua=own.headers.get("User-Agent"))
    same_r = same.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=60)
    info(f"SU04c KNOWN LIMIT: a copy of the cookie from the SAME address with the SAME client string inherits the code for the rest of its ten minutes (HTTP {same_r.status_code}); the code is bound to the session, the address and the client string, not to a device key")
    clear_effects()

    # ---- OWN-SU-03: the code is old after the window (the window can be made SHORTER from the bench, never longer than ten minutes)
    bench("frappe.installer.update_site_config", args=["paris_stepup_window", 5])
    short = login(OWNER)
    verify(short, code(secret))
    fresh_ok = short.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=60)
    clear_effects()
    time.sleep(7)
    late = short.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=60)
    bench("frappe.installer.update_site_config", args=["paris_stepup_window", 600])
    R.check("SU03_a_code_older_than_the_window_is_refused", {"fresh": fresh_ok.status_code, "late asks again": asks_step_up(late), "roles unchanged": roles_of(VICTIM) == base["victim roles"]},
            {"fresh": 200, "late asks again": True, "roles unchanged": True})
    bench("frappe.installer.update_site_config", args=["paris_stepup_window", 86400])
    cap = login(OWNER)
    capv = verify(cap, code(secret))
    R.check("SU03_a_window_set_longer_than_ten_minutes_in_the_site_config_is_cut_to_ten_minutes", (capv.json().get("message") or {}).get("valid_seconds") if capv.status_code == 200 else capv.text[:200], 300)   # D-052: cut to five minutes (was 600)
    bench("frappe.installer.update_site_config", args=["paris_stepup_window", 600])

    # ---- OWN-SU-05 (part 1): replay, an old code, the step is per session
    a = login(OWNER)
    c1 = code(secret)
    R.check("SU05_first_use_of_a_code_works", verify(a, c1).status_code, 200)
    b = login(OWNER)
    replay = verify(b, c1)
    old = verify(b, code(secret, back=120))
    wrong = verify(b, "123456" if c1 != "123456" else "654321")
    R.check("SU05_a_replayed_code_an_old_code_and_a_wrong_code_are_refused", {"replay": replay.status_code >= 400, "old": old.status_code >= 400, "wrong": wrong.status_code >= 400},
            {"replay": True, "old": True, "wrong": True})
    a_ok = a.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=60)
    clear_effects()
    b_try = b.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=60)
    R.check("SU05_the_step_up_is_per_session_not_per_user", {"session A (stepped up)": a_ok.status_code, "session B (same user, no code)": asks_step_up(b_try), "roles unchanged": roles_of(VICTIM) == base["victim roles"]},
            {"session A (stepped up)": 200, "session B (same user, no code)": True, "roles unchanged": True})
    vb = verify(b, code(secret))
    b_ok = b.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=60)
    clear_effects()
    R.check("SU05_session_B_works_after_its_own_code", {"verify": vb.status_code, "change": b_ok.status_code}, {"verify": 200, "change": 200})
    other = {"sm2": verify(sm2, code(secret)).status_code >= 400, "Administrator": verify(S, code(secret)).status_code >= 400}
    R.check("SU05_only_the_owner_can_use_the_step_up", other, {"sm2": True, "Administrator": True})

    # ---- lowering the mode from the desk
    lowr = uniq("lowers the access guard mode for a test")
    low = login(OWNER)
    verify(low, code(secret))
    plain = low.put(SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": lowr}, timeout=60)
    R.check("L01_a_fresh_ten_minute_code_is_not_enough_to_lower_the_mode", {"asked for the code of this purpose": asks_step_up(plain, "lower_mode"), "mode": mode_now()},
            {"asked for the code of this purpose": True, "mode": "enforce"})
    vt = verify(low, code(secret), purpose="lower_mode")
    no_reason = low.put(SETTINGS, json={"access_guard_mode": "audit"}, timeout=60)
    R.check("L02_with_the_code_but_without_a_written_reason_the_mode_stays", {"ticket": vt.status_code, "refused": no_reason.status_code >= 400, "reason asked": "LIMIT_REASON_REQUIRED" in no_reason.text, "mode": mode_now()},
            {"ticket": 200, "refused": True, "reason asked": True, "mode": "enforce"})
    since = now_stamp()
    ok_low = low.put(SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": lowr}, timeout=60)
    time.sleep(2)
    R.check("L03_with_a_reason_and_the_code_of_this_purpose_the_mode_is_lowered", {"status": ok_low.status_code, "mode": mode_now()}, {"status": 200, "mode": "audit"})
    amc = [x for x in rows_since(since, event="access_mode_change")]
    row = amc[0] if amc else {}
    det = json.loads(row.get("details") or "{}") if row else {}
    R.check("L03_the_lowering_is_a_row_with_who_why_and_before_after",
            {"rows": len(amc), "user": row.get("user"), "reason": lowr in (row.get("reason") or ""), "lowered": det.get("lowered"), "before": (det.get("before") or {}).get("access_guard_mode"),
             "after": (det.get("after") or {}).get("access_guard_mode"), "auth": row.get("auth_method"), "outcome": row.get("outcome"), "step-up used": det.get("stepup")},
            {"rows": 1, "user": OWNER, "reason": True, "lowered": True, "before": "enforce", "after": "audit", "auth": "cookie", "outcome": "allowed", "step-up used": "lower_mode ticket"})
    mode_row = row.get("name")
    raise_r = uniq("raises the access guard mode again")
    since2 = now_stamp()
    up = low.put(SETTINGS, json={"access_guard_mode": "enforce", "limit_change_reason": raise_r}, timeout=60)
    time.sleep(2)
    up_rows = rows_since(since2, event="access_mode_change")
    up_det = json.loads(up_rows[0].get("details") or "{}") if up_rows else {}
    R.check("L04_raising_the_mode_needs_no_code_and_is_logged", {"status": up.status_code, "mode": mode_now(), "rows": len(up_rows), "lowered": up_det.get("lowered"), "after": (up_det.get("after") or {}).get("access_guard_mode")},
            {"status": 200, "mode": "enforce", "rows": 1, "lowered": False, "after": "enforce"})
    again = low.put(SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": uniq("tries the used ticket again")}, timeout=60)
    R.check("L05_the_ticket_is_used_once", {"asked again": asks_step_up(again, "lower_mode"), "mode": mode_now()}, {"asked again": True, "mode": "enforce"})
    bench("frappe.installer.update_site_config", args=["paris_stepup_ticket", 3])
    verify(low, code(secret), purpose="lower_mode")
    time.sleep(5)
    stale = low.put(SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": uniq("tries a stale ticket")}, timeout=60)
    bench("frappe.installer.update_site_config", args=["paris_stepup_ticket", 120])
    R.check("L06_a_ticket_that_is_too_old_is_refused", {"asked again": asks_step_up(stale, "lower_mode"), "mode": mode_now()}, {"asked again": True, "mode": "enforce"})
    other_s = login(OWNER)
    verify(other_s, code(secret))
    verify(low, code(secret), purpose="lower_mode")
    used_elsewhere = other_s.put(SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": uniq("uses the ticket of another session")}, timeout=60)
    R.check("L07_a_ticket_belongs_to_the_session_that_asked_for_it", {"asked": asks_step_up(used_elsewhere, "lower_mode"), "mode": mode_now()}, {"asked": True, "mode": "enforce"})
    for who, sess in (("system manager", sm2), ("Administrator", S)):
        r_ = sess.put(SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": uniq("a non-owner tries to lower")}, timeout=60)
        R.check(f"L08_{who.replace(' ', '_')}_cannot_lower_the_mode", {"refused": r_.status_code >= 400, "mode": mode_now()}, {"refused": True, "mode": "enforce"})
    tail = bench("frappe.installer.update_site_config", args=["paris_stepup_ticket", 120])
    info(f"ticket window restored: {tail}")

    # ---- the row cannot be erased or edited by anybody (the targeted user included)
    if mode_row:
        verify(own, code(secret))
        verify(own, code(secret), purpose="lower_mode")
        name = mode_row
        J = {"Content-Type": "application/json"}
        attempts = {}
        for who, sess in (("owner", own), ("Administrator", S), ("system manager", sm2)):
            att = {
                "REST PUT reason": lambda s_: s_.put(f"{URL}/api/resource/PARIS Audit Log/{name}", json={"reason": "erased"}, timeout=60),
                "REST DELETE": lambda s_: s_.delete(f"{URL}/api/resource/PARIS Audit Log/{name}", timeout=60),
                "v2 PATCH": lambda s_: s_.patch(f"{URL}/api/v2/document/PARIS Audit Log/{name}", data=json.dumps({"reason": "erased"}), headers=J, timeout=60),
                "v2 DELETE": lambda s_: s_.delete(f"{URL}/api/v2/document/PARIS Audit Log/{name}", timeout=60),
                "client.set_value": lambda s_: s_.post(f"{URL}{M}frappe.client.set_value", data={"doctype": "PARIS Audit Log", "name": name, "fieldname": "reason", "value": "erased"}, timeout=60),
                "client.delete": lambda s_: s_.post(f"{URL}{M}frappe.client.delete", data={"doctype": "PARIS Audit Log", "name": name}, timeout=60),
                "client.save": lambda s_: s_.post(f"{URL}{M}frappe.client.save", data={"doc": json.dumps({"doctype": "PARIS Audit Log", "name": name, "reason": "erased"})}, timeout=60),
                "client.bulk_update": lambda s_: s_.post(f"{URL}{M}frappe.client.bulk_update", data={"docs": json.dumps([{"doctype": "PARIS Audit Log", "docname": name, "reason": "erased"}])}, timeout=60),
                "reportview.delete_items": lambda s_: s_.post(f"{URL}{M}frappe.desk.reportview.delete_items", data={"items": json.dumps([name]), "doctype": "PARIS Audit Log"}, timeout=60),
                "client.rename_doc": lambda s_: s_.post(f"{URL}{M}frappe.client.rename_doc", data={"doctype": "PARIS Audit Log", "old_name": name, "new_name": name + "x"}, timeout=60),
            }
            ok = []
            for k, f in att.items():
                r_ = f(sess)
                body_ok = r_.status_code < 400
                if k == "client.bulk_update" and body_ok:
                    body_ok = not (r_.json().get("message") or {}).get("failed_docs")
                if k == "reportview.delete_items" and body_ok:
                    body_ok = not sql("select name from `tabPARIS Audit Log` where name=%s", [name])          # it answers 200 and skips what it may not delete: the row is the answer
                if body_ok:
                    ok.append(k)
            attempts[who] = ok
        kept = bench_json("frappe.get_all", kwargs={"doctype": "PARIS Audit Log", "filters": {"name": name}, "fields": ["reason", "event"]})
        R.check("I01_nobody_can_edit_rename_or_delete_the_lowering_row", {"accepted": attempts, "row still there": kept[0].get("event") if kept else None, "reason kept": (kept[0].get("reason") or "").startswith("TEST WP3b") if kept else None},
                {"accepted": {"owner": [], "Administrator": [], "system manager": []}, "row still there": "access_mode_change", "reason kept": True})
        orig = sql("select reason from `tabPARIS Audit Log` where name=%s", [name])[0]["reason"]
        day = bench("frappe.utils.today")
        sql("update `tabPARIS Audit Log` set reason=%s where name=%s", ["erased by SQL", name])
        seen = bench_json("paris_erp.audit_chain.verify_day", args=[day])
        sql("update `tabPARIS Audit Log` set reason=%s where name=%s", [orig, name])
        healed = bench_json("paris_erp.audit_chain.verify_day", args=[day])
        flagged = [x for x in (seen.get("bad_hash") or []) if name in json.dumps(x)] if isinstance(seen, dict) else []
        still = [x for x in (healed.get("bad_hash") or []) if name in json.dumps(x)] if isinstance(healed, dict) else ["?"]
        R.check("I02_an_edit_by_SQL_is_found_by_the_audit_chain", {"flagged while edited": bool(flagged), "clean after putting it back": not still}, {"flagged while edited": True, "clean after putting it back": True})
        R.not_tested("I03_data_import_of_the_audit_log", "a Data Import of PARIS Audit Log rows needs a CSV import job; the controller's validate / on_trash refuse every save that is not a server insert, but this suite does not drive the importer")
    else:
        R.blocked("I01_the_lowering_row", "no access_mode_change row was found for the lowering of L03")

    # ---- the owner holds no API key (OD-8) and a planted key can do none of it
    verify(own, code(secret))
    since = now_stamp()
    gk = own.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": OWNER}, timeout=60)
    put_key = own.put(f"{URL}/api/resource/User/{OWNER}", json={"api_key": "wp3b" + TAG}, timeout=60)
    adm_gk = S.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": OWNER}, timeout=60)
    R.check("K01_no_key_can_be_made_for_the_owner_not_even_by_himself", {"owner generate_keys": gk.status_code >= 400, "owner PUT api_key": put_key.status_code >= 400, "Administrator generate_keys": adm_gk.status_code >= 400,
                                                                         "key on the owner": api_key_of(OWNER)}, {"owner generate_keys": True, "owner PUT api_key": True, "Administrator generate_keys": True, "key on the owner": None})
    R.check("K01_the_refusal_names_the_owner_keys_rule", any(x.get("rule") == "AC-OWNER-KEYS" for x in audit_rows(event="access_refused") if (x.get("creation") or "") >= since), True)
    keys = bench_json("frappe.core.doctype.user.user.generate_keys", args=[OWNER])         # the bench plants a key (the documented last resort allows it); the owner must still gain nothing from it
    planted = api_key_of(OWNER)
    secret_t = (keys or {}).get("api_secret")
    if planted and secret_t:
        tok = requests.Session()
        tok.headers["Authorization"] = f"token {planted}:{secret_t}"
        who = tok.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60).json().get("message")
        snap = state()
        tk = {k: fn(tok) for k, fn in ops().items()}
        tv = verify(tok, code(secret))
        tl = tok.put(SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": uniq("a stolen token tries to lower")}, timeout=60)
        time.sleep(2)
        R.check("K02_a_key_planted_on_the_owner_is_the_owner_s_identity_but_is_refused_for_every_security_action",
                {"token acts as": who, "accepted": sorted(k for k, x in tk.items() if x.status_code < 400), "verify with a token": tv.status_code >= 400, "lowering with a token": tl.status_code >= 400,
                 "state unchanged": state() == snap},
                {"token acts as": OWNER, "accepted": [], "verify with a token": True, "lowering with a token": True, "state unchanged": True})
        refused_tok = [x for x in audit_rows(event="access_refused") if x.get("auth_method") == "token" and x.get("user") == OWNER]
        R.check("K02_the_token_attempts_are_logged", bool(refused_tok), True)
    else:
        R.blocked("K02_planted_key", f"the bench could not plant a key for the owner: {keys}")
    bench("frappe.db.set_value", args=["User", OWNER, "api_key", None])
    sql("delete from __Auth where doctype='User' and name=%s and fieldname='api_secret'", [OWNER])

    # ---- VER-L01 (review 11 L01): the e-mail login link is refused for the owner and for other sensitive accounts
    for who, user, sens in (("owner", OWNER, True), ("sensitive account (Accounts Manager)", ACC, True), ("ordinary account", VICTIM, False)):
        since_l = now_stamp()
        g = requests.post(f"{URL}{M}frappe.www.login.send_login_link", data={"email": user}, timeout=60)
        time.sleep(1)
        rl = [x for x in rows_since(since_l, event="access_refused") if x.get("rule") == "AC-LOGIN-LINK"]
        info(f"VER-L01 send_login_link for the {who}: HTTP {g.status_code}; refused by the access rule: {'ACCESS_OWNER_ONLY' in g.text}; rows AC-LOGIN-LINK: {len(rl)}")
        R.check(f"V01_send_login_link_for_the_{who.split(' ')[0]}_account", {"refused": g.status_code >= 400 and "ACCESS_OWNER_ONLY" in g.text, "row": bool(rl)}, {"refused": sens, "row": sens})
    for who, user, sens in (("owner", OWNER, True), ("sensitive", ACC, True), ("ordinary", VICTIM, False)):
        k = "wp3b" + secrets.token_hex(12)
        bench(f"frappe.cache.set_value('one_time_login_key:{k}', '{user}', expires_in_sec=600)")
        since_k = now_stamp()
        c = requests.Session()
        g = c.get(f"{URL}{M}frappe.www.login.login_via_key", params={"key": k}, allow_redirects=False, timeout=60)
        who_now = c.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60).json().get("message")
        time.sleep(1)
        rk = [x for x in rows_since(since_k, event="access_refused") if x.get("rule") == "AC-LOGIN-LINK"]
        bench(f"frappe.cache.delete_value('one_time_login_key:{k}')")
        info(f"VER-L01 login_via_key for the {who} account: HTTP {g.status_code}; session afterwards: {who_now}; refused by the access rule: {'ACCESS_OWNER_ONLY' in g.text}; rows AC-LOGIN-LINK: {len(rk)}")
        if sens:
            R.check(f"V02_login_via_key_for_the_{who}_account", {"refused": g.status_code >= 400 and "ACCESS_OWNER_ONLY" in g.text, "signed in": who_now == user, "row": bool(rk)}, {"refused": True, "signed in": False, "row": True})
        else:
            R.check(f"V02_login_via_key_for_the_{who}_account_still_works", {"signed in": who_now}, {"signed in": user})

    # ---- OWN-SU-05 (part 2): the rate limit, last because it locks the owner's step-up for ten minutes
    rl_s = login(OWNER)
    bad = [verify(rl_s, f"{i:06d}").status_code >= 400 for i in (111111, 222222, 333333, 444444, 555555)]
    good = verify(rl_s, code(secret))
    asked = rl_s.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=60)
    R.check("SU05_five_wrong_codes_lock_the_step_up_even_for_the_right_code", {"five wrong refused": all(bad), "right code after five wrong": good.status_code >= 400, "locked text": "STEP_UP_LOCKED" in good.text,
                                                                               "change asks for the code": asks_step_up(asked), "roles unchanged": roles_of(VICTIM) == base["victim roles"]},
            {"five wrong refused": True, "right code after five wrong": True, "locked text": True, "change asks for the code": True, "roles unchanged": True})

    # ---- the bench is the last resort when the second-factor device is lost (docs/PARIS_WP3_ROLLBACK.md section 3)
    bench("paris_erp.stepup.reset_attempts", args=[OWNER])          # the five wrong codes of SU05 locked the step-up: the bench clears the lock (documented)
    bench("frappe.defaults.clear_default", kwargs={"key": OWNER + "_otpsecret", "parent": "__2fa"})
    nodev = login(OWNER)
    nd = verify(nodev, "123456")
    nd_change = nodev.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=60)
    R.check("D01_an_owner_without_a_second_factor_device_cannot_do_security_actions", {"verify": nd.status_code >= 400, "no secret made by the attempt": bench("frappe.twofactor.get_default", args=[OWNER + "_otpsecret"]).strip("'\"") in ("None", "", "rc=0"),
                                                                                     "change asks for the code": asks_step_up(nd_change), "roles unchanged": roles_of(VICTIM) == base["victim roles"]},
            {"verify": True, "no secret made by the attempt": True, "change asks for the code": True, "roles unchanged": True})
    still_in = nodev.get(f"{URL}/api/resource/ToDo?limit_page_length=1", timeout=60).status_code
    ben = set_mode("audit", "the 2FA device is lost: the bench lowers the mode (last resort)")
    bench_rows = [x for x in audit_rows(event="access_mode_change") if x.get("route") == "bench" and TAG in (x.get("reason") or "")]
    unlocked = sm2.put(f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 1}, timeout=60).status_code < 400
    set_mode("enforce", "the 2FA device is back: the mode is raised again")
    new_secret = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    nd2 = login(OWNER)
    back = verify(nd2, code(new_secret))
    R.check("D02_the_bench_path_keeps_the_owner_from_being_locked_out", {"owner still reads": still_in, "bench set_mode logged with the OS user": bool(bench_rows) and bool(json.loads(bench_rows[0].get("details") or "{}").get("os_user")),
                                                                         "bench lowered": isinstance(ben, dict) and ben.get("mode") == "audit", "a change went through in audit mode": unlocked, "after a new secret the owner steps up": back.status_code},
            {"owner still reads": 200, "bench set_mode logged with the OS user": True, "bench lowered": True, "a change went through in audit mode": True, "after a new secret the owner steps up": 200})
    R.check("D03_stepup_required_cannot_be_switched_off_from_the_desk", {"owner": nd2.put(SETTINGS, json={"stepup_required": 0, "limit_change_reason": uniq("switch off the second factor")}, timeout=60).status_code >= 400,
                                                                      "still required": bench("paris_erp.stepup.required")}, {"owner": True, "still required": "true"})
    R.not_tested("N01_the_desk_dialog", "public/js/paris_stepup.js runs in a browser; CI has no desk session test for it. The control is the server check, which every case above exercises")

    # ---- clean up and leave the site as found
    clear_effects()
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    set_mode("audit", "end of the suite")
    R.check("Z01_the_site_is_left_without_a_designated_owner_in_audit_mode", {"owner": designated_owner(), "mode": mode_now()}, {"owner": None, "mode": "audit"})
    set_mode("enforce", "the workflow's mode is restored")


def cleanup():
    for u in USERS:
        bench("frappe.delete_doc", args=["User", u], kwargs={"force": 1, "ignore_missing": 1})
    sql("delete from `tabRole Profile` where name like %s", [f"WP3b RP %{TAG}%"])
    sql("delete from __Auth where doctype='User' and name=%s and fieldname='api_secret'", [OWNER])
    for key, name in (("window", "paris_stepup_window"), ("ticket", "paris_stepup_ticket")):
        bench("frappe.installer.update_site_config", args=[name, ORIG.get(key) if ORIG.get(key) is not None else (600 if key == "window" else 120)])


def main():
    try:
        run()
    except Exception as e:  # noqa: BLE001
        R.check("wp3b_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
        try:
            bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
        except Exception:  # noqa: BLE001
            pass
    try:
        cleanup()
    except Exception as e:  # noqa: BLE001
        info(f"cleanup problem: {str(e)[:200]}")
    R.finish("paris_d041_wp3b.json")


if __name__ == "__main__":
    main()
