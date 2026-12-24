# RB2 — independent review of B2 (backup second location, D-103 / D-104 schedule)

- Reviewer: independent review agent (D-072), model Opus (D-093: backup = sensitive feature). No code changed in this review.
- Branch `paris-f-backup`, reviewed code at `b52b0da` (last code commit; `690d6cb` changes only docs/AGENT_STATUS.md). B2 diff = `6af0a21..690d6cb`.
- Read first: owner decisions D-088 … D-106 on `origin/main` (D-093 severity, D-097 configurable permissions, D-103 two locations, D-104 schedule, D-106 B3/B4 study-only).
- Files read: `backup.py` (whole), `backup_s3.py`, `backup_logic.py` (B2 part and B1 parts it relies on), both doctype JSONs + `paris_backup_run.py`, `hooks.py` (backup hooks, `override_whitelisted_methods`), `guarded_methods.py`, `tests/paris/test_b2_second_target.py`, `tests/paris/b2_runtime_attacks.py`, `docs/features/B1.md` (B2 section and the Arabic phone steps). Frappe `version-16` source checked for `frappe.client.get_password` and `Document.get_password`.

## Verdict: **PASS WITH FIXES**

No security, permission, data-leak or money/stock correctness defect was found (D-093). All findings below are minor (m) or advisory (a): per D-093 one fix task plus a Sonnet re-check at the end of phase 1.

## CI evidence (read with `gh run list -b paris-f-backup`)

| Workflow | Run | Commit | Result |
|---|---|---|---|
| paris-features | 48930524811 | b52b0da | success: unit `151 passed`; runtime `b1_runtime_attacks=PASS checks=58 failed=0 tracebacks=0`; `b2_runtime_attacks=PASS checks=45 failed=0 tracebacks=0` (incl. `script_finished=PASS`) |
| paris-erp | 48931231961 | branch head | success |
| paris-pos-api | 48931234415 | branch head | success |

- **All B1 checks still green**: the same 58 b1 checks as the RB1_final run 48903294076, 58/58 PASS, including the N1 drill check.
- The CI log was searched for the fake key values used by the test (`FAKEKEYID…`, `fake-secret-value…`): **0 hits**. The `INFO S3 copy` diagnostic line prints only status, the scrubbed error and method + path.
- Locally: `pytest tests/paris/test_*.py` → 151 passed; `ruff --select E,F,W` on the B2 files reports only E501 (long lines, same style as the rest of the app; the B1 files have the same).

## What was checked and the result

### 1. Secrets handling: never in the repo, logs or error messages; owner-only — OK
- **Not in the repo**: the access key and secret key are not doctype fields (commit 1c339dd removed the Password fields). They live only in `__Auth` through `set_encrypted_password` (`_store_second_secrets`). Tests use fake values only. `track_changes` is 0 on PARIS Backup Settings, so no Version row is written.
- **Not in errors or logs**: `S3Error` texts carry only the method, HTTP status and the S3 `<Code>`; the Authorization header, URL and keys are never put in an exception (`from None` drops the urllib chain). On top of that every text that may be shown or stored (Copy/Backup/Drill row `error`, alert, `frappe.log_error` message, the `backup2_unreadable` text) goes through `safe()` → `L.scrub` with the current key values, **before** truncation. `frappe.log_error` is always called with a message, so Frappe adds no traceback with locals. The runtime test injects a library error that contains both keys (`Leaky`) and then scans Run rows, Error Log, Notification Log, WhatsApp queue, Audit Log, the singles, `settings()`, Version and the status card: no key anywhere (PASS). An unreachable endpoint gives a failure with no key (PASS).
- **Request path**: `save_second_target_secrets` is POST only; capability check first (refused attempt logged + alerted), then the reader rule; any storing error becomes a generic message; `access_key` / `secret_key` are popped from `form_dict` in a `finally`; only the fact "keys set" is audited and alerted. The ordinary `save_settings` ignores key fields (EDITABLE whitelist; PASS). The bench function refuses to run inside a request or a job (PASS).
- **Owner-only**: System Manager, cashier and Guest are refused for both the keys and the second-location settings, and the keys are unchanged after the attempts (PASS ×3). The capability is BKP-SETTINGS read through `has_capability` (D-097: grantable per person; default owner).
- **Other read paths checked by hand**: `status_card` / `second_card` return no endpoint key or secret. The Frappe `version-16` method `frappe.client.get_password` does `get_lazy_doc(...).get_password(fieldname)` with no document permission check, which reads any `__Auth` value (also `s3_secret_key`) for a System Manager. On this branch it is wrapped owner-only through `override_whitelisted_methods` (`guarded_methods.ACCESS_OWNER_ONLY_METHODS`, WP3, attacked in `d041_suite_wp3.py`), so a non-owner System Manager is refused. Not a defect; see m5 (no B2 check names that path).
- **Honest limit (as D-066 / B1)**: the keys are in the database dump inside each sealed backup (encrypted by the site key, which is also inside the seal), and whoever owns the server can read them. See a1.

### 2. Independent verification per target — OK
- `_put_verified` is called once per target with that target's own adapter: upload `.enc` + `.json`, compare the size, **download the file back and compare SHA-256** with the value computed at seal time. A failure on target 2 does not change target 1 and the reverse (`_second_copy` never raises; the first target's error is raised only after the second copy is made). Each target has its own row: Backup (slot 1), Copy (slot 2, `target_slot=2`), same SHA-256, and the Copy row holds the MD5 for the cheap check.
- Every 15 min `check_late` checks each target on its own (`_target_problems`): newest recorded backup present with the right size, and the target's fingerprint (MD5 / ETag) equal to the one recorded at upload. Runtime: missing on target 2 → `backup2_missing` and the first target is not blamed; one flipped bit on target 2 → `backup2_tampered` without a download; the same on target 1 → `backup_tampered`; tampered S3 object → `backup2_tampered` (all PASS).
- Records are trusted only from the owner-only PARIS Backup Run rows; the doctype `validate` / `on_trash` guard covers every `kind`, so a forged Copy row is refused like a forged Backup row (B1 checks).

### 3. Restore drill from the second target — OK
- `run_drill` picks the slot with `next_drill_slot` (1, 2, 1 …), reads `success_rows(2)` (Copy rows) for slot 2, and applies the same B1 rules to that target: N1 newest-recorded-backup rule before any download, manifest name + checksum, `is_newest`, `trusted` (name + SHA-256 from the owner-only row), MAC-checked open with `expect_name`, then the same restore runner and `drill_checks`. Runtime: alternation 1,2,1 with a restore from slot 2 PASS; tampered slot 2 → drill FAILS before any restore and alerts; drill from the fake-S3 second target PASS. `drill2_late` alerts when no slot-2 drill succeeded in 70 days (after a first-month grace).

### 4. Quota guard — OK (see m4)
- Before each copy: prune target 2 by its own retention (default 7/4/6 + 48 h intraday), then `quota_allows(used, size + manifest, quota)`; an upload that would pass the quota is **not sent**, the Copy row is Failed with a `quota guard` text, and the owner is alerted. Alert at 80% (`warn`) and when over, once a day. Runtime: 80% alert PASS; refused upload leaves the target unchanged and alerts PASS. Quota default 8 GB (free tier 10 GB), owner-settable (0 < q ≤ 100000).

### 5. Alerts — OK
- A failure on either target, a missing / changed object on either target, quota warn / over, a second target that cannot be read, a late second copy (`backup2_late`), a late slot-2 drill, a failed drill on either slot, and settings changes of type / endpoint / bucket / interval / after-shift / retention shrink all go to the owner (desk notification + Pending WhatsApp row + alert Run row + owner audit row). All runtime checks for these PASS.

### 6. D-104 schedule — OK
- Every `interval_hours` (default 6, 1–24) from the owner's time, plus one after the last shift of all branches closes, never twice for the same slot or close, switchable off; intra-day backups kept 48 h on both targets; late after interval + 2 h. Runtime checks PASS (shift state stubbed for the scenario, plus one check that the real shift query runs).

## Findings

| # | Severity (D-093) | Finding | Suggested fix |
|---|---|---|---|
| m1 | minor | Drill alternation follows the last *attempt*, and the 30-day clock follows the last *success of any slot*. A failed drill on target 1 is followed next day by a target-2 drill that passes and resets the clock, so target 1 is re-tried only ~60 days later; there is no `drill1_late` counterpart of `drill2_late`. Not silent (each failure alerts), but a broken first target can go two months without a passing proof. | After a failed drill, retry the **same** slot next day; add a per-slot "no passing drill in 70 days" alert for slot 1 too. |
| m2 | minor | Some second-location settings change with no owner alert (audit row only): `target2_path`, `s3_prefix`, `s3_region`, `quota2_gb`, and lowering `intraday_hours` (the shrink rule only looks at `keep_*` / `keep2_*`). Default holder is only the owner, but under D-097 a BKP-SETTINGS grantee could move or thin the second copy quietly. (`target_path` of B1 has the same gap.) | Add these keys to the alert list (and treat a lower `intraday_hours` as a shrink). |
| m3 | minor | Nothing checks that the second location is really a different place: `target2_path` may equal `target_path` (then the 7/4/6 prune of slot 2 deletes slot-1 backups in the shared folder), and a Local second target on the same server is accepted with no warning. Owner misconfiguration only. | Refuse `target2_path == target_path` (and S3 equal to the first target); show a warning on the card when the second target is Local. |
| m4 | minor | The quota guard sums `ListObjectsV2` sizes = current objects only. On a Backblaze bucket with the default lifecycle ("keep all versions") a DELETE only hides a file, so hidden versions keep counting against the 10 GB while the guard does not see them. Mitigated: the phone steps (step 4) tell the owner to set "Keep only the last version" and the quota leaves 2 GB headroom; with no card B2 stops instead of charging. Also: the verify-after-upload GET uses the B2 free daily download (1 GB/day): with 4–5 full backups a day this fails once a backup passes ~200 MB (Copy Failed + alert, not silent). | Doc: state both limits next to the quota setting; optionally check the bucket lifecycle / list versions at go-live, and allow a HEAD-plus-ETag verification mode for large backups. |
| m5 | minor (tests) | Attack paths not named in the B2 runtime suite although the code covers them: (a) N1 deletion rollback on the **second** target's drill (delete the newest copy, keep an older one → drill must FAIL); only the 15-min check is tested for a missing copy; (b) a non-owner System Manager calling `frappe.client.get_password` for `s3_secret_key` (refused today only through the WP3 wrapper, tested for `User.password`); (c) a forged Copy row by a non-owner. | Add these three runtime checks (no code change expected). |
| m6 | minor | The copy-failure alert is de-duplicated per backup name, so a long second-target outage sends ~5 WhatsApp alerts a day (one per backup) plus `backup2_late`. | De-duplicate by day ("copy2_failed") like the other alerts; keep the per-backup Copy rows. |
| m7 | minor (doc) | The Arabic phone steps (section 2, step 1) send the owner to a settings screen "مفاتيح المكان الثاني"; this branch has no such screen, only the whitelisted method and the bench function. | Say that the keys are pasted by the bench at go-live (or until the owner screen exists), or build the small form. |
| a1 | advisory | The B2 application key is "Read and Write" (includes delete) and lives on the server next to the Drive credentials: someone who owns the server can delete both locations (ransomware). Out of B2 scope; for B3 / later: B2 Object Lock or a lifecycle that keeps hidden versions N days, and an off-server check of the latest SHA-256 (B1 m1). | Plan item for B3 / go-live. |
| a2 | advisory | Real-service compatibility is not proven in CI (no network by design): SigV4 is checked against the AWS published example, but the fake S3 only checks the credential id, not the signature; the B2 ETag with bucket encryption (SSE-B2) and the region in the signature are unverified. A non-MD5 ETag falls back to size + drill (safe). | Go-live check with the real bucket: one copy, one check, one slot-2 drill, before relying on it. |

## Not in scope / not changed
- B1 minors f1–f3, m2, m3 (RB1_final) remain as they were; B3 (point-in-time) and B4 (replica) are not part of B2 (D-106: study and test only).
- No code or test was changed by this review.

## XB2_1 fixes (24 Dec 2026)
Tests first in fd879b8, code and docs in 8b14f2d; CI on 8b14f2d green (paris-features 51569642659: b1 58/58, b2 66/66; paris-erp 51569657539; paris-pos-api 51569661376).

| # | Status | Commit |
|---|---|---|
| m1 | fixed: same-slot retry after a failed drill; `drill1_late` (70 days, first-month grace) | fd879b8 (tests), 8b14f2d |
| m2 | fixed: target_path, target2_path, s3_prefix, s3_region, quota2_gb alert; lower intraday_hours = shrink | fd879b8, 8b14f2d |
| m3 | fixed: second location equal to the first refused (folder or S3); card warning for a Local second location | fd879b8, 8b14f2d |
| m4 | docs: both limits next to the quota in docs/features/B1.md (English and Arabic steps) | 8b14f2d |
| m5 | fixed (tests only): N1 on the second target's drill, get_password for s3_secret_key by a non-owner System Manager, forged Copy row | fd879b8 |
| m6 | fixed: copy-failure alert once a day (`copy2_failed`) | fd879b8, 8b14f2d |
| m7 | docs: the Arabic steps no longer mention a keys screen | 8b14f2d |
| a1, a2 | advisory, not in this task | - |
