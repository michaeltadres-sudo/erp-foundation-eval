# RB1 — independent review of B1 (daily encrypted backup, D-087)

- Reviewer: Claude (D-076 queue, task RB1; D-072 independent review, D-093 severity rule). No code changed by this review.
- Reviewed: branch `paris-f-backup` at `6677548` (B1 commit). Read: `backup.py`, `backup_logic.py`, the two doctypes, `hooks.py` / `capabilities.py` / `exceptions_report.py` changes, `docs/features/B1.md`, both test files; the existing guards B1 relies on (`capabilities.has_capability`, `owner.is_owner`, `integrity.py`, `guarded_methods.py`); Frappe `version-16` source for `new_backup`, `execute_in_shell`, `bench restore` and the 2FA secret storage.
- Owner decisions checked: D-087 (scope), D-088–D-097 on `origin/main` (D-092 CI, D-093 severity, D-097 configurable capabilities).

## Verdict: **FAIL**

Under D-093 a security defect means FAIL. Finding **F1** is one: tamper detection protects only against accidental damage. Someone who can write to the storage target (the Drive-theft case that B1.md itself names) can swap in an older backup, or a forged one, and both the drill and the restore steps accept it. **F2** and **F3** also block go-live: no real restore has ever run, and a restore from these backups loses every encrypted secret, including the owner's 2FA secret. Everything else is minor.

## CI results

| Run | Result |
|---|---|
| `paris-features` | **No run was triggered by the B1 push.** The reviewer started one by hand (workflow_dispatch, run 48814648653, no workflow file edited): **success**. Unit: 22/22 B1 pytest tests pass, and the whole `tests/paris/test_*.py` suite passes. Runtime: `b1_runtime_attacks` **32 checks, 0 failed, 0 tracebacks** on ERPNext 16.60.0. |
| `paris-erp` 48812406999, `paris-pos-api` 48812412471 (dispatched at 15:20) | **failure**: the `static` ruff job fails on 3 F401 errors that B1 added: `paris_backup_settings.py:3` (`frappe` unused), `b1_runtime_attacks.py:5` (`io`), `b1_runtime_attacks.py:137` (`datetime`). See F4. |

Reproduced locally: `pytest tests/paris/test_b1_backup.py` gives 22 passed, and ruff reports the same 3 errors.

## What holds (verified)

- **Encryption and key handling.** The site stores only the owner's public key. The private key comes out of `new_owner_key()` once and is never stored. The runtime checks confirm it is absent from the settings, the backup and the target. The drill key sits in `__Auth`, encrypted with the site `encryption_key`, and that key is redacted in the backup copy of the config. `frappe.client.get_password` is already owner-only (`guarded_methods.py:81`), so a System Manager cannot read the drill key or the Drive credentials. The design is sound: an X25519 sealed box with a random per-file master key, encrypt-then-MAC (HMAC-SHA256 over the header, the recipient blocks, the nonce and all ciphertext), and the MAC checked before any plaintext is written. The X25519 code passes the RFC 7748 vectors. Truncation and bit flips at the header, middle, end and MAC are all caught.
- **No secret in logs or alerts.** Error texts are generic: the drill runner never includes subprocess output. Frappe's `CommandFailedError` carries only stdout/stderr, not the mysqldump command line with `--password=`. The audit row masks the public key as "(key)".
- **Retention.** 14/8/12 with the newest backup always kept. It respects the owner's settings, and the unit and runtime checks are real (they delete on a real folder).
- **Alerts on failure.** Failed backup, failed drill, tampered file, late backup, late drill, stopped job and refused attempts all produce a desk notification, a Pending WhatsApp row, an owner-sensitivity audit row and an urgent line in the digest. A stopped job type is also restored and alerted by the existing `integrity.py` (all PARIS hooks events), so the check-inside-the-stopped-job problem is covered.
- **Owner-only access.** `BKP-VIEW`, `BKP-SETTINGS` and `BKP-DOWNLOAD` go through `has_capability`, which requires the designated owner in his own cookie session with step-up (`stepup.needed()`). The has_permission and query_conditions hooks are owner/Administrator only. Desk or REST saves of the settings are refused even with `ignore_permissions`, and forged Run rows are refused. A System Manager, a cashier and Guest are each refused at all three entry points, and the refusals are logged and alerted (runtime checks). Download returns only the `.enc` file, and the download name is checked against the regex and the list of known backups.
- **Tests are real.** The checks assert behaviour, not just that code ran: the encrypted file has no SQL or tar in clear, the wrong key fails, a tampered file fails, the WhatsApp rows stay Pending, and the attack checks run as the actual users.

## Findings

### F1 — SECURITY (blocking): tamper detection does not stop substitution or rollback on the target
- `run_drill` (backup.py:488-494) and the manual restore steps (B1.md §5) check the `.enc` file only against the `.json` manifest **stored on the same target**. `verify_manifest` (backup_logic.py) does not compare the manifest's `name` with the file name. The SHA-256 kept in the owner-only `PARIS Backup Run` row, which is the only copy an attacker on the target cannot change, is never used to verify anything. The encrypted header does not bind the backup name or date either.
- Reproduced with `backup_logic` alone (script outside the repo):
  1. Copy an old `paris-…-20261201-….enc`/`.json` to `paris-…-20261211-….{enc,json}`. `verify_manifest` returns True. The drill would restore the old backup and PASS, because its `metrics.json` matches the old data. The owner would later restore stale data without knowing.
  2. Anyone holding the two public keys (public by design) seals a forged tar for the owner and drill keys. `verify_manifest` returns True and the drill key opens it. The forged content then goes into `bench restore`.
- Impact: the D-087 tamper detection requirement holds only against accidental damage. Against the threat B1.md names (someone who steals the Drive account) it fails: they can silently replace or roll back the owner's backups.
- Fix: (a) the drill, the download and the restore guide must accept a backup only if its name **and** SHA-256 match a `PARIS Backup Run` Success row. Send the latest SHA-256 to the owner off-target too, e.g. in the status card or a daily message, so a restore after losing the server can still check it. (b) Put the name and creation time inside the MAC-covered header, check them on open, and refuse a mismatch. (c) Optionally sign each manifest with a site signing key whose public half the owner keeps. (d) Add red-first tests for a renamed old backup, a forged backup sealed to the public keys, and a manifest/name mismatch.

### F2 — BLOCKING (core function not shown): no backup has ever really been restored
- `BenchDrillRunner` (`bench new-site` → `restore` → `drill_probe` → `drop-site`) is never executed. CI uses a `StandIn` runner that only checks that the dump text contains `CREATE TABLE` and then returns the **live** site's metrics. So "drill PASS" proves nothing about restorability. The task asks for drill evidence, and there is none.
- The CI stack is the public `frappe_docker` `pwd.yml`, whose MariaDB root login is a fixed test value. A runtime test could set `paris_backup_drill_db_root_*` on the CI site and run the real runner once on fake data. "Needs the database admin login, which CI does not hold" is not accurate for that stack.
- Also unverified with Frappe 16.60: `--no-mariadb-socket` is deprecated in v16 (`--mariadb-user-host-login-scope`). It is still accepted, but this is exactly what one real run would confirm.
- Fix: one real `BenchDrillRunner` run in `b1_runtime_attacks.py`, checking that the throwaway site is gone afterwards, plus one restore with the owner key following B1.md §5. Record both as CHECK lines.

### F3 — BLOCKING (restore correctness / data loss): the backup cannot bring back any encrypted secret
- The backup redacts `encryption_key` from the saved config, and the guide says to set new secrets by hand. But every Password field in `__Auth` (email accounts, integrations, the Drive credentials, the drill key) and the users' **2FA OTP secrets** (Frappe v16 `twofactor.py`: `encrypt(otp_secret)`) are encrypted with that key. After a real disaster restore they cannot be decrypted. The owner's Authenticator code would stop working, so step-up and every owner-only function would be unusable on the restored site.
- The drill cannot catch this, because it sets a new Administrator password and never decrypts anything.
- Fix: put `encryption_key` inside the sealed tar. It is only readable with the owner's key or the drill key, and whoever holds the server already has it. Alternatively, have the owner keep it offline with his key shares. Either way, the drill should check that a known encrypted value decrypts in the restored site. Fix B1.md §5 step 5 to match.

### F4 — CI hygiene (must fix with the above): ruff red
The 3 F401 errors listed under CI results turn `paris-erp` and `paris-pos-api` static red. Also, the B1 push started no `paris-features` run (only the dispatched `paris-erp`/`paris-pos-api` ran). The author's status note says to read it, but it did not exist until this review started it by hand.

### Minor (PASS WITH FIXES class; fix in the same round)
- M1 **Step-up is never tested on a real request.** All owner checks run in `bench console`, where `has_capability` returns True for the bench without step-up. Add an HTTP check: the owner's cookie session without step-up is refused for `save_settings`, `status_card` and `download_backup`, and allowed after step-up.
- M2 **The DB root password is passed in argv** (`bench new-site/restore/drop-site --db-root-password`, backup.py:440-458). Other processes in the container can see it in the process list while the drill runs. Pass it through a temporary common config or the environment if `bench` supports that. Otherwise document it.
- M3 **The throwaway site runs the scheduler.** `bench restore` does not disable it, and the restored System Settings keep it on, so prod jobs run on a copy of the real data during the drill. They are mostly harmless, because the old `encryption_key` is missing. Set `pause_scheduler` in the throwaway site's config before the restore.
- M4 **D-097:** an explicit grant of `BKP-*` to someone other than the owner has no effect, because `_reader` / `has_permission` / `frappe.has_permission(SETTINGS)` stay owner-only. It fails closed, but the "owner can grant per person" promise in B1.md is not true yet. Make the doctype hook read the same capability.
- M5 **Redaction is by key name only.** A secret inside a value (a `redis://:pw@…` URL, for example) under a non-secret key name would be kept, and the drill's config check uses the same function, so it cannot catch it. Also redact values that look like credential URLs.
- M6 **Prune scope:** `backups()` does not filter by site name, so two sites sharing one folder would prune each other's backups.
- M7 **Docs:** `new_owner_key()` needs a bench (Frappe) but the docs say "on the owner's own device". Either give a stand-alone `python3 -I backup_logic` recipe for the owner's machine or correct the wording. `hooks.py:110`: the D-058 comment was moved onto the backup line.
- M8 **Robustness:** `DriveTarget.get` crashes with a TypeError on a missing file (`f` is None). Download loads the whole file into memory (already noted by the author).
- M9 **Advisory:** home-made crypto (SHAKE-256 stream and pure-Python X25519) when Frappe already ships `cryptography`. No break found. Prefer the library primitives (X25519 + HKDF + ChaCha20-Poly1305/AES-GCM) for a format that has to last years.

## Re-review
Fix F1–F4 (with red-first tests for F1 and F3, and a real drill for F2) plus the minor items, then request RB1 round 2 (D-093: at most 2 rounds).
