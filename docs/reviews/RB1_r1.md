# RB1 round 1 — independent re-review of B1 (daily encrypted backup, D-087)

- Reviewer: Claude (D-076 queue, task RB1r1; D-072 independent review, D-093 severity rule). No code was changed by this review.
- Reviewed: branch `paris-f-backup` at `728848e`. The fix round is `ec8e000..728848e` on top of the RB1 review commit `87a3a29`. Read the full diff of `backup.py`, `backup_logic.py`, `hooks.py`, the settings doctype, `docs/features/B1.md`, `docs/AGENT_STATUS.md` and both test files; `capabilities.has_capability`; and Frappe `version-16` `frappe/commands/site.py` (`drop-site`).
- Owner decisions checked on `origin/main`: D-088–D-098 (D-092 CI by name, D-093 severity and at most 2 rounds, D-097 configurable capabilities).

## Verdict: **FAIL**

Every RB1 finding (F1–F4, M1–M8) is fixed or properly documented, and the real restore drill now runs green in CI. Two new defects remain. Under D-093 any security or data-handling defect means FAIL:

- **N1 (security):** rollback by deletion is still silent. If someone deletes the newest backup from the storage target, the drill restores an older file and reports PASS.
- **N2 (data handling):** every real drill leaves a plain copy of the restored files, plus the site encryption key, in `<bench>/archived/sites/`, and nothing ever removes it.

Both fixes are small (see below). This is round 1, so one more round is allowed (D-093).

## CI results

| Run | Commit | Result |
|---|---|---|
| `paris-features` 48819662525 | `768cfbb` (HEAD `728848e` differs only in `docs/AGENT_STATUS.md`) | **success**. Unit: 128 passed. Runtime: `b1_runtime_attacks` printed **52 CHECK lines, all PASS, 0 FAIL**, including `script_finished=PASS`. The server-error step shows no Traceback. |
| `paris-erp` 48821236647, `paris-pos-api` 48821240681 | `728848e` | **success** (the static ruff job is green again) |
| `paris-features` 48817253906, 48818513436 | `ec8e000`, `9c6b460` | failure. These were intermediate runs and were fixed by `9c6b460`/`768cfbb`; the author recorded the reason for each test change in the commit message. |

Reproduced locally: `pytest tests/paris/test_*.py` gives 128 passed. `ruff check --select E,F,W` on the B1 files: all checks passed.

As before, a push alone did not start `paris-features`; every run was dispatched by hand. The status note says this.

The CI log contains no secret: no `encryption_key` value, and no password apart from the published frappe_docker test DB login (`admin`), which is in the test source and is not a PARIS secret.

## RB1 findings: status

| RB1 finding | Status | Evidence |
|---|---|---|
| **F1** rename, forgery or copied manifest passes the tamper check | **Fixed for substitution**; the deletion-rollback part is still open (see N1) | `L.trusted()` accepts a file only if a Success `PARIS Backup Run` row has the same name **and** the same SHA-256. Both `run_drill` (backup.py:569) and `download_backup` (backup.py:685) use it. `verify_manifest(…, name)` refuses a manifest from another backup. The name and creation time are in the MAC-covered header (`PARISBK2`), and `open_file(expect_name=)` refuses a renamed file after the MAC check. Runtime CHECKs pass: `F1_old_backup_copied_to_a_newer_name_is_refused_by_the_drill_and_alerts`, `F1_forged_backup_sealed_to_the_public_keys_is_refused`, `F1_manifest_of_another_backup_is_refused`, `F1_renamed_old_backup_with_rewritten_manifest_is_refused`, both download refusals, and `F1_after_removing_the_attacks_the_real_backup_is_accepted_again`. |
| **F2** no real restore had ever run | **Fixed** | The real `BenchDrillRunner` runs in CI: it creates a throwaway site, runs `restore`, runs `drill_probe` and then `drop-site`. One more restore is done with the **owner** key, following B1.md §5. CHECK lines: `F2_real_BenchDrillRunner_drill_with_the_drill_key_PASSES`, `F2_restore_with_the_owner_key_into_a_throwaway_site_passes_the_checks`, `F2_the_restored_site_decrypted_a_stored_secret_with_the_backed_up_key`. This is real drill evidence on ERPNext 16.60.0. (The "site is gone" checks look only at `sites/`; see N2.) |
| **F3** `encryption_key` not in the backup | **Fixed** | `secrets__secrets.json` is inside the sealed tar and contains only `encryption_key` (`SECRET_PARTS`). The config copy is still redacted. The throwaway site receives the key in its own `site_config.json`. The drill fails with `secret` unless the stored drill key decrypts and matches the public key in the settings. CHECK lines: `F3_encryption_key_is_in_the_sealed_backup`, `F3_encryption_key_is_not_on_the_target_in_clear`. B1.md §5 step 5 is corrected. |
| **F4** ruff red | **Fixed** | `paris-erp` and `paris-pos-api` static are green at `728848e`. |
| M1 step-up never tested on a request | **Fixed, partly** | Checks were added for the owner's cookie session with and without step-up at all three entry points. They patch `auth_method` and `stepup.needed` rather than make a real HTTP and passkey call; the author states this. Accepted as minor. |
| M2 DB root password in argv | **Documented** | `bench` accepts it only as an argument. There is a comment in the code and a note in B1.md. Accepted. |
| M3 scheduler on the throwaway site | **Fixed** | `pause_scheduler: 1` is written into the throwaway site's config before the restore. |
| M4 D-097 grant has no effect | **Fixed** | `_reader` reads any `BKP-*` capability through `has_capability`. A grantee of `BKP-VIEW` gets the card only; settings stay refused and a System Manager stays refused (runtime CHECKs M4). The doctype has no role permissions, so the `has_permission` hook cannot widen access beyond what the endpoints allow. |
| M5 secrets inside values | **Fixed** | `CRED_URL` redacts URLs that carry a password, whatever the key name. |
| M6 prune across sites | **Fixed** | `name_belongs()`; runtime CHECK `M6_backups_of_another_site_are_not_listed_or_pruned`. |
| M7 docs and stand-alone tool | **Fixed** | `python3 -I backup_logic.py keygen\|open` runs without Frappe and reads the key through `getpass`, so it is never on the command line. The `hooks.py` comment is fixed. |
| M8 Drive `get` on a missing file | **Fixed** | Raises `FileNotFoundError`. Download still reads the whole file into memory (noted). |
| M9 home-made crypto | **Open (advisory)** | Unchanged, as allowed. The version byte in the magic leaves room for a later format. |

Old-test changes: two `drill_checks` fixtures in `test_b1_backup.py` gained `secret_ok: True`, and the reason is recorded in the test. The stand-in runner in the runtime file now reports `secret_ok`. No attack test was weakened (D-072).

## What still holds (re-checked)

- **Key handling.** The owner's private key is never on the site. The drill key is stored in `__Auth` and `get_password` is owner-only. The encryption key travels only inside the sealed file, and the CHECK lines show it is absent from the target in clear. `queue_whatsapp` carries only the backup name and the SHA-256 of the encrypted file.
- **Alerts.** A failed backup, a failed drill, a tampered file, an untrusted download, a late backup or drill, a stopped job and a refused attempt each produce a desk notification, a Pending WhatsApp row and an audit row.
- **Owner-only access with step-up.** Unchanged and re-tested: the System Manager, the cashier and Guest are each refused at all three entry points, and settings saves and forged Run rows are refused even with `ignore_permissions`.

## New findings

### N1 — SECURITY (blocking): rollback by deleting the newest backup is not detected, and the drill PASSes on stale data
- `run_drill` restores the newest file **listed on the target** (`name = items[-1][0]`, backup.py:560). `L.trusted()` (backup_logic.py:288) accepts **any** Success row with a matching name and SHA-256, not only the newest one. Nothing compares the newest file on the target with the newest Success row. The drill also checks the restore only against the backup's **own** `metrics.json`, so an old backup passes.
- The lateness check (`check_late`) and the status card read only the `PARIS Backup Run` rows. A file that disappears from the target after its upload check is never noticed.
- Scenario (the Drive-theft threat named in B1.md): the attacker deletes each new `.enc`/`.json` pair after it is uploaded. Every day the site records "backup OK" and the card shows a fresh `last_success` and `last_sha256`. The monthly drill restores a weeks-old file and reports **PASS**. On the day of a disaster the owner finds only old data. This is the "silently roll back the owner's backups" case from RB1 F1, now done by deletion instead of renaming.
- Reproduced with `backup_logic` alone (script outside the repo): there are two sealed backups with Success rows; the newest `.enc` is deleted; the file the drill picks is the older one, and `trusted()` returns **True** while the newest Success row names the deleted backup.
- Fix:
  1. In `run_drill`, require that the file it restores is the newest `Backup` Success row, by both name and SHA-256. Otherwise fail and alert ("the newest backup is missing from the storage target").
  2. In the daily job, or in `check_late`, confirm that the newest Success backup is still on the target, with its size or SHA-256 matching. Alert if it is missing.
  3. Add a red-first runtime CHECK that deletes the newest pair and expects the drill to FAIL with an alert.

### N2 — DATA HANDLING (blocking): each real drill leaves a plain copy of the restored files and the encryption key in `archived/sites/`
- `BenchDrillRunner` cleans up with `bench drop-site <site> --force --no-backup` (backup.py:519). In Frappe `version-16` (`frappe/commands/site.py` `_drop_site`, lines 1089–1096), drop-site **moves** the site folder to `<bench>/archived/sites/` and does not delete it. `--no-backup` only skips the database dump. So after every drill, `archived/sites/paris-drill-…/` keeps:
  - the restored **private and public files**, in plain form;
  - a `site_config.json` that holds the `encryption_key` B1 now copies into it (F3).
- Nothing removes these folders, so they collect once a month. That contradicts the module's promise (backup.py:9: "The plain files exist only in a private temporary folder and are deleted in a `finally`"). It also outlives the owner's retention: files he deleted from the live site stay in old drill copies.
- The CI checks `F2_throwaway_site_is_gone_*` test only `sites/<name>`, so they pass while the copy sits in `archived/sites/`.
- The data stays on the same server as the live site, so this is not an off-box leak. It is still an uncontrolled, ever-growing copy of private data and of the key, which D-093 classes as a data-leak defect.
- Fix:
  1. Pass `--archived-sites-path` pointing at a folder inside the drill's private temporary directory, which is already removed in a `finally`, or remove `archived/sites/<throwaway>` explicitly after the drop.
  2. Extend the two CHECK lines to assert that no `paris-drill-*` folder exists under `<bench>/archived/sites/` either.

### Minor (PASS WITH FIXES class; fix in the same round)
- **m1 — the off-target checksum does not reach the owner yet.** The "backup OK … sha256 …" line is a Pending WhatsApp row and is not sent until the sending service is decided. B1.md §5 tells the owner to compare the SHA-256 with "the daily WhatsApp message" before a restore. After the server is lost, that message does not exist. The other copy is `last_sha256` on the status card, which is also on the server. Until WhatsApp sending exists, B1.md should tell the owner to copy the latest SHA-256 off the server, for example to note the card's `last_sha256` weekly; or B1 should send it by e-mail. Without this, a forged file sealed to the public keys cannot be detected by `backup_logic.py open` after a total loss: the header name is chosen by whoever seals the file. This does not block, because the on-site paths (drill and download) are protected and the doc wording is the gap.
- **m2 — the M1 step-up checks are patched, not a real request.** Accepted as stated. A real cookie-session HTTP call without step-up (expecting 403) would still be cheap to add.
- **m3 — no CI run starts on push** (D-092 lists `paris-audit`/`paris-d075` as triggers). This is noted for the queue owner, not for B1.

## Re-review
Fix N1 and N2 with red-first runtime CHECKs, and the m1 wording. Then request RB1 round 2, the last round allowed (D-093).
