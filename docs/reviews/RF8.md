# RF8 — F8 customer / supplier statement reconciliation (Claude, 16 Dec 2026)
Reviewer: Claude (did not build this feature). Method D-093: CI at the code head, enforcement points read (module design and guards), Gemini claims status. No new attack tests run by the reviewer.
## Evidence
- paris-features f667609: f8_runtime_attacks 60/60, unit PASS; paris-erp, paris-pos-api green at db1938d.
## Enforcement points read (reconcile.py)
- Owner and accountants only; never a cashier, branch manager or a non-owner non-accountant System Manager (D-036); supplier side needs PUR-VIEW, export PUR-EXPORT.
- Result fields server-written only; only the file attached to this record is read; matching always deterministic (reconcile_logic.match); no ignore_permissions.
- AI transcription of a photo only when the owner switches it on (off by default) and a key is configured.
## Findings
- Go-live note (not a defect): with the AI switch on, a real customer or supplier statement goes to the Claude API; turning it on with real data is Michael's decision.
- No security, permission, data-leak or money defect found.
## Verdict: PASS
