# R4 round 2: independent re-review of OFF-1 (D-072), branch `paris-off1`

Reviewer: R4r1r2 queue agent (Opus), 11 Dec 2026. Reviewed fix commit: `e5d7caf` (X4r1_2, OFF-1 round 3). I checked it against `docs/reviews/R4_off1.md` (R4) and
`docs/reviews/R4_off1_r1.md` (R4r1).
I changed no product code. My evidence is one test-only probe, `tests/paris/r4r2_runtime_attacks.py` (commits `3cd724c`, then a fixture fix in the next commit). CI finds it by name (D-092).
I read the owner decisions on main from D-088 to D-098. There are no rows after D-098.

## Verdict: **FAIL** (D-093: data leak; this is the last review round, so it goes to Michael)

The round-3 fix closes the Contact leak (R4r1 N1) and the sync existence oracle (N2), and P49 is green (N3). But a cashier can still list the
**mobile numbers and customer ids of customers he never looked up** through the branch's **Sales Invoices**. He gets them from the list, from REST, from the document, from a
**partial-phone search** (`like '0102%'`), and from the PARIS method `find_invoice_for_return` by date. I proved this at runtime over real HTTP (I1–I4, I_H1, I_H2).
This is the same OFF-1 exposure (customer + mobile in bulk, with no logged, rate-limited lookup) through another route. The partial search is the same class of finding as R4 F2, which was a FAIL.
Two items of the fix are also not done: the developer's own check C6 is red (a looked-up customer's contact is unreadable), and N4 is still not fixed (X41 HTTP section: TypeError).
The static (ruff) job is red on paris-pos-api and paris-erp.

## Evidence (CI)

| Run | Commit | Result |
|---|---|---|
| paris-pos-api 48882462271 | `e5d7caf` (fix) | integration: **P01–P50 all PASS (P49 PASS)**; **static FAIL**: ruff F401 `tests/paris/x4r1_2_runtime_attacks.py:9` `add_days` unused |
| paris-erp 48882458223 | `e5d7caf` | integration success; **static FAIL** (same ruff error) |
| paris-features 48884184376 | `e5d7caf` | cancelled (superseded by my dispatch on the probe commit) |
| paris-features 48884763894 | `3cd724c` (= fix + my probe) | unit PASS; off1 23/23; r4 11/11; **r4r1 15/16** (K5 only); **x4_1 15/16** (`X41_H0_http_section=FAIL did not run: TypeError Document._save() got an unexpected keyword argument 'ignore_mandatory'`); **x4r1_2 19/20** (`C6_contact_of_a_looked_up_customer_is_readable=FAIL`); r4r2 fixture error (mine: one open shift per profile) |
| paris-features 48885888157 | probe fixture fixed | same as above; **r4r2 8 of 9 FAIL** (below) |

R4r2 probe (PASS = the route gives nothing). Cashier B2 looks up Bravo and Charlie and sells to them on the till they share. Cashier A never looked them up, and he probes:
```
I1_sales_invoice_list_gives_no_mobile_of_a_customer_not_looked_up=FAIL               ok rows=2  (frappe.client.get_list, fields customer, paris_customer_phone, contact_mobile, contact_display)
I2_find_invoice_for_return_by_date_gives_no_mobile_of_a_customer_not_looked_up=FAIL  ok invoices=2  (paris_erp.api.pos.find_invoice_for_return, date=today)
I3_sales_invoice_document_gives_no_mobile_of_a_customer_not_looked_up=FAIL          ok  (frappe.client.get)
I4_partial_phone_search_over_sales_invoices_finds_nobody=FAIL                        ok rows=1  (paris_customer_phone like '0102%')
I_H1_http_sales_invoice_list_gives_no_mobile=FAIL                                    HTTP 200  (/api/resource/Sales Invoice)
I_H2_http_find_invoice_for_return_by_date_gives_no_mobile=FAIL                       HTTP 200
T_H1_http_contact_phone_child_list_gives_no_mobile=PASS                              HTTP 200, no mobile
T1 / T2 (Contact Phone / Dynamic Link child lists in-process)=FAIL error:TypeError     my probe's error (wrong keyword for frappe.client.get_list); inconclusive, not a finding. HTTP T_H1 is closed
```
(The probe's `00_fixture` and INFO lines did not show in the console output of that run. The eight route checks ran after B2's two sales, and I1 counts 2 rows.)

## Questions asked by the task

1. **Was the leak proven by a real test?** Yes. The original bootstrap leak was proven by `audit_pos` G07 (base run 48461556096). R4 F1–F4 were proven by `r4_runtime_attacks.py`
   (red in run 48874987756, now 11/11 PASS, file unchanged). R4r1 N1 was proven by `r4r1` K1/K2/K_H1 (red in 48880669934, now PASS, file unchanged since `0febfd9`).
2. **Is the fix complete (no other path returns the data)?** **No.** Sales Invoice routes return it (N5 below).
3. **Does the cashier screen still work?** Yes for the main path. Lookup, sale, redemption, new customer, walk-in, offline sync after a lookup (S9/S10) and P01–P50 all pass.
   The screen does not read Contact, so C6 does not break the screen. It does break the rule that the fix itself documents (N6).
   There is a behaviour change for Michael: an offline sale synced after the 8 h lookup grant has expired, or a sale to a customer with no mobile, now goes to review or is refused (it is recorded in AGENT_STATUS).
4. **Are the tests real?** Yes. They call the real whitelisted functions on a real ERPNext 16.60.0 site as the cashier, plus HTTP. No attack test was weakened: `off1_`, `r4_` and `r4r1_` files are unchanged.
   P49 changed with a recorded reason. Its comment says it asserts "0 point entries for him", but the check asserts only the refusal (a refused sale has no invoice, so this is a wording nit).

## R4 findings (R4_off1.md): status

| R4 | Status at `e5d7caf` |
|---|---|
| F1 customer list with mobiles | Fixed for Customer (R4_01/02/H1 PASS) and Contact (K1/K2/K_H1, C1/C2/CH1 PASS). **Same data still listable through Sales Invoice: N5** |
| F2 partial-mobile search | Fixed for Customer/Contact (R4_03/H3, K3/K_H2 PASS). **Still possible on Sales Invoice `paris_customer_phone`: N5 (I4)** |
| F3 credit limit by document read | Fixed (R4_04, R4_H2 403) |
| F4 submit_invoice oracle | Fixed online and now on sync too (X41_01–07, S5 PASS in r4r1 and x4r12). X41 HTTP part still does not run (N4) |
| F5 old money tests red | **Fixed**: paris-pos-api integration P01–P50 all PASS, including P49 |
| F6 ruff | **Regressed**: static red on paris-pos-api and paris-erp (unused import in `x4r1_2_runtime_attacks.py`) |
| F7 wording / loyalty_balance oracle | Fixed |
| F8 D-097 per-person lookup capability | Open owner item. It is correctly flagged in AGENT_STATUS |

## R4r1 findings (R4_off1_r1.md): status

| R4r1 | Status at `e5d7caf` |
|---|---|
| N1 Contact leak | **Fixed** (`contact_query_conditions` + `contact_has_permission`). r4r1 K1, K2 and K_H1 are PASS with the checks unchanged, and x4r12 C1–C3c and CH1/CH2 are PASS. Walk-in (C4) and self-created (C8) contacts stay readable. **But the looked-up customer's contact is not readable (C6 FAIL): N6** |
| N2 sync existence oracle | **Fixed**: missing and existing both give `review / CUSTOMER_NOT_SELECTED` (r4r1 S5, x4r12 S5). A not-looked-up customer is never sold to by id, by phone, or on credit (S1/S3/S7/S8/S6). After a lookup the offline sale is posted (S9/S10) |
| N3 P49 | **Fixed**: PASS, reason recorded (wording nit above) |
| N4 X41 HTTP section | **Not fixed.** `prof.save(ignore_permissions=True, ignore_mandatory=True)` raises TypeError (`Document.save` has no such argument; set `prof.flags.ignore_mandatory = True`). It now prints a FAIL line instead of a silent INFO, which is correct, so X41_H1/H2 still have no result |
| K5 note | Unchanged, with a recorded reason (ERPNext whitelisted function, HTTP 403 K_H4; no PARIS caller). Accepted: in-process only, not a route |
| D-097 note | Flagged to Michael in AGENT_STATUS. Correct |

## New findings

### N5: FAIL (data leak, runtime-proven over HTTP). Customer mobiles are listable and searchable through the branch's Sales Invoices
PARIS Cashier holds `Sales Invoice: read`. `branch.q_sales_invoice` scopes it to the user's branch profiles, but not to his own sales or to the customers he looked up.
Each sale stores `customer`, `paris_customer_phone` (set whenever a phone is given, `pos.py` ~724/758). ERPNext may also fill `contact_mobile` / `contact_display` (I did not separate which field leaked for the sale by id; I4 proves `paris_customer_phone`).
So any cashier of the branch can:
- list every sale of the branch with customer id + mobile (`/api/resource/Sales Invoice`, `frappe.client.get_list`, `limit_page_length=0`): I1, I_H1;
- search by partial mobile (`paris_customer_phone like '0102%'`): I4. This is R4 F2 again, on another doctype;
- open any sale of the branch: I3;
- get all of a day's sales with customer, name and phone from the PARIS method `find_invoice_for_return(pos_profile, date=…)` (`pos.py` ~860–889): I2, I_H2.

This bypasses the logged, rate-limited exact-mobile lookup (D-090). Cashier A reads mobiles that cashier B looked up. A chain's branch history adds up to a large part of the customer base.
Under D-093 this is a data leak, so the verdict is FAIL.
Fix ideas (no ERPNext core change). Michael may need to decide how returns find a sale:
(a) a till user's Sales Invoice list and document read hide the customer phone and contact fields. For example, move `paris_customer_phone`, `contact_mobile`, `contact_display`,
`contact_email` and `customer_address` to a permission level the cashier role does not read (Property Setters, as D-033 did for Company). Also refuse `like`/partial filters on these fields;
(b) `find_invoice_for_return` returns customer name/phone only when the phone was given exactly in the query, or for a customer this user has looked up. Otherwise it returns the lines with the phone masked (`CL.mask_mobile`);
(c) optionally, a till user lists only his own shift's sales, and finds other sales only by an exact invoice number or an exact phone.
Add runtime tests over HTTP. `r4r2_runtime_attacks.py` I1–I4, I_H1 and I_H2 must turn green **without editing those checks**. The T1/T2 lines are my probe's own error and may be fixed (use `parent=` instead of `parent_doctype=`), with the change recorded.

### N6: correctness of the N1 fix (developer's own test red). A looked-up customer's contact is not readable
`customer_lookup` (`pos.py` ~483) sets the per-customer cache key directly (`frappe.cache.set(_selected_key(...))`) and does not call `customer_guard.grant`.
So the new per-user list that `contact_query_conditions` / `contact_has_permission` read (`granted_customers`) never gets the looked-up customer. The result is C6 FAIL.
It fails closed (no leak), and the screen does not read Contact today, but the documented rule is not what the code does, and CI is red.
Fix: call `CG.grant(c.name)` in `customer_lookup`.

### N7: minor. CI red on static
Ruff F401 in `tests/paris/x4r1_2_runtime_attacks.py:9` (`add_days`). R4 F6 required ruff to stay green.

### N8: minor. AGENT_STATUS claims
AGENT_STATUS says "N4: x4_1 HTTP section fixed". CI shows it is not (TypeError). Record the CI run when claiming a fix.

## What is good (keep)
- The Contact guard is small and only ever denies. It fails closed on a lost cache update, keeps create open, and covers the list, Dynamic Link join, filter, document and HTTP routes.
- The sync path now gives the same single answer, and nothing is sold to a customer who was not looked up. The refusal texts carry no figures.
- No attack test was weakened. Every old-test change has a recorded reason.

## Required (escalation to Michael: D-093 allows at most 2 re-review rounds)
1. N5: close the Sales Invoice routes (list, REST, document, partial filter, `find_invoice_for_return` by date) for customers this user has not looked up. If returns need a different lookup, Michael decides.
2. N6: `customer_lookup` → `CG.grant`. x4r12 C6 must turn green.
3. N4: `prof.flags.ignore_mandatory = True`. X41_H1/H2 must run and pass.
4. N7: ruff green.
5. The D-097 items stay with Michael (F8 lookup capability; till-user rule as a capability).
