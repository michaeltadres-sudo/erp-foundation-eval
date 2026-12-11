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
