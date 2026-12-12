# Agent status (branch paris-f-backup)

## B1 — daily encrypted backup (D-087)
Done (committed and pushed to paris-f-backup): `backup_logic.py` (pure: sealed-box encryption, tamper detection, key split, retention, drill checks), `backup.py` (job, Local + Google Drive adapters, drill, alerts, status card, owner-only settings/download), doctypes PARIS Backup Settings / PARIS Backup Run, capabilities BKP-VIEW/BKP-SETTINGS/BKP-DOWNLOAD (D-097), scheduler hook (15 min), digest labels, tests `tests/paris/test_b1_backup.py` + `tests/paris/b1_runtime_attacks.py`, `docs/features/B1.md` (Arabic phone steps + restore + key recovery). Local: 120 pytest pass, audit_static clean.

Left / open:
- The runtime test was NOT run locally (no bench); read the paris-features result with `gh run list -b paris-f-backup` and fix anything it shows (first suspects: `new_backup` keyword names in Frappe 16.60, doctype migrate order).
- Real throwaway-site drill (`BenchDrillRunner`) needs DB admin login in bench-only site config; CI uses a stand-in runner (named so in the check). Must be exercised once on the real server before go-live.
- Google Drive adapter untested live: needs Michael's approval (`paris_backup_drive_approved`) and the service-account JSON set from the bench.
- No desk page / button for the status card yet (API `paris_erp.backup.status_card`, `save_settings`, `download_backup` exist); the owner screen belongs to the owner-home-screen feature (F35).
- Decision for Michael: the drill key lives on the server so the monthly drill can run without him (see docs/features/B1.md).
- Download sends the whole file in memory (fine for small shops; stream it if a backup grows beyond a few hundred MB).

## RB1 — independent review of B1 (D-072 / D-093), 11 Dec 2026
Done: review written in `docs/reviews/RB1.md`. **Verdict: FAIL.** No code changed. paris-features was run by hand (run 48814648653, success: unit pass, b1 runtime 32/32); paris-erp / paris-pos-api static red (3 ruff F401 from B1).
Left for the B1 fix round (then RB1 round 2):
- F1 security: tamper detection only covers accidental damage. A renamed older backup or a forged one sealed to the public keys passes the drill and the restore. Check the name and SHA-256 against the PARIS Backup Run row, and bind the name/time in the MAC-covered header.
- F2: no real restore ever ran (stand-in drill runner only). Run BenchDrillRunner once in CI (the test stack's DB root login is known) and do one owner-key restore.
- F3: encryption_key is not in the backup, so every encrypted secret is lost on restore, including the 2FA OTP secrets (owner locked out of step-up). Seal it into the backup or keep it offline, and add a drill decrypt check.
- F4: fix the 3 ruff errors.
- Minor M1–M9: step-up HTTP test, root password in argv, scheduler on the throwaway site, D-097 grants have no effect, value-embedded secrets, prune across sites, docs wording, Drive get on a missing file, prefer library crypto.

## B1 fix round for RB1 (D-093 round 1), 11 Dec 2026
Done (red-first; unit tests in tests/paris/test_b1_backup.py 30 pass, whole tests/paris/test_*.py 128 pass, ruff E,F,W clean):
- F1: name + time bound into the MAC-covered header (PARISBK2); drill and download accept only a file whose name AND SHA-256 match a Success Run row; manifest name must match; daily Pending WhatsApp line with the SHA-256 and `last_sha256` on the status card (the off-target copy). Optional signed manifest NOT done.
- F2: real BenchDrillRunner run + one owner-key restore added to b1_runtime_attacks.py (CHECK b1 F2_*). Not yet seen green: read `gh run list -b paris-f-backup` (first suspects: `--no-mariadb-socket` on v16, `bench restore` migrate behaviour, db root login "admin" of the CI stack).
- F3: encryption_key sealed inside the backup; throwaway site gets it; drill check `secret` (old drill_checks test fixtures got secret_ok added: reason recorded in the test file, nothing loosened). B1.md section 5 corrected.
- F4: ruff fixed. M1 (patched session kind + step-up, not a real HTTP/passkey call), M3, M4, M5, M6, M7, M8 done. M2 documented only (bench takes the password as an argument). M9 left advisory.
- Old-test edits: only the two drill_checks fixtures (add secret_ok); reason in the test comment.
Left: read the paris-features run and fix what it shows; then request RB1 round 2 (last round, D-093). Download still loads the file in memory.
Result: paris-features run 48819662525 on paris-f-backup = success (unit PASS; b1_runtime_attacks 52 checks, 0 failed, 0 tracebacks), including the REAL BenchDrillRunner drill, the owner-key restore into a throwaway site (both sites confirmed dropped), the secret-decrypt check, and the F1 renamed/forged/manifest attacks. Note: a push to this branch does not start paris-features by itself (dispatch it: `gh workflow run paris-features.yml --ref paris-f-backup`). paris-erp / paris-pos-api static (ruff E,F,W) is clean locally; not re-dispatched. Ready for RB1 round 2.

## RB1 round 1 — independent re-review of B1 (D-072 / D-093), 11 Dec 2026
Done: review written in `docs/reviews/RB1_r1.md`. **Verdict: FAIL.** No code changed. CI at 768cfbb/728848e is green (paris-features 48819662525: unit 128 pass, b1 runtime 52/52 PASS, real BenchDrillRunner drill and owner-key restore included; paris-erp/paris-pos-api 4882123x success). RB1 F1–F4 and M1–M8 are fixed or documented (M2 documented, M9 advisory).
Left for the B1 fix round (then RB1 round 2, the last round under D-093):
- N1 security: if the newest backup is deleted from the target, the drill restores an older trusted file and PASSes, and nothing notices the missing newest file. The drill must restore the newest Success row (name and SHA-256), and the daily job must check that file is still on the target. Add a red-first CHECK.
- N2 data handling: `bench drop-site` moves the throwaway site into `<bench>/archived/sites/`, so every drill leaves plain private/public files plus the encryption_key there. Archive into the drill's temp dir or delete it, and extend the "site is gone" CHECKs to archived/sites.
- m1: the off-target SHA-256 (WhatsApp line) is never sent while the queue is Pending. Fix the B1.md §5 wording or give the owner another way to keep it off the server. m2: the step-up checks are patched, not a real HTTP request. m3: a push does not start paris-features.


## XB1r1_2 (fix round for docs/reviews/RB1_r1.md)
Done: N1 (newest-backup rule in `run_drill` and `check_late`, alert `backup_missing`; pure tests + runtime CHECKs `N1_*`), N2 (drop-site with a private temp `--archived-sites-path` + explicit cleanup; runtime CHECKs `N2_*`), m1 (B1.md owner instruction to copy `last_sha256` off the server weekly). No test weakened; existing F1 checks still hold (their error text still contains "recorded"). Only new tests were added, no old test changed.
Left: m2 (real HTTP step-up call) and m3 (push trigger) not done; M9 advisory. Request RB1 round 2 (last allowed, D-093). Runtime CHECKs not yet seen in CI at the time of writing: read `gh run list -b paris-f-backup`.

## RB1 round 2 — independent re-review of B1 (D-072 / D-093, last round), 11 Dec 2026
Done: review written in `docs/reviews/RB1_r1_r2.md`. **Verdict: FAIL.** No code changed. CI at HEAD 74f8cc2: paris-features 48824268681 = **failure** (unit 130 pass; b1 runtime 57 checks, 2 FAIL: `N1_drill_FAILS_and_alerts_when_the_newest_backup_was_deleted_from_the_target` and `script_finished`); paris-erp / paris-pos-api = success. N1 code is correct (offline reproduction: a genuine older trusted backup is refused by `is_newest`, and `newest_problem` reports the missing newest one). N2 and m1 are fixed. All RB1 F1–F4/M* items still hold.
Left (the only blocker):
- R1: the N1 runtime fixture copies the newest backup's manifest under the old name, so the drill stops at the F1 manifest-name check (error has no "newest") and never reaches the N1 check. Make the older backup genuine (its own manifest and seal), keep the assertion, and confirm a green paris-features run. This is test-only; no production change and no weakened check.
- Minor: r1 drill during a running backup gives a false FAIL alert; r2 the check_late alert includes storage error text; r3 sites/<throwaway> stays if drop-site itself fails. m2 and m3 from RB1_r1 are still open; M9 is advisory.
- This was the last D-093 round: escalate to the queue owner / Michael. Recommendation: accept once R1 is fixed and CI is green, with no further full round.

## XB1_3 (round 3 fix for docs/reviews/RB1_r1_r2.md)
Done: R1 fixed in code and test. `run_drill` now checks the newest RECORDED backup first (`L.newest_problem` + `L.is_newest_name`, before any download), so a deleted, truncated or replaced newest backup fails the drill with an error naming the "newest" backup and raises the owner alert; the later manifest, `is_newest` and `trusted` checks stay. The runtime fixture now makes the older backup pass the manifest check (own name, size, checksum) so only N1 can stop it (new CHECK `N1_fixture_older_backup_passes_the_manifest_check`); no check weakened. Minor r1 (drill skipped while a Backup row is Running), r2 (check_late alert has a generic text; detail goes to the error log), r3 (`sites/<throwaway>` removed in the drill `finally`) done. New unit test `test_RB1r3_is_newest_name_*`. Unit: 131 pass locally, ruff clean.
Left: read `gh run list -b paris-f-backup` for the paris-features result at the new HEAD (started by hand if a push does not start it). m2 (real HTTP step-up call), m3 (push trigger) and M9 stay open.

## RXB1_3 (final independent review of B1 after XB1_3)
Done: docs/reviews/RB1_final.md, verdict **PASS WITH FIXES**. paris-features 48903294076 is green at e4bdd5b (unit 131 passed; runtime b1 58/58 PASS, including N1_drill_FAILS_and_alerts_when_the_newest_backup_was_deleted_from_the_target and script_finished; no Traceback; no secret in the log). R1, N1, N2, m1, r1, r2 and r3 are closed. No code changed in this review.
Left (minor, D-093: one fix task plus a Sonnet re-check at the end of the phase): f1 a stuck Running backup row blocks every drill with no row and no cause given (only the 35-day drill_late alert); f2 the N1 fixture is not a separately sealed older backup; f3 no test for the r1 skip or the r3 cleanup. m2 (real HTTP step-up) and m3 (push trigger, queue owner) are still open; M9 is advisory.
