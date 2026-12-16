"""B4 / D-105 + D-106 + D-107 unit tests (pure Python, no Frappe, no database, no network):  python3 -m pytest -q tests/paris/test_b4_replica.py
Covers the pure part of the live standby (paris_erp/replica_logic.py): the owner settings (policy strict / degrade, default degrade = D-107), the semi-sync wait
that matches the policy, the health verdict from the primary's and the standby's status (protected only with semi-sync AFTER_SYNC, an acknowledging standby, an
encrypted channel and a read-only standby), the sale decision (strict refuses, degrade sells and marks the period), the 'not protected' period, alerts raised and
cleared, the owner's switch-over code (RFC 6238, one use only), the witness (lease, epoch, promotion refused while the old primary may still write, fenced),
the watchdog (self-fence before the lease can expire; B6: fails closed, signs like the witness), the authenticated witness protocol (B6 / RB4 F3: HMAC per
enrolled key, nonce + time window, signed answers, the code only as a proof, wrong-code lock), the client TLS options (B6 / RB4 F8), the promotion check (everything received is applied first), the sale fingerprint (count + hash, lost /
duplicated / changed), and the MariaDB configuration text."""
import base64
import hashlib
import hmac
import json
import pathlib
import re
import secrets
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
from paris_erp import replica_logic as R  # noqa: E402

SECRET = base64.b32encode(b"fake-test-secret-1234").decode().rstrip("=")


def _rfc_totp(secret_b32, t):
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    d = hmac.new(key, struct.pack(">Q", int(t) // 30), hashlib.sha1).digest()
    o = d[-1] & 15
    return "%06d" % ((struct.unpack(">I", d[o:o + 4])[0] & 0x7FFFFFFF) % 1000000)


def P(**kw):
    p = {"reachable": True, "semi_enabled": True, "semi_status": True, "semi_clients": 1, "wait_point": "AFTER_SYNC", "timeout_ms": 2000, "read_only": False}
    p.update(kw)
    return p


def S(**kw):
    r = {"reachable": True, "io_running": True, "sql_running": True, "lag": 0, "ssl": True, "read_only": True, "semi_slave": True, "last_error": ""}
    r.update(kw)
    return r


CFG = {"replica_policy": "degrade", "replica_lag_alert_seconds": 60, "replica_slow_ms": 2000}


# ---------------------------------------------------------------------------------------------------------------- settings
def test_default_policy_is_degrade_d107():
    assert R.DEFAULTS["replica_policy"] == "degrade"
    assert set(R.POLICIES) == {"strict", "degrade"}


@pytest.mark.parametrize("k,v,ok", [("replica_policy", "strict", "strict"), ("replica_policy", "degrade", "degrade"), ("replica_lag_alert_seconds", "30", 30),
                                    ("replica_slow_ms", 500, 500), ("replica_enabled", "1", 1), ("replica_enabled", 0, 0)])
def test_clean_setting_accepts(k, v, ok):
    assert R.clean_setting(k, v) == ok


@pytest.mark.parametrize("k,v", [("replica_policy", "async"), ("replica_policy", ""), ("replica_lag_alert_seconds", 0), ("replica_lag_alert_seconds", 7200),
                                 ("replica_slow_ms", 50), ("replica_slow_ms", 120000), ("replica_slow_ms", "x"), ("unknown", 1)])
def test_clean_setting_refuses(k, v):
    with pytest.raises(ValueError):
        R.clean_setting(k, v)


def test_semi_sync_wait_matches_the_policy():
    assert R.semi_timeout_ms("degrade", 2000) == 2000
    assert R.semi_timeout_ms("strict", 2000) == R.STRICT_TIMEOUT_MS >= 3600 * 1000 * 24          # strict: the primary never commits without the ack
    with pytest.raises(ValueError):
        R.semi_timeout_ms("other", 2000)


# ---------------------------------------------------------------------------------------------------------------- health verdict
def test_all_good_is_protected():
    v = R.evaluate(P(), S(), CFG)
    assert v["protected"] and v["state"] == "protected" and v["problems"] == [] and v["caught_up"]


@pytest.mark.parametrize("p,s,code", [
    (P(semi_status=False), S(), "semi_sync_off"),
    (P(semi_clients=0), S(), "no_standby_ack"),
    (P(wait_point="AFTER_COMMIT"), S(), "wait_point_not_after_sync"),
    (P(), S(reachable=False), "standby_unreachable"),
    (P(), S(io_running=False, last_error="error connecting"), "replication_broken"),
    (P(), S(sql_running=False, last_error="Duplicate entry"), "replication_broken"),
    (P(), S(ssl=False), "channel_not_encrypted"),
    (P(), S(read_only=False), "standby_writable"),
])
def test_each_problem_makes_it_not_protected(p, s, code):
    v = R.evaluate(p, s, CFG)
    assert code in v["problems"] and not v["protected"] and v["state"] in ("not_protected", "broken")


def test_lag_over_the_owner_limit_is_a_problem_but_semi_sync_still_protects_received_sales():
    v = R.evaluate(P(), S(lag=120), CFG)
    assert "lag_high" in v["problems"] and not v["caught_up"]
    assert v["protected"]          # AFTER_SYNC: every confirmed sale is on the standby's disk (relay log) even when applying it is behind


def test_broken_replication_state():
    assert R.evaluate(P(), S(io_running=False, last_error="x"), CFG)["state"] == "broken"


def test_primary_unreachable_is_down():
    v = R.evaluate(P(reachable=False), S(), CFG)
    assert v["state"] == "down" and "primary_unreachable" in v["problems"] and not v["protected"]


def test_timeout_that_does_not_match_the_policy_is_reported():
    assert "policy_not_applied" in R.evaluate(P(timeout_ms=2000), S(), dict(CFG, replica_policy="strict"))["problems"]
    assert "policy_not_applied" not in R.evaluate(P(timeout_ms=R.STRICT_TIMEOUT_MS), S(), dict(CFG, replica_policy="strict"))["problems"]


# ---------------------------------------------------------------------------------------------------------------- sale decision, not-protected period, alerts
def test_sale_decision():
    assert R.sale_decision("strict", True) == ("allow", False)
    assert R.sale_decision("degrade", True) == ("allow", False)
    assert R.sale_decision("strict", False) == ("refuse", False)
    assert R.sale_decision("degrade", False) == ("allow", True)


def test_gap_opens_when_not_protected_and_closes_only_when_protected_and_caught_up():
    assert R.gap_step(False, {"protected": False, "caught_up": False}) == "open"
    assert R.gap_step(True, {"protected": False, "caught_up": False}) is None
    assert R.gap_step(True, {"protected": True, "caught_up": False}) is None
    assert R.gap_step(True, {"protected": True, "caught_up": True}) == "close"
    assert R.gap_step(False, {"protected": True, "caught_up": True}) is None


def test_alerts_raised_once_and_cleared():
    raised, cleared = R.alert_diff([], ["standby_unreachable"])
    assert raised == ["standby_unreachable"] and cleared == []
    assert R.alert_diff(["standby_unreachable"], ["standby_unreachable"]) == ([], [])
    assert R.alert_diff(["standby_unreachable"], []) == ([], ["standby_unreachable"])
    assert all(R.PROBLEM_TEXT.get(c) for c in R.PROBLEM_CODES)


# ---------------------------------------------------------------------------------------------------------------- the owner's switch-over code
def test_totp_matches_rfc6238():
    for t in (0, 59, 1111111109, 1234567890, 2000000000):
        assert R.totp(SECRET, t) == _rfc_totp(SECRET, t)


def test_totp_ok_window_and_reuse():
    t = 1_800_000_000
    used = set()
    assert R.totp_ok(SECRET, R.totp(SECRET, t), t, used)
    assert not R.totp_ok(SECRET, R.totp(SECRET, t), t, used)          # one use only
    assert R.totp_ok(SECRET, R.totp(SECRET, t - 30), t, set())          # one step of clock drift
    assert not R.totp_ok(SECRET, R.totp(SECRET, t - 120), t, set())
    assert not R.totp_ok(SECRET, "12345", t, set()) and not R.totp_ok(SECRET, "abcdef", t, set()) and not R.totp_ok("", "000000", t, set())


# ---------------------------------------------------------------------------------------------------------------- witness: lease, epoch, promotion, fencing
# B6 / RB4 F3 (D-072, reason recorded): the witness protocol is now AUTHENTICATED. The earlier tests here sent plain lines ("RENEW db1 1", "PROMOTE db2 <code>"):
# RB4 F3 proved that anyone who reaches the witness port could renew a lease or promote with a code seen once. Every message is now "V1 <sender> <time> <nonce>
# <command...> <HMAC-SHA256>" signed with the sender's own enrolled key, the code travels only as a proof bound to the message's nonce, and every answer is signed
# and bound to the same nonce. The assertions of the old tests are kept (same commands, same refusals) through the signed client helpers below. Two answers changed
# on purpose: RENEW answers "OK <epoch> <lease seconds>" (the lease runs on the witness's monotonic clock, so a wall time means nothing to the node), and STATUS adds
# the seconds left and the lock flag after "STATUS <primary> <epoch>".
WALL = 1_800_000_000
NODES = {"db1": "11" * 32, "db2": "22" * 32}
OPS = {"op": "aa" * 32}
KEYS = {**NODES, **OPS}


def ask(w, sender, *words, now=1000, wall=WALL, key=None, code=None, nonce=None, ts=None):
    """One signed request -> (verified answer or None, raw answer line)."""
    nonce = nonce or secrets.token_hex(16)
    line = R.client_line(sender, key or KEYS[sender], wall if ts is None else ts, nonce, list(words), code=code)
    raw = w.handle(line, now, wall)
    return R.check_answer(key or KEYS[sender], nonce, raw), raw


def W(now=1000, **kw):
    w = R.Witness(SECRET, nodes=NODES, operators=OPS, lease_s=30, now=now, **kw)
    assert ask(w, "op", "INIT", "db1", now=now)[0] == "OK 1"
    return w


def test_witness_init_once_and_renew():
    w = W()
    assert w.state["primary"] == "db1" and w.state["epoch"] == 1
    assert ask(w, "op", "INIT", "db2", now=1001)[0].startswith("DENY")
    assert ask(w, "db1", "RENEW", "db1", "1", now=1010)[0] == "OK 1 30"
    assert ask(w, "db2", "RENEW", "db2", "1", now=1010)[0].startswith("DENY")          # not the primary
    assert ask(w, "db1", "RENEW", "db1", "0", now=1010)[0].startswith("DENY")          # old epoch


def test_promotion_refused_while_the_old_primary_lease_runs():
    w = W()
    ask(w, "db1", "RENEW", "db1", "1", now=1010)
    r = ask(w, "op", "PROMOTE", "db2", now=1020, wall=WALL + 20, code=R.totp(SECRET, WALL + 20))[0]
    assert r.startswith("DENY") and "lease" in r and w.state["primary"] == "db1"


def test_promotion_needs_the_owner_code():
    w = W()
    assert ask(w, "op", "PROMOTE", "db2", now=2000, code="000000")[0].startswith("DENY")
    assert ask(w, "op", "PROMOTE", "db2", now=2000)[0].startswith("DENY")          # no code proof at all
    assert w.state["primary"] == "db1"


def test_promotion_after_the_lease_expired_bumps_the_epoch_and_old_primary_is_refused():
    w = W()
    ask(w, "db1", "RENEW", "db1", "1", now=1010)
    code = R.totp(SECRET, WALL + 41)
    assert ask(w, "op", "PROMOTE", "db2", now=1041, wall=WALL + 41, code=code)[0] == "OK 2"
    assert w.state["primary"] == "db2" and w.state["epoch"] == 2
    assert ask(w, "db1", "RENEW", "db1", "1", now=1042, wall=WALL + 42)[0].startswith("DENY")          # the old primary cannot get a lease back: it stays read-only
    assert ask(w, "db2", "RENEW", "db2", "2", now=1042, wall=WALL + 42)[0].startswith("OK")
    assert ask(w, "op", "PROMOTE", "db1", now=1100, wall=WALL + 41, code=code)[0].startswith("DENY")          # the code was used


def test_promotion_with_owner_confirmed_fencing_before_the_lease_ends():
    w = W()
    ask(w, "db1", "RENEW", "db1", "1", now=1010)
    assert ask(w, "op", "PROMOTE", "db2", "FENCED", now=1011, wall=WALL + 11, code=R.totp(SECRET, WALL + 11))[0] == "OK 2"


def test_promote_to_the_current_primary_is_refused():
    w = W()
    assert ask(w, "op", "PROMOTE", "db1", now=2000, code=R.totp(SECRET, WALL))[0].startswith("DENY")


def test_witness_state_survives_a_restart_and_the_lease_restarts_in_full():
    w = W()
    assert ask(w, "op", "PROMOTE", "db2", now=2000, code=R.totp(SECRET, WALL))[0] == "OK 2"
    st = json.loads(w.dumps())
    w2 = R.Witness(SECRET, nodes=NODES, operators=OPS, lease_s=30, state=st, now=50)          # a restart: the monotonic clock starts again
    assert w2.state["primary"] == "db2" and ask(w2, "db1", "RENEW", "db1", "1", now=51, wall=WALL + 5)[0].startswith("DENY")
    # the witness cannot know how long it was down: the current primary's lease runs in full again, so no promotion without FENCED before it ends
    r = ask(w2, "op", "PROMOTE", "db1", now=60, wall=WALL + 60, code=R.totp(SECRET, WALL + 60))[0]
    assert r.startswith("DENY") and "lease" in r


def test_witness_rejects_junk():
    w = W()
    for line in ("", "HELLO", "RENEW", "RENEW db1 x", "PROMOTE ../x 123456", "RENEW " + "a" * 200 + " 1", "V1", "V1 db1 1 2 3", "V1 " + "x " * 300):
        assert w.handle(line, 1100, WALL).startswith(("DENY", "ERR"))
    assert ask(w, "op", "RENEW", "../x", "1", now=1100)[0].startswith(("DENY", "ERR"))
    assert ask(w, "db1", "STATUS", now=1100)[0].startswith("STATUS db1 1 ")
    assert w.state["primary"] == "db1" and w.state["epoch"] == 1


def test_watchdog_fences_before_the_lease_can_expire():
    assert R.FENCE_AFTER_S < R.LEASE_S
    assert R.watchdog_action(True, 0) == "ok"
    assert R.watchdog_action(True, R.FENCE_AFTER_S + 0.1) == "fence"
    assert R.watchdog_action(False, 10**6) == "ok"          # a read-only node has nothing to fence


# ---------------------------------------------------------------------------------------------------------------- B6 / RB4 F3: authenticated witness (attacks + positive controls)
def test_plain_unsigned_renew_and_promote_are_refused_signed_ones_work():
    w = W()
    for line in ("RENEW db1 1", f"PROMOTE db2 {R.totp(SECRET, WALL)} FENCED", "INIT db2", "STATUS"):
        assert w.handle(line, 1005, WALL).startswith("ERR"), line
    assert w.state["primary"] == "db1" and w.state["epoch"] == 1
    assert ask(w, "db1", "RENEW", "db1", "1", now=1006)[0] == "OK 1 30"          # positive control: the same RENEW, signed by db1's own key
    assert ask(w, "op", "PROMOTE", "db2", "FENCED", now=1007, code=R.totp(SECRET, WALL))[0] == "OK 2"          # positive control: signed + right code


def test_forged_or_tampered_messages_are_refused():
    w = W()
    bad = "ff" * 32
    assert ask(w, "db1", "RENEW", "db1", "1", now=1005, key=bad)[1].startswith("ERR")          # db1's name, wrong key
    assert ask(w, "op", "PROMOTE", "db2", "FENCED", now=1005, key=bad, code=R.totp(SECRET, WALL))[1].startswith("ERR")
    nonce = secrets.token_hex(16)
    good = R.client_line("op", OPS["op"], WALL, nonce, ["PROMOTE", "db2"], code=R.totp(SECRET, WALL))
    words = good.split()
    tampered = " ".join(words[:-1] + ["FENCED", words[-1]])          # an on-path change of a signed message (adds FENCED)
    assert w.handle(tampered, 1006, WALL).startswith("ERR")
    assert w.state["primary"] == "db1" and w.state["epoch"] == 1
    assert ask(w, "op", "STATUS", now=1007)[0].startswith("STATUS db1 1")          # positive control


def test_a_node_renews_only_its_own_lease_and_only_the_operator_inits_or_promotes():
    w = W()
    assert ask(w, "db2", "RENEW", "db1", "1", now=1005)[0].startswith("DENY")          # db2's key cannot renew db1's lease
    assert ask(w, "op", "RENEW", "db1", "1", now=1005)[0].startswith("DENY")
    assert ask(w, "db2", "PROMOTE", "db2", "FENCED", now=1006, code=R.totp(SECRET, WALL))[0].startswith("DENY")          # a node cannot promote itself
    assert ask(w, "db1", "INIT", "db2", now=1006)[0].startswith("DENY")
    assert w.state["primary"] == "db1" and w.state["epoch"] == 1
    assert ask(w, "db1", "RENEW", "db1", "1", now=1007)[0] == "OK 1 30"          # positive control


def test_unknown_senders_and_unknown_nodes_are_refused():
    w = W()
    assert ask(w, "db9", "RENEW", "db9", "1", now=1005, key="99" * 32)[1].startswith("ERR")          # not enrolled: no key
    assert ask(w, "op", "PROMOTE", "db9", "FENCED", now=1006, code=R.totp(SECRET, WALL))[0].startswith("DENY")          # target not enrolled
    w0 = R.Witness(SECRET, nodes=NODES, operators=OPS, lease_s=30, now=1000)
    assert ask(w0, "op", "INIT", "db9", now=1000)[0].startswith("DENY") and w0.state["epoch"] == 0
    assert ask(w0, "op", "INIT", "db2", now=1001)[0] == "OK 1"          # positive control: an enrolled node
    with pytest.raises(ValueError):
        R.Witness(SECRET, nodes={"db1": "short"}, operators=OPS)
    with pytest.raises(ValueError):
        R.Witness(SECRET, nodes={"db1": "11" * 32}, operators={"db1": "aa" * 32})          # one name, two roles


def test_replayed_or_stale_messages_are_refused():
    w = W()
    nonce = secrets.token_hex(16)
    line = R.client_line("db1", NODES["db1"], WALL, nonce, ["RENEW", "db1", "1"])
    assert R.check_answer(NODES["db1"], nonce, w.handle(line, 1005, WALL)) == "OK 1 30"
    again = R.check_answer(NODES["db1"], nonce, w.handle(line, 1006, WALL))
    assert again is not None and again.startswith("ERR")          # the same message twice
    assert ask(w, "db1", "RENEW", "db1", "1", now=1007, ts=WALL - 600)[0].startswith("ERR")          # an old message
    assert ask(w, "db1", "RENEW", "db1", "1", now=1007, ts=WALL + 600)[0].startswith("ERR")          # from the future
    assert ask(w, "db1", "RENEW", "db1", "1", now=1008, ts=WALL - 20)[0] == "OK 1 30"          # positive control: inside the clock window
    st = json.loads(w.dumps())
    w2 = R.Witness(SECRET, nodes=NODES, operators=OPS, lease_s=30, state=st, now=10)
    again = R.check_answer(NODES["db1"], nonce, w2.handle(line, 11, WALL + 1))
    assert again is not None and again.startswith("ERR")          # a replay right after a witness restart is refused too


def test_answers_are_signed_and_bound_to_the_request():
    w = W()
    nonce = secrets.token_hex(16)
    raw = w.handle(R.client_line("db1", NODES["db1"], WALL, nonce, ["RENEW", "db1", "1"]), 1005, WALL)
    assert R.check_answer(NODES["db1"], nonce, raw) == "OK 1 30"
    assert R.check_answer(NODES["db1"], secrets.token_hex(16), raw) is None          # an answer to another request
    assert R.check_answer(NODES["db2"], nonce, raw) is None          # not signed for db2
    words = raw.split()
    forged = " ".join(words[:2] + ["OK", "1", "30"] + ["0" * 64])
    for fake in ("OK 1 30", f"A1 {nonce} OK 1 30", forged, raw.replace("OK 1 30", "OK 9 30"), ""):
        assert R.check_answer(NODES["db1"], nonce, fake) is None, fake


def test_the_owner_code_never_travels_on_the_wire():
    code = R.totp(SECRET, WALL)
    nonce = secrets.token_hex(16)
    line = R.client_line("op", OPS["op"], WALL, nonce, ["PROMOTE", "db2", "FENCED"], code=code)
    assert code not in line
    # a proof made for another message's nonce is refused (it cannot be lifted into a new message)
    w = W()
    other = R.code_proof(OPS["op"], secrets.token_hex(16), code)
    n2 = secrets.token_hex(16)
    lifted = R.client_line("op", OPS["op"], WALL, n2, ["PROMOTE", "db2", other, "FENCED"])
    assert R.check_answer(OPS["op"], n2, w.handle(lifted, 1005, WALL)).startswith("DENY") and w.state["primary"] == "db1"


def test_wrong_codes_lock_promotion_with_an_alert_and_no_code_in_it():
    w = W(lock_s=600, max_tries=5, try_window_s=600)
    code = R.totp(SECRET, WALL)
    wrong = "%06d" % ((int(code) + 1) % 1000000)
    for i in range(5):
        assert ask(w, "op", "PROMOTE", "db2", "FENCED", now=1010 + i, wall=WALL + i, code=wrong)[0].startswith("DENY")
    r = ask(w, "op", "PROMOTE", "db2", "FENCED", now=1020, wall=WALL + 10, code=R.totp(SECRET, WALL + 10))[0]
    assert r.startswith("DENY") and "locked" in r and w.state["primary"] == "db1"          # even the RIGHT code is refused while locked
    alerts = [e for e in w.events if e.startswith("ALERT")]
    assert alerts and "locked" in alerts[0] and code not in " ".join(w.events) and wrong not in " ".join(w.events)
    assert ask(w, "op", "STATUS", now=1021, wall=WALL + 11)[0].split()[-1] == "1"          # STATUS shows the lock
    st = json.loads(w.dumps())
    w2 = R.Witness(SECRET, nodes=NODES, operators=OPS, lease_s=30, state=st, now=5, lock_s=600)          # a restart does not lift the lock
    assert "locked" in ask(w2, "op", "PROMOTE", "db2", "FENCED", now=6, wall=WALL + 30, code=R.totp(SECRET, WALL + 30))[0]
    # after the lock time the right code works again (positive control)
    assert ask(w2, "op", "PROMOTE", "db2", "FENCED", now=700, wall=WALL + 700, code=R.totp(SECRET, WALL + 700))[0] == "OK 2"


def test_forged_messages_do_not_lock_and_old_failures_expire():
    w = W(lock_s=600, max_tries=5, try_window_s=600)
    code = R.totp(SECRET, WALL)
    for i in range(20):          # unauthenticated noise: refused, but it must not let anyone lock the owner out
        ask(w, "op", "PROMOTE", "db2", now=1005 + i, key="ee" * 32, code=code)
    wrong = "%06d" % ((int(code) + 1) % 1000000)
    for i in range(4):
        ask(w, "op", "PROMOTE", "db2", now=1030 + i, wall=WALL + i, code=wrong)
    ask(w, "op", "PROMOTE", "db2", now=1700, wall=WALL + 700, code=wrong)          # 11 minutes later: the first four no longer count
    assert ask(w, "op", "PROMOTE", "db2", "FENCED", now=1701, wall=WALL + 701, code=R.totp(SECRET, WALL + 701))[0] == "OK 2"


def test_the_lease_runs_on_the_monotonic_clock():
    w = W()
    ask(w, "db1", "RENEW", "db1", "1", now=1010)
    # the wall clock jumps an hour ahead (NTP, operator), the monotonic one moved 10 s: the old primary's lease still runs
    r = ask(w, "op", "PROMOTE", "db2", now=1020, wall=WALL + 3600, code=R.totp(SECRET, WALL + 3600))[0]
    assert r.startswith("DENY") and "lease" in r


# ---------------------------------------------------------------------------------------------------------------- B6 / RB4 F2: the watchdog fails closed
@pytest.mark.parametrize("ro,answer,since,action,keeps", [
    ("1", None, 999, "ok", False),          # read-only: nothing to fence
    ("0", "OK", 999, "ok", False),          # writable + verified lease: renewed
    ("?", "OK", 999, "ok", False),          # state unknown (its login failed) but the lease is verified: renewed
    ("0", "DENY", 0, "fence", True),          # another node holds the epoch: at once
    ("?", "DENY", 0, "fence", True),
    ("0", None, 5, "ok", True),          # no / unverified answer: wait, keep the last lease time
    ("?", None, 5, "ok", True),          # unknown state no longer counts as "read-only" (RB4 F2)
    ("0", None, R.FENCE_AFTER_S + 1, "fence", True),
    ("?", None, R.FENCE_AFTER_S + 1, "fence", True),
])
def test_watchdog_step(ro, answer, since, action, keeps):
    last = 1000.0
    act, new_last = R.watchdog_step(ro, answer, last, last + since)
    assert act == action
    assert (new_last == last) if keeps else (new_last == last + since)


def _bash(*args, stdin=""):
    return subprocess.run(["bash", str(ROOT / "scripts" / "paris_watchdog.sh"), *args], input=stdin, capture_output=True, text=True, timeout=60)


@pytest.mark.skipif(not shutil.which("openssl"), reason="openssl")
def test_watchdog_signs_and_checks_like_the_witness(tmp_path):
    for key in ("00" * 32, "36" * 32, "5c" * 32, secrets.token_hex(32), secrets.token_hex(32)):
        kf = tmp_path / "k"
        kf.write_text(key + "\n")
        kf.chmod(0o600)
        text = f"V1 db1 {WALL} {secrets.token_hex(16)} RENEW db1 3"
        r = _bash("--selftest-mac", str(kf), stdin=text + "\n")
        assert r.returncode == 0 and r.stdout.strip() == R.mac(key, text), (key, r.stdout, r.stderr)
        assert key not in r.stdout + r.stderr
        nonce = secrets.token_hex(16)
        ans = R.sign_answer(key, nonce, "OK 3 30")
        assert _bash("--selftest-check", str(kf), nonce, stdin=ans + "\n").stdout.strip() == "OK 3 30"
        for fake in ("OK 3 30", f"A1 {nonce} OK 3 30 " + "0" * 64, R.sign_answer(key, secrets.token_hex(16), "OK 3 30"), R.sign_answer("12" * 32, nonce, "OK 3 30")):
            assert _bash("--selftest-check", str(kf), nonce, stdin=fake + "\n").stdout.strip() == "", fake


def test_watchdog_script_uses_a_monotonic_clock_timeouts_and_a_heartbeat():
    s = (ROOT / "scripts" / "paris_watchdog.sh").read_text()
    assert "/proc/uptime" in s and "date +%s" not in s          # the lease age is measured on the monotonic clock
    calls = [ln for ln in s.splitlines() if re.search(r"\bmariadb\b", ln) and not ln.lstrip().startswith("#")]
    assert calls and all("timeout " in ln for ln in calls), calls
    assert "paris_watchdog.hb" in s and "paris_ha.watchdog" in s and "sql_log_bin = 0" in s


# ---------------------------------------------------------------------------------------------------------------- B6 / RB4 F2: the monitor notices a silent watchdog
def test_silent_watchdog_is_reported_but_is_not_a_protection_problem():
    assert R.evaluate(P(), S(), CFG)["problems"] == []          # no heartbeat field: not checked (older callers)
    assert R.evaluate(P(watchdog_age=2), S(), CFG)["problems"] == []
    for age in (None, R.WATCHDOG_SILENT_S + 1):
        v = R.evaluate(P(watchdog_age=age), S(), CFG)
        assert "watchdog_silent" in v["problems"] and v["protected"] and R.PROBLEM_TEXT["watchdog_silent"]
    assert "watchdog_silent" not in R.PROTECTION_PROBLEMS and R.FENCE_AFTER_S < R.WATCHDOG_SILENT_S


# ---------------------------------------------------------------------------------------------------------------- B6 / RB4 F8 + RB3 m1: every database link encrypted
def test_client_tls_verifies_the_server_with_the_ca():
    ssl, cnf = R.client_tls("/x/ca.pem")
    assert ssl == {"ca": "/x/ca.pem", "check_hostname": True}
    assert cnf.splitlines() == ["ssl", "ssl-ca=/x/ca.pem", "ssl-verify-server-cert"]
    ssl, cnf = R.client_tls("")          # no CA configured: still encrypted (the server's own certificate), never plain
    assert ssl and ssl.get("check_hostname") is False and cnf.splitlines() == ["ssl"]
    with pytest.raises(ValueError):
        R.client_tls("/x/ca.pem\npassword=1")


# ---------------------------------------------------------------------------------------------------------------- promotion check
def test_promotion_ready_only_when_everything_received_is_applied():
    ok, why = R.promotion_ready({"gtid_io_pos": "0-1-50", "gtid_slave_pos": "0-1-50", "sql_running": True})
    assert ok and why == []
    ok, why = R.promotion_ready({"gtid_io_pos": "0-1-50", "gtid_slave_pos": "0-1-49", "sql_running": True})
    assert not ok and "not_applied" in why
    ok, why = R.promotion_ready({"gtid_io_pos": "0-1-50", "gtid_slave_pos": "0-1-50", "sql_running": False, "last_error": "Duplicate"})
    assert not ok and "sql_error" in why


def test_gtid_compare():
    assert R.gtid_ge("0-1-50", "0-1-49") and R.gtid_ge("0-2-51,1-1-3", "0-1-50") and not R.gtid_ge("0-1-49", "0-1-50")
    assert R.gtid_ge("", "") and not R.gtid_ge("", "0-1-1")


# ---------------------------------------------------------------------------------------------------------------- sale fingerprint
ROWS = [("K1", "SINV-1", 1, "100.00"), ("K2", "SINV-2", 1, "250.50"), ("K3", "SINV-3", 1, "75.00")]


def test_fingerprint_is_order_independent_and_counts():
    a, b = R.sales_fingerprint(ROWS), R.sales_fingerprint(list(reversed(ROWS)))
    assert a["count"] == 3 and a["sha256"] == b["sha256"] and len(a["sha256"]) == 64


def test_compare_finds_nothing_wrong():
    c = R.compare_sales(R.sales_fingerprint(ROWS), R.sales_fingerprint(ROWS))
    assert c["ok"] and c["lost"] == c["duplicated"] == c["changed"] == c["unexpected"] == []


def test_compare_finds_lost_duplicated_changed_unexpected():
    after = [ROWS[0], ("K2", "SINV-2", 1, "999.00"), ("K1", "SINV-9", 1, "100.00"), ("K4", "SINV-4", 1, "1.00")]
    c = R.compare_sales(R.sales_fingerprint(ROWS), R.sales_fingerprint(after))
    assert not c["ok"] and c["lost"] == ["K3"] and c["duplicated"] == ["K1"] and c["changed"] == ["K2"] and c["unexpected"] == ["K4"]


def test_compare_with_expected_new_sales():
    after = ROWS + [("K4", "SINV-4", 1, "1.00")]
    assert R.compare_sales(R.sales_fingerprint(ROWS), R.sales_fingerprint(after), expected_new={"K4"})["ok"]
    assert not R.compare_sales(R.sales_fingerprint(ROWS), R.sales_fingerprint(ROWS), expected_new={"K4"})["ok"]          # the expected new sale is lost


# ---------------------------------------------------------------------------------------------------------------- MariaDB configuration
def test_server_cnf():
    t = R.server_cnf(2, "/etc/mysql/paris-tls", slow_ms=2000)
    for line in ("server_id                       = 2", "read_only                       = ON", "rpl_semi_sync_master_enabled    = ON",
                 "rpl_semi_sync_slave_enabled     = ON", "rpl_semi_sync_master_wait_point = AFTER_SYNC", "rpl_semi_sync_master_timeout    = 2000",
                 "log_slave_updates               = ON", "gtid_strict_mode                = ON", "binlog_format                   = ROW",
                 "ssl_ca                          = /etc/mysql/paris-tls/ca.pem", "sync_binlog                     = 1",
                 "relay_log_recovery              = ON",
                 "require_secure_transport        = ON"):          # B6 / RB4 F8: a plain (unencrypted) TCP login is refused by the server itself
        assert line in t, line
    assert "skip_slave_start" not in t          # a restarted standby resumes replicating by itself (else a strict-mode commit would wait forever)
    with pytest.raises(ValueError):
        R.server_cnf(0, "/x")



# ---------------------------------------------------------------------------------------------------------------- errant transactions (rebuild of an old primary)
def test_errant_finds_a_transaction_only_the_old_primary_has_even_when_the_new_one_wrote_more():
    # the old primary (server 1) committed 0-1-11 without protection; the new primary continued the domain's sequence as server 2 (0-2-11, 0-2-12)
    assert R.errant("0-1-11", "0-1-10,0-2-12") == ["0-1-11"]
    assert R.gtid_ge("0-2-12", "0-1-11")          # why a plain sequence compare is NOT enough


def test_errant_none_when_the_new_primary_has_everything():
    assert R.errant("0-1-10", "0-1-10,0-2-12") == []
    assert R.errant("", "0-2-3") == []
    assert R.errant("0-1-5,1-1-2", "0-1-5,1-1-2") == []
    assert R.errant("0-1-5,1-1-3", "0-1-5,1-1-2") == ["1-1-3"]
