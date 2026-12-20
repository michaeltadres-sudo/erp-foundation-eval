PARIS ERP — Branch 1 Pilot Readiness Gate

We are preparing Branch 1 for its first real pilot. Do not add new features. Follow D-128 feature freeze.

1. First: produce a verified gap assessment

Review the current decision register and the exact feature implementations for:
F12, F23, EXCH1, F13, F10, F17, F14, F21, D-110, D-035, B1-B4, H2, B6, D-058, D-062, D-065, D-066, D-073, R10-R13, G10, G11, G14, G17 and D-133.

For every finding, state:

* Confirmed / partially confirmed / not confirmed.
* Exact code and document location.
* Existing test evidence and missing tests.
* Financial, stock, security and operational impact.
* Recommended fix or temporary operating rule.
* Whether it blocks Branch 1.

Do not assume a finding is fixed merely because a design document describes the intended behavior.

2. Priority fixes — test environments only

Investigate and prepare fixes for:

1. F12: prevent branch expenses from silently changing expected POS drawer cash. For the pilot, prefer a separate petty-cash/safe account and explicitly prohibit double recording through Cash Move.
2. F23: support a central warehouse as a valid source for a controlled transfer split, preserving approval and receiving confirmation.
3. F14: prove that price-difference claims (K) have explicit settlement states and cannot be deducted twice or omitted from supplier settlement review.
4. F13: define and test supplier replacement-goods close-out without falsely treating the return as awaiting a credit note forever.
5. F10: ensure uncleared post-dated cheques do not count as collected cash for credit-limit decisions. Assess split allocation separately.
6. F17: preserve the closed-period lock. Do not weaken it. Propose a narrowly scoped reconciliation design for owner/accountant review; do not implement without approval.
7. F21: verify cancelled deposit refunds against the per-shift cash-out cap and reconcile pickup invoices with shift reporting. Until proven, keep F21 disabled for Branch 1.
8. EXCH1: prevent offline exchanges from using cached list price as if it were the historical paid price. Keep offline exchanges disabled for the pilot until proven safe.
9. Receipt duplication: propose a human-verifiable control using receipt number, supplier, date and amount; do not claim image similarity alone proves duplicate receipts.

3. Security and architecture

* Keep D-041/D-059 owner-only System Manager restrictions.
* Do not remove R10-R13 guards without an evidence-based replacement and independent security review.
* Do not weaken owner recovery or step-up protection. Test lost-phone recovery and document a safe recovery path.
* B4 may be proposed for post-pilot deferral only if B1-B3 + H2 pass a real encrypted restore drill and the app/Redis recovery procedure has a measured RTO.
* Do not use the RPO estimate as proof of service availability.
* Keep D-035 blind-count controls. Do not encourage shared cashier credentials.

4. Branch 1 operating rules

Prepare a one-page Arabic SOP for:

* Petty cash versus POS drawer expenses.
* Supplier replacement goods.
* Uncleared cheques.
* Cross-branch return then new sale.
* Offline exchange prohibition.
* Month-end reconciliation before closing.
* Manager covering a cashier shift without sharing credentials.
* Features explicitly disabled for the pilot.

5. Go-live evidence

Prepare a tracked checklist and evidence pack for:

* Accountant GL sign-off.
* Full Sahl migration dry run, reconciled to the piastre.
* Actual 80/58 mm receipt printer and Xprinter barcode test.
* Arabic RTL / Noto Naskh / wkhtmltopdf on the real Hetzner server.
* 24-hour offline drill on actual cashier hardware.
* Sync idempotency and conflict tests.
* Encrypted backup and full restore on a fresh blank server.
* Real SMTP alert test.
* Owner lost-phone recovery drill.
* Full branch isolation and permissions attack suite.
* Independent review of all evidence.

6. Mandatory development rules

* Work only on isolated test branches and fake data.
* No production connection, real customer data, real payments, deployment, merge to production, new paid service, or external campaign.
* No ERPNext/Frappe core modifications.
* Tests first: demonstrate each defect failing before the fix and passing afterward.
* Run full regression after each batch.
* Preserve all existing acceptance tests; never weaken or delete them.
* Record decisions, commits, CI run IDs, reviewer findings and rollback points in PARIS_MASTER_PLAN.md and PARIS_CHANGE_LEDGER.md.
* If a decision requires owner approval, stop that decision but continue independent safe work.
* Do not mark any item proven without recorded evidence.

Deliver a prioritized report: P0 pilot blockers, P1 pilot operating rules, P2 post-pilot deferrals, and the exact evidence still missing. Do not declare Branch 1 ready or initiate go-live.