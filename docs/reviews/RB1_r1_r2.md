# RB1 round 2 — independent re-review of B1 (daily encrypted backup, D-087)

- Reviewer: Claude (D-076 queue, task RB1r1r2; D-072 independent review, D-093 severity rule). This review changed no code.
- Reviewed: branch `paris-f-backup` at `74f8cc2` (the fix round for `docs/reviews/RB1_r1.md`, on top of `727d29a`). Read: the full diff of `backup.py`, `backup_logic.py`, `docs/features/B1.md`, `docs/AGENT_STATUS.md`, `tests/paris/test_b1_backup.py` and `tests/paris/b1_runtime_attacks.py`; `run_drill`, `check_late`, `scheduled`, `BenchDrillRunner` and the storage adapters; the CI logs of the run at HEAD.
- Owner decisions checked on `origin/main`: D-088–D-098 (D-092 CI by name, D-093 severity and at most 2 rounds, D-097 configurable capabilities, D-098 not relevant to B1).

## Verdict: **FAIL**

**CI is red at HEAD.** The one runtime attack check that was meant to prove the N1 security fix fails (`N1_drill_FAILS_and_alerts_when_the_newest_backup_was_deleted_from_the_target=FAIL`, so `script_finished=FAIL`).

I checked the **code** separately and it does close N1 (see below). But the attack test for this security fix never reaches the new code path. A red merge gate on a security attack test cannot pass under D-072/D-093.

The cause is in the **test fixture only** (finding R1). The fix is small and needs no production code change. N2 and m1 are fixed. No other security, permission or data-leak defect was found.

This was the last round allowed by D-093, so the result goes to the owner or queue owner. My recommendation: let the author fix the fixture in R1 and confirm a green `paris-features` run. The reviewer, or Michael, can then accept that run without another full review round, because nothing else is open.

## CI results

| Run | Commit | Result |
|---|---|---|
| `paris-features` 48824268681 | `74f8cc2` (HEAD) | **failure**. Unit: **130 passed**. Runtime `b1_runtime_attacks`: **57 checks, 2 FAIL** (`N1_drill_FAILS_and_alerts_when_the_newest_backup_was_deleted_from_the_target`, `script_finished`), 0 tracebacks, no server Traceback. All other checks PASS: every F1/F2/F3/M* check, the real `BenchDrillRunner` drill, the owner-key restore, and both new N2 checks. |
| `paris-erp` 48824294257, `paris-pos-api` 48824299704 | `74f8cc2` | success (the static ruff job is green) |

- The status note on the branch still says the runtime checks were "not yet seen in CI". The author did not read the red result.
- As before, every run was started by hand (workflow_dispatch). A push alone does not start `paris-features`.
- Secret scan of the HEAD CI log: no `encryption_key` value, no private or drill key, no `--db-root-password <value>`.

## RB1_r1 findings: status

| Finding | Status | Evidence |
|---|---|---|
| **N1** rollback by deleting the newest backup | **Fixed in code. The runtime evidence is RED** (see R1) | `run_drill` now requires `L.is_newest(success_rows(), name, sha256)`: the file restored must be the newest `Backup` Success row, by name **and** SHA-256. `check_late`, which runs every 15 minutes from `scheduled()` with a once-a-day dedupe, calls `L.newest_problem()` and alerts `backup_missing` if the newest recorded backup is missing from the target or has a different size. A target that cannot be read also alerts. Unit tests `test_N1_*` pass. I reproduced it **offline** with `backup_logic` alone (script outside the repo): two genuine sealed backups, each with its own manifest and Success row; I deleted the newest pair. The result: `verify_manifest`=True and `trusted`=True (the old gap), but `is_newest`=**False** and `newest_problem` = "the newest backup … is missing from the storage target". So the drill would refuse and alert. The runtime CHECK `N1_daily_check_finds_the_missing_newest_backup_and_alerts` is PASS in CI. |
| **N2** drill copy and encryption key left in `archived/sites/` | **Fixed** | `drop-site` gets `--archived-sites-path <private 0700 temp dir>`, the folder is removed in a `finally`, and `archived/sites/<throwaway>` is also removed explicitly. The real drill and the owner-key restore both ran in CI. `N2_no_copy_of_the_drill_site_is_left_in_archived_sites_after_the_real_drill=PASS` and `N2_no_copy_of_the_owner_key_drill_site_is_left_in_archived_sites=PASS`, so Frappe 16 accepted the option. |
| **m1** off-target checksum | **Fixed (docs)** | B1.md tells the owner to copy `last_sha256` from the status card off the server every week, and to compare it with `sha256sum` before restoring after a total loss. |
| m2 step-up checks are patched, not a real HTTP call | Open, accepted as minor (stated in the status note) | |
| m3 no CI run on push | Open, for the queue owner (not B1) | |

## RB1 findings (round 1): still fixed

I re-checked these at HEAD and every CI check for them is PASS:

- **F1**: substitution, forgery and copied manifests are refused, and so is a download of an untrusted file.
- **F2**: the real `BenchDrillRunner` drill passes, the owner-key restore passes, and the throwaway sites are gone.
- **F3**: the `encryption_key` is sealed inside the backup and is never on the target in clear; the restored site decrypts a stored secret.
- **F4**: ruff is green.
- **M1, M3–M8**: fixed. **M2**: documented. **M9**: advisory, unchanged.

## Re-checked (holds)

- **Restore really works (drill evidence):** the real restore into a throwaway site runs on ERPNext 16.60.0 in CI with both the drill key and the owner key. It then checks the metrics and decrypts a stored secret.
- **Encryption and key handling:** the site holds only the public key. The drill key is in `__Auth`, and `get_password` is owner-only. The encryption key is only inside the sealed file. Nothing secret is in the CI log, the target or the config copy.
- **Tamper detection:** the MAC-covered header binds the name and time; the trusted copy of the checksum is the owner-only Run row; the drill now also requires the newest backup.
- **Retention:** 14/8/12, newest kept, scoped to this site only.
- **Alerts:** failed backup, failed drill, tampered file, untrusted download, late backup or drill, missing newest backup, stopped job and refused attempts. Each gives a desk notification, a Pending WhatsApp row and an audit row.
- **Owner-only access with step-up, and D-097:** System Manager, cashier and Guest are refused at the settings, the card and the download. A `BKP-*` grant per person works, and the settings stay with the owner.
- **No secret leak:** the alert texts carry no subprocess output and no credentials.
- **Tests are real, and no attack test was weakened:** only new tests were added in this round, and no old test was changed.

## New findings

### R1 — BLOCKING (attack test of a security fix is red; CI red): the N1 runtime fixture never reaches the N1 check
- Location: `tests/paris/b1_runtime_attacks.py`, the "RB1r1 N1" block (around line 175).
- What the fixture does:
  1. It builds the "older backup" `old_name` by **copying the newest backup's `.enc` and `.json`**, so the manifest inside still says `"name": <newest name>`.
  2. It deletes the newest pair.
- What the drill then does: it picks `old_name`, and `L.verify_manifest(enc, mtext, old_name)` returns **False** (the RB1 F1 manifest-name check). The drill fails with "the backup does not match its stored checksum …". That error contains no "newest", so `"newest" in last_error()` is false and the CHECK fails.
- I reproduced it offline: with this copy, `verify_manifest(…, old_name)` = False.
- Result: the drill does refuse, but for the old F1 reason. The new `is_newest` refusal is never exercised at runtime. The test was not seen red-then-green for the right reason.
- Fix (test only, nothing weakened):
  - Make the older backup **genuine**, so it passes every older check and only N1 can stop it. One way: run `B.run_backup()` twice with the clock moved. Another: rewrite the copied manifest with `L.manifest(old_name, …)`. The second works because `is_newest` runs before `open_file`, but a genuine sealed old backup is the better test.
  - Keep the assertion that the error names the newest backup.
  - Re-run `paris-features`, read the result, and update the status note.

### Minor (not blocking)
- **r1:** a drill that starts while a backup upload is still running sees a newer file with no Success row yet. It fails with a false alert. It fails closed and is rare, because the drill starts at 04:00 or later and needs a finished backup. Option: skip the drill while a `Backup` row is `Running`.
- **r2:** the `check_late` alert includes up to 120 characters of the storage error text (`cstr(exc)`). Drive client errors carry URLs and status text, not credentials, and the same pattern was already accepted for backup failures. A generic text would still be safer.
- **r3:** if `drop-site` itself fails, `sites/<throwaway>` (with the encryption key) stays until someone removes it. The drill then fails and alerts, so it is not silent. Option: remove `sites/<throwaway>` in the same `finally` if it still exists.
- m2 and m3 from RB1_r1 are still open (see above). M9 is advisory.

## What is needed to close RB1
Fix R1 in the test (no production code change and no weakened check), then confirm one green `paris-features` run at the new HEAD: all `CHECK b1` lines PASS, including `N1_drill_FAILS_and_alerts_when_the_newest_backup_was_deleted_from_the_target` and `script_finished`. r1–r3 can go with it or later.
