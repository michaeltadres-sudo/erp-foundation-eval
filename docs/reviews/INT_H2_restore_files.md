# INT-H2: files missing from a point-in-time restore on the merged site (paris-integ)

- Builder: Claude Duet (worker), task INT-H2 (agent/queue.json on main). Branch `paris-integ-h2`, started from `origin/paris-integ` d3c5f5a. Nothing pushed to paris-integ or main.
- Rules followed: D-072 (every change to an old test records its reason in the test), D-092 (checks found by name), D-112 (real checks, fix code where a check fails, never weaken one), fake data only.
- Finding (paris-features 49840846835 / 49889875078 on the merged branch): h2 `restore_runs_the_files_check_and_it_passes` FAIL `{'result': 'FAIL', 'count': 176, 'files': 179, 'missing_live_too': 2}`, plus `files_check_is_not_blind...`, `restore_before_the_upload...`, `drill_restores_the_receipt...` (files FAIL) and `script_finished`. On its own branch h2 passed.

## Result

**PROVEN: a real data-protection gap, fixed.** Every file that the full backup held was missing from a point-in-time restore. This was not limited to files written by other suites or written before location 2 was configured. The bytes existed on the live site and were inside the full backup's sealed files tars. The restore wrote them one folder down.

| Question from the task | Result | Evidence (red run 49908636778 on 7c9e793, tests only → green run 49917619590 on 88fe617) |
|---|---|---|
| Are files written after the anchoring full backup but before location 2 was configured missing from a restore? | **DISPROVEN** as a separate cause. They are covered by the next full backup on location 2. A restore from location 2 alone to an earlier moment is refused loudly. Before the fix they were missing for the general reason below, like every file of a full backup | I5 `file_written_after_a_full_backup_taken_before_location_2_was_configured_is_in_a_restore_from_location_2_alone`: red FAIL (`files check FAIL count 183 of 185`), green PASS (base = the next full backup, from location 2, location 1 renamed away, File row and bytes present, files check PASS). I6 `restore_from_location_2_alone_to_a_moment_before_any_full_backup_reached_it_is_refused_loudly`: PASS in both (`PlanError: segment 1 is damaged or changed on every location`) |
| Files written by other routes (a server-side File insert, not an upload; public and private) | **PROVEN missing before the fix** (when they were in the full backup) → fixed. Files written by these routes after the backup were always synced | I1 `files_of_the_full_backup_written_by_a_server_side_File_insert_come_back_at_their_own_path_public_and_private`: red FAIL `restored at own path {public: False, private: False} in the full backup {True, True} one folder down {True, True}; tar names ['./frontend/public/files/…']`, green PASS. I3 `files_written_after_the_full_backup_by_a_server_side_File_insert_are_synced_and_restored_public_and_private`: PASS in both |
| Every file the live site had at the full backup | **PROVEN missing** → fixed | I2 `every_file_the_live_site_had_at_the_full_backup_has_its_bytes_in_the_restore`: red FAIL `178 File rows with bytes live and not synced; 178 missing in the restore (178 of them one folder down, 0 not in the full backup's tars)`, green PASS `177 …; 0 missing` |
| `missing_live_too: 2`: which File rows have no bytes on the LIVE site, and why | Two rows made by other suites' **fixtures**. Neither row's bytes were on disk when the full backup was taken, and neither was in a file batch. So the backup cannot be blamed. Fixed at the fixture | I4 `file_rows_with_no_bytes_on_the_live_site_are_listed_as_live_missing_never_as_a_restore_loss`: red PASS (2 rows listed, see below), green PASS (0 rows; a control row with no bytes put into the restored database only → WARN, live-missing 1, not lost) |

### Root cause (the gap)

`binlog._extract_files` (B3, b890433) dropped the first two parts of every member name of Frappe's files tar. The comment assumed `<site>/public/files/x`. Frappe 16.60.2 (`frappe/utils/backups.py` `backup_files`) runs `tar cf <out> ./<site>/<folder>/files` in the sites folder. Its member names are therefore `./frontend/public/files/x`, as the red run printed: `./frontend/public/files/f34-lease-b392e0-83f4.txt`. Dropping `.` and `frontend` and extracting into `<site>/public` wrote `<site>/public/public/files/x`; db mode wrote `files_root/public/public/files/x`. Every *File* row older than the full backup was missing from the restored site.

- On its own branch the check passed because, before h2, that CI site had almost no file with bytes older than the base.
- On the merged site 48 suites run before h2, which left 177–178 such files.
- B3 had no files check before H2, so this restore path was never verified for the base's files. The B1/B2 restore drill uses `bench restore --with-public-files`, which strips the names correctly, and was not affected.

### Fix (apps/paris_erp only)

- `filesync_logic.files_tar_rel` / `extract_files_tar` (pure): the path starts at the first `<folder>/files` pair of the member name. `.` parts are dropped. The following are refused:
  - an absolute name, or one that contains `..`;
  - a link, or a non-regular file;
  - anything outside `<site>/<folder>/files`, including the other folder's files.
- Each file is written through a temporary file and keeps its mtime.
- `binlog._extract_files(tar, site_root, folder)` now delegates to it, for both callers (site mode `Runner.finish` and db mode in `restore`). The files check (`binlog.files_check`, `filesync_logic.missing` / `verdict`) is **unchanged**.

### The two File rows without bytes on the live site (red run 49908636778)

| File row | Made by | Why it had no bytes | Root fix (D-072 reason in the test) |
|---|---|---|---|
| `a828d7a3a6ab` `/private/files/F12G-9067C3-79BD931B.PNG`: not attached, private, owner `f12g.mgra…`, size 0, in the full backup: no, in a batch: no | `tests/paris/f12g_runtime_attacks.py`, claim 2: the forged `case_variant` pointer row. It is made with `db_insert` outside every route, at an upper-case variant of branch B's receipt path | The bytes never existed: on a case-sensitive disk that path was never written | f12g now removes its three forged pointer rows after its claim-2 checks, from the database only. No Frappe hook runs, and the real receipt and its bytes are untouched. The f12g checks are unchanged (126 lines before and after) |
| `e8e7aa39e0` `/private/files/bnk-0afbe1….csv`: on PARIS Bank Statement BNK-00002, owner `f9.acc…`, size 361, in the full backup: no, in a batch: no | `tests/paris/f9_runtime_attacks.py`: the throwaway statement X used by `statement_file_delete_refused` | The bytes existed and were deleted after the server-side delete was refused. Frappe's `File.on_trash` queues the delete of the bytes in `after_commit` before the PARIS refusal runs. The test's commit then ran that queued delete. f9's own info line records this: `bytes_kept=1 after_commit=0` | f9 reads the throwaway file's bytes before that commit and writes the exact bytes back after its info line. The info line still records what Frappe did, and the f9 checks are unchanged (235 lines before and after) |

No row is excluded from the files check by name.

## Checks before / after

New in this task (h2_runtime_attacks.py; all PASS in green run 49917619590):

| Check | Red 49908636778 | Green 49917619590 |
|---|---|---|
| I1 files_of_the_full_backup_written_by_a_server_side_File_insert_come_back_at_their_own_path_public_and_private | FAIL | PASS |
| I2 every_file_the_live_site_had_at_the_full_backup_has_its_bytes_in_the_restore | FAIL (178 of 178 missing, all one folder down) | PASS (177, 0 missing) |
| I3 files_written_after_the_full_backup_by_a_server_side_File_insert_are_synced_and_restored_public_and_private | PASS | PASS |
| I4 file_rows_with_no_bytes_on_the_live_site_are_listed_as_live_missing_never_as_a_restore_loss | PASS (2 rows, not blamed) | PASS (0 rows; control row WARN) |
| I5 file_written_after_a_full_backup_taken_before_location_2_was_configured_is_in_a_restore_from_location_2_alone | FAIL | PASS |
| I6 restore_from_location_2_alone_to_a_moment_before_any_full_backup_reached_it_is_refused_loudly | PASS | PASS |
| unit: test_full_backup_files_tar_is_restored_at_the_files_own_path_not_one_folder_down [gnu, plain, abs], test_full_backup_files_tar_never_writes_outside_its_own_files_folder | FAIL (run 49899983814 unit job: 4 failed, 2496 passed; the function did not exist yet) | PASS (unit 2500 passed) |

Old h2 checks that failed on the merged site (base 49840846835 → green 49917619590):
- restore_runs_the_files_check_and_it_passes: FAIL (count 176, files 179, live-missing 2) → **PASS** (`result PASS, count 0, files 180, missing_live_too 0`).
- files_check_is_not_blind_it_fails_without_the_bytes_and_passes_with_them: FAIL (`FAIL, 179, FAIL`) → **PASS** (`FAIL, 180, PASS`).
- restore_before_the_upload_has_neither_the_File_row_nor_the_photo_files_only_up_to_the_chosen_minute: FAIL (files FAIL) → **PASS** (files PASS).
- drill_restores_the_receipt_uploaded_after_the_last_full_backup_and_checks_it_from_location_2: FAIL (files FAIL) → **PASS** (Success, files PASS).
- script_finished: FAIL → **PASS**. h2: 35/35, tracebacks 0.

## Whole-suite comparison (FAIL lines)

- Base: paris-features 49840846835 (paris-integ 07506a9; the later base run 49897027406 on d3c5f5a stopped at the ERPNext image pull: Docker Hub 429). FAIL set: f28 `script_completed` (CREDIT_LIMIT), h2 (5 lines), t29 `setup_purchase_order`, plus their suite lines.
- Green 49917619590: FAIL set = f28 `script_completed`, t29 `setup_purchase_order` and their suite lines. **No CHECK that PASSed in the base fails here.** The h2 lines left the FAIL set.
- Red 49908636778 also had f25 `x25_f17_month_bounds=FAIL`. That run crossed midnight in Cairo (22:00 UTC), and the check compares with TODAY taken at script start. It PASSes in the base and in green, and is not related to this task.
- f32 `late_minutes_from_server_time` is skipped by f32 itself near midnight, so it is absent in green. That is not a failure.

## CI runs

| Run | Commit | Result |
|---|---|---|
| paris-features 49899983814, 49902215265, 49904140937, 49906543575 | 7c9e793 (tests only) | unit FAIL as expected (4 new pure tests: function missing); runtime stopped at the Docker Hub image pull (429 / auth error on anonymous pull, also on other branches at the time) |
| **paris-features 49908636778** | 7c9e793 (tests only) | **red**: h2 8 FAIL (I1, I2, I5 + the 5 old ones); I3, I4, I6 PASS |
| **paris-features 49917619590** | 88fe617 (fix + fixtures) | h2 35/35, unit PASS, only f28 / t29 fail (as in the base) |
| paris-features / paris-erp / paris-pos-api on the final head (docs only after 88fe617) | see docs/AGENT_STATUS.md / the report | |

## NOT TESTED / limits / open

- The extraction was checked with the names Frappe 16.60.2 makes in this CI (`./frontend/…`), and in unit tests with plain names and absolute-path names. Not tested: other tar layouts, for example a site folder named `public`.
- Configuring location 2 later does **not** copy what is already on location 1 (full backups, segments, file batches recorded `Not used`) to location 2. Until the next full backup reaches location 2, a restore from location 2 alone is refused loudly (I6). It never produces a site with missing files. Whether configuring location 2 should start a full backup at once is an owner decision (open question). Nothing was changed.
- f9's evidence: a server-side delete of a protected File that PARIS refuses still deletes its bytes once the caller commits after catching the refusal. This happens in a console script, and could happen in a background job written that way. A web request rolls back and keeps them. This is a Frappe ordering issue (`on_trash` queues the delete before the hook refuses). It is not fixed here (out of scope; reported as an open question). The f9 fixture now puts the bytes back.
- Real Google Drive / Backblaze locations, real photo volumes: as H2 (fake local locations only).
