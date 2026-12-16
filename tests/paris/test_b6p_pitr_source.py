"""B6 part PITR (RB5 R5-01) unit tests (pure Python, no Frappe, no database):  python3 -m pytest -q tests/paris/test_b6p_pitr_source.py
B4 had pointed B3 (binary log stream + segment shipping) at the standby, so B3 silently copied nothing new while the standby was down or behind. The fix (docs/
PARIS_DATA_PROTECTION.md, "B6 (16 Dec 2026)"): B3 always reads the server the application writes to (the primary); a configured source that is another server is
refused (alert) and the application's server is used; a new check compares the newest SHIPPED transaction (GTID) with the primary's gtid_binlog_pos and alerts after
the B3 lateness rule (15 min); when the source server changes (switch-over), the segment chain continues GTID-based (the new server's binary log from the transaction
right after the last shipped one: no gap, no duplicate) instead of a new chain.
Covered here: GTID state text <-> per-domain state, coverage and equality; the reader's GTID_LIST (start state) and writer server id; where a new source continues
(newest file that starts at or before the shipped point, first transaction after it, a gap, a divergent server); the chain link of a source-change segment (start
position, server and start state are bound into the chain and the sealed header); the chain check and the restore plan across a source change (separate replay runs,
the full backup matched to the right server's file); the lag watch against the primary; the source choice; the owner's offline tool across a source change."""
import pathlib
import struct
import sys
import zlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
from paris_erp import backup_logic as L  # noqa: E402
from paris_erp import binlog_logic as BL  # noqa: E402

SITE = "frontend"
T0 = 1_765_000_000


# ---------------------------------------------------------------------------------------------------------------- a tiny binlog writer with GTID_LIST and server ids
def _ev(ts, typ, body, pos, server_id=1):
    size = 19 + len(body) + 4
    raw = struct.pack("<IBIIIH", ts, typ, server_id, size, pos + size, 0) + body
    return raw + struct.pack("<I", zlib.crc32(raw) & 0xFFFFFFFF)


def _fde_body():
    post = bytes([0] * 1 + [13] + [0] * 16 + [8] + [10] * 4 + [0] * 140)
    return struct.pack("<H", 4) + b"11.8.10-MariaDB-fake".ljust(50, b"\0") + struct.pack("<I", 0) + bytes([19]) + post + bytes([1])


def mk(txns, start=(), writer=1, t0=T0):
    """txns = [(server_id, seq, ts_offset)] in domain 0; start = [(domain, server_id, seq)] = the file's GTID_LIST (state before the file); writer = the server that
    wrote the file (its FDE / GTID_LIST server id). Returns (bytes, {gtid: position of its GTID event})."""
    out = bytearray(BL.MAGIC)
    out += _ev(t0, BL.FDE, _fde_body(), len(out), writer)
    gl = struct.pack("<I", len(start)) + b"".join(struct.pack("<IIQ", d, s, q) for d, s, q in start)
    out += _ev(t0, BL.GTID_LIST, gl, len(out), writer)
    pos = {}
    for sid, seq, off in txns:
        pos[f"0-{sid}-{seq}"] = len(out)
        out += _ev(t0 + off, BL.GTID, struct.pack("<QIB", seq, 0, 0) + b"\0" * 6, len(out), sid)
        out += _ev(t0 + off, BL.XID, struct.pack("<Q", seq + 1000), len(out), sid)
    return bytes(out), pos


# ---------------------------------------------------------------------------------------------------------------- GTID states
def test_gtid_state_text_round_trip_and_per_domain_newest():
    assert BL.gtid_state("") == {} and BL.gtid_state(None) == {}
    assert BL.gtid_state("0-1-5,1-2-7") == {0: (1, 5), 1: (2, 7)}
    # gtid_binlog_state lists one entry per (domain, server): the domain's position is its newest transaction
    assert BL.gtid_state("0-1-5, 0-2-9") == {0: (2, 9)}
    assert BL.state_text({1: (2, 7), 0: (1, 5)}) == "0-1-5,1-2-7"
    for bad in ("x", "0-1", "0-1-5;1-2-3", "-1-1-1"):
        with pytest.raises(ValueError):
            BL.gtid_state(bad)


def test_state_covers_and_same():
    assert BL.state_covers("0-1-9", "0-1-9") and BL.state_covers("0-2-10", "0-1-9")
    assert not BL.state_covers("0-1-8", "0-1-9")
    assert not BL.state_covers("0-1-9", "0-1-9,1-1-1")          # a domain the covering state has never seen
    assert BL.state_covers("0-1-9", "")
    assert BL.state_same("0-1-9", "0-1-9") and not BL.state_same("0-1-9", "0-2-9")          # same number, another server = another transaction


def test_reader_gives_the_start_state_and_the_writer():
    data, _ = mk([(1, 15, 1), (1, 16, 2)], start=[(0, 1, 14)], writer=2)
    p = BL.parse_binlog(data)
    assert p["gtid_list"] == "0-1-14" and p["server_id"] == 2
    assert [t["gtid"] for t in p["txns"]] == ["0-1-15", "0-1-16"]
    assert BL.writer_id(data[:64]) == 2 and BL.writer_id(b"\xfebin") is None and BL.writer_id(b"nope" * 10) is None
    assert BL.end_state(p["gtid_list"], p["txns"]) == "0-1-16"
    assert BL.end_state("0-1-14", []) == "0-1-14"
    # a source-change segment starts inside the file: only the transactions from there on count
    assert BL.end_state("0-1-15", p["txns"], start_pos=p["txns"][1]["pos"]) == "0-1-16"


# ---------------------------------------------------------------------------------------------------------------- where the new source continues
def test_continuation_picks_the_newest_file_that_starts_at_or_before_the_shipped_point():
    starts = [("paris-binlog.000001", ""), ("paris-binlog.000002", "0-1-15"), ("paris-binlog.000003", "0-1-23")]
    assert BL.continuation_start("0-1-17", starts) == 1
    assert BL.continuation_start("0-1-23", starts) == 2
    assert BL.continuation_start("0-1-12", starts) == 0          # after a clone the first file starts with an empty list: it may hold the next one
    assert BL.continuation_start("0-1-12", starts[1:]) is None  # every file starts after the shipped point: the server no longer has what follows
    assert BL.continuation_start("", starts) is None             # nothing known about the shipped point: no continuation (a new chain)
    assert BL.continuation_start("0-1-20", [("paris-binlog.000002", None)]) is None          # unknown start (file gone) never matches


def test_continue_after_finds_the_first_transaction_after_the_shipped_one():
    data, pos = mk([(1, 16, 1), (1, 17, 2), (1, 18, 3), (2, 19, 4)], start=[(0, 1, 15)], writer=2)
    t = BL.parse_binlog(data)["txns"]
    assert BL.continue_after("0-1-17", "0-1-15", t) == {"pos": pos["0-1-18"]}
    assert BL.continue_after("0-1-15", "0-1-15", t) == {"pos": pos["0-1-16"]}          # the file starts exactly at the shipped point
    # the shipped point is the end of this file: nothing new yet, the next file starts there
    assert BL.continue_after("0-2-19", "0-1-15", t) == {"reached": True}
    # the shipped point is later than this file: look in the next one
    assert BL.continue_after("0-2-25", "0-1-15", t) == {"reached": False}


def test_continue_after_refuses_a_gap_and_a_divergent_server():
    data, _ = mk([(1, 20, 1)], start=[(0, 1, 19)])
    t = BL.parse_binlog(data)["txns"]
    r = BL.continue_after("0-1-17", "0-1-19", t)          # 18 and 19 are not on this server's log after the shipped point
    assert "problem" in r
    # a server that never had the shipped transaction 0-1-18 and wrote its own 0-2-18: divergent history, never treated as covered
    data, _ = mk([(1, 17, 1), (2, 18, 2), (2, 19, 3)], start=[(0, 1, 16)], writer=2)
    t = BL.parse_binlog(data)["txns"]
    assert "problem" in BL.continue_after("0-1-18", "0-1-16", t)
    # just after a clone (empty start list) the first transaction must be exactly the next one
    data, pos = mk([(1, 18, 1), (1, 19, 2)], start=[], writer=2)
    t = BL.parse_binlog(data)["txns"]
    assert BL.continue_after("0-1-17", "", t) == {"pos": pos["0-1-18"]}
    assert "problem" in BL.continue_after("0-1-16", "", t)


# ---------------------------------------------------------------------------------------------------------------- the chain link of a source change
def _row(seq, f, prev, sha="a" * 64, sid=1, gs="", ge="", sc=0, sp=None, gap=0, first=T0, last=T0 + 1):
    r = {"seq": seq, "binlog_file": f, "plain_sha256": sha, "prev_chain": prev, "server_id": sid, "gtid_start": gs, "gtid_end": ge, "source_change": sc,
         "start_pos": sp, "gap_before": gap, "first_ts": first, "last_ts": last}
    r["chain"] = BL.chain_next(prev, seq, f, sha, BL.link_extra(r))
    return r


def _chain():
    r1 = _row(1, "paris-binlog.000005", BL.GENESIS, sid=1, gs="0-1-10", ge="0-1-17", first=T0, last=T0 + 10)
    r2 = _row(2, "paris-binlog.000002", r1["chain"], sid=2, gs="0-1-17", ge="0-2-20", sc=1, sp=812, first=T0 + 5, last=T0 + 40)
    r3 = _row(3, "paris-binlog.000003", r2["chain"], sid=2, gs="0-2-20", ge="0-2-22", first=T0 + 40, last=T0 + 60)
    return [r1, r2, r3]


def test_chain_next_is_unchanged_for_ordinary_segments_and_binds_a_source_change():
    assert BL.chain_next("p", 3, "paris-binlog.000003", "s") == BL.chain_next("p", 3, "paris-binlog.000003", "s", None)
    assert BL.link_extra({"source_change": 0, "server_id": 2, "start_pos": 9, "gtid_start": "0-1-1"}) is None
    a = BL.chain_next("p", 3, "f.000001", "s", BL.link_extra({"source_change": 1, "server_id": 2, "start_pos": 812, "gtid_start": "0-1-17"}))
    b = BL.chain_next("p", 3, "f.000001", "s", BL.link_extra({"source_change": 1, "server_id": 2, "start_pos": 4, "gtid_start": "0-1-17"}))
    assert a != b != BL.chain_next("p", 3, "f.000001", "s")


def test_chain_check_accepts_a_continuous_source_change_and_catches_tampering():
    rows = _chain()
    assert BL.chain_problems(rows) == []
    moved = [dict(r) for r in rows]
    moved[1]["start_pos"] = 4                       # replay would repeat transactions already shipped
    assert any("does not recompute" in p for p in BL.chain_problems(moved))
    holey = _chain()
    holey[1]["gtid_start"] = "0-1-15"               # the new source does not start where the old one stopped
    holey[1]["chain"] = BL.chain_next(holey[1]["prev_chain"], 2, holey[1]["binlog_file"], holey[1]["plain_sha256"], BL.link_extra(holey[1]))
    holey[2]["prev_chain"] = holey[1]["chain"]
    holey[2]["chain"] = BL.chain_next(holey[2]["prev_chain"], 3, holey[2]["binlog_file"], holey[2]["plain_sha256"])
    assert any("does not continue" in p for p in BL.chain_problems(holey))


def test_restore_plan_crosses_a_source_change_in_separate_runs_and_matches_the_base_server():
    rows = _chain()
    base = {"name": "b1", "at": T0 + 1, "file": "paris-binlog.000005", "pos": 400, "gtid": "0-1-12", "server_id": 1}
    p = BL.plan_restore(rows, [base])
    assert [r["seq"] for r in p["segments"]] == [1, 2, 3] and p["problem"] is None
    assert p["runs"] == [{"start_pos": 400, "seqs": [1]}, {"start_pos": 812, "seqs": [2, 3]}]
    # a full backup taken on the NEW server whose file has the same name as an older segment of the OLD server is matched to the new server's segment
    r4 = _row(4, "paris-binlog.000004", rows[2]["chain"], sid=2, gs="0-2-22", ge="0-2-24", first=T0 + 60, last=T0 + 70)
    rows4 = rows + [r4, _row(5, "paris-binlog.000005", r4["chain"], sid=2, gs="0-2-24", ge="0-2-30", first=T0 + 70, last=T0 + 90)]
    nb = {"name": "b2", "at": T0 + 75, "file": "paris-binlog.000005", "pos": 300, "gtid": "0-2-25", "server_id": 2}
    p2 = BL.plan_restore(rows4, [base, nb])
    assert [r["seq"] for r in p2["segments"]] == [5] and p2["runs"] == [{"start_pos": 300, "seqs": [5]}]
    # a stop just before a transaction found by sequence (file names repeat across servers)
    p3 = BL.plan_restore(rows4, [base], stop_at={"file": "paris-binlog.000005", "pos": 77, "seq": 5})
    assert [r["seq"] for r in p3["segments"]] == [1, 2, 3, 4, 5] and p3["stop"] == {"file": "paris-binlog.000005", "pos": 77}
    p4 = BL.plan_restore(rows4, [base], stop_at={"file": "paris-binlog.000005", "pos": 77, "seq": 1})
    assert [r["seq"] for r in p4["segments"]] == [1]


def test_restore_plan_stops_at_a_source_change_that_does_not_continue():
    rows = _chain()
    rows[1]["gtid_start"] = "0-1-16"
    rows[1]["chain"] = BL.chain_next(rows[1]["prev_chain"], 2, rows[1]["binlog_file"], rows[1]["plain_sha256"], BL.link_extra(rows[1]))
    base = {"name": "b1", "at": T0 + 1, "file": "paris-binlog.000005", "pos": 400, "gtid": "0-1-12", "server_id": 1}
    with pytest.raises(BL.PlanError):
        BL.plan_restore(rows, [base])
    p = BL.plan_restore(rows, [base], allow_partial=True)
    assert [r["seq"] for r in p["segments"]] == [1] and p["partial"]


def test_old_segments_without_the_new_fields_plan_as_before():
    r1 = {"seq": 1, "binlog_file": "paris-binlog.000005", "plain_sha256": "a" * 64, "prev_chain": BL.GENESIS, "gap_before": 0, "first_ts": T0, "last_ts": T0 + 5}
    r1["chain"] = BL.chain_next(BL.GENESIS, 1, r1["binlog_file"], r1["plain_sha256"])
    r2 = {"seq": 2, "binlog_file": "paris-binlog.000006", "plain_sha256": "b" * 64, "prev_chain": r1["chain"], "gap_before": 0, "first_ts": T0 + 5, "last_ts": T0 + 9}
    r2["chain"] = BL.chain_next(r1["chain"], 2, r2["binlog_file"], r2["plain_sha256"])
    p = BL.plan_restore([r1, r2], [{"name": "b", "at": T0, "file": "paris-binlog.000005", "pos": 4}])
    assert p["runs"] == [{"start_pos": 4, "seqs": [1, 2]}] and BL.chain_problems([r1, r2]) == []


# ---------------------------------------------------------------------------------------------------------------- B3 behind the primary
def test_lag_watch_alerts_only_after_the_lateness_rule_and_clears_when_caught_up():
    obs, since = BL.lag_watch([], "0-1-20", "0-1-20", T0)
    assert obs == [] and since is None                                            # caught up: nothing watched
    obs, since = BL.lag_watch(obs, "0-1-21", "0-1-20", T0)
    assert since == T0 and not BL.is_late(since, T0 + 15 * 60)
    obs, since = BL.lag_watch(obs, "0-1-25", "0-1-20", T0 + 60)
    assert since == T0 and BL.is_late(since, T0 + 15 * 60 + 1)                   # the oldest transaction not shipped is more than 15 min old
    obs, since = BL.lag_watch(obs, "0-1-25", "0-1-21", T0 + 120)                  # 21 shipped: the next oldest unshipped was seen at T0 + 60
    assert since == T0 + 60
    obs, since = BL.lag_watch(obs, "0-1-25", "0-1-25", T0 + 180)
    assert obs == [] and since is None
    # a new primary (other server id) is compared by sequence number in the domain
    obs, since = BL.lag_watch([], "0-2-30", "0-1-29", T0)
    assert since == T0
    obs, since = BL.lag_watch(obs, "0-2-30", "0-2-30", T0 + 5)
    assert since is None
    # the list stays short; the oldest observation is kept
    obs = []
    for i in range(300):
        obs, since = BL.lag_watch(obs, f"0-1-{100 + i}", "0-1-99", T0 + i)
    assert len(obs) <= 60 and since == T0


def test_lag_watch_never_hides_an_unreadable_primary_position():
    with pytest.raises(ValueError):
        BL.lag_watch([], "garbage", "0-1-1", T0)


# ---------------------------------------------------------------------------------------------------------------- which server B3 reads
def test_source_choice_is_always_the_server_the_application_writes_to():
    assert BL.source_choice("", "db", None, 1) == ("db", None)
    assert BL.source_choice("db", "db", None, 1) == ("db", None)
    assert BL.source_choice("db-alias", "db", 1, 1) == ("db-alias", None)          # another name for the SAME server: allowed
    host, prob = BL.source_choice("db2", "db", 2, 1)                               # the standby (R5-01): refused, the application's server is read
    assert host == "db" and "not the server the application writes to" in prob
    host, prob = BL.source_choice("db2", "db", None, 1)                            # cannot be reached: the application's server is read
    assert host == "db" and prob


# ---------------------------------------------------------------------------------------------------------------- sealed header and the offline tool across a source change
def test_sealed_header_binds_the_source_change_and_the_offline_tool_replays_in_runs(tmp_path):
    priv, pub = L.generate_keypair()
    d1, _ = mk([(1, 11, 1), (1, 12, 2)], start=[(0, 1, 10)], writer=1)
    d2, pos2 = mk([(1, 11, 1), (1, 12, 2), (1, 13, 3)], start=[(0, 1, 10)], writer=2)
    d3, _ = mk([(2, 14, 4)], start=[(0, 1, 13)], writer=2)
    src = tmp_path / "segs"
    src.mkdir()
    rows, prev = [], BL.GENESIS
    for seq, (name, data, sc, sp, sid, gs) in enumerate([("paris-binlog.000007", d1, 0, None, 1, "0-1-10"),
                                                         ("paris-binlog.000007", d2, 1, pos2["0-1-13"], 2, "0-1-12"),
                                                         ("paris-binlog.000008", d3, 0, None, 2, "0-1-13")], start=1):
        plain = tmp_path / f"p{seq}"
        plain.write_bytes(data)
        sha = L.sha256_file(str(plain))
        row = {"seq": seq, "binlog_file": name, "plain_sha256": sha, "prev_chain": prev, "source_change": sc, "start_pos": sp, "server_id": sid, "gtid_start": gs}
        row["chain"] = BL.chain_next(prev, seq, name, sha, BL.link_extra(row))
        enc = src / BL.object_name(SITE, seq, name)
        BL.seal_segment(str(plain), str(enc), [pub], SITE, seq, name, prev, row["chain"], sha, source=BL.link_source(row))
        ctx = BL.open_segment(str(enc), str(tmp_path / f"o{seq}"), priv, row)
        assert (ctx.get("source") or None) == BL.link_source(row)
        rows.append(row)
        prev = row["chain"]
    # the record says another start position than the sealed header: refused (swapped / edited record)
    bad = dict(rows[1], start_pos=4)
    with pytest.raises(L.IntegrityError):
        BL.open_segment(str(src / BL.object_name(SITE, 2, rows[1]["binlog_file"])), str(tmp_path / "x"), priv, bad)
    rep = BL.open_chain(str(src), str(tmp_path / "out"), priv)
    assert rep["ok"], rep
    assert rep["runs"] == [{"start_pos": None, "files": ["paris-binlog.000007"]},
                           {"start_pos": pos2["0-1-13"], "files": ["part-2/paris-binlog.000007", "part-2/paris-binlog.000008"]}]
    assert (tmp_path / "out" / "part-2" / "paris-binlog.000007").read_bytes() == d2
