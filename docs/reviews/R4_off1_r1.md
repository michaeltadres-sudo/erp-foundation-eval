# R4 round 1 — Independent re-review of OFF-1 (D-072), branch `paris-off1`

Reviewer: R4r1 queue agent (Opus), 11 Dec 2026. Reviewed fix commit: `3b6d325` (X4_1, OFF-1 round 2), against `docs/reviews/R4_off1.md`.
I changed no product code. I added one test file as evidence: `tests/paris/r4r1_runtime_attacks.py` (commit `0febfd9`). CI picks it up by name (D-092).
Owner decisions read on main: D-088 to D-098. There are no rows after D-098.

## Verdict: **FAIL** (D-093: data leak)

The round-2 fix closes every route R4 named. Customer list, reportview, link search, `/api/resource/Customer`, the document read and the
`submit_invoice` oracle are all closed, and their tests run green. But a cashier can still list **every customer's mobile number together with the customer id** through
the **Contact** doctype. That is the same OFF-1 bulk exposure through another standard route. I proved it at runtime over real HTTP (K_H1). D-090 says "no
listing/browsing of customers … OFF-1 bulk exposure stays fixed", so under D-093 the verdict is FAIL. Two smaller items also remain open: one old money test is still red (P49), and the offline sync path
answers differently for a missing customer and an existing one.

## Evidence (CI)

| Run | Commit | Result |
|---|---|---|
| paris-features 48877155253 | `3b6d325` (fix) | unit PASS; `off1_runtime_attacks` 23/23 PASS; `r4_runtime_attacks` 11/11 PASS (file unchanged since R4, `git diff 2ca8662 3b6d325` empty); `x4_1_runtime_attacks` 15/15 PASS, **but its HTTP section did not run** (`INFO x41 HTTP section not run: MandatoryError`) |
| paris-pos-api 48878238589 | `3b6d325` | static (ruff) PASS; P21, P22, P35, P37, P46, P50 PASS; **P49 FAIL** `expected=(0, 0) actual=('CUSTOMER_NOT_SELECTED', 0)` |
| paris-erp 48878234089 | `3b6d325` | success |
| paris-features 48880669934 (dispatched by R4r1) | `0febfd9` (= fix + R4r1 probe) | off1 / r4 / x4_1 PASS; **`r4r1_runtime_attacks=FAIL checks=16 failed=5`** (below) |

R4r1 probe lines (PASS = the route gives nothing):
```
K1_contact_list_gives_no_customer_mobile=FAIL            ok rows=17 other_customer_mobile_listed=True
K2_contact_list_gives_no_customer_to_mobile_map=FAIL     ok rows=7 pair_listed=True
K3_partial_mobile_contact_search_finds_nobody=PASS
K4_get_party_details_gives_no_mobile...=PASS             refused:PermissionError
K5_get_loyalty_details_gives_no_points...=FAIL           ok points=900.0   (in-process only; HTTP K_H4 = 403, see note)
K6_get_value_by_mobile_filter_finds_nobody=PASS
S1/S3 sync_offline of a customer not looked up=PASS      status=review code=ERROR (not created)
S5_sync_offline_no_existence_oracle=FAIL                 missing=(review,BAD_PAYLOAD) existing=(review,ERROR)
S6_nothing_was_sold_to_the_customer_not_looked_up=PASS
K_H1_api_resource_contact_lists_no_customer_mobile=FAIL  HTTP 200 other_customer_mobile_listed=True
K_H2 / K_H3 / K_H4 / S_H1 = PASS (HTTP 200 no match / 403 / 403 / review)
```

## Questions asked by the task

1. **Was the leak proven by a real test?** Yes. `audit_pos` G07 proved the original bootstrap leak at runtime on the base (run 48461556096, see R4). The
   round-1 leaks F1–F4 were proven red by `r4_runtime_attacks.py` (run 48874987756, 8 FAIL), and the same unchanged file is now 11/11 PASS. The status file now
   states this correctly.
2. **Is the fix complete (no other path returns the data)?** **No.** The Contact list returns it (N1).
3. **Does the cashier screen still work?** Yes for the main path. Bootstrap serves items, profile and payment modes (A4). Lookup → select → balance and loyalty work (C9, X41_08).
   A sale and a redemption check after the lookup work (X41_09/10). A new customer created in a sale works and stays readable (X41_11/12). The walk-in customer stays readable (X41_13).
   P21/P22/P35/P37/P46/P50 are green again. U14 clicks "find". I did not see its UI run result on this branch (not in paris-features or paris-pos-api).
   There is one behaviour change, recorded under N3: a customer with no mobile can no longer be chosen at the till.
4. **Are the tests real?** Yes. The x4_1 tests call the real whitelisted functions on a real ERPNext 16.60.0 site, as the cashier. The test
   helper change in `pos_api_test.py` (`lookup_first`) does what the screen does and keeps every expectation. P35's changed expectation has a recorded reason and is
   not weaker: it now also asserts that bootstrap holds 0 customers. Gap: the HTTP part of x4_1 (X41_H1/H2) never ran (N4).

## Round-1 findings (R4_off1.md): status

| R4 finding | Status | Evidence |
|---|---|---|
| F1 customer list with mobiles (list, reportview, /api/resource) | **Fixed** for the Customer doctype (`customer_guard.query_conditions` → `1=0` for a till user) | R4_01, R4_02, R4_H1 PASS; X41_14 PASS; admin still lists (X41_15). **Same data still open through Contact: N1** |
| F2 partial-mobile search | **Fixed** (Customer and Contact search_link find nobody) | R4_03, R4_H3, K3, K_H2 PASS |
| F3 credit limit by document read | **Fixed** (`has_permission` → only walk-in, looked-up, or self-created) | R4_04, R4_H2 (403) PASS |
| F4 submit_invoice oracle | **Fixed online** (`CUSTOMER_NOT_SELECTED` for id and phone match; missing and existing answer alike; refusal text has no figures) | X41_01–07 PASS. HTTP test did not run (N4). Offline sync still differs (N2) |
| F5 old money tests red | **Mostly fixed**: P21, P22, P35, P37, P46, P50 green with a lookup step and a recorded reason; U14 updated | paris-pos-api 48878238589. **P49 still red and not listed (N3)** |
| F6 ruff | **Fixed** | static PASS |
| F7 wording; loyalty_balance existence oracle | **Fixed** (honest PASS details; status text corrected; `_require_selected` before `exists` in loyalty_balance and customer_balance) | X41_05/06 PASS |
| F8 D-097 per-person lookup capability | **Open, owner item** (still flagged in AGENT_STATUS; correct to put it to Michael) | — |

## New findings

### N1 — FAIL (data leak, runtime-proven over HTTP) — every customer's mobile and customer id are listable through Contact
`install.py:88` gives PARIS Cashier `Contact: read, create, write, select`. `customer_guard` scopes only the Customer doctype. Frappe's own Contact query
condition only restricts Link fields to Customer, and Contact links through the `links` (Dynamic Link) child table, so nothing scopes it.
ERPNext keeps a Contact with `mobile_no` for customers (the site's 10 dataset customers and the fixture customer have one).
- `K1` `frappe.client.get_list("Contact", fields=[name, mobile_no, phone], limit_page_length=0)` as the cashier → ok, 17 rows, including the mobile of a customer
  he never looked up.
- `K2` the same with `` `tabDynamic Link`.link_name `` and a filter on `link_doctype = Customer` → 7 rows that map **customer id → mobile**.
- `K_H1` `GET /api/resource/Contact?fields=["name","mobile_no","phone"]&limit_page_length=0` (real HTTP session of the cashier) → HTTP 200 with the mobile.

This is the OFF-1 bulk exposure (name + mobile of every customer) through another URL. It also lets a cashier skip the logged, rate-limited lookup: the
customer id from K2 plus the mobile is all `customer_lookup` needs. Fix idea, with no ERPNext core change: give Contact the same treatment as Customer for a till user
(a `permission_query_conditions` + `has_permission` hook that allows only contacts linked to the walk-in, a looked-up customer, or one he created), or remove the cashier's
Contact read if the screen does not use it (check `_resolve_customer` / ERPNext's contact creation on Customer insert; `create` is needed). Add a runtime test
that lists Contact over HTTP and by `Dynamic Link`. Also check Address (the cashier role holds no Address permission today).

### N2 — minor (logged item for the fix) — offline sync answers differently for a missing and an existing customer
`_build_and_submit` (`pos.py` ~682–685) lets a not-looked-up customer through when `from_sync`, and answers `BAD_PAYLOAD` "customer does not exist" for a missing
id. In the probe, the existing customer ended as `review` / `ERROR`, with no invoice and nothing sold (S1, S3, S6 PASS). The missing one ended as `review` / `BAD_PAYLOAD` (S5 FAIL).
This is an unlogged existence oracle for customer ids. It is minor because ids are only names. I could not see the cause of the `ERROR` for the existing customer (it is in the PARIS
Sync Issue row), so I have **not** proven whether a correct offline sale to a not-looked-up customer is posted, or what that invoice would show to the cashier (for a
credit sale `paris_customer_phone` is filled from the Customer's `paris_mobile`, `pos.py` ~754). The developer should test that path (a valid offline sale by id and by
phone for a customer not looked up). Either refuse it to review without customer data, or make sure the cashier can read nothing more from the resulting
invoice than what he typed. The missing and existing answers must also be the same.

### N3 — test coverage of a money rule — P49 red, not listed, no reason recorded
`pos_api_test.py:1128` P49 (owner decision 4: no points without name + phone) sells to `LOYAL_NO_PHONE_ID`. That customer has no `paris_mobile`, so `lookup_first`
cannot look it up, and the sale is now refused `CUSTOMER_NOT_SELECTED`. paris-pos-api is red on the fix commit. `AGENT_STATUS.md` says the six named tests were fixed and
does not mention P49. This is also a real behaviour change: a customer with no mobile can no longer be selected at the till at all, only as walk-in. That follows
D-090 (selection by exact mobile only), but it should be stated. P49 must be updated with a recorded reason, without weakening the rule. For example, assert that the
no-phone customer cannot be chosen, and keep the walk-in half. The developer could also move the "no phone → no points" proof to a path that still exists
(a manager-side or fixture-side sale).

### N4 — minor (test) — the X41 HTTP attack tests never ran
`x4_1_runtime_attacks.py` creates a second cashier for the HTTP probe. That fails (`MandatoryError`), and the section only prints INFO, so X41_H1/H2 have no
result. R4 required item 3 ("add attack tests for F4 over HTTP") is therefore not met by the developer's test. My S_H1 (sync over HTTP) and R4_H1–H3 cover part of it.
Fix the fixture: use the first cashier with a fresh customer, or fill the missing mandatory field. A probe that cannot run should not pass silently. Print it as a FAIL or a clear SKIP line.

### Note — K5 is not a route
`get_loyalty_details` returns another customer's points when it is called **in-process** as the cashier (K5). The same call over HTTP is refused, 403 (K_H4). The guard
sits at the HTTP layer (as for `get_balance_on` in R4), so no user can reach it today. Recorded as a FAIL line in the probe by design: an in-process leak is
only harmless while no whitelisted PARIS method passes a customer id into it. No action needed unless such a caller is added.

### Note — D-097
`customer_guard.is_till_user` is a fixed role rule (PARIS Cashier, not manager/owner/chain-wide). Under D-097 it is a guard that protects customer data. It could be modelled as a
capability (e.g. `POS-CUSTOMER-BROWSE`, default = block for cashiers) once the grant store exists. Flag it to Michael together with F8. Do not decide it in code.

## What is good (keep)
- `customer_guard.py` is small and only ever denies. Create stays open, the grant is per user and per customer with an 8 h TTL, and walk-in plus self-created customers stay readable.
- Online `submit_invoice` now requires the lookup for both the id and the phone-match routes. Missing and not-looked-up customers get one answer. The refusal texts carry no figures
  of a customer the cashier has not looked up.
- `loyalty_balance` / `customer_balance` check the selection before existence.
- No attack test was weakened. `r4_runtime_attacks.py` is unchanged and green. Each old-test change records its reason.

## Required before re-review (round 2 of D-093: the last round, then escalation to Michael)
1. Close N1: a till user lists and reads no Contact of a customer he has not looked up (list, reportview, /api/resource, Dynamic Link fields). Keep the
   new-customer path working. Turn `r4r1_runtime_attacks.py` K1/K2/K_H1 green **without editing those checks**. K5 may stay an in-process FAIL only if the
   developer records why. A cleaner fix: K5 PASS by refusing the call in-process too, or a reasoned change of that one check to HTTP-only, reviewed by the next reviewer.
2. N2: one answer for missing / existing on the sync path, and a test for a valid offline sale to a not-looked-up customer (by id and by phone).
3. N3: update P49 with a reason, and make paris-pos-api green.
4. N4: make the X41 HTTP section run.
5. Update AGENT_STATUS (P49, Contact, D-097 note).
