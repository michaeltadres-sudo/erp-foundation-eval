# FDEL: can a refused delete of a protected File still remove its bytes from disk?

- Proof task only (17 Dec 2026). Worker: Claude Duet. Branch `paris-integ-filedel`, from `origin/paris-integ-h2` 8c77680. Nothing under `apps/paris_erp` was changed and no fix was chosen: the owner decides.
- Tests: `tests/paris/fdel_runtime_attacks.py` (suite `paris_fdel`), real site, fake data. PASS = the bytes are kept (safe). FAIL = the bytes are lost. Lines named `info_*` are records (always PASS), not checks. Positive controls say so in their name.
- Runs: paris-features 49953094206 (8b06db1), 49959216015 (cb3e7ac) and 49965762959 (3f584f7, final test code). All runs give the same verdicts. The check column below reads run 1 / run 3 (run 2 gave the same result for every check).

## Verdict

**PROVEN: a refused delete loses the bytes while the File row stays. This happens whenever the delete reaches the File's `on_trash` and the caller then commits instead of rolling the whole transaction back.** That covers:

- a catch followed by a commit;
- a rollback to a savepoint followed by a commit;
- a background job that catches the refusal and returns normally (the job's own commit).

**DISPROVEN for web requests and for jobs that let the refusal raise.** Every refusal over HTTP was safe. For PARIS-protected files the HTTP refusal happens before `on_trash` (route guard or `has_permission`), so nothing is queued. A refusal that raises out of a job is followed by Frappe's full rollback.

| Case | Verdict | File row after | Check (run 1 / run 3) | Evidence (queued = callbacks in `frappe.db.after_commit` right after the refusal) |
|---|---|---|---|---|
| a. Web request: `frappe.client.delete`, REST `DELETE /api/resource/File/<name>`, `remove_attach`, desk `delete_items`; by the uploader (Frappe gives a File's owner the delete right), a System Manager (has File delete) and a cashier (no delete right). 12 checks | **DISPROVEN** (bytes kept) | kept | `a_web_<route>_by_<who>_bytes_kept` 12 × PASS / 12 × PASS | every request: `logged_in=True http=403 exc_type=PermissionError codes=[BANK_FILE_PRIVATE]`. The bank_rec route guard (`before_request`) refuses before Frappe's delete starts |
| b. Server code `frappe.delete_doc("File", name)` (Administrator) inside try/except that catches the refusal, then `frappe.db.commit()` | **PROVEN loss** | **kept** | `b_server_delete_doc_refusal_caught_then_commit_bytes_kept` FAIL / FAIL | `refusal=[BANK_FILE_PRIVATE] queued_after_commit=3 file_row_after=kept bytes_after=LOST` |
| b'. Same code run as the statement's own accountant **without** ignore_permissions | DISPROVEN | kept | `b_server_delete_doc_as_user_without_delete_right_refusal_caught_then_commit_bytes_kept` PASS / PASS | `refusal=PermissionError queued_after_commit=0`: PARIS `has_permission` (`bank_rec.file_permission`, delete → False) refuses before `on_trash` |
| b''. Refusal rolled back to a **savepoint**, then commit (the shape of f9's old `refused()` helper and of `data_import.reverse`) | **PROVEN loss** | **kept** | `b_server_delete_doc_refusal_rolled_back_to_a_savepoint_then_commit_bytes_kept` FAIL / FAIL | `queued_after_commit=3 finish=savepoint_commit file_row_after=kept bytes_after=LOST` |
| c. `ignore_permissions=True` as Administrator | **PROVEN loss** | **kept** | `c_server_delete_doc_ignore_permissions_refusal_caught_then_commit_bytes_kept` FAIL / FAIL | `queued_after_commit=3 bytes_after=LOST` |
| c. `ignore_permissions=True` as an ordinary user (cashier) | **PROVEN loss** | **kept** | `c_server_delete_doc_ignore_permissions_as_ordinary_user_refusal_caught_then_commit_bytes_kept` FAIL / FAIL | `queued_after_commit=3 bytes_after=LOST` |
| c. `doc.delete()` as Administrator | **PROVEN loss** | **kept** | `c_server_doc_delete_refusal_caught_then_commit_bytes_kept` FAIL / FAIL | `queued_after_commit=3 bytes_after=LOST` |
| c. `doc.delete(ignore_permissions=True)` as the accountant | **PROVEN loss** | **kept** | `c_server_doc_delete_ignore_permissions_as_accountant_refusal_caught_then_commit_bytes_kept` FAIL / FAIL | `queued_after_commit=3 bytes_after=LOST` |
| d. Background job that **catches** the refusal and returns. It runs through Frappe's own job wrapper `frappe.utils.background_jobs.execute_job`, in process, with the job's own commit | **PROVEN loss** | **kept** | `d_job_refusal_caught_then_the_jobs_own_commit_bytes_kept` FAIL / FAIL | `job returned`, `file_row_after=kept bytes_after=LOST` |
| d'. Job that lets the refusal **raise** (the wrapper's full rollback) | DISPROVEN | kept | `d_job_refusal_raised_then_the_jobs_own_rollback_bytes_kept` PASS / PASS | `job raised PermissionError [BANK_FILE_PRIVATE]`, `bytes_after=kept` |
| d''. **Real worker**: Frappe's bulk delete job `frappe.desk.reportview.delete_bulk` (what the desk list enqueues for more than 10 rows), run on the protected file plus an unprotected control file | DISPROVEN (delete_bulk rolls back fully after a failed row) | kept | `d_real_worker_frappe_bulk_delete_job_on_a_protected_file_bytes_kept` PASS / PASS; positive control `d_real_worker_job_ran_and_deleted_the_unprotected_control_positive_control` PASS / PASS | `job_ran=True file_row_after=kept bytes_after=kept`; control row and bytes gone |
| e. Deleting the **parent** bank statement, refusal caught, commit (with and without ignore_permissions) | DISPROVEN | kept (parent kept) | `e_parent_statement_delete_refusal_caught_then_commit_bytes_kept` PASS / PASS; `e_parent_statement_delete_ignore_permissions_…` PASS / PASS | `refusal=[PERMISSION] A bank statement reconciliation is never deleted queued_after_commit=0`: the parent's own `on_trash` (bank_rec.on_trash_doc) refuses before Frappe reaches its attachments |
| e'. A parent delete that **skips the parent's on_trash** (`frappe.delete_doc(DT, name, ignore_on_trash=True, force=True)`), caught, commit | **PROVEN loss, and the parent row is gone too** | **kept** (now attached to a deleted statement) | `e_parent_delete_skipping_its_on_trash_refusal_caught_then_commit_bytes_kept` FAIL / FAIL | `refusal=[BANK_FILE_PRIVATE] queued_after_commit=1 file_row_after=kept parent_row_after=gone bytes_after=LOST` |
| f. Positive control: an UNPROTECTED file deleted by its uploader, server side and over HTTP | deletion works | gone | `f_unprotected_file_deleted_by_its_uploader_row_and_bytes_go_positive_control` PASS / PASS; `f_web_unprotected_file_deleted_by_its_uploader_over_http_row_and_bytes_go_positive_control` PASS / PASS | `row=gone bytes=gone` (HTTP `http=200`) |
| g. Control for b: same refusal, then a FULL `frappe.db.rollback()` | DISPROVEN (bytes kept) | kept | `g_server_delete_doc_refusal_caught_then_full_rollback_bytes_kept` PASS / PASS | `queued_after_commit=3 finish=rollback bytes_after=kept`: the delete WAS queued, and only the full rollback dropped it |
| h. Frappe's OWN protection (a file on a submitted document whose doctype has `protect_attached_files`) | **NOT TESTED** (no such document on this site) | | `info_h_frappe_own_protection_not_tested` (record) | `no submitted document of a doctype with protect_attached_files (such doctypes: [])`: on this ERPNext 16.60.0 site no submittable doctype has `protect_attached_files` set, so Frappe's own protection (file.py 638–666, which throws BEFORE line 291 and so would queue nothing) does not apply to any document here |

After each case that lost bytes, the test wrote the exact bytes back. This way no later suite meets a File row without bytes (the INT-H2 lesson). The h2 suite after it in the same run: in all three runs h2's live files check found **0 File rows without bytes** (`file_rows_with_no_bytes_on_the_live_site…` PASS, `restore_runs_the_files_check_and_it_passes` PASS, files 206).

## Where the delete is queued and where PARIS refuses (Frappe 16.60.2)

1. `frappe/model/delete_doc.py` `delete_doc`, lines 171–178:
   - `update_flags` / `check_permission_and_not_submitted(doc)` run first. That is where the `has_permission` hooks refuse (b', a for non-Administrators). Administrator skips the hooks, and `ignore_permissions=True` skips the check.
   - Then `doc.run_method("on_trash")`.
2. `frappe/model/document.py` `run_method` (1514–1536) → `Document.hook` / `compose` (1905–1919). The controller method runs first (line 1907: `fn(self, …)`), then the doc_events hooks (lines 1908–1917).
3. `frappe/core/doctype/file/file.py` `File.on_trash` (286–293), the controller:
   - it checks home/attachments folders, `validate_empty_folder()` and `validate_protected_file()` (Frappe's own protection, 638–666; it throws BEFORE the next line);
   - then **line 291 `frappe.db.after_commit.add(self._delete_file_on_disk)` queues the disk delete**.
   - `_delete_file_on_disk` (668–683) deletes the bytes when no other File row has the same `content_hash` (else only the thumbnail).
4. Then the PARIS File `on_trash` doc_events run and refuse:
   - `bank_rec.guard_file` (bank_rec.py 1037–1046, wired at hooks.py 880–883);
   - `expenses.guard_file` (789–797);
   - `season_pack.guard_file` (237–244);
   - `shortage_claim.guard_file` (244–251);
   - `damaged.guard_file` (567–576);
   - `obligations.guard_file` (370–379);
   - `statements.guard_file` (220–231).

   The run records the hook order in `info_file_on_trash_hook_order`.
5. `frappe/database/database.py`:
   - `commit()` (1227–1247) runs `after_commit.run()` at line 1247.
   - `rollback()` resets `after_commit` only **without** a savepoint (1255–1256). `rollback(save_point=…)` (1251–1253) only undoes SQL: the queued disk delete survives and runs at the next commit.
6. Who rolls back fully:
   - a web request: `frappe/app.py`, the exception path rolls back (line 159; `handle_exception`);
   - a job that raises: `background_jobs.execute_job` lines 296–297;
   - `reportview.delete_bulk`, after each failed row (lines 823–827).

   Who commits:
   - a job that returns (execute_job line 305);
   - a POST request that returns (app.py 444–446);
   - `bench execute` after a method that returns (frappe/commands/utils.py 329–330; read, not run here);
   - any console / server code that calls `frappe.db.commit()`.
7. Deleting a parent (`delete_doc` 197–201): `delete_from_table(parent)`, then `after_delete`, then `remove_all(...)`. That is `frappe/utils/file_manager.py` 248–266: `frappe.delete_doc("File", fid, ignore_permissions=True)` for each attachment, which re-raises the refusal. So a parent delete is safe only because every PARIS parent that carries protected files refuses in its OWN `on_trash`, which runs before `remove_all`:
   - bank statement: `bank_rec.on_trash_doc` (994–995, via its controller);
   - expense: `expenses.on_trash` (362);
   - lot: `damaged.on_trash_lot` (241);
   - obligation: `obligations.on_trash` (273);
   - pack, claim, customer statement, statement batch: the doctype controllers;
   - WhatsApp message: `statements.guard_whatsapp`.

### Why the web routes are safe for PARIS-protected files

Each PARIS protection has two earlier layers before `on_trash`.

1. The route guards refuse every delete route of a protected file for everyone, Administrator included, in `before_request`:
   - `bank_rec._refuse_file_delete` (1130–1146);
   - expenses 882;
   - damaged 1103;
   - season_pack 356;
   - shortage_claim 332.
2. The `has_permission` hooks answer False for `delete`:
   - bank_rec 1011–1014;
   - expenses 758–759;
   - damaged 545–546;
   - season_pack 231–232;
   - shortage_claim 238–239;
   - statements 213–214.

   One exception is `obligations.file_permission` (353–355), which lets **the owner** delete. That delete then reaches `on_trash`. Even so, a web request rolls back fully, and the obligation's second "keeper" File row (same content hash) means `_delete_file_on_disk` would remove only a thumbnail (obligations.py 371–373; f34 checks this).

Only server-side code reaches `on_trash` on a protected file: as Administrator, or with `ignore_permissions` / `doc.delete(ignore_permissions=True)`, or through `remove_all` of a parent delete that skipped the parent's `on_trash`. Such code is the route to the loss when it then commits.

## Code paths in apps/paris_erp that delete inside a try/except (read, not changed)

| Path | What it deletes | Shape | Can it hit the loss on a PARIS-protected File? |
|---|---|---|---|
| `data_import.py` 559–602 `reverse()` (whitelisted POST, owner only, setup mode): `frappe.db.savepoint(inner)` 589, `frappe.delete_doc(dt, name, ignore_permissions=True, force=True)` 591, `except Exception: frappe.db.rollback(save_point=inner)` 592–593, then the doc is disabled and the request **commits** | Item, Customer, Supplier, Contact, Item Price, Item Group, Item Attribute created by an import (Journal / Stock Entries are cancelled, not deleted) | the savepoint-then-commit shape of b'' (PROVEN loss) | **Not through a PARIS-protected File as far as the code reads.** Protected files live on PARIS doctypes, and the File guards refuse at insert a protected file, or a row pointing at its path, on any other record. Still the same shape: if one of these documents carries an ORDINARY attachment and its delete fails AFTER `remove_all` queued that attachment's disk delete, the attachment's row comes back with the inner rollback but its bytes go at the request's commit. **NOT TESTED** (no protected-file route, and a later failure inside delete_doc was not provoked) |
| `cost_guard.py` 141, `install.py` 194, `owner_guard.py` 221/223 (try/finally, no except), `capabilities.py` 149, `branch.py` 610 | Property Setter, Custom DocPerm, PARIS Figures Grant, DocShare, User Permission | no catch of a delete refusal followed by a commit | No: none of these documents carries files |
| PARIS background jobs (`frappe.enqueue` targets: backup, binlog, statements.build_batch, audit_log.write_row, alerts, …) and scheduled tasks (hooks.py `scheduler_events`) | none delete a File or a document with files (grep: no `delete_doc("File"`, no File `.delete()`, no `remove_file` / `remove_all` in apps/paris_erp) | — | No path found |
| Savepoint users that later commit (transfer_suggest 476, statements 566/763/919, expenses 603, stocktake 956, attendance 246, online_orders 519, deposits 784/800, cash_handover 590/925/939, anomaly 284/302, auto_po 552/584, campaigns 644, permission_rules 137, cheques 554, month_close 311, approvals 270/455/500, branch_rank 400, margin 301, audit_log 217/239) | they wrap inserts of alerts / WhatsApp rows / audit rows, not deletes | — | No delete inside them found |
| Console / test scripts (`bench --site … console`, the CI suites) | f9 (fixed in INT-H2: it writes the bytes back); f11 393, f14 532, f14_shortage 425/661 delete a protected file as Administrator / with ignore_permissions and catch without a rollback; f34 477 is followed by a full rollback | catch then (later) commit | Yes, the same mechanism, on fake CI data. In these runs h2's live files check found no File row without bytes (in all three runs h2's live files check found **0 File rows without bytes** (`file_rows_with_no_bytes_on_the_live_site…` PASS, `restore_runs_the_files_check_and_it_passes` PASS, files 206)). Why those suites did not leave such rows (content shared with another row, or no commit before a full rollback) was **not investigated** |

## Possible fix options, described neutrally (no option chosen; the owner decides)

1. **Refuse before Frappe queues the delete.** Run the PARIS File refusals before the controller's line 291, for example with a File controller class override from `apps/paris_erp` (`override_doctype_class`) whose `on_trash` calls the PARIS guards first and then Frappe's.
   - For: covers every caller (server code, jobs, parent deletes that skip on_trash).
   - Against: overrides a core class from an app (upgrade surface; only one app can override File's class; must be re-checked on every Frappe upgrade).
2. **Take the queued callback back when PARIS refuses.** Before throwing, the PARIS guard removes this File's `_delete_file_on_disk` from `frappe.db.after_commit`.
   - For: small and local.
   - Against: depends on Frappe's private CallbackManager internals and on the exact callback object; fragile across upgrades.
3. **Keeper rows (what obligations already do).** Give every protected file a second, guarded File row with the same `content_hash`, so `_delete_file_on_disk` removes only the thumbnail.
   - For: uses Frappe's own sharing rule and survives any caller.
   - Against: an extra hidden row per file that must itself be undeletable and kept out of lists, permissions and backups' counts; not yet in place for statements, receipts, packs, claims, lots and statement PDFs.
4. **Caller rule plus a static check.** Server code never catches a refused delete without a FULL `frappe.db.rollback()` (no savepoint-then-commit around deletes; `data_import.reverse` would need review), enforced by a static scan in the tests.
   - For: no change near Frappe's core.
   - Against: relies on discipline; does not cover consoles, one-off scripts or future code; a full rollback also drops the caller's other work.
5. **Detect and restore after the fact.** A periodic check that lists File rows whose bytes are missing on the live site (the logic of H2's files check), alerting the owner, with the bytes restored from the latest file batch / full backup.
   - For: catches any cause, including ones not found here.
   - Against: acts after the loss; restores only what a backup already holds.
6. **Store protected files where a delete by Frappe cannot reach them** (for example a separate store or immutable files at the operating-system level).
   - For: strongest.
   - Against: infrastructure work, possibly new costs; needs the owner's approval.

These can be combined (for example 1 or 3 together with 5).

## NOT TESTED / limits

- Only one protected kind was run: the bank statement file. The others are on the same path by code reading, not by a run:
  - expense receipt, season pack file, shortage claim evidence, damaged lot photo, statement PDF: their `on_trash` refusal is a doc_event after the controller;
  - obligation document: the owner's delete reaches `on_trash`; its keeper row should keep the bytes.
- No web request in these runs reached `on_trash` on a protected file. The route guards / `has_permission` refuse first. A web request that is refused inside `on_trash` is expected to keep the bytes (the request rolls back fully, as in case g), but that was not run over HTTP.
- The job cases d/d' run Frappe's job wrapper in the console process (the job function had to be defined in the test, and nothing may be added to apps/paris_erp). The real worker was run only with Frappe's own `delete_bulk`.
- `bench execute` of a method that catches and returns was read (it commits), not run.
- The `data_import.reverse` variant with an ordinary attachment and a failure after `remove_all` was not provoked.
- Frappe's own protection (h): not run: no submittable doctype on this ERPNext 16.60.0 site has `protect_attached_files` set (run record `info_h_frappe_own_protection_not_tested`). By code reading Frappe's own check throws before the delete is queued.

## CI runs

| Run | Commit | Result |
|---|---|---|
| paris-features 49953094206 | 8b06db1 (tests) | fdel: 30 checks, 8 FAIL = the PROVEN loss cases above. Everything else as listed. h printed only an INFO line, which the workflow does not show |
| paris-features 49959216015 | cb3e7ac (info lines as CHECK lines, wider h search) | same 31 lines as run 1 plus `info_h_frappe_own_protection_not_tested`; 8 FAIL (the same). The hook-order record was printed first and joined to the console prompt, so it was not shown |

| **paris-features 49965762959** | **3f584f7 (final test code)** | fdel: 32 lines (30 checks + 2 `info_*` records), the same 8 FAIL. `info_file_on_trash_hook_order`: `8 File hooks [statements.guard_file, expenses.guard_file, season_pack.guard_file, shortage_claim.guard_file, transfer_suggest.guard_file, damaged.guard_file, obligations.guard_file, bank_rec.guard_file]` + the `*` hooks (Frappe's own, child_guard.refuse_alone, access_control.guard), all run after the File.on_trash controller. Unit PASS |

Other suites' FAIL lines (not this task's concern):
- run 1: f28 `script_completed`, t29 `setup_purchase_order` (both as in the paris-integ-h2 base), and f37 `paris_f37b bo_floor_refusal_shows_no_cost` (not in the base; f37 runs before fdel, so this suite cannot have caused it);
- run 3: f28 `script_completed`, t29 `setup_purchase_order` (as in the base), and **h2 `files_check_is_not_blind_it_fails_without_the_bytes_and_passes_with_them` + h2 `script_finished`**. See the merge note below;
- run 2: f28 `script_completed`, t29 `setup_purchase_order`, f37 `paris_f37b bo_floor_refusal_shows_no_cost` (the f37 line did not fail in run 3).

## Merge note: h2's not-blind check becomes order-dependent once a site has more than 200 File rows

In run 3, h2 `files_check_is_not_blind…` FAILed with the same figures as the passing runs 1 and 2: `('FAIL', 206, 'PASS')`. The cause is in the test, not in the data.

- `binlog.files_check` returns `bad[:200]` (binlog.py 1081), but the check requires h2's receipt to be IN that list (h2_runtime_attacks.py 462–465).
- This suite leaves about 33 protected File rows (they cannot be deleted; that is the point). That lifts the CI site from about 180 to 206 File rows.
- Whether the receipt's random name falls inside the first 200 then depends on its name.

No byte-less row is involved: h2's own live-missing count is 0 in all runs. This task does not change h2 (no weakening of an old test) or apps/paris_erp. Before this branch's test joins a merged run, one of these is needed, for whoever merges:
- h2 looks the receipt up without the 200 cap;
- or fdel reuses fewer protected files.
