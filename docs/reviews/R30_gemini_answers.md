# R30: Gemini's review of this round, and the answers (23 Dec 2026)

Packet: project file paris-erp/gemini/R30_gemini_review_packet.md (6 features). Gemini read about 393,000 of its characters, so it saw
features 1 to 4 (part), and then features 4 and 5 again from R30_part2. Feature 6 (TEAM-1 step 1) goes in its own file, R31_team_step1.
The modules Gemini marked "not shown" go in R31_hidden_modules so the open points of features 1 to 5 can be closed.
From now on each Gemini file stays under about 300,000 characters.

| Feature | Claim | Answer | Change |
|---|---|---|---|
| 1 D-138 | no confirmed fault; owner checks depend on limits / permission_rules (not shown) | agreed; the modules go in R31_hidden_modules | none |
| 2 AI-4 | none found; depends on ask_ai, cost_guard, blind, permission_rules | same | none |
| 3 AI-1 | none found; depends on ask_ai_logic | same | none |
| 4 AI-2 claim 1 (first paste) | PARIS Anomaly filtered on cost_rule without has_field | the field is in F15 on every branch, but the guard is cheap | filter used only when the field exists (paris-f-ai-cashier) |
| 4 AI-2 claim 1 | fallback with no lead is not logged; drawer rows of Administrator / Guest; a cashier with only anomalies is left out | by design: "nothing" has nothing to log (AI2.md); Administrator / Guest rows are dropped at the end of collect; a cashier needs MIN_INVOICES invoices to be compared, so one with anomalies only can never be a lead | none |
| 4 AI-2 claim 2 | an API key / token reaches watch() | accepted | the owner signed in as himself while the access guard enforces |
| 4 AI-2 claim 2b | sales counted by the invoice owner, not modified_by | the invoice owner is the cashier who made the sale at the till (the cashier API makes it in his session); modified_by changes on every edit | none |
| 4 AI-2 claim 3 | accusing words matched inside other words («المنصب» holds «نصب») | accepted | matched as words with their common prefixes and endings; tests for «المنصب», «سرقة», «اتسرق», «نصاب» |
| 4 AI-2 claim 4 | compared per 100 invoices, shown as the raw average | accepted | the count, then the cashier and the others' average both per 100 invoices (written «لكل مية فاتورة»), tests first |
| 4 AI-2 claim 5 | warehouse names are sent | branch labels are meant to be sent (no person, phone or cost); assert_safe still checks them | none |
| 5 AI-3 claim 1 | an unknown floor allowed a markdown; any one Item Price row | accepted: his rule is never below cost (16 Dec) | unknown fails closed with the line «التكلفة مش معروفة»; the price is the branch list's selling price valid today, for no customer, in the stock unit; tests first |
| 5 AI-3 claim 2 | short names skipped by assert_safe | names under 3 letters cannot be told from ordinary words; supplier and customer fields are never put in the facts | none |
| 5 AI-3 claim 3 | scope depends on dead_stock.has_permission | the runtime suite proves the refusal of another branch for a branch manager (paris_ai3 branch_manager_other_branch_refused) | none |
| 5 AI-3 claim 4 | no self-mutation | agreed | none |
