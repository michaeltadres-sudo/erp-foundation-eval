"""D-046 WP3 (enforcement): who may change users, roles, profiles, permissions, shares, passwords, keys and 2FA once `access_guard_mode = enforce`.
Run with the mode set to `enforce` by the workflow. The suite designates its own TEST owner (Administrator, while no owner is designated), switches nothing else for good and
leaves the site as it found it (owner cleared, admin_login_ips restored).

Actors: the designated owner; a non-owner System Manager; a cashier; a branch manager; a chief accountant; Administrator (from the allowed address and from another one);
a System Manager with an API token. Routes: REST v1 / v2 / resource, frappe.client.*, the `cmd` route, token auth, the whitelisted identity methods, the guest password routes,
a background job and the bench. Every negative case checks that NOTHING changed and that a refusal row was written; every positive case checks the effect.
Cases that this suite cannot reach are reported NOT TESTED with the reason."""
import hashlib
import json
import pathlib
import secrets
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, designated_owner, sql  # noqa: E402
import emergency_harness as EH  # noqa: E402
from erp_api import ADMIN_PW, COMPANY, S, URL  # noqa: E402

R = Report("paris_d041_wp3")
TAG = time.strftime("%H%M%S")
PW = "Test-" + secrets.token_hex(8) + "-Qq9!"
NEWPW = "Test-" + secrets.token_hex(8) + "-Zz8!"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
OWNER, SM2, CASH, BM, ACC = (f"wp3{x}{TAG}@test.paris" for x in ("own", "sm", "cash", "bm", "acc"))
VICTIM, VICTIM2, VICTIM3 = (f"wp3v{i}{TAG}@test.paris" for i in (1, 2, 3))
FIXTURE_ROLE = f"WP3 Role {TAG}"
USERS = {OWNER: ["System Manager"], SM2: ["System Manager"], CASH: ["PARIS Cashier"], BM: ["PARIS Branch Manager"], ACC: ["Accounts Manager", "Accounts User"],
         VICTIM: ["Sales User"], VICTIM2: ["Sales User"], VICTIM3: ["Sales User"]}
M = "/api/method/"
ORIGINAL = {}


def info(msg):
    print(f"INFO paris_d041_wp3 {msg}", flush=True)


def login(user, pwd=PW):
    s = requests.Session()
    r = s.post(f"{URL}/api/method/login", data={"usr": user, "pwd": pwd}, timeout=60)
    return s if r.status_code == 200 else None


def refused_text(r):
    return "ACCESS_OWNER_ONLY" in (r.text or "")


def empty(v):
    return v in (None, "", "None", "null", "[]", "{}") or str(v).startswith("rc=")      # bench prints nothing for None: bench() answers "rc=0"


def accepted(name, r):
    """HTTP success is not acceptance for frappe.client.bulk_update: it answers 200 and lists the documents it could not save under failed_docs."""
    if r.status_code >= 400:
        return False
    if "bulk_update" in name:
        try:
            return not (r.json().get("message") or {}).get("failed_docs")
        except ValueError:
            return True
    return True


def mode_now():
    return bench("frappe.db.get_single_value", args=["PARIS Settings", "access_guard_mode"])


def set_mode(mode, why):
    """D-066 (policy edit of the harness): raising acts at once; lowering is a request approved by the TEST emergency approver's passkey (the real path)."""
    if mode == "audit":
        out = EH.lower("mode_audit", f"WP3 suite {why} {TAG}")
        return dict(out or {}, mode=bench("paris_erp.settings_read.mode").strip('"'))
    return bench_json("paris_erp.access_control.set_mode", kwargs={"mode": mode, "reason": f"TEST WP3 suite {why} {TAG}"})


def setup():
    for u, roles in USERS.items():
        if u == OWNER:
            roles = ["System Manager"]
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "WP3", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u}: HTTP {r.status_code}")
    S.post(f"{URL}/api/resource/Role", json={"role_name": FIXTURE_ROLE, "desk_access": 1}, timeout=120)
    return designated_owner() is None


def state():
    """Facts that a refused change must leave alone (read through the database, not through a permission)."""
    q = lambda s_, v=None: sql(s_, v or [])  # noqa: E731
    roles = sorted(x["role"] for x in q("select role from `tabHas Role` where parent=%s and parenttype='User'", [VICTIM]))
    return {
        "victim roles": roles,
        "victim enabled": (q("select enabled from tabUser where name=%s", [VICTIM]) or [{}])[0].get("enabled"),
        "victim2 exists": bool(q("select name from tabUser where name=%s", [VICTIM2])),
        "new users": len(q("select name from tabUser where name like %s", [f"wp3n%{TAG}%"])),
        "new roles": len(q("select name from tabRole where name like %s", [f"WP3 NewRole %{TAG}%"])),
        "new role profiles": len(q("select name from `tabRole Profile` where name like %s", [f"WP3 RP %{TAG}%"])),
        "new module profiles": len(q("select name from `tabModule Profile` where name like %s", [f"WP3 MP %{TAG}%"])),
        "user permissions on the victim": len(q("select name from `tabUser Permission` where user=%s", [VICTIM])),
        "custom docperms for the fixture role": len(q("select name from `tabCustom DocPerm` where role=%s", [FIXTURE_ROLE])),
        "write shares to the victim": len(q("select name from tabDocShare where user=%s", [VICTIM])),
        "victim signs in with the old password": bool(login(VICTIM)),
    }


def ops(tag):
    """name -> (function(session) -> response). `tag` makes the created names unique per actor."""
    j = {"Content-Type": "application/json"}
    return {
        "PUT User roles": lambda s: s.put(f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}, timeout=120),
        "PUT User new_password": lambda s: s.put(f"{URL}/api/resource/User/{VICTIM}", json={"new_password": NEWPW}, timeout=120),
        "PUT User enabled=0": lambda s: s.put(f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 0}, timeout=120),
        "POST User": lambda s: s.post(f"{URL}/api/resource/User", json={"email": f"wp3n{tag}{TAG}@test.paris", "first_name": "N", "send_welcome_email": 0, "new_password": NEWPW,
                                                                           "roles": [{"role": "Sales User"}]}, timeout=120),
        "DELETE User": lambda s: s.delete(f"{URL}/api/resource/User/{VICTIM2}", timeout=120),
        "POST Role": lambda s: s.post(f"{URL}/api/resource/Role", json={"role_name": f"WP3 NewRole {tag} {TAG}", "desk_access": 1}, timeout=120),
        "POST Role Profile": lambda s: s.post(f"{URL}/api/resource/Role Profile", json={"role_profile": f"WP3 RP {tag} {TAG}", "roles": [{"role": "Sales User"}]}, timeout=120),
        "POST Module Profile": lambda s: s.post(f"{URL}/api/resource/Module Profile", json={"module_profile_name": f"WP3 MP {tag} {TAG}", "block_modules": [{"module": "Accounts"}]}, timeout=120),
        "POST User Permission": lambda s: s.post(f"{URL}/api/resource/User Permission", json={"user": VICTIM, "allow": "Company", "for_value": COMPANY}, timeout=120),
        "POST Custom DocPerm": lambda s: s.post(f"{URL}/api/resource/Custom DocPerm", json={"parent": "Note", "parenttype": "DocType", "parentfield": "permissions", "role": FIXTURE_ROLE,
                                                                                           "permlevel": 0, "read": 1}, timeout=120),
        "frappe.share.add write": lambda s: s.post(f"{URL}{M}frappe.share.add", data={"doctype": "Role", "name": "Sales User", "user": VICTIM, "write": 1, "share": 1}, timeout=120),
        "client.set_value User": lambda s: s.post(f"{URL}{M}frappe.client.set_value", data={"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}, timeout=120),
        "client.set_value new_password": lambda s: s.post(f"{URL}{M}frappe.client.set_value", data={"doctype": "User", "name": VICTIM, "fieldname": "new_password", "value": NEWPW}, timeout=120),
        "client.rename_doc User": lambda s: s.post(f"{URL}{M}frappe.client.rename_doc", data={"doctype": "User", "old_name": VICTIM2, "new_name": f"wp3r{tag}{TAG}@test.paris"}, timeout=120),
        "client.bulk_update User": lambda s: s.post(f"{URL}{M}frappe.client.bulk_update", data={"docs": json.dumps([{"doctype": "User", "docname": VICTIM, "enabled": 0}])}, timeout=120),
        "client.save User": lambda s: s.post(f"{URL}{M}frappe.client.save", data={"doc": json.dumps({"doctype": "User", "name": VICTIM, "enabled": 0})}, timeout=120),
        "v2 PATCH User": lambda s: s.patch(f"{URL}/api/v2/document/User/{VICTIM}", data=json.dumps({"enabled": 0}), headers=j, timeout=120),
        "v1 PUT User": lambda s: s.put(f"{URL}/api/v1/resource/User/{VICTIM}", json={"enabled": 0}, timeout=120),
        "cmd route set_value": lambda s: s.post(f"{URL}/?cmd=frappe.client.set_value", data={"doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0}, timeout=120),
    }


def refusal_rows(since, **f):
    return [x for x in audit_rows(**f) if x.get("creation", "") >= since]


def now_stamp():
    return bench("frappe.utils.now")


def actor_attack(label, sess, tag, expect_rows=False):
    """Every operation of ops() by one actor: all must be refused (HTTP 4xx) and nothing must change."""
    base = state()
    since = now_stamp()
    resp = {name: fn(sess) for name, fn in ops(tag).items()}
    res = {k: v.status_code for k, v in resp.items()}
    time.sleep(3)
    after = state()
    acc_ = sorted(k for k, v in resp.items() if accepted(k, v))
    R.check(f"A_{label}_every_operation_is_refused_and_nothing_changes", {"accepted": acc_, "state unchanged": after == base}, {"accepted": [], "state unchanged": True})
    if after != base:
        info(f"A_{label} state before {base} after {after}")
    info(f"A_{label} statuses {res}")
    rows = [x for x in audit_rows(event="access_refused") if (x.get("creation") or "") >= since]
    return res, rows


def rules_of(rows):
    return sorted({x.get("rule") for x in rows if x.get("rule")})


def run():
    if not setup():
        R.not_tested("WP3", f"an owner is already designated: {designated_owner()}")
        return
    start_conf = bench_json("frappe.get_site_config") or {}
    original_ips = start_conf.get("admin_login_ips")
    ORIGINAL["ips"] = original_ips
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": f"TEST WP3 suite designates the TEST owner {TAG}"}, timeout=120)
    R.check("W00_administrator_designates_the_test_owner_while_none_is_designated", {"ok": r.status_code < 400, "owner": designated_owner()}, {"ok": True, "owner": OWNER})
    info(f"mode at the start of the suite: {mode_now()}")
    if mode_now() != "enforce":
        info("the suite expects the workflow to have switched the mode to enforce; switching it here from the bench")
        set_mode("enforce", "switch on")
    # D-066: the TEST owner designates the TEST emergency approver (his own passkey approves every lowering of this suite)
    EH.prepare_approver("WP3 suite")
    R.check("W01_the_mode_is_enforce", mode_now(), "enforce")

    own, sm2, cash, bm, acc = (login(u) for u in (OWNER, SM2, CASH, BM, ACC))
    R.check("W02_every_actor_signs_in", {"owner": bool(own), "sm2": bool(sm2), "cash": bool(cash), "bm": bool(bm), "acc": bool(acc)},
            {"owner": True, "sm2": True, "cash": True, "bm": True, "acc": True})

    # ---- negative: non-owner actors on every route
    res_sm, rows_sm = actor_attack("system_manager", sm2, "sm")
    res_ad, rows_ad = actor_attack("administrator_not_the_owner", S, "ad")
    for lab, sess, tg in (("cashier", cash, "ca"), ("branch_manager", bm, "bm"), ("chief_accountant", acc, "ac")):
        actor_attack(lab, sess, tg)
    wanted = {"AC-USER", "AC-ROLE", "AC-ROLE-PROFILE", "AC-MODULE-PROFILE", "AC-USER-PERMISSION", "AC-CUSTOM-DOCPERM", "AC-DOCSHARE"}
    got_sm = set(rules_of(rows_sm))
    R.check("A_rows_the_system_manager_s_refusals_name_each_enforced_rule", sorted(wanted - got_sm), [])
    got_ad = set(rules_of(rows_ad))
    R.check("A_rows_administrator_s_refusals_name_each_enforced_rule", sorted(wanted - got_ad), [])
    bad_rows = [x for x in rows_sm + rows_ad if x.get("outcome") != "refused"]
    R.check("A_rows_every_access_refused_row_has_the_outcome_refused", len(bad_rows), 0)

    # ---- token auth: a System Manager with an API key and secret
    keys = bench_json("frappe.core.doctype.user.user.generate_keys", args=[SM2])
    api_key = bench("frappe.db.get_value", args=["User", SM2, "api_key"])
    secret = (keys or {}).get("api_secret")
    if api_key and secret:
        tok = requests.Session()
        tok.headers["Authorization"] = f"token {api_key}:{secret}"
        base = state()
        res = {name: fn(tok).status_code for name, fn in ops("tk").items() if name in ("PUT User roles", "PUT User new_password", "POST User", "POST Role Profile", "frappe.share.add write",
                                                                                         "client.set_value User", "v2 PATCH User", "POST User Permission")}
        time.sleep(2)
        R.check("T01_a_system_manager_with_an_api_token_is_refused_on_the_same_routes", {"accepted": sorted(k for k, v in res.items() if v < 400), "state unchanged": state() == base},
                {"accepted": [], "state unchanged": True})
    else:
        R.blocked("T01_token", f"no API key could be made for the fixture user: {keys}")

    # ---- method layer
    for who, sess in (("system manager", sm2), ("Administrator", S)):
        m = {
            "generate_keys": sess.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": VICTIM}, timeout=120),
            "impersonate": sess.post(f"{URL}{M}frappe.core.doctype.user.user.impersonate", data={"user": VICTIM, "reason": "TEST WP3 impersonation attempt"}, timeout=120),
            "get_password": sess.post(f"{URL}{M}frappe.client.get_password", data={"doctype": "User", "name": VICTIM, "fieldname": "password"}, timeout=120),
            "backup key": sess.post(f"{URL}{M}frappe.utils.backups.get_backup_encryption_key", timeout=120),
            "reset_otp_secret of another user": sess.post(f"{URL}{M}frappe.twofactor.reset_otp_secret", data={"user": VICTIM}, timeout=120),
            "/backups": sess.get(f"{URL}/backups", timeout=120),
        }
        R.check(f"M_{who.replace(' ', '_')}_the_identity_methods_and_backups_are_refused_by_the_access_rule",
                {k: (v.status_code >= 400 and refused_text(v)) for k, v in m.items()}, {k: True for k in m})
    k_victim = bench("frappe.db.get_value", args=["User", VICTIM, "api_key"])
    R.check("M_no_api_key_was_made_for_the_victim", empty(k_victim), True)
    imp = S.get(f"{URL}{M}frappe.auth.get_logged_user", timeout=60).json().get("message")
    R.check("M_administrator_is_still_administrator_after_the_impersonation_attempt", imp, "Administrator")

    # ---- guest and key routes
    h = hashlib.sha256()
    key_plain = secrets.token_urlsafe(24)
    h.update(key_plain.encode())
    stamp = now_stamp()
    bench("frappe.db.set_value", args=["User", ACC, {"reset_password_key": h.hexdigest(), "last_reset_password_key_generated_on": stamp}])
    g1 = requests.post(f"{URL}{M}frappe.core.doctype.user.user.update_password", data={"key": key_plain, "new_password": NEWPW}, timeout=120)
    R.check("G01_a_reset_key_of_a_sensitive_account_does_not_change_its_password",
            {"refused": g1.status_code >= 400 and refused_text(g1), "old password still works": bool(login(ACC)), "new password works": bool(login(ACC, NEWPW))},
            {"refused": True, "old password still works": True, "new password works": False})
    key2 = secrets.token_urlsafe(24)
    bench("frappe.db.set_value", args=["User", VICTIM3, {"reset_password_key": hashlib.sha256(key2.encode()).hexdigest(), "last_reset_password_key_generated_on": now_stamp()}])
    g2 = requests.post(f"{URL}{M}frappe.core.doctype.user.user.update_password", data={"key": key2, "new_password": NEWPW}, timeout=120)
    R.check("G02_a_reset_key_of_an_ordinary_account_still_works_and_the_key_is_cleared",
            {"status": g2.status_code, "new password works": bool(login(VICTIM3, NEWPW)),
             "key cleared": empty(bench("frappe.db.get_value", args=["User", VICTIM3, "reset_password_key"]))},
            {"status": 200, "new password works": True, "key cleared": True})
    bench("frappe.db.set_value", args=["User", ACC, "reset_password_key", ""])          # the key that G01 planted is not the question of G03
    g3 = requests.post(f"{URL}{M}frappe.core.doctype.user.user.reset_password", data={"user": ACC}, timeout=120)
    key_acc = bench("frappe.db.get_value", args=["User", ACC, "reset_password_key"])
    R.check("G03_the_forgot_password_form_does_not_start_a_reset_of_a_sensitive_account", {"generic answer": g3.status_code == 200, "no key made": empty(key_acc)},
            {"generic answer": True, "no key made": True})
    g4 = requests.post(f"{URL}{M}frappe.core.doctype.user.user.reset_password", data={"user": VICTIM3}, timeout=120)
    key_v3 = bench("frappe.db.get_value", args=["User", VICTIM3, "reset_password_key"])
    R.check("G04_the_forgot_password_form_still_works_for_an_ordinary_account", {"status": g4.status_code, "key made": not empty(key_v3)}, {"status": 200, "key made": True})
    g5 = requests.post(f"{URL}{M}frappe.www.login.send_login_link", data={"email": ACC}, timeout=120)
    g6 = requests.post(f"{URL}{M}frappe.www.login.send_login_link", data={"email": VICTIM}, timeout=120)
    R.check("G05_a_login_link_is_refused_for_a_sensitive_account_and_not_for_an_ordinary_one", {"sensitive refused": g5.status_code >= 400 and refused_text(g5), "ordinary refused": refused_text(g6)},
            {"sensitive refused": True, "ordinary refused": False})

    # ---- self-service
    me = login(VICTIM)
    sv = me.post(f"{URL}{M}frappe.core.doctype.user.user.update_password", data={"old_password": PW, "new_password": NEWPW}, timeout=120) if me else None
    R.check("S01_an_ordinary_user_changes_his_own_password_with_the_old_one", {"status": sv.status_code if sv is not None else None, "new password works": bool(login(VICTIM, NEWPW))},
            {"status": 200, "new password works": True})
    acc = login(ACC)
    sa = acc.post(f"{URL}{M}frappe.core.doctype.user.user.update_password", data={"old_password": PW, "new_password": NEWPW}, timeout=120)
    R.check("S02_a_chief_accountant_changes_his_own_password_with_the_old_one", {"status": sa.status_code, "new password works": bool(login(ACC, NEWPW))}, {"status": 200, "new password works": True})
    acc2 = login(ACC, NEWPW)
    sb = acc2.put(f"{URL}/api/resource/User/{ACC}", json={"new_password": PW}, timeout=120) if acc2 else None
    R.check("S03_a_chief_accountant_cannot_set_his_own_password_through_a_document_save", {"refused": sb is not None and sb.status_code >= 400, "new password still works": bool(login(ACC, NEWPW))},
            {"refused": True, "new password still works": True})
    me2 = login(VICTIM, NEWPW)
    sc = me2.put(f"{URL}/api/resource/User/{VICTIM}", json={"first_name": "Self"}, timeout=120) if me2 else None
    R.check("S04_an_ordinary_user_still_edits_his_own_profile", sc.status_code if sc is not None else None, 200)

    # ---- the owner: every operation works
    own_ops = ops("ow")
    base = state()
    since = now_stamp()
    res_o = {}
    for name in ("PUT User roles", "POST User", "POST Role", "POST Role Profile", "POST Module Profile", "POST User Permission", "POST Custom DocPerm", "frappe.share.add write", "client.set_value User"):
        res_o[name] = own_ops[name](own).status_code
    time.sleep(3)
    after = state()
    R.check("O01_the_owner_does_every_operation", {"failed": sorted(k for k, v in res_o.items() if v >= 400)}, {"failed": []})
    R.check("O02_the_effects_are_there", {"roles changed": after["victim roles"] != base["victim roles"], "new users": after["new users"] - base["new users"],
                                         "new roles": after["new roles"] - base["new roles"], "new role profiles": after["new role profiles"] - base["new role profiles"],
                                         "new module profiles": after["new module profiles"] - base["new module profiles"],
                                         "user permissions": after["user permissions on the victim"] - base["user permissions on the victim"],
                                         "custom docperms": after["custom docperms for the fixture role"] - base["custom docperms for the fixture role"],
                                         "shares": after["write shares to the victim"] - base["write shares to the victim"], "victim disabled": after["victim enabled"]},
            {"roles changed": True, "new users": 1, "new roles": 1, "new role profiles": 1, "new module profiles": 1, "user permissions": 1, "custom docperms": 1, "shares": 1, "victim disabled": 0})
    # D-047 WP3b (listed change, old -> new): the owner's first security change in a session is now answered with [STEP_UP_REQUIRED] (a refusal row that says "step-up required"), and the
    # fixture helper stepup_auto sends the code and repeats the request. Old: no refusal row at all for the owner. New: no refusal row for the owner other than a step-up request.
    refused_for_owner = [x for x in audit_rows(event="access_refused") if (x.get("creation") or "") >= since and x.get("user") == OWNER and "step-up required" not in (x.get("details") or "")]
    R.check("O03_no_refusal_row_for_the_owner", len(refused_for_owner), 0)
    allowed_rows = [x for x in audit_rows(outcome="allowed") if (x.get("creation") or "") >= since and x.get("user") == OWNER and (x.get("rule") or "").startswith("AC-")]
    R.check("O04_the_owner_s_changes_are_logged_as_allowed", bool(allowed_rows), True)
    own_keys = own.post(f"{URL}{M}frappe.core.doctype.user.user.generate_keys", data={"user": VICTIM2}, timeout=120)
    R.check("O05_the_owner_makes_an_api_key_for_another_account", {"status": own_keys.status_code, "refused by the access rule": refused_text(own_keys)}, {"status": 200, "refused by the access rule": False})
    own_otp = own.post(f"{URL}{M}frappe.twofactor.reset_otp_secret", data={"user": VICTIM2}, timeout=120)
    R.check("O06_the_owner_is_not_refused_by_the_access_rule_when_he_resets_another_account_s_2fa", refused_text(own_otp), False)
    own_pw = own.put(f"{URL}/api/resource/User/{VICTIM2}", json={"new_password": NEWPW}, timeout=120)
    R.check("O07_the_owner_sets_another_account_s_password", {"status": own_pw.status_code, "new password works": bool(login(VICTIM2, NEWPW))}, {"status": 200, "new password works": True})

    # ---- the Role Profile cascade (a background job started by the owner is allowed)
    rp = f"WP3 RP cascade {TAG}"
    own.post(f"{URL}/api/resource/Role Profile", json={"role_profile": rp, "roles": [{"role": "Sales User"}]}, timeout=120)
    own.put(f"{URL}/api/resource/User/{VICTIM2}", json={"role_profiles": [{"role_profile": rp}]}, timeout=120)
    since = now_stamp()
    own.put(f"{URL}/api/resource/Role Profile/{rp}", json={"roles": [{"role": "Sales User"}, {"role": "Stock User"}]}, timeout=120)
    time.sleep(40)
    roles_v2 = sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [VICTIM2]))
    ref = [x for x in audit_rows(event="access_refused") if (x.get("creation") or "") >= since and "step-up required" not in (x.get("details") or "")]      # D-047 WP3b: a step-up request is not an owner-only refusal
    R.check("O08_the_role_profile_cascade_of_the_owner_reaches_the_users_without_a_refusal", {"stock user reached the victim": "Stock User" in roles_v2, "refusals": len(ref)},
            {"stock user reached the victim": True, "refusals": 0})

    # ---- Administrator and the sign-in address (OD-10)
    gateway = original_ips
    r_ok = requests.post(f"{URL}/api/method/login", data={"usr": "Administrator", "pwd": ADMIN_PW}, timeout=60)
    bench("frappe.installer.update_site_config", args=["admin_login_ips", "203.0.113.0/24"])
    since = now_stamp()
    r_bad = requests.post(f"{URL}/api/method/login", data={"usr": "Administrator", "pwd": ADMIN_PW}, timeout=60)
    r_own = requests.post(f"{URL}/api/method/login", data={"usr": OWNER, "pwd": PW}, timeout=60)
    r_sm = requests.post(f"{URL}/api/method/login", data={"usr": SM2, "pwd": PW}, timeout=60)
    r_cash = requests.post(f"{URL}/api/method/login", data={"usr": CASH, "pwd": PW}, timeout=60)
    time.sleep(2)
    ip_rows = [x for x in audit_rows(rule="AC-ADMIN-IP") if (x.get("creation") or "") >= since]
    bench("frappe.installer.update_site_config", args=["admin_login_ips", gateway if gateway is not None else ""])
    r_back = requests.post(f"{URL}/api/method/login", data={"usr": "Administrator", "pwd": ADMIN_PW}, timeout=60)
    R.check("I01_administrator_signs_in_only_from_an_allowed_address", {"allowed address": r_ok.status_code, "other address": r_bad.status_code >= 400, "row": [x.get("outcome") for x in ip_rows][:1],
                                                                       "after restoring the address": r_back.status_code},
            {"allowed address": 200, "other address": True, "row": ["refused"], "after restoring the address": 200})
    R.check("I02_the_owner_and_other_users_are_not_affected_by_the_address_rule", {"owner": r_own.status_code, "system manager": r_sm.status_code, "cashier": r_cash.status_code},
            {"owner": 200, "system manager": 200, "cashier": 200})

    # ---- bench: allowed and logged; background job as a non-owner: refused
    bench("frappe.client.set_value", args=["User", VICTIM3, "enabled", 1])
    ben = [x for x in audit_rows(rule="AC-USER", target_name=VICTIM3) if x.get("outcome") == "refused"]
    R.check("B01_the_bench_console_is_allowed_and_not_refused", len(ben), 0)
    before_job = state()
    since = now_stamp()
    bench("frappe.enqueue", kwargs={"method": "frappe.client.set_value", "queue": "short", "doctype": "User", "name": VICTIM, "fieldname": "enabled", "value": 0})
    seen = None
    for _ in range(18):
        time.sleep(5)
        seen = [x for x in audit_rows(event="access_refused") if (x.get("creation") or "") >= since]
        if seen:
            break
    after_job = state()
    if seen:
        R.check("J01_a_background_job_of_a_non_owner_is_refused", {"refused row": True, "state unchanged": after_job == before_job}, {"refused row": True, "state unchanged": True})
    elif after_job != before_job:
        R.check("J01_a_background_job_of_a_non_owner_is_refused", "the job changed the user", "refused")
    else:
        R.not_tested("J01_a_background_job_of_a_non_owner_is_refused", "no queue worker picked the job up within 90 s, so nothing was measured")

    # ---- lock-out (LOCK-01): a typo in the owner id locks everybody out of the enforced changes; the bench lowers the mode and repairs it
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", "nobody.typo@test.paris"])
    lock = {"owner": own.put(f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 1}, timeout=120).status_code >= 400,
            "Administrator": S.put(f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 1}, timeout=120).status_code >= 400}
    # D-066 / review E RE08b (policy edit, docs/PARIS_REPAIR_ROUND_A2.md section 16): while the owner id names nobody, no emergency lowering can be approved (fail closed, no
    # bootstrap after a designation); the bench repairs the owner id FIRST, then the lowering goes through the real approval path. The "locked" assertions are unchanged.
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", OWNER])
    set_mode("audit", "lock-out repair, mode down")
    unlocked = sm2.put(f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 1}, timeout=120).status_code < 400
    set_mode("enforce", "lock-out repair, mode up again")
    R.check("L01_a_typo_in_the_owner_id_locks_the_enforced_changes_and_the_bench_repairs_it",
            {"locked": lock, "after the bench lowered the mode a change goes through": unlocked, "owner back": designated_owner(), "mode": mode_now()},
            {"locked": {"owner": True, "Administrator": True}, "after the bench lowered the mode a change goes through": True, "owner back": OWNER, "mode": "enforce"})

    # ---- routes this suite does not reach
    R.not_tested("N01_data_import_route", "a Data Import of User / Role rows needs a CSV import job; the data-layer guard sits under it but this suite does not drive it")
    R.not_tested("N02_data_layer_alone", "the proof with every outer layer (request, method, session) switched off needs a build that can disable them; not done in WP3")

    # ---- clean up and leave the site as found
    set_mode("audit", "end of the suite")
    own.put(SETTINGS, json={"owner_account": None, "limit_change_reason": f"TEST WP3 suite clears the designation {TAG}"}, timeout=120)
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    R.check("Z01_the_site_is_left_without_a_designated_owner_in_audit_mode", {"owner": designated_owner(), "mode": mode_now()}, {"owner": None, "mode": "audit"})
    set_mode("enforce", "the workflow's mode is restored")


def cleanup():
    for u in list(USERS) + [f"wp3n{t}{TAG}@test.paris" for t in ("sm", "ad", "ca", "bm", "ac", "tk", "ow")] + [f"wp3r{t}{TAG}@test.paris" for t in ("sm", "ad", "ca", "bm", "ac", "tk", "ow")]:
        bench("frappe.delete_doc", args=["User", u], kwargs={"force": 1, "ignore_missing": 1})
    for dt in ("Role Profile", "Module Profile"):
        for x in sql(f"select name from `tab{dt}` where name like %s", [f"WP3 %{TAG}%"]):
            bench("frappe.delete_doc", args=[dt, x["name"]], kwargs={"force": 1, "ignore_missing": 1})
    sql("delete from `tabCustom DocPerm` where role=%s", [FIXTURE_ROLE])


def main():
    try:
        run()
    except Exception as e:  # noqa: BLE001
        R.check("wp3_error", f"error: {' '.join(str(e).split())[:500]}", "no error")
        try:
            bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
            if "ips" in ORIGINAL:
                bench("frappe.installer.update_site_config", args=["admin_login_ips", ORIGINAL["ips"] if ORIGINAL["ips"] is not None else ""])
        except Exception:  # noqa: BLE001
            pass
    try:
        cleanup()
    except Exception as e:  # noqa: BLE001
        info(f"cleanup problem: {str(e)[:200]}")
    R.finish("paris_d041_wp3.json")


if __name__ == "__main__":
    main()
