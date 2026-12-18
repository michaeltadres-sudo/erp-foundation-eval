# RF9 — F9 treasury vs bank / InstaPay reconciliation (Claude, 16 Dec 2026)
Reviewer: Claude (did not build this feature). Method D-093: CI at the code head, enforcement points read, Gemini claims status.
## Evidence
- paris-features 58b3aa7: f9_runtime_attacks 234/234, unit PASS; paris-erp green at 58b3aa7 (paris-pos-api had one red then a green re-run on the same commit).
- Gemini: review pack 7 sent, no result yet.
## Enforcement points read
- Result fields written by the server only; a reviewed statement is frozen.
- Our side from the account's own GL (cancelled left out); ERPNext's own clearance_date used.
- Fixed whatever the rule: no cashier, D-036, a branch manager only his branch's own cash account.
- The uploaded statement: private, random name, readable only by who may view it, never public / moved / deleted.
- AI reading of a photo only when the owner's switch is on (off by default); AI lines wait for a person unless the printed balance proves them.
- The missing entry from a difference is a DRAFT the owner submits (reason, step-up, logged).
## Findings
- Note for go-live (not a defect): turning the AI switch on sends a real bank statement to an AI provider; that is a real-data decision for Michael at go-live.
- No security, permission, data-leak or money defect found.
## Verdict: PASS
