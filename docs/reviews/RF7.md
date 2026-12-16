# RF7 — F7 overdue receivables alerts (Claude, 16 Dec 2026)
Reviewer: Claude (did not build this feature). Method D-093: CI at the code head, enforcement points read (module design and guards), Gemini claims status. No new attack tests run by the reviewer.
## Evidence
- paris-features aba332f: f7_runtime_attacks 68/68, unit PASS; paris-erp, paris-pos-api green at 2f6ea6b.
## Enforcement points read (overdue.py)
- Due date fixed at submit (read-only, never changed after); the owner's optional block of new credit sales above an overdue threshold (off by default); an offline sale synced later is posted (D-008) and the bypass logged.
- Credit days / alert interval changes are a manager act with a fresh reason, logged.
- Overdue from ERPNext's own outstanding (partial payments and open credit notes counted); alerts scoped by branch; the queued WhatsApp to the owner only, never sent here.
## Findings
- No security, permission, data-leak or money defect found.
## Verdict: PASS
