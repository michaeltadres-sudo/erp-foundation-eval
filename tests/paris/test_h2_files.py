"""H2 (D-112, Gemini risk 7) unit tests (pure Python, no Frappe, no database, no network):  python3 -m pytest -q tests/paris/test_h2_files.py
Covers the pure part of the continuous file sync for point-in-time recovery (paris_erp/filesync_logic.py) and the compressed binary-log segments
(paris_erp/binlog_logic.py):
- scanning the site's public/private files, what is new since the last sync (never a file that is still being written), what is already synced;
- a batch = a tar.gz of the new files with its manifest (path, size, mtime, SHA-256), sealed with the owner key + drill key and bound into its own hash chain;
  a changed, swapped, renamed or forged batch is refused; a path that leaves the site's files folders is never written;
- choosing the files of a restore to a chosen moment (only files written before it; the newest version of a path), extracting them checked file by file;
- the files check after a restore (every File row has its bytes, with the right size), and that it is not blind;
- INT-H2: the full backup's files tars (as Frappe makes them: './<site>/public/files/x') are restored at the files' own path, never one folder down or outside;
- retention of batches (only before the full backup that anchors the window);
- binary-log segments compressed with gzip before sealing: smaller, opened and checked exactly as before (old uncompressed segments still open), a gzip bomb and a
  compression the header does not declare are refused; the owner's offline tool opens a folder of compressed segments."""
import gzip
import hashlib
import io
import json
import os
import pathlib
import sys
import tarfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
sys.path.insert(0, str(ROOT / "tests" / "paris"))
from paris_erp import backup_logic as L  # noqa: E402
from paris_erp import binlog_logic as BL  # noqa: E402
from paris_erp import filesync_logic as FL  # noqa: E402
from test_b3_pitr import make_binlog  # noqa: E402

SITE = "frontend"
NS = 1_000_000_000


def _write(root, rel, data, mtime):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    os.utime(p, ns=(mtime * NS, mtime * NS))
    return p


def _site(tmp_path):
    root = tmp_path / "site"
    _write(root, "public/files/logo.png", b"PNG-logo", 1000)
    _write(root, "private/files/receipt-1.jpg", b"\xff\xd8receipt-1", 2000)
    _write(root, "private/files/sub/receipt-2.pdf", b"%PDF receipt-2", 3000)
    _write(root, "private/backups/x.sql.gz", b"not a file of the site", 3000)          # outside public/files and private/files: never synced
    (root / "private" / "files" / "link.jpg").symlink_to(root / "private" / "files" / "receipt-1.jpg")          # a link is never followed
    return root


# ---------------------------------------------------------------------------------------------------------------- scanning and what is new
def test_scan_lists_only_regular_files_of_the_two_files_folders(tmp_path):
    root = _site(tmp_path)
    got = FL.scan(str(root))
    assert [g[0] for g in got] == ["private/files/receipt-1.jpg", "private/files/sub/receipt-2.pdf", "public/files/logo.png"]
    assert got[0][1] == len(b"\xff\xd8receipt-1") and got[0][2] == 2000 * NS


def test_pending_takes_new_and_changed_files_since_the_base_and_skips_files_still_being_written(tmp_path):
    root = _site(tmp_path)
    scanned = FL.scan(str(root))
    now = 5000 * NS
    todo = FL.pending(scanned, set(), since_ns=1500 * NS, now_ns=now)
    assert [t[0] for t in todo] == ["private/files/receipt-1.jpg", "private/files/sub/receipt-2.pdf"]          # logo.png is older than the base: in the full backup
    idx = FL.index_of([[list(t) + ["sha"] for t in todo]])
    assert FL.pending(scanned, idx, since_ns=1500 * NS, now_ns=now) == []                                       # already synced
    _write(root, "private/files/receipt-1.jpg", b"\xff\xd8receipt-1 changed", 4000)
    assert [t[0] for t in FL.pending(FL.scan(str(root)), idx, since_ns=1500 * NS, now_ns=now)] == ["private/files/receipt-1.jpg"]   # a new version is synced again
    _write(root, "private/files/fresh.jpg", b"half written", 4999)
    assert "private/files/fresh.jpg" not in [t[0] for t in FL.pending(FL.scan(str(root)), idx, since_ns=1500 * NS, now_ns=now)]       # 1 s old: next run


def test_safe_rel_refuses_every_path_that_leaves_the_files_folders():
    for bad in ("../x", "/etc/passwd", "private/backups/x", "private/files/../../site_config.json", "public/files/", "private/files//x", "public/files/a\\b",
                "private/files/\x00x", "privatefiles/x", "public/files/./x", ""):
        assert not FL.safe_rel(bad), bad
    for good in ("private/files/a.jpg", "public/files/sub/b.png", "private/files/receipt (1).jpg"):
        assert FL.safe_rel(good), good


def test_rel_of_url_maps_file_urls_like_frappe():
    assert FL.rel_of_url("/private/files/r.jpg") == "private/files/r.jpg"
    assert FL.rel_of_url("/files/logo.png") == "public/files/logo.png"
    assert FL.rel_of_url("https://example.com/x.png") is None
    assert FL.rel_of_url("/private/files/../site_config.json") is None
    assert FL.rel_of_url(None) is None


# ---------------------------------------------------------------------------------------------------------------- a batch: pack, seal, chain, open, extract
def _batch(tmp_path, root, seq, prev, keys, since=1500):
    todo = FL.pending(FL.scan(str(root)), set(), since_ns=since * NS, now_ns=10 ** 6 * NS)
    tgz = tmp_path / f"b{seq}.tgz"
    manifest = FL.pack(str(root), todo, str(tgz))
    sha = L.sha256_file(str(tgz))
    chain = FL.chain_next(prev, seq, sha)
    enc = tmp_path / FL.object_name(SITE, seq)
    enc_sha = L.seal_file(str(tgz), str(enc), [keys[1]], FL.context(SITE, seq, prev, chain, sha, len(manifest)))
    row = {"seq": seq, "prev_chain": prev, "chain": chain, "plain_sha256": sha, "enc_sha256": enc_sha, "files": manifest,
           "first_mtime": min(m[2] for m in manifest) // NS, "last_mtime": -(-max(m[2] for m in manifest) // NS)}
    return row, enc


def test_pack_records_each_file_with_its_checksum_and_the_batch_is_sealed(tmp_path):
    keys = L.generate_keypair()
    root = _site(tmp_path)
    row, enc = _batch(tmp_path, root, 1, FL.GENESIS, keys)
    assert [m[0] for m in row["files"]] == ["private/files/receipt-1.jpg", "private/files/sub/receipt-2.pdf"]
    assert row["files"][0][3] == hashlib.sha256(b"\xff\xd8receipt-1").hexdigest()
    blob = enc.read_bytes()
    assert blob.startswith(L.MAGIC) and b"receipt-1" not in blob and b"PDF" not in blob          # nothing in clear on the location
    assert FL.object_name(SITE, 1) == "paris-files-frontend-000000001.tgz.enc"
    out = tmp_path / "opened.tgz"
    ctx = FL.open_batch(str(enc), str(out), keys[0], row)
    assert ctx["kind"] == "files" and ctx["seq"] == 1 and L.sha256_file(str(out)) == row["plain_sha256"]


def test_object_name_is_never_taken_for_a_full_backup_by_the_backup_retention():
    import re
    name_re = re.compile(r"^paris-[A-Za-z0-9._-]{1,80}-(\d{8})-(\d{6})$")          # backup.NAME_RE (full backups: <name>.enc + <name>.json)
    n = FL.object_name(SITE, 7)
    assert not name_re.match(n[:-4]) and not name_re.match(n)


def test_a_changed_swapped_or_forged_batch_is_refused_and_nothing_is_written(tmp_path):
    keys = L.generate_keypair()
    root = _site(tmp_path)
    row, enc = _batch(tmp_path, root, 1, FL.GENESIS, keys)
    flip = bytearray(enc.read_bytes())
    flip[len(flip) // 2] ^= 1
    (tmp_path / "flip.enc").write_bytes(bytes(flip))
    with pytest.raises(L.IntegrityError):
        FL.open_batch(str(tmp_path / "flip.enc"), str(tmp_path / "o1"), keys[0], row)
    assert not (tmp_path / "o1").exists()
    _write(root, "private/files/receipt-3.jpg", b"\xff\xd8receipt-3", 6000)
    (tmp_path / "two").mkdir()
    row2, enc2 = _batch(tmp_path / "two", root, 2, row["chain"], keys, since=5000)
    with pytest.raises(L.IntegrityError):                       # batch 2 presented as batch 1 (swap)
        FL.open_batch(str(enc2), str(tmp_path / "o2"), keys[0], row)
    (tmp_path / "forged").mkdir()
    forged_root = tmp_path / "forged_site"
    _write(forged_root, "private/files/receipt-1.jpg", b"\xff\xd8 FORGED", 2000)
    _write(forged_root, "private/files/sub/receipt-2.pdf", b"%PDF FORGED", 3000)
    _frow, forged = _batch(tmp_path / "forged", forged_root, 1, FL.GENESIS, keys)          # sealed with the PUBLIC key: anybody can do that
    with pytest.raises(L.IntegrityError):
        FL.open_batch(str(forged), str(tmp_path / "o3"), keys[0], row)
    # a binary log segment is not a batch of files (kind in the MAC-covered header)
    data = make_binlog([(9, 0, ["tabToDo"])])
    (tmp_path / "seg").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    L.seal_file(str(tmp_path / "seg"), str(tmp_path / "seg.enc"), [keys[1]], BL.segment_context(SITE, 1, "x.000001", BL.GENESIS, BL.chain_next(BL.GENESIS, 1, "x.000001", sha), sha))
    with pytest.raises(L.IntegrityError):
        FL.open_batch(str(tmp_path / "seg.enc"), str(tmp_path / "o4"), keys[0], None)


def test_select_takes_files_written_before_the_moment_newest_version_of_each_path():
    rows = [{"seq": 1, "files": [["private/files/a.jpg", 1, 100 * NS, "a1"], ["private/files/b.jpg", 1, 150 * NS, "b1"]]},
            {"seq": 2, "files": [["private/files/a.jpg", 2, 200 * NS, "a2"], ["private/files/c.jpg", 1, 300 * NS, "c1"]]}]
    sel = FL.select(rows, limit_ns=250 * NS)
    assert {k: v[1][3] for k, v in sel.items()} == {"private/files/a.jpg": "a2", "private/files/b.jpg": "b1"}
    assert sel["private/files/a.jpg"][0] == 2
    sel = FL.select(rows, limit_ns=200 * NS)                   # strictly before the moment, as the binary log replay (--stop-datetime)
    assert {k: v[1][3] for k, v in sel.items()} == {"private/files/a.jpg": "a1", "private/files/b.jpg": "b1"}
    assert set(FL.select(rows, limit_ns=None)) == {"private/files/a.jpg", "private/files/b.jpg", "private/files/c.jpg"}       # last point: every synced file
    bad = [{"seq": 3, "files": [["../../site_config.json", 1, 1, "x"]]}]
    assert FL.select(bad, None) == {}


def test_extract_writes_only_the_wanted_files_checked_and_refuses_a_wrong_checksum(tmp_path):
    keys = L.generate_keypair()
    root = _site(tmp_path)
    row, enc = _batch(tmp_path, root, 1, FL.GENESIS, keys)
    out = tmp_path / "opened.tgz"
    FL.open_batch(str(enc), str(out), keys[0], row)
    dest = tmp_path / "restored"
    want = {m[0]: m for m in row["files"] if m[0].endswith(".jpg")}
    got = FL.extract(str(out), want, str(dest))
    assert got == ["private/files/receipt-1.jpg"]
    assert (dest / "private/files/receipt-1.jpg").read_bytes() == b"\xff\xd8receipt-1"
    assert not (dest / "private/files/sub/receipt-2.pdf").exists()
    assert os.stat(dest / "private/files/receipt-1.jpg").st_mtime_ns == 2000 * NS
    wrong = {"private/files/receipt-1.jpg": ["private/files/receipt-1.jpg", 12, 2000 * NS, "0" * 64]}
    with pytest.raises(L.IntegrityError):
        FL.extract(str(out), wrong, str(tmp_path / "r2"))
    assert not (tmp_path / "r2" / "private/files/receipt-1.jpg").exists()


def test_extract_never_writes_outside_the_files_folders_even_from_a_crafted_tar(tmp_path):
    tgz = tmp_path / "evil.tgz"
    with tarfile.open(tgz, "w:gz") as t:
        for name, data in (("../../evil.txt", b"x"), ("private/files/../../../evil2.txt", b"y"), ("private/files/ok.jpg", b"ok")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo("private/files/link.jpg")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    want = {"../../evil.txt": ["../../evil.txt", 1, 1, hashlib.sha256(b"x").hexdigest()],
            "private/files/../../../evil2.txt": ["private/files/../../../evil2.txt", 1, 1, hashlib.sha256(b"y").hexdigest()],
            "private/files/link.jpg": ["private/files/link.jpg", 0, 1, "x"],
            "private/files/ok.jpg": ["private/files/ok.jpg", 2, 1, hashlib.sha256(b"ok").hexdigest()]}
    dest = tmp_path / "d"
    got = FL.extract(str(tgz), want, str(dest))
    assert got == ["private/files/ok.jpg"]
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path.parent / "evil2.txt").exists() and not (dest / "private/files/link.jpg").exists()


def _frappe_files_tar(tmp_path, folder, files, how="gnu"):
    """INT-H2: a files tar made the way Frappe 16.60.2 makes it (frappe/utils/backups.py backup_files: `tar cf <out> ./<site>/<folder>/files`, run in the sites folder:
    the member names start with './<site>/'); how='plain' makes '<site>/<folder>/files/x' names, how='abs' the names of an absolute sites path."""
    import shutil
    import subprocess

    sites = tmp_path / ("sites-" + folder + "-" + how)
    for rel, data in files.items():
        p = sites / SITE / folder / "files" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    out = tmp_path / f"{folder}-{how}.tar"
    if how == "gnu" and shutil.which("tar"):
        subprocess.run(["tar", "-cf", str(out), f"./{SITE}/{folder}/files"], cwd=str(sites), check=True)
        return out
    pre = {"gnu": f"./{SITE}", "plain": SITE, "abs": f"home/frappe/frappe-bench/sites/{SITE}"}[how]
    with tarfile.open(out, "w") as t:
        for rel, data in files.items():
            info = tarfile.TarInfo(f"{pre}/{folder}/files/{rel}")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out


@pytest.mark.parametrize("how", ["gnu", "plain", "abs"])
def test_full_backup_files_tar_is_restored_at_the_files_own_path_not_one_folder_down(tmp_path, how):
    """INT-H2 (paris-integ run 49840846835: 176 of 179 File rows missing after a restore): binlog._extract_files dropped the first two parts of every member name,
    so Frappe's './frontend/public/files/x' was written to <site>/public/public/files/x. Every file of the full backup must come back at <site>/<folder>/files/x."""
    site = tmp_path / ("restored-" + how)
    for folder in ("public", "private"):
        files = {f"{folder}-a.txt": f"{folder} a".encode(), f"sub/{folder}-b.jpg": f"{folder} b".encode()}
        tar = _frappe_files_tar(tmp_path, folder, files, how)
        got = FL.extract_files_tar(str(tar), str(site), folder)
        assert got == sorted(f"{folder}/files/{r}" for r in files)
        for rel, data in files.items():
            assert (site / folder / "files" / rel).read_bytes() == data
        assert not (site / folder / folder).exists()          # never one folder down


def test_full_backup_files_tar_never_writes_outside_its_own_files_folder(tmp_path):
    """INT-H2: the new reading of Frappe's tar keeps B3's rule: no absolute path, no '..', no link, nothing outside <site>/<folder>/files, never the other folder."""
    tar = tmp_path / "evil.tar"
    with tarfile.open(tar, "w") as t:
        for name, data in (("./frontend/public/files/../../../evil.txt", b"x"), ("/abs/frontend/public/files/abs.txt", b"a"), ("./frontend/private/files/other.txt", b"o"),
                           ("./frontend/public/notfiles/x.txt", b"n"), ("./frontend/public/files/ok.txt", b"ok"), ("./frontend/site_config.json", b"{}")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo("./frontend/public/files/link.txt")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    site = tmp_path / "site"
    got = FL.extract_files_tar(str(tar), str(site), "public")
    assert got == ["public/files/ok.txt"]
    left = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file() or p.is_symlink())
    assert left == ["evil.tar", "site/public/files/ok.txt"], left


def test_full_backup_files_tar_creates_no_folder_through_a_symlinked_sub_folder(tmp_path):
    """H2-HARD (review RINT_17DEC, INT-H2 note): the restored site already holds files/inside -> a folder OUTSIDE its files folder. A member under that
    sub-folder (files/inside/deep/more/x.txt) must create no folder and write no file outside; the parent's place is checked BEFORE any folder is made.
    A member in a new, real sub-folder is still written (positive control)."""
    outside = tmp_path / "outside"
    outside.mkdir()
    site = tmp_path / "site"
    (site / "public" / "files").mkdir(parents=True)
    (site / "public" / "files" / "inside").symlink_to(outside, target_is_directory=True)
    tar = _frappe_files_tar(tmp_path, "public", {"inside/deep/more/x.txt": b"x", "inside/y.txt": b"y", "real/sub/ok.txt": b"ok"}, "gnu")
    got = FL.extract_files_tar(str(tar), str(site), "public")
    assert got == ["public/files/real/sub/ok.txt"]
    assert (site / "public" / "files" / "real" / "sub" / "ok.txt").read_bytes() == b"ok"
    assert list(outside.iterdir()) == [], sorted(str(x) for x in outside.rglob("*"))
    assert (site / "public" / "files" / "inside").is_symlink()          # the link itself is left as it was


def test_full_backup_files_tar_never_follows_a_symlinked_folder_even_one_pointing_inside(tmp_path):
    """H2-HARD: a symlinked sub-folder is never walked through, even when it points back inside the files folder (no folder made through it)."""
    site = tmp_path / "site"
    (site / "public" / "files" / "target").mkdir(parents=True)
    (site / "public" / "files" / "alias").symlink_to(site / "public" / "files" / "target", target_is_directory=True)
    tar = _frappe_files_tar(tmp_path, "public", {"alias/new/z.txt": b"z"}, "gnu")
    assert FL.extract_files_tar(str(tar), str(site), "public") == []
    assert list((site / "public" / "files" / "target").iterdir()) == []


def test_missing_finds_file_rows_without_their_bytes_or_with_the_wrong_size(tmp_path):
    root = _site(tmp_path)
    rows = [("F1", "/private/files/receipt-1.jpg", len(b"\xff\xd8receipt-1")), ("F2", "/files/logo.png", 0), ("F3", "/private/files/gone.jpg", 10),
            ("F4", "/files/logo.png", 999), ("F5", "https://example.com/x.png", 5), ("F6", "/private/files/../../site_config.json", 1)]
    assert FL.missing(rows, str(root)) == ["F3", "F4"]
    assert FL.missing(rows[:2], str(tmp_path / "empty")) == ["F1", "F2"]          # not blind: an empty folder misses everything


def test_files_verdict_restore_vs_live():
    assert FL.verdict([], [])[0] == "PASS"
    assert FL.verdict(["F1"], ["F1"])[0] == "WARN"         # missing in the live site too: a live problem, reported on its own
    assert FL.verdict(["F1", "F2"], ["F1"])[0] == "FAIL"    # missing only in the restore: the restore lost it
    assert FL.verdict(["F1"], None)[0] == "FAIL"            # a real disaster: no live copy to compare with


def test_batch_chain_problems_and_retention():
    g = FL.GENESIS
    c1 = FL.chain_next(g, 1, "s1")
    c2 = FL.chain_next(c1, 2, "s2")
    c3 = FL.chain_next(c2, 3, "s3")
    rows = [{"seq": 1, "prev_chain": g, "chain": c1, "plain_sha256": "s1", "last_mtime": 100, "scanned_at": 110},
            {"seq": 2, "prev_chain": c1, "chain": c2, "plain_sha256": "s2", "last_mtime": 200, "scanned_at": 210},
            {"seq": 3, "prev_chain": c2, "chain": c3, "plain_sha256": "s3", "last_mtime": 300, "scanned_at": 310}]
    assert FL.chain_problems(rows) == []
    assert any("missing" in p for p in FL.chain_problems([rows[0], rows[2]]))
    changed = dict(rows[1], plain_sha256="zz")
    assert any("changed" in p for p in FL.chain_problems([rows[0], changed, rows[2]]))
    # only batches older than the window AND written before the anchoring full backup's files were taken may go
    assert FL.prune_seqs(rows, anchor_files_from=250, cutoff=1000) == [1, 2]
    assert FL.prune_seqs(rows, anchor_files_from=250, cutoff=205) == [1]
    assert FL.prune_seqs(rows, anchor_files_from=None, cutoff=1000) == []        # no anchor with a files time: nothing is deleted


# ---------------------------------------------------------------------------------------------------------------- compressed binary-log segments
def _seal_seg(tmp, seq, fname, data, prev, keys, compress):
    plain = tmp / f"plain-{seq}"
    plain.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    chain = BL.chain_next(prev, seq, fname, sha)
    enc = tmp / BL.object_name(SITE, seq, fname)
    if compress:
        BL.seal_segment(str(plain), str(enc), [keys[1]], SITE, seq, fname, prev, chain, sha)
    else:
        L.seal_file(str(plain), str(enc), [keys[1]], BL.segment_context(SITE, seq, fname, prev, chain, sha))
    return {"seq": seq, "binlog_file": fname, "plain_sha256": sha, "prev_chain": prev, "chain": chain}, enc


def test_compressed_segment_is_smaller_opens_to_the_exact_plain_file_and_old_segments_still_open(tmp_path):
    keys = L.generate_keypair()
    data = make_binlog([(i, i, ["tabToDo", "tabGL Entry"]) for i in range(1, 400)], rotate_to="paris-binlog.000002")
    row, enc = _seal_seg(tmp_path, 1, "paris-binlog.000001", data, BL.GENESIS, keys, True)
    assert os.path.getsize(enc) < len(data) // 3
    out = tmp_path / "out"
    ctx = BL.open_segment(str(enc), str(out), keys[0], row)
    assert out.read_bytes() == data and ctx.get("compression") == "gzip"
    (tmp_path / "old").mkdir()
    row0, enc0 = _seal_seg(tmp_path / "old", 1, "paris-binlog.000001", data, BL.GENESIS, keys, False)
    BL.open_segment(str(enc0), str(tmp_path / "out0"), keys[0], row0)
    assert (tmp_path / "out0").read_bytes() == data


def test_compression_not_declared_in_the_header_or_a_gzip_bomb_is_refused(tmp_path):
    keys = L.generate_keypair()
    data = make_binlog([(1, 0, ["tabToDo"])])
    sha = hashlib.sha256(data).hexdigest()
    chain = BL.chain_next(BL.GENESIS, 1, "x.000001", sha)
    row = {"seq": 1, "binlog_file": "x.000001", "plain_sha256": sha, "prev_chain": BL.GENESIS, "chain": chain}
    gz = tmp_path / "p.gz"
    gz.write_bytes(gzip.compress(data))
    L.seal_file(str(gz), str(tmp_path / "a.enc"), [keys[1]], BL.segment_context(SITE, 1, "x.000001", BL.GENESIS, chain, sha))     # gzip, header says plain
    with pytest.raises(L.IntegrityError):
        BL.open_segment(str(tmp_path / "a.enc"), str(tmp_path / "o1"), keys[0], row)
    raw = tmp_path / "raw"
    raw.write_bytes(data)
    L.seal_file(str(raw), str(tmp_path / "b.enc"), [keys[1]], BL.segment_context(SITE, 1, "x.000001", BL.GENESIS, chain, sha, compression="gzip"))   # plain, says gzip
    with pytest.raises(L.IntegrityError):
        BL.open_segment(str(tmp_path / "b.enc"), str(tmp_path / "o2"), keys[0], row)
    bomb = tmp_path / "bomb.gz"
    with gzip.open(bomb, "wb") as fh:
        for _ in range(64):
            fh.write(b"\0" * (1 << 20))
    with pytest.raises(L.IntegrityError):
        BL.gunzip_capped(str(bomb), str(tmp_path / "o3"), cap=8 << 20)
    assert not (tmp_path / "o3").exists()
    ctx = json.loads(BL.segment_context(SITE, 1, "x.000001", BL.GENESIS, chain, sha))
    ctx["compression"] = "zstd"                                                                                   # a compression this code does not know
    L.seal_file(str(raw), str(tmp_path / "c.enc"), [keys[1]], json.dumps(ctx, sort_keys=True).encode())
    with pytest.raises(L.IntegrityError):
        BL.open_segment(str(tmp_path / "c.enc"), str(tmp_path / "o4"), keys[0], row)


def test_offline_tool_opens_a_folder_of_compressed_segments(tmp_path):
    keys = L.generate_keypair()
    src = tmp_path / "src"
    src.mkdir()
    d1 = make_binlog([(9, 0, ["tabToDo"])], rotate_to="paris-binlog.000002")
    d2 = make_binlog([(10, 60, ["tabToDo"])], t0=1_765_000_100, rotate_to="paris-binlog.000003")
    r1, _e1 = _seal_seg(src, 1, "paris-binlog.000001", d1, BL.GENESIS, keys, True)
    _seal_seg(src, 2, "paris-binlog.000002", d2, r1["chain"], keys, True)
    for p in src.glob("plain-*"):
        p.unlink()
    rep = BL.open_chain(str(src), str(tmp_path / "out"), keys[0])
    assert rep["ok"] and rep["files"] == ["paris-binlog.000001", "paris-binlog.000002"]
    assert (tmp_path / "out" / "paris-binlog.000002").read_bytes() == d2
    assert json.dumps(rep)
