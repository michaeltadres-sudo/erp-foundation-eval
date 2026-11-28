# Mission 01 plan: Alert Center v0 + Daily Branch Closing Report

**Status:** plan only. Implementation has NOT started and waits for Michael's explicit approval. Written by the planner agent (read-only) on 28 Nov 2026; the full plan text is in the lead's session record. This file records the decisions and the acceptance criteria.

## Findings that change the earlier proposal
1. PR #1 (`paris-erp-app`) and PR #2 (`paris-pos-api`/`paris-pos-ui`) have diverged in `cash_difference.py`. An integration branch is needed before Mission 01 builds on them.
2. Frappe Workflow leaks across branches (Workflow Action visibility; `create_workflow_actions_for_roles` is guest-callable). Use our own lifecycle in the controller, not Workflow.
3. Frappe's `query_report` filters report ROWS only. Chart, report_summary and totals are returned unfiltered, an empty link passes, and "no User Permission" means unrestricted. So every aggregate is computed after scoping with `get_list`, and the scope is fail-closed.
4. A Journal Entry header has no cost center, so it cannot be isolated per branch. Evidence values are snapshotted into the alert; JE/GL links are for owner/accounts only.
5. `PARIS WhatsApp Message` needs schema changes before it can hold digests: `sales_invoice` becomes optional, plus type, reference, recipient, scope and dedup_key.
6. The scheduler uses the System Settings timezone (default Asia/Kolkata) and collapses missed runs into one. Mission 01 adds its own catch-up job and refuses to run unless the timezone is Africa/Cairo.

## Scope
**In scope:**
- PARIS Alert (R1 drawer shortage/excess, R3 discount per invoice and per branch-day, R5 returns: R5I large return, R5B same cashier same day, R5C gift/loyalty refunded in cash, R5X another branch, R5D branch-day rate) with Evidence rows, dedup_key, severity, responsible user, lifecycle (New → Reviewed → Approved → In Progress → Resolved/Dismissed) and Version history.
- PARIS Daily Close per branch per date at 23:45 Africa/Cairo: Provisional, later Final, with revisions, catch-up and failure isolation.
- A branch-scoped Script Report.
- Delivery through the in-app Notification Log (type Alert).
- WhatsApp text queued as Pending and never sent.

**Out of scope:** LLM, paid services, sending WhatsApp, the mobile page, other rules, salesperson, the factory data model, fixing PR #2 defects.

## Report metrics: source and reconciliation
| Metric | Source | Reconciled against |
|---|---|---|
| M1 invoices | count of POS Sales Invoices | POS Register |
| M2 gross (list value) | Σ price_list_rate × qty | identity M2 − M4 = Σ net_total |
| M3 returns | return invoices and cash refunded | POS Register (is_return) |
| M4 discounts | line + invoice discounts | identity check |
| M5 net sales | Σ net_total | Sales Register and GL |
| M6 / M7 / M8 expected / actual / difference | POS Closing Entry payment reconciliation (server values) | recomputed server numbers; the GL of the cash difference JE |
| M9 cash expenses | PARIS Cash Move (Out) and gift-card cash | GL of the cash move JE |
| M10 cancellations | docstatus = 2 | Version (approximate, marked Incomplete) |
| M11 shift status | POS Opening/Closing Entry | — |
| M12 pending offline sync | PARIS Sync Issue (Open) and Drafts with a client uuid | always Incomplete (the server can't see browser queues) |
| M13 related alerts | PARIS Alert | — |

Each metric is marked Verified, Pending, Incomplete or Unreliable, and the report shows the worst one. Days touched by the open PR #2 defects are marked Unreliable rather than hidden.

## Security
- Roles: PARIS Owner, PARIS Activity Manager, PARIS Branch Manager, with Role Profiles.
- User Permissions on Company, POS Profile, Warehouse and Cost Center.
- `permission_query_conditions` and `has_permission` are fail-closed (a PARIS role without User Permissions sees 0 rows).
- Nobody sees alerts about themself.
- Cashiers, Sales Managers and Accounts Users get no access to the new doctypes.
- Notification recipients are re-checked with `has_permission` before sending.
- Security tests S01–S22, including canary values per branch checked across the whole JSON response (rows, chart, summary, totals), REST calls made as real users, Notification Log isolation, company isolation, and guest/cashier refusal.
- Baseline leaks on existing doctypes (Sales Manager reading POS closings, Sync Issues, Cash Moves) are measured and reported, not fixed in Mission 01.

## Acceptance criteria (summary of AC1–AC11)
- All IU/I/S checks PASS in one run of `paris-intel.yml`.
- The feature-off run and the mutation runs (no_scope_hooks, no_unique_key, app_commit) FAIL on the named checks.
- The CD and P regressions are unchanged.
- M1 matches POS Register exactly; M5, M6 and M8 match their trusted sources within 0.01.
- Running 3 times gives 1 close, 1 notification per user and 1 WhatsApp row; concurrent evaluation gives 1 alert.
- Zero canary leaks.
- 100% of evidence references are valid.
- A 3-day gap is caught up, and a failed branch doesn't block the others.
- Zero outbound calls.
- Uninstall is clean and stock POS still works.
- Exactly 1 Version row per transition; forbidden transitions are refused.

## Rollback
- Feature flags `enable_alert_center` and `enable_daily_close`, default 0.
- A `before_uninstall` cleanup, then `uninstall-app`.
- WhatsApp schema changes are additive only.

## Estimate
M, about 6.5–9 working days (the audit said 3–5; the security model, reconciliation and catch-up add the difference). Cost: 0.

## Sequence
1. Owner decisions.
2. Tests first (red).
3. Pure logic.
4. Doctypes, roles and the WhatsApp schema.
5. After PR #2 is READY and the integration branch exists: sources, engine and hooks.
6. Daily close, catch-up and the report.
7. Scope and security tests.
8. CI, feature-off, mutations and regression.
9. Independent review, then READY for Michael's merge decision.

## Owner decisions (D1–D14): approved IN PRINCIPLE by Michael on 28 Nov 2026, 06:40, for planning and recording only. NOT approved for implementation.
**Proposals awaiting Michael's decision (nothing here is approved)**
- **D1 thresholds:**
  - **R1:** alert on any shortage of 20 EGP or more; Medium from 20, High from 200, Critical from 500; excess alerts at Low from 50.
  - **R3:** per invoice, a discount of 80% or more of the cashier's cap counts, with a minimum of 100 EGP. Per branch per day, alert if discounts are 15% or more of gross sales, as long as gross sales are at least 2,000 EGP.
  - **R5:**
    - R5I: any single return of 1,000 EGP or more.
    - Day: returns of 20% or more of sales (sales of at least 2,000 EGP), or 5 or more returns.
    - R5B, R5C and R5X: all on. R5X at Info.
  - **catch_up_days:** 7.
- **D2 responsible user:**
  - Paris: Ebram.
  - Mall Paris: the Mall Paris branch manager.
  - Escalation: Michael.
- **D3:** only the Owner or Activity Manager can Approve or Dismiss an alert.
- **D4:** after the 23:45 report, a revised version sends a new notification only when a number in it changes.
- **D5:** nobody sees alerts about themselves.
- **D6:** returning an item bought at another branch is allowed (with branch manager approval, as he required before). It creates an Info alert for tracking.
- **D7:** alerts stay off by default until the pilot.
- **D8:** merge order is PR #1 first, then PR #2 after its fixes, then an integration branch.
- **D9:** the WhatsApp allow-list numbers are decided later. Until then, messages are queued and nothing is sent.
- **D10:** each branch has one POS Profile and its own cost center.
- **D11:** the factory company is named "TEST PARIS FACTORY" in testing; its real name is decided later.
- **D12:** instant notifications go out for High and Critical alerts.
- **D13:** for now, Michael alone acts as owner and activity manager.
- **D14:** the index on pos_opening_entry belongs with PR #1/#2, not Mission 01.

**Not proposed yet (open questions):**
- The WhatsApp allow-list numbers (D9).
- The factory's real company name (D11).
