I ran an architectural review of PARIS ERP (based on the decision register D-001–D-133 and feature notes B1–B4, B6, H2, EXCH1, and F10–F23) before Branch 1 go-live. Please address these concrete gaps, risks, and over-engineering items—start by confirming which ones we should fix before pilot day one vs. defer.

### 1. Day-One Gaps to Fix or Decide Before Pilot
1. **F12 Branch Expenses vs. Open POS Shift (D-083):** `F12` credits the branch cash account directly via Journal Entry and is *not* linked to the open POS shift. If a cashier pays an expense out of the open drawer and the manager logs it in `F12`, expected cash is off (causing false shortages & `F15` `cash_diff_repeat` alerts) and cash gets double-credited if a `PARIS Cash Move (Out)` is also recorded. Let's enforce a clear rule: either link `F12` to the shift or block paying `F12` directly from an open drawer (petty cash/safe only).
2. **F23 Purchase-Receipt Split from Central Warehouse (`[SZC_SOURCE]`):** `stock_transfer.make_draft_transfer` requires *both* sending and receiving warehouses to be enabled POS branches. That blocks receiving bulk seasonal stock into a central warehouse and splitting it to branches. We should allow a central/main warehouse as the source.
3. **Offline Exchanges (`EXCH1`, D-130):** Offline exchanges fall back to the cached *list price* instead of price actually paid, blocking valid exchanges on discounted items during outages or flagging items whose list price dropped post-sale. Let's confirm how we handle this at the till on day one.
4. **F13 Supplier Returns Replacement Close-out:** There is no way to close a supplier return when the supplier sends replacement goods instead of a credit note, causing permanent daily alerts.
5. **F10 Post-Dated Cheques & Credit Limits:** Confirming a received cheque reduces customer debt immediately even if it's due in 90 days, allowing credit-limit bypasses before cash clears. Also note there is no partial/split cheque allocation for one cheque paying multiple invoices.
6. **F17 Month-Close Lock vs. Payment Reconciliation:** `F17` blocks update-after-submit on documents in a closed month, which blocks routine Payment Reconciliation when a January payment settles a December invoice unless the owner reopens the month with a passkey.
7. **Cross-Branch Exchanges (`EXCH1`):** Currently blocked outright (forces a separate cross-branch return + manager approval + two-person rule + new sale). Acknowledge this friction for branch staff or outline a smoother pilot flow.

### 2. Specific Risks to Resolve
- **F14 SUP-PL Double Deduction:** No "claim settled" record exists for price-difference claims (`K`), only a `needs_review` warning—easy to accidentally underpay a supplier if overlooked.
- **F12 Duplicate Paper Receipts:** Prevents re-uploading the exact same image file, not taking two photos of the same paper receipt from slightly different angles under the auto-approve limit.
- **F21 Deposit Refunds Bypass Cash-Out Cap:** Cancelled deposit refunds aren't counted against the 1,500 EGP per-shift cash-out limit (D-026 #1), and pickup creates a desk Sales Invoice (`is_pos = 0`) instead of appearing in the shift's POS invoice list.
- **D-110 WhatsApp Opt-Out vs. Egypt PDPL (151/2020):** Sending seasonal campaigns to every customer with a mobile number on an opt-out basis risks Meta WhatsApp Business bans (which would kill D-007 invoices/alerts) and legal exposure.
- **D-035 Blind-Count Friction on Working Managers:** If a branch manager opens a shift to cover a break and forgets to close it, they lose visibility into branch totals—creating strong pressure to share cashier logins.
- **B4 Single-App-Server SPOF:** `B4` replicates *only* MariaDB to the standby Oracle Free Arm VM—not the Frappe app server or Redis—so failover still leaves branches down until an app bench is provisioned.

### 3. Over-Engineering to Trim for Branch 1 Pilot
1. **Defer `B4` (semi-sync MariaDB + 3rd-node witness + custom watchdog) until Branch 2:** `B3` (1-min encrypted binlogs to GDrive + B2) + `H2` (1-min attachments) + `B1` (6-hr full backups) already give ~1–2 min RPO safely with far fewer failure modes.
2. **Simplify owner passkey/48-hr recovery & emergency bench-switch for Pilot (D-058, D-062, D-065, D-066, D-073):** High risk of self-lockout during a busy weekend since the owner holds the only Administrator account.
3. **Stop fighting Frappe `System Manager` via custom route guards (`R10`–`R13`):** Keep `System Manager` strictly owner-only (D-041/D-059) instead of maintaining fragile router/block-list overrides that break on minor Frappe upgrades (like 16.60 → 16.61).
4. **Keep D-128 feature freeze locked** until Branch 1 completes real shifts on `paris_pos`.

### 4. Required Go-Live Verifications
Please help turn these into a concrete pre-launch task list:
- Accountant sign-off on GL accounts (D-014, G10)
- Real-hardware thermal receipt (80/58 mm) + Xprinter barcode label scan test (G14)
- `Noto Naskh Arabic` / wkhtmltopdf RTL shaping test on the real Hetzner server (`F11`, `F14`)
- Full Sahl migration dry run reconciled to the piastre (G11, D-133)
- 24-hour branch-floor offline drill on actual cashier hardware (G17)
- Live encrypted backup & restore drill on a fresh blank server (`B1`–`B3`, `H2`)
- Real SMTP alert test (`B6`) and owner lost-phone recovery drill (`D-065`/`D-066`)

Give me a prioritized action plan separating: (a) must-fix blockers before Branch 1 opens, (b) simple policy/process rules we can adopt instead of code, and (c) items to explicitly defer until post-pilot.