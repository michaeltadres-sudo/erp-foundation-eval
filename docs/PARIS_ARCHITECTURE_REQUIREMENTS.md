# PARIS ERP architecture requirements and the integrated plan (28 Nov 2026)

Status: **planning only.** Michael asked for these requirements to be added to the main project plan and to the Mission 01 plan. Nothing here is implemented, and no new requirement is executed before his explicit approval. No code, database or running work was changed to write this file.

Status words: **PROVEN** = proven by a recorded test run · **PARTIAL** · **NOT DONE** · **UNKNOWN** = needs investigation. Nothing is marked solved without a test.

## A1. Stay upgradable on ERPNext/Frappe, avoid editing the core
- **Current state: PARTIAL.**
  - All PARIS code lives in the separate app `paris_erp`. Core is not edited: hooks, doc_events, doctype_js, custom fields and our own doctypes only.
  - Risks already seen:
    - The configurator rewrites `apps.txt` on restart. This was fixed by self-heal (run 46104399369).
    - doctype_js depends on the order of ERPNext's own form events.
    - Our logic depends on internals such as `get_payments` and `create_merge_logs` committing.
- **Required:**
  - Rule: no core patch, no monkey-patch of ERPNext Python, and no copied ERPNext code.
  - Every place we depend on ERPNext internals is listed in an "upgrade watch-list" file.
  - Production runs from a Docker image built from pinned versions.
- **When:** the rule applies now to all work. The watch-list goes with Mission 01. The image comes before the pilot.

## A2. Michael owns the code, data, backups, hosting and documentation; changing developer or server must not lose the program
- **Current state: PARTIAL.**
  - The code and all documents are in the GitHub repo `michaeltadres-sudo/erp-foundation-eval`, owned by his account.
  - There is no real data, hosting or backup yet.
  - Licence: ERPNext/Frappe are GPLv3, which is free for internal use. Selling PARIS later needs legal advice.
  - `app_license` in paris_erp is a placeholder.
- **Required before the pilot:**
  1. The repo stays in his account, with a second backup copy, for example in his Google Drive.
  2. The hosting account, domain and DNS are in his name and paid with his card, and every developer gets their own access that can be revoked.
  3. Off-site backups (A7) go to storage he owns.
  4. A one-page "how to rebuild from zero" runbook, tested by rebuilding on a fresh server.
  5. All passwords and keys are kept in a password manager he controls, never only with a developer.
  6. A decision on PARIS's licence, with a lawyer, before any sale.
- **When:** items 1 and 5 can be done now at no cost (his action). Items 2–4 come with the hosting decision. Item 6 comes before productisation.

## A3. Source of truth for each important piece of data
| Data | Source of truth | Status |
|---|---|---|
| Stock | ERPNext Stock Ledger Entry / Bin (updated only by submitted documents) | PROVEN for sales/returns through the API (P15, P16–18). Offline drafts do not move stock until posted. |
| Sales | Sales Invoice (POS), submitted | PROVEN (P05–P13) |
| Accounts | GL Entry (from submitted vouchers) | PROVEN for cash difference (CD1–CD18) |
| Returns | Sales Invoice is_return + return_against | PARTIAL: the refund-to-source defect is being fixed in PR #2 |
| Gift card balance | PARIS Gift Card Entry ledger + GL | PARTIAL: balance vs ledger reconciliation is being added |
| Loyalty | ERPNext Loyalty Point Entry | PROVEN online (P21–P23) |
| Reservations | NOT DONE (not designed yet) | — |
| Reports and alerts | computed only from the above, never stored as truth; Daily Close keeps a snapshot with as_of and quality | planned (Mission 01) |
| Offline queue (browser) | NOT a source of truth until synced; the server marks such data Pending | planned |

- **Required:** every new feature states its source of truth in its plan, and reports reconcile against ERPNext's standard reports.

## A4. Permissions: no report, API, dashboard or notification bypasses company / activity / branch
- **Current state: NOT DONE** for isolation. There are no User Permissions, no Role Profiles and no isolation test.
- Known leaks:
  - Frappe report charts, summaries and totals are not filtered.
  - Frappe Workflow Action visibility leaks.
  - "No User Permission" means unrestricted.
  - Sales Manager can read POS closings, Sync Issues and Cash Moves across branches.
- **Required:**
  - Fail-closed scope for all PARIS data.
  - Aggregates computed after scoping.
  - No Frappe Workflow for PARIS records.
  - Canary-value leak tests across every endpoint.
  - A role cleanup so cashiers no longer need Sales Manager.
- **When:** a foundation phase (F2 below), before or alongside Mission 01. **It blocks the pilot.**

## A5. One strategy against duplicate financial and stock operations (retry or sync)
- **Current state: PARTIAL.** What exists:
  - a client UUID unique on Sales Invoice (P07, P28);
  - a unique uuid on cash moves (P20);
  - cash difference JE posted at most once, with locks (CD9, CD9c PROVEN);
  - a savepoint per sync item.
- Gaps:
  - concurrent duplicate uuid reported as "refused";
  - no common rule written down.
- **Required:** one written standard for every money or stock operation:
  - an idempotency key from the client or a natural key;
  - a unique DB constraint;
  - a row lock on the parent document;
  - "same key gives the same result" (never an error);
  - a concurrency test for each.

  Mission 01's alerts and reports follow the same standard (dedup_key and close_key).
- **When:** write the standard now (docs). Apply it in the PR #2 fixes and in Mission 01.

## A6. Failed or half-finished operations must not leave accounts or stock inconsistent
- **Current state: PARTIAL.**
  - The cash difference JE is created inside the closing transaction; a failure rolls everything back (CD6, reviewer-checked).
  - Sync uses a savepoint per invoice.
  - Mission 01 runs alerts after commit, so an alert failure can't break a sale.
  - NOT TESTED:
    - ERPNext background consolidation Queued/Failed/Retry (10+ POS invoices);
    - frozen accounting period;
    - a crash between a JE and its back-link.
- **Required:**
  - A list of every multi-step operation, with what happens if it stops halfway.
  - A daily integrity check:
    - stock vs ledger;
    - gift card balance vs ledger;
    - closing vs JE;
    - drafts older than N days.
  - Failure tests for each.
- **When:** the list and design now. The integrity check comes with or after Mission 01 (it uses the same alert engine). Tests come before the pilot.

## A7. Backup and restore, with restoring actually tested
- **Current state: NOT DONE.** There is no hosting, so no backups. Frappe has built-in scheduled backups (local), but **a backup is not counted as reliable until a restore has been tested.**
- **Required:**
  - Daily automatic backups of the database and files, encrypted, sent off-site to storage Michael owns.
  - A retention policy (data kept at least 5 years, per Michael).
  - A monthly restore drill on a fresh server, with a written result.
  - Restore time and data-loss window measured.
- **When:** design with the hosting decision. **A tested restore is a pilot entry condition.**

## A8. Upgrading ERPNext/Frappe without breaking PARIS
- **Current state: PARTIAL.**
  - Versions pinned (ERPNext 16.60.0, Frappe 16.60.2, frappe_docker commit).
  - CI suites exist (CD, P, guards, uninstall).
  - Missing: the "compat" job that runs everything on the next 16.x patch (task T4).
- **Required:**
  - A compat workflow that runs all PARIS suites on the newest 16.x patch.
  - An upgrade runbook: backup, staging upgrade, full suites, then production.
  - The watch-list from A1.
- **When:** before the pilot, and on every upgrade after that.

## A9. Pre-go-live register (nothing counted solved without evidence)
Kept in this file, with each item's status and evidence. **Entry conditions for a pilot in one branch:**
1. PR #1 and PR #2 merged after independent review: READY.
2. Branch and company isolation tests PASS (A4).
3. Cashier-level permission tests PASS: no Administrator in the cashier suites.
4. Offline sync: never drops a sale, server price, drafts reviewed.
5. Returns refund to their original payment source (gift card, loyalty).
6. Cash-out cap and approval.
7. Salesperson on invoices (assessment pending; Michael's approval needed).
8. The factory/company structure decided.
9. Hosting in Michael's name, a tested restore, and the rebuild runbook.
10. The accountant has confirmed the cash difference and gift card accounts.
11. Sahl data imported and reconciled.
12. Upgrade compat job green.
13. Integrity checks running.
14. The thermal print formats.

## A10. Nothing new without approval
Every new requirement is first recorded and assessed (exists / partial / missing, impact), then waits for Michael's explicit approval before any implementation.

---

## Integrated order: what now, what later
| Order | Work | Depends on | Status |
|---|---|---|---|
| 0 | Running work continues: PR #2 fixes, cashier UI, re-review | — | in progress (already approved) |
| 1 | Documents only, now: the A5 idempotency standard, the A6 multi-step list, the A1 watch-list, the A9 register | — | can start after approval (docs only) |
| 2 | Merge PR #1, then PR #2 (after READY); integration branch; pos_opening_entry index (D14) | 0 | needs Michael's merge approval |
| 3 | Assessment of the extra requirements (exchange, salesperson, expenses, reservation, backup...) | 2 | approved as assessment only |
| F2 | **Foundation: roles and isolation.** Role Profiles, User Permissions, fail-closed scope, cashier without Sales Manager, canary leak tests, a TEST factory company | 2 | needs approval |
| M1 | **Mission 01:** Alert Center v0 + Daily Close (plan in MISSION01_ALERTS_PLAN.md) | 2, F2 (can share the same security work) | approved in principle; implementation needs approval |
| 4 | Daily integrity checks (A6), using the Mission 01 engine | M1 | later |
| 5 | Hosting decision + backups + restore drill + rebuild runbook (A2, A7) | Michael's cost approval | later, before the pilot |
| 6 | Upgrade compat job (A8) | 2 | before the pilot |
| 7 | Pilot in one branch | all of A9 | later |

**Recommendation:**
- Merge F2 (isolation) into Mission 01's first step, because Mission 01 already designs the roles and the canary tests.
- Everything in order 1 is documentation and can start immediately after approval, at zero cost.
