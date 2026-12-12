# RB1 final — independent review of B1 (daily encrypted backup, D-087) after round-3 fix XB1_3

- Reviewer: Claude (D-076 queue, task RXB1_3; D-072 independent review, D-093 severity rule). This review changed no code.
- Reviewed: branch `paris-f-backup` at `e4bdd5b` (XB1_3, on top of `0fa5e02`). I read the full diff `0fa5e02..e4bdd5b`: `backup.py`, `backup_logic.py`, `tests/paris/b1_runtime_attacks.py`, `tests/paris/test_b1_backup.py` and `docs/AGENT_STATUS.md`. I re-read `run_drill`, `check_late`, `scheduled` and `BenchDrillRunner.run`, and the full CI log of the run at HEAD.
- Owner decisions checked on `origin/main`: D-088 to D-099. Only D-092 (CI by name), D-093 (severity) and D-097 (configurable capabilities) apply here. Round 3 adds no permission check. The `BKP-*` capabilities are unchanged and were already confirmed in RB1_r1_r2.

## Verdict: **PASS WITH FIXES**

- The blocker R1 is closed, and CI is green at HEAD with the N1 drill check run and passing.
- I found no security, permission, data-leak or money/stock correctness defect.
- What is left is minor only (see "Minor findings" below). Under D-093 it goes to one fix task and a Sonnet re-check at the end of the phase. It does not block the merge into the phase batch.

## CI at HEAD `e4bdd5b`

| Run | Result |
|---|---|
| `paris-features` 48903294076 | **success**: `unit` success with **131 passed**; `runtime` success with `CHECK paris_features b1_runtime_attacks=PASS checks=58 failed=0 tracebacks=0 exit=0` |
| `paris-erp` 48904085214, `paris-pos-api` 48904088683 | success (static and integration) |

The N1 lines in the runtime log:
```
CHECK b1 N1_fixture_older_backup_passes_the_manifest_check=PASS
CHECK b1 N1_drill_FAILS_and_alerts_when_the_newest_backup_was_deleted_from_the_target=PASS
CHECK b1 N1_daily_check_finds_the_missing_newest_backup_and_alerts=PASS
CHECK b1 N1_with_the_newest_back_in_place_the_drill_and_the_check_are_clean=PASS
CHECK b1 script_finished=PASS
```
All 58 `CHECK b1` lines are PASS. The backend log has no Traceback.

- Secret scan of the HEAD log: I found no `encryption_key` value, no private-key block and no `--db-root-password <value>`.
- As before, the runs were started by hand (workflow_dispatch). That is m3 below.

## Items of `docs/reviews/RB1_r1_r2.md`

| Item | Status | Evidence |
|---|---|---|
| **R1** (blocking): the N1 runtime fixture never reached the N1 check | **Closed** | The fixture now rewrites the older copy's manifest with `L.manifest(old_name, …)` using its own size and SHA-256. A new CHECK proves that the older backup passes `verify_manifest`, so the old F1 refusal can no longer explain the failure. `run_drill` now runs the N1 rule first, before any download: `L.newest_problem(success_rows(), …)` plus `L.is_newest_name`. The error text says "the newest backup is missing or changed…". The assertion is unchanged: the drill returns False, the runner is never called, a WhatsApp row is added and `"newest" in last_error()`. Nothing was weakened. The CHECK is PASS in CI. The later `is_newest` / `trusted` / manifest checks are still in place. |
| N1 (code) | Closed (it was already fixed in code; now proven at runtime) | See R1. `check_late` still alerts `backup_missing` (CHECK PASS). |
| N2 | Closed (unchanged since round 2) | Both N2 CHECKs PASS. |
| m1 | Closed (docs) | Unchanged. |
| **r1**: a drill during a running backup gives a false FAIL | **Closed**, but see minor finding f1 | `run_drill` returns early while a `Backup` row is `Running`. |
| **r2**: storage error text in the alert | **Closed** | The alert now says only "the storage target cannot be read". The detail (first 300 characters) goes to the Error Log, which is not visible to staff. |
| **r3**: `sites/<throwaway>` left if `drop-site` fails | **Closed** | `shutil.rmtree(sites/<self.site>)` runs in the `finally`. `self.site` is always `paris-drill-<random>.localhost`, so this can never remove the live site. |
| m2: step-up is patched, not a real HTTP call | **Open (minor, accepted)** | Recorded in the status note. |
| m3: a push does not start `paris-features` | **Open (queue owner, not B1)** | |
| M9 | Advisory | |

How the tests changed (D-072):
- The only change to an existing test is the added fixture lines in the N1 block, with the reason recorded ("R1 (RB1 round 2)").
- One runtime CHECK and one unit test were added.
- No assertion was removed or loosened.

## Minor findings (not blocking; D-093 one fix task + Sonnet re-check)

- **f1 — a stuck `Running` backup row skips the drill without recording anything.**
  - `run_drill` returns `None` with no Drill row and no alert whenever any `Backup` row is `Running`.
  - Nothing ever closes a `Running` row left behind by a killed worker or a job timeout. One such row therefore blocks every later drill, even when the daily backups after it succeed.
  - This is not silent: after 35 days `check_late` raises the "restore drill is LATE" alert once a day. But the owner is not told why.
  - Suggested fix: ignore `Running` backup rows older than the job timeout (2 h), or mark them `Failed` with an alert. Add a unit/runtime test for the skip.
  - The same gap already existed for a stuck `Drill` row in `scheduled()`.
- **f2 — the N1 fixture is "manifest-genuine", not a separately sealed older backup.**
  - The `.enc` is still the newest file under a new name, so its MAC header binds the newest name.
  - The test is still a correct proof of the N1 refusal: the N1 check runs before any download or `open_file`, and the error must name "newest".
  - RB1_r1_r2 preferred two real `run_backup()` runs with the clock moved. That would also prove that an older backup which is valid in every other way is refused only by N1.
- **f3 — no test covers the r1 skip or the r3 cleanup.** Both are small, fail-closed changes, but they are not covered by tests.
- m2 and m3 are still open (see above). M9 is advisory.

## Re-checked (holds)

- Restore drill: the real `BenchDrillRunner` restore runs in CI with the drill key and with the owner key, and passes.
- Encryption: the encryption key is sealed in the backup, never on the target in clear, and the secret decrypts after restore.
- Tamper and rollback detection: F1 checks, plus N1 in both the drill and the daily check.
- Retention is 14/8/12, scoped to this site.
- Alerts: desk notification, Pending WhatsApp row and audit row.
- Access: owner only with step-up, and `BKP-*` per person (D-097).
- No secret is in the alerts or the CI log.
