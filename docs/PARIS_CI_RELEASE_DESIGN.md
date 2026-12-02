# PARIS ERP: continuous integration and release-candidate design (D-053)

Status: design approved in principle by Michael (D-053, 2 Dec 2026). This file says how code moves from development to a production-ready release candidate **without ever rebuilding or re-merging the project from scratch**. Production deployment and any production data change still need Michael's separate approval.

## 0. ملخص للمالك

1. فيه مشروع واحد بس، وهو المرجع: المستودع `erp-foundation-eval`. مفيش نسخة تانية هنحتاج ننقل منها بعدين.
2. كل التطوير بيتعمل على ERPNext 16.60.0 وFrappe 16.60.2، ونفس صورة Docker ونفس بنية التشغيل النهائي.
3. التطوير والإصلاح بيتعملوا على فرع `paris-audit`. ولما دفعة تنجح في اختبارات المطوّر وفي المراجعة المستقلة، تدخل فرع التكامل `paris-integration` من غير ما تتعمل من الأول. اللي بيدخل هو نفس الـ commits بالظبط.
4. كل دفعة بتدخل التكامل بيبقى ليها: رقم commit، واختبارات نجحت وفشلت، ونقطة رجوع محمية `paris-build-N`، وتسجيل في الخطة الرئيسية وسجل التغييرات.
5. «النسخة المرشحة» هي صورة Docker واحدة، مبنية من commit معيّن، وليها بصمة ثابتة. نفس الصورة دي هي اللي بتتجرّب وهي اللي هتشتغل في التشغيل الفعلي، من غير بناء جديد.
6. أي تغيير في قاعدة البيانات بيتعمل كـ patch جوه `paris_erp`. ومع كل دفعة بيتجرّب: الترقية من النسخة المرشحة اللي قبلها، والرجوع ليها.
7. النقل للتشغيل الفعلي هيتعمل بخطوات مكتوبة، وبيتجرّب الأول على بيئة تجريبية، ومعاه الاسترجاع من نسخة احتياطية. مش هيحصل على الإنتاج غير بموافقتك.
8. الفرع الرئيسي `main` ما بيدخلوش كود غير بموافقتك، وبعد المراجعة المستقلة.

## 1. Single source of truth

- One repository: `michaeltadres-sudo/erp-foundation-eval`. The PARIS code is the Frappe app `apps/paris_erp`; there is no second project to migrate later.
- Upstream is pinned and never edited: Frappe v16.60.2, ERPNext v16.60.0 (`frappe/erpnext:v16.60.0` image), frappe_docker commit `cf568a829790ef658d232daa75457dadf4e1ecc9`. Any upstream change goes through the Upgrade Gate (ARCH-2) and an owner decision.
- All PARIS customisation lives in `paris_erp` (code, doctypes, fixtures, patches). No manual configuration in a site that is not reproducible from the app.

## 2. Branches

| Branch | Role | Who writes | Protection |
|---|---|---|---|
| `paris-audit` | Development: every fix and work package, test-first, one commit per item | Developer agent | none (moving) |
| `paris-review*` | Independent reviewers' attack suites and findings | Reviewers only | convention |
| `paris-integration` | **Permanent integration branch.** Receives reviewed batches from `paris-audit` by fast-forward (or `git merge --ff-only` of a reviewed commit). Never receives unreviewed commits | Lead, after review | ruleset `protect-builds`: no deletion, no force push |
| `paris-build-<n>` | Frozen rollback point = the integration commit of build n | Lead | ruleset `protect-builds` |
| `paris-rollback-<round>` | Pre-change rollback point of a repair round (e.g. `paris-rollback-repairA` = 02df311) | Lead | convention (add to ruleset when convenient) |
| `paris-trial` | Hands-on trial copy for Michael (Codespace) | Lead | none |
| `main` | **Stable**: docs now; receives app code only from `paris-integration`, fast-forward, after independent review and Michael's approval | Lead, with approval | default branch |

Rules:
- Because `paris-audit` is linear and every batch is reviewed at a pinned commit, integration is a fast-forward to that exact commit: the bytes reviewed are the bytes integrated. No cherry-picks, no re-implementation, no squash.
- If a batch fails review, nothing enters integration; fixes are new commits on `paris-audit` and the next batch is reviewed at the new head.
- History is never rewritten on `paris-integration`, `paris-build-*` or `main`. A rollback is a new commit (revert) on integration, or a redeploy of an earlier `paris-build-n` image.

## 3. Environments

| Environment | What it is | Same as production? |
|---|---|---|
| CI test (GitHub Actions) | Ephemeral docker compose from the pinned frappe_docker + `frappe/erpnext:v16.60.0` + `paris_erp` at the commit under test; all suites run here | Same versions and app; synthetic data |
| Integration CI | Same as CI test, run on `paris-integration` heads: full regression, upgrade-from-previous-build test, rollback test, RC image build | Same |
| Trial (Codespace) | `paris-trial` for Michael's hands-on checks | Same versions; synthetic data |
| Staging rehearsal | A throwaway environment where the production transfer runbook and backup/restore are rehearsed with the RC image | Same image as production |
| Production | Not provisioned yet. Hosting account owned by Michael (D-041 E.5). Deployed only with Michael's approval | — |

## 4. The release candidate (RC)

An RC is the triple **(integration commit, image digest, evidence)**:
- **Image**: built in CI from the pinned frappe_docker custom-image recipe with `apps.json` = frappe v16.60.2, erpnext v16.60.0 and `paris_erp` from the integration commit. The built image's digest is recorded. The same image is used for integration tests, staging rehearsal and production — never rebuilt for production. (Where the image registry cannot be written from this environment, the image is built reproducibly from the recorded recipe and its digest compared; this is documented in the RC manifest.)
- **Manifest** (`release/RC-<n>.json` on integration): commit, image digest, upstream pins, list of patches in `patches.txt` with the build that introduced each, required site config keys (e.g. `admin_login_ips`), fixtures, and the run/job IDs of all suites.
- **Evidence**: all four workflows green on the commit (except findings explicitly recorded as open with owner awareness), the independent review report for the batch, the upgrade test and rollback test results.
- **States** (D-038): Candidate → Verified (review + tests) → Approved Test Build (Michael) → Production-approved (separate Michael decision).

## 5. Database changes and migrations

- Every schema or data change is a `paris_erp` patch listed in `patches.txt` (pre/post model sync) or a doctype JSON change; no manual SQL in any environment.
- Each patch is idempotent and has a documented rollback (inverse patch or restore-from-backup), recorded in the ledger row of its item.
- Integration CI runs an **upgrade test**: start from the previous build's image with a populated synthetic site, take a backup, switch to the new image, `bench migrate`, run all suites; then a **rollback test**: restore the backup on the previous image and run the previous build's suites.
- Production migrations run only with Michael's approval, after the same steps were rehearsed on staging with a copy-shaped dataset (no real data in test environments).

## 6. Regression after every stage

- Every push to `paris-audit` runs the four workflows; every reviewed batch is re-run on `paris-integration` in full (all reviewer suites review2..reviewN, cashier/sale/screen, D-041 suites).
- A batch whose integration run differs from its reviewed run (any new FAIL) does not become a build.

## 7. Transfer to production (runbook, to be rehearsed)

1. Provision the server under Michael's hosting account; admin access per D-041 (owner-held credentials, no technician shell).
2. Deploy the RC image by digest with the documented compose/config; set site config (e.g. `admin_login_ips`, encryption key handling).
3. New site: install apps, run patches, apply fixtures; or existing site: backup, then migrate.
4. Owner designation, 2FA enrolment and device registration done by Michael himself.
5. Data load (e.g. from Sahl) via a separate, approved import procedure in setup mode (D-032), logged.
6. Backups: encrypted, off-site; restore drill.
7. Verification: smoke tests and the security suites against the deployed site (read-only checks where possible).
Every step is rehearsed on staging first, including restore from backup. Nothing runs on production without Michael's approval.

## 8. Working while Michael is away

- Development, tests, reviews, documentation and integration-CI infrastructure continue without waiting.
- Reserved for Michael: production deployment or data, any merge to `main`, entering a batch into `paris-integration` as a Build (D-038: after independent review and his reading of the report), changes to owner powers or protection rules, scope extensions, and any decision the master plan marks as his.

## 9. What is implemented now (D-053) and what waits

- Now: this design; an integration-CI workflow (full regression, upgrade-from-previous, rollback, RC manifest, image build attempt) prepared on a side branch `paris-ci` from `paris-audit`, without touching application code, then brought into `paris-audit` after the current repair round.
- Waits: the first entry into `paris-integration` (Build 1) — after Repair Round A passes its independent review and Michael approves (D-038/D-051).
