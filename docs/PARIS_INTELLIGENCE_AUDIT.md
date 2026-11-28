# PARIS INTELLIGENCE on ERPNext: architecture audit

Auditor: architecture auditor (read-only mission). Date: 28 Nov 2026.
Scope: the new system only (ERPNext 16.60.0 / Frappe 16.60.2 + custom app `paris_erp`). The old Supabase PARIS ERP is used for ideas only.
Nothing was written to any repository, database or workflow. Scratch clones are in `/home/claude/ai-audit/{eval,erpnext,frappe}`.

**How to read the evidence tags**
- `[E:path]` = file in the ERPNext v16.60.0 clone (`/home/claude/ai-audit/erpnext/erpnext/...`).
- `[F:path]` = file in the Frappe v16.60.2 clone (`/home/claude/ai-audit/frappe/frappe/...`).
- `[P:path]` = file in `erp-foundation-eval`, branch `paris-pos-ui` unless another branch is named (`/home/claude/ai-audit/eval/...`).
- `[RUN:id]` = a GitHub Actions run of `michaeltadres-sudo/erp-foundation-eval`, read with `gh run view` (read-only).

**What "verified" means here**
- For ERPNext and Frappe: the code exists in the tagged source. Unless a run is cited, it was not executed on a site.
- For `paris_erp`: the code exists **and** a CI run passed against it.

---

## 1. Executive summary

**Build vs reuse.** About 70% of the data, reporting, scheduling, notification, permission and audit work already exists in ERPNext/Frappe. The remaining 30% is the actual "intelligence" product, and none of it has been built yet.

| Reuse from ERPNext/Frappe (configure, don't build) | Build in `paris_erp` (missing) |
|---|---|
| 194 standard reports (153 Script Reports) for sales, stock, accounts, buying, manufacturing and CRM [E:*/report/*] | **Alert Center**: an alert doctype, rules, dedup, a status lifecycle and evidence links |
| Notification (Email / System Notification / SMS / Slack), Auto Email Report, Email Digest [F:email/doctype/notification, auto_email_report; E:setup/doctype/email_digest] | **Daily, weekly and monthly digests** per branch and per company, each with its evidence |
| Scheduler (`scheduler_events`, Scheduled Job Type, Cron), Assignment Rule, Workflow approvals, Auto Repeat | **Deterministic KPI calculators**: pure functions with unit tests, like the existing `cash_logic.py` |
| Role, Role Profile, User Permission (Company / Warehouse / POS Profile / Cost Center), field masking | **Recommendation engine** with an approval step |
| Version, Audit Trail, Activity Log, Access Log, Permission Log, API Request Log | **Number validator**: rejects LLM text that contains a number not in the facts |
| REST API v1/v2 and per-user API keys | **Mobile "PARIS INTELLIGENCE" page** (PWA) |
| **New in Frappe 16.60.2: "Flow", a built-in AI agent framework** [F:flow/*] | **WhatsApp delivery adapter**. Today only a stub queue exists (`PARIS WhatsApp Message`) |
| Manufacturing, Subcontracting, Buying, Stock and CRM modules for the factory company | Data ERPNext cannot know: footfall, ad spend, branch rent and area |

**Key findings**

1. **Nothing for AI or alerts has been built in `paris_erp` yet.**
   - `hooks.py` has no `scheduler_events`.
   - There are no reports and no alert doctype.
   - `api/__init__.py` itself says "Whitelisted API for later phases (reports…)".

2. **What `paris_erp` has built and proven is the cashier stack**, and it already produces the risk signals the owner wants:
   - Cash difference posted to the ledger: run 46103627394, integration job passed.
   - POS API: P01–P37 = 37 PASS, run 46101573118.
   - Offline sync issues, gift cards, cash moves, and a WhatsApp *queue stub*.

   The intelligence layer should read these signals, not re-implement them.

3. **Frappe 16.60.2 ships an AI agent framework called Flow.**
   - What it offers:
     - 11 LLM providers and a per-agent tool list.
     - `requires_confirmation`, so write tools ask a human first.
     - `token_budget` per agent and a `Flow Run.usage` log.
     - Triggers on a schedule or on document events.
     - `read_records` and `run_report` tools that respect the user's permissions.
     - A sandbox that blocks `frappe.db.sql` [F:flow/tools/builtins.py L215–349, L674–742].
   - What to watch out for:
     - It is version 0.1.x (`frappe-flow==0.1.28`).
     - It needs a separate daemon (`bench flow-server`).
     - Its `execute` tool needs `server_script_enabled`.
     - **Its triggers run as Administrator by default** [F:flow/lib/trigger.py L59–61, L118].
   - Verdict: a candidate for an "Ask PARIS" chat later. It must never be the source of numbers. Needs a trial first (REQUIRES INVESTIGATION).

4. **Data gaps**
   - The POS API sets no `sales_team` [P:api/pos.py L480–481], so seller and target reports will be empty.
   - There is no Company for the factory.
   - No User Permission or branch-isolation test exists.
   - The test cashier has broad roles: Accounts User + Sales Manager [P:tests/paris/paris_cash_diff.py L23].

5. **The old PARIS repos are BLOCKED.**
   - `git clone`: no credentials.
   - `gh api …/tarball`: HTTP 403.
   - `add_repo`: denied by the classifier.

6. **First mission:** Alert Center v0 + daily branch digest.
   - Rules R1 (drawer shortage), R3 (high discount), R5 (high returns).
   - Evidence and dedup on every alert.
   - In-app notification, plus WhatsApp queued to the existing stub (nothing sent).
   - No LLM and no paid service. Tested with the existing free CI pattern.

---

## 2. Verified existing architecture

### 2.1 Branches of `erp-foundation-eval`

| Branch | Head | Content | CI evidence |
|---|---|---|---|
| main | — | Docs and `PARIS_ROADMAP.md`. **No `apps/` folder.** | — |
| paris-erp-app | c98bcac | App skeleton + cash-difference posting | [RUN:46103627394] integration=success: `RESULT paris pass=22 fail=0 not_tested=1` (CD15 NOT TESTED); the feature-off run FAILs as designed |
| paris-pos-api | 61fa91e | Cashier API + 5 PARIS doctypes | [RUN:46101573118] `RESULT paris_pos pass=37 fail=0` |
| paris-pos-ui | ffaf477 | Desk page `/desk/paris-pos`, offline queue, service worker | [RUN:46105598050] static=success, **e2e skipped**; the last e2e dispatch [RUN:46105373970] did not finish. **UI e2e is NOT VERIFIED** |
| paris-pos-api-red2 | 48a4af2 | Tests written before the code | Failing by design |

None of these branches is merged to main; merging needs the owner's approval.

### 2.2 Platform
- ERPNext 16.60.0 on Frappe 16.60.2, MariaDB 11.8, `frappe_docker/pwd.yml` [P:docs/PHASE2_PLAN.md].
- Frappe requires Python `>=3.14,<3.15` [frappe pyproject.toml L7].
- Test company: `TEST PARIS GROUP` (TPG).
- Branches are modelled as warehouses `TEST-WH-BR1..BR5` plus POS Profiles.
- **There is only one Company. The factory is not modelled.**

### 2.3 Contents of `paris_erp` (1,587 Python lines)

| Area | Evidence | Relevance to intelligence |
|---|---|---|
| Hooks | `doc_events` on POS Closing Entry, Journal Entry and Sales Invoice; `fixtures`; `page_renderer`. **No scheduler.** | The scheduler hook still has to be added |
| Cash difference to the ledger | `cash_difference.py`, `cash_logic.py`; fields `Company.paris_cash_difference_account`, `POS Closing Entry.paris_cash_difference_je`, `Journal Entry.paris_pos_closing_entry` | Source for the drawer-shortage alert |
| Cashier API | `api/pos.py`: 15 whitelisted methods (bootstrap … sync_offline, queue_whatsapp_invoice). `api/shift.py`: open_shift, shift_summary, close_shift | Pattern for a new read-only `api/intel.py` |
| Server-side rules | `POS Profile.paris_max_discount_percent`, Egyptian mobile regex, credit limit, stock check, prices taken from the server | Feeds the discount and credit alerts |
| PARIS Sync Issue | Types Stock / Price / Credit / credit_limit_exceeded / Offline Redemption / Session / Error | A ready-made risk feed |
| PARIS Cash Move | Submittable; creates a Journal Entry; reason required | Feeds the "unusual cash out" alert |
| PARIS Gift Card + Gift Card Entry | Balance and ledger | Gift-card liability tracking |
| PARIS WhatsApp Message | Status Pending; **nothing is sent** | Reuse as the general outbound WhatsApp queue |
| PARIS Settings | enable_cash_difference_posting, default_credit_limit | Intelligence settings go here |
| Sales Invoice custom fields | `paris_client_uuid`, `paris_customer_name`/`phone`, `paris_offline_created_at` | Freshness checks and customer phone |

Permission handling today:
- `ignore_permissions` is used only on generated Journal Entries and ledger rows.
- The API checks that the user belongs to the POS Profile (`_profile()`, pos.py L36–46).
- `frappe.only_for` is used once (cash_difference.py L214).

### 2.4 CI pattern to reuse
- Workflows `paris-erp.yml`, `paris-pos-api.yml`, `paris-pos-ui.yml` run on a pinned frappe_docker.
- Each test prints a `CHECK …=PASS|FAIL|NOT TESTED` line and each suite ends with a `RESULT` line.
- Pure logic has unit tests in `tests/paris/test_*_logic.py`.
- Each feature also has a "feature-off must FAIL" run.

---

## 3. Existing AI-related and reporting capabilities

### 3.1 ERPNext 16.60.0 (source-verified)

**Modules** [E:modules.txt]: Accounts, CRM, Buying, Projects, Selling, Setup, Manufacturing, Stock, Support, Utilities, Assets, Portal, Maintenance, Regional, ERPNext Integrations, Quality Management, Communication, Telephony, Bulk Transaction, Subcontracting, EDI.

**HR and payroll are NOT in ERPNext.** They live in the separate HRMS app, which is not installed (`trial/EXTRA_APPS` lists only posawesome and paris_erp). ERPNext itself keeps only Employee, Department, Designation, Branch, Sales Person and Target Detail.

**Reports:** 194 in total (153 Script, 8 Query, 6 Report Builder). The ones the agents need:

| Area | Reports |
|---|---|
| Sales | Sales Analytics, Item-wise Sales History, Item-wise Sales Register, Sales Register, POS Register, Sales Payment Summary, Sales Invoice Trends, Territory-wise Sales, Sales Person-wise Transaction Summary, Sales Person Target Variance Based On Item Group, Inactive Sales Items, Gross Profit, Calculated Discount Mismatch |
| Customers | Customer Acquisition and Loyalty, Inactive Customers, Customers Without Any Sales Transactions, Customer Credit Balance, Customer Ledger Summary, Accounts Receivable (+ Summary) |
| Stock | Stock Balance, Stock Ledger, Stock Ageing, Stock Analytics, Stock Projected Qty, Warehouse Wise Stock Balance, Warehouse wise Item Balance Age and Value, Itemwise Recommended Reorder Level, Item Shortage Report, Items To Be Requested, Item Variant Details, Total Stock Summary, COGS By Item Group, Stock and Account Value Comparison, Stock Ledger Invariant Check |
| Finance | Profit and Loss Statement, Balance Sheet, Cash Flow, Trial Balance, General Ledger, Profitability Analysis, Dimension-wise Accounts Balance Report, Budget Variance Report, Financial Ratios, Gross and Net Profit Report, Accounts Payable (+ Summary), Consolidated Financial Statement, Consolidated AR/AP |
| Buying | Purchase Analytics, Purchase Order Analysis, Procurement Tracker, Supplier Quotation Comparison, Item-wise Purchase History, Requested Items to Order and Receive, Subcontract Order Summary |
| Manufacturing | Production Analytics, Production Planning Report, Work Order Summary, Job Card Summary, BOM Stock Analysis, BOM Variance Report, Material Requirements Planning Report, Downtime Analysis, Process Loss Report, Cost of Poor Quality Report, Exponential Smoothing Forecasting |
| CRM | Lead Details, Lead Conversion Time, Sales Pipeline Analytics, Campaign Efficiency, Lost Opportunity, Prospects Engaged But Not Converted |

**Dashboards and digests**
- 47 Number Cards and 44 Dashboard Charts ship with ERPNext, plus workspaces.
- **Email Digest** [E:setup/doctype/email_digest] runs Daily, Weekly or Monthly. It covers income, expenses, bank balance, credit balance, payables, invoices and overdue POs, and is sent by `email_digest.send` [E:hooks.py L561].

**Scheduled jobs ERPNext already runs** [E:hooks.py L506–564]:
- `stock.reorder_item.reorder_item`: auto-creates Material Requests.
- `run_ledger_health_checks` (Ledger Health Monitor).
- `supplier_scorecard.refresh_scorecards`.
- `company.cache_companies_monthly_sales_history`.

**Useful doctypes**
- Selling and accounts: Loyalty Program, Coupon Code, Pricing Rule, Budget, Cost Center, Accounting Dimension, Sales Team, Supplier Scorecard.
- Stock: Item Reorder, Stock Reservation Entry.
- Factory: Work Order, Job Card, BOM, Production Plan, Workstation, Subcontracting Order/Receipt.

### 3.2 Frappe 16.60.2 (source-verified)

| Capability | Evidence | Notes |
|---|---|---|
| Notification | Channels Email / Slack / System Notification / SMS. Events: New, Save, Submit, Cancel, Days After/Before, Minutes After/Before, Value Change, Method, Custom | **No WhatsApp channel.** "System Notification" means the in-app bell (Notification Log) |
| Auto Email Report | Daily / Weekdays / Weekly / Monthly; HTML / XLSX / CSV / PDF | Any report, free |
| Scheduler | `scheduler_events`, Scheduled Job Type and Log | — |
| Server Script | Types: DocType Event, Scheduler Event (incl. Cron), Permission Query, API, Workflow Task | **Disabled unless `server_script_enabled` is set in common_site_config** [F:utils/safe_exec.py L86–88]; offers `read_sql` [L830]. Prefer app code |
| Automation Flow (no-code) | Triggers on document events, dates, schedules; `run_as` setting | Alternative for simple rules |
| Assignment Rule, Auto Repeat, Reminder, Workflow | Doctypes present | Workflow drives the alert and approval lifecycle |
| Dashboard, Chart, Number Card, Workspace | Present | Desk-only, desktop layout |
| Permissions | Role, Role Profile, Module Profile, User Permission (allow, for_value, apply_to_all_doctypes, applicable_for, hide_descendants), `restrict_ip` | Report **rows** are filtered by User Permission (`get_filtered_data`, desk/query_report.py L165, L987) |
| Audit | Version, Audit Trail, Activity Log, Access Log, Permission Log, API Request Log, Deleted Document, Error Log | — |
| REST | api/v1.py, v2.py; `User.api_key` / `api_secret` | — |
| Push to phone | Push Notification Settings (external relay) | REQUIRES INVESTIGATION |
| Webhook, Prepared Report | Present | — |
| **Flow (AI)** | Doctypes Flow Provider (OpenAI, Anthropic, Gemini, OpenRouter, xAI, Groq, DeepSeek, Mistral, Cerebras, OpenAI-compatible, LiteLLM), Flow Model, Flow Agent (`max_iterations`, `token_budget`, `tools`, `roles`), Flow Tool (`requires_confirmation`), Flow Trigger (DocType Event / Scheduled, `run_as`, cron, Jinja prompt), Flow Session (`approval_mode` Ask / Auto / Auto-approve), Flow Run (`tool_calls`, `usage`, `feedback_rating`), knowledge bases | Present in source; **never run in this project** |

Flow's built-in tools [F:flow/tools/builtins.py]:
- `read_records` uses `frappe.get_list` and respects permissions.
- `run_report` respects permissions.
- `execute` runs code in a sandbox: read-only runs need no approval, writing runs need approval, and SQL, `qb`, `get_all` and `import` are blocked.
- `create`, `update`, `delete`, `run_action` and `call_api` require confirmation.
- `web_fetch` (needs confirmation) and `web_search`.

### 3.3 Old PARIS (ideas only)

**Status: BLOCKED.** I could not read either repo:
- `git clone` failed: "could not read Username".
- `gh api` tarball returned HTTP 403: "access not enabled for this session".
- `add_repo` was denied.

No old code was read. The ideas below come from the eval-repo docs and the owner's stated requirements, **not from old code**.

| Idea | Source | Maps to |
|---|---|---|
| Daily and monthly branch reports on WhatsApp to branch managers (Green-API free plan, 3 numbers) | Owner (memory), PARIS_ROADMAP §2 | Digest + WhatsApp adapter |
| Instant alerts: big discount, sale below wholesale price, drawer shortage, big return, best seller about to run out | PARIS_ROADMAP §2 | Rules R1–R6 |
| A "management team" per department: sales, stock/buying, finance, staff, risks, growth/new branch | PARIS_ROADMAP §4 | The 11 agents |
| "Numbers from SQL only; AI writes the text; a report with an unknown number is rejected" | PARIS_ROADMAP §4, PARIS_APP_PLAN §4 | Trust layer |
| Paris vs Mall Paris branch isolation | Owner (memory) | User Permissions + leakage tests |
| Branches run independently; transfers confirmed by the receiving manager, with any quantity difference | Owner (memory) | Workflow on Stock Entry + transfer-difference alert |
| Seasons (summer/winter 2027) | Owner (memory) | Season field + sell-through KPI |
| Known issues P3, A4, A5 | Owner (memory) | A4 is already blocked (ERPNext K1.7 and the API's `INSUFFICIENT_STOCK`); A5 becomes a Gross Profit accuracy test |
| Keep data at least 5 years | Owner (memory) | Immutable ledgers + KPI snapshots |
| Factory: wholesale offices buying on credit, one salesperson per customer, fabric and finished-goods warehouses | Owner (memory) | Factory Company, receivables ageing per Sales Person |

---

## 4. Agent-to-data matrix

**Common rules for every agent**
- An agent is deterministic calculators + alert rules + one optional wording step by the LLM. It is not an autonomous LLM.
- It runs as a restricted user and reads data only through `get_list`, `run_report` or whitelisted read methods.
- Activity = Company: "PARIS Retail" (Paris and Mall Paris) and a separate factory Company.
- Branch = Warehouse + POS Profile + Cost Center (optionally an Accounting Dimension "Branch").

### 4.1 Executive AI Assistant
- **Responsibilities:** morning brief across both companies; top 5 alerts; pending approvals; what changed since yesterday.
- **Data needed:** only the other agents' outputs.
- **Doctypes / reports:** new `PARIS KPI Snapshot`, `PARIS Alert`, `PARIS Recommendation`. Email Digest as a cross-check.
- **Missing data:** branch targets.
- **Data quality risks:** a stale agent run, or a branch that has not synced, makes the brief misleading.
- **Calculations:** none of its own; rank alerts by severity × amount.
- **Alerts:** data is stale; a branch had no closing.
- **Reports:** Daily Brief 07:30; Weekly Review on Saturday; Monthly Review on the 1st.
- **Recommendations:** forwards the top items from the other agents.
- **Permissions:** Owner only.
- **Schedule:** daily, weekly, monthly.
- **Complexity:** M.
- **Architecture fit:** good.

### 4.2 Sales Intelligence
- **Responsibilities:** sales, returns and discounts per branch; best and worst models, sizes and colours; seller performance; sales by hour.
- **Data needed:** Sales Invoice (`is_pos`, `pos_profile`, `set_warehouse`, discount, `is_return`); Sales Invoice Item with variant attributes; POS Closing Entry.
- **Reports:** Sales Analytics, Item-wise Sales History, POS Register, Sales Payment Summary, Gross Profit, Item Variant Details, Sales Person-wise Transaction Summary.
- **Missing data:**
  - **`sales_team` is not set by `api/pos.py`.** Add a `sales_person` field to the payload, or use the cashier login (`owner`) as a proxy.
  - Targets: `Target Detail` exists but has no data.
  - Footfall.
- **Data quality risks:** offline invoices posted the next day; draft invoices under review; returns booked against the original date.
- **Calculations:**
  - Net sales = Σ non-return totals − |Σ returns|.
  - Discount % = (price-list total − net total) / price-list total.
  - Return rate = |returns| / gross sales.
  - Average ticket (ATV) and units per invoice.
  - Size curve per model.
- **Alerts:**
  - A discount at or above 80% of the branch limit.
  - The branch's daily discount % above a threshold.
  - Return rate above a threshold.
  - Sales below 60% of the 4-week average for the same weekday.
- **Reports:** daily branch close; weekly top/bottom 10; monthly size and colour curve.
- **Recommendations:** push slow models; rebalance sizes; review a seller's discounts.
- **Permissions:** Owner sees all; activity manager sees own company; branch manager sees own branch.
- **Schedule:** on each POS Closing, plus daily 23:30, plus weekly.
- **Complexity:** M.
- **Architecture fit:** high.

### 4.3 Inventory Intelligence
- **Responsibilities:** stock health; dead stock; stock-outs of best sellers; transfer suggestions; reorder.
- **Data needed:** Bin, Stock Ledger Entry, Item Reorder, Stock Entry (Material Transfer), Stock Reconciliation.
- **Reports:** Stock Balance, Stock Ageing, Stock Projected Qty, Warehouse Wise Stock Balance, Itemwise Recommended Reorder Level, Item Shortage Report, Stock Analytics, Exponential Smoothing Forecasting. The `reorder_item` scheduled job already exists.
- **Missing data:** a season tag on items; target days of cover per category; a transfer-confirmation Workflow.
- **Data quality risks:** negative-stock items from the Sahl import; valuation reposts still pending.
- **Calculations:**
  - Days of cover = on-hand / average daily sales over 28 days.
  - Sell-through = sold / (sold + on-hand).
  - Ageing buckets.
  - Transfer suggestion: the same variant has more than 60 days of cover in one branch and less than 7 in another.
- **Alerts:** a best seller with low cover; dead stock over 90 days above a value; a transfer received with a difference; an invariant check failure.
- **Reports:** weekly stock health; monthly ageing.
- **Recommendations:** transfers, markdowns, reorder quantities. All need approval.
- **Permissions:** branch manager sees own warehouse; activity manager sees own company.
- **Schedule:** daily 06:00, plus weekly.
- **Complexity:** M.
- **Architecture fit:** high.

### 4.4 Financial Intelligence
- **Responsibilities:** profit per branch; drawer and shortages; customer receivables (credit customers and wholesale offices); supplier payables; cash.
- **Data needed:** GL Entry, Payment Entry, Journal Entry (incl. the PARIS closing link), POS Closing Entry, Cost Center, Budget.
- **Reports:** Profit and Loss Statement (filtered by cost center), Profitability Analysis, Accounts Receivable/Payable, Cash Flow, Budget Variance Report, Financial Ratios, General Ledger, Gross Profit.
- **Missing data:**
  - **Expenses must be booked with the branch cost center**, otherwise branch profit is meaningless.
  - Opening balances.
  - Branch rent and area.
- **Data quality risks:** Journal Entries without a cost center; frozen periods (CD15 is NOT TESTED); the gift-card account question (Q5).
- **Calculations:**
  - Branch contribution = sales − COGS − direct branch costs.
  - Shortage total and rate.
  - DSO (days sales outstanding).
  - Receivable ageing buckets.
- **Alerts:**
  - A drawer shortage at or above a threshold.
  - 3 shortages within 14 days for the same cashier.
  - A credit sale over the limit (from Sync Issue `credit_limit_exceeded`).
  - Receivables older than 60 days.
  - A supplier payment due within 3 days.
- **Reports:** daily cash summary; monthly branch P&L.
- **Recommendations:** collect from X; hold credit for Y.
- **Permissions:** Owner and Accounts Manager. Branch managers see only their own drawer, not the P&L.
- **Schedule:** on closing, daily, monthly.
- **Complexity:** M.
- **Architecture fit:** high.

### 4.5 Procurement
- **Responsibilities:** what to re-buy; supplier performance; late purchase orders; price rises.
- **Data needed:** Purchase Order, Purchase Receipt, Purchase Invoice, Supplier Scorecard, Material Request, Item Price.
- **Reports:** Purchase Analytics, Purchase Order Analysis, Procurement Tracker, Item-wise Purchase History, Supplier Quotation Comparison, Items To Be Requested, Delayed Order Report.
- **Missing data:** supplier lead times; season buying budget.
- **Data quality risks:** receipts without a purchase order; prices typed by hand.
- **Calculations:** on-time %; price change vs the last purchase; open-to-buy.
- **Alerts:** an overdue PO; purchase price up more than 10%; a best seller with no open PO while its cover is shorter than the lead time.
- **Reports:** weekly.
- **Recommendations:** a draft Material Request (approval required).
- **Permissions:** Owner, Purchase Manager.
- **Schedule:** daily.
- **Complexity:** S–M.
- **Architecture fit:** high.

### 4.6 Production (factory company)
- **Responsibilities:** work-order progress; material shortages; waste; follow-up of subcontract workshops.
- **Data needed:** Work Order, Job Card, BOM, Production Plan, Stock Entry (Manufacture), Subcontracting Order/Receipt.
- **Reports:** Production Analytics, Work Order Summary, Job Card Summary, BOM Stock Analysis, BOM Variance Report, Material Requirements Planning Report, Process Loss Report, Downtime Analysis, Subcontract Order Summary.
- **Missing data:** **the factory is not modelled at all**; piece rates.
- **Data quality risks:** outdated BOMs; material consumption not recorded.
- **Calculations:** work-order delay; planned vs actual material; loss %; overdue subcontract quantities.
- **Alerts:** a late work order; material below plan; loss above X%.
- **Reports:** weekly.
- **Recommendations:** reschedule; buy fabric.
- **Permissions:** Owner, factory manager.
- **Schedule:** daily.
- **Complexity:** L, because of data setup rather than code.
- **Architecture fit:** high technically, low readiness.

### 4.7 HR
- **Responsibilities:** seller performance vs target; attendance; payroll cost per branch.
- **Data needed:** Employee, Sales Person, Target Detail. **Attendance and payroll need HRMS, which is not installed.**
- **Reports:** Sales Person Target Variance Based On Item Group, Sales Person-wise Transaction Summary.
- **Missing data:** an HRMS decision; `sales_team` on POS invoices.
- **Data quality risks:** shared logins at the counter.
- **Calculations:** sales, average ticket, discount rate and return rate per seller.
- **Alerts:** a seller whose discount or return rate is more than twice the branch average.
- **Reports:** monthly ranking.
- **Recommendations:** advisory only.
- **Permissions:** branch manager sees own sellers; an employee sees only themself.
- **Schedule:** weekly / monthly.
- **Complexity:** M (L with HRMS).
- **Architecture fit:** partial.

### 4.8 CRM & Customer
- **Responsibilities:** repeat customers; lapsed customers; loyalty; credit customers; wholesale accounts per salesperson.
- **Data needed:** Customer (`paris_mobile`), Sales Invoice, Loyalty Point Entry, Customer Credit Limit, Lead / Opportunity.
- **Reports:** Customer Acquisition and Loyalty, Inactive Customers, Customers Without Any Sales Transactions, Customer Credit Balance, Accounts Receivable.
- **Missing data:** WhatsApp marketing consent.
- **Data quality risks:** most sales go to the walk-in customer (anonymous).
- **Calculations:** repeat rate; days since last purchase; simple customer lifetime value (CLV); loyalty points liability.
- **Alerts:** a top customer lapsed for more than 60 days; an overdue credit customer.
- **Reports:** monthly.
- **Recommendations:** a win-back list (sending needs approval and consent).
- **Permissions:** **the AI never sees customer phone numbers or other personal data**; it works with counts and IDs only.
- **Schedule:** weekly.
- **Complexity:** M.
- **Architecture fit:** good.

### 4.9 Marketing
- **Responsibilities:** promotion effectiveness; season launches; coupon usage.
- **Data needed:** Pricing Rule, Coupon Code, Campaign, Loyalty Program, Sales Invoice.
- **Reports:** Campaign Efficiency; Sales Analytics by period.
- **Missing data:** **ad spend and social metrics are not in ERPNext**; a promotion calendar.
- **Data quality risks:** discounts typed by hand instead of through a Pricing Rule hide the promotion.
- **Calculations:** uplift vs baseline; cost per extra sale (needs ad spend).
- **Alerts:** a promotion with negative margin.
- **Reports:** per campaign.
- **Recommendations:** repeat or stop a promotion.
- **Permissions:** Owner.
- **Schedule:** at campaign end, plus monthly.
- **Complexity:** M.
- **Architecture fit:** weak until spend data exists. Lowest priority.

### 4.10 Risk & Audit
- **Responsibilities:** losses; cashier patterns; high returns; debts over limit; edits and cancellations; offline conflicts.
- **Data needed:** PARIS shortage Journal Entries, PARIS Cash Move, PARIS Sync Issue; Sales Invoice (cancelled, returns, discounts, price below wholesale); Version, Audit Trail, Deleted Document, Access Log, Ledger Health Monitor.
- **Reports:** Stock Ledger Invariant Check, Calculated Discount Mismatch, Stock and Account Value Comparison, General and Payment Ledger Comparison, Invalid Ledger Entries.
- **Missing data:** a wholesale price list; line-deletion and void events in the cashier screen.
- **Data quality risks:** edits made as Administrator.
- **Calculations** (rules, not machine learning):
  - repeated shortages;
  - same-day return of a sale by the same cashier;
  - discount concentration;
  - cash out with no matching expense;
  - cancellation rate;
  - sales below cost or below wholesale.
- **Alerts:** R1–R10 (section 7).
- **Reports:** weekly.
- **Recommendations:** investigate cashier X; stock count at branch Y.
- **Permissions:** Owner only (plus an auditor role). **A person never sees alerts about themself.**
- **Schedule:** on document events, plus nightly.
- **Complexity:** M.
- **Architecture fit:** excellent; most signals already exist.

### 4.11 Strategy & Expansion
- **Responsibilities:** why branches win; readiness to open a new branch; a "keep control" checklist.
- **Data needed:** 12 months of snapshots, plus manual inputs (rent, area, footfall, location).
- **Reports:** Consolidated Financial Statement, Profitability Analysis, Financial Ratios.
- **Missing data:** history; branch master data; the owner's own criteria.
- **Data quality risks:** only 2 branches, so **rule-based scoring only, no prediction**.
- **Calculations:**
  - Payback per branch.
  - Margin trend.
  - Control score = shortage rate + stock-count variance + closing discipline + alert resolution time.
  - Cash reserve vs the new-branch budget.
- **Alerts:** none in real time.
- **Reports:** quarterly readiness.
- **Recommendations:** "Ready / not ready, because …", with every reason tied to a number.
- **Permissions:** Owner only.
- **Schedule:** quarterly.
- **Complexity:** L.
- **Architecture fit:** good as scoring; the LLM is for wording only.

---

## 5. Gap analysis

Status codes: **VI-E** = verified implemented in ERPNext/Frappe source; **VI-P** = verified implemented in paris_erp with a CI pass; **PI** = partially implemented; **DNV** = documented but not verified; **NI** = not implemented; **RI** = requires investigation.

| # | Capability | Status | Evidence |
|---|---|---|---|
| 1 | Reports for sales, stock, accounts, buying, manufacturing, CRM | VI-E | 194 report JSONs; erpnext_reports.txt |
| 2 | Branch P&L | VI-E (report), PI (data) | Profit and Loss, Profitability Analysis exist; no cost-center expense model yet |
| 3 | KPI email digest | VI-E | Email Digest, hooks L561 |
| 4 | Scheduled report delivery | VI-E | Auto Email Report |
| 5 | Notifications (email, in-app, SMS) | VI-E | notification.json |
| 6 | WhatsApp | NI (Frappe), PI (paris_erp stub queue) | P31 PASS [RUN:46101573118] |
| 7 | Scheduler | VI-E; NI in paris_erp | hooks.py has no `scheduler_events` |
| 8 | Assignment and approval workflow | VI-E | Assignment Rule, Workflow |
| 9 | Number cards and charts | VI-E (desk only) | 47 cards / 44 charts |
| 10 | Frappe Insights | NI (separate app, not installed) | — |
| 11 | Company/branch restriction | VI-E (mechanism); **NI (config); no isolation test** | user_permission; tests/paris/paris_cash_diff.py L23 |
| 12 | Report filtering by User Permission | VI-E for rows; **RI for totals, charts and report_summary** | query_report.py L165, L987 |
| 13 | Audit logs | VI-E | Version, Audit Trail, … |
| 14 | REST API + keys | VI-E; used by all tests | api/v1.py, v2.py |
| 15 | Server Script sandbox | VI-E; off by default | safe_exec.py L86–88 |
| 16 | Cash shortage posted to the GL | VI-P | [RUN:46103627394] CD1–CD14 PASS; CD15 NOT TESTED |
| 17 | Server-side discount limit | VI-P | P12/P13 PASS |
| 18 | Credit limit + offline-credit log | VI-P | P10/P11/P36/P37 PASS |
| 19 | Offline conflict log | VI-P | P28–P30 PASS |
| 20 | Offline cashier UI | DNV (e2e never passed) | [RUN:46105598050] |
| 21 | Seller on POS sales | NI | pos.py L480–481 |
| 22 | Factory Company | NI | only TEST PARIS GROUP |
| 23 | HR attendance and payroll | NI (HRMS not installed) | trial/EXTRA_APPS |
| 24 | Alert Center | NI | — |
| 25 | KPI snapshots and freshness | NI | — |
| 26 | Recommendation engine | NI | — |
| 27 | AI wording + number validator | DNV (plan only) | PARIS_APP_PLAN §4, PARIS_ROADMAP §4 |
| 28 | Flow AI framework | VI-E (source); RI (daemon in docker, 0.1.x, Administrator default, cost) | frappe/flow |
| 29 | Token/cost limits | VI-E per agent (`token_budget`); NI as a monthly cap | flow_session.py L203–204 |
| 30 | Owner mobile page | NI (planned) | PARIS_ROADMAP §1 |
| 31 | Push notifications to phone | RI | Push Notification Settings relay |
| 32 | Demand forecast | VI-E (basic) | Exponential Smoothing Forecasting |
| 33 | Auto reorder | VI-E | reorder_item |
| 34 | Ledger health checks | VI-E | Ledger Health Monitor |
| 35 | Transfer confirmation by the receiving manager | NI (Workflow configuration) | — |
| 36 | Footfall, ad spend, rent | NI | — |
| 37 | Old PARIS code | BLOCKED | §3.3 |

---

## 6. AI Trust Layer

1. **ERPNext is the single source of truth.**
   - Every fact is read at run time from ERPNext.
   - `PARIS KPI Snapshot` is only a cache. Each row stores the query, the filters and `as_of`.
   - A nightly recompute flags any drift between the snapshot and the live data.
2. **Numbers only come from validated calculators.**
   - Pure `paris_erp/intel/kpi_logic.py` with unit tests; a thin source layer reads data.
   - Each KPI is reconciled against a standard ERPNext report on TEST data: net sales against Sales Register, stock against Stock Balance, shortage against the GL.
   - The LLM receives only a JSON fact sheet (`fact_id`, value, unit, `as_of`, source).
   - **Validator:** every number in the LLM text (Arabic or Latin digits, %, "ألف") must equal a fact, allowing for rounding. If not, the text is rejected, the template text is sent instead, and `validator_reject` is logged.
3. **Evidence.**
   - A child table `PARIS Evidence` holds: fact_id, label, value, source_type, source_name, filters_json, reference doctype/name, `as_of`.
   - The UI has a "Show evidence" link that opens the document or the report with the same filters.
4. **Freshness and completeness.**
   - A badge on every digest, built from these signals:
     - last POS Closing per branch;
     - open Sync Issues;
     - late offline invoices;
     - draft invoices under review;
     - failed scheduled jobs;
     - valuation reposts still pending.
   - A missing closing yields "incomplete", never a "low sales" alert.
   - Pending sync suppresses stock-out alerts.
5. **Restricted AI user.**
   - The AI runs as `paris-ai@…` with role `PARIS AI Reader`: read-only, except writes to PARIS Alert, Snapshot, Recommendation and AI Run. No Accounts Manager or System Manager role.
   - Jobs run under `frappe.set_user`. Branch digests run with the **recipient's** permissions.
   - The LLM gets no SQL tools. On Flow, attach only `read_records`, `run_report` and PARIS read tools. Never attach `execute`, `web_*`, `read`/`grep` or any write tool.
   - The calculators themselves may use parameterised SQL: that is reviewed app code, not AI access.
6. **Flow guard-rails.**
   - Always set `run_as`; the default is Administrator.
   - Keep `server_script_enabled` off.
   - Add our own monthly spend cap; Flow only has a per-session token budget.
   - Run a trial before adopting it.
7. **Human approval.**
   - The AI never posts documents, changes prices, messages customers or creates purchase orders.
   - A recommendation goes through a Frappe Workflow. Only after approval does it create a **Draft** ERPNext document for a human to submit.
8. **Logging, dedup, false alerts, cost limits.**
   - **PARIS AI Run** log (or Flow Run): agent, `as_of`, fact hash, model, tokens, estimated cost, validator result, errors.
   - **Dedup:** a unique `dedup_key` = rule + company + branch + subject + period. A repeat updates `occurrences` instead of creating a new alert, and a cooldown applies.
   - **False alerts:** feedback Useful / Not useful / Wrong. Monthly precision per rule; rules below 50% are flagged for human review.
   - **Cost limits:** `ai_enabled` (default 0), a monthly token cap and a daily call cap. The LLM is used for digests only. When a cap is hit, the template is used and an alert is raised. CI uses a stub.

---

## 7. Alert Center design

**Doctype `PARIS Alert`** (Version tracking on)

| Field | Purpose |
|---|---|
| title | Short text built from a template |
| rule | The rule that raised it |
| severity | Critical / High / Medium / Low / Info |
| company | Activity |
| branch | Warehouse / Cost Center |
| source_doctype / source_name | The document that triggered it |
| amount | Money involved |
| evidence | Table of evidence rows |
| recommended_action | Suggested next step |
| owner_user | Set by Assignment Rule |
| status | Through a Workflow: **New → Reviewed → Approved → In Progress → Resolved / Dismissed**. A note is required to resolve or dismiss |
| feedback | Useful / Not useful / Wrong |
| dedup_key | Unique |
| first_seen / last_seen / occurrences | Repeat tracking |
| as_of / data_complete | Freshness |

**History** is kept by Version, Workflow Action and the comment timeline. Only System Manager can delete an alert.

**`PARIS Alert Rule`** settings: threshold, severity, cooldown, recipient roles, channels, quiet hours.

**First rules**

| Rule | Condition | Source |
|---|---|---|
| R1 | Drawer shortage at or above a threshold | PARIS cash-difference Journal Entry linked to the POS Closing |
| R2 | Same cashier, 3 or more shortages in 14 days | Shortage entries + POS Closing user |
| R3 | A discount at or above 80% of the branch limit, or the branch-day discount % above a threshold | Sales Invoice |
| R4 | A line sold below the wholesale price or below valuation | Sales Invoice Item, Item Price |
| R5 | High return value or rate; same-day return by the same cashier | Return invoices |
| R6 | A top-20 variant with low cover | Bin + 28-day sales |
| R7 | Credit sale over the limit | Sync Issue `credit_limit_exceeded` |
| R8 | A Sync Issue still open after 24 hours | PARIS Sync Issue |
| R9 | A branch with sales but no POS Closing by 01:00 | POS Opening / Closing Entry |
| R10 | An unusual cash out | PARIS Cash Move |

**Delivery**
- In-app: Notification Log (free) and the mobile page.
- WhatsApp: a row in the `PARIS WhatsApp Message` queue. Sending starts only after a provider is approved.
- Critical alerts go out immediately; everything else is batched into the digest.

---

## 8. Recommendation engine

**Doctype `PARIS Recommendation`**
- **Fields:**
  - type: Transfer, Reorder, Markdown, Collect, Investigate, Staffing, Expansion;
  - company and branch;
  - rationale: template text, plus optional validated LLM wording;
  - evidence;
  - expected impact, with its formula shown;
  - confidence: rule-based High or Medium only, never a fake percentage.
- **Status:** a Workflow, Proposed → Approved → Executed / Rejected.
- **Link:** `executed_document` points to the Draft document that was created.

**How it works**
- Generators are pure functions per agent.
- Every recommendation needs at least one evidence row, and no quantity or amount may appear unless it was computed.
- Outcomes are tracked even when a recommendation is ignored (for example, did the stock-out happen?), so usefulness can be measured.
- When approved, the system creates a **Draft** Stock Entry, Material Request or Pricing Rule; a human reviews and submits it.

---

## 9. Security and permissions

| Persona | Roles | User Permissions | Can see | Cannot |
|---|---|---|---|---|
| Owner | PARIS Owner (System Manager on a separate admin account) | None | Everything | — |
| Activity manager | PARIS Activity Manager, Sales Manager, Stock Manager, Accounts User | Company = own company | Own company's branches and alerts | The other company; AI settings; risk alerts about themself |
| Branch manager | PARIS Branch Manager, Sales User, Stock User | Company, Warehouse, POS Profile and Cost Center = own branch | Own digest; alerts R1/R3/R5/R6/R8/R9; transfer confirmation | Other branches; P&L; risk alerts about themself |
| Cashier | PARIS Cashier (the trial currently needs Sales Manager + Accounts User) | Own POS Profile and Warehouse | The cashier screen only | Reports, alerts |
| AI user | PARIS AI Reader | Scoped per run | Read-only facts | Writes, except to PARIS intel doctypes |

**Enforcement**
- Doctype permissions, plus `has_permission` and `permission_query_conditions` hooks on PARIS Alert:
  - filter by company and branch;
  - hide alerts whose subject is the viewing user.
- The intel API uses `@frappe.whitelist`, `frappe.only_for` and explicit `has_permission` checks, with no guest access and typed arguments.
- The `Report.roles` table restricts who can open sensitive reports such as Profit and Loss.
- Customer phone numbers are masked for the AI and for branch roles.
- One API key per service user, rotated, never stored in the repo.
- WhatsApp recipients come from an allow-list in PARIS Settings.

**Risk:** the cashier's roles are broad (Accounts User can read the GL), so isolation must be proven by tests before the pilot.

---

## 10. UI blueprint: "PARIS INTELLIGENCE"

**How it is built**
- A plain-JavaScript desk page or `www` page in `paris_erp`, like `/desk/paris-pos`: no build step.
- A PWA the owner can add to the home screen.
- Arabic, right-to-left, large cards; data from `api/intel.*`.

**Screens**
1. **Executive Overview**: today vs the same weekday per branch; cash and shortage; top 3 alerts; freshness badges.
2. **AI Team**: 11 agent cards showing last run, status, open alerts and next run.
3. **Alerts**: filters; Review / Resolve / Dismiss with a note; evidence.
4. **Recommendations**: Approve / Reject; link to the Draft document.
5. **Insights**: charts from the snapshots.
6. **AI Reports**: digests where each number opens its evidence.
7. **Decisions & Approvals**: everything pending (recommendations, sync reviews, transfer differences).
8. **AI History**: runs, tokens, cost, validator results.
9. **Settings** (Owner only): thresholds, recipients, quiet hours, AI on/off, cap.

**WhatsApp digests** (after a provider is approved)
- To the owner at 08:00: one message per company, about 10 lines, plus a link.
- To each branch manager at 23:30: their branch's close.
- Critical alerts immediately, with a daily cap.
- Egyptian Arabic, filled from a template. The LLM may rephrase only, and its output is validated.

---

## 11. Roadmap (phases 0–10)

The owner's original 0–10 phase list was not among my sources. The order below follows PARIS_ROADMAP.md; please map it to his numbering.

| Phase | Content | Reuses from ERPNext | Builds in paris_erp | Cost |
|---|---|---|---|---|
| 0 | Finish the cashier: UI e2e PASS; merge after approval | POS | — | free |
| 1 | **Data foundation**: one Company per activity; branch = Warehouse + POS Profile + Cost Center; expenses by cost center; wholesale price list; season field; `sales_person` on POS; Role Profiles and User Permissions; **isolation tests** | Company, Cost Center, Price List, Role Profile, User Permission | Small API change, fixtures, tests | free |
| 2 | **Alert Center v0 + daily digest** (the first mission) | Notification Log, Workflow, Assignment Rule, scheduler | Alert, Rule, Evidence; R1/R3/R5 | free |
| 3 | Owner mobile page | REST, Notification Log | Page + `api/intel` | free |
| 4 | Sales, Inventory and Financial calculators; rules R2, R4, R6–R10; weekly and monthly digests | Standard reports for reconciliation; Email Digest | kpi_logic, snapshots, freshness | free |
| 5 | WhatsApp sending | — | Provider adapter | **paid; needs approval** |
| 6 | LLM wording + validator; Flow trial for "Ask PARIS" | Flow | Validator, AI Run log, caps | **paid; needs approval** |
| 7 | Pilot in one branch | — | — | **hosting; needs approval** |
| 8 | Procurement, full Risk & Audit, recommendations | Material Request, Stock Entry, Pricing Rule, Supplier Scorecard, `reorder_item` | Generators + Workflow | free (+LLM) |
| 9 | Factory: Production, CRM wholesale accounts, HR (HRMS decision) | Manufacturing, Subcontracting, CRM, HRMS | Factory calculators | free (setup-heavy) |
| 10 | Marketing and Strategy & Expansion (after 6–12 months of data) | Pricing Rule, Coupon Code, Consolidated statements | Readiness scoring, manual-input doctypes | free (+LLM) |

---

## 12. Testing and validation plan

Same pattern as the existing suites: `CHECK paris_intel …` lines, TEST data, pinned docker, free Actions, a feature-off run that must FAIL, and an independent review.

| Area | Tests |
|---|---|
| Calculation accuracy | **I01** net sales = Sales Register. **I02** shortage = GL. **I03** stock value = Stock Balance. **I04** gross profit after a full return (A5). **U\*** unit tests: zero sales, all returns, EGP rounding |
| Stale data | **I10** a missing closing gives "incomplete". **I11** a pending Sync Issue suppresses stock-out alerts. **I12** `as_of` is shown and correct |
| Cross-branch leakage | **I20** the BR1 manager calling the intel API for BR2 gets PERMISSION. **I21** the BR1 digest contains no BR2 numbers. **I22** `run_report` as BR1: check rows **and totals / charts** |
| Cross-company leakage | **I23** the retail manager cannot see factory data. **I24** AI runs are scoped to the recipient |
| Unauthorized access | **I30** a cashier is refused on the intel page. **I31** a guest gets 403. **I32** the AI API key cannot write a Sales Invoice. **I33** a user does not see risk alerts about themself |
| False and duplicate alerts | **I40** the same condition twice gives 1 alert with occurrences = 2. **I41** cooldown. **I42** resolved then recurring gives a new alert. **I43** "Wrong" feedback counts against rule precision |
| Hallucinated numbers | **V01–V10** validator unit tests (invented number, rounding, Arabic digits, %, dates). **I50** a stub LLM that injects a fake number triggers the template fallback and a log entry |
| Approvals | **I60** nothing is created before Approve. **I61** Approve creates a Draft only. **I62** the wrong role cannot approve |
| Audit logs | **I70** every status change leaves a Version row. **I71** an AI Run row per call. **I72** no delete permission |
| Cost limits | **I80** cap reached: no LLM call, template used, alert raised. **I81** AI off: zero calls |
| Failure and recovery | **I90** a job exception is logged and the next run succeeds. **I91** an LLM timeout falls back to the template. **I92** WhatsApp down: the message stays Pending, is retried, no duplicate. **I93** rerunning a day is idempotent |

---

## 13. Complexity, dependencies, risks and cost

**Complexity**
- Alert Center v0: S–M, about 1–1.5 weeks.
- Agent calculators: M.
- Mobile page: M.
- LLM + validator: S–M.
- Flow: M, plus risk.
- Factory, HR and Strategy: L, driven by data setup.

**Dependencies**
- The Phase 1 data foundation.
- The Sahl data import.
- The owner's thresholds.
- The accountant's answers (Q5 gift-card account, cost-center policy).
- The WhatsApp provider decision.
- The hosting decision.

**Risks**
1. Data leaking across branches or companies through broad roles or report totals.
2. Garbage in: expenses with no cost center, shared logins, anonymous walk-in sales.
3. Alert fatigue.
4. LLM hallucination or cost drift.
5. Flow is at 0.1.x and runs triggers as Administrator by default.
6. Unofficial WhatsApp gateways (e.g. Green-API) can get the number banned. Meta's official API charges per message and needs approved templates.
7. ERPNext and Frappe are GPLv3 (Flow is MIT): get legal advice before selling PARIS.

**Running cost. All items need the owner's approval; these are estimates, not quotes.**

| Item | Estimate |
|---|---|
| Development and CI | 0 (free GitHub Actions and Codespaces) |
| Hosting | A VPS with at least 4 vCPU, 8 GB RAM and 80 GB SSD, plus off-site backups. Price to be quoted. The trial used about 1.8 GB RAM and 8 GB disk |
| LLM API | About 1–3M tokens/month: 5–10 digest calls a day at roughly 4k tokens each, plus weekly and monthly reports, and no call per alert. Price depends on the model; check the provider's page at approval. A small model is enough for wording |
| WhatsApp | Green-API free tier, or per-message fees on Meta Cloud API |
| Push notifications | REQUIRES INVESTIGATION |

---

## 14. Recommended first implementation mission (small, testable, free)

**"Alert Center v0 + Daily Branch Close digest". No LLM and no paid service.**

Work happens on branch `paris-intel-v0`, cut from `paris-pos-ui`, delivered as a PR. Merging needs the owner's approval.

**Scope**
1. **Doctypes**
   - `PARIS Alert` and `PARIS Alert Rule`.
   - Child table `PARIS Evidence`.
   - A Workflow fixture: New → Reviewed → In Progress → Resolved / Dismissed.
2. **Pure rules module** `intel/rules_logic.py`
   - R1 (shortage), R3 (discount), R5 (returns).
   - `dedup_key()` and the severity function.
   - Unit tests U01–U15.
3. **Hooks**
   - POS Closing Entry `on_submit` runs R1.
   - A daily 23:45 job runs R3 and R5 and builds the digest.
   - The digest is stored as a `PARIS Digest` row with evidence, `as_of` and completeness.
   - It is delivered to the in-app bell and queued in `PARIS WhatsApp Message` (**not sent**).
4. **API** `api/intel.py`
   - `list_alerts`, `get_alert`, `set_alert_status`, `latest_digest`.
   - Role-checked and scoped by User Permission.
5. **Tests** `tests/paris/intel_test.py`
   - I01, I02, I10, I20, I21, I30, I40, I41, I70, I93, plus a feature-off run that must FAIL.
   - **First, create a BR1 branch-manager user and prove that BR2 data never appears.**
6. **CI:** `.github/workflows/paris-intel.yml`, copied from `paris-erp.yml`.

**Acceptance criteria**
- All CHECK lines PASS in a real run.
- The digest reconciles with POS Register and the GL.
- A rerun creates no duplicate alert.
- No cross-branch leak.
- Zero external calls.

**Effort:** about 3–5 working days. **Cost:** 0.
