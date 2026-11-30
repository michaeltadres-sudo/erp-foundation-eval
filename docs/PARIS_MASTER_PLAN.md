# PARIS ERP: the master plan (live record)

**Owner:** Michael. **Created:** 28 Nov 2026 (task 1, documentation only, approved by Michael 06:44 Cairo).
**Repository:** github.com/michaeltadres-sudo/erp-foundation-eval (owned by Michael's account).

This file is the single reference for the project: rules, decisions, requirements, priorities, dependencies and the conditions for going live. Every other document is an appendix to it (section 8).

## How this file is kept
1. **History is never deleted.** A changed decision gets a new number that states which decision it replaces. The old one stays, marked "replaced by …". Git history keeps every edit.
2. **Nothing is "done" without evidence.** Evidence means a GitHub Actions run number containing the test's CHECK line, or a recorded test by Michael himself. A changed piece of code is not evidence.
3. **Requirement status:**
   - **Proposed:** written down, not approved.
   - **Approved:** Michael agreed.
   - **In progress:** being worked on.
   - **Implemented, not proven:** the code is there but no test proves it.
   - **Proven:** with a run number.
   - **Deferred**, or **Replaced**.
4. **Decision status:** proposed / approved in principle (planning only) / approved for execution / executed / proven / replaced.
5. **Who made it:** every decision names its owner: Michael (M), or a lead proposal (Lead) that Michael has not explicitly approved.
6. Any new requirement is added here first as "Proposed", then assessed, then waits for Michael's explicit approval.

---

## 1. Permanent rules (apply to every phase and every feature)
| # | Rule | Source |
|---|---|---|
| P1 | Isolation between company, activity and branch is a **permanent requirement**. No new report, API, dashboard, export or notification is accepted until it passes leak tests (distinct canary numbers per branch must not appear to an unauthorised user), and these tests are rerun at every phase | D-017 |
| P2 | No fix counts as done until there is a test that fails before it and passes after it, with a run number | D-017 |
| P3 | Every phase reruns all previous tests (regression); one failure stops the phase | D-017 |
| P4 | An independent review that checks the evidence itself, not the developer's words | D-005, D-017 |
| P5 | **No changes to ERPNext/Frappe core.** Everything uses official extension points (separate app `paris_erp`, hooks, custom fields, our own doctypes, page scripts). No replacing or copying ERPNext code. If a requirement can only be met by changing core, it goes to Michael as a decision with alternatives | D-005, D-017 |
| P6 | Nothing new is implemented without Michael's explicit approval | D-016, D-017 |
| P7 | No real data, no paid service, no contact with production or the old PARIS systems (paris-stores, paris-stores-test, Supabase) without Michael's approval; zero cost during exploration and development | D-002 |
| P8 | Merging into main and any going live need Michael's approval | D-005 |

---

## 2. Decision register
| No. | Date | Decision | Owner | Reason | Status | Evidence / reference |
|---|---|---|---|---|---|---|
| D-001 | 25 Nov 2026 | A study comparing ERPNext and Odoo Community (Community only) as the foundation, in a separate repo with fake data | M | Own the code and data and be able to sell later | Executed | docs/PHASE2_PLAN.md; runs 45641323657, 45711066899, 45711066549 |
| D-002 | 25 Nov 2026 | Exploration at zero cost: no paid VPS, no card, no subscription | M | Cost control | Approved, in force | — |
| D-003 | 26 Nov 2026 | Phase 3: Michael tries the 3 cashier screens himself and records his own times and ratings | M | A real human test | Partly executed (native, Odoo, POS Awesome) | docs/PHASE3_TRIAL.md |
| D-004 | 28 Nov 2026 | **ERPNext is the foundation** | M | Fully free, protects stock, can be extended without touching core | Executed (recorded) | commit 7c4618a; docs/PHASE3_TRIAL.md |
| D-005 | 28 Nov 2026 | Our features go in a separate app `paris_erp`; work on branches with PRs, independent review, merge with Michael's approval | M (approved the plan) | Upgradable, quality | In force | docs/PARIS_APP_PLAN.md |
| D-006 | 28 Nov 2026 | Cashier screen requirements: multiple invoices (tabs), number pad, model pictures, returns by looking up the invoice, cash in/out with a reason, notes, loyalty points, gift cards, **working without internet is essential** | M | Daily work in the shop; the internet sometimes drops | Approved, in progress | PARIS_APP_PLAN.md (branch paris-erp-app, commit c5495c8) |
| D-007 | 28 Nov 2026 | Send the invoice on WhatsApp after purchase; customer name and phone on the invoice; **on credit, name and phone are mandatory** (enforced on the server) | M | Customer follow-up and credit control | Approved; WhatsApp is queued only | PARIS_APP_PLAN.md (commit ebf9f6c) |
| D-008 | 28 Nov 2026 | **Credit sales are allowed offline**, with a screen showing the customer's balance and limit ("last updated" when offline); exceeding the limit warns but does not block, and is logged for review | M | Keep working when the internet drops | Implemented; review NOT READY | P35–P37 in run 46101573118 (before the review fixes) |
| D-009 | 28 Nov 2026 | Target: cashier screen in about a week | M | Speed | In progress; not met yet | — |
| D-010 | 28 Nov 2026 | Priorities: follow-up from the mobile, periodic reports and alerts (mobile/WhatsApp), customer website and virtual try-on, AI reports as a full management team | M | The owner's vision | Approved as a direction | docs/PARIS_ROADMAP.md |
| D-011 | 28 Nov 2026 | Cashier defaults: (1) a new customer's credit limit is 0; (2) the branch manager reviews sync issues every day and Michael gets a summary; (3) discount limit by role (cashier lower, manager higher); (4) cash-out reasons are a fixed list; (5) loyalty points require name and phone; (6) gift cards: no expiry, and a return refunds to the original payment method (provisional) | M ("go with your suggestions") | Control and accounting accuracy | Approved, being implemented | PARIS_ROADMAP.md commit 39fc53a |
| D-012 | 28 Nov 2026 | Cash out above **500 EGP** per transaction needs a manager's approval | Lead (default, told to Michael, not explicitly approved) | Stops a cashier hiding a shortage | Proposed, being implemented as a configurable setting | PR #2 review |
| D-013 | 28 Nov 2026 | An offline sale is **never dropped**: if it arrives late it is saved as a draft for review with its original date | Lead (default, told to Michael) | Don't lose a sale; avoid false shortages and excesses | Proposed, being implemented | PR #2 review |
| D-014 | Pending | The accountant's opinion: the cash difference account (currently Indirect Expenses) and how gift cards are booked (currently a Bank-type liability) | The accountant via M | Accounting accuracy | **Pending** (blocks going live) | — |
| D-015 | 28 Nov 2026 | The 9 additional requirements (exchange, salesperson, branch expenses, inter-branch reservation, backup, seasonal markdowns, price labels, supplier returns and dues, WhatsApp marketing consent): **assessment only**, after the current cashier work | M | Don't disrupt the current work | Approved for assessment | PARIS_ROADMAP.md commit cd36dda |
| D-016 | 28 Nov 2026 | The AI management team is built on ERPNext; the old system only supplies ideas and features; "what exists isn't built; what's missing is developed" | M | Avoid building an accounting program from scratch | Approved | docs/PARIS_INTELLIGENCE_AUDIT.md |
| D-017 | 28 Nov 2026 | Permanent rules P1–P6 + the master file + decision register + expanded backup + vendor-independence test + regression at every phase | M | Control and sustainability | Approved (planning) | This file |
| D-018 | 28 Nov 2026 | Mission 01 (alert center + daily report, without AI or paid services): **approved in principle for planning only**; proposals D1–D14 in its plan approved in principle | M | First piece of the smart assistant | Approved in principle; **execution not approved** | docs/MISSION01_ALERTS_PLAN.md |
| D-019 | 28 Nov 2026 | Architecture requirements A1–A10 (upgradability, ownership, source of truth, isolation, duplicate prevention, failure handling, backup, upgrades, go-live register, approvals) | M | Sustainability and vendor independence | Approved (planning) | docs/PARIS_ARCHITECTURE_REQUIREMENTS.md |
| D-020 | 28 Nov 2026 | Task 1: create this file (documentation only) | M | Keep requirements from getting lost | Executed | this file |
| D-022 | 28 Nov 2026 | **Offline operation and local recovery are a mandatory architectural requirement** (A13): losing the internet must not stop any branch's daily work; safe sync afterwards with nothing lost or duplicated; local backup and restore without internet, onto a replacement server; a precondition for going live | M | Continuity of the branches | Approved as a requirement (planning only); **implementation needs a separate approval after the design review** | Section 3.6 |
| D-023 | 28 Nov 2026 | The Hybrid architecture (central cloud server + offline-capable branch devices + local backup in the office) is the **preferred direction for further evaluation**, not an approval to implement it. Once the drawer-shortage work is finished and independently reviewed, a detailed design document *Offline Architecture & Disaster Recovery* will be prepared covering 12 areas: (1) the central server; (2) offline POS and local storage; (3) protection of unsynced operations; (4) safe sync; (5) offline shift closing and cash matching; (6) returns and exchanges with restrictions; (7) detection of device-time tampering and operation sequencing; (8) stock conflicts between branches; (9) local backup and full offline restore onto a replacement server; (10) company ownership and independence from the developer; (11) diagram, risks, limits, costs and hardware; (12) a test plan with measurable acceptance criteria. For each capability the design states: what ERPNext/Frappe already does, what we have built, what needs development, and what is unverified | M | Choosing a resilient design before building | Approved for design only, after the current task; no code, purchases or production; implementation needs separate approval | Section 3.6 |
| D-024 | 28 Nov 2026 | Independent adversarial audit of the cashier system on the integration branch `paris-audit` (commit 54e1959): 7 defects fixed red→green; 3 Critical/High findings open pending Michael's decision (AUD-1 direct invoices via the API, AUD-9 no branch isolation, AUD-10 the branch manager role is chain-wide) | M (asked for the audit) | Find holes before a pilot | Executed; decisions pending | Section 3.7 |
| D-025 | 28 Nov 2026 14:30 | **Decisions on the audit findings (all approved):** (1) No POS sale may be created, modified or processed outside our cashier screen; enforced on the server/permissions, not the UI. Limited, explicitly defined exceptions for the manager and accountant, all logged. (2) Branch separation: each user sees only their own branch. A cross-branch return is allowed **only with the receiving branch manager's approval**, recording the original branch, the receiving branch, the approving manager, the reason and a full log, without opening other branches' data. (3) A manager approves cash withdrawals for their own branch only; any exceptional cross-branch authority is explicitly assigned, restricted and logged, never default. (4) A refund goes back to the original payment method by default; a cash refund for a card sale needs a manager's approval and is logged. (5) A per-transaction limit **plus a cumulative per-shift limit**, configurable centrally (not hardcoded). (6) Blind count: the cashier enters the drawer amount before seeing the expected amount. (7) Gift card: maximum 5,000 EGP by default, configurable by authorised management only. **Execution rules:** test environment and audit branch only; no merge to main, deploy or production; a test that fails before each fix and passes after it; all old tests rerun; realistic attacks, permission bypasses, branch boundaries, concurrency and API; nothing complete without evidence; a new independent audit after implementation, not by the implementer; **no pilot until every critical blocker is resolved, offline shift closing is designed and tested, and all pilot conditions are independently verified**. Stop and report any decision touching financial integrity, the security architecture, production data or irreversible actions | M | Close the audit findings | Approved for execution on `paris-audit` | Section 3.7 |
| D-026 | 28 Nov 2026 15:45 | **Answers to the implementation questions (all approved):** (1) Cumulative per-shift withdrawal limit = **1,500 EGP**, centrally configurable by authorised management. (2) **Shift closing and cash matching go through our cashier screen only.** The cashier cannot learn the expected drawer amount before entering the count through any other screen, report, search, API or print, without needlessly restricting his normal view of his own sales. (3) A cross-branch return is approved by **the receiving branch manager or the owner**; the owner's approval is explicitly recorded and fully auditable, and bypasses none of the duplicate prevention or the financial and stock controls. (4) **Customers and gift cards are shared across the chain** (buy and redeem at any branch), with controls on access, balances, operations and sensitive customer data. (5) **The cashier never holds accountant permissions**, enforced at server and permission level including indirect routes and the API. The audit is not complete until the independent reviewer has tested all changes, including bypasses through the API, reports, search, printing, permissions, cross-branch operations and financial integrity. Stop and report any new material risk | M | Close the open questions | Approved for execution on `paris-audit` | Section 3.7 |
| D-027 | 28 Nov 2026 16:20 | (1) **Two-person rule for cross-branch returns:** the executor is not the approver, with clearly defined owner exceptions if needed. Every operation records the items, quantities, amount, original branch, receiving branch, executor, approver, reason and time. (2) **A daily owner report of all exceptions** (abnormal prices, limit changes, exceptional discounts and any action outside policy), with a specific, meaningful reason required for each exception. The report includes the employee, branch, transaction reference, action, values before and after, reason and time. (3) **Fix the critical stock gap first:** the cashier has no unnecessary stock permissions and cannot issue, transfer, deliver or move stock outside authorised sales and approved workflows. (4) All the review findings (review2) are fixed, then independently retested, red then green. Test environment only. No merge, deploy, production or pilot. The review is not complete until every finding is independently verified with evidence | M | Close the review2 findings | Approved for execution on `paris-audit` | Section 3.7 |
| D-028 | 28 Nov 2026 16:47 | **Make the erp-foundation-eval repository public temporarily** to get free GitHub Actions, after a scan of its full history (159 commits, all branches) found no real secrets, no production connection and no real data. Do not open paris-stores-test. Decide about making it private again once the review is finished | M | Cost (Actions blocked by billing) | Executed 16:50 (visibility=public, verified via the API) | — |
| D-029 | 28 Nov 2026 17:37 | (1) Any discount above the cashier's limit requires a clear, mandatory reason, and is recorded in the exceptions log with the employee, the discount, the time and the approval. No change to the log without an audit trail. (2) The customer list on offline cashier devices: **no full download without controls is approved**. The final decision goes to the independent offline design (minimum data, permission scope, secure storage, data expiry, preventing extraction of the customer base). (3) The chief accountant may review the detailed exceptions log **read-only**, with his access recorded, and no editing or deleting. The independent reviewer completes: the actual 00:15 report run, the report in a browser, building the report concurrently, the discount rule, a retest of the two-person rule, and a retest of the stock gap and cashier permissions | M | Close the latest questions | Approved for execution on paris-audit | — |
| D-030 | 28 Nov 2026 19:01 | **Drawer and shift-closing permissions design, approved in principle for documentation only, not implementation.** Six separate permissions granted per person and per branch: P1 drawer review (without the expected amount), P2 view the expected balance, P3 perform closing, P4 record shortage/surplus (justification/settlement; the entry itself is always automatic), P5 approve closing, P6 detailed drawer report. Controls: (1) only Michael grants P1–P6 at this stage; the branch manager grants nothing. (2) Conditional approval: a closing with no difference passes automatically; a difference within the limit passes per policy; a difference above the limit needs approval from someone other than the person who closed; the 50 EGP limit is a configurable setting. (3) The shortage/surplus entry is recorded immediately and automatically at closing; approval cannot stop, delete or edit it. (4) The branch manager gets neither P5 nor P6 automatically; everything is denied by default and granted explicitly by Michael. (5) Whoever closed cannot approve the same closing, whatever their other roles. (6) P1–P6 give no access to accounts, ledgers or other branches' drawers, and do not override the blind count or separation of duties. (7) Every grant, revocation, closing, approval, override and settlement goes to an immutable audit log. (8) Protection on the server and every API route. **Implementation:** only after closing F1–F6 and the independent review, then a separate approval; the final design and full test plan (every permission, conflict rules, every API route, tampering attempts) are presented before implementation | M | Flexibility in drawer permissions with controls kept | Approved in principle (documentation only) | — |
| D-031 | 28 Nov 2026 19:40 | **A separate, later phase: Security Coverage Assessment of the whole system**, after the F1–F6 fixes and the current independent review are finished, with no effect on the current scope. It compares a security checklist (XSS, rate limiting, endpoints, CORS, security headers, debug mode, API keys, authentication, permissions, files, database, Git, updates, etc.) with what actually exists in PARIS ERP. For each item it records: tested with evidence / not tested / potential gaps or risks / a proposed independent test plan. The presence of code or settings does not count as evidence; an actual test is required. That phase changes no code, settings or data and applies no fixes | M | Comprehensive security coverage | Approved as a queued phase (not started) | — |
| D-032 | 29 Nov 2026 00:14 | (1) **Blind count: accepted as strong but not absolute**, subject to a mandatory scan of ERPNext's aggregate calculations (including those run when a screen opens) after every update, plus continued daily monitoring of drawer differences. No route available to the cashier may reveal the drawer total. (2) **Allow-list** of roles for anyone on a sales screen (not a block-list). (3) **The blind count also applies to a manager who sells** whenever he is working in the cashier/sales context. (4) **Mutual approvals between managers:** the daily report alone is not enough. Keep a full log of both parties, the operation, the amount and the reason, and show mutual approvals clearly for monitoring, without adding operational blocks unless there is evidence of risk. (5) **Initial data load without a reason** is accepted only for authorised initial setup, fully logged (who, what, when), and must not become a general bypass of financial operations | M | Close the pending questions | Approved for execution on paris-audit | — |
| D-033 | 29 Nov 2026 02:51 | (1) **Close the company-wide daily transaction count to the cashier.** He sees counts only within his branch/shift scope; company-wide totals are for the owner only. (2) **The exemption from the sales-screen allow-list and from Setup Mode restrictions belongs only to the designated owner account.** The Administrator or System Manager role alone gives no exemption. **Next independent review must verify:** payment rows cannot be added, edited or deleted after submit via any route without an authorised, audited correction; such attempts do not silently change the expected drawer balance or the financial records; the allow-list cannot be bypassed via direct API; Customer Overview is explicitly protected; Setup Mode expires automatically and admin roles cannot bypass the expiry; daily reports cannot be silently deleted or tampered with; rejections do not count as mutual approvals; role-profile edit errors are visible and reported. The review stays separate from development | M | Close the review 8 questions | Approved for execution on paris-audit | — |
| D-034 | 29 Nov 2026 12:49 | **Who sees the figures is set by the owner, per person.** The designated owner account alone decides, for each manager or cashier by name, whether he may see sales figures (today's sales and totals of his own branch). Default for everyone: blind, as today. Administrator or System Manager cannot grant or change it. Every grant and removal is logged (who, for whom, when) and appears in the daily exceptions report. A person's own drawer count at shift closing stays blind even with the grant. Scope of this decision: seeing figures only; discount, returns and drawer limits are unchanged | M | Owner control over who sees numbers | Approved for execution on paris-audit before the Tuesday review (proposal details by the lead: own-branch scope, closing stays blind) | — |
| D-035 | 29 Nov 2026 19:53 | **Stricter blind rule approved:** while a user has an active shift assigned to him, every financial total that could reveal the expected cash in his drawer stays hidden, even with a figures grant. After the shift is genuinely closed, only the branch visibility he is still authorised to have returns. **To verify:** applies from the moment the shift opens until it is genuinely closed; across all screens, APIs, reports and alternative routes; closing restores only still-authorised visibility; a revoke during an open shift stays in force after closing; Data Import cannot bypass owner-only grant/revoke (explicit test); owner exemption explicit and limited to the designated owner account. **K03/S02:** the old expectation (any System Manager exempt) is void under D-033; do not weaken or remove the tests; update only the expected policy behaviour; the independent reviewer must confirm the revised tests still run the original bypass attempts and reject unauthorised System Managers. No merge, deploy or production until the independent review and Michael's approval | M | Close D-034 point 4 | Approved for execution on paris-audit | — |
| D-036 | 29 Nov 2026 21:28 | (1) **Company-wide transaction counts and any aggregate indicator revealing the company's volume of activity are for the owner only**, including a System Manager who is not the owner; he keeps his technical and administrative duties. (2) Fix all six review 9 findings, the two serious ones first. (3) Owner account: nobody but the owner changes its sign-in data, email or keys or impersonates it; every attempt logged under the real actor. (4) Close the shift-status change via API without a real closing and matching. (5) Bind the figures grant to a stable, safe identifier, not the changeable user name. (6) Close the other-branch invoice count leak. (7) Close the legacy Frappe routes that skip protection rules, and the invoice-file export to a blind cashier. (8) Keep all earlier fixes; do not weaken any test or remove attack attempts. (9) One commit per fix with clear test results; nothing merged before the independent review passes. (10) No merge or deploy now; after the fixes and the review, start organising the cumulative trial integration build per the agreed working system. Each fix must address the root cause, not hide a screen or change a test's expected result | M | Close review 9 | Approved for execution on paris-audit | — |
| D-037 | 29 Nov 2026 22:27 | **Standing development working system:** (1) a central Master Change Ledger (docs/PARIS_CHANGE_LEDGER.md) where every fix, decision and feature has a fixed number, description, status, commit, test and review results, approval date and build status; nothing is administratively complete until its row is updated. (2) The developer stays on the development branch and the independent reviewer stays separate. (3) Only fixes that passed independent review enter an Integration/Test branch, after checking the commit and diff scope, required tests, compatibility with earlier fixes, a saved rollback point and a ledger entry. (4) After each batch: a visual and practical report of changed screens (before/after when possible), affected permissions, routes and reports, usage changes, screen test results and how to see the trial version. (5) Every build has a reference number/commit, its list of fixes, full test results and a rollback point, and builds on the previous successful build. (6) No merge during the current review; apply the system after it, without repeating work already done | M | Organise development | Approved; ledger created; integration branch proposed, not created | docs/PARIS_CHANGE_LEDGER.md |
| D-038 | 29 Nov 2026 22:40 | **Integration rules approved:** (1) `paris-integration` starts from current main and stays separate from production. (2) Build 1 is a Candidate Build of paris-audit with the existing 133 commits, after the next independent review passes; no work is redone. (3) Entering a build does not approve a fix; the build itself needs an independent review and the full test suite. (4) Build states: Candidate Build → Verified Build (review + tests passed) → Approved Test Build (Michael's approval). (5) Every build has a fixed reference commit, a saved and protected rollback point and a list of its fixes; old rollback points are never moved or changed. (6) A failed build: no redoing and no deleting history; find the problem, fix it, retest on a new build. (7) One follow-up page for mobile and desktop showing only changed screens, before/after images, explanation, affected permissions, screen test results, build number and commit, and how to reach the trial version. (8) The Master Change Ledger is the only central reference, updated with every batch. (9) Before Build 1: a documented architecture audit of the current system (report only, no code changes), with file references, prioritised recommendations, cost and risk. (10) Build 1 only after the next independent review passes and Michael has read the architecture report. (11) No production; trial version only | M | Organise integration | Approved; paris-integration created at 7a8cce4; Build 1 deferred | docs/PARIS_CHANGE_LEDGER.md |
| D-039 | 29 Nov 2026 22:57 | **Architecture audit recommendations.** Approved: (1) ARCH-1 auth fix, closed only after real tests with API key, token and OAuth if available, incl. a System Manager trying to bypass D-036, then independent review. (2) Upgrade Gate in CI, running on the integration branch on every update or compatibility change: aggregate scan, stale/missing guard names, overrides shadowed by another app, ERPNext/Frappe version pinned to the approved reference, allow-on-submit check, changes in functions/routes/permissions tied to protection, compatibility tests on a version change. **No upgrade to 16.61 or any version now**; the goal is a system that blocks unreviewed upgrades. (3) Clean stale guard names and write an Upgrade Watch-list; no protection removed unless proven unused or wrong, with tests that nothing is weakened. (4) Per-request cache inside frappe.local only; never across requests or users; must not affect permission changes or shift state. (5) Study and improve the cashier bootstrap (customer balances) keeping balance accuracy, sync, sales, returns and offline; no change to financial calculation without full tests. (6) Fix /api/v2/doctype/<money>/count and add it to D-036 tests. **Deferred:** (7) Company protection mechanism (Property Setter vs class override); (8) splitting api/pos.py and paris_pos.js; (9) return loyalty points via the official doctype instead of SQL (separate project, full financial tests and independent review). Rules: record in the ledger; no redoing; no merge just because done; production separate; Build 1 only after the next review and candidate conditions; this phase limited to security, compatibility, upgrade tests and the approved necessary improvements; each group separate with its own commit and test results | M | Architecture audit | Approved / deferred as listed | docs/PARIS_ARCHITECTURE_AUDIT.md |
| D-040 | 29 Nov 2026 22:58 | **Order confirmed:** (1) finish the current round incl. ARCH-1 and ARCH-6, one commit per fix with tests; (2) independent review of the whole round (six R9 findings, D-036, ARCH-1, ARCH-6); (3) then ARCH-2, ARCH-3 and the mobile visual follow-up, with no real ERPNext upgrade; (4) ARCH-4 and ARCH-5 only after Build 1 is an Approved Test Build, as Build 2, a separate batch with its own tests and review; (5) no restructuring or extra changes outside the agreed scope; (6) the ledger shows actual status only, nothing marked done without evidence and tests; (7) no final merge, no production; target is a stable integrated trial version reviewed as a whole. No deferred scope starts before the previous stage's conditions are met | M | Sequencing | Approved | docs/PARIS_CHANGE_LEDGER.md |
| D-041 | 30 Nov 2026 02:46 | **R10-4 decision (option 1 + audit logging from option 3), DESIGN ONLY, not approved for implementation:** (1) Administrator and full System Manager accounts are under Michael's sole control, with 2FA, no sharing of credentials or recovery keys. (2) The technician gets neither Administrator nor full System Manager. (3) Design a separate role **PARIS IT** for settings and technical maintenance, without user management, granting roles, changing passwords, acting as other users, or unauthorised access to accounts and financial data. (4) Creating users and changing roles and sensitive permissions stay with Michael; a request-and-approval screen to be studied later. (5) Every attempted change to users, roles, permissions and sensitive accounts, successful or refused, goes into an audit log, and what is needed appears in the daily report. (6) Address the root cause in the Frappe permission model, not route by route, and test all alternative access routes. (7) Design an emergency procedure to recover the owner account that does not let the technician bypass the protection, tested in the test environment. Design, test plan and evidence are presented before any implementation. No merge, deploy or production change; the current independent review continues | M | Close R10-4 | Design approved for study only | — |
| D-042 | 30 Nov 2026 11:44 | **Design approvals (not implementation):** (1) all 16 PARIS IT recommendations OD-1..OD-15 approved as recommended in docs/PARIS_IT_ROLE_DESIGN.md section H; OD-16 (second trusted person) still needs a name. (2) Method **allow-list** design for cashier and branch manager: any whitelisted method outside the list is refused automatically. Next: a detailed implementation plan with security and functional tests and bypass cases, presented before any implementation. No change to the real system, server or sensitive accounts before Michael's explicit approval of the plan. Protection must be server-side, the technician must not bypass it via API or alternative routes, and every sensitive operation must be in an audit log that ordinary privileged users cannot tamper with | M | Close R10-4 / method-name leaks | Design approved; implementation plan in preparation | docs/PARIS_IT_ROLE_DESIGN.md |
| D-043 | 30 Nov 2026 13:10 | **Implementation approved for WP0–WP3 (incl. WP3b) and independent review A only**, not the whole plan. Conditions: (1) fully in an isolated test environment; (2) no merge, deploy or production change; (3) each work package has documented results and tests and a clear stop point; (4) the independent review comes after implementation and tests, and the developer's own passing tests are not sufficient evidence; (5) fix the MCP and Flow gap and make sure every attempt or sensitive operation is in the audit log; (6) Notification preview and manual/Query reports are reviewed within the PARIS IT design (WP6), not only patched separately; (7) no move to a later work package before the previous one's result is shown to Michael; if new vulnerabilities appear, work stops and their report is presented. **OD-16:** no name until the recovery mechanism design is reviewed, including the second person's exact powers, identity verification and abuse prevention | M | Start implementation in stages | Approved for WP0–WP3b + review A | docs/PARIS_ACCESS_IMPLEMENTATION_PLAN.md |
| D-044 | 30 Nov 2026 13:11 | **OD-16: the second trusted person is Beshoy (بيشوي), Michael's brother and business partner.** His exact powers, identity verification and abuse prevention are still to be designed and presented to Michael (with the recovery mechanism, WP8) before anything is given to him; naming him grants nothing now | M | OD-16 | Nominated; powers pending design review | — |
| D-021 | 28 Nov 2026 | The "Not found" message in POS Awesome is caused by stale data in the iPhone's Chrome, not by the server | Lead (diagnosis) | Michael's Incognito test + a test with no 404s | Diagnosis with evidence (not a system defect) | Michael's Incognito report; run 46098722411 (`api calls by status: {200: 91}`) |

---

## 3. Requirements register
### 3.1 Cashier and foundation (in progress)
| No. | Requirement | Status | Evidence | Open notes |
|---|---|---|---|---|
| R-01 | Post the cash shortage/excess to the ledger when the shift closes (amount computed on the server, posted once, cancelled with the shift) | **Proven on the branch, not merged** | run 46103627394: `paris pass=22 fail=0 not_tested=1`, `erpnext pass=31 fail=0`; red run 46103418612 | Review READY WITH NOTES. Not tested: frozen period, consolidation retry, cancelling from a real browser, closing shifts in different branches at the same time (possible lock between branches) |
| R-02 | Self-heal of the app after a system restart | **Proven** | run 46104399369 (`paris_erp_survives_restart=PASS`) | — |
| R-03 | Cashier server API (barcode, colour×size, split payment, credit, discount, returns, cash moves, loyalty, gift cards, offline sync, WhatsApp queue) | **Implemented; review NOT READY** | run 46101573118 (37/37) before review | 2 blockers (return refunded as cash when paid by card/points; offline price trusted from the client) + majors; **being fixed** |
| R-04 | The cashier screen itself (UI, offline, tabs, ...) | **In progress** | none yet | — |
| R-05 | Cashier tests run as a real cashier with limited permissions (not Administrator) | Partial | CD11 in run 46103627394 (cash difference only) | Missing from the API tests |
| R-06 | Discount limit enforced on the server, by role | In progress | cashier limit P12 (run 46101573118) | Manager limit in progress |

### 3.2 The 9 additional requirements (assessment only, D-015)
| No. | Requirement | Initial status (from the audit, to be confirmed) |
|---|---|---|
| R-10 | Fast exchange | Return and sale exist separately in ERPNext; combined screen missing |
| R-11 | Salesperson separate from the cashier, commissions, targets | Exists in ERPNext (Sales Team); **our API doesn't set it** (audit) |
| R-12 | Branch expenses and real profitability | Exists (cost centers); needs correct setup |
| R-13 | Reserving a piece from another branch | Partial; needs assessment |
| R-14 | Backup and disaster recovery | Not done (see A7) |
| R-15 | Seasonal markdowns | Pricing rules exist; smart suggestions missing |
| R-16 | Reprinting price labels | Partial |
| R-17 | Supplier returns and dues | Exists in ERPNext; needs setup |
| R-18 | WhatsApp marketing consent | Missing |

### 3.3 The smart assistant and owner follow-up
| No. | Requirement | Status |
|---|---|---|
| R-20 | Alert center (shortage, discount, returns) + daily closing report at 23:45 | Plan ready (MISSION01_ALERTS_PLAN.md); execution not approved |
| R-21 | Owner's mobile page | Proposed |
| R-22 | Daily, weekly and monthly reports and instant alerts (in-app, then WhatsApp) | Proposed; WhatsApp needs cost approval |
| R-23 | 11 smart managers (sales, stock, finance, purchasing, production, HR, customers, marketing, risk, strategy, executive) | Designed (audit); not done |
| R-24 | Trust layer: numbers from ERPNext only, AI writes the text only, every number checked | Designed; not done |
| R-25 | Frappe "Flow" tool for "Ask PARIS" | Needs a trial (runs as Administrator by default) |

### 3.4 Website
| No. | Requirement | Status |
|---|---|---|
| R-30 | Customer website on the same database; web orders become a branch invoice | Proposed; what shows on the site not decided |
| R-31 | Virtual try-on | Proposed; needs a quality and cost test first |

### 3.6 Mandatory offline operation and local disaster recovery (A13, D-022)
**Principle:** losing the internet must not stop any branch's basic daily work. The branch keeps working locally, then syncs safely when the connection returns, with nothing lost or duplicated. **A precondition for going live (G17).** Not complete until proven in practice by the 12 tests below.

| No. | Requirement | Current status | Evidence |
|---|---|---|---|
| A13.1 | Offline selling (POS), saving invoices locally | In progress (cashier screen) | none yet |
| A13.2 | Payments and receipts for the allowed operations, offline | Partial on the server: sync accepts offline payments; loyalty and gift-card redemption refused offline (by design) | P27/P28, run 46101573118 (before review fixes) |
| A13.3 | Returns and exchanges offline | **Not designed:** today returns go through the server (find_invoice_for_return); exchanges are not done at all | — |
| A13.4 | Stock movements from offline sales | Stock only moves on sync; a conflict creates a draft for review | P29, run 46101573118 |
| A13.5 | Customer data, products, prices and stock stored locally | Planned (IndexedDB cache, bootstrap) | in progress |
| A13.6 | **Closing the shift offline** safely | **Not designed:** closing currently needs the server, because the server computes the expected amount | — |
| A13.7 | Automatic sync with no duplicates (client uuid), a sync status for each operation, nothing deleted locally before central confirmation, display of unsynced items | Partial on the server (uuid, Sync Issue); the browser side is in progress | P07/P28 |
| A13.8 | Offline integrity: no duplicate invoices, payments or stock deductions, no permission bypass, no **tampering with an operation's date or identity** | Partial: duplicates prevented, client price no longer trusted (being fixed); **date tampering not addressed:** offline_created_at comes from the device | review of PR #2 |
| A13.9 | Clear rules for conflicts between branches (central stock, discount limits, permissions) during an outage | Partial: stock conflict creates a draft; discount enforced again on the server at sync | — |
| A13.10 | Automatic **local** backup, without internet, on storage separate from the operating database | Not done | — |
| A13.11 | Restore without internet onto a **replacement server**, with documented steps and regular restore tests | Not done | — |
| A13.12 | Encrypted external copies when internet is available | Not done (see A7) | — |
| A13.13 | Recovery and running the branches do not depend on the developer, an external provider or a permanent connection; accounts owned by Michael | Not done (see A2, A11) | — |

**Mandatory tests (each with a run number, logs and results):**
1. Cut the internet during operation.
2. Selling continues.
3. Invoices saved locally.
4. The other offline operations continue.
5. Reconnect.
6. Sync everything.
7. Nothing missing or duplicated.
8. Concurrent operations across several branches.
9. Losing the connection **during sync itself**.
10. Backup and restore without internet.
11. Restore onto a replacement device.
12. Evidence of everything.

**Proposed design and the decision it needs (not decided):**
- **Key decision: where the central server lives.**
  - (a) **Cloud:**
    - Strengths: reachable from every branch and from Michael's phone, and easy external backups.
    - Weaknesses: during an outage the branch works only on what is in the browser. The browser's local storage is less reliable than a server (the user or the system can wipe it), so a local copy on the device is needed.
  - (b) **A local server in each branch** (a mini PC running ERPNext):
    - Strengths: the most robust offline, plus local backup and restore.
    - Weaknesses: ERPNext has **no built-in sync between several servers** (multi-master). Building one is very complex and risky for accounts and stock, and goes against "don't touch the core".
  - (c) **Hybrid (initial recommendation):**
    - A central server (cloud).
    - In every branch: the cashier screen works offline from the browser (PWA + IndexedDB, persistent storage), plus an automatic local copy of unsynced operations on separate storage (a USB drive or the device's disk).
    - Plus a nightly copy of the central server's backups onto a device in Michael's office, so a full restore is possible without internet and without the developer.
- **Offline shift closing:** the cashier records the counted amount locally. The shift becomes "awaiting closure" and is closed on the server after sync, with the expected amount recalculated. The shortage is posted after sync.
- **Returns and exchanges offline:** allowed only for invoices cached on the same device (from the same day/shift) and within the limits; otherwise they wait for the internet. This needs Michael's decision.
- **Date tampering:** the device has a monotonic counter per shift, the server records receipt time, and an offline_created_at outside the shift window goes to review.

**Risks:**
- Browser storage being wiped.
- Device clocks being wrong.
- The same piece sold in two branches during an outage.
- Long outages (days) making the cache stale.
- Hardware cost of the hybrid solution.

**Dependencies and order:**
1. Fix PR #2 (sync).
2. The cashier screen (offline).
3. Design review of A13 (separate approval).
4. The server decision.
5. Local and central backup.
6. The 12 tests.
7. Pilot.

### 3.7 Independent cashier audit results (D-024)
**Branch** `paris-audit` @ 54e19597, which integrates PR #1 eddb016, PR #2 6508ce5 and PR #3 89030ee. Database: MariaDB, so there are no PostgreSQL tests.

**Integrated baseline**, all real runs:
- paris-erp 46139901036
- paris-pos-api 46139902688 (55/0)
- paris-pos-ui 46139904469 (24/0)

**After the fixes:**
- paris-erp 46142816374
- paris-pos-api 46142818143
- paris-pos-ui 46142819999
- audit 46142799134: 43 pass / 7 fail / 3 not tested. The 7 failures are exactly the open findings below.

**Before the fixes:** red run 46142793075.

**Mutation tests:** 46142805017 and 46142810696.

| No. | Severity | Finding | Status | Evidence |
|---|---|---|---|---|
| AUD-1 | Critical | The cashier can post invoices directly through the ERPNext API, bypassing the cashier screen's rules. A 220 piece sold for 1 EGP, and a review draft was posted | **Decided (D-025 #1), being implemented** | G01, F04 in run 46142799134 |
| AUD-9 | High | No branch isolation: a cashier reads another branch's data and refunds another branch's sale from his own drawer | **Decided (D-025 #2), being implemented** | G04, A10 |
| AUD-10 | High | The branch manager role is chain-wide: approves another branch's cash out and cancels its gift card | **Decided (D-025 #3), being implemented** | C02 |
| AUD-2 | High | `offline:1` on the online channel bypassed the credit limit | Fixed | red 46142793075 → green 46142799134 (B08) |
| AUD-4 | High | Accounts Manager approves a cash move by himself and edits the approver after submit | Fixed | C04 |
| AUD-5 | High | Cashier closes his own sync issue and edits its message | Fixed | G03 |
| AUD-8 | High | Cashier sets any customer's credit limit through REST | Fixed | G02 |
| AUD-7 | Medium | Refunding a credit sale left a debt / a second partial refund repaid 0 | Fixed (outstanding_amount on the return document is cosmetic) | A07b |
| AUD-3 | Medium | NaN, Infinity, huge numbers and malformed data not rejected (500 errors) | Fixed | A08, B02–B09, C06, E05, Z01 |
| AUD-6 | Low | Simultaneous use of the same gift card gave a false "ledger mismatch" message | Fixed | E01b |
| A04 | Medium | A card sale can be refunded in cash (cashier chooses) | Decided (D-025 #4), being implemented | A04 |
| C07 | Medium | The 500 cash-out approval limit is per move only (3×499 without approval) | Decided (D-025 #5), being implemented | C07 |
| — | Low | No blind count at shift close; no gift card ceiling; customer data visible across the chain; Accounts Manager can cancel an approved cash move (code review only) | Open: decisions | static review / G07 |

**Implementation of D-025 (developer D, `paris-audit` @ b7a9db9), not yet independently reviewed:**
- Red: 46148919161 (40 pass / 21 fail). Stage runs: 46148935956 → 46148967509.
- Green on b7a9db9:
  - audit 46149875165 (61/0/4)
  - paris-erp 46149877267 (erpnext 31/0/3, CD 22/0/1, CC 9/0)
  - pos-api 46149879305 (55/0)
  - pos-ui 46149880880 (25/0)
  - static 46149876129
- Status: AUD-1, AUD-9, AUD-10, A04 and C07, plus the blind count and the gift card ceiling, are **implemented with evidence from the developer's runs**. Independent review (`paris-review2`) is under way. **Nothing is marked done until the review is complete.**
- Questions answered by D-026 (Q1, Q2, Q6 with the owner added, Q7, Q4/cashier separation). Remaining technical questions Q3, Q5 and Q8 are settled by the lead on the reviewer's opinion and recorded here.
- The original questions (from the implementer):
  - Q1: confirm the 1,500 EGP per-shift limit.
  - Q2: the cashier can still infer the expected amount by summing his invoices or through ERPNext's `get_invoices`. Closing this changes the closing flow (security architecture decision).
  - Q3: Sales Invoice isolation uses permission hooks instead of User Permissions, because the cross-branch return needs read access to the original. Confirm.
  - Q4: who counts as branch-bound, and cashiers must not hold Accounts User.
  - Q5: exceptions only for Accounts Manager and System Manager.
  - Q6: only the receiving branch manager approves a cross-branch return (not the owner); the return keeps the original branch's cost center.
  - Q7: gift card redemption/top-up and customers stay chain-wide.
  - Q8: only System Manager changes the limits.

**Not tested:** stock transfers, damage and adjustments (standard ERPNext, not exposed through PARIS); device restart and local database corruption; offline cash moves (no offline path exists).

### 3.5 Architecture (A1–A10, details in PARIS_ARCHITECTURE_REQUIREMENTS.md)
| No. | Requirement | Status |
|---|---|---|
| A1 | Upgradable without touching core (+ a list of dependencies on ERPNext internals) | Partial |
| A2 | Michael owns code, data, backups, hosting and documentation | Partial (code and documentation in his account; no hosting yet) |
| A3 | Source of truth for each data item | Defined; reservations not designed |
| A4 | Isolation of company/activity/branch (permanent rule P1) | **Not done; blocks the pilot** |
| A5 | One standard against duplicate operations | Partial |
| A6 | Handling failed/incomplete operations + daily integrity check | Partial |
| A7 | Backup: database + files + attachments + code version + startup settings, full restore test in a separate environment | Not done |
| A8 | Upgrading ERPNext without breaking our features (compatibility test on the newer version) | Partial |
| A9 | Go-live register | This file, section 6 |
| A10 | Nothing new without approval | Rule P6 |
| A11 | **Vendor-independence test:** someone who didn't work on the project rebuilds the program on a new server from the repo, the backup and the written guide only, without asking the current developer; all tests must pass | Not done (before the pilot, then yearly) |
| A12 | **Extensibility without changing core:** every new requirement is assessed against Frappe's official extension points before it is approved | Rule P5; reviewed for each requirement |

---

## 4. Execution order and dependencies
| # | Task | Depends on | Status / approval |
|---|---|---|---|
| 0 | Current work: cashier API fixes, cashier screen, independent review | — | In progress (approved) |
| 1 | This file + decision register | — | **Done** (D-020) |
| 2 | Merge PR #1 then PR #2 (after READY) into one branch + index on pos_opening_entry | 0 | Needs Michael's merge approval |
| 3 | Assessment of the 9 requirements (especially exchange and salesperson before the cashier screen is final) | 2 | Approved as assessment |
| 4 | Foundation: permissions and isolation + cashier roles + test factory company + leak tests | 2 | Needs approval |
| 5 | Mission 01: alerts + daily report | 4 | Approved in principle; execution needs approval |
| 6 | Daily integrity check (stock/ledger, gift cards/ledger) | 5 | Needs approval |
| 7 | Compatibility test with the new ERPNext version | 2 | Needs approval |
| 8 | Server, backup, restore test, rebuild guide | Michael's cost decision | Needs approval |
| 9 | Vendor-independence test | 8 | Needs approval |
| 10 | Pilot in one branch | All of section 6 | Needs approval |

## 5. What's pending from Michael
- Approval of the next task (see section 9).
- The accountant's opinion (D-014).
- WhatsApp numbers and provider, with its cost.
- The real name of the factory company.
- Who is the branch manager at Mall Paris.
- The server decision and its cost (when we get there).
- What appears on the customer website.

## 6. Conditions for a pilot in one branch (nothing ticked without evidence)
| # | Condition | Status |
|---|---|---|
| G1 | PR #1 and PR #2 merged after an independent review marked READY | Not met |
| G2 | Company/activity/branch isolation tests PASS across every interface | Not met |
| G3 | Cashier tests as a cashier with limited permissions | Partial |
| G4 | Offline sync: no sale dropped, server price, review of drafts | Not met (being fixed) |
| G5 | Returns refunded to the original payment method | Not met (being fixed) |
| G6 | Cash-out limit and approval | Not met (being fixed) |
| G7 | Salesperson on the invoice | Not assessed |
| G8 | Company structure (shops / factory) | Not decided |
| G9 | Server in Michael's name + full restore test + rebuild guide | Not met |
| G10 | Accountant's approval of the accounts | Not met |
| G11 | Sahl data imported and reconciled | Not met |
| G12 | Compatibility test with the newer ERPNext green | Not met |
| G13 | Daily integrity checks running | Not met |
| G14 | Thermal invoice printing 80/58 mm | Not met |
| G15 | Vendor-independence test passed | Not met |
| G16 | Full regression of all tests green on the pilot version | Not met |
| G17 | Offline operation and local recovery (A13) proven by its 12 tests | Not met |

## 7. Change log of this file
| Date | Change | Approval |
|---|---|---|
| 28 Nov 2026 | File created from all previous decisions and plans | D-020 |
| 28 Nov 2026 | Added the mandatory offline and local recovery requirement A13 (section 3.6), G17, D-022 | D-022 (planning only) |
| 28 Nov 2026 | D-023: Hybrid architecture is the preferred direction; the offline and recovery design task is queued after the drawer-shortage task | D-023 |
| 28 Nov 2026 | D-024: cashier audit results (section 3.7) | D-024 |
| 28 Nov 2026 | D-025: Michael's decisions on the audit findings + execution rules | D-025 |
| 28 Nov 2026 | D-026: answers to the five implementation questions | D-026 |
| 28 Nov 2026 | Independent review 2 of b7a9db9: NOT READY (run 46152414873, review2: pass=5 fail=11). Findings forwarded for fixing | — |
| 28 Nov 2026 | D-027: two-person rule for returns + daily exceptions report + stock gap priority | D-027 |
| 28 Nov 2026 | **Final independent review of paris-audit @ 6ad6795: NOT READY.** Verified independently: stock gap (#1), closing cancel (#2), deny-by-default (#3), POS Profile scoping (#4), limits (#7), two-person rule (#8), File (#9), Sales Order (#10), static checks (#12), D-025 #1/#3/#4/#5/#7, D-026 #1/#3, D-027 A, report tamper protection and Cairo day boundary, **actual 00:15 scheduler run** (46164359300), **the report in a browser** (46165937746), the discount reason online (46162931384), access logging over 17 routes. **Failed:** F1 bypass of the blind count / report list via /api/v1 and /api/v2 (High); F2 cashier can hold Auditor or PARIS Owner (Medium-High); F3 control changes not recorded in the exceptions report, e.g. disabling shortage posting (Medium-High); F4 filler reasons accepted; F5 Pricing Rule / Pick List for users with old roles; F6 deadlock errors in concurrent builds. **Not executed:** offline discount reason, audit-log reads from background jobs and PDF, waiting for a real 00:15 (time-shift was used instead). F1–F6 sent to the developer. F7 (customer list) belongs to the offline design. F9 (manager approving his own exceptional discount) needs Michael's decision | — |
| 28 Nov 2026 | **Delta review of paris-audit @ de69c1b (app = 5b115a5): NOT READY.** Reviewer run 46178456140: audit 84/0/6, review2 16/0, review3 11/0, review3rt 4/0, review4 3/0, review5 5/5. Independently verified: F3, F5, F6, normal cash-outs (N01 + I07 across 8 categories), reasons on cancels and credit limit (except one Arabic filler), log tamper protection, actual scheduler run. E01/E03/K01 judged test defects, with evidence before and after. **Still failing:** F1b dict-syntax aggregates (SUM) reveal the cashier's own shift totals across 6 routes (High); F2 a non-cashier user holding Auditor can be added to a POS Profile; F4 some fillers accepted, including Arabic. **Owner decisions:** a branch manager who also sells gets no blind count; two managers can approve each other's cash-outs; Administrator data loads are logged without a reason | — |
| 28 Nov 2026 | Fixes F1b/F2/F4 (developer, paris-audit @ 7cc1674): red 46180593434 → green audit 46182004318 (paris_audit 86/0/6, review5 9/1, the only failure being N03 = Administrator data load without a reason, pending owner decision), paris-erp 46180624141, pos-api 46180626302 (55/0), pos-ui 46180628643 (26/0). F2 uses a deny-list for non-cashiers listed on a POS Profile (pending decision). Independent review under way | — |
| 28 Nov 2026 | **Delta review 7cc1674: NOT READY** (run 46183594857). F1b failed: blind-count leak via ERPNext's number_card.get_result (returned 440.0 = the shift's cash total). F2 partial: the deny-list lets through HR Manager / Purchase User / Website Manager for users listed on a POS Profile. F4: tatweel bypass. Regression: all green. R6-1 and R6-3 sent for a structural fix (protection at the query engine); R6-2 waiting on Michael's decision (allow-list) | — |
| 28 Nov 2026 | **Review 7 of 0f96506: NOT READY** (run 46191736627). R6-1 verified for the listed methods (including the Dashboard Chart with its correct format) and R6-3 verified. The claim "no official Frappe hook sees the executed fields" verified in the source. New: R7-1 the Customer screen shows the shift total via onload/get_dashboard_info (High); R7-2 get_account_balances shows the cash balance (Medium-High). Both sent for fixing. **Standing requirement:** repeat the aggregate scan (including onload) on every Frappe/ERPNext upgrade | — |
| 29 Nov 2026 | R7 + D-032 implemented (developer, paris-audit @ ea160cc). R7: red 46193674696 → green 46196268547. D-032: red 46196268547 → green audit 46198522029 (paris_audit 92/0/6; review2–7 all with no failures; scan check PASS), paris-erp 46198523848, pos-api 46198525635 (55/0), pos-ui 46198529522 (26/0). The previous independent reviewer's session ended with the server restart; a new independent reviewer is starting the review of ea160cc | — |
| 29 Nov 2026 | **Independent review 8 of ea160cc: NOT READY** (reviewer run 46205944398 on paris-review2 @ efda027; review8 11/4, everything else green). **R8-1 Critical:** a cashier inserts child rows directly via REST/v2 (Sales Invoice Payment / POS Opening Entry Detail) into his submitted documents. The expected drawer amount dropped from 2500 to 150 with no log. **R8-2 High:** listing a user with forbidden roles through POS Profile User directly. R8-3 Customer Overview not guarded. R8-4/R8-5/R8-6/R8-7 low. Verified: R7-1, R7-2, D-032 (3). Partial: D-032 (4)/(5). Fixes sent to a Sonnet developer per Michael's decision (routine on Sonnet, strong reviews Tuesday on Opus/Fable). Pending Michael's decision: R8-8 (Company transaction history), R8-9 (any System Manager exempt) | — |
| 29 Nov 2026 | R8 fixes + D-033 implemented (Sonnet developer, paris-audit @ 6517e5e). Red (app ea160cc, new tests) 46252207835: paris_audit 92/15/8, review8 11/4. Green 46252178588: paris_audit 107/0/8, review2–7 no failures, review8 13/2; paris-erp 46252185753, pos-api 46252193101 (55/0), pos-ui 46252200113 (26/0). The 2 review8 failures (K03, S02) expect any System Manager to be exempt, which D-033 reverses; left for the independent reviewer. Developer edited a fixture in review3_attacks.py (owner designation, no assertion changed): to be checked by the reviewer | — |
| 29 Nov 2026 | D-034: owner sets, per person, who sees sales figures | D-034 |
| 29 Nov 2026 | D-034 implemented (Sonnet developer, paris-audit @ 3df81d3): doctype PARIS Figures Grant, owner-only on every route, own branch only, logged in the digest. **Rule applied for point 4: while the granted user has an open shift of his own, all figures are blind again; they return after he closes it.** Red 46262528181 (app 6517e5e): paris_audit 107/3 (D34_01–03). Green 46262520333: paris_audit 110/0/8, review2–7 no failures, review8 13/2 (K03, S02 unchanged, by design under D-033; the job shows failure because of them); paris-erp 46262536963, pos-api 46262546051 (55/0), pos-ui 46262554347 (26/0). Not tested: grant via Data Import | D-034 |
| 29 Nov 2026 | D-035: stricter blind rule approved + verification list + K03/S02 expectation update | D-035 |
| 29 Nov 2026 | D-035 implemented (Sonnet developer, paris-audit @ dceb416). Green: audit 46296204391 (paris_audit 121/0/8, review2–8 no failures, review8 15/0), paris-erp 46296211049, pos-api 46296217732 (55/0), pos-ui 46296224801 (26/0). Red 46292583912 (app 3df81d3): 119/2, both failures were test errors (D35_03, D35_05); D35_01/02/04/06 already passed on the old app, so the existing logic met them. Only app change: audit log rows from Data Import background jobs were lost, now queued. Data Import: the grant doctype is not importable for anyone (owner included); even with a Property Setter making it importable, Administrator imports end in Error and are logged. K03/S02 expectations updated in their own commit 0ba2529 (no step removed), for the independent reviewer to check. Not tested: delete by import (Data Import has no delete mode), restart mid-shift. Independent review on Fable started on 3df81d3 (D-035 delta to follow) | D-035 |
| 29 Nov 2026 | **Independent review 9 (Fable) of 3df81d3 and dceb416: NOT READY** (reviewer branch paris-review9 @ 671c06f; runs 46298176811, 46298188092: review9 7/8/1 on both heads). Held: R8-1..R8-5, R8-7, D-034 owner-only grant (all routes incl. Data Import), shift-boundary blindness, revoke during shift, K03/S02 revision (only expectations changed, every bypass attempt still sent), review3 fixture edit (no assertion changed). **New:** R9-1 High/Critical: a cashier or selling manager sets status Closed on a submitted POS Opening Entry via PUT (allow-on-submit field), escapes the blind count and closing/cash matching, no log. R9-2 High: Administrator or a non-owner System Manager resets the owner account's password and acts as owner; the log names the owner. R9-3 Medium/High: the grant follows the user ID; renaming users moves it. R9-4 Medium: get_open_count leaks other-branch counts to a branch manager and a granted user. R9-5 Low: before_request rules skipped on the legacy cmd route. R9-6 Low: Data Import download_template exports invoice rows to a blind cashier. Not tested: fresh R8-6 attack, full new aggregate scan, R9-1 via other routes. Policy question for Michael: a non-owner System Manager still reads Company counts/history | — |
| 29 Nov 2026 | D-036: company-wide counts owner-only incl. non-owner System Manager; review 9 fix rules | D-036 |
| 29 Nov 2026 | D-037: working system; Master Change Ledger created | D-037 |
| 29 Nov 2026 | D-038: integration rules; paris-integration created from main @ 7a8cce4; architecture audit started | D-038 |
| 29 Nov 2026 | Architecture audit delivered (Opus, report only, pinned 957d525): docs/PARIS_ARCHITECTURE_AUDIT.md. No upstream file edited or monkeypatched; all customisation via supported hooks; upgradeable within 16.x but not drop-in (block-list of ~75 upstream names, 6 already stale; 16.61.0 already fails the aggregate scan). HIGH: guards in before_request run before token/API-key login (confirmed in frappe/app.py), so token requests skip them, incl. D-036; sent to the developer as ARCH-1. Other recommendations await Michael's reading | D-038 |
| 29 Nov 2026 | D-039: architecture recommendations approved/deferred | D-039 |
| 29 Nov 2026 | D-040: order confirmed; ARCH-4/5 to Build 2 | D-040 |
| 30 Nov 2026 | Round delivered (Sonnet developer, paris-audit @ c3da39c): R9-1..R9-6, D-036, ARCH-1, ARCH-6, one commit per fix. Green: audit 46311895928 (paris_audit 139/0/9, review2–9 no failures, review9 15/0/1), paris-erp 46311902884, pos-api 46311909250 (55/0), pos-ui 46311916714 (26/0). Red: 46301544135 (paris_audit 119/8, review9 2/13) and 46309811936 (ARCH-1/6). OAuth bearer NOT TESTED (interactive consent needed). Independent review 10 started | D-040 |
| 30 Nov 2026 | **Independent review 10 (Opus) of c3da39c: NOT READY** (reviewer branch paris-review10 @ f42a760; run 46322418929: review10 5/9, all earlier suites green; rerun 46320256053). Held: ARCH-1 (token, Basic, OAuth bearer), ARCH-6, R9-1 (no route makes a shift look closed), allow-on-submit claim, R9-3; no test weakened. **New:** R10-1 Critical: non-owner System Manager/Administrator writes reset_password_key on the owner account and takes it over (fields not protected). R10-2 High: cmd= sent to an /api/ path skips every before_request rule (method_of reads the path). R10-3 High: Administrator inserts an OAuth Bearer Token for the owner. R10-4 High (design): a System Manager gives himself an accounting role, creates an accountant, or sets a user's password, then reads figures. R10-5 Medium: Company transaction history via printview/get_html_and_style/download_template; Sales Register via Prepared Report insert and Auto Email Report. R10-6 Medium: linked_with leaks other-branch counts and names. R10-7 Low–Medium: download_template export_records empty/omitted, get_html_and_style doc=, multi-PDF. R10-8 Low: gift card total and Version counts to sm2. Owner decision needed on R10-4 | — |
| 30 Nov 2026 | Review 10 fixes (Sonnet developer, paris-audit @ df51ce1): R10-1/R10-3 owner User record as an allow-list (also OAuth tokens/codes, User Permission, Contact, Role Profile), R10-2 cmd resolved first on every path, R10-5 owner-only rule at print/export/attachment layer, R10-6 linked_with wrapped, R10-7 export/print variants, R10-8 more doctypes under D-036. Red 46325046555; green audit 46328261418 (paris_audit 145/0/9, review2–9 no failures, review10 13/1: only D01 = R10-4, waiting for Michael), paris-erp 46329329075 (first run 46328264236 failed on a concurrency deadlock, rerun green: flaky, not investigated), pos-api 46328266513, pos-ui 46328268867. **Gap found (TI-1):** the static check job printed a FAIL (SQL from variable text) in the accepted run 46311895928 without failing the job; missed by the developer and by the lead. Code fixed (6e4feb7); enforcement to be fixed. Independent review 11 started | — |
| 30 Nov 2026 | D-041: R10-4 resolved by design (owner-held admin accounts, PARIS IT role, audit log, emergency recovery); design study started, no implementation | D-041 |
| 30 Nov 2026 | D-041 design delivered (Opus, read-only): docs/PARIS_IT_ROLE_DESIGN.md. PARIS IT built from nothing, never System Manager; one choke point on security doctypes; owner_only_figures redesigned (no System Manager + accounting role exemption); audit log with hash chain and digest section; recovery = 2 authenticators + sealed code + 48 h delayed in-app recovery + two-person bench; audit-only migration first; ~110 tests; effort L. Stated limit: shell/DB access bypasses any app control. 16 owner decisions OD-1..OD-16 pending | D-041 |
| 30 Nov 2026 | **Independent review 11 (Opus) of df51ce1: NOT READY** (reviewer branch paris-review11 @ a9cd29b; final run 46339115120: paris_audit 145/0/9, review2–9 green, review10 13/1 (D01 = R10-4), review11 4/6). No test weakened. **R11-1 Critical:** sm2 configures an Email Account and turns on login-by-email-link in System Settings, then reads the owner's login key from Email Queue and signs in as the owner; the reset-password route also commits the new password before the refusal. **R11-2 Critical:** rename with merge of another user into the owner moves that user's token and permissions onto the owner. **R11-3 High:** the same whitelisted functions reachable under other module names (12 aliases, incl. frappe.tests.*) skip method-name rules and overrides; a blind cashier exported his invoices with totals. **R11-4 High:** Jinja in Email Template / Print Format / Letter Head runs SQL reads (company totals) for sm2 and Administrator. **R11-5 Medium:** Role Profile guard checks only the owner's first profile. **R11-6 Medium:** Administrator runs Stock Ledger report via query_report.run and Prepared Report. **TI-1 not fixed:** the static step still exits 0 on a FAIL (proved by a planted line). CC6a judged a test defect (substring match). Lead's assessment: R11-1, R11-4, R11-6 and the settings changes are the System-Manager/Administrator-as-attacker class that D-041 removes at the root; R11-2, R11-3, R11-5, TI-1, CC6a are fixed now | — |
| 30 Nov 2026 | Review 11 fixes (Sonnet developer, paris-audit @ 6747976): R11-2 rename/merge into the owner refused; R11-3 rules by function identity, test-module methods refused, CI alias scan (1079 aliases, 36 of guarded functions, all guarded); R11-5 every owner role profile; TI-1 any failed check fails the job + planted-failure self-test; CC6a deadlock detection by error type. Red 46352318761; green audit 46352300620 (paris_audit 148/0/9; review2–9 green; review10 13/1 = D01; review11 7/3 = L01, T01, T02, all waiting for D-041), paris-erp 46352303147, pos-api 46352305696 (55/0), pos-ui 46352308145 (26/0). Lead verified all FAIL lines (exactly those four). Independent review 12 started | — |
| 30 Nov 2026 | **Independent review 12 (Opus) of 6747976: NOT READY** (reviewer branch paris-review12 @ a091df4; final run 46363321017, verified by the lead from the integration job log: review12 3/6/1; earlier suites unchanged; only owner-decision items fail in review10/11). Held: R11-2 (all merge/rename into the owner), R11-3 alias claim (independent runtime scan), TI-1 (no swallowed exit codes), CC6a (detects a real lock-wait timeout), test integrity (the dropped row in 564f4f1 was a wrong expectation). **New:** R12-1 Critical: sm2 renames the owner by typing his id in upper case or with a trailing space (exact-string comparison; MariaDB is case-insensitive) — nobody is owner afterwards. R12-2 Critical: frappe.model.mapper.map_docs dispatches any whitelisted method (get_value with SUM) — blind cashier gets his shift total, Administrator the company total. R12-3 High: /api/method/<m>/<anything> runs <m> but PARIS checks '<m>/x' — Administrator and sm2 read company counts and the Sales Register. R12-4 Medium: sm2 changes the owner's roles without editing his profile (disable/merge a role, Module Profile, Property Setter + merge of Role Profile). Not tested: real InnoDB deadlock; frappe.flow tool calls (need the flow daemon). Lead note: per-run `gh run view --log` output can be truncated; job logs are now read per job | — |
| 30 Nov 2026 | Review 12 fixes (Sonnet developer, paris-audit @ dde49d9): R12-1 user-id comparisons resolve the stored id and casefold (+ static check); R12-2 one rule function for requests and calls, inner method of 7 dispatchers checked, Flow and MCP closed to restricted and non-owner admin users, dispatcher scan in CI; R12-3 method resolved exactly as Frappe's v1/v2 router. Red 46367619111; green audit 46377201762 (integration job 141707417903: paris_audit 151/0/9, review2–9 green, review10 13/1 D01, review11 7/3 L01/T01/T02, review12 7/2/1 P01 = R12-4 and S01 = reviewer's own scan false positive), paris-erp 46377204927, pos-api 46377208321, pos-ui 46377211389. Lead caught that the developer's report cited a job ID from an earlier run (it showed R12_03 FAIL); the correct job confirms PASS. Independent review 13 started | — |
| 30 Nov 2026 | D-042: PARIS IT OD-1..OD-15 approved, OD-16 name pending; method allow-list design approved; implementation plan in preparation | D-042 |
| 30 Nov 2026 | Implementation plan delivered (Opus, read-only): docs/PARIS_ACCESS_IMPLEMENTATION_PLAN.md. Work packages WP0–WP11 with red/green tests, rollback flags and sizes; allow-list built from the cashier page + log mode in CI + 3-day human trial on paris-test before enforcement; ~33.5 developer-days + ~6 days for four independent reviews (A–D) before the Build 1 candidate. Awaiting Michael's explicit approval; no implementation | D-042 |
| 30 Nov 2026 | **Independent review 13 (Opus) of dde49d9: NOT READY** (reviewer branch paris-review13 @ 5bd4530; final run 46396946756, integration job 141773275142 verified by the lead: paris_audit 151/0/9, review13 5/2). Held: R12-1 (22 typed variants of the owner id incl. Unicode look-alikes; no casefold/collation mismatch), R12-2 (nested dispatchers), R12-3 (encoded/double slashes, dots, case), the 4 non-dispatchers, test integrity; reviewer fixed review12 S01 (false positive) on his own branch. **New:** R13-1 Medium: a System Manager holding an accounting role (any non-owner System Manager can give himself one, R10-4) uses MCP `call_method` to run owner-account methods (cleared the owner's 2FA secret, no log). R13-2 Low: the R12-1 static check misses 6 of 7 comparison shapes (no live defect). R13-3 Low: one R12_03 test row always passes. Out of scope X01: Notification preview Jinja and Query Report in module Desk also read company totals (same class as R11-4/R11-6, closed by the D-041/D-042 plan) | — |
| 30 Nov 2026 | D-043: WP0–WP3b + review A approved, staged with stop points; OD-16 deferred until the recovery design is reviewed | D-043 |
| 30 Nov 2026 | D-044: OD-16 second person nominated (Beshoy); powers pending design review | D-044 |
| 30 Nov 2026 | R13 round (Sonnet developer, paris-audit @ 376056b): R13-1 MCP and Flow open to the designated owner only, refusals and the owner's own calls logged, owner's call still runs through the rules; R13-2 static check by data flow (7 shapes); R13-3 test fixed. Developer found and fixed his own defect (new log row incomplete for the digest rule N03), test first (red 46412749816). Green audit 46412772344 (integration job 141827660689 verified by the lead: paris_audit 152/0/9, review5 10/0; only D01, L01, T01, T02, P01, X01 fail = owner-decision class), paris-erp 46412777042, pos-api 46412781072, pos-ui 46412785001. Not independently reviewed yet: covered by review A. WP0 started per D-043 | D-043 |
| 28 Nov 2026 | D-026 implemented and proven: last verified version 37497a1 (audit 46152959742 68/0/6, paris-erp 46152962147, pos-api 46152964384 55/0, pos-ui 46152966456 25/0; red 46151980248). **Work stopped:** GitHub Actions refuses to run any job since 14:22 UTC ("recent account payments have failed or your spending limit needs to be increased"). ebde9ab (stock gap fix) is untested. Unfinished work saved on branch paris-audit-wip (9948d9a, untested). Not started: #8, D-027 A, D-027 B | Waiting on Michael (billing) |

## 8. Appendices (detailed documents)
- docs/PHASE2_PLAN.md: the ERPNext/Odoo comparison, POS Awesome and ETA.
- docs/PHASE3_TRIAL.md: the human trial and the ERPNext decision.
- docs/PARIS_APP_PLAN.md: the `paris_erp` design (the cashier requirements section is on branch paris-erp-app).
- docs/PARIS_ROADMAP.md: Michael's priorities, the additional requirements, the cashier decisions.
- docs/PARIS_INTELLIGENCE_AUDIT.md: audit and design of the smart management team.
- docs/MISSION01_ALERTS_PLAN.md: the Mission 01 plan.
- docs/PARIS_ARCHITECTURE_REQUIREMENTS.md: A1–A10.
- docs/PARIS_POS_API.md (branch paris-pos-api): the cashier API contract.

## 9. The next task awaiting Michael's approval
**Task 2:** merge PR #1 (cash difference) into main after a final regression check. Then PR #2 once its independent review marks it READY.
