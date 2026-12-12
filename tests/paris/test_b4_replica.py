"""B4 / D-105 + D-106 + D-107 unit tests (pure Python, no Frappe, no database, no network):  python3 -m pytest -q tests/paris/test_b4_replica.py
Covers the pure part of the live standby (paris_erp/replica_logic.py): the owner settings (policy strict / degrade, default degrade = D-107), the semi-sync wait
that matches the policy, the health verdict from the primary's and the standby's status (protected only with semi-sync AFTER_SYNC, an acknowledging standby, an
encrypted channel and a read-only standby), the sale decision (strict refuses, degrade sells and marks the period), the 'not protected' period, alerts raised and
cleared, the owner's switch-over code (RFC 6238, one use only), the witness (lease, epoch, promotion refused while the old primary may still write, fenced),
the watchdog (self-fence before the lease can expire), the promotion check (everything received is applied first), the sale fingerprint (count + hash, lost /
duplicated / changed), and the MariaDB configuration text."""
import base64
import hashlib
import hmac
import pathlib
import struct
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
def W(now=1000):
    w = R.Witness(SECRET, lease_s=30)
    w.handle("INIT db1", now)
    return w


def test_witness_init_once_and_renew():
    w = W()
    assert w.state["primary"] == "db1" and w.state["epoch"] == 1
    assert w.handle("INIT db2", 1001).startswith("DENY")
    assert w.handle("RENEW db1 1", 1010) == "OK 1 1040"
    assert w.handle("RENEW db2 1", 1010).startswith("DENY")          # not the primary
    assert w.handle("RENEW db1 0", 1010).startswith("DENY")          # old epoch


def test_promotion_refused_while_the_old_primary_lease_runs():
    w = W()
    w.handle("RENEW db1 1", 1010)
    r = w.handle(f"PROMOTE db2 {R.totp(SECRET, 1020)}", 1020)
    assert r.startswith("DENY") and "lease" in r and w.state["primary"] == "db1"


def test_promotion_needs_the_owner_code():
    w = W()
    assert w.handle("PROMOTE db2 000000", 2000).startswith("DENY")
    assert w.handle("PROMOTE db2", 2000).startswith("DENY")
    assert w.state["primary"] == "db1"


def test_promotion_after_the_lease_expired_bumps_the_epoch_and_old_primary_is_refused():
    w = W()
    w.handle("RENEW db1 1", 1010)
    code = R.totp(SECRET, 1041)
    assert w.handle(f"PROMOTE db2 {code}", 1041) == "OK 2"
    assert w.state == {**w.state, "primary": "db2", "epoch": 2}
    assert w.handle("RENEW db1 1", 1042).startswith("DENY")          # the old primary cannot get a lease back: it stays read-only
    assert w.handle("RENEW db2 2", 1042).startswith("OK")
    assert w.handle(f"PROMOTE db3 {code}", 1100).startswith("DENY")          # the code was used


def test_promotion_with_owner_confirmed_fencing_before_the_lease_ends():
    w = W()
    w.handle("RENEW db1 1", 1010)
    assert w.handle(f"PROMOTE db2 {R.totp(SECRET, 1011)} FENCED", 1011) == "OK 2"


def test_promote_to_the_current_primary_is_refused():
    w = W()
    assert w.handle(f"PROMOTE db1 {R.totp(SECRET, 2000)}", 2000).startswith("DENY")


def test_witness_state_survives_a_restart():
    w = W()
    w.handle(f"PROMOTE db2 {R.totp(SECRET, 2000)}", 2000)
    w2 = R.Witness(SECRET, lease_s=30, state=w.state)
    assert w2.state["primary"] == "db2" and w2.handle("RENEW db1 1", 2001).startswith("DENY")


def test_witness_rejects_junk():
    w = W()
    for line in ("", "HELLO", "RENEW", "RENEW db1 x", "PROMOTE ../x 123456", "RENEW " + "a" * 200 + " 1"):
        assert w.handle(line, 1100).startswith(("DENY", "ERR"))
    assert w.handle("STATUS", 1100).startswith("STATUS db1 1")


def test_watchdog_fences_before_the_lease_can_expire():
    assert R.FENCE_AFTER_S < R.LEASE_S
    assert R.watchdog_action(True, 0) == "ok"
    assert R.watchdog_action(True, R.FENCE_AFTER_S + 0.1) == "fence"
    assert R.watchdog_action(False, 10**6) == "ok"          # a read-only node has nothing to fence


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
                 "relay_log_recovery              = ON"):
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
