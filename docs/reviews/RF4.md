# RF4 — independent review of F4 monthly stocktake (Claude, 16 Dec 2026)

Reviewer: Claude (did not build F4; built by Claude Duet). Scope: diff paris-audit...paris-f-stocktake at d9c6596 (code 794c68a), CI, V4 (Gemini claims).

## Evidence
| Check | Result | Evidence |
|---|---|---|
| paris-features on 794c68a | PASS | f4_runtime_attacks 172/172, f4g_runtime_attacks 63/63, unit PASS |
| paris-erp, paris-pos-api on 794c68a | PASS | |
| Gemini claims (V4) | settled by tests | 1 (recount search past 50 items), 3 (true/false as 1/0), 4 (duplicate Permission Rule race) PROVEN and fixed; 2 (blind counter reading stock) DISPROVEN; 5 tests added |

## Enforcement points read (stocktake.py)
- Blind count: no PARIS route returns system stock before submission; while a person is a named counter, ERPNext stock-level methods, reports and Bin / Stock Ledger routes are refused to him.
- `approve()`: row locked; branch scope; only a Submitted stocktake; tier checked (`_may_decide`: SMALL needs STK-APPROVE-SMALL, LARGE needs STK-APPROVE-LARGE); every difference needs a reason; STK_STALE if stock moved since submission.
- Posting: one Material Issue (shortages, FIFO value from the ledger) and one Material Receipt (surpluses, rate from `_receipt_rate`), never a Stock Reconciliation (keeps FIFO, D-F6). Every difference reaches the owner (desk alert + queued WhatsApp) whoever approves.
- Managers never see cost (permlevel 1); D-036 guard; documents not deleted, renamed or shared.

## Findings
- **n1 (design note, by D-079):** for a SMALL difference the branch manager can open, submit and approve his own count. This is the approved tier design and every difference is still reported to the owner; no change unless Michael wants a second person for small tiers too.
- No security, permission, data-leak or money/stock defect found.

## Verdict: PASS
Limits: phone screens not exercised in a browser.
