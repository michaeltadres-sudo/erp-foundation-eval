"""B3 / D-104 + D-106 unit tests (pure Python, no Frappe, no database, no network):  python3 -m pytest -q tests/paris/test_b3_pitr.py
Covers the pure part of point-in-time recovery (paris_erp/binlog_logic.py): the MariaDB binary-log reader (structure, CRC32 of every event, transactions with their GTID,
time and tables), segment sealing with the owner key and the hash chain (tamper, swap, rename), shipping order and gap detection (server purged a file, a missing segment,
a chain restart), lateness (15 min), flushing every minute, retention back to the oldest kept full backup, the restore plan (newest usable base, an OLD backup, the last
available point, a gap, a corrupted segment), the replay command (no password on the command line, database rewritten, UTC stop time), the monthly drill minute,
the consistency verdict (restore vs live), and the owner's offline tool that opens a folder of segments."""
import datetime
import hashlib
import json
import os
import pathlib
import random
import struct
import subprocess
import sys
import zlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
from paris_erp import backup_logic as L  # noqa: E402
from paris_erp import binlog_logic as BL  # noqa: E402

SITE = "frontend"


# ---------------------------------------------------------------------------------------------------------------- a tiny binlog writer (MariaDB v4 format, CRC32 on)
def _ev(ts, typ, body, pos, server_id=1, flags=0, crc=True):
    size = 19 + len(body) + (4 if crc else 0)
    head = struct.pack("<IBIIIH", ts, typ, server_id, size, pos + size, flags)
    raw = head + body
    return raw + (struct.pack("<I", zlib.crc32(raw) & 0xFFFFFFFF) if crc else b"")


def _fde_body():
    post = bytes([0] * 1 + [13] + [0] * 16 + [8] + [10] * 4 + [0] * 140)          # type 2 (QUERY) = 13, type 19 (TABLE_MAP) = 8
    return struct.pack("<H", 4) + b"11.8.10-MariaDB-fake".ljust(50, b"\0") + struct.pack("<I", 0) + bytes([19]) + post + bytes([1])


def _gtid(seq, domain=0):
    return struct.pack("<QIB", seq, domain, 0) + b"\0" * 6


def _tmap(db, tbl, table_id=109):
    return table_id.to_bytes(6, "little") + b"\x01\x00" + bytes([len(db)]) + db.encode() + b"\0" + bytes([len(tbl)]) + tbl.encode() + b"\0" + b"\x01\x03"


def make_binlog(txns, t0=1_765_000_000, db="_site_db", rotate_to=None):
    """txns = [(gtid_seq, ts_offset, [table, ...])] -> bytes of a closed binlog file."""
    out = bytearray(b"\xfebin")
    out += _ev(t0, 15, _fde_body(), len(out))
    for seq, off, tables in txns:
        out += _ev(t0 + off, 162, _gtid(seq), len(out))
        for i, t in enumerate(tables):
            out += _ev(t0 + off, 19, _tmap(db, t, 100 + i), len(out))
            out += _ev(t0 + off, 23, (100 + i).to_bytes(6, "little") + b"\x01\x00\x01\x01\xfe" + b"row", len(out))
        out += _ev(t0 + off, 16, struct.pack("<Q", seq + 1000), len(out))
    if rotate_to:
        out += _ev(t0 + (txns[-1][1] if txns else 0), 4, struct.pack("<Q", 4) + rotate_to.encode(), len(out))
    return bytes(out)


# ---------------------------------------------------------------------------------------------------------------- the reader
def test_reader_finds_every_transaction_with_gtid_time_position_and_tables():
    data = make_binlog([(9, 0, ["tabToDo"]), (10, 5, ["tabGL Entry", "tabSales Invoice"])], rotate_to="paris-binlog.000002")
    p = BL.parse_binlog(data)
    assert p["checksum"] is True and p["truncated"] is False and p["end"] == len(data)
    assert [t["gtid"] for t in p["txns"]] == ["0-1-9", "0-1-10"]
    assert p["txns"][1]["ts"] - p["txns"][0]["ts"] == 5
    assert p["txns"][1]["tables"] == ["_site_db.tabGL Entry", "_site_db.tabSales Invoice"]
    assert data[p["txns"][1]["pos"] + 4] == 162          # the position is the GTID event itself: --stop-position there excludes that transaction
    assert p["first_ts"] == 1_765_000_000 and p["last_ts"] == 1_765_000_005


def test_reader_refuses_a_flipped_bit_bad_magic_and_a_cut_file():
    data = bytearray(make_binlog([(9, 0, ["tabToDo"])]))
    bad = bytearray(data)
    bad[len(bad) // 2] ^= 0x01
    with pytest.raises(BL.BinlogError):
        BL.parse_binlog(bytes(bad))
    with pytest.raises(BL.BinlogError):
        BL.parse_binlog(b"\x00bin" + bytes(data[4:]))
    with pytest.raises(BL.BinlogError):
        BL.parse_binlog(bytes(data[:-7]))
    # the open tail of the live stream may end in the middle of an event: allowed only on request, cut at the last whole event
    p = BL.parse_binlog(bytes(data[:-7]), allow_tail=True)
    assert p["truncated"] is True and p["end"] < len(data)


def test_binlog_index_and_names():
    assert BL.binlog_index("paris-binlog.000012") == ("paris-binlog", 12)
    for bad in ("paris-binlog", "../x.000001", "paris-binlog.12", "a/b.000001"):
        with pytest.raises(ValueError):
            BL.binlog_index(bad)
    n = BL.object_name(SITE, 7, "paris-binlog.000012")
    assert n == "paris-binlog-frontend-000000007-paris-binlog.000012.enc"
    assert BL.parse_object_name(n) == (SITE, 7, "paris-binlog.000012")
    assert BL.parse_object_name("paris-frontend-20261212-020000.enc") is None


# ---------------------------------------------------------------------------------------------------------------- sealing, chain, tamper
def _keys():
    priv, pub = L.generate_keypair()
    return priv, pub


def _seal(tmp, seq, fname, data, prev, keys):
    plain = tmp / f"plain-{seq}"
    plain.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    chain = BL.chain_next(prev, seq, fname, sha)
    enc = tmp / BL.object_name(SITE, seq, fname)
    enc_sha = L.seal_file(str(plain), str(enc), [keys[1]], BL.segment_context(SITE, seq, fname, prev, chain, sha))
    return {"seq": seq, "binlog_file": fname, "plain_sha256": sha, "prev_chain": prev, "chain": chain, "enc_sha256": enc_sha, "gap_before": 0,
            "first_ts": BL.parse_binlog(data)["first_ts"], "last_ts": BL.parse_binlog(data)["last_ts"]}, enc


def test_seal_open_roundtrip_and_every_kind_of_tamper_is_refused(tmp_path):
    keys = _keys()
    d1 = make_binlog([(9, 0, ["tabToDo"])], rotate_to="paris-binlog.000002")
    row, enc = _seal(tmp_path, 1, "paris-binlog.000001", d1, BL.GENESIS, keys)
    out = tmp_path / "out"
    BL.open_segment(str(enc), str(out), keys[0], row)
    assert out.read_bytes() == d1
    # one flipped bit in the stored object
    b = bytearray(enc.read_bytes())
    b[len(b) // 2] ^= 1
    (tmp_path / "flip.enc").write_bytes(bytes(b))
    with pytest.raises(L.IntegrityError):
        BL.open_segment(str(tmp_path / "flip.enc"), str(tmp_path / "o2"), keys[0], row)
    assert not (tmp_path / "o2").exists()
    # a genuine segment presented as another one (swap / rename): the sealed context does not match the record
    d2 = make_binlog([(10, 60, ["tabToDo"])], rotate_to="paris-binlog.000003")
    row2, enc2 = _seal(tmp_path, 2, "paris-binlog.000002", d2, row["chain"], keys)
    with pytest.raises(L.IntegrityError):
        BL.open_segment(str(enc2), str(tmp_path / "o3"), keys[0], row)
    # a segment forged with the public key (anyone can seal) but with other content: its plaintext checksum is not the recorded one
    (tmp_path / "forged").mkdir()
    forged_row, forged = _seal(tmp_path / "forged", 1, "paris-binlog.000001", make_binlog([(9, 0, ["tabUser"])]), BL.GENESIS, keys)
    with pytest.raises(L.IntegrityError):
        BL.open_segment(str(forged), str(tmp_path / "o4"), keys[0], row)


def test_chain_problems_find_missing_reordered_and_changed_segments():
    rows, prev = [], BL.GENESIS
    for i in range(1, 6):
        sha = hashlib.sha256(bytes([i])).hexdigest()
        c = BL.chain_next(prev, i, f"paris-binlog.{i:06d}", sha)
        rows.append({"seq": i, "binlog_file": f"paris-binlog.{i:06d}", "plain_sha256": sha, "prev_chain": prev, "chain": c, "gap_before": 0})
        prev = c
    assert BL.chain_problems(rows) == []
    assert any("missing segment 3" in p for p in BL.chain_problems(rows[:2] + rows[3:]))
    swapped = [dict(r) for r in rows]
    swapped[2]["plain_sha256"] = "0" * 64
    assert any("chain" in p for p in BL.chain_problems(swapped))
    filegap = [dict(r) for r in rows]
    filegap[3]["binlog_file"] = "paris-binlog.000009"
    assert BL.chain_problems(filegap)
    restarted = [dict(r) for r in rows]
    restarted[3]["gap_before"] = 1
    assert any("restart" in p for p in BL.chain_problems(restarted))


# ---------------------------------------------------------------------------------------------------------------- shipping order, gaps, flushing, lateness
def test_files_to_ship_only_closed_files_in_order_from_the_base():
    logs = [("paris-binlog.000003", 100), ("paris-binlog.000004", 200), ("paris-binlog.000005", 300), ("paris-binlog.000006", 391)]
    assert BL.files_to_ship(logs, None, None) == ([], [])                                  # no full backup yet: nothing to replay onto, nothing shipped
    assert BL.files_to_ship(logs, None, "paris-binlog.000004") == ([("paris-binlog.000004", 200), ("paris-binlog.000005", 300)], [])
    assert BL.files_to_ship(logs, "paris-binlog.000004", "paris-binlog.000004") == ([("paris-binlog.000005", 300)], [])
    assert BL.files_to_ship(logs, None, "paris-binlog.000006") == ([], [])                 # the base is in the active file: wait
    assert BL.files_to_ship(logs, "paris-binlog.000005", None) == ([], [])


def test_a_file_purged_by_the_server_before_it_was_shipped_is_a_gap():
    logs = [("paris-binlog.000007", 100), ("paris-binlog.000008", 391)]
    todo, gap = BL.files_to_ship(logs, "paris-binlog.000004", None)
    assert gap == ["paris-binlog.000005", "paris-binlog.000006"] and todo == [("paris-binlog.000007", 100)]
    todo, gap = BL.files_to_ship(logs, None, "paris-binlog.000005")
    assert gap == ["paris-binlog.000005", "paris-binlog.000006"]
    todo, gap = BL.files_to_ship([("other-bin.000001", 10), ("other-bin.000002", 10)], "paris-binlog.000004", None)       # renamed / reset log: the chain is broken
    assert gap


def test_flush_every_minute_only_when_there_is_new_data():
    st = BL.flush_state(None, "paris-binlog.000006", 391, 1000)
    assert BL.should_flush(st, "paris-binlog.000006", 391, 1100, 60) is False              # nothing new
    assert BL.should_flush(st, "paris-binlog.000006", 900, 1030, 60) is False              # new data, not a minute yet
    assert BL.should_flush(st, "paris-binlog.000006", 900, 1061, 60) is True
    st2 = BL.flush_state(st, "paris-binlog.000007", 391, 1061)
    assert st2["name"] == "paris-binlog.000007" and st2["since"] == 1061


def test_late_after_15_minutes():
    assert BL.is_late(None, 10_000) is False
    assert BL.is_late(10_000 - 14 * 60, 10_000) is False
    assert BL.is_late(10_000 - 16 * 60, 10_000) is True


# ---------------------------------------------------------------------------------------------------------------- retention
def _rows(n, start_file=1, t0=0, step=3600):
    return [{"seq": i + 1, "binlog_file": f"paris-binlog.{start_file + i:06d}", "first_ts": t0 + i * step, "last_ts": t0 + i * step + 60} for i in range(n)]


def test_retention_keeps_everything_back_to_the_base_that_covers_the_window():
    day = 86400
    now = 40 * day
    rows = _rows(40 * 24, t0=0)                       # one segment an hour for 40 days
    bases = [{"at": d * day, "file": f"paris-binlog.{d * 24 + 1:06d}"} for d in range(0, 40, 7)]     # a weekly full backup
    gone = set(BL.prune_seqs(rows, bases, now, keep_days=14))
    kept = [r for r in rows if r["seq"] not in gone]
    anchor = max((b for b in bases if b["at"] <= now - 14 * day), key=lambda b: b["at"])
    assert kept[0]["binlog_file"] == anchor["file"]                       # the window starts on a full backup: every minute of the last 14 days can be restored
    assert all(r["first_ts"] >= anchor["at"] for r in kept) and gone
    assert BL.prune_seqs(rows, [], now, keep_days=14) == []               # never without a full backup
    assert BL.prune_seqs(rows, [{"at": 39 * day, "file": "paris-binlog.000937"}], now, 14) == []  # only a recent base: keep all (nothing older can be anchored)


# ---------------------------------------------------------------------------------------------------------------- the restore plan
def _chain_rows(files, t0=1000, step=60):
    rows, prev = [], BL.GENESIS
    for i, f in enumerate(files):
        sha = hashlib.sha256(f.encode()).hexdigest()
        c = BL.chain_next(prev, i + 1, f, sha)
        rows.append({"seq": i + 1, "binlog_file": f, "plain_sha256": sha, "prev_chain": prev, "chain": c, "gap_before": 0, "first_ts": t0 + i * step, "last_ts": t0 + i * step + step - 1})
        prev = c
    return rows


FILES = [f"paris-binlog.{i:06d}" for i in range(1, 11)]


def test_plan_uses_the_newest_base_before_the_chosen_time():
    rows = _chain_rows(FILES)
    bases = [{"name": "old", "at": 1000, "file": FILES[0], "pos": 400}, {"name": "new", "at": 1300, "file": FILES[5], "pos": 900}]
    p = BL.plan_restore(rows, bases, target_ts=1450)
    assert p["base"]["name"] == "new" and [r["seq"] for r in p["segments"]] == [6, 7, 8]
    assert p["stop"] == {"datetime": 1450}


def test_plan_restoring_an_old_backup_uses_the_older_base():
    rows = _chain_rows(FILES)
    bases = [{"name": "old", "at": 1000, "file": FILES[0], "pos": 400}, {"name": "new", "at": 1300, "file": FILES[5], "pos": 900}]
    p = BL.plan_restore(rows, bases, target_ts=1100)
    assert p["base"]["name"] == "old" and [r["seq"] for r in p["segments"]] == [1, 2]
    with pytest.raises(BL.PlanError):
        BL.plan_restore(rows, bases, target_ts=900)                        # before the oldest full backup: impossible, said so


def test_plan_to_the_last_available_point_and_beyond_it():
    rows = _chain_rows(FILES)
    bases = [{"name": "b", "at": 1000, "file": FILES[0], "pos": 4}]
    p = BL.plan_restore(rows, bases)
    assert len(p["segments"]) == 10 and p["stop"] is None and p["until_ts"] == rows[-1]["last_ts"]
    with pytest.raises(BL.PlanError) as e:
        BL.plan_restore(rows, bases, target_ts=rows[-1]["last_ts"] + 600)  # later than anything shipped: refused unless the owner accepts the last available point
    assert e.value.until_ts == rows[-1]["last_ts"]
    p = BL.plan_restore(rows, bases, target_ts=rows[-1]["last_ts"] + 600, allow_partial=True)
    assert len(p["segments"]) == 10 and p["partial"]


def test_plan_stops_at_a_missing_or_broken_segment():
    rows = _chain_rows(FILES)
    bases = [{"name": "b", "at": 1000, "file": FILES[0], "pos": 4}]
    holed = rows[:4] + rows[5:]
    with pytest.raises(BL.PlanError) as e:
        BL.plan_restore(holed, bases, target_ts=1500)
    assert "segment 5" in str(e.value) and e.value.until_ts == rows[3]["last_ts"]
    p = BL.plan_restore(holed, bases, target_ts=1500, allow_partial=True)
    assert [r["seq"] for r in p["segments"]] == [1, 2, 3, 4] and p["partial"]
    # a segment that is known bad on every location (download refused) is treated exactly like a missing one
    with pytest.raises(BL.PlanError):
        BL.plan_restore(rows, bases, target_ts=1500, bad_seqs={3})


def test_plan_stop_before_a_chosen_transaction():
    rows = _chain_rows(FILES)
    bases = [{"name": "b", "at": 1000, "file": FILES[0], "pos": 4, "gtid": "0-1-5"}]
    p = BL.plan_restore(rows, bases, stop_at={"file": FILES[2], "pos": 777})
    assert [r["seq"] for r in p["segments"]] == [1, 2, 3] and p["stop"] == {"file": FILES[2], "pos": 777}
    assert BL.gtid_seq("0-1-12") == (0, 12)
    assert BL.base_before_gtid([{"name": "a", "gtid": "0-1-5"}, {"name": "b", "gtid": "0-1-20"}], "0-1-12")["name"] == "a"


def test_locate_gtid_in_parsed_segments():
    d1 = make_binlog([(9, 0, ["tabToDo"]), (10, 1, ["tabToDo"])])
    d2 = make_binlog([(11, 2, ["tabToDo"]), (12, 3, ["tabGL Entry"])])
    parsed = [("paris-binlog.000001", BL.parse_binlog(d1)), ("paris-binlog.000002", BL.parse_binlog(d2))]
    loc = BL.locate_gtid(parsed, "0-1-12")
    assert loc["file"] == "paris-binlog.000002" and d2[loc["pos"] + 4] == 162
    assert BL.locate_gtid(parsed, "0-1-99") is None


# ---------------------------------------------------------------------------------------------------------------- the replay command
def test_replay_argv_rewrites_the_database_uses_utc_and_never_carries_a_password():
    argv, env = BL.replay_argv(["/t/a.000001", "/t/a.000002"], "_live", "_restore1", start_pos=1234, stop={"datetime": 1765500000})
    s = " ".join(argv)
    assert argv[0] == "mariadb-binlog" and "--database=_live" in argv and "--rewrite-db=_live->_restore1" in argv and "--start-position=1234" in argv
    assert "--stop-datetime=2025-12-12 00:40:00" in argv and env["TZ"] == "UTC"
    assert "password" not in s.lower() and "--read-from-remote-server" not in s
    argv, _env = BL.replay_argv(["/t/a.000001"], "_live", "_r", start_pos=4, stop={"file": "a.000001", "pos": 999})
    assert "--stop-position=999" in argv
    with pytest.raises(ValueError):
        BL.replay_argv(["/t/a"], "_live", "_live", 4)                     # never replayed into the live database
    with pytest.raises(ValueError):
        BL.replay_argv(["/t/a"], "_live", "x`; drop", 4)


def test_replay_filter_drops_only_the_gtid_number_lines():
    lines = ["/*M!100001 SET @@session.gtid_domain_id=0*//*!*/;\n", "/*M!100001 SET @@session.gtid_seq_no=9*//*!*/;\n", "BINLOG '\n"]
    assert BL.replay_filter(lines) == [lines[0], lines[2]]
    assert BL.REPLAY_PREFIX.startswith("SET SESSION sql_log_bin=0")


def test_dump_coordinates_are_read_from_the_dump_head():
    head = ("-- CHANGE MASTER TO MASTER_USE_GTID=slave_pos;\n-- CHANGE MASTER TO MASTER_LOG_FILE='paris-binlog.000001', MASTER_LOG_POS=1952403;\n"
            "-- SET GLOBAL gtid_slave_pos='0-1-8';\n")
    assert BL.dump_coords(head) == {"file": "paris-binlog.000001", "pos": 1952403, "gtid": "0-1-8"}
    assert BL.dump_coords("-- no coordinates\n") is None


def test_stream_argv_is_continuous_and_password_free():
    argv = BL.stream_argv("/etc/paris/repl.cnf", "/srv/stream", "paris-binlog.000004")
    assert argv[:2] == ["mariadb-binlog", "--defaults-extra-file=/etc/paris/repl.cnf"]
    assert {"--read-from-remote-server", "--raw", "--stop-never"} <= set(argv) and "--result-file=/srv/stream/" in argv and argv[-1] == "paris-binlog.000004"


# ---------------------------------------------------------------------------------------------------------------- the drill and the consistency verdict
def test_drill_minute_is_a_random_whole_minute_inside_the_last_day_and_covered():
    now = 1_765_500_000
    for seed in range(30):
        t = BL.drill_minute(now, oldest_base=now - 3 * 86400, covered_until=now - 120, rnd=random.Random(seed))
        assert t % 60 == 0 and now - 86400 <= t <= now - 120
    t = BL.drill_minute(now, oldest_base=now - 3600, covered_until=now - 60, rnd=random.Random(1))
    assert now - 3600 < t                                                  # never before the oldest full backup
    assert BL.drill_minute(now, oldest_base=now - 30, covered_until=now, rnd=random.Random(1)) is None
    assert BL.drill_minute(now, oldest_base=None, covered_until=now, rnd=random.Random(1)) is None


def test_verdict_restore_vs_live():
    live = {"trial_balance": {"bad": []}, "bin_vs_sle": {"bad": ["I1|W1"]}, "invoice_outstanding": {"bad": []}, "stock_vs_gl": {"bad": []}}
    restored = {"trial_balance": {"bad": []}, "bin_vs_sle": {"bad": ["I1|W1"]}, "invoice_outstanding": {"bad": ["SINV-1"]}, "stock_vs_gl": {"bad": []}}
    verdict, rows = BL.judge(restored, live)
    by = {r["check"]: r["result"] for r in rows}
    assert verdict == "FAIL" and by["invoice_outstanding"] == "FAIL" and by["bin_vs_sle"] == "WARN" and by["trial_balance"] == "PASS"
    assert BL.judge({"x": {"bad": []}}, None)[0] == "PASS"
    assert BL.judge({"x": {"bad": ["k"]}}, None)[0] == "FAIL"              # no live copy to compare (a real disaster): any problem is a FAIL
    assert BL.judge({"x": {"bad": [], "error": "boom"}}, None)[0] == "FAIL"


def test_docs_presence_rule():
    before = {"ToDo": ["a", "b"]}
    assert BL.presence_problems(before, {"ToDo": ["a", "b", "c"]}, {"ToDo": 0}) == []
    assert BL.presence_problems(before, {"ToDo": ["a"]}, {"ToDo": 0}) == ["ToDo: 1 document(s) created before the restore time are missing (b)"]
    assert BL.presence_problems(before, {"ToDo": ["a", "b"]}, {"ToDo": 2}) == ["ToDo: 2 document(s) created after the restore time are present"]


def test_local_time_to_utc():
    assert BL.to_utc_ts("2026-12-12 10:00:00", "Africa/Cairo") == int(datetime.datetime(2026, 12, 12, 8, 0, tzinfo=datetime.timezone.utc).timestamp())
    assert BL.from_utc_ts(BL.to_utc_ts("2026-07-01 10:00:00", "Africa/Cairo"), "Africa/Cairo") == "2026-07-01 10:00:00"


# ---------------------------------------------------------------------------------------------------------------- the owner's offline tool (a disaster: no server, only his key and a folder of segments)
def test_offline_open_chain_writes_the_logs_and_stops_at_a_gap_or_tamper(tmp_path):
    keys = _keys()
    src = tmp_path / "seg"
    src.mkdir()
    prev, rows = BL.GENESIS, []
    for i in range(1, 5):
        r, _enc = _seal(src, i, f"paris-binlog.{i:06d}", make_binlog([(i, i * 60, ["tabToDo"])], t0=1_765_000_000), prev, keys)
        rows.append(r)
        prev = r["chain"]
    for f in src.glob("plain-*"):
        f.unlink()
    out = tmp_path / "out"
    rep = BL.open_chain(str(src), str(out), keys[0])
    assert rep["ok"] and rep["files"] == [f"paris-binlog.{i:06d}" for i in range(1, 5)]
    assert (out / "paris-binlog.000003").read_bytes() == make_binlog([(3, 180, ["tabToDo"])], t0=1_765_000_000)
    # remove segment 3: the tool stops after 2 and says why
    os.remove(src / BL.object_name(SITE, 3, "paris-binlog.000003"))
    rep = BL.open_chain(str(src), str(tmp_path / "out2"), keys[0])
    assert not rep["ok"] and rep["files"] == ["paris-binlog.000001", "paris-binlog.000002"] and "3" in rep["problem"]
    # flip a bit in segment 2
    p2 = src / BL.object_name(SITE, 2, "paris-binlog.000002")
    b = bytearray(p2.read_bytes())
    b[-40] ^= 1
    p2.write_bytes(bytes(b))
    rep = BL.open_chain(str(src), str(tmp_path / "out3"), keys[0])
    assert not rep["ok"] and rep["files"] == ["paris-binlog.000001"]
    # and the same from the command line (no Frappe needed: python3 -I binlog_logic.py open-chain)
    keyfile = tmp_path / "k.txt"
    keyfile.write_text(L.encode_key(keys[0]))
    r = subprocess.run([sys.executable, "-I", str(ROOT / "apps/paris_erp/paris_erp/binlog_logic.py"), "open-chain", str(src), str(tmp_path / "out4"), str(keyfile)],
                       capture_output=True, text=True, timeout=60)
    rep = json.loads(r.stdout)
    assert r.returncode == 1 and rep["files"] == ["paris-binlog.000001"] and L.encode_key(keys[0]) not in r.stdout + r.stderr


# ---------------------------------------------------------------------------------------------------------------- RB3 F1: retention of full backups vs binlog retention / restore
def _f1_world(keep, now_days=30):
    """A full backup every 6 h and one one-minute segment per minute for `now_days` days; the full-backup retention of one location is applied the way backup.prune does it
    (to_prune_intraday, minus the base that anchors the binlog window), then the segment retention. Returns (rows, bases flagged pruned, survivors, now, kept rows)."""
    day = 86400
    now = now_days * day
    rows = _chain_rows([f"paris-binlog.{i + 1:06d}" for i in range(now_days * 1440)], t0=0, step=60)
    bases, nd = [], []
    for k in range(now_days * 4):
        at = k * 6 * 3600
        name = f"paris-site-b{k:04d}"
        bases.append({"name": name, "at": at, "file": f"paris-binlog.{at // 60 + 1:06d}"})
        nd.append((name, datetime.datetime(2026, 1, 1) + datetime.timedelta(seconds=at)))
    now_dt = datetime.datetime(2026, 1, 1) + datetime.timedelta(seconds=now)
    protect = BL.protected_bases(bases, now, 14)
    gone = set(L.to_prune_intraday(nd, now_dt, *keep, intraday_hours=48)) - protect
    assert gone                                                                    # the retention really deletes intraday backups
    alive = [dict(b, pruned=(b["name"] in gone)) for b in bases]
    survivors = [b for b in alive if not b["pruned"]]
    drop = set(BL.prune_seqs(rows, alive, now, 14))
    kept = [r for r in rows if r["seq"] not in drop]
    return rows, alive, survivors, now, kept


@pytest.mark.parametrize("keep", [(14, 8, 12), (7, 4, 6)])
@pytest.mark.parametrize("days_ago", [3, 5, 13.9])
def test_f1_restore_after_both_retentions_uses_a_base_that_still_exists(keep, days_ago):
    _rows_all, alive, survivors, now, kept = _f1_world(keep)
    target = now - int(days_ago * 86400) - 15 * 60 - 7                          # an odd minute, not on a base
    plan = BL.plan_restore(kept, alive, target_ts=target)                        # must not raise: every minute of the window is restorable
    assert plan["base"]["name"] in {b["name"] for b in survivors}
    assert plan["base"]["at"] <= target and plan["segments"][-1]["last_ts"] >= target


def test_f1_a_deleted_base_is_never_chosen():
    _r, alive, _s, now, kept = _f1_world((14, 8, 12))
    pruned = [b for b in alive if b["pruned"]]
    assert pruned
    p = [b for b in pruned if b["at"] >= now - 12 * 86400][5]                    # inside the 14-day window
    plan = BL.plan_restore(kept, alive, target_ts=p["at"] + 600)                 # a minute right after a deleted base
    assert not plan["base"].get("pruned") and plan["base"]["at"] < p["at"]
    only_last = [dict(b, pruned=True) for b in alive[:-1]] + alive[-1:]
    assert BL.plan_restore(kept, only_last, target_ts=alive[-1]["at"] + 60)["base"]["name"] == alive[-1]["name"]
    with pytest.raises(BL.PlanError):
        BL.plan_restore(kept, [dict(b, pruned=True) for b in alive], target_ts=now - 3600)


def test_f1_protected_base_is_the_newest_surviving_one_before_the_window():
    bases = [{"name": f"n{d}", "at": d * 86400, "file": f"paris-binlog.{d + 1:06d}"} for d in range(0, 30)]
    assert BL.protected_bases(bases, 30 * 86400, 14) == {"n16"}
    assert BL.protected_bases([dict(b, pruned=True) for b in bases], 30 * 86400, 14) == set()
    # RB3r1 n1 (old assertion changed, reason recorded): it expected set() when no base is older than the window yet. That is exactly the start-up gap n1 found: the window's
    # oldest minutes then had no base. Now the OLDEST alive base is protected until a base crosses the cutoff, so nothing in the window loses its base.
    assert BL.protected_bases(bases[20:], 30 * 86400, 14) == {"n20"}


def test_f1_gtid_restore_skips_a_deleted_base():
    bs = [{"name": "a", "gtid": "0-1-10", "at": 1, "file": "x.000001"}, {"name": "b", "gtid": "0-1-50", "at": 2, "file": "x.000002", "pruned": True}]
    assert BL.base_before_gtid(bs, "0-1-90")["name"] == "a"


# ---------------------------------------------------------------------------------------------------------------- RB3r1 n1/n2: start-up edge and the owner's "restorable from"
@pytest.mark.parametrize("keep", [(14, 8, 12), (7, 4, 6)])
@pytest.mark.parametrize("week_shift", [0, 4 * 86400])
def test_rb3r1_n1_every_minute_of_the_window_has_a_base_from_day_one_hourly_retention(keep, week_shift):
    """Hourly retention like the real job (protected base -> intraday prune minus it -> flag -> segment prune), 45 days, random targets in the last 14 days."""
    day = 86400
    rows = _chain_rows([f"paris-binlog.{i + 1:06d}" for i in range(45 * 1440)], t0=0, step=60)
    bases = [{"name": f"b{k:04d}", "at": k * 6 * 3600, "file": f"paris-binlog.{k * 360 + 1:06d}", "pruned": False} for k in range(45 * 4)]
    t0 = datetime.datetime(2026, 1, 1) + datetime.timedelta(seconds=week_shift)
    rnd = random.Random(7)
    dropped, fails = set(), 0
    for hour in range(6 * 24, 45 * 24 + 1):
        now = hour * 3600
        have = [b for b in bases if b["at"] <= now]
        nd = [(b["name"], t0 + datetime.timedelta(seconds=b["at"])) for b in have if not b["pruned"]]
        prot = BL.protected_bases(have, now, 14)
        for n in set(L.to_prune_intraday(nd, t0 + datetime.timedelta(seconds=now), *keep, intraday_hours=48)) - prot:
            next(b for b in bases if b["name"] == n)["pruned"] = True
        dropped |= set(BL.prune_seqs([r for r in rows if r["seq"] not in dropped and r["last_ts"] <= now], have, now, 14))
        if hour % 24 == 0 and now >= 16 * day:
            kept = [r for r in rows if r["seq"] not in dropped and r["last_ts"] <= now]
            for _ in range(20):
                t = now - rnd.randint(60, 14 * day - 60)
                try:
                    BL.plan_restore(kept, have, target_ts=t)
                except BL.PlanError:
                    fails += 1
    assert fails == 0


def test_rb3r1_n2_restorable_from_ignores_deleted_bases():
    bs = [{"name": "a", "at": 10, "file": "x.000001", "pruned": True}, {"name": "b", "at": 20, "file": "x.000002"}, {"name": "c", "at": 30, "file": "x.000003"}]
    assert BL.restorable_from(bs) == 20
    assert BL.restorable_from([dict(b, pruned=True) for b in bs]) is None
    assert BL.restorable_from([]) is None
