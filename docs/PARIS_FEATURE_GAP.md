# PARIS ERP: feature gap audit (G1)

**Status: STUDY ONLY. No code changed.** Agent task G1 under D-076. Branch `paris-study`. Date: 10 Dec 2026.

## How this audit was done

**Sources read:**

| Branch | What was read |
|---|---|
| `origin/main` | The newest `PARIS_MASTER_PLAN.md` (D-001..D-077) and `PARIS_CHANGE_LEDGER.md` (P-01..P-09, OFF-2) |
| `origin/paris-study` | Every doc in `docs/`: roadmap, app plan, phase 2/3, architecture, Mission 01, release policy, CI design, AI design V1/V2/V3 + review, intelligence audit, FIFO/SUP-PL study, entity/activity design, mobile follow-up, offline review plan, permission screen/matrix, access plan, IT role |
| `origin/paris-audit` | Docs (`PARIS_POS_API.md`, `PARIS_POS_UI.md`, repair rounds A/A2, WP3 rollback) and **the code** in `apps/paris_erp` and `tests/paris` |
| `origin/paris-lab` | Docs (`OWNER_LAB.md`, `OWNER_LAB_STATUS.md`) and the lab diff, which has no `apps/` change |
| `origin/paris-d075` | The D-075 code and its review `docs/reviews/R1_D075_part1.md` |

**Stack:** ERPNext and Frappe **v16.60.0**, from the `erpnext:v16.60.0` images in the CI workflows.

**Status words:**

| Status | Meaning |
|---|---|
| **BUILT+TESTED** | The code exists AND an automated test exercises it. The test name is given. |
| **BUILT NOT TESTED** | The code exists, but there is no live or CI test, or the test is not wired into CI. |
| **DESIGN ONLY** | A written design or study exists. No code. |
| **NOT STARTED** | No design and no code. At most a mention or a "proposed" line. |

**Rules followed:**
- Nothing is marked built unless the code was found in the tree.
- "Native" means ERPNext or Frappe already has the feature and it only needs setup.

**Short names for test and evidence locations:**

| Short name | Location |
|---|---|
| `P..` | `tests/paris/pos_api_test.py` (CI `.github/workflows/paris-pos-api.yml`) |
| `U..` | `tests/paris/pos_ui_e2e.py` (CI `paris-pos-ui.yml`, Playwright) |
| `A2_..` | `tests/paris/d041_suite_repairA2.py` (CI `paris-audit.yml`) |
| `pos.py` | `apps/paris_erp/paris_erp/api/pos.py` |
| `pos.js` | `apps/paris_erp/paris_erp/paris_erp/page/paris_pos/paris_pos.js` |

The latest green cashier runs are cited in A2 §16 at commit `761cd0b`: pos-api 48444876469, pos-ui 48444880272 and paris-erp 48444872203.

**The master plan is out of date on the cashier screen.** It still shows R-04 "cashier screen: In progress, none yet" (MP §3.1). The ledger (F-03/F-04 VERIFIED) and the code show that most cashier requirements are built and tested. This audit follows the code.

---

## Part A: what was asked for or designed and is not in the program yet

### A.1 Cashier (POS) screen

| # | Item | Status | Evidence | What is missing |
|---|---|---|---|---|
| 1 | Several open invoices at once (tabs, park and resume) | **BUILT+TESTED** | `pos.js` "carts (tabs)"; U08_tabs_park_one_finish_another, U09_parked_cart_survives_reload | — |
| 2 | Big number pad (quantity, discount, price) | **BUILT+TESTED** | `pos.js` "numpad"; U06_discount_over_limit_refused_then_within, U10_line_discount_qty_and_notes_on_server | A price can only be lowered, as a discount. There is no price-up or price-change approval |
| 3 | Model pictures and size × colour grid | **BUILT+TESTED** | `pos.js` `picture()`, `variant_grid`; P04_variant_grid, U05_add_from_grid_zero_stock_disabled | No test checks the picture itself |
| 4 | Returns by invoice lookup (number, date, phone) | **BUILT+TESTED** | `pos.py` `find_invoice_for_return`, `submit_return`; P16, P17, P18, P47, U15_return_by_invoice_number_and_date, U18c (cross-branch return with manager approval) | Online only: there are no offline returns (MP §3.6, decision pending). There is no fast exchange screen (R-10) |
| 5 | Cash in/out with reason | **BUILT+TESTED** | `pos.py` `cash_move`, `approve_cash_move`; doctypes `PARIS Cash Move` and `PARIS Cash Move Reason`; P19, P20, P40, U16 | Approval works through the API only, with no screen. Online only. D-012 (the 500 EGP cap) was never explicitly approved by Michael |
| 6 | Line and invoice notes | **BUILT+TESTED** | Custom fields `paris_line_note` and `paris_invoice_note`; P14, U07 | — |
| 7 | Loyalty points | **BUILT+TESTED** (ERPNext Loyalty Program + PARIS rules) | `pos.py` `loyalty_balance`, `returns.py`; P21, P22, P23, P46, P49, P50, U15b, U17a | Redemption is online only by design. A balance can go negative (POS API Q9) |
| 8 | Gift cards | **BUILT+TESTED** | Doctypes `PARIS Gift Card` and `PARIS Gift Card Entry`; `gift_card.py`; P24, P24b, P25, P26, P32, P38, P39 | Issue and top-up work through the API only, with no screen. **D-014: the accountant must decide the booking (blocks go-live)**. Online only |
| 9 | Offline selling, including credit sales and the cached customer balance | **BUILT+TESTED** | Service worker `public/js/paris_pos_sw.js`; IndexedDB queue; `pos.py` `sync_offline`, `customer_balance`; P07, P28–P30e, P35, P36, P37, P43, P44; U17, U17b, U17c, U18 | OFF-1 (every device caches all customers) is open and unproven (`PARIS_OFFLINE_REVIEW_PLAN.md`). It is UNVERIFIED that a device keeps synced invoices for 7 days (OFF-2). The independent offline review has not been run. There is no offline shift close (A13.6) |
| 10 | Invoice sent to the customer on WhatsApp | **BUILT+TESTED as a stub only. Sending is NOT STARTED** | `pos.py` `_queue_whatsapp` creates a `PARIS WhatsApp Message` (Pending); P31_whatsapp_stub_queued, U13 | No sender exists. D-068 (3) allows the Meta Cloud API only. **Owner decision needed: provider, number, cost (MP §5, POS API Q7, AI DM-15)** |
| 11 | Customer name and phone mandatory for credit sales | **BUILT+TESTED** | `pos.js` `PHONE_RE`, server codes `CREDIT_PHONE_REQUIRED` and `BAD_PHONE`; P06, P08, P09, P10, U12 | — |
| 12 | Thermal print, 80 mm | **BUILT+TESTED** | `paris_pos.css` `@page { size: 80mm auto }`; U11_print_receipt_80mm | — |
| 13 | Thermal print, 58 mm, and a logo on the receipt | **NOT STARTED** | `grep -i "58mm\|logo"` finds nothing in the app. MP §6 G14 "80/58 mm: Not met" | 58 mm layout, logo, gift receipt (no prices), ETA QR placeholder |
| 14 | ERP-dashboard look in navy and orange | **NOT STARTED** | `paris_pos.css` uses grey `#111827` and blue `#1d4ed8`. No desk theme in the app. Not mentioned in any doc | Theme for the desk and POS. **Owner decision: colours and logo files.** D-049 (1) froze cashier UI changes during the security stages |
| 15 | Discount caps by role, with a reason | **BUILT+TESTED** | `pos_guard.py`, POS Profile fields `paris_max_discount_percent*`; P12, P13, P48, U18d | F9 is open: a manager's exceptional discount is self-approved |
| 16 | Shift open and close, blind count, cash difference posted to the ledger | **BUILT+TESTED** | `blind.py`, `shift_guard.py`, `cash_difference.py`, `drawer.py`; P34, P41, U19; `tests/paris/paris_cash_diff.py` | — |

### A.2 Owner follow-up, permissions and reporting

| # | Item | Status | Evidence | What is missing |
|---|---|---|---|---|
| 17 | Mobile follow-up for the owner, partners (brothers) and branch managers, with per-person permissions | **DESIGN ONLY** | `PARIS_MOBILE_FOLLOWUP_DESIGN.md` (D-050; PWA §10; phases §11, about 60 dev-days); ledger UI-1 "parked" | Everything. **14 owner decisions are open (MOB §12)**: partners seeing company figures, profit on mobile, partner account type, branch groups, mobile approvals, WhatsApp and others. The only per-person piece built is the **figures grant** (`PARIS Figures Grant`, D-034/D-035, A2_W01..W03) |
| 18 | Owner-only permission screen (pick each person's permissions) | **DESIGN ONLY** (screen). Backend parts BUILT+TESTED | `PARIS_PERMISSIONS_SCREEN_DESIGN.md` (D-060, D-061, approved for phase 1 after A2 + review); `PARIS_PERMISSION_MATRIX.md`. Built pieces: `owner_guard.py`, `PARIS Branch Authority`, `PARIS Figures Grant`, `inventory.py` (access list for the owner) | The screen itself, the `PARIS Access Grant` catalogue, per-person limits and the monthly review. The D-075 chain-wide stock right still has to be added to the catalogue |
| 19 | Daily branch report and alerts | Daily owner **exceptions digest BUILT+TESTED** (in the app only). **Alert centre DESIGN ONLY** | `exceptions_report.py` (cron 00:15, `PARIS Exceptions Digest`, D-027 B, R8-5, F6). `MISSION01_ALERTS_PLAN.md` (R1–R10; "execution not approved") | Mission 01 alert centre and the 23:45 daily close, per-branch daily sales report, push to mobile |
| 20 | Weekly and monthly branch reports; alerts to mobile or WhatsApp | **NOT STARTED** | MP R-22 "Proposed; WhatsApp needs cost approval". AI V3 §6.4 has design only | Report pack and delivery channel. **Owner decision: WhatsApp provider and cost** |
| 21 | Branch review every 3 months (P&L per branch + stock) | **NOT STARTED** | Not in any doc. Related: R-12 branch expenses "assessment only"; AI V3 G2 (branch expenses per cost centre) "not built" | Cost centre per branch, branch expense entry, quarterly P&L + stock pack. ERPNext has native Profit and Loss by cost centre (setup) |
| 22 | Audit log | **BUILT+TESTED** | `audit_log.py`, `audit_chain.py`, doctypes `PARIS Audit Log` / `PARIS Audit Seal` / `PARIS Audit Log Access`; A2 §16 RE1g, RE1h, RD_E4 (run 48431296448) | Keyed hash (AUD-HMAC, owner option); off-box head comparison deferred to WP9 |

### A.3 Stock, purchasing and suppliers

| # | Item | Status | Evidence | What is missing |
|---|---|---|---|---|
| 23 | Monthly stocktake per branch, with reconciliation | **NOT STARTED** | PHASE2 §8 "التحويل بين الفروع والجرد: لم تبدأ" (transfers and stocktake: not started); FIFO study O-8 / D-F6 has a proposal only. The app has only a branch guard on `Stock Reconciliation` (`branch.py`) | Count screen (blind count per branch), difference approval, shrinkage-by-reason report, monthly schedule. ERPNext Stock Reconciliation is native |
| 24 | Inter-branch transfer confirmed by the receiving branch, with differences | **BUILT NOT TESTED** (branch `paris-d075` only) | `stock_transfer.py` (`confirm_receipt`), `tests/paris/test_stock_keeper_logic.py` (pure unit tests, not in CI). Review R1: **FAIL**. BLOCKER B1: the sender can forge the receipt fields | Fix B1 and M1–M5, live REST attack tests in CI, incoming-transfer list for the receiver, booking of shortfalls |
| 25 | Per-branch stock keeper (D-075 part 1) | **BUILT NOT TESTED** (`paris-d075`) | `PARIS Stock Keeper` doctype, `stock_keeper_logic.py`, `roles.py` changes; review R1 FAIL (1 blocker, 5 major, 8 minor) | Fixes plus CI wiring and a re-review |
| 26 | Owner-grantable chain-wide stock (D-075 part 2) | **NOT STARTED** | `origin/paris-d075:docs/AGENT_STATUS.md`: "Part 2 … has not started" | Grant through the owner's permission screen (item 18), passkey, logged |
| 27 | Weekly supplier purchase orders every Wednesday, covering one week of sales, one Excel per supplier | **DESIGN ONLY** (as an AI proposal) | AI V3 §16.5 use case 3 `PARIS AI Order Proposal` (K6, W-P1; DM-34 and DM-37 in their §16.9 meanings); V1 2.7 "creates no ERPNext document" | Deterministic weekly proposal (sales of the last week minus stock), export of one Excel file per supplier. Supplier lead time and pack size are missing (G8). The "Wednesday" and "Excel per supplier" rules appear in no doc |
| 28 | Purchase invoice entry from a photo or PDF | **NOT STARTED** | Not in any doc and not in the code | OCR or AI extraction into a draft Purchase Invoice. **Owner decision: AI on supplier documents (D-068 rule: the model never writes numbers)** |
| 29 | Supplier profit/loss and claim report (SUP-PL, FIFO lot cost) | **DESIGN ONLY** | `PARIS_FIFO_SUPPLIER_CLAIM_STUDY.md` §6 (owner and supplier versions, compensation table); ledger P-09 (rules changed at 13:48) | Everything. **Owner and accountant decisions D-F1 (FIFO on before the first stock move), D-F8 (FIFO accepted for Egyptian tax), D-F2..D-F13** |
| 30 | Seasons (summer/winter YYYY) on items | **DESIGN ONLY** (as a purchase-line field) | FIFO §6.2 (Purchase Invoice Item custom field, P-09 rule 4); AI V3 G6 "not in fixtures". `grep season` in the app finds nothing | Season on the Item and on purchase lines, season calendar. Blocks SUP-PL, markdown (AI U1) and open-to-buy |
| 31 | Purchase cost hidden from people without PUR-VIEW | **BUILT+TESTED** | `cost_guard.py` (D-057 RA-15); A2_I07..I09, RC_C01 | — |

### A.4 People, money and production

| # | Item | Status | Evidence | What is missing |
|---|---|---|---|---|
| 32 | Salesperson monthly targets and evaluation | **NOT STARTED** | MP R-11 "Exists in ERPNext (Sales Team); our API doesn't set it"; AI V3 G1 "not built"; the cashier payload has no salesperson | Salesperson on every POS line or invoice (online and offline payload), monthly targets (ERPNext Sales Person Targets is native), evaluation report |
| 33 | Salesperson commissions (fixed or per piece, BELLA rules) | **DESIGN ONLY** | `PARIS_ENTITY_ACTIVITY_DESIGN.md` §5.1–5.2 (one engine; ERPNext only gives a %) | Fixed and per-piece engine. **Owner decisions OQ-6, OQ-7, OQ-16** |
| 34 | Double-entry bookkeeping | **Native ERPNext GL; PARIS postings BUILT+TESTED** | Cash difference journal (`cash_difference.py`, `paris_cash_diff.py`), gift card journal (`gift_card.py`, P39) | Chart of accounts and opening balances for go-live. **D-014: the accountant's opinion is pending** |
| 35 | Payroll: office monthly sheet and BELLA piece-rate | **DESIGN ONLY** (piece-rate capture). HR **NOT STARTED** | ENT §5.3 ("UNVERIFIED until Frappe HR is installed"); D-069 C2 (Frappe HR study and test install not yet done) | Install Frappe HR in test, salary structures, piece-rate capture. **OQ-8, OQ-9** |
| 36 | Manufacturing (BELLA: raw materials, production, cost) | **DESIGN ONLY** (costing outline) | ENT §4; D-069 (B)/(C3) asks for a separate manufacturing study plus a one-model trial, not delivered | Study, BOM and Work Order trial on fake data (native ERPNext Manufacturing) |
| 37 | Wholesale with credit limits and debts per wholesale office | Credit limit per customer **BUILT+TESTED** (cashier). Wholesale **NOT STARTED** | P10, P11 (credit guard); PHASE2 §8 "wholesale price lists and credit limit loaded, NOT TESTED" (vanilla evaluation) | Wholesale customer group and price list, debt ageing per office, statements, a wholesale sales flow outside POS. **OQ-15 (does wholesale belong to BELLA?)** |
| 38 | Data import from Sahl | **NOT STARTED** | MP G11 "Not met"; A2_E04_data_import "NOT TESTED"; D-032 (5) import only in setup mode | Mapping, import scripts and a dry run on a copy. Opening lots for FIFO (D-F10) |

### A.5 Online, AI and structure

| # | Item | Status | Evidence | What is missing |
|---|---|---|---|---|
| 39 | Customer website with online orders as branch sale invoices | **NOT STARTED** (study approved, not delivered) | MP R-30 "Proposed"; D-068 (4), D-069 C6 (study only, no development) | Study, then the shop. **Owner decision: what appears on the site (MP §5)** |
| 40 | AI product photos and virtual try-on | **NOT STARTED** | R-31 (try-on) "Proposed; needs quality and cost test". AI V3 §14.3 puts image generation "outside this design" | Cost and quality test. **Owner decision** |
| 41 | AI assistant: explain-only | **DESIGN ONLY**, "READY FOR IMPLEMENTATION in test" | AI V3 6.8 (6); review §10.1 | **DM-14 (model and spend)**; API key valid until 22 Dec (D-070/D-076) |
| 42 | AI: data-quality monitor | **DESIGN ONLY**, "READY in test" | V3 §15.7, W-Q1..Q11 | DM-20, DM-22 |
| 43 | AI: leakage hunter | **DESIGN ONLY** | V3 §16.3 (wave 1) | G19 voids are not recorded; G1 salesperson; DM-38 |
| 44 | AI: purchase proposals | **DESIGN ONLY** | V3 §16.5 (see item 27) | G8 supplier data |
| 45 | AI: market analyst (13 uses) | **DESIGN ONLY**. MI-0 "ready with conditions"; MI-1..3 NOT READY | V3 §14.13–14.15 (U1..U13); review MK-1..MK-9 | DM-23..DM-30 (DM-30 needs a lawyer) |
| 46 | AI: win-back after 4 weeks | **DESIGN ONLY** | V3 §14.15 U8; DM-35 = 4 weeks, DM-36 = do not wait for the API (manual sending) | Lapsed-customer list. Conflicts with DM-15 ("WhatsApp not approved"); **the owner needs to reconcile them** |
| 47 | Online selling, retail and wholesale (WhatsApp catalogue, Noon) | **NOT STARTED** | V3 U13 moved to "a separate study"; not in MP | Study, then a channel connector |
| 48 | Multi-activity and multi-entity (PARIS, DONNA, BELLA with different owners) | **DESIGN ONLY** | `PARIS_ENTITY_ACTIVITY_DESIGN.md` §1–§9 (41–63 dev-days); the lab only fakes PARIS/DONNA as Brand and cost centre | **OQ-1 (which activity belongs to which entity), OQ-2 (VAT and e-invoice for internal sales, with the accountant), OQ-3 (owners), OQ-4 (transfer price)** |
| 49 | Backups with a tested restore | Restore drill **BUILT+TESTED in CI**. Production backup **DESIGN ONLY** | `tests/paris/a2_drill.sh` (backup → restore to a new site → compare; runs 47006134619, 47111307537); CI-2 "designed, not started"; OFF-2 requirement | Scheduled hourly off-server backups plus point-in-time recovery, monthly restore test. **Owner decision: server and storage cost (RP §8 Q3)** |
| 50 | Offline branch server | **NOT STARTED** (by decision) | D-068 (5): option A (device storage + sync) chosen; "a branch server only on evidence" | Nothing unless evidence demands it |
| 51 | Egyptian e-invoice and e-receipt (ETA) | **NOT STARTED** in `paris_erp` (readiness probe only) | `tests/eta_readiness.py` (community app `erpnext_egypt_compliance`; run 45711066549: 20 pass / 4 fail / 3 not tested / 2 blocked; the receipt cannot be built on v16); APP_PLAN §6 "deferred until the accountant confirms" | **Accountant and owner decision: is PARIS on an ETA e-receipt list?** See Part B §1 |

### A.6 Other designed items that are not built

| Item | Source | Status |
|---|---|---|
| Fast exchange (return + new sale on one screen) | Roadmap #1, MP R-10 | NOT STARTED (assessment only) |
| Branch expenses by category | Roadmap #3, R-12, AI G2 | NOT STARTED (native cost centres need setup) |
| Reserve an item from another branch | Roadmap #4, R-13 | NOT STARTED |
| Reprint price labels | Roadmap #7, R-16 | NOT STARTED (native barcode printing is partial) |
| Supplier returns and dues | Roadmap #8, R-17 | NOT STARTED (native, needs setup) |
| WhatsApp marketing consent record | Roadmap #9, R-18; MOB `PARIS Follow-up Consent` | DESIGN ONLY |
| Daily integrity checks (G13, A6) | MP §6 | `integrity.py` runs every 5 min (scheduler). The full A6 set is not met |
| Fixed return-reason list | AI G14 | NOT STARTED |
| Events and promotions calendar | AI G9 | NOT STARTED |
| Single-branch pilot conditions G1–G17 | MP §6, D-059 (2) | Pilot plan not yet delivered |

### A.7 Summary count (items 1–51)

The counts are per row in A.1–A.5. A row with two statuses counts once, under its main status.

| Status | Rows | Main items |
|---|---|---|
| BUILT+TESTED | 17 (1–12, 15, 16, 22, 31, 34) | The whole cashier core, audit log, cost hiding, ledger postings |
| BUILT+TESTED in part | 3 (19, 37, 49) | Daily exceptions digest (alert centre not built), credit limits (wholesale not built), restore drill (production backups not built) |

Item 10 (WhatsApp) counts as BUILT+TESTED, but only the queue stub is built. Sending is NOT STARTED.
| BUILT NOT TESTED | 2 (24, 25) | D-075 stock keeper and transfer receipt, review FAIL |
| DESIGN ONLY | 15 (17, 18, 27, 29, 30, 33, 35, 36, 41–46, 48) | Mobile, permission screen, SUP-PL, seasons, commissions, payroll, manufacturing, AI, multi-entity |
| NOT STARTED | 14 (13, 14, 20, 21, 23, 26, 28, 32, 38, 39, 40, 47, 50, 51) | 58 mm and logo, theme, weekly and quarterly reports, stocktake, photo-to-invoice, targets, Sahl import, website, ETA |

---

## Part B: what other systems have that PARIS ERP lacks

**Research notes:**
- Web research on 10 Dec 2026. Vendor pages are marketing claims; anything not confirmed is marked *unverified*.
- "ERPNext" here means v15/v16. The features named are present in both unless stated.
- "PARIS today" is from Part A.

### B.1 Egyptian e-invoice and e-receipt (legal, most urgent)

| Finding | Source |
|---|---|
| B2C e-receipts are rolled out in phases to the taxpayers named on ETA lists: phase 4 covered Greater Cairo and Alexandria (2023–24); phase 5 covered the remaining governorates and sectors, including retail (2024–25) | https://www.daftra.com/en/hub/egypt-electronic-receipt |
| Wave from 15 Jan 2025 (Resolution 455/2024) and wave from 15 Sep 2025 (Res. 281/2025) | https://kpmg.com/us/en/taxnewsflash/news/2025/01/tnf-egypt-taxpayers-required-comply-mandate-electronic-receipts-b2c-transactions.html, https://www.vatupdate.com/2025/08/09/egypt-expands-e-receipt-mandate-for-b2c-transactions-starting-september-2025 |
| Phase 9, sub-phase 1, from 15 Nov 2025 (Decision 361/2025) | https://www.alborsaanews.com/?p=1917563 (*unverified*, article not opened) |
| 2026: e-invoice and e-receipt use is a condition for the simplified tax regime; e-receipt operation moved to e-Tax (Jul 2026). No 2026 phase list was found (*unverified*) | https://gate.ahram.org.eg/News/5544514.aspx, https://gate.ahram.org.eg/News/5757804.aspx |
| Technical: SHA-256 UUID chained per POS device, QR code on the printed receipt, each POS registered separately, receipts sent more than 24 h after the sale rejected. **This affects PARIS offline selling: the sync must reach the ETA within 24 h** | https://sdk.invoicing.eta.gov.eg/receiptissuancefaq/, https://sdk.invoicing.eta.gov.eg/ereceiptapi/02-submit-receipt/ |
| ERPNext: not native. The free community app `erpnext_egypt_compliance` (e-invoice + e-receipt; needs an HSM token from a certified partner). PARIS's own probe found its receipt path broken on v16 (`tests/eta_readiness.py`) | https://cloud.frappe.io/marketplace/apps/erpnext_egypt_compliance |
| Local rivals claim ETA support (Daftra; Odoo module `pos_eg_eta_receipt`) | https://www.daftra.com/en/egy-electronic-invoice/, https://apps.odoo.com/apps/modules/18.0/pos_eg_eta_receipt |

### B.2 Feature comparison

| Feature | Who has it (source) | ERPNext | PARIS today | Money or time value for PARIS |
|---|---|---|---|---|
| Size × colour **matrix buying** (one grid per style on a PO, receipt or transfer) | Lightspeed matrix https://retail-support.lightspeedhq.com/hc/articles/229130188; Odoo variant grid https://www.odoo.com/documentation/18.0/applications/sales/sales/sales_quotations/orders_and_variants.html; Daftra https://www.daftra.com/en/Clothes-Shop-Management-Software/ | Variants are native; there is **no grid entry on PO, receipt or transfer** | Grid exists for **selling only** (P04) | High time saving: one style = 30 lines today |
| **Open-to-buy** budget per season or brand | Lightspeed (concept) https://www.lightspeedhq.com/blog/open-to-buy-in-retail/ | Not native (Budget covers expense accounts only, *unverified*) | None | High money value: stops overbuying |
| **Markdown management** (age or season → % off, margin cost) | ERPNext Pricing Rule and Promotional Scheme https://docs.frappe.io/erpnext/pricing-rule, https://docs.frappe.io/erpnext/promotional-scheme | Mechanics native; planner and report custom | None (AI U1 design only) | Medium-high |
| **Stock ageing** | ERPNext Stock Ageing report https://docs.frappe.io/erpnext/user/manual/en/stock-reports; Odoo aging | **Native** | Not configured or exposed; needs per season and branch | High: shows the cash stuck in old stock |
| **Size curve analysis** | Lightspeed https://www.lightspeedhq.com/pos/retail/inventory-management/; Daftra | Custom report | None | High: fewer broken size runs; BELLA cutting plans |
| **Replenishment** min-max (warehouse → branches) | ERPNext Auto Material Request https://docs.frappe.io/erpnext/auto-creation-of-material-request; Zoho reorder point https://www.zoho.com/inventory/help/items/item-groups.html | **Native** (reorder table per warehouse, type Transfer) | Not set up | Medium-high |
| **Layaway / deposits** | Odoo down payment https://www.odoo.com/documentation/master/applications/sales/sales/invoicing/down_payment.html; Odoo layaway add-ons | Desk: Sales Order + advance payment (*unverified* for POS) | None | Medium |
| **Exchange without receipt** | Shopify POS unverified returns https://community.shopify.com/t/pos-returns-or-exchanges-without-a-receipt/281071 | Custom | Lookup by date and phone exists (P16); no-receipt return does not | Medium (needs a cap and manager PIN) |
| **Gift receipt** (no prices) | Shopify https://community.shopify.com/t/how-to-print-receipt-without-prices-for-gift-exchanges/177728 | A second print format | None | Low cost; goodwill |
| **Customer segmentation / RFM** | Shopify segments https://apps.shopify.com/built-in-features/customer-segmentation | Customer Group, Loyalty and Inactive Customers are native; RFM custom | Loyalty only | High (win-back, VIP) |
| **WhatsApp / SMS campaigns** | Meta pricing (per message; Egypt rates cut Oct 2025 and Jan 2026; 1,000 free service messages from Oct 2026) https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing; `frappe_whatsapp` app https://github.com/shridarpatil/frappe_whatsapp | SMS Settings native; WhatsApp via an open-source app | Stub only | High; invoice (utility) messages are cheap, marketing messages cost more |
| **Shift and cash controls** (blind close, variance) | Odoo closing difference https://www.odoo.com/forum/help-1/pos-journal-entry-with-difference-at-closing-pos-session-label-235207; Shopify https://www.shopify.com/pos/features | Basic opening and closing native | **PARIS is ahead**: blind count, caps, ledger posting, exceptions digest | Variance history per cashier is the only addition |
| **Shrinkage tracking** by cause | General (*unverified* vendor docs) | Stock Reconciliation native; reason report custom | None | Medium-high |
| **Employee scheduling and biometric attendance** | Frappe HR https://docs.frappe.io/hr/integrating-frappe-hr-with-biometric-attendance-devices, https://docs.frappe.io/hr/auto-attendance | **Native in Frappe HR** | HR not installed | Medium (payroll accuracy) |
| **Barcode label printing** in bulk (per variant on receipt) | DEXEF https://dexef.com/apps/clothing-store-software; Shopify label apps https://apps.shopify.com/barcode-printer | Barcodes native; bulk label job custom or paid app | None | High time saving |
| **E-commerce sync** (Shopify, WooCommerce, Noon) | `ecommerce_integrations` https://cloud.frappe.io/marketplace/apps/ecommerce_integrations; Frappe Webshop https://github.com/frappe/webshop; ERPNext integrations https://docs.frappe.io/erpnext/erpnext_integration; Noon via ChannelEngine https://www.channelengine.com/en/all-marketplaces/noon | Shopify via the app; Noon custom | None | High once online grows (no overselling) |
| **Delivery tracking and COD reconciliation** (Bosta, Mylerz, Aramex) | Bosta https://wordpress.org/plugins/bosta-woocommerce, https://apps.odoo.com/apps/modules/18.0/delivery_bosta; Mylerz https://wordpress.org/plugins/mylerz/; Aramex API https://www.aramex.com/docs/default-source/resourses/resourcesdata/shipping-services-api-manual.pdf | No ERPNext connector found (custom) | None | High money value: courier-held COD cash and unreturned parcels leak |
| **Installments and digital payments** (valU, Sympl, Souhoola, InstaPay via Paymob or Kashier) | Paymob BNPL https://developers.paymob.com/paymob-docs/payments-and-features/payment-methods/bnpls-egy-ksa-uae; Odoo Paymob https://www.odoo.com/documentation/master/applications/finance/payment_providers/paymob.html; Kashier InstaPay https://developers.kashier.io/docs/accept-payments/instapay | Payment mode + manual matching (setup); gateway custom | Payment modes only | High for bigger baskets (*unverified*) |
| **Buy online, pick up in store / ship from store** | Shopify https://www.shopify.com/retail/ship-from-store-on-shopify-pos | Custom | None (R-13 reservation not started) | Medium |
| **Consignment stock** | *unverified* | Model with a separate warehouse (custom report) | None | Medium (wholesale partners) |

**Local competitors** (for expectations, not adoption):
- Daftra: variant matrix, barcode per variant, online and offline POS, claims ETA support.
- DEXEF: reports per salesperson and per shift.
- Odoo lists an Egyptian clothing chain as a customer (https://www.odoo.com/pl_PL/customers/bianko-stores-15510155).
- Edara, Sahl, Qoyod and Foodics were not researched (*unverified*).

---

## Part C: top 15 additions, ordered by value against effort

**Effort sizes:** S = days, M = 1–3 weeks, L = more than 3 weeks.

**Native vs code:**
- **NATIVE** = ERPNext or Frappe already has it and it needs setup only.
- **APP** = an existing community app.
- **CODE** = needs `paris_erp` code.

All work stays on test branches with fake data until the release policy (D-071/D-072) and Michael approve production.

| # | Addition | Why (money or time) | Effort | Depends on | Risk | Native / code | Owner decision? |
|---|---|---|---|---|---|---|---|
| 1 | **ETA e-receipt readiness check** (is PARIS on an ETA list; fix or replace the community app on v16; 24 h offline rule) | Legal: avoids fines and the simplified-regime penalty. If PARIS is listed, this blocks go-live | S to check, M–L to build | Accountant; HSM token; offline sync | High: an offline queue older than 24 h is rejected; app broken on v16 | APP (`erpnext_egypt_compliance`) + CODE for the POS hook | **YES: owner + accountant (APP_PLAN §6)** |
| 2 | **Seasons on items and purchase lines** + season calendar | Unblocks SUP-PL, markdown, open-to-buy and AI U1/U7. Cheap | S | — | Low; data must be filled from day 1 | CODE (custom fields + validation) | **YES: naming ("Summer 2027"), mandatory or not** |
| 3 | **SUP-PL supplier claim report (FIFO lot cost)** | Direct money back from suppliers each season | M | #2; FIFO set before the first stock move (D-F1) | Medium: FIFO must be on before go-live, otherwise it cannot be undone | CODE (Lot Ledger + report), on NATIVE FIFO | **YES: D-F1..D-F13; D-F8 with the accountant** |
| 4 | **Finish D-075**: per-branch keeper + transfer received by the receiving branch with differences (fix B1, M1–M5; part 2 chain-wide grant) | Stops stock "lost in transit" between branches; each branch accountable | S–M | R1 review fixes; permission screen for part 2 | Medium: security (B1 forgery) | CODE (exists on `paris-d075`) | Only M1: may a keeper do Material Issue/Receipt? |
| 5 | **Sahl data import** (items, customers with balances, suppliers, opening stock lots) | Go-live blocker (G11); avoids weeks of manual entry | M | #2 (season of old stock), FIFO opening lots (D-F10) | Medium: wrong balances | NATIVE Data Import + CODE (mapping, dry run) | **YES: cut-over date, what history to bring** |
| 6 | **Bulk barcode labels** per variant from Purchase Receipt and transfers | Saves hours per delivery; fewer scan errors at the till | S | — | Low | NATIVE print format + small CODE (label job) | Label printer model and size |
| 7 | **Monthly stocktake per branch** (blind count screen, approval, shrinkage-by-reason report) | Finds theft and loss early; monthly control | M | #4; D-F6 | Medium: count fraud if not blind | NATIVE Stock Reconciliation + CODE (count screen, report) | **YES: D-F6, who approves differences** |
| 8 | **Size/colour grid purchase entry + weekly supplier proposal (Wednesday, one Excel per supplier)** | Cuts weekly PO time from hours to minutes; fewer size mistakes | M | #2; supplier lead time and pack size (G8) | Low | CODE (grid on PO, proposal report, xlsx export) | Supplier data, proposal formula (DM-34/DM-37) |
| 9 | **Salesperson on every sale + monthly targets + commissions** | Motivates sales staff; fair pay; enables the leakage hunter | M | Cashier payload change (online and offline); ENT §5 | Medium: offline payload change touches tested code | NATIVE Sales Team / Sales Person Targets + CODE (per-piece commission) | **YES: OQ-6, OQ-7, OQ-16 (rules, BELLA)** |
| 10 | **Real WhatsApp sending** (invoice to customer, daily digest to owner) via Meta Cloud API | Customer service and owner follow-up; utility messages are cheap | S–M | Consent record (R-18); stub already queues | Medium: privacy, cost | APP (`frappe_whatsapp`) or CODE sender for the existing queue | **YES: number, provider, monthly budget (DM-15, Q7)** |
| 11 | **Branch report pack**: daily, weekly and monthly sales per branch + **quarterly branch P&L + stock** | Owner sees every branch without calls; quarterly review possible | M | Cost centre per branch, branch expenses (R-12, G2); Mission 01 | Low | Mostly NATIVE (P&L by cost centre, Sales Analytics, Stock Balance) + CODE (pack and schedule) | Which numbers partners and managers see (MOB §12 #2/#3) |
| 12 | **Stock ageing + markdown plan per season** | Turns dead stock into cash earlier at a better price | S (setup) → M (planner) | #2 | Low | NATIVE Stock Ageing + Pricing Rule; CODE for the planner and markdown-cost report | Markdown ladder and margin floor (DM-35 in its §16.9 meaning) |
| 13 | **Replenishment min-max (warehouse → branches) + size curve report** | Fewer lost sales from missing sizes; less overstock | S (setup) → M | Central warehouse decision (DM-33 in its §15.15 meaning); #4 | Low | NATIVE Auto Material Request (Transfer) + CODE (size curve) | **YES: is there a central warehouse?** |
| 14 | **Receipt formats: 58 mm, logo, gift receipt (no prices), ETA QR placeholder** + navy/orange theme | Requested by the owner; cheap; works with smaller printers | S | #1 for the QR | Low. Check first that the D-049 cashier-UI freeze has been lifted | CODE (print CSS) + NATIVE desk theme setting | **YES: logo file, colours; check that the D-049 freeze is over** |
| 15 | **Customer segments (RFM) + 4-week win-back list** (manual WhatsApp send) | Brings lapsed customers back (DM-35 = 4 weeks) | S–M | Loyalty data (built); #10 for sending | Medium: consent and privacy | NATIVE Inactive Customers / Customer Group + CODE (RFM report) | **YES: reconcile DM-36 (send manually) with DM-15 (WhatsApp not approved)** |

### C.1 Next wave (high value, larger or dependent on decisions)

| Item | Effort | Native / code | Blocking decision |
|---|---|---|---|
| Open-to-buy budget per season and brand | M | CODE | Season plan (#2) |
| COD and courier reconciliation (Bosta, Mylerz) | L | CODE | Website / online start (R-30) |
| Payment modes: InstaPay, valU, cards via Paymob | S (manual) → L (gateway) | NATIVE modes + CODE gateway | Provider contracts |
| Layaway and deposits; exchange without receipt; fast exchange (R-10) | M | CODE | Fraud caps |
| Frappe HR (attendance, biometric, payroll incl. BELLA piece-rate) | L | NATIVE app + CODE (piece-rate) | OQ-8, OQ-9 |
| BELLA manufacturing trial (BOM, work order, cost) | M–L | NATIVE | D-069 C3 study; OQ-1..OQ-4 |
| Multi-entity and activity layer | L | CODE + setup | OQ-1..OQ-4 |
| Mobile follow-up PWA phase 1 | M (about 18 dev-days) | CODE | 14 MOB §12 decisions |
| Owner permission screen phase 1 | S–M (3–5 days) | CODE | None (approved D-060/D-061) |
| Website + online orders; WhatsApp catalogue / Noon | L | APP (Webshop, `ecommerce_integrations`) + CODE | What appears on the site |
| Purchase invoice from photo or PDF | M | CODE (AI extraction, human check) | AI on supplier documents |
| AI explain-only prototype and data-quality monitor | M | CODE | DM-14, DM-20, DM-22 |
| Production backups (hourly, off-server, PITR) + restore test | M | NATIVE `bench backup` + infra | Server and storage cost (RP §8 Q3) |

### C.2 Owner decisions this audit depends on (one list)

| # | Decision | Blocks (Part C row) |
|---|---|---|
| 1 | ETA: is PARIS on an e-receipt list? With the accountant | #1 |
| 2 | FIFO everywhere before the first stock move (D-F1), accepted for tax (D-F8) | #3, #5 |
| 3 | Season naming and whether it is mandatory | #2 |
| 4 | WhatsApp provider, number and budget; reconcile DM-15 with DM-36 | #10, #15 |
| 5 | Commission rules, retail and BELLA (OQ-6, OQ-7, OQ-16) | #9 |
| 6 | Is there a central warehouse? | #13 |
| 7 | Who approves stocktake differences (D-F6) | #7 |
| 8 | Logo and colours for print and theme | #14 |
| 9 | Sahl cut-over date and how much history to bring | #5 |
| 10 | Entity map (OQ-1..OQ-4) | Multi-entity, BELLA, payroll |
| 11 | D-014 gift card and cash-difference accounting (the accountant) | Go-live |
