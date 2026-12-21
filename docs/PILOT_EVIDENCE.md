# Branch 1 go-live evidence checklist (PILOT-GATE)

Rule: an item is PASS only when its evidence is recorded here (who, when, where, the file or run id) and the independent reviewer
has checked it. Until then it stays **NOT TESTED**. This file never declares Branch 1 ready; the owner decides after E-20.
Fake-data results from the lab or CI are evidence for the code, not for the real hardware, server, accounts or people.

| # | Item | Source | Evidence needed | Status | Evidence |
|---|---|---|---|---|---|
| E-01 | Accountant sign-off on the GL accounts (cash, petty cash, cheques under collection, gift card / store credit, deposits, kept deposits, cash difference) | D-014, G10 | signed list per account, per branch | NOT TESTED | — |
| E-02 | Petty cash account set on every Branch 1 till, never the drawer | PILOT-GATE F12 | screenshot of each POS Profile + a test expense posted to it | NOT TESTED | — |
| E-03 | Full Sahl migration dry run on a copy, reconciled to the piastre (items, prices, sizes/colours, balances, opening stock) | G11, D-133 | reconciliation sheet, differences 0.00 | NOT TESTED | — |
| E-04 | Real 80 mm / 58 mm receipt printer: Arabic receipt prints and is readable | G14 | photo of printed receipts | NOT TESTED | — |
| E-05 | Xprinter barcode labels print and scan at the till | G14 | photo + scan log | NOT TESTED | — |
| E-06 | Arabic RTL (Noto Naskh Arabic, wkhtmltopdf) on the real production server: statement, season pack, supplier claim PDFs | F11, F14 | PDFs generated on that server | NOT TESTED | — |
| E-07 | Exchange dialog on the real cashier device, online and offline (the page now calls paris_erp.exchange; offline uses the paid-price basis) | EXCH-1, PILOT-GATE | screen recording, invoices and sync result | NOT TESTED | — |
| E-08 | 24-hour offline drill on the actual cashier hardware (sales, exchanges, deposits) then sync | G17 | drill log, sync issues list empty or explained | NOT TESTED | — |
| E-09 | Sync idempotency and conflict tests on the real devices (same batch twice, two devices, one invoice) | G17 | run log, no duplicate invoice | NOT TESTED | — |
| E-10 | Encrypted backup (B1–B3, H2) and full restore on a fresh blank server, app + Redis + files, with the measured recovery time (RTO) | B1–B3, H2, D-134 (5) | restore log with times; restored site passes the smoke checks | NOT TESTED | — |
| E-11 | Real SMTP alert reaches the owner (backup late, failure) | B6 | received mail, headers | NOT TESTED | — |
| E-12 | Owner lost-phone recovery drill, without weakening step-up | D-065, D-066 | drill log; technician could not bypass | NOT TESTED | — |
| E-13 | Full branch isolation and permissions attack suite green on the release commit | D-025, D-097, PERM-1 | CI run ids (paris-features, paris-erp, paris-audit, paris-pos-api, paris-pos-ui) | NOT TESTED | — |
| E-14 | PILOT-GATE fixes green in CI on the release commit (paris_pilotgate and the touched suites f12, f12g, t29, f21, f28, exch1) | this task | CI run ids | NOT TESTED | lab only: docs/lab/pilotgate_checks.txt |
| E-15 | Shift cash-out cap includes deposit refunds, checked on a real shift close | D-026 #1, D-134 (2) | closing printout | NOT TESTED | — |
| E-16 | Credit customers: uncleared cheques block a credit sale above the limit | PILOT-GATE F10 | test sale refusal on the release site | NOT TESTED | — |
| E-17 | Campaign messages stay off real customers: legal review of D-134 opt-in done, a reader for «وقف» replies exists | D-110, D-134 (3) | legal note, reader test | NOT TESTED | — |
| E-18 | The one-page SOP (docs/OPS3_pilot_rules.md) approved by the owner and explained to the Branch 1 staff | PILOT-GATE | owner approval, staff sign sheet | NOT TESTED | — |
| E-19 | Rollback plan for Branch 1 (back to Sahl / paper) rehearsed | D-059 | rehearsal log | NOT TESTED | — |
| E-20 | Independent review of all the evidence above | both reviews | review file | NOT TESTED | — |
