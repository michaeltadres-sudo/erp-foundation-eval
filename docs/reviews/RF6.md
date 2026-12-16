# RF6 — F6 data import from Sahl or any program (Claude, 16 Dec 2026)
Reviewer: Claude (did not build this feature). Method D-093: CI at the code head, enforcement points read, Gemini claims status.
## Evidence
- paris-features 7560f34: f6_runtime_attacks 52/52, unit PASS; paris-erp, paris-pos-api green.
- Gemini: review pack 8 sent, no result yet.
## Enforcement points read (data_import.py)
- Every step a whitelisted POST, owner only, only while the setup load mode is on, and only with IMP-RUN / IMP-REVERSE / IMP-PRESET; after setup mode ends nothing is imported or reversed (the go-live line).
- Commit needs a clean dry run of exactly this file and mapping; dry run is the real import inside a savepoint, rolled back; commit is all or nothing.
- Every created document is listed so REVERSE can take it back; reversal refused when a created document was used after the import.
- Native ERPNext documents only; opening stock as FIFO lots (one Stock Entry per branch, a row per lot at its supplier price; difference to Temporary Opening).
- Every action, refused ones too, logged.
## Findings
- Go-live note (not a defect): the first import of REAL Sahl data is real production data and needs Michael's approval; that file must never go to free Gemini.
- No security, permission, data-leak or money/stock defect found.
## Verdict: PASS
