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
