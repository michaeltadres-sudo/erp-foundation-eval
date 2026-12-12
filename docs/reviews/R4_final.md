# R4 final: independent review of OFF-1 after X4_3 (D-072), checked against owner decision D-098

Reviewer: RX4_3 queue agent (Opus), 12 Dec 2026. Branch `paris-off1`. The product code I reviewed is at `a5ac819` (X4_3: `7544f71`, `8596c8a`, `551f01c`, `a5ac819`).
I changed no product code. My only evidence is a test-only probe, `tests/paris/rx4_3_runtime_attacks.py` (commits `f835c61` … `6a79f18`). CI finds it by name (D-092).
Each change to my probe fixed the probe's own fixture and records its reason in the commit message. No check was weakened.
I read the owner decisions on main from D-088 to D-099. D-098 (OFF-1, option A) and D-097 apply to this review.

## Verdict: **FAIL** (D-093: a security / data-leak defect)

X4_3 does what D-098 asks for cashiers. Every cashier route I tried is now closed, over HTTP and in-process: my R4r2 attacks I1–I4, I_H1 and I_H2, and the new routes (export, print formats, report builder, linked Payment Entries, Contact / Address / Dynamic Link).
But the same change **broke branch separation (D-025 #2) for Sales Invoices**. `hooks.py:158` *replaces* the branch hook `paris_erp.branch.has_permission` for Sales Invoice with `customer_guard.sales_invoice_permission`.
That hook returns `True` for anyone who is not a pure till user. So a **branch manager of another branch** (PARIS Cashier + PARIS Branch Manager, the documented manager set-up) can now open, read and print any Sales Invoice of any branch by its number.
The document he gets includes the customer and the mobile. I proved this at runtime over HTTP (N9 below).
Invoice numbers run in sequence (`ACC-SINV-2026-00009`), so he can read every sale of the chain one by one. Branch isolation is one of the fixed owner guards of D-097, so this is a FAIL.

## Evidence (CI)

| Run | Commit | Result |
|---|---|---|
| paris-features 48908477064 | `551f01c` (X4_3 code) | **success**: unit 127 passed; off1 23/23, r4 11/11, r4r1 16/16 (K5 now PASS), r4r2 9/9, x4_1 17/17 (HTTP section runs: N4 fixed), x4_3 17/17, x4r1_2 20/20 (C6 PASS) |
| paris-erp 48909615033 / paris-pos-api 48909617571 | `a5ac819` | **success** (static ruff green, integration green: N7 fixed) |
| paris-features 48914754968 | `6a79f18` (= `a5ac819` code + my probe) | all suites of the developer and of earlier reviews PASS; **rx43: 56 of 62 PASS, 6 FAIL** (B1, B2, B_H1, B_H2, B_H3, F1; below) |

`a5ac819` changed only docs, so paris-features did not run on it. My probe commits change only tests. The product code under test is the same in all of these runs.
CI at the head of the branch is red only because of my probe's FAIL lines. That is intended: they are the evidence.

### Probe set-up
BR1 has two tills. Cashier B2 on P1 looks up Bravo and Charlie and sells to them. Cashier A on P1A has **his own open shift on the same branch** and his own walk-in sale. A never looked up Bravo or Charlie.
That is stronger than R4r2, where A had no shift at all. M2 is the branch manager of BR2 (PARIS Cashier + PARIS Branch Manager) and has his own open shift.
Bravo also has an Address, and a draft Payment Entry is made for him.

### Cashier A (D-098 routes): all closed
```
A00 control: his own shift's sale is listed (rows=1)                 PASS
I1  get_list with phone/contact fields: only his own sale              PASS   I_H1 HTTP /api/resource list         PASS
I2  find_invoice_for_return by date: refused                           PASS   I_H2 HTTP by date: 417               PASS
I3  frappe.client.get of B2's sale: PermissionError                     PASS   H_document 403, H_desk_getdoc 403    PASS
I4  partial phone like '0102%': 0 rows; get_count by partial phone: 0   PASS   report view count: 403 BLIND_COUNT   PASS
A02 find by FULL number: customer null, mobile 0102****945 (masked)    PASS   HTTP same                            PASS
A04 number '%' / HTTP number '["like","%"]': nothing                    PASS
A05/A06 find by partial phone / exact phone not looked up: refused     PASS
export_query 403, group_by_count 403, report builder (reportview.get) no mobile, search_link no mobile               PASS
printview 403, get_html_and_style 403, validate_link 417, linked_with.get of the sale 403 / of the customer 403      PASS
global search (in-process and HTTP) by mobile, name, invoice number: nothing                                        PASS
Payment Entry / Loyalty Point Entry / GL Entry / Payment Ledger Entry / Version / PARIS WhatsApp Message: refused    PASS
Address / Communication lists, Dynamic Link (Address, Contact), Contact Phone, Contact partial mobile: no Bravo/Charlie data   PASS
```

### Branch manager of BR2 (D-025 #2): open
```
B0   list of Sales Invoices (in-process, HTTP): no BR1 sale                                   PASS (permission_query_conditions still scopes lists)
B1   frappe.client.get(Sales Invoice, <BR1 sale>)  -> ok (document returned)                  FAIL
B2   frappe.has_permission(Sales Invoice, print, <BR1 sale>, M2) -> True                       FAIL
B_H1 GET /api/resource/Sales Invoice/<BR1 sale>   -> HTTP 200, customer data in the body        FAIL
B_H2 GET frappe.desk.form.load.getdoc             -> HTTP 200                                   FAIL
B_H3 GET /printview?doctype=Sales Invoice&name=…  -> HTTP 200, customer data on the page         FAIL
B3   find_invoice_for_return(P2, invoice=<BR1 sale>): nothing (the method filters by branch)    PASS
B_H4 validate_link: 417                                                                          PASS
```

## Findings

### N9: FAIL (security / data leak, proven over HTTP). The Sales Invoice has_permission hook no longer enforces branch separation
- `hooks.py:131` sets `has_permission["Sales Invoice"] = "paris_erp.branch.has_permission"`. **`hooks.py:158` overwrites the same key** with `customer_guard.sales_invoice_permission`. Both are in the same dict, so only the second one is registered.
- `sales_invoice_permission` returns `True` whenever `not is_till_user(user)`. A branch manager is not a till user (`MANAGER_ROLES`), and neither is any other branch-restricted role with Sales Invoice access. It also returns `True` for every ptype other than read/select/print/email, for till users too.
- `branch.py`'s docstring says this hook is the **only** document-level branch guard for Sales Invoice: on purpose, there are no User Permissions on Sales Invoice (`UP_DOCTYPES`).
  With the hook gone, a branch user opens a document of another branch, and also a Sales Invoice with no POS Profile (head office / wholesale invoices). The old rule "a document without a branch is not readable by a branch-restricted user" is lost too.
- Lists are still scoped (`q_sales_invoice`), and the write paths are still covered by `pos_guard` for POS documents. Opening a document by name, desk form, REST and print are open.
- Fix (no ERPNext core change): register both hooks, so that each one can deny, e.g.
  `has_permission["Sales Invoice"] = ["paris_erp.branch.has_permission", "paris_erp.customer_guard.sales_invoice_permission"]`
  (Frappe evaluates every listed hook), or call `branch.has_permission` first inside `sales_invoice_permission`.
  Keep the branch grant for approved cross-branch returns (`_granted`). `rx4_3` B1, B2 and B_H1–B_H3 must turn green **without editing those checks**. A non-POS Sales Invoice read check by a branch user is worth adding.
- Note: the X4_3 suite had no check for a user of another branch. That is how the regression got through with all suites green.

### N10: correctness (functional, runtime-proven; probably older than X4_3). A cashier cannot sell to a looked-up customer who has an Address
`rx4_3` F1: B2 looked Bravo up and Bravo has an Address. The sale is refused with `PermissionError` (empty message), both by phone and by id. Charlie has no Address, and the sale to him goes through both by phone and by id.
The most likely cause: ERPNext fills `customer_address` / address display while the sale is built, under the cashier's own permissions. PARIS Cashier has no Address permission (`install.py` CASHIER_PERMS), and the hook refuses.
I did not run this on the base, so I cannot say whether X4_3 caused it. X4_3 did not touch Address. This is not a leak, but at the till it blocks any customer with an address on file (likely for wholesale and credit customers).
Fix: give the cashier API's server-side read of the looked-up customer's address the same scope as Contact (walk-in / looked-up / self-created), or do not fetch the address on POS sales. Add a sale-with-address check.

### N11: minor / owner note. Lookup by invoice number is neither logged nor rate-limited
D-098 lets a cashier start a return from the full invoice number. Invoice numbers run in sequence, and `find_invoice_for_return(invoice=…)` has no log and no rate limit (unlike `customer_lookup`, D-090).
So a cashier can step through every sale of his branch and get for each one the amount, the lines, `paris_customer_name` (when typed at the sale) and the **masked** mobile (first 4 and last 3 digits).
This matches D-098 to the letter (the mobile is masked), so it is not a FAIL. Suggestion: log it and rate-limit it like the customer lookup, and hide `customer_name` for a customer the cashier did not look up. Michael decides.

### Notes (no action)
- The has_permission hook for till users returns `True` for write/submit/cancel/create. For POS documents, `pos_guard` still refuses those outside the cashier API. Fixing N9 also restores the branch check on these ptypes.
- I_H1 / report builder return HTTP 200 with the cashier's own shift sale only. That is correct (D-098 "beyond what his own open shift needs").
- The loyalty guard wraps an ERPNext function at import time (monkey-patch, no file changed). It only denies. K5 is now PASS. Acceptable. Keep an eye on it when ERPNext is upgraded.

## Status of earlier findings
| Finding | Status at `a5ac819` |
|---|---|
| R4r2 N5 (Sales Invoice list / REST / document / partial phone / find by date) | **Fixed** for the cashier: r4r2 I1–I4, I_H1, I_H2 PASS (only the probe's own T1/T2 keyword was changed, reason recorded). Re-proved here with the prober holding his own open shift |
| N6 `customer_lookup` → `CG.grant` | **Fixed**: x4r1_2 C6 PASS |
| N4 X41 HTTP section | **Fixed**: `prof.flags.ignore_mandatory`, plus the open shift handed to cashier 2 in the fixture (reason recorded). X41_H1/H2 run and PASS |
| N7 ruff | **Fixed**: static green on paris-erp and paris-pos-api |
| N8 status claims | Fixed: AGENT_STATUS cites the green run ids |
| K5 | Now PASS (in-process guard) |
| R4 F1–F7, R4r1 N1–N3 | Hold (off1, r4, r4r1 and x4r1_2 all green) |
| F8 / D-097 per-person lookup capability | Still an open owner item |

Old-test changes in X4_3, all with a recorded reason:
- `pos_api_test.py` P16: by-date search is now expected to be refused. This follows D-098 and does not weaken an attack test.
- `r4r2` T1/T2: `parent=`. My own probe error.
- `x4_1`: fixture fixes.
- `x4r1_2`: unused import removed.

No attack expectation was weakened.

## Required
1. **N9 (FAIL):** restore the branch has_permission check for Sales Invoice, so that both hooks apply. `rx4_3` B1, B2 and B_H1–B_H3 green without editing them.
   Add an X4_3-style check for a user of another branch and for a non-POS Sales Invoice.
2. N10: a looked-up customer with an Address must be sellable at the till without opening Address to the cashier. Turn `rx4_3` F1 green.
3. N11: owner question (log / rate-limit the lookup by invoice number; hide the name of a customer not looked up).
4. D-097 items stay with Michael (F8 lookup capability; the till-user rule as a capability).

This is the review after the last fix round that D-093 allows, so the FAIL goes to Michael. N9 is a small fix (one hook line), and it needs a re-check.
