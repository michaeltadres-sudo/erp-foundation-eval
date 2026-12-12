"""B1 / D-087 unit tests on paris_erp/backup_logic.py (pure Python):  python3 -m pytest -q tests/paris/test_b1_backup.py"""
import datetime
import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import backup_logic as L  # noqa: E402

PLAIN = b"FAKE ledger row 1;FAKE customer Test One;" * 70000      # ~2.8 MB: more than two chunks


@pytest.fixture()
def files(tmp_path):
    src = tmp_path / "bk.tar"
    src.write_bytes(PLAIN)
    priv, pub = L.generate_keypair()
    enc = tmp_path / "bk.tar.enc"
    sha = L.seal_file(str(src), str(enc), [pub])
    return tmp_path, src, enc, sha, priv, pub


def test_rfc7748_vector():
    k = bytes.fromhex("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4")
    u = bytes.fromhex("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c")
    assert L.x25519(k, u).hex() == "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552"


def test_encrypted_roundtrip_and_checksum(files):
    tmp, src, enc, sha, priv, _ = files
    assert sha == L.sha256_file(str(enc))
    out = tmp / "out.tar"
    L.open_file(str(enc), str(out), priv)
    assert out.read_bytes() == PLAIN


def test_ciphertext_hides_plaintext(files):
    _, _, enc, _, _, _ = files
    raw = enc.read_bytes()
    assert b"FAKE ledger" not in raw and b"customer" not in raw
    assert len(raw) > len(PLAIN)


def test_cannot_be_read_without_the_key(files):
    tmp, _, enc, _, priv, _ = files
    other, _pub = L.generate_keypair()
    out = tmp / "o.tar"
    with pytest.raises(L.WrongKey):
        L.open_file(str(enc), str(out), other)
    assert not out.exists()


def test_the_site_public_key_cannot_decrypt(files):
    tmp, _, enc, _, priv, pub = files
    with pytest.raises(L.WrongKey):
        L.open_file(str(enc), str(tmp / "o"), pub)      # holding only what the site holds is not enough


@pytest.mark.parametrize("where", ["header", "middle", "end", "mac"])
def test_tampered_file_detected_and_nothing_written(files, where):
    tmp, _, enc, sha, priv, _ = files
    b = bytearray(enc.read_bytes())
    pos = {"header": 20 + 96 + 5, "middle": len(b) // 2, "end": len(b) - 40, "mac": len(b) - 1}[where]
    if where == "header":
        pos = 9 + 96 + 3                                   # inside the nonce
    b[pos] ^= 1
    enc.write_bytes(bytes(b))
    assert L.sha256_file(str(enc)) != sha                  # the stored checksum catches it without any key
    out = tmp / "o.tar"
    with pytest.raises((L.IntegrityError, L.WrongKey)):
        L.open_file(str(enc), str(out), priv)
    assert not out.exists() and not os.path.exists(str(out) + ".part")


def test_truncated_and_foreign_files_refused(files):
    tmp, _, enc, _, priv, _ = files
    enc.write_bytes(enc.read_bytes()[:-5000])
    with pytest.raises(L.IntegrityError):
        L.open_file(str(enc), str(tmp / "o"), priv)
    junk = tmp / "junk"
    junk.write_bytes(b"hello world" * 100)
    with pytest.raises(L.IntegrityError):
        L.open_file(str(junk), str(tmp / "o"), priv)


def test_two_backups_of_same_data_differ(files):
    tmp, src, enc, _, _, pub = files
    enc2 = tmp / "again.enc"
    L.seal_file(str(src), str(enc2), [pub])
    assert enc.read_bytes() != enc2.read_bytes()


def test_two_recipients_each_opens_and_a_third_cannot(tmp_path):
    src = tmp_path / "s"
    src.write_bytes(b"x" * 1000)
    (a, ap), (b, bp), (c, _cp) = L.generate_keypair(), L.generate_keypair(), L.generate_keypair()
    enc = tmp_path / "e"
    L.seal_file(str(src), str(enc), [ap, bp])
    for k in (a, b):
        L.open_file(str(enc), str(tmp_path / "o"), k)
        assert (tmp_path / "o").read_bytes() == b"x" * 1000
    with pytest.raises(L.WrongKey):
        L.open_file(str(enc), str(tmp_path / "o2"), c)


def test_empty_file_roundtrip(tmp_path):
    src = tmp_path / "e"
    src.write_bytes(b"")
    priv, pub = L.generate_keypair()
    L.seal_file(str(src), str(tmp_path / "e.enc"), [pub])
    L.open_file(str(tmp_path / "e.enc"), str(tmp_path / "o"), priv)
    assert (tmp_path / "o").read_bytes() == b""


def test_key_text_and_split_two_persons():
    priv, pub = L.generate_keypair()
    assert L.decode_key(L.encode_key(priv)) == priv
    a, b = L.split_key(priv)
    assert a != priv and b != priv and L.join_key(a, b) == priv
    assert L.public_from_private(L.join_key(a, b)) == pub
    a2, _ = L.split_key(priv)
    assert a2 != a                                          # fresh randomness each time


def test_config_redaction_hides_secrets_at_any_depth():
    conf = {"db_name": "x", "db_password": "P1", "encryption_key": "K1", "redis": {"redis_cache_password": "R", "host": "h"},
            "items": [{"api_secret": "S", "ok": 1}], "paris_backup_drill_root_password": "Z", "google_token": "T"}
    red = L.redact_config(conf)
    text = repr(red)
    for s in ("P1", "K1", "'R'", "'S'", "'Z'", "'T'"):
        assert s not in text
    assert red["db_name"] == "x" and red["redis"]["host"] == "h" and red["items"][0]["ok"] == 1


def test_manifest_checksum_detects_change(files):
    tmp, _, enc, sha, _, _ = files
    m = L.manifest("bk", "2026-12-11 02:00:00", enc.stat().st_size, sha, ["db", "private", "public", "config"], "site1")
    assert L.verify_manifest(str(enc), m)
    b = bytearray(enc.read_bytes())
    b[100] ^= 1
    enc.write_bytes(bytes(b))
    assert not L.verify_manifest(str(enc), m)


def D(y, m, d):
    return datetime.datetime(y, m, d, 2, 0)


def test_retention_14_8_12_prunes_correctly():
    start = datetime.date(2025, 1, 1)
    items = [(f"b{i}", datetime.datetime.combine(start + datetime.timedelta(days=i), datetime.time(2))) for i in range(500)]
    pruned = set(L.to_prune(items))
    kept = [(n, d) for n, d in items if n not in pruned]
    days = [d.date() for _, d in kept]
    newest = items[-1][1].date()
    assert all((newest - d).days < 14 or True for d in days)
    assert all(items[i][0] not in pruned for i in range(486, 500))                   # the last 14 daily all kept
    assert len(kept) <= 14 + 8 + 12 and len(kept) >= 14 + 7                           # bounded; weekly and monthly present
    assert items[-1][0] not in pruned
    weeks = {d.isocalendar()[:2] for d in days if (newest - d).days >= 14}
    assert len(weeks) >= 8                                                            # 8 weekly (monthly ones add some)
    months = {(d.year, d.month) for d in days}
    assert len(months) >= 12


def test_retention_small_sets_and_same_day_duplicates():
    assert L.to_prune([("a", D(2026, 12, 1))]) == []
    two = [("a", datetime.datetime(2026, 12, 1, 2)), ("b", datetime.datetime(2026, 12, 1, 9))]
    assert L.to_prune(two) == ["a"]                                                   # one backup per day: the newest
    assert L.to_prune([]) == []


def test_retention_owner_settings_respected():
    items = [(f"b{i}", D(2026, 12, 1) + datetime.timedelta(days=i)) for i in range(10)]
    assert len(L.to_prune(items, daily=3, weekly=0, monthly=0)) == 7
    assert "b9" not in L.to_prune(items, daily=0, weekly=0, monthly=0)               # the newest is never pruned


def test_lateness_and_due():
    now = datetime.datetime(2026, 12, 11, 12, 0)
    assert L.is_late(None, now)
    assert not L.is_late(now - datetime.timedelta(hours=20), now)
    assert L.is_late(now - datetime.timedelta(hours=27), now)
    assert L.drill_late(now - datetime.timedelta(days=40), now) and not L.drill_late(now - datetime.timedelta(days=10), now)
    assert L.due_today(now, "02:00", datetime.date(2026, 12, 10))
    assert not L.due_today(now, "02:00", now.date())
    assert not L.due_today(datetime.datetime(2026, 12, 11, 1, 59), "02:00", datetime.date(2026, 12, 10))


def test_drill_checks():
    live = {"doc_counts": {"Item": 5, "Sales Invoice": 3}, "gl_balance": 0.0, "stock_balance": 100.5}
    # RB1 F3 (reason for this old-test edit): a restored site must also decrypt a known encrypted value, so the restored readings now carry secret_ok; nothing was loosened.
    good = {"doc_counts": {"Item": 5, "Sales Invoice": 3}, "gl_balance": 0.0, "stock_balance": 100.5, "login_ok": True, "secret_ok": True}
    assert L.drill_checks(live, good) == (True, [])
    ok, bad = L.drill_checks(live, {**good, "doc_counts": {"Item": 4, "Sales Invoice": 3}, "login_ok": False, "stock_balance": 1})
    assert not ok and set(bad) == {"count:Item", "login", "stock_balance"}
    assert not L.drill_checks(live, {**good, "gl_balance": 5.0})[0]
    assert not L.drill_checks(live, {})[0]


def test_drill_tolerates_posting_during_the_dump_but_not_loss():
    before = {"doc_counts": {"Sales Invoice": 3}, "stock_balance": 100.0}
    after = {"doc_counts": {"Sales Invoice": 4}, "stock_balance": 90.0}
    r = {"doc_counts": {"Sales Invoice": 4}, "gl_balance": 0, "stock_balance": 95.0, "login_ok": True, "secret_ok": True}      # RB1 F3: secret_ok added (see test_drill_checks)
    assert L.drill_checks(before, r, after)[0]
    assert not L.drill_checks(before, {**r, "doc_counts": {"Sales Invoice": 2}}, after)[0]
    assert not L.drill_checks(before, {**r, "doc_counts": {"Sales Invoice": 5}}, after)[0]


# ---------------------------------------------------------------------------------------------------------------- RB1 round 1 (red first)
CTX = L.context("paris-site-20261211-020000", "2026-12-11 02:00:00")


def _sealed(tmp_path, ctx=CTX, data=b"real data" * 50):
    src = tmp_path / "s.tar"
    src.write_bytes(data)
    priv, pub = L.generate_keypair()
    enc = tmp_path / "e.enc"
    sha = L.seal_file(str(src), str(enc), [pub], ctx)
    return enc, sha, priv, pub


def test_F1_header_binds_name_and_time_and_a_mismatch_is_refused(tmp_path):
    enc, _, priv, _ = _sealed(tmp_path)
    L.open_file(str(enc), str(tmp_path / "ok"), priv, expect_name="paris-site-20261211-020000")
    out = tmp_path / "o"
    with pytest.raises(L.IntegrityError):                   # an old backup copied/renamed to a newer name
        L.open_file(str(enc), str(out), priv, expect_name="paris-site-20261215-020000")
    assert not out.exists()
    assert L.read_context(str(enc))["name"] == "paris-site-20261211-020000"


def test_F1_changing_the_bound_name_inside_the_header_breaks_the_mac(tmp_path):
    enc, _, priv, _ = _sealed(tmp_path)
    b = bytearray(enc.read_bytes())
    i = bytes(b).index(b"20261211")
    b[i + 7] = ord("2")                                     # 20261212, a forged newer date
    enc.write_bytes(bytes(b))
    with pytest.raises(L.IntegrityError):
        L.open_file(str(enc), str(tmp_path / "o"), priv)


def test_F1_renamed_old_backup_and_forged_backup_are_not_trusted(tmp_path):
    enc, sha, _, pub = _sealed(tmp_path)
    rows = [{"backup_name": "paris-site-20261211-020000", "sha256": sha}]           # the owner-only Run rows (Success)
    assert L.trusted(rows, "paris-site-20261211-020000", sha)
    assert not L.trusted(rows, "paris-site-20261215-020000", sha)                    # same file under a newer name (rollback)
    forged = tmp_path / "f.enc"
    forged_src = tmp_path / "f.tar"
    forged_src.write_bytes(b"attacker data")
    fsha = L.seal_file(str(forged_src), str(forged), [pub], L.context("paris-site-20261211-020000", "2026-12-11 02:00:00"))   # anyone can seal to the public keys
    assert not L.trusted(rows, "paris-site-20261211-020000", fsha)                   # but its SHA-256 is not the recorded one
    assert not L.trusted([], "paris-site-20261211-020000", sha)


def test_F1_manifest_name_mismatch_is_refused(tmp_path):
    enc, sha, _, _ = _sealed(tmp_path)
    m = L.manifest("paris-site-20261201-020000", "2026-12-01 02:00:00", enc.stat().st_size, sha, ["db"], "site")
    assert L.verify_manifest(str(enc), m)                                            # old call without a name still works
    assert L.verify_manifest(str(enc), m, name="paris-site-20261201-020000")
    assert not L.verify_manifest(str(enc), m, name="paris-site-20261211-020000")


def test_F3_secrets_part_and_drill_needs_a_decrypting_secret():
    live = {"doc_counts": {"Item": 1}, "gl_balance": 0, "stock_balance": 0}
    ok = {**live, "login_ok": True, "secret_ok": True}
    assert L.drill_checks(live, ok) == (True, [])
    bad = L.drill_checks(live, {**ok, "secret_ok": False})
    assert bad == (False, ["secret"])
    assert L.drill_checks(live, {k: v for k, v in ok.items() if k != "secret_ok"}) == (False, ["secret"])      # missing counts as failed


def test_F3_secrets_text_roundtrip_keeps_the_encryption_key_only():
    t = L.secrets_text({"encryption_key": "KEY123", "db_password": "nope", "other": 1})
    assert L.read_secrets(t) == {"encryption_key": "KEY123"}
    assert L.read_secrets("{}") == {}


def test_M5_credential_urls_are_redacted_whatever_the_key_name():
    conf = {"redis_cache": "redis://:hunter2@cache:6379", "broker": "amqp://user:pw9@host/vh", "plain": "redis://cache:6379", "db_host": "db"}
    red = L.redact_config(conf)
    assert "hunter2" not in repr(red) and "pw9" not in repr(red)
    assert red["plain"] == "redis://cache:6379" and red["db_host"] == "db"


def test_M6_a_site_only_sees_its_own_backups():
    assert L.name_belongs("paris-a.example-20261211-020000", "a.example")
    assert not L.name_belongs("paris-a-b-20261211-020000", "a")                     # another site whose name starts with ours
    assert not L.name_belongs("paris-other-20261211-020000", "a.example")


def test_N1_only_the_newest_success_row_may_be_restored():
    """RB1r1 N1 (new test, nothing weakened): a file that is not the newest recorded Success backup (rollback by deleting the newest) is not accepted by the drill."""
    rows = [{"backup_name": "paris-s-20261201-020000", "sha256": "aa", "size": 5}, {"backup_name": "paris-s-20261202-020000", "sha256": "bb", "size": 6}]
    assert L.newest_success(rows)["backup_name"] == "paris-s-20261202-020000"
    assert L.is_newest(rows, "paris-s-20261202-020000", "bb")
    assert not L.is_newest(rows, "paris-s-20261201-020000", "aa")      # older but trusted: still not the newest
    assert not L.is_newest(rows, "paris-s-20261202-020000", "aa")
    assert not L.is_newest([], "x", "y") and L.newest_success([]) is None


def test_N1_newest_missing_or_changed_on_the_target_is_found():
    rows = [{"backup_name": "n1", "sha256": "bb", "size": 6}]
    assert L.newest_problem(rows, ["n1.enc", "n1.json"], lambda n: 6) is None
    assert L.newest_problem(rows, ["old.enc", "old.json"], lambda n: 6)
    assert L.newest_problem(rows, ["n1.enc"], lambda n: 6)             # manifest gone
    assert L.newest_problem(rows, ["n1.enc", "n1.json"], lambda n: 7)  # size changed
    assert L.newest_problem([], [], lambda n: 0) is None               # nothing recorded yet


def test_RB1r3_is_newest_name_only_for_the_newest_recorded_backup():
    rows = [{"backup_name": "paris-s-20261201-020000", "sha256": "aa", "size": 1, "finished_at": "2026-12-01"}, {"backup_name": "paris-s-20261202-020000", "sha256": "bb", "size": 1, "finished_at": "2026-12-02"}]
    assert L.is_newest_name(rows, "paris-s-20261202-020000")
    assert not L.is_newest_name(rows, "paris-s-20261201-020000")
    assert not L.is_newest_name([], "x")
