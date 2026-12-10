# OWNER LAB phase 1 - status notes (D-074)

Branch `paris-lab`, created from `paris-audit` @ 48345e6. Newest note last. Each note: what is done, what is next.

- 10 Dec 2026: branch created. Plan: trial/TARGET `lab` (ERPNext 16.60.0 + paris_erp as on paris-audit), server-side fake-data seed `lab/lab_seed.py`
  (company TEST PARIS GROUP, 3 branches, activities PARIS and DONNA, ~300 variants, purchase receipts from TEST suppliers, ~30 days of POS history,
  returns, transfers), one user per role, clean snapshot + `lab/reset.sh`, CI workflow `owner-lab`, Arabic guide `docs/OWNER_LAB.md`.
  Next: write the seed.
- 10 Dec: first full draft pushed: lab/lab_seed.py, lab/lab_up.sh, lab/snapshot.sh, lab/reset.sh, lab/owner_device.sh, lab/lab_check.py,
  workflow owner-lab, demo_up.sh target `lab`, trial/TARGET = lab, devcontainer forwards 8080 only. paris-audit regression dispatched on paris-lab
  (run 48439600987; app code identical to paris-audit 48345e6). Next: read the owner-lab CI run, fix, then the Arabic guide docs/OWNER_LAB.md.
- 10 Dec ~03:00: owner-lab runs 48440600267 (REASON_REPEATED on the 2nd POS profile: each limit needs its own reason -> fixed) and 48442433167
  (history return before its sale's time -> returns at 23:15) failed in the seed; masters, 300 variants, users, profiles, 8 opening purchases work.
  Measured so far: disk peak 10 GB, memory +1.4 GB, only 8080 published. Run 48444305812 in progress. Next: scope checks, reset, guide times.
- 10 Dec ~03:20: run 48444305812: READY in 9 min (seed 3 min: 707 sales, 40 returns, 3 transfers, 11 purchases), disk peak 10 GB, memory +1.4 GB,
  only 8080, default admin refused, every cashier / manager / accountant scope check PASS, live sale through the cashier API PASS, reset 43 s,
  first-device window opens, READY after stop/start. Failures and causes: (1) reset: the configurator rewrote apps.txt -> paris_erp hooks off;
  fixed (apps_txt.sh after restore, as demo_up.sh). (2) stock keeper (Stock User) sees no stock document: paris_erp deny-by-default
  (branch.is_restricted; a cross-branch stock role is an OWNER DECISION) -> kept, test now asserts the rule, transfers by the owner; decision for Michael.
  (3) my cost-field check was wrong (Frappe blanks level-2 fields, keeps the key) -> checks values. (4) Stock Balance query -> Stock Projected Qty.
- 10 Dec ~03:40: owner-lab run 48448143561 GREEN: 94 CHECK lines PASS, 0 fail. READY in 7 min on the runner (seed ~3 min), disk peak 10 GB,
  memory +1.45 GB, only 8080 published, default admin refused, all role scopes, live sale, reset 51 s back to the identical fingerprint,
  first-device window, READY + scope after stop/start. Guide docs/OWNER_LAB.md updated. Waiting: paris-audit regression on paris-lab
  (run 48439600987) to compare with paris-audit's own run 48431296448 (same app commit). Not tested: a real Codespace from the iPhone, real Face ID.
- 10 Dec ~04:30: owner-lab run 48454224515 GREEN on 66573a8: 96 CHECK PASS, 0 fail (adds the price log check and a live step that can no longer hide a
  crash: run 48450099597 had passed with a hidden crash in its last check -> pipefail + RESULT line; run 48452181404 then showed the lab owner lacked
  ERPNext's Sales/Purchase Master Manager for prices -> added). Waiting for paris-audit on paris-lab (48439600987). Next: compare with 48431296448, report.
- 10 Dec ~04:50 Cairo: merged paris-audit bb4e25f (only tests/paris/d041_suite_repairA2.py + a doc changed; apps/paris_erp unchanged, so owner-lab
  48454224515 still covers this app code). paris-audit on paris-lab: 48439600987 (1081c01) was cancelled by the workflow's concurrency when
  48458988672 (0538c6d) was dispatched; compare 48458988672 with paris-audit's own 48454785790 on bb4e25f (same app + tests). Next: that comparison, report.
- 10 Dec ~05:55 Cairo: paris-audit's own run 48454785790 (bb4e25f, regression=no) finished with the 9 known Review B/C/D FAILs (Review E work on
  paris-audit). The full regression on paris-lab 48458988672 (0538c6d, regression=yes) is still running (a full run took ~4h20m in 48397666578);
  expected ~07:10 UTC. Acceptance: its FAIL set must be a subset of the known FAILs of 48454785790 / 48397666578. Report sent to the coordinator
  with this item open. Independent review of the lab diff (D-072) not yet done.
- 10 Dec: review of ab1e851 = PASS WITH FIXES. Done in this commit: (1) Administrator password replaced first in lab_up.sh; (2) the owner TOTP secret is
  never printed (600 file in the container, moved to lab_state/owner_totp), seed output redacted, CI step no_secret_in_logs; (3) fingerprint has
  hashes of Has Role / User Permission / POS Profile User / PARIS Owner Device rows + mode/owner/setup-load; reset.sh fails on any mismatch, new
  `--verify`; CI adds a role by bench SQL and expects --verify to fail and a reset to repair it; (4) guide: sign in in Private tab, never Public,
  Request Desktop Website, iOS 18 Passwords app, 15 GB-month. Also: web starts only after apps.txt is fixed; pipefail for every CI step; owner
  buying-price positive control; admin exactly 401; refusal codes asserted. Next: owner-lab rerun.
- 10 Dec: owner-lab 48466337585 on 91b5270: 95 PASS; the new restore order (backend first, web after apps.txt) failed: starting the web re-ran the
  configurator and dropped paris_erp from apps.txt again -> reset FAILED (correctly: reset.sh refused to say OK). Reverted to the proven order
  (start, configurator, apps_txt --restart) + an explicit apps.txt check. The tamper proof worked (verify failed naming has_role_sha); no secret in logs.
- 10 Dec: owner-lab 48468268548 on 0da37dd GREEN: 100 CHECK PASS, 0 FAIL, including reset_verify_fails_on_a_changed_role, reset_repairs_the_changed_role,
  no_secret_in_logs, admin exactly 401, owner buying-price positive control, refusal code PERMISSION on cross-branch / accountant screens.
  Waiting: regression 48458988672.
- 10 Dec ~07:05 Cairo: regression 48458988672 still running (now in the D-041/D-042 suites); every step completed so far has the same conclusion as
  the full run 48397666578 (all success). Next: the remaining suites, then compare the FAIL lines with the known ones.
