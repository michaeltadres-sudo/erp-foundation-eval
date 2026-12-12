# R4 final 2: independent review of OFF-1 after X4_4 (D-072)

Reviewer: RX4_4 queue agent (Opus), 12 Dec 2026. Branch `paris-off1`. I reviewed the product code at `798eccf` (X4_4: `ba1022a`, `f016de1`, `798eccf`).
I changed no product code. My only evidence is a test-only probe, `tests/paris/rx4_4_runtime_attacks.py` (commit `d0b1ca6`). CI finds it by name (D-092).
I read the owner decisions on main from D-088 up to D-106 (D-097, D-098/D-102 and D-093 apply here).

## Verdict: **PASS WITH FIXES** (D-093: minor findings only)

- N9 (the FAIL of R4_final) is fixed. Both Sales Invoice hooks are registered. Frappe 16 (`permissions.has_controller_permissions`) runs every hook listed for a doctype and refuses as soon as one of them returns a falsy value. So branch separation (D-025 #2) and the D-098 cashier rule both apply.
- I proved this at runtime, in-process and over HTTP. I used a branch manager of another branch (M2: PARIS Cashier + PARIS Branch Manager). I tested **every** doctype that `branch.has_permission` / `has_permission_by_warehouse` guarded on `paris-audit`, plus the new Payment Entry rule and a Sales Invoice that has no POS Profile.
- A manager of BR1 (M1) opened the same documents, and M2 opened his own sale. These controls show that each refusal comes from the branch rule and not from a broken fixture.
- The D-098 cashier rules still hold, and every earlier attack suite is green.

There is no proven security, permission, data-leak or money/stock defect. Two minor findings remain (N12 and N13 below). Under D-093 they get one fix task and a Sonnet re-check at the end of the phase. They do not block OFF-1.

## Evidence (CI)
| Run | Commit | Result |
|---|---|---|
| paris-features 48922792851 | `f016de1` (X4_4 code) | success: unit 129 passed; rx43 62/62, x44 15/15, all older suites PASS |
| paris-erp 48923713973 / paris-pos-api 48923715884 | `798eccf` | success (static ruff, integration) |
| **paris-features 48925059696** | `d0b1ca6` (= `798eccf` code + my probe) | **success**: unit PASS; off1 23/23, r4 11/11, r4r1 16/16, r4r2 9/9, **rx43 62/62**, **rx44 117/117**, x41 17/17, x43 17/17, x44 15/15, x4r12 20/20, erpnext 13/13 |
| paris-erp 48925825878 | `d0b1ca6` | dispatched to lint my probe. My file passes `ruff check --isolated --select E,F,W --ignore E501` locally |

## Hooks: paris-off1 compared with paris-audit
I loaded both `hooks.py` files and compared the dictionaries.
- `has_permission` on paris-audit used `branch.has_permission` for 11 doctypes: Sales Invoice, POS Invoice, POS Opening Entry, POS Closing Entry, PARIS Cash Move, PARIS Sync Issue, PARIS Gift Card, PARIS Gift Card Entry, PARIS WhatsApp Message, PARIS Return Approval and POS Profile.
- It used `branch.has_permission_by_warehouse` for 6 more: Stock Ledger Entry, Bin, Stock Entry, Delivery Note, Sales Order and Stock Reconciliation.

These are the only differences on paris-off1:

| Doctype | paris-audit | paris-off1 |
|---|---|---|
| Sales Invoice | `branch.has_permission` | `[branch.has_permission, customer_guard.sales_invoice_permission]` (both apply) |
| Customer / Contact / Address | none (PARIS) | `customer_guard.*` (only deny). Frappe's own Contact / Address hook still applies, because hooks from different apps are merged |
| Payment Entry | none | `branch.payment_entry_permission` + `q_payment_entry` (new, only deny) |

No other branch hook was replaced or dropped. Every `permission_query_conditions` entry of paris-audit is unchanged. Sales Invoice keeps `q_sales_invoice`, which ANDs the branch condition with the D-098 condition.

## Probe set-up (rx44)
- BR1 has profile P1 with cashier B1 (open shift) and manager M1 (control). BR2 has profile P2 with manager M2 (the attacker, open shift).
- B1 looks Bravo up and sells to him. M2 makes his own BR2 sale.
- One BR1 document of each doctype is written to its table, so that only its branch field matters. That gives a non-POS Sales Invoice, a POS Invoice, a POS Closing Entry, a Cash Move, a Sync Issue, a Gift Card plus its Issue entry, a WhatsApp Message, a Return Approval, a Stock Entry, a Delivery Note, a Sales Order, a Stock Reconciliation, a Bin and a Stock Ledger Entry.
- The real POS Opening Entry and the POS Profile P1 are used as they are, and the Payment Entry is made from the BR1 sale (ERPNext `get_payment_entry`).

### Results (M2, manager of BR2, against BR1 documents)
| Check | Result |
|---|---|
| `frappe.has_permission(read)` on each of the 19 documents | refused for every one |
| `print` on Sales Invoice (POS and non-POS), POS Invoice, Payment Entry, Delivery Note and Sales Order | refused |
| `frappe.client.get` on each document | PermissionError for every one |
| HTTP `GET /api/resource/<dt>/<name>` | **403** for every one of the 19 |
| HTTP `frappe.desk.form.load.getdoc` | **403** for every one of the 19 |
| HTTP `GET /api/resource/<dt>` list | the BR1 document is never in it (200 with his own rows, or 403 where his role has no list) |
| HTTP `/printview` (Sales Invoice POS and non-POS, POS Invoice, Payment Entry, Delivery Note, Sales Order) | 403 |
| HTTP `get_html_and_style` on the sale | 403 |
| HTTP `frappe.client.get_value` by name | 200, nothing returned |
| HTTP `reportview.get` | 200, the BR1 sale is not in it |
| HTTP `find_invoice_for_return(P2, invoice=<BR1 sale>)` | 200, nothing returned |
| BR1 cashier B1 opening M2's BR2 sale over HTTP | 403 |
| **Controls** | M1 reads the BR1 sale and P1 (in-process True; HTTP 200 with the document). M2 reads his own BR2 sale (True) |

The R4_final checks rx43 B1, B2 and B_H1–B_H4 are green **without any edit to them**: rx43 is byte-identical to `6a79f18`.

## D-098 cashier rules (re-run, same CI run 48925059696)
All of these PASS, and none of the files changed after their review:
- rx43 for cashier A, who has his own open shift on the same branch: list, document, partial phone, find by date / wildcard / partial phone, masked mobile on a full-number lookup, export, print, report builder, group-by, search_link, global search, validate_link, linked docs, Payment Entry, Loyalty Point Entry, GL / Payment Ledger Entry, Version, WhatsApp, Address, Communication, Dynamic Link and Contact Phone.
- x43 17/17 and r4r2 I1–I4 / I_H1 / I_H2.
- rx43 F1 (N10) is green: the cashier can now sell to a looked-up customer who has an Address.
- The new cashier Address read is limited to customers he may read (rx43 `L_Address`, `H_Address`, and the Dynamic Link of Address all PASS).

## Findings
### N12 (minor, from reading the code, not run): an Address shared by several customers
`customer_guard.address_has_permission` allows the whole Address when **any** of its Customer links is readable by the cashier (`linked & readable`). So when the cashier has looked up Bravo, and Bravo's Address is also linked to Customer X, the document he opens lists X's id and name in `links`. That is a name, not a mobile, and only for a shared address.

`payment_entry_permission` applies the stricter rule: **all** links must be allowed. Suggestion: use "all Customer links readable" here as well, or strip the other links. Add a runtime check.

### N13 (minor, test quality): one X4_4 check proves nothing
`x4_4` `D98_cashier_reads_sale_of_his_own_shift_outside_api_follows_d098` passes whenever the call does not raise, whatever it returns. It is not an attack check, so nothing is weakened. It should assert the expected value.

### Notes (no action)
- `payment_entry_permission` refuses a branch user any Payment Entry without references or with a non-POS reference, including an advance. This is stricter than before and errs on the safe side. Branch managers who need advances will need an owner decision.
- In paris-features, the first line that a console block prints (e.g. `00_fixture_sales`) is not echoed in the CI log, because the console prompt sits in front of it. A FAIL on that line is still counted, because `grep -c "=FAIL"` is not anchored to the start of the line. No probe result was lost.
- The loyalty guard (a monkey-patch that wraps an ERPNext function) is unchanged from R4_final. Re-check it on every ERPNext upgrade.

## Status of earlier findings
| Finding | Status at `798eccf` |
|---|---|
| R4_final N9 (branch hook replaced) | **Fixed**: rx43 B1/B2/B_H1–B_H3 PASS unedited; rx44 covers all 17 branch-guarded doctypes plus Payment Entry and a non-POS invoice |
| R4_final N10 (sale to a customer with an Address) | **Fixed**: rx43 F1 PASS. The Address read stays limited (see N12) |
| R4_final N11 (lookup by invoice number has no log or rate limit) | Still open: **owner decision** |
| R4 F1–F7, R4r1 N1–N3, R4r2 N4–N8, K5 | Hold (all suites green) |
| D-097 (F8 per-person lookup capability; the till-user rule as a capability) | Still with Michael |

Old-test changes in X4_4: none. `rx4_3`, `r4*`, `off1`, `x4_1`, `x4_3` and `x4r1_2` are untouched since their last review. No attack expectation was weakened.

## Left
1. Owner (Michael): N11, and the D-097 capability items.
2. One minor fix task (D-093): N12 and N13, then a Sonnet re-check at the end of phase 1.
3. Before OFF-1 is merged into paris-lab, the full paris-audit regression runs for the batch (D-093).
