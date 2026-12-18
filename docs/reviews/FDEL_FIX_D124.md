# FDEL-FIX (D-124): a refused delete never removes a protected file's bytes; a daily check for missing files; the owner's restore

- Owner decision D-124 (Michael, 18 Dec 2026, 01:15 Cairo): fix FDEL with options A + C. Worker: Claude Duet. Branch `paris-integ-fdelfix`, from `origin/paris-integ` 8f4439e.
- Proof of the defect: docs/reviews/FDEL_refused_delete_bytes.md (suite `paris_fdel`). Fake data only. Nothing in Frappe or ERPNext is changed; all code is in `apps/paris_erp`.
- Merge into paris-integ is not part of this task. The independent review is still to do.

## What A does (the File controller)

Frappe 16.60.2 `File.on_trash` (the controller) runs `frappe.db.after_commit.add(self._delete_file_on_disk)` **before** the doc_events `on_trash` hooks, where every PARIS File guard refuses. Any caller that catches the refusal and then commits therefore lost the bytes while the File row stayed.

- `hooks.py`: `override_doctype_class["File"] = "paris_erp.file_guard.PARISFile"`. The Company and Customize Form overrides are kept.
- `paris_erp/file_guard.py` `PARISFile(File).on_trash`: it runs every PARIS File guard **first**, then `super().on_trash()`. A refusal raises before Frappe queues anything.
  - Guards run first: bank_rec, expenses, season_pack, shortage_claim, damaged, obligations and statements, plus transfer_suggest (also a File on_trash guard). The list is the paris_erp File on_trash hooks in their hooks order, plus any required guard missing from them (`file_guard_logic.guard_order`).
  - The doc_events guards stay in hooks.py and run again after the controller, as before.
  - A module's own writes still pass. The guards keep their own flags (`paris_statement_writing`, `paris_expense`, the keeper row and so on), so a delete the module itself makes is queued as before.
- Pin: `file_guard_logic.FRAPPE_ON_TRASH_SOURCE` holds the exact 16.60.2 source, with SHA-256 `27b214cd…0d55` and signature `(self)`.
  - Pure test `test_frappe_16_60_2_file_on_trash_is_pinned_and_queues_the_disk_delete`, plus a comparison with a Frappe checkout when `FRAPPE_SRC` is set.
  - Runtime check `a_frappe_file_on_trash_is_the_pinned_16_60_2_source_re_check_fdel_on_upgrade`.
  - A changed body or signature fails with the message "… re-check FDEL on this Frappe upgrade …" (`UPGRADE_MESSAGE`). `file_guard.controller_check()` returns the same result on a live site.

## What C does (missing files)

- **Daily check.** `paris_erp.file_guard.scheduled` runs at cron `20 6 * * *`.
  - It reuses the H2 files check (`filesync_logic.missing`) on every File row of the site under `/files/` or `/private/files/`. A file counts as missing when it is not there, is a link, or has another size.
  - If anything is missing, it writes one owner-sensitivity audit row (`files_missing_found`) and queues ONE owner alert: a `PARIS WhatsApp Message`, status Pending, text "PARIS files: …", never sent. It also adds a desk notification when an owner is designated.
  - Once a day per finding: the key `FDEL-C:<day>:<hash of the names>` is stored in the audit row's `rule`.
  - It only reads (stat). It never writes, moves or deletes a file.
- **Owner's list.** `paris_erp.file_guard.missing_files` (POST): owner only.
  - Before an owner is designated, Administrator counts as the owner (D-033). Once one is designated, Administrator and every System Manager are refused (D-036).
  - It must be the owner's own session or the bench: no API key, token or job.
  - It is logged (`files_missing_listed`). No code (step-up) is needed for this read-only list.
- **Owner's restore.** `paris_erp.file_guard.restore_missing_file(file_name, reason)` (POST): owner only, **with his code** (step-up). The bench is also allowed.
  - Refused with `FILE_PRESENT` when anything is at the path (a file or a link). **An existing file is never overwritten**: the final write is `os.link`, which fails if the name exists.
  - Copies come from the newest file batch that holds the file (H2: checked against its owner-only record, MAC and manifest), then from the newest 3 full backups of each location (checked against the recorded checksum).
  - The copy must match the File row's size and Frappe's MD5 `content_hash`, or it is refused (`MISMATCH`). A row with neither recorded is never restored blind.
  - It writes only inside `public/files` or `private/files`, never through a link. It writes through a temp file with fsync.
  - Every attempt is an audit row: `files_missing_restored`, or `files_missing_restore_refused`, which is committed before the refusal.

## Runs

| Run | Head | Result |
|---|---|---|
| paris-features **50209421232** (red, tests only) | 91df0cb | paris_fdelfix FAIL (37 of 47), unit FAIL (the module is not there), base FAIL set unchanged |
| paris-features **50214997617** (green) | 8d7b815 | paris_fdelfix **77/77 PASS**, paris_fdel **32/32 PASS** (the 8 FDEL checks PASS, code unchanged), h2 35/35, unit PASS |
| paris-erp **50215000081** | 8d7b815 | success (every base PASS check PASS; base 50140094950) |
| paris-pos-api **50215002302** | 8d7b815 | success (every base PASS check PASS; base 50140095864) |

Comparing the FAIL sets with base 50140094899 (8f4439e, `grep -oE "(^|[^-])CHECK [^ ]+ [^ ]+=FAIL" | sort -u`):

- Base FAIL set: the 8 `paris_fdel` checks, `paris_features fdel_runtime_attacks`, `paris_features t29_runtime_attacks` and `paris_t29 setup_purchase_order`.
- Green FAIL set: `paris_features t29_runtime_attacks` and `paris_t29 setup_purchase_order` only. Both are known and fixed elsewhere.
- No check that PASSed in base fails here. The six base names absent from mine carry a random run tag (`d118_refused_…_<tag>_-_TPG`), and their counterparts PASS here.
- 0 tracebacks in fdel, fdelfix and h2.

## Route by route (before = red 50209421232 / base, after = green 50214997617)

The 8 `paris_fdel` checks (bank statement file; code unchanged, D-072):

| Check | Before | After |
|---|---|---|
| b_server_delete_doc_refusal_caught_then_commit_bytes_kept | FAIL (queued 3, bytes LOST) | PASS (queued 0) |
| b_server_delete_doc_refusal_rolled_back_to_a_savepoint_then_commit_bytes_kept | FAIL | PASS |
| c_server_delete_doc_ignore_permissions_refusal_caught_then_commit_bytes_kept | FAIL | PASS |
| c_server_delete_doc_ignore_permissions_as_ordinary_user_refusal_caught_then_commit_bytes_kept | FAIL | PASS |
| c_server_doc_delete_refusal_caught_then_commit_bytes_kept | FAIL | PASS |
| c_server_doc_delete_ignore_permissions_as_accountant_refusal_caught_then_commit_bytes_kept | FAIL | PASS |
| d_job_refusal_caught_then_the_jobs_own_commit_bytes_kept | FAIL | PASS |
| e_parent_delete_skipping_its_on_trash_refusal_caught_then_commit_bytes_kept | FAIL | PASS |

The other 24 fdel checks PASS before and after. They include the web routes, the real worker and the positive controls.

`paris_fdelfix`, every guarded kind × every FDEL route. The protected file is one the earlier suites left on the site; this suite adds no File row (net zero, check `z_cleanup…`).

- PASS means: refused, no `_delete_file_on_disk` queued for a File whose row is still there, File row and exact bytes kept.
- Before the fix, "queued 1" was seen even where the bytes stayed. Those files share their bytes with another row (season pack, claim, obligation keeper, statement PDF), so Frappe kept them. The queue is the signal.
- In the red run a parent route measured the queue and then did a full rollback.

| Kind | doc.delete + commit | delete_doc(ignore_permissions) by a cashier + commit | savepoint rollback + commit | job catches + its commit | parent delete skipping on_trash |
|---|---|---|---|---|---|
| bank statement | FAIL (LOST) → PASS | FAIL (LOST) → PASS | FAIL (LOST) → PASS | FAIL (LOST) → PASS | FAIL (queued) → PASS |
| branch expense | FAIL (LOST) → PASS | FAIL (LOST) → PASS | FAIL (LOST) → PASS | FAIL (LOST) → PASS | see note → PASS |
| season pack | FAIL (queued) → PASS | FAIL (queued) → PASS | FAIL (queued) → PASS | *PASS (bytes shared; the job's queue was not read in the red run)* → PASS | FAIL (queued) → PASS |
| shortage claim | FAIL (queued) → PASS | FAIL (queued) → PASS | FAIL (queued) → PASS | *as above* → PASS | FAIL (queued) → PASS |
| damaged lot | FAIL (LOST) → PASS | FAIL (LOST) → PASS | FAIL (LOST) → PASS | FAIL (LOST) → PASS | FAIL (queued) → PASS |
| obligation | FAIL (queued) → PASS | FAIL (queued) → PASS | FAIL (queued) → PASS | *as above* → PASS | FAIL (queued) → PASS |
| statement | FAIL (queued) → PASS | FAIL (queued) → PASS | FAIL (queued) → PASS | *as above* → PASS | FAIL (queued) → PASS |

Two test changes after the red run, both in this new suite and both recorded in the test:

- The job route now reads the queue inside the job. Bytes alone miss files whose bytes another row shares.
- **Note, branch expense, parent route.** With `ignore_on_trash=True`, server code deletes the expense row first. The expense File guard (`_expenses_of_file`) then no longer finds the expense, so nothing is refused: **the expense and its receipt are deleted together**. No row is left without its bytes, so this is not FDEL and behaves as before the fix. The check tells this apart from a refused delete (`refusal=<not refused: the parent and this file were deleted together>`). See open question 1.

Other checks, all PASS in green:

- Positive controls: an unprotected file still loses its row and bytes by doc.delete, by delete_doc by a cashier, in a job, and by a parent (ToDo) delete that skips on_trash.
- File rows are `PARISFile`, and the Company and Customize Form overrides are kept. The 8 doc_event guards are kept and all run first. The daily check is scheduled (Scheduled Job Type present).
- Daily check: it lists the file whose bytes were removed (203 File rows, 1 missing) and does not list a present one. It writes 1 owner audit row and queues 1 Pending owner message, and a second run the same day gives `repeat`, with no new row or message. It never touches a byte (mtime of a present file unchanged, the missing one still missing, row kept).
- Over real HTTP, `missing_files` and `restore_missing_file` are refused (403 `[ACCESS_OWNER_ONLY]`, an audit row each, the file still missing) for a System Manager, an Accounts Manager, a PARIS Branch Manager on a POS Profile and a blind cashier on a POS Profile. This holds both before and after an owner is designated.
- Administrator is the owner before designation (D-033) and is refused once a (test) owner is designated (D-036, logged).
- The designated owner:
  - lists the missing files over HTTP (200);
  - over HTTP without his code is refused `[STEP_UP_REQUIRED]` (CI is in enforce mode). The live server also added `[DEVICE_REQUIRED]` (mandatory device binding with no device).
- In the console, with the request's auth method and his code faked as in b3:
  - without his code: refused and logged, no backup read;
  - a copy whose bytes differ from the File row: refused, nothing written;
  - a matching fake backup copy: restored, bytes equal, 1 `files_missing_restored` audit row;
  - again over the now-present file: `FILE_PRESENT`, bytes and mtime unchanged, no backup read;
  - the real backup search for a file no backup holds: `NO_BACKUP_COPY`, nothing written.

Pure tests: `tests/paris/test_fdel_fix.py`, 17 tests plus 1 against a Frappe checkout (run locally with `FRAPPE_SRC`). They cover:

- the hooks;
- guard order;
- PARISFile calling the guards before `super().on_trash()` (AST);
- the pin and the upgrade message;
- missing-files logic on temp folders (missing, wrong size and link listed; present skipped; links, URLs and escapes not checked; nothing touched);
- the once-a-day key;
- the restore gate;
- `place_new`: match, no overwrite (also a dangling link), only inside the files folders, no part file left;
- a real sealed H2 batch, with a tampered one refused;
- a full backup's files tar, with path escapes ignored;
- the endpoints: POST, gate first, step-up on restore, logged, the only write being `place_new`.

## Limits / not tested

- **Not tested in CI: a restore from a REAL file batch or full backup into the live site.** The pure tests open a real sealed batch and a files tar. The runtime test restores from a fake copy and runs the real backup search only for "no copy". H2's and B1's own suites test the backups themselves.
- The restore is a server method. There is no desk screen or button for it yet. The owner over HTTP needs his code, and on a site with mandatory device binding also his device.
- `frappe.delete_doc("File", name, ignore_on_trash=True)` skips both the guards and the controller: the row goes and the bytes stay on disk (orphan bytes, nothing lost). Raw SQL deletes of File rows remove no bytes. Both are unchanged.
- The pin fails the runtime and pure tests on a Frappe upgrade. The daily check does not alert on it (question 3).
- The daily check reads every File row each day. The list in the audit row and in the endpoint is capped at 200 names.
- If the real 06:20 scheduled check ran during the suite with the same missing set, the suite's first daily check would see `repeat`. The window is tiny and was not seen.
- H2's files check reads the first 200 File rows. This suite adds net zero File rows, and h2 PASSed after it (35/35).

## Open questions for Michael (stricter behaviour kept where unclear)

1. **Expense receipts and a parent delete that skips on_trash.** Server code calling `frappe.delete_doc("PARIS Branch Expense", x, ignore_on_trash=True, force=True)` deletes the expense AND its receipt (bytes too). There is no HTTP route that sets ignore_on_trash. Should the expense File guard refuse even when the expense row is already gone? The other six kinds refuse. Not changed here (not FDEL, and outside D-124's text).
2. Should holders of the backup capabilities (BKP-VIEW / BKP-RESTORE, D-097) also list or restore missing files? Kept: owner only.
3. Should the daily check also alert the owner when Frappe's File.on_trash no longer matches the pin (after an upgrade)? Today it is the tests plus `controller_check()` only.
4. Should reading the missing-files list also need his code (step-up)? Kept: owner only, logged, no code (read only).
5. Daily time 06:20 (server time): OK, or another hour?
