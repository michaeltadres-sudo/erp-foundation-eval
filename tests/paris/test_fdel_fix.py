"""FDEL-FIX (D-124, Michael 18 Dec 2026: options A + C) unit tests (pure Python, no Frappe, no database, no network):
    python3 -m pytest -q tests/paris/test_fdel_fix.py
A) the File controller override is registered in hooks.py (Company and Customize Form keep theirs), it runs every PARIS File guard BEFORE Frappe's
   File.on_trash, the doc_events guards stay; the source of Frappe 16.60.2 File.on_trash is pinned (body hash + signature): a Frappe upgrade that changes it
   fails here and in the runtime check (re-check FDEL on that upgrade).
C) the daily missing-files check (fake File rows, temp folders): lists the missing, skips the present, never touches a byte; once a day per finding; the
   owner's restore: owner + step-up only, never over an existing file (or a link), only bytes that match the File row, only inside the files folders, from
   a real sealed file batch (H2) or a full backup's files tar; logged (static check of the endpoint; the runtime suite proves the rows)."""
import ast
import hashlib
import io
import os
import pathlib
import sys
import tarfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(ROOT / "tests" / "paris"))
from paris_erp import backup_logic as L  # noqa: E402
from paris_erp import file_guard_logic as G  # noqa: E402
from paris_erp import filesync_logic as FL  # noqa: E402

NS = 1_000_000_000
SRC = (APP / "paris_erp" / "file_guard.py").read_text(encoding="utf-8")


def _hooks():
    import importlib

    import paris_erp.hooks as H
    return importlib.reload(H)


# ================================================================================================================================ A: registration
def test_file_override_is_registered_and_company_and_customize_form_are_kept():
    H = _hooks()
    assert H.override_doctype_class["File"] == G.OVERRIDE_PATH == "paris_erp.file_guard.PARISFile"
    assert H.override_doctype_class["Company"] == "paris_erp.overrides.PARISCompany"
    assert H.override_doctype_class["Customize Form"] == "paris_erp.overrides.PARISCustomizeForm"


def test_the_doc_event_file_guards_are_kept():
    H = _hooks()
    on_trash = H.doc_events["File"]["on_trash"]
    for g in G.NAMED_GUARDS + ("paris_erp.transfer_suggest.guard_file",):
        assert g in on_trash, g


def test_every_required_guard_runs_first_whatever_hooks_say():
    H = _hooks()
    order = G.guard_order(H.doc_events["File"]["on_trash"])
    assert set(G.REQUIRED_GUARDS) <= set(order)
    assert set(G.NAMED_GUARDS) == {"paris_erp.bank_rec.guard_file", "paris_erp.expenses.guard_file", "paris_erp.season_pack.guard_file",
                                   "paris_erp.shortage_claim.guard_file", "paris_erp.damaged.guard_file", "paris_erp.obligations.guard_file",
                                   "paris_erp.statements.guard_file"}
    # a guard dropped from hooks.py still runs; another app's hook is not run early; no guard twice; hooks order first
    assert G.guard_order(["other_app.x", "paris_erp.statements.guard_file"]) [0] == "paris_erp.statements.guard_file"
    assert "other_app.x" not in G.guard_order(["other_app.x"])
    assert set(G.guard_order([])) == set(G.REQUIRED_GUARDS)
    assert len(G.guard_order(list(G.REQUIRED_GUARDS) * 2)) == len(G.REQUIRED_GUARDS)
    assert G.guard_order("paris_erp.new_feature.guard_file")[0] == "paris_erp.new_feature.guard_file"


def test_paris_file_on_trash_runs_the_guards_before_frappes_on_trash():
    tree = ast.parse(SRC)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "PARISFile")
    assert [b.id if isinstance(b, ast.Name) else None for b in cls.bases] == ["File"]
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "on_trash")
    calls = [s.value for s in fn.body if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call)]
    names = [ast.unparse(c.func) for c in calls]
    assert names == ["run_paris_guards", "super().on_trash"], names
    assert "from frappe.core.doctype.file.file import File" in SRC


def test_the_hooks_daily_check_is_scheduled():
    H = _hooks()
    daily = [k for k, v in H.scheduler_events["cron"].items() if "paris_erp.file_guard.scheduled" in v]
    assert len(daily) == 1
    minute, hour, dom, month, dow = daily[0].split()
    assert minute.isdigit() and hour.isdigit() and (dom, month, dow) == ("*", "*", "*")


# ================================================================================================================================ A: the pinned Frappe controller
def test_frappe_16_60_2_file_on_trash_is_pinned_and_queues_the_disk_delete():
    assert G.source_hash(G.FRAPPE_ON_TRASH_SOURCE) == G.FRAPPE_ON_TRASH_SHA256 == "27b214cd79b5f5367f773b631f18c0804eafa50979009545c35086c907420d55"
    assert G.QUEUE_LINE in G.FRAPPE_ON_TRASH_SOURCE          # why the PARIS guards must run before it
    assert G.pinned_problems(G.FRAPPE_ON_TRASH_SOURCE, "(self)") == []


def test_a_changed_frappe_on_trash_fails_with_the_re_check_fdel_message():
    moved = G.FRAPPE_ON_TRASH_SOURCE.replace("\t\tself.validate_protected_file()\n", "") + "\t\tself.validate_protected_file()\n"
    for src, sig in ((moved, "(self)"), (G.FRAPPE_ON_TRASH_SOURCE, "(self, force=False)"), ("", "(self)")):
        p = G.pinned_problems(src, sig)
        assert p and p[0] == G.UPGRADE_MESSAGE and "re-check FDEL" in p[0] and "Frappe upgrade" in p[0]
    # one more level of indentation (a method read out of a deeper block) does not change the hash
    assert G.source_hash("".join("\t" + ln for ln in G.FRAPPE_ON_TRASH_SOURCE.splitlines(True))) == G.FRAPPE_ON_TRASH_SHA256


@pytest.mark.skipif(not os.environ.get("FRAPPE_SRC"), reason="set FRAPPE_SRC to a frappe checkout to compare with its file.py")
def test_pinned_source_equals_a_frappe_checkout():
    import inspect

    lines = (pathlib.Path(os.environ["FRAPPE_SRC"]) / "frappe" / "core" / "doctype" / "file" / "file.py").read_text().splitlines(True)
    start = next(i for i, ln in enumerate(lines) if ln.startswith("\tdef on_trash(self):"))
    assert G.source_hash("".join(inspect.getblock(lines[start:]))) == G.FRAPPE_ON_TRASH_SHA256


# ================================================================================================================================ C: the daily check
def _write(root, rel, data):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _snapshot(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        for n in fn + dn:
            p = os.path.join(dp, n)
            st = os.lstat(p)
            out[p] = (st.st_size, st.st_mtime_ns, st.st_mode, hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.isfile(p) and not os.path.islink(p) else None)
    return out


def test_daily_check_lists_the_missing_skips_the_present_and_touches_nothing(tmp_path):
    root = tmp_path / "site"
    _write(root, "private/files/kept.pdf", b"kept bytes")
    _write(root, "public/files/logo.png", b"logo")
    _write(root, "private/files/short.jpg", b"12")
    (root / "private" / "files" / "link.jpg").symlink_to(root / "private" / "files" / "kept.pdf")
    rows = [("F-KEPT", "/private/files/kept.pdf", 10), ("F-LOGO", "/files/logo.png", 0), ("F-GONE", "/private/files/gone.pdf", 7),
            ("F-SIZE", "/private/files/short.jpg", 99), ("F-LINK", "/private/files/link.jpg", 10), ("F-WEB", "https://example.com/x.png", 1),
            ("F-ESC", "/private/files/../site_config.json", 1)]
    before = _snapshot(root)
    got = G.missing_files(rows, str(root))
    assert got == ["F-GONE", "F-SIZE", "F-LINK"]          # a link is never taken for the bytes; a wrong size is missing too
    assert _snapshot(root) == before                       # nothing written, moved or deleted
    assert G.site_files(rows) == rows[:5]


def test_daily_check_is_once_a_day_per_finding():
    k = G.dedupe_key("2026-12-18", ["b", "a"])
    assert k == G.dedupe_key("2026-12-18", ["a", "b", "a"]) and k.startswith("FDEL-C:2026-12-18:") and len(k) <= 140
    assert k != G.dedupe_key("2026-12-19", ["a", "b"])
    assert k != G.dedupe_key("2026-12-18", ["a", "b", "c"])
    t = G.alert_text("2026-12-18", ["F1"], 50)
    assert "1 file(s) of 50" in t and "Nothing was changed" in t and "owner" in t


# ================================================================================================================================ C: the owner's restore
def test_restore_gate_owner_with_step_up_only():
    assert G.restore_gate(True, "cookie", False) == (True, None)
    assert G.restore_gate(True, "bench", True) == (True, None)
    assert G.restore_gate(True, "cookie", True) == (False, "STEP_UP_REQUIRED")
    for auth in ("token", "basic", "oauth", "job", "guest"):
        assert G.restore_gate(True, auth, False) == (False, "ACCESS_OWNER_ONLY")
    for auth in ("cookie", "bench", "token"):
        assert G.restore_gate(False, auth, False) == (False, "ACCESS_OWNER_ONLY")


def _md5(b):
    return hashlib.md5(b).hexdigest()


def test_restore_writes_the_missing_file_only_when_its_bytes_match(tmp_path):
    root = tmp_path / "site"
    (root / "private" / "files").mkdir(parents=True)
    good = _write(tmp_path / "bk", "copy.pdf", b"the receipt")
    out = G.place_new(str(root), "private/files/sub/receipt.pdf", str(good), 11, _md5(b"the receipt"))
    p = root / "private" / "files" / "sub" / "receipt.pdf"
    assert p.read_bytes() == b"the receipt" and out == {"rel": "private/files/sub/receipt.pdf", "size": 11, "md5": _md5(b"the receipt")}
    assert oct(p.stat().st_mode & 0o777) == "0o640"
    assert not [n for n in os.listdir(p.parent) if n.startswith(".fdelfix-")]          # no part file left
    for size, md5 in ((11, _md5(b"other")), (12, _md5(b"the receipt")), (0, "")):
        with pytest.raises(G.RestoreRefused) as e:
            G.place_new(str(root), "private/files/x.pdf", str(good), size, md5)
        assert e.value.code == "MISMATCH"
        assert not (root / "private" / "files" / "x.pdf").exists()


def test_restore_never_overwrites_an_existing_file_or_link(tmp_path):
    root = tmp_path / "site"
    cur = _write(root, "private/files/r.pdf", b"current bytes")
    good = _write(tmp_path / "bk", "copy.pdf", b"backup bytes")
    with pytest.raises(G.RestoreRefused) as e:
        G.place_new(str(root), "private/files/r.pdf", str(good), 12, _md5(b"backup bytes"))
    assert e.value.code == "FILE_PRESENT" and cur.read_bytes() == b"current bytes"
    (root / "private" / "files" / "dangling.pdf").symlink_to(tmp_path / "nowhere")
    with pytest.raises(G.RestoreRefused) as e:
        G.place_new(str(root), "private/files/dangling.pdf", str(good), 12, _md5(b"backup bytes"))
    assert e.value.code == "FILE_PRESENT" and not (tmp_path / "nowhere").exists()


def test_restore_stays_inside_the_files_folders(tmp_path):
    root = tmp_path / "site"
    (root / "private" / "files").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "private" / "files" / "esc").symlink_to(outside)
    good = _write(tmp_path / "bk", "copy.pdf", b"bytes")
    for rel in ("private/files/../site_config.json", "private/backups/x.pdf", "/etc/x", "private/files/esc/x.pdf", "public/x.pdf"):
        with pytest.raises(G.RestoreRefused) as e:
            G.place_new(str(root), rel, str(good), 5, _md5(b"bytes"))
        assert e.value.code == "UNSAFE_PATH", rel
    assert os.listdir(outside) == [] and not (root / "site_config.json").exists()


def test_restore_from_a_real_sealed_file_batch_and_a_tampered_batch_is_refused(tmp_path):
    from test_h2_files import _batch, _site

    keys = L.generate_keypair()
    site = _site(tmp_path)
    row, enc = _batch(tmp_path, site, 1, FL.GENESIS, keys)
    got = G.batch_entry([row], "private/files/receipt-1.jpg")
    assert got and got[0] == 1
    work = tmp_path / "w"
    work.mkdir()
    p = G.from_batch(str(enc), row, keys[0], "private/files/receipt-1.jpg", got[1], str(work))
    assert open(p, "rb").read() == b"\xff\xd8receipt-1"
    live = tmp_path / "live"
    (live / "private" / "files").mkdir(parents=True)
    G.place_new(str(live), "private/files/receipt-1.jpg", p, len(b"\xff\xd8receipt-1"), _md5(b"\xff\xd8receipt-1"))
    assert (live / "private" / "files" / "receipt-1.jpg").read_bytes() == b"\xff\xd8receipt-1"
    bad = bytearray(enc.read_bytes())
    bad[-5] ^= 1
    (tmp_path / "bad.enc").write_bytes(bytes(bad))
    with pytest.raises(Exception):
        G.from_batch(str(tmp_path / "bad.enc"), row, keys[0], "private/files/receipt-1.jpg", got[1], str(work))
    assert G.batch_entry([row], "private/files/not-there.jpg") is None


def test_restore_from_a_full_backups_files_tar(tmp_path):
    tar = tmp_path / "private.tar"
    with tarfile.open(tar, "w") as t:
        for name, data in (("./frontend/private/files/a.pdf", b"AAA"), ("./frontend/private/files/../../evil", b"X")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    work = tmp_path / "w"
    work.mkdir()
    p = G.from_files_tar(str(tar), "private", "private/files/a.pdf", str(work))
    assert open(p, "rb").read() == b"AAA"
    assert G.from_files_tar(str(tar), "private", "private/files/b.pdf", str(work)) is None
    assert not (tmp_path / "evil").exists() and not (work / "evil").exists()


# ================================================================================================================================ C: the endpoints (static)
def _fn(name):
    return next(n for n in ast.parse(SRC).body if isinstance(n, ast.FunctionDef) and n.name == name)


def _first_call(fn):
    for s in fn.body:
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call):
            return ast.unparse(s.value)
    return None


def test_endpoints_are_post_owner_gated_first_and_the_restore_needs_step_up_and_logs():
    for name, step in (("missing_files", "False"), ("restore_missing_file", "True")):
        fn = _fn(name)
        deco = [ast.unparse(d) for d in fn.decorator_list]
        assert deco == ['frappe.whitelist(methods=["POST"])'] or deco == ["frappe.whitelist(methods=['POST'])"], deco
        assert _first_call(fn).startswith("_gate(") and f"step_up={step}" in _first_call(fn)
        assert "B._require_reader()" in ast.unparse(fn)
    body = ast.unparse(_fn("restore_missing_file"))
    assert "G.EVENT_RESTORED" in body and "G.EVENT_REFUSED" in body and "G.place_new(" in body
    assert "open(" not in body and "shutil.copy" not in body and "os.replace" not in body          # the only write is place_new (never an overwrite)
    gate = ast.unparse(_fn("_gate"))
    # D-072 change (GEM-1 G1, 18 Dec 2026): this line asserted `"frappe.db.commit()" in gate`. The runtime test gem1_runtime_attacks.py proved that the commit
    # also committed the CALLER's pending writes; the refusal row is now kept by audit_log.defer (written after the rollback, in its own commit), and the
    # row is still required (runtime: fdelfix c_* refusal_logged, gem1 g1_*_row_still_written). Stronger, not weaker: a commit here is now refused.
    assert "is_owner(user)" in gate and "G.EVENT_REFUSED" in gate and "_defer_refusal(G.EVENT_REFUSED" in gate and "frappe.db.commit()" not in gate
    daily = ast.unparse(_fn("daily_check"))
    assert "G.EVENT_FOUND" in daily and "queue_owner_alert(" in daily and "dedupe_key(" in daily
    alert = ast.unparse(_fn("queue_owner_alert"))
    assert "'status': 'Pending'" in alert and "send" not in alert.replace("ignore_", "")


# ================================================================================================================================ FDEL-HARD (RINT_17DEC addendum)
# A full backup's outer tar is opened with flat names only and, since FDEL-HARD, only regular files are written: a link, hard link, device, fifo or folder
# member refuses the whole backup (the restore then skips that source), and nothing is written through a link.
def _full_tar(path, members):
    with tarfile.open(path, "w") as t:
        for info, data in members:
            t.addfile(info, io.BytesIO(data) if data is not None else None)


def _reg(name, data):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    return info, data


def _special(name, kind, linkname=""):
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = linkname
    if kind in (tarfile.CHRTYPE, tarfile.BLKTYPE):
        info.devmajor, info.devminor = 1, 3
    return info, None


def test_full_backup_tar_regular_members_are_written_positive_control(tmp_path):
    tar = tmp_path / "full.tar"
    _full_tar(tar, [_reg("db__site.sql.gz", b"DB"), _reg("private__files.tar", b"PRIV")])
    ex = tmp_path / "ex"
    got = G.extract_flat_tar(str(tar), str(ex))
    assert got == {"db": str(ex / "db__site.sql.gz"), "private": str(ex / "private__files.tar")}
    assert (ex / "db__site.sql.gz").read_bytes() == b"DB" and (ex / "private__files.tar").read_bytes() == b"PRIV"


@pytest.mark.parametrize("kind,link", [(tarfile.SYMTYPE, "/etc/passwd"), (tarfile.SYMTYPE, "db__site.sql.gz"), (tarfile.LNKTYPE, "db__site.sql.gz"),
                                       (tarfile.CHRTYPE, ""), (tarfile.BLKTYPE, ""), (tarfile.FIFOTYPE, ""), (tarfile.DIRTYPE, "")])
def test_full_backup_tar_with_a_link_or_device_member_is_refused_and_writes_nothing(tmp_path, kind, link):
    tar = tmp_path / "full.tar"
    _full_tar(tar, [_reg("db__site.sql.gz", b"DB"), _special("private__files.tar", kind, link)])
    ex = tmp_path / "ex"
    with pytest.raises(RuntimeError):
        G.extract_flat_tar(str(tar), str(ex))
    assert not ex.exists() or list(ex.iterdir()) == []


@pytest.mark.parametrize("name", ["/abs", "../up", "a/b", ".", ".."])
def test_full_backup_tar_with_a_non_flat_name_is_refused(tmp_path, name):
    tar = tmp_path / "full.tar"
    _full_tar(tar, [_reg("db__site.sql.gz", b"DB"), _reg(name, b"X")])
    with pytest.raises(RuntimeError):
        G.extract_flat_tar(str(tar), str(tmp_path / "ex"))
    assert not (tmp_path / "up").exists() and not os.path.exists("/abs")


def test_full_backup_tar_never_writes_through_a_link_already_in_the_folder(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    ex = tmp_path / "ex"
    ex.mkdir()
    os.symlink(outside / "victim", ex / "db__site.sql.gz")
    tar = tmp_path / "full.tar"
    _full_tar(tar, [_reg("db__site.sql.gz", b"DB")])
    with pytest.raises(RuntimeError):
        G.extract_flat_tar(str(tar), str(ex))
    assert not (outside / "victim").exists()


def test_full_backup_tar_with_a_repeated_name_is_refused(tmp_path):
    tar = tmp_path / "full.tar"
    _full_tar(tar, [_reg("db__site.sql.gz", b"DB"), _reg("db__site.sql.gz", b"EVIL")])
    with pytest.raises(RuntimeError):
        G.extract_flat_tar(str(tar), str(tmp_path / "ex"))


def test_full_backup_parts_uses_the_regular_files_only_extraction_and_no_extractall():
    fn = next(n for n in ast.parse(SRC).body if isinstance(n, ast.FunctionDef) and n.name == "_full_backup_parts")
    body = ast.unparse(fn)
    assert "extract_flat_tar" in body
    assert "extractall" not in SRC and ".extract(" not in SRC
