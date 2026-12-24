# RB2_r1 — independent re-review (round 1) of B2 (backup second location), after XB2_1

- Reviewer: independent review agent (D-072); did not write B2 or the XB2_1 fixes. No code or test changed in this review.
- Branch `paris-f-backup` at `e97990e`. Base before the fixes: `301f79f`. Fix commits: `fd879b8` (tests only: `tests/paris/b2_runtime_attacks.py`, `tests/paris/test_b2_second_target.py`), `8b14f2d` (code: `backup.py`, `backup_logic.py`; docs: `docs/features/B1.md`), `e97990e` (docs only: `AGENT_STATUS.md`, `RB2.md`).
- Whole diff `301f79f..e97990e`: 7 files, +291 / -11. Nothing outside B2 / its docs changed (no B3, B4, B6, POS or permission file touched).
- Read: the first review `docs/reviews/RB2.md`, the full diff, and around it in `backup.py`: `apply_settings`, `alert` (dedupe), `_second_copy`, `get_target` / `get_target2`, `LocalTarget.names`, `backups`, `last_drill` / `run_drill`, the drill trigger in the 15-minute job, `check_late`, `second_card`.

## Verdict: **PASS**

All RB2 findings m1–m7 are fixed (m4, m7 as documentation, as RB2 suggested). No security, permission, data-leak or money/stock correctness defect was found (D-093). The new observations below are nits / advisory only and do not need a fix task.

## CI evidence (read with `gh api .../actions/runs/<id>/jobs` and the job logs)

| Workflow | Run | Commit | Jobs | Result |
|---|---|---|---|---|
| paris-features | 51569642659 | 8b14f2d | runtime 159384879918, unit 159384880518 | success |
| paris-erp | 51569657539 | 8b14f2d | integration, static | success |
| paris-pos-api | 51569661376 | 8b14f2d | static, integration | success |

- Numbers confirmed in the logs: unit `352 passed`; `b1_runtime_attacks=PASS checks=58 failed=0 tracebacks=0`; `b2_runtime_attacks=PASS checks=66 failed=0 tracebacks=0`; b3 62, b4 112, b6a 34, b6p 28, h2 29, all `failed=0 tracebacks=0`.
- Compared with the base CI run on `301f79f` (paris-features 49712298296): unit 347 → 352 (+5 new unit tests); b2 45 → 66 (+21 new checks, all named `m1_…` … `m6_…`, all PASS); b1, b3, b4, b6a, b6p, h2 counts identical. Every CHECK name present in the base runtime log is still present and PASS in the new one (0 missing, 21 new).
- **Fake key values not in any log**: all six job logs searched for `FAKEKEYID` and `fake-secret-value`: 0 hits.
- The `=FAIL` lines in the paris-pos-api integration log are the existing `NEGCTL` negative controls (feature switched off must fail), wrapped in a passing `feature_off_F_check_fails=PASS`; not a regression.
- Locally on `e97990e`: `pytest tests/paris/test_*.py` (without `test_pos_api.py`) → **352 passed**; `ruff check --select E,F,W --ignore E501` on the four changed Python files → clean.

### `audit_static.py` claim — verified
- `audit_static.py` prints the same four CHECK lines on `301f79f` (worktree `/tmp/xb2base`) and on `e97990e`: the outputs are **byte-identical**, including `every_whitelisted_method_has_a_permission_gate=FAIL` with the same 14 methods (alert_mail, backup, binlog, replica).
- Cause: the script only knows a fixed set of gate names (`GATES` in the script); the backup methods are gated by `_need("BKP-SETTINGS", …)` + `_require_reader()`, which are not in that set. Checked by hand for the four backup methods: each calls `_require_reader()` (and `save_settings` / `save_second_target_secrets` `_need(...)` first). Pre-existing script limitation, not introduced or changed by XB2_1. This check is not run in CI.

## No test or CHECK loosened
- `git diff 301f79f..HEAD -- tests/`: **0 removed or changed lines**, only additions (+114 runtime, +50 unit).
- **New unit tests are real**: run against the base code they fail (5 of 5). Stronger: on a copy of `e97990e`, five single mutations of the fix each turn exactly one new test red: (1) drop the same-slot retry in `next_drill_slot`; (2) drop `s3_region`, `quota2_gb` from `SETTINGS_ALERT_KEYS`; (3) drop `intraday_hours` from the shrink prefixes; (4) drop the `realpath/abspath` normalisation in `_place`; (5) drop the first-month grace in `slot_drill_late`.
- **New runtime checks are real** (read; they need a bench, so proven by CI only): m1 expects drill slots `[1, 1, 2]` (the old rule gives `[1, 2, 1]`); m6 expects 2 Failed Copy rows and no second alert the same day (the old per-backup-name dedupe sends a second one, as the two backups have different names); m2 expects a new Pending WhatsApp row naming the key (the old code wrote only an audit row for these keys); m3 expects `ValidationError` and the setting unchanged. The m5 checks are coverage of code that already existed (RB2 said so: "no code change expected"); the get_password check has a positive control (the same wrapper reads the secret on the bench), so it does not pass because the route is broken.

## RB2 findings — each confirmed

| # | RB2 finding | Status | Evidence |
|---|---|---|---|
| m1 | Alternation follows the last attempt; a pass on target 2 resets the clock of a broken target 1; no `drill1_late` | **Fixed** | `backup.last_drill()` returns (slot, passed) of the last finished drill; `next_drill_slot(..., last_ok=False)` returns the same slot (1 or 2), falls back to 1 when there is no second target; the 15-minute job still allows at most one retry per 24 h (`failed_today`). `check_late` adds `drill1_late` (Drill Success with `target_slot` null/0/1, grace measured from the first successful Backup) next to `drill2_late`; both use `L.slot_drill_late` (70 days, 35-day grace; `drill2_late` logic is the same as before). Unit + runtime checks PASS. |
| m2 | `target2_path`, `s3_prefix`, `s3_region`, `quota2_gb`, lower `intraday_hours`, `target_path` changed with an audit row only | **Fixed** | `L.settings_change_alerts(changed)`: the old key list is kept whole and extended with `target_path`, `drive_folder_id`, `target2_path`, `s3_region`, `s3_prefix`, `quota2_gb`; `intraday_hours` added to the shrink prefixes; switching the job off still alerts. Runtime: each of the six keys alerts the owner and the alert names the key; a higher `intraday_hours` does not alert. |
| m3 | Second location may equal the first; Local second target accepted with no warning | **Fixed** | In `apply_settings`, when any location key is saved, `L.same_location(_location(after, 1), _location(after, 2))` refuses the same place: Local folders compared after `abspath` + `realpath` (so `..`, a trailing `/`, symlinks and the default folders are resolved; the defaults in `_location` are the same as in `get_target` / `get_target2`), S3 by endpoint (case, trailing `/`) + bucket + prefix (outer `/`). Both directions are refused (second moved onto first, first moved onto second). `second_card` carries a `warning` for a Local second location and none for S3. The error and warning texts contain no setting value. Runtime checks PASS. |
| m4 | Quota guard sees current objects only; verify download uses the 1 GB/day free tier | **Fixed (doc)** | `docs/features/B1.md`: both limits stated next to the quota, in English and in the Arabic phone steps (keep only the last version; ~200 MB per backup with 4–5 a day; Failed + alert, nothing charged). As RB2 suggested; no code expected. |
| m5 | Three attack paths not named in the runtime suite | **Fixed (tests)** | (a) second target's drill with its newest copy deleted and an older one kept → FAIL before any restore, error says newest, owner alerted; (b) non-owner System Manager calling the `override_whitelisted_methods` wrapper of `frappe.client.get_password` for `s3_secret_key` on a request route → PermissionError, secret not returned; bench positive control reads it; (c) forged Copy row by a non-owner with `ignore_permissions` → PermissionError, no row. All PASS. |
| m6 | Copy-failure alert de-duplicated per backup name (~5 a day in an outage) | **Fixed** | `_second_copy` alerts with `dedupe="copy2_failed"`; `alert()` keys the dedupe by day (`paris_backup_alert:{dedupe}:{today}`, 24 h). Each failed copy still writes its own Failed Copy row (runtime: 2 rows, 1 alert). |
| m7 | Arabic steps point to a keys screen that does not exist | **Fixed (doc)** | Arabic section 2 step 1 now says there is no screen yet and the keys are put in from the server at go-live. |
| a1, a2 | advisory (delete-capable key on the server; real-service compatibility) | Not in scope of XB2_1 | Unchanged; still go-live / B3 items. |

## Task checks (RB2r1), re-run on the fixed code

1. **Secrets handling — OK.** The key fields are still not in `EDITABLE` (so not in `changed` / `shown`, the new settings alerts cannot carry them); the new texts (m3 error, card warning, `copy2_failed` alert) carry no key; every alert subject still passes `L.scrub` with the current secret values; CI logs have 0 hits for the fake values; the m5 (b) attack confirms `frappe.client.get_password` is owner-only for `s3_secret_key`. Owner-only refusals for System Manager, cashier and Guest still PASS.
2. **Independent verification per target — OK.** `_put_verified` / `_target_problems` unchanged; the related b2 checks unchanged and PASS.
3. **Drills from the second target — OK and stronger.** Alternation after a pass unchanged; after a failure the same target is retried; N1 on the second target now has its own runtime check; `drill1_late` / `drill2_late` per target.
4. **Quota guard — OK.** Code unchanged; limits now documented (m4). A quota-guard refusal is a copy failure and shares the daily `copy2_failed` alert (see a4).
5. **Alerts — OK.** Wider settings alert list; once-a-day copy-failure alert.
6. **All B1 checks still green — OK.** b1 58/58 with the same names as before; B3, B4, B6 (b6a, b6p) and H2 counts unchanged and all PASS.

## New observations (no fix needed for this verdict)

| # | Severity (D-093) | Observation | Suggestion |
|---|---|---|---|
| n1 | nit | `backup.last_drill_slot()` is no longer called anywhere (replaced by `last_drill()`). | Remove at the next touch of `backup.py`. |
| n2 | nit (tests) | `drive_folder_id` was added to the alert keys (AGENT_STATUS says so) but no unit or runtime check names it. | Add it to the unit loop in `test_second_location_and_first_path_changes_alert_the_owner`. |
| a3 | advisory | The same-place check (m3) runs only when a location setting is saved. Settings stored before this fix are not re-checked by `check_late` or before a copy. A second folder *inside* the first (or the reverse) is accepted; this is not a deletion risk (Local listing is not recursive and names are matched by pattern and site), and the card's same-server warning covers it. | Optional: also flag `same_location` in `check_late` at go-live. Fake data only now, so no impact. |
| a4 | advisory | `copy2_failed` is one key per day for every cause (quota-guard refusal, network, checksum). If a quota refusal is the first failure of the day, a later failure of another kind that day sends no new alert; it is still recorded (Failed Copy row), the quota has its own daily `warn` / over alerts, and `backup2_late` fires after interval + 2 h. Matches what RB2 m6 asked for. | None needed; optionally include the failure kind in the dedupe key. |

## Not changed by this review
- No code, test or setting was changed. Only this file was added.
