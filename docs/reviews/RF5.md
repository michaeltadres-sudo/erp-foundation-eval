# RF5 — F5 salesperson, targets, commissions (Claude, 16 Dec 2026)
Reviewer: Claude (did not build this feature). Method D-093: CI at the code head, enforcement points read, Gemini claims status.
## Evidence
- paris-features 3bf7de8: f5_runtime_attacks 140/140, unit PASS; paris-erp, paris-pos-api green at b51c4de (docs).
- Gemini: review pack 6 sent, no result yet.
## Enforcement points read
- Salesperson checked against the branch on every line (online and on sync); offline sale never lost, missing lines logged.
- Return takes back the ORIGINAL line's commission, net of its discount, in the month of the return.
- Nobody sets his own rule or target (rule_self_refused_even_with_grant, target_refused_salesperson_himself); other-branch setup refused.
- Money hidden from blind-drawer readers; D-036 guard.
## Findings
- t1 (test gap): the line field paris_sales_person has no allow_on_submit, so Frappe should refuse a change after submit, but no runtime check proves it over HTTP (the commission depends on it). Add salesperson_unchanged_after_submit (Sales Invoice and POS Invoice).
- No security, permission, data-leak or money defect found.
## Verdict: PASS WITH FIXES (t1 test, phase-end batch)
