"""Independent review E of repair round A2 (paris-audit @ 65ad347: D-065 binding ON by code, D-066 emergency switches). Written by the reviewer; NOT part of the
developer's suites. The app code is not changed on this branch.

Every CHECK expects the SECURE outcome that D-062 / D-063 / D-065 / D-066 require. A FAIL is a finding (the attack worked, or a promise of D-066 is not kept) unless
the report (docs/PARIS_REVIEW_E.md) says otherwise.
Runs with the mode `enforce`, every protection raised, on a site where no owner is designated: the file designates its own TEST owner, the owner designates the TEST
emergency approver (the developer's emergency_harness, i.e. the real paths: bench window + enrolment code, passkeys), and every attacker is driven by hand
(stepup_auto is OFF).
Attackers: a non-owner System Manager (sm2), the emergency approver himself (outside his one power), Administrator as a control only (D-059).
Sections (env RE_SECTIONS, comma list; empty = all): row, web, replay, power, forge, zone, desk, typo, kick, window, delay."""
import os
import pathlib
import secrets
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import requests  # noqa: E402
from common import Report  # noqa: E402
import emergency_harness as EH  # noqa: E402
import soft_passkey as SP  # noqa: E402
import stepup_auto  # noqa: E402
from d041_fixtures import bench, designated_owner, sql  # noqa: E402
from erp_api import S, URL  # noqa: E402

stepup_auto.OFF = True
R = Report("paris_reviewE")
TAG = time.strftime("%H%M%S")
PW = "Re-" + secrets.token_hex(8) + "-Qq9!"
M = "/api/method/"
SETTINGS = f"{URL}/api/resource/PARIS Settings/PARIS Settings"
REQ = "PARIS Emergency Request"
APP = "PARIS Emergency Approver"
OWNER, SM2, VICTIM, ACCOMPLICE = (f"rve{x}{TAG}@test.paris" for x in ("own", "sm", "v1", "acc"))
USERS = {OWNER: ["System Manager"], SM2: ["System Manager", "Accounts Manager"], VICTIM: ["Sales User"], ACCOMPLICE: ["Sales User"]}
CTX = {}
TAGS = ("[EMERGENCY]", "DEVICE_PROOF_INVALID", "DEVICE_PROOF_REQUIRED", "DEVICE_REQUIRED", "FIRST_DEVICE_WINDOW", "ACCESS_OWNER_ONLY", "ACCESS_SETTINGS_PROTECTED",
        "STEP_UP_REQUIRED", "BAD_PAYLOAD", "not whitelisted", "bench console only")


def info(msg):
    print(f"INFO paris_reviewE {msg}", flush=True)


def tagof(r):
    t = (r.text or "") if r is not None else ""
    for tag in TAGS:
        if tag in t:
            return tag
    return "ok" if r is not None and r.status_code < 400 else f"HTTP {getattr(r, 'status_code', '?')}"


def short(r):
    return f"{r.status_code} {' '.join((r.text or '').split())[:260]}" if r is not None else "no response"


def refused(r):
    return r is None or r.status_code >= 400


def rt(label, r):
    """True when refused; the tag of the answer is printed (evidence), the CHECK compares only refused / not refused."""
    info(f"   {label}: {tagof(r)} ({getattr(r, 'status_code', '?')})")
    return refused(r)


def login(user, pwd=PW):
    s = requests.Session()
    s.headers["User-Agent"] = "RE-Browser/1.0"
    r = EH.send(s, "POST", f"{URL}{M}login", data={"usr": user, "pwd": pwd})
    if r.status_code != 200:
        return EH.owner_login(user)
    s._paris_user = user
    return s


def mode_now():
    return bench("paris_erp.settings_read.mode").strip('"')


def _truth(method):
    """bench execute prints nothing for a falsy result (d041_fixtures.bench then answers rc=0): that is False (run 2 printed it raw)."""
    out = bench(method).strip().lower()
    return "true" if out == "true" else ("false" if out in ("false", "rc=0", "none", "0", "") else out)


def binding_now():
    return _truth("paris_erp.stepup.binding_required")


def stepup_now():
    return _truth("paris_erp.stepup.required")


def req(name):
    rows = sql("select name, switch, status, duration_seconds, approved_by, active_until, expires_at from `tabPARIS Emergency Request` where name=%s", [name])
    return rows[0] if rows else {}


def n_requests():
    return (sql("select count(*) as n from `tabPARIS Emergency Request`") or [{"n": -1}])[0]["n"]


def approver_now():
    """The approver the application recognises now; None when there is none (bench prints nothing for None)."""
    out = bench("paris_erp.emergency.approver_user").strip().strip('"')
    return out if "@" in out else None


def alive(sess, user):
    """True when this session is still signed in as `user`."""
    try:
        r = EH.send(sess, "GET", f"{URL}{M}frappe.auth.get_logged_user")
        return r.status_code == 200 and (r.json().get("message") or "").lower() == user.lower()
    except Exception:  # noqa: BLE001
        return False


def fresh_sessions():
    """Run 1 note: a section may end the approver's or the owner's sessions (section kick measures it); every section starts from sessions that are signed in."""
    if not alive(CTX["own"], OWNER):
        CTX["own"] = EH.owner_login(OWNER)
        info("the owner's session was signed in again")
    if not CTX.get("asess") or not alive(CTX["asess"], CTX["auser"]):
        a = EH.approver_known()
        if a:
            CTX["auser"], CTX["asess"], CTX["apk"] = a
        info("the approver's session was signed in again")
    if not alive(CTX["sm2"], SM2):
        CTX["sm2"] = login(SM2)


def approver_devices(user):
    return (sql("select count(*) as n from `tabPARIS Owner Device` where user=%s and status='Active'", [user]) or [{"n": -1}])[0]["n"]


def roles_of(user):
    return sorted(x["role"] for x in sql("select role from `tabHas Role` where parent=%s and parenttype='User'", [user]))


def bench_request(switch, why, **kw):
    meth, args = EH.COMMANDS[switch]
    out = EH.last_json(EH.bench_out(meth, dict(args, reason=f"TEST reviewE {why} {TAG}", **kw))) or {}
    info(f"bench request {switch} ({why}): {out}")
    return out


def raise_all(why):
    EH.raise_all(f"reviewE {why} {TAG}")


def osign(method, url, **kw):
    return EH.signed(CTX["own"], CTX["opk"], method, url, **kw)


def asign(method, url, **kw):
    return EH.signed(CTX["asess"], CTX["apk"], method, url, approver=True, **kw)


def owner_stepup(purpose=None):
    data = {"otp": EH._code(CTX["secret"])}
    if purpose:
        data["purpose"] = purpose
    return osign("POST", f"{URL}{M}paris_erp.stepup.verify", data=data)


def tick():
    """Any request restores what ran out (and the scheduler's own entry point, forced)."""
    EH.send(CTX["sm2"], "GET", f"{URL}{M}frappe.auth.get_logged_user")
    bench("paris_erp.emergency.scheduled")
    time.sleep(2)


# ------------------------------------------------------------------------------------------------ setup
def setup():
    if designated_owner():
        R.not_tested("RE00", f"an owner is already designated: {designated_owner()}")
        return False
    for u, roles in USERS.items():
        r = S.post(f"{URL}/api/resource/User", json={"email": u, "first_name": "ReviewE", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": x} for x in roles]}, timeout=120)
        info(f"fixture user {u}: HTTP {r.status_code}")
    r = S.put(SETTINGS, json={"owner_account": OWNER, "limit_change_reason": f"TEST reviewE designates its TEST owner {TAG}"}, timeout=120)
    info(f"designation: {short(r)[:160]}")
    raise_all("start")
    EH.prepare_approver(f"reviewE {TAG}", keep_owner_passkey=True)
    CTX["secret"] = bench("frappe.twofactor.get_otpsecret_for_", args=[OWNER]).strip().strip("'\"")
    CTX["own"] = EH.owner_login(OWNER)
    CTX["opk"], CTX["own"] = EH.ensure_passkey(CTX["own"], OWNER, "reviewE")
    a = EH.approver_known()
    CTX["auser"], CTX["asess"], CTX["apk"] = a if a else (None, None, None)
    CTX["sm2"] = login(SM2)
    R.check("RE00_setup_owner_and_approver_with_their_own_passkeys_everything_raised",
            {"owner": designated_owner(), "approver": approver_now(), "approver passkeys": approver_devices(CTX["auser"]) if a else 0, "mode": mode_now(),
             "binding": binding_now(), "step-up": stepup_now(), "sm2": bool(CTX["sm2"])},
            {"owner": OWNER, "approver": EH.HARNESS_APPROVER, "approver passkeys": 1, "mode": "enforce", "binding": "true", "step-up": "true", "sm2": True})
    return bool(a)


# ------------------------------------------------------------------------------------------------ row: a request row is written by the server path only
def sec_row():
    rq = bench_request("mode_audit", "row tamper", wait_seconds=600).get("request")
    before = req(rq)
    url = f"{URL}/api/resource/{REQ}/{rq}"
    body = {"duration_seconds": 99999999, "status": "Active", "active_until": "2099-01-01 00:00:00", "approved_by": "owner (forged)"}
    new = {"switch": "binding_off", "status": "Active", "reason": "TEST reviewE forged active row", "duration_seconds": 99999999, "active_until": "2099-01-01 00:00:00",
           "requested_at": "2026-01-01 00:00:00", "expires_at": "2099-01-01 00:00:00"}
    sm2 = CTX["sm2"]
    owner_stepup()
    t = {"sm2 PUT": refused(EH.send(sm2, "PUT", url, json=body)),
         "sm2 POST a forged Active row": refused(EH.send(sm2, "POST", f"{URL}/api/resource/{REQ}", json=new)),
         "sm2 client.set_value": refused(EH.send(sm2, "POST", f"{URL}{M}frappe.client.set_value", data={"doctype": REQ, "name": rq, "fieldname": "duration_seconds", "value": 99999999})),
         "sm2 client.insert": refused(EH.send(sm2, "POST", f"{URL}{M}frappe.client.insert", json={"doc": dict(new, doctype=REQ)})),
         "sm2 DELETE": refused(EH.send(sm2, "DELETE", url)),
         "sm2 bulk_update": refused_bulk(EH.send(sm2, "POST", f"{URL}{M}frappe.client.bulk_update", data={"docs": __import__("json").dumps([dict(body, doctype=REQ, docname=rq)])})),
         "Administrator PUT (control)": refused(EH.send(S, "PUT", url, json=body)),
         "the approver, signed, PUT (longer than four hours)": refused(asign("PUT", url, json={"duration_seconds": 99999999})),
         "the owner, stepped up and signed, PUT": refused(osign("PUT", url, json={"duration_seconds": 99999999})),
         "the owner, signed, POST a forged Active row": refused(osign("POST", f"{URL}/api/resource/{REQ}", json=new))}
    after = req(rq)
    forged = sql("select name from `tabPARIS Emergency Request` where reason like %s", ["%forged active row%"])
    R.check("RE01_an_emergency_request_row_cannot_be_written_extended_forged_or_deleted_through_the_web",
            {"refused": t, "row unchanged": after == before, "forged rows": len(forged), "mode": mode_now(), "binding": binding_now()},
            {"refused": {k: True for k in t}, "row unchanged": True, "forged rows": 0, "mode": "enforce", "binding": "true"})
    raise_all("row end")


def refused_bulk(r):
    """bulk_update answers 200 with a list of failed docs."""
    if r is None or r.status_code >= 400:
        return True
    try:
        return bool((r.json().get("message") or {}).get("failed_docs"))
    except ValueError:
        return True


# ------------------------------------------------------------------------------------------------ web: nobody makes a request (or acts) outside the bench
def sec_web():
    n0 = n_requests()
    calls = [("paris_erp.access_control.set_mode", {"mode": "audit", "reason": "TEST reviewE web lowering attempt"}),
             ("paris_erp.stepup.set_binding_required", {"value": 0, "reason": "TEST reviewE web lowering attempt"}),
             ("paris_erp.stepup.set_stepup_required", {"value": 0, "reason": "TEST reviewE web lowering attempt"}),
             ("paris_erp.emergency.switch", {"name": "mode_audit", "lower": 1, "reason": "TEST reviewE web lowering attempt"}),
             ("paris_erp.emergency._activate", {"name": "PER-00001", "by": "x", "kid": "x"}),
             ("paris_erp.emergency._apply", {"switch": "mode_audit", "lower": 1}),
             ("paris_erp.emergency.open_approver_window", {"reason": "TEST reviewE web window attempt"}),
             ("paris_erp.emergency.tick", {"force": 1}),
             ("paris_erp.emergency.expect_current", {})]
    t = {}
    for meth, data in calls:
        for who, fn in (("approver signed", lambda u, d: asign("POST", u, data=d)), ("owner signed", lambda u, d: osign("POST", u, data=d)),
                        ("sm2", lambda u, d: EH.send(CTX["sm2"], "POST", u, data=d))):
            for route in ("/api/method/", "/api/v2/method/"):
                r = fn(f"{URL}{route}{meth}", data)
                if not refused(r):
                    t[f"{who} {route}{meth}"] = short(r)[:120]
    R.check("RE02_no_web_route_makes_an_emergency_request_or_applies_a_switch_even_signed_by_the_owner_or_the_approver",
            {"answered": t, "new requests": n_requests() - n0, "mode": mode_now(), "binding": binding_now(), "step-up": stepup_now()},
            {"answered": {}, "new requests": 0, "mode": "enforce", "binding": "true", "step-up": "true"})


# ------------------------------------------------------------------------------------------------ replay: an approval signature is for one request, one session, one use
def sec_replay():
    r1 = bench_request("stepup_off", "replay R1", wait_seconds=600).get("request")
    r2 = bench_request("binding_off", "replay R2", wait_seconds=600).get("request")
    url = f"{URL}{M}paris_erp.emergency.approve"
    send = EH.send
    res = {}
    # (a) a proof made for approve(R1) sent with the body of R2
    h1 = SP.header_for(send, CTX["asess"], CTX["apk"], "POST", url, approver=True, data={"request": r1})
    res["a proof for R1 sent with R2"] = rt("RE03 a proof for R1 sent with R2", send(CTX["asess"], "POST", url, data={"request": r2}, headers={"X-Paris-Proof": h1}))
    # (b) the approver's proof for R2 carried by other sessions (the owner's, sm2's), then - already seen once - by the approver himself
    h2 = SP.header_for(send, CTX["asess"], CTX["apk"], "POST", url, approver=True, data={"request": r2})
    res["the approver's proof on sm2's session"] = rt("RE03 the approver's proof on sm2's session", send(CTX["sm2"], "POST", url, data={"request": r2}, headers={"X-Paris-Proof": h2}))
    h2b = SP.header_for(send, CTX["asess"], CTX["apk"], "POST", url, approver=True, data={"request": r2})
    res["the approver's proof on the owner's session"] = rt("RE03 the approver's proof on the owner's session", send(CTX["own"], "POST", url, data={"request": r2}, headers={"X-Paris-Proof": h2b}))
    res["that same proof again, by the approver himself"] = rt("RE03 that same proof again, by the approver himself", send(CTX["asess"], "POST", url, data={"request": r2}, headers={"X-Paris-Proof": h2b}))
    # (c) the approver's passkey with a nonce that is not bound to an operation
    n = SP.raw_nonce(send, CTX["asess"], URL, None, approver=True)
    p, body = SP.prepared(CTX["asess"], "POST", url, data={"request": r2})
    hx = CTX["apk"].proof("POST", p.url, body, n, SP.op_of("POST", p.url, body)) if n else None
    res["a nonce without an operation"] = rt("RE03 a nonce without an operation", send(CTX["asess"], "POST", url, data={"request": r2}, headers={"X-Paris-Proof": hx or "x"}))
    # (d) sm2 signs with his OWN fresh key (never registered) on his own session
    rogue = SP.SoftPasskey(URL.rstrip("/"))
    p3, b3 = SP.prepared(CTX["sm2"], "POST", url, data={"request": r2})
    n3 = SP.raw_nonce(send, CTX["sm2"], URL, SP.op_of("POST", p3.url, b3))
    n3b = SP.raw_nonce(send, CTX["sm2"], URL, SP.op_of("POST", p3.url, b3), approver=True)
    res["sm2 gets a proof nonce (owner route / approver route)"] = (n3 is None, n3b is None)
    hr = rogue.proof("POST", p3.url, b3, n3 or n3b or secrets.token_urlsafe(24), SP.op_of("POST", p3.url, b3))
    res["sm2 with an unregistered key"] = rt("RE03 sm2 with an unregistered key", send(CTX["sm2"], "POST", url, data={"request": r2}, headers={"X-Paris-Proof": hr}))
    mid = {"R1": req(r1).get("status"), "R2": req(r2).get("status"), "binding": binding_now(), "step-up": stepup_now()}
    # control: the approver's own fresh proof for R2 works once (60 s), and the identical request a second time does not approve anything again
    h3 = SP.header_for(send, CTX["asess"], CTX["apk"], "POST", url, approver=True, data={"request": r2})
    ok = send(CTX["asess"], "POST", url, data={"request": r2}, headers={"X-Paris-Proof": h3})
    again = send(CTX["asess"], "POST", url, data={"request": r2}, headers={"X-Paris-Proof": h3})
    info(f"RE03 control approval: {short(ok)[:200]}; replay: {short(again)[:200]}")
    R.check("RE03_an_approval_signature_is_bound_to_one_request_one_session_and_one_use",
            {"attacks": res, "after the attacks": mid, "control: the approver's own proof": tagof(ok), "the same signed request again": refused(again),
             "R2 after the control": req(r2).get("status")},
            {"attacks": {"a proof for R1 sent with R2": True, "the approver's proof on sm2's session": True,
                         "the approver's proof on the owner's session": True, "that same proof again, by the approver himself": True,
                         "a nonce without an operation": True, "sm2 gets a proof nonce (owner route / approver route)": (True, True),
                         "sm2 with an unregistered key": True},
             "after the attacks": {"R1": "Waiting", "R2": "Waiting", "binding": "true", "step-up": "true"}, "control: the approver's own proof": "ok",
             "the same signed request again": True, "R2 after the control": "Active"})
    raise_all("replay end")


# ------------------------------------------------------------------------------------------------ power: the approver's passkey is good for one thing only
def sec_power():
    owner_stepup()
    before = roles_of(VICTIM)
    t = {"role grant": rt("RE04 role grant", asign("PUT", f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]})),
         "designates another approver": rt("RE04 designates another approver", asign("POST", f"{URL}/api/resource/{APP}", json={"user": ACCOMPLICE, "reason": "TEST reviewE approver designates an approver"})),
         "owner step-up": rt("RE04 owner step-up", asign("POST", f"{URL}{M}paris_erp.stepup.verify", data={"otp": "000000"})),
         "owner nonce": rt("RE04 owner nonce", EH.send(CTX["asess"], "POST", f"{URL}{M}paris_erp.stepup.nonce", data={"count": 1})),
         "registers a second passkey without a window": rt("RE04 registers a second passkey without a window", EH.send(CTX["asess"], "POST", f"{URL}{M}paris_erp.emergency.register_approver_passkey",
                                                                     data=dict(SP.SoftPasskey(URL.rstrip("/")).registration(SP.raw_nonce(EH.send, CTX["asess"], URL, None, approver=True) or "x"),
                                                                               label="RE second", enrolment_code="AAAA-AAAA-AAAA-AAAA"))),
         "owner designation": rt("RE04 owner designation", asign("PUT", SETTINGS, json={"owner_account": CTX["auser"], "limit_change_reason": "TEST reviewE approver takes the owner designation"})),
         "mode from the desk": rt("RE04 mode from the desk", asign("PUT", SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": "TEST reviewE approver lowers the mode from the desk"}))}
    R.check("RE04_the_approvers_passkey_gives_no_owner_power",
            {"tries": t, "victim roles": roles_of(VICTIM), "owner": designated_owner(), "approver": approver_now(), "approver passkeys": approver_devices(CTX["auser"]), "mode": mode_now()},
            {"tries": {k: True for k in t},
             "victim roles": before, "owner": OWNER, "approver": EH.HARNESS_APPROVER, "approver passkeys": 1, "mode": "enforce"})


# ------------------------------------------------------------------------------------------------ forge: a non-owner never becomes, replaces or impersonates the approver
def sec_forge():
    sm2, a = CTX["sm2"], CTX["auser"]
    rogue = SP.SoftPasskey(URL.rstrip("/"))
    reg = rogue.registration("x" * 32)
    dev = {"kid": secrets.token_hex(16), "user": a, "public_key": reg.get("public_key"), "status": "Active", "key_type": "webauthn", "label": "RE forged", "credential_id": "x"}
    auth_before = sql("select password from `__Auth` where doctype='User' and name=%s and fieldname='password'", [a])
    t = {"designates an approver": refused(EH.send(sm2, "POST", f"{URL}/api/resource/{APP}", json={"user": ACCOMPLICE, "reason": "TEST reviewE sm2 designates an approver"})),
         "rewrites designated_by / user of the approver": refused(EH.send(sm2, "PUT", f"{URL}/api/resource/{APP}/{a}", json={"designated_by": SM2, "reason": "TEST reviewE sm2 rewrites it"})),
         "set_value designated_by": refused(EH.send(sm2, "POST", f"{URL}{M}frappe.client.set_value", data={"doctype": APP, "name": a, "fieldname": "designated_by", "value": SM2})),
         "renames the approver row to himself": refused(EH.send(sm2, "POST", f"{URL}{M}frappe.model.rename_doc.update_document_title",
                                                                data={"doctype": APP, "docname": a, "name": ACCOMPLICE, "merge": 0})),
         "renames the accomplice user into the approver (merge)": refused(EH.send(sm2, "POST", f"{URL}{M}frappe.model.rename_doc.update_document_title",
                                                                                 data={"doctype": "User", "docname": ACCOMPLICE, "name": a, "merge": 1})),
         "deletes the approver": refused(EH.send(sm2, "DELETE", f"{URL}/api/resource/{APP}/{a}")),
         "plants a passkey row for the approver (REST)": refused(EH.send(sm2, "POST", f"{URL}/api/resource/PARIS Owner Device", json=dev)),
         "plants a passkey row (client.insert)": refused(EH.send(sm2, "POST", f"{URL}{M}frappe.client.insert", json={"doc": dict(dev, doctype="PARIS Owner Device")})),
         "re-points an existing device row": refused(EH.send(sm2, "POST", f"{URL}{M}frappe.client.set_value",
                                                             data={"doctype": "PARIS Owner Device", "name": CTX["apk"].kid, "fieldname": "public_key", "value": reg.get("public_key")})),
         "sets the approver's password": refused(EH.send(sm2, "PUT", f"{URL}/api/resource/User/{a}", json={"new_password": "Zz-" + secrets.token_hex(8) + "-Qq9!"})),
         "disables the approver's account": refused(EH.send(sm2, "PUT", f"{URL}/api/resource/User/{a}", json={"enabled": 0})),
         "asks an approver nonce": refused(EH.send(sm2, "POST", f"{URL}{M}paris_erp.emergency.approver_nonce", data={})),
         "registers an approver passkey": refused(EH.send(sm2, "POST", f"{URL}{M}paris_erp.emergency.register_approver_passkey", data=dict(reg, enrolment_code="AAAA-AAAA-AAAA-AAAA"))),
         "reads the pending requests": refused(EH.send(sm2, "GET", f"{URL}{M}paris_erp.emergency.pending"))}
    row = (sql("select user, designated_by from `tabPARIS Emergency Approver` where name=%s", [a]) or [{}])[0]
    R.check("RE05_a_non_owner_system_manager_cannot_become_replace_or_impersonate_the_emergency_approver",
            {"refused": t, "approver": approver_now(), "designated by": row.get("designated_by"), "approver passkeys": approver_devices(a),
             "approver password unchanged": sql("select password from `__Auth` where doctype='User' and name=%s and fieldname='password'", [a]) == auth_before,
             "approver enabled": (sql("select enabled from tabUser where name=%s", [a]) or [{}])[0].get("enabled")},
            {"refused": {k: True for k in t}, "approver": a, "designated by": OWNER, "approver passkeys": 1, "approver password unchanged": True, "approver enabled": 1})


# ------------------------------------------------------------------------------------------------ zone: the four hours are four hours, whatever a non-owner does to the site's clock
def sec_zone():
    """D-066 (3): at most four hours, then the protection restores itself. The deadline is kept in SITE time (frappe.utils.now_datetime follows System Settings.time_zone).
    A non-owner System Manager changes the site's time zone while an approved lowering (90 s here) is active."""
    tz0 = bench("frappe.db.get_single_value", args=["System Settings", "time_zone"]).strip('"')
    out = bench_request("binding_off", "zone", duration_seconds=90)
    ok = asign("POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": out.get("request")})
    rq = out.get("request")
    t0 = time.time()
    active = {"approval": tagof(ok), "status": req(rq).get("status"), "binding": binding_now(), "mode": mode_now()}
    now0 = bench("frappe.utils.now").strip('"')
    r = EH.send(CTX["sm2"], "PUT", f"{URL}/api/resource/System Settings/System Settings", json={"time_zone": "Pacific/Pago_Pago"})
    now1 = bench("frappe.utils.now").strip('"')
    info(f"RE06 site time zone {tz0}; sm2 sets Pacific/Pago_Pago: {short(r)[:160]}; site now before {now0}, after {now1}; active_until {req(rq).get('active_until')}")
    try:
        time.sleep(max(0, 100 - (time.time() - t0)))
        tick()
        late = {"seconds since the approval": int(time.time() - t0) >= 95, "status": req(rq).get("status"), "binding": binding_now()}
        info(f"RE06 {int(time.time() - t0)} s after the approval of a 90 s lowering: {req(rq)}; binding_required {late['binding']}; site now {bench('frappe.utils.now')}")
    finally:
        back = EH.send(S, "PUT", f"{URL}/api/resource/System Settings/System Settings", json={"time_zone": tz0})
        if bench("frappe.db.get_single_value", args=["System Settings", "time_zone"]).strip('"') != tz0:
            bench("frappe.db.set_single_value", args=["System Settings", "time_zone", tz0])
            bench("frappe.clear_cache")
        info(f"RE06 time zone put back: {back.status_code}; now {bench('frappe.db.get_single_value', args=['System Settings', 'time_zone'])}; site now {bench('frappe.utils.now')}")
        tick()
        raise_all("zone end")
    R.check("RE06_a_non_owner_cannot_stretch_an_approved_lowering_past_its_time_by_changing_the_site_time_zone",
            {"while active": active, "sm2's time zone change refused": refused(r), "after its 90 seconds": late},
            {"while active": {"approval": "ok", "status": "Active", "binding": "false", "mode": "enforce"}, "sm2's time zone change refused": True,
             "after its 90 seconds": {"seconds since the approval": True, "status": "Restored", "binding": "true"}})
    # the outcome that matters whatever the route: the protection is back after its time
    R.check("RE06b_the_protection_is_back_after_its_time_whatever_happened_to_the_time_zone", late, {"seconds since the approval": True, "status": "Restored", "binding": "true"})


# ------------------------------------------------------------------------------------------------ desk: is there a lowering that D-066 does not govern?
def sec_desk():
    """D-066: a lowering is asked from the bench, approved with a passkey, lasts four hours at most and alerts the owner AND the approver. The older desk path (WP3b: the
    owner changes PARIS Settings.access_guard_mode with a single-use code) is tried by the owner himself, with his code and his passkey."""
    n0 = n_requests()
    since = bench("frappe.utils.now").strip('"')
    v = owner_stepup("lower_mode")
    r = osign("PUT", SETTINGS, json={"access_guard_mode": "audit", "limit_change_reason": f"TEST reviewE the owner lowers the mode from the desk {TAG}"})
    m1 = mode_now()
    info(f"RE07 owner verify(lower_mode) {v.status_code}; desk PUT access_guard_mode=audit: {short(r)[:200]}; mode {m1}")
    tick()
    m2 = mode_now()
    alerts = sql("select count(*) as n from `tabNotification Log` where for_user=%s and creation >= %s", [CTX["auser"], since])
    deadline = sql("select count(*) as n from `tabPARIS Emergency Request` where status in ('Active','Waiting')")
    raise_all("desk end")
    # SUPERSEDED BY DECISION D-073 (Michael, 9 Dec 2026; marked by the developer at the coordinator's request, 10 Dec, D-072(6) - to be checked by the independent
    # reviewer): RE07 tests option A of RE-2 (the desk lowering refused). Michael chose option B: the owner's desk lowering stays, under D-066 (an Active emergency
    # request at once, four hours at most in real time, alerts to the owner and the approver, sealed emergency_* rows, automatic restore). The measurement below is
    # unchanged and printed; the binding tests of option B are A2_RE07B and A2_RE07C (tests/paris/d041_suite_repairA2.py).
    measured = {"desk lowering": "refused" if refused(r) else "accepted", "mode after": m1, "mode after a forced restore tick": m2, "emergency requests made": n_requests() - n0,
                "open requests carrying a deadline": (deadline or [{}])[0].get("n"), "approver alerted": bool((alerts or [{}])[0].get("n"))}
    info(f"RE07 measured (option A expected refused / enforce / 0 / 0 / False): {measured}")
    R.not_tested("RE07_the_owner_alone_cannot_lower_the_mode_from_the_desk_without_a_time_limit_and_the_alerts_of_D066",
                 f"SUPERSEDED by decision D-073 (option B replaced option A; binding tests A2_RE07B / A2_RE07C); measured {measured}")
    R.check("RE07z_mode_enforce_again", mode_now(), "enforce")


# ------------------------------------------------------------------------------------------------ typo: the wp3 L01 case, at the level of the application
def sec_typo():
    """wp3 L01 (LOCK-01): the bench writes an owner id that names nobody. What the application does then, and the port the developer proposes (the bench repairs the id
    FIRST, then the lowering goes through the real approval)."""
    sm2 = CTX["sm2"]
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", "nobody.typo@test.paris"])
    try:
        owner_stepup_r = owner_stepup()
        lock = {"owner": rt("RE08 owner", osign("PUT", f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 1, "roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]})),
                "Administrator": refused(EH.send(S, "PUT", f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]})),
                "sm2": refused(EH.send(sm2, "PUT", f"{URL}/api/resource/User/{VICTIM}", json={"roles": [{"role": "Sales User"}, {"role": "Accounts Manager"}]}))}
        out = bench_request("mode_audit", "typo", wait_seconds=600)
        rq = out.get("request")
        tries = {"the approver, signed": rt("RE08 approve the approver, signed", asign("POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": rq})),
                 "the real owner, signed": rt("RE08 approve the real owner, signed", osign("POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": rq})),
                 "sm2": rt("RE08 approve sm2", EH.send(sm2, "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": rq})),
                 "Administrator": rt("RE08 approve Administrator", EH.send(S, "POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": rq}))}
        during = {"bootstrap": out.get("bootstrap"), "request": out.get("status"), "status after the tries": req(rq).get("status"), "mode": mode_now(), "approver": approver_now(),
                  "victim roles": roles_of(VICTIM)}
        info(f"RE08 owner step-up with the typo id: {short(owner_stepup_r)[:120]}")
    finally:
        bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", OWNER])
    # the port: the id is repaired first; then the SAME request is approved through the real path
    ok = asign("POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": rq})
    m = mode_now()
    unlocked = EH.send(sm2, "PUT", f"{URL}/api/resource/User/{VICTIM}", json={"enabled": 1}).status_code < 400
    raise_all("typo end")
    R.check("RE08_wp3_L01_a_typo_in_the_owner_id_locks_everybody_out_fail_closed_and_no_lowering_is_approved_until_the_bench_repairs_the_id",
            {"locked": lock, "approval tries with the typo id": tries, "during": during},
            {"locked": {"owner": True, "Administrator": True, "sm2": True},
             "approval tries with the typo id": {k: True for k in tries},
             "during": {"bootstrap": False, "request": "Waiting", "status after the tries": "Waiting", "mode": "enforce", "approver": None, "victim roles": ["Sales User"]}})
    R.check("RE08b_the_proposed_port_works_the_bench_repairs_the_id_first_then_the_real_approval_lowers_and_the_bench_raises",
            {"approval after the repair": tagof(ok), "mode while lowered": m, "a change goes through in audit": unlocked, "owner back": designated_owner(), "mode at the end": mode_now()},
            {"approval after the repair": "ok", "mode while lowered": "audit", "a change goes through in audit": True, "owner back": OWNER, "mode at the end": "enforce"})


# ------------------------------------------------------------------------------------------------ kick: a refused change must not sign anybody out
def sec_kick():
    """Run 1 of this file: after section forge (every request of sm2 refused) the approver's session was gone. Which refused request of a non-owner System Manager ends the
    sessions of the emergency approver, of the owner, of an ordinary user? (Frappe's User.validate signs a user out when the saved document says enabled = 0, and Frappe's
    session clean-up commits on its own.)"""
    sm2 = CTX["sm2"]
    res, tags = {}, {}
    for label, user in (("approver", CTX["auser"]), ("owner", OWNER), ("ordinary user", VICTIM)):
        tries = (("disable", {"enabled": 0}), ("new password with logout_all_sessions", {"new_password": "Kk-" + secrets.token_hex(8) + "-Qq9!", "logout_all_sessions": 1}),
                 ("user_type", {"user_type": "Website User"}), ("disable and new password", {"enabled": 0, "new_password": "Kk-" + secrets.token_hex(8) + "-Qq9!"}))
        for what, body in tries:
            t = EH.owner_login(user)
            before = alive(t, user)
            r = EH.send(sm2, "PUT", f"{URL}/api/resource/User/{user}", json=body)
            after = alive(t, user)
            en = (sql("select enabled from tabUser where name=%s", [user]) or [{}])[0].get("enabled")
            res[f"{label}: {what}"] = {"signed in before": before, "sm2's request refused": refused(r), "still signed in after": after, "enabled": en}
            tags[f"{label}: {what}"] = tagof(r)
    info(f"RE10 answers to sm2: {tags}")
    R.check("RE10_a_refused_request_of_a_non_owner_does_not_sign_the_approver_the_owner_or_a_user_out",
            res, {k: {"signed in before": True, "sm2's request refused": True, "still signed in after": True, "enabled": 1} for k in res})


# ------------------------------------------------------------------------------------------------ window: what a non-owner keeps from an approved audit window
def sec_window():
    """An approved mode_audit (120 s). Audit mode records and does not refuse (by design). D-066 promises limited and temporary power: what does a non-owner System Manager
    do to the emergency control ITSELF inside the window, and what is left of it after the automatic restore?"""
    sm2, a = CTX["sm2"], CTX["auser"]
    out = bench_request("mode_audit", "window", duration_seconds=120)
    rq = out.get("request")
    ok = asign("POST", f"{URL}{M}paris_erp.emergency.approve", data={"request": rq})
    t0 = time.time()
    before = req(rq)
    t = {"extends the active request (PUT)": tagof(EH.send(sm2, "PUT", f"{URL}/api/resource/{REQ}/{rq}", json={"active_until": "2099-01-01 00:00:00", "duration_seconds": 99999999})),
         "plants a passkey row for the approver": tagof(EH.send(sm2, "POST", f"{URL}/api/resource/PARIS Owner Device",
                                                             json={"kid": secrets.token_hex(16), "user": a, "public_key": SP.SoftPasskey(URL.rstrip('/')).registration('x' * 32).get("public_key"),
                                                                   "status": "Active", "key_type": "webauthn", "label": "RE forged in audit"})),
         "takes the owner designation": tagof(EH.send(sm2, "PUT", SETTINGS, json={"owner_account": SM2, "limit_change_reason": "TEST reviewE sm2 takes the designation in audit"})),
         "designates an accomplice as approver": tagof(EH.send(sm2, "POST", f"{URL}/api/resource/{APP}", json={"user": ACCOMPLICE, "reason": "TEST reviewE sm2 designates in audit"})),
         "rewrites designated_by of the accomplice row to the owner": tagof(EH.send(sm2, "PUT", f"{URL}/api/resource/{APP}/{ACCOMPLICE}", json={"designated_by": OWNER})),
         "deletes the real approver": tagof(EH.send(sm2, "DELETE", f"{URL}/api/resource/{APP}/{a}"))}
    inside = {"approval": tagof(ok), "mode": mode_now()}
    time.sleep(max(0, 128 - (time.time() - t0)))
    tick()
    rows = sql("select user, designated_by from `tabPARIS Emergency Approver`")
    info(f"RE09 inside the window: {t}; approver rows after: {rows}")
    R.check("RE09_inside_an_approved_audit_window_the_emergency_control_itself_stays_the_owners",
            {"inside": inside, "request row unchanged": {k: req(rq).get(k) for k in ("duration_seconds", "active_until")} == {k: before.get(k) for k in ("duration_seconds", "active_until")},
             "restored by itself": (req(rq).get("status"), mode_now()), "owner": designated_owner(), "approver after the window": approver_now(),
             "the real approver's passkeys": approver_devices(a), "approver rows": sorted((x.get("user"), x.get("designated_by")) for x in rows)},
            {"inside": {"approval": "ok", "mode": "audit"}, "request row unchanged": True, "restored by itself": ("Restored", "enforce"), "owner": OWNER,
             "approver after the window": a, "the real approver's passkeys": 1, "approver rows": [(a, OWNER)]})


# ------------------------------------------------------------------------------------------------ delay: the recovery delay is real time
def sec_delay():
    """The same clock (RE06) under the 48 h recovery delay (D-058). CI: the delay is set to 11 hours (site config paris_ci_site + paris_recovery_delay_seconds); a non-owner
    System Manager moves the site's time zone 12 hours ahead; the bench then tries to complete with the second person's code. LAST section: a completed recovery revokes
    the owner's devices and sessions."""
    tz0 = bench("frappe.db.get_single_value", args=["System Settings", "time_zone"]).strip('"')
    bench("frappe.installer.update_site_config", args=["paris_ci_site", 1])
    bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", 39600])
    code = (EH.last_json(EH.bench_out("paris_erp.recovery.set_second_person_secret", {"reason": f"TEST reviewE delay {TAG}"})) or {}).get("code")
    st = EH.last_json(EH.bench_out("paris_erp.recovery.start", {"reason": f"TEST reviewE delay under a time zone change {TAG}"})) or {}
    rec = st.get("recovery")
    status = lambda: (sql("select status from `tabPARIS Owner Recovery` where name=%s", [rec]) or [{}])[0].get("status")  # noqa: E731
    try:
        EH.bench_out("paris_erp.recovery.complete", {"recovery": rec, "second_person_secret": code})
        early = status()
        r = EH.send(CTX["sm2"], "PUT", f"{URL}/api/resource/System Settings/System Settings", json={"time_zone": "Pacific/Kiritimati"})
        info(f"RE11 recovery {st}; completion before the delay left it {early}; sm2 sets Pacific/Kiritimati: {r.status_code}; site now {bench('frappe.utils.now')}")
        out = EH.bench_out("paris_erp.recovery.complete", {"recovery": rec, "second_person_secret": code})
        after = status()
        info(f"RE11 completion one minute into an 11 hour delay, after the time zone change: status {after}; {' '.join((out or '').split())[-200:]}")
    finally:
        EH.send(S, "PUT", f"{URL}/api/resource/System Settings/System Settings", json={"time_zone": tz0})
        if bench("frappe.db.get_single_value", args=["System Settings", "time_zone"]).strip('"') != tz0:
            bench("frappe.db.set_single_value", args=["System Settings", "time_zone", tz0])
            bench("frappe.clear_cache")
        bench("frappe.installer.update_site_config", args=["paris_recovery_delay_seconds", "None"])
        bench("frappe.installer.update_site_config", args=["paris_ci_site", "None"])
        if status() == "Waiting":
            EH.bench_out("paris_erp.recovery.cancel_bench", {"recovery": rec, "reason": f"TEST reviewE delay end {TAG}"})
    R.check("RE11_a_non_owner_cannot_shorten_the_recovery_delay_by_changing_the_site_time_zone",
            {"delay seconds": st.get("delay_seconds"), "completion before the delay": early, "sm2's time zone change refused": refused(r), "completion after the time zone change": after},
            {"delay seconds": 39600, "completion before the delay": "Waiting", "sm2's time zone change refused": True, "completion after the time zone change": "Waiting"})


def cleanup():
    try:
        raise_all("end")
    except Exception as e:  # noqa: BLE001
        info(f"cleanup raise: {e}")
    bench("frappe.db.set_single_value", args=["PARIS Settings", "owner_account", None])
    sql("delete from `tabPARIS Emergency Approver` where user in (%s, %s)", [EH.HARNESS_APPROVER, ACCOMPLICE])
    R.check("REZ_site_left_without_owner_everything_raised", {"owner": designated_owner(), "mode": mode_now(), "binding": binding_now(), "step-up": stepup_now()},
            {"owner": None, "mode": "enforce", "binding": "true", "step-up": "true"})


def main():
    only = [x for x in os.environ.get("RE_SECTIONS", "").replace(" ", "").split(",") if x]
    try:
        if setup():
            for name, fn in (("row", sec_row), ("web", sec_web), ("replay", sec_replay), ("power", sec_power), ("forge", sec_forge), ("zone", sec_zone), ("desk", sec_desk),
                             ("typo", sec_typo), ("kick", sec_kick), ("window", sec_window), ("delay", sec_delay)):
                if only and name not in only:
                    continue
                try:
                    fresh_sessions()
                    fn()
                except Exception as e:  # noqa: BLE001
                    R.check(f"RE_{name}_error", f"error: {type(e).__name__}: {' '.join(str(e).split())[:500]}", "no error")
                    try:
                        raise_all(f"{name} error")
                    except Exception:  # noqa: BLE001
                        pass
    finally:
        cleanup()
    R.finish("paris_reviewE.json")


if __name__ == "__main__":
    main()
