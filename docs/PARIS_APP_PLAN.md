# Plan: the `paris_erp` app on ERPNext 16.60.0 / Frappe 16.60.2

Written by the architect agent on 28 Nov 2026 after Michael chose ERPNext as the foundation. Points marked **VERIFY** have not been checked against the ERPNext v16.60.0 source; task T0 checks them.

## Findings that shape the plan
1. **`F_cash_shortage_booked` in `tests/erpnext_pos.py` is too weak.** It passes on any GL row whose account contains "ifference" or "rite", or on any Journal Entry posted today. It never checks the amount or the closing. Make it stricter before it is allowed to flip to PASS.
2. **The native POS sends `difference` and `expected_amount` from the browser.** The server must recalculate both and not trust the client.
3. **Copied apps disappear when a container is recreated, and the configurator rewrites `apps.txt`.** The hook must be idempotent on its own, so a duplicate entry in `apps.txt` cannot post a shortage twice.
4. **The new workflow must use the pinned frappe_docker commit** (`FD_COMMIT` in `demo_up.sh`). `phase2.yml` clones without pinning.
5. **Licence:** ERPNext is GPLv3. That is fine for internal use. Get legal advice before ever selling PARIS. Never copy POS Awesome code into `paris_erp`.

## 1. Layout and installation
- **App code:** `apps/paris_erp/` contains:
  - `pyproject.toml` (flit_core, no extra dependencies);
  - `hooks.py` (required_apps erpnext, doc_events, fixtures, after_install);
  - `modules.txt` ("PARIS ERP") and `patches.txt`;
  - `install.py`;
  - `cash_difference.py`, a thin hooks layer;
  - `cash_logic.py`, pure functions tested with pytest;
  - `fixtures/custom_field.json`;
  - the single doctype `PARIS Settings` (`enable_cash_difference_posting`, default 1);
  - `api/` and `public/` for later phases.
- **Custom fields:**
  - `Company.paris_cash_difference_account` (Link Account);
  - `POS Closing Entry.paris_cash_difference_je` (read only);
  - `Journal Entry.paris_pos_closing_entry` (read only).
- **`scripts/app_runtime.sh <app_dir> <app_name>`** generalises `posawesome_runtime.sh`:
  1. Stream a tar over stdin into backend, frontend, queue-short, queue-long, scheduler and websocket. Start each service with `compose start`, never `up`, retry 3 times; a websocket failure is non-fatal.
  2. Run `pip install -e` in each container. If that needs the network, use `bench get-app` from a local path in backend, then copy to the others.
  3. Run `apps_txt.sh`, then `install-app` if the app is not already listed, then `migrate`, then restart and wait for ping.
  4. Guard checks:
     - `app_installed_on_site`;
     - `python_import_in_every_container`;
     - `apps_txt_lists_app_once`.
- **`scripts/apps_txt.sh`** reads `trial/EXTRA_APPS` and adds each missing app with `grep -qx`, so nothing is ever duplicated. The order is frappe, erpnext, posawesome, paris_erp. With `--restart` it restarts the services.
- **`demo_up.sh` restart path:** if `import paris_erp` fails, re-run `app_runtime.sh`.
- **Free limits:**
  - the app is under 5 MB;
  - one integration job takes about 25–30 minutes;
  - workflows use `paths:` filters and concurrency cancel.

## 2. First feature: post the POS closing cash difference to the ledger
Hooks on POS Closing Entry: before_submit, on_submit, before_cancel, on_cancel. Hook on Journal Entry: before_cancel, which blocks direct cancel.

**before_submit**
- Recalculate the expected amount on the server: opening `balance_details` plus `get_invoices(...)`, which is ERPNext's own logic (**VERIFY**).
- A stored expected amount more than 0.01 off: refuse.
- Overwrite `difference`.
- Currency other than the company currency: refuse.
- Feature on but the account is empty: refuse.

**on_submit**
- For each Cash-type mode with |diff| of at least half the smallest currency unit, create one Journal Entry in the same transaction:
  - Shortage: Dr Cash Difference, Cr cash.
  - Excess: the reverse.
  - Cost center from the POS Profile, dimensions filled.
  - Submitted with `ignore_permissions`, linked in both directions.
- Before creating, check whether a JE already exists for this closing; if so, post nothing new.
- Card modes: no JE; add a Comment instead.

**Cancel**
- Cancelling the closing cancels its JE (**VERIFY** the back-link order).
- Cancelling the JE directly is refused unless it comes from the closing.

**POS Awesome** uses POS Closing Shift. Whether that shift produces a POS Closing Entry is unknown. If it does not, phase 1b adds a handler on POS Closing Shift.

### Risks
| Risk | Handling | Test |
|---|---|---|
| Double posting | exists-check on the link field; apps_txt never duplicates | CD9, guard |
| Client-supplied difference or expected amount | recalculated on the server; mismatch refused | CD5, CD6 |
| Cancel leaves an orphan JE | on_cancel cancels it; direct JE cancel blocked | CD7, CD10 |
| Amend | new closing name; the old JE is already cancelled | CD8 |
| Multi-currency | refused | CD12 |
| Zero or sub-unit difference | no JE | U3, U4, CD3 |
| Cashier permissions | ignore_permissions on the generated JE only | CD11 |
| Missing account, or feature off | refused with a message, or stock behaviour | CD13, CD14 |
| Frozen period | the closing rolls back | CD15 (NOT TESTED) |
| Background consolidation "Retry" | NOT TESTED; recorded as a limit | — |

### Test plan (written before the code)
**Unit tests on `cash_logic.py`**
- U1_shortage_minus20: Dr diff 20 / Cr cash 20.
- U2_excess_plus15: the reverse.
- U3_zero_none.
- U4_subunit_0.004_none.
- U5_card_mode_ignored.
- U6_two_cash_modes_two_lines.
- U7_rounding_to_currency_precision.

**Integration tests (`tests/paris/paris_cash_diff.py`, REST, branch TEST-WH-BR2)**

| Test | Expected |
|---|---|
| CD1_shortage_posts_one_je | exactly 1 JE linked to the closing; GL Cash Difference Dr 20 and cash Cr 20; dates and cost center correct |
| CD2_excess_posts_reverse | reverse 15 |
| CD3_zero_difference_no_je | 0 JEs |
| CD4_card_difference_not_posted | 0 JEs, 1 Comment |
| CD5_client_difference_ignored | client sends 0: JE is 20 and stored row is -20 |
| CD6_tampered_expected_refused | refused; 0 JEs; opening still Open |
| CD7_cancel_reverses | JE cancelled; net GL 0 |
| CD8_amend_single_active_je | one active JE in total |
| CD9_idempotent_repost | still 1 JE |
| CD10_direct_je_cancel_blocked | refused |
| CD11_cashier_can_close | JE created when cashier@test.example closes |
| CD12_multi_currency_refused | refusal, or NOT TESTED with the reason |
| CD13_missing_account_refused | the message names the setting |
| CD14_disabled_no_je | 0 JEs |
| CD15_frozen_period | NOT TESTED |

**The stricter `F_cash_shortage_booked`**
- It requires a JE linked to the closing with exactly {Cash Difference Dr 20, cash Cr 20}, plus `F_cash_shortage_linked_to_closing`.
- It falls back to the old check only when the custom field does not exist.
- It must **FAIL** on stock ERPNext and with the feature off; this proves the check can fail.
- With the app installed, the target is `RESULT erpnext pass=30 fail=0 not_tested=3`.
- These must stay PASS: F_entry_balanced, F_income_equals_net_sales, K1.9_*, K1_final_stock.

## 3. Fallback cashier screen
| Option | Effort | Risk | Verdict |
|---|---|---|---|
| (a) Fix or patch POS Awesome | diagnosis ≤1 day; customising it 2–4 weeks | high: overrides core, one maintainer, a fork | time-boxed diagnosis only |
| (b) Our own thin page in paris_erp (Vue, wrappers over ERPNext documents, client UUID against double submit) | MVP 3–5 weeks | medium | **target** |
| (c) Improve the native POS with page_js/CSS | 2 days to 2 weeks | medium-high on each upgrade | light CSS only |

Requirements: desktop first, barcode scanner, colour × size grid with stock, discounts within the profile limits, split payment, returns, shift, Arabic RTL. The e2e test is Playwright at 1366×768 with the existing 11-step scenario.

## 4. AI reports
- A read-only reporting API with aggregates only and no customer personal data, restricted to a PARIS Owner role.
- A scheduled summary: all numbers come from SQL and the LLM writes the text only. A summary containing a number that is not in the input is rejected.
- **Off by default; a paid LLM needs Michael's approval.**
- CI uses a stub. Tests run on TEST data only.

## 5. Quality gate
Workflow `.github/workflows/paris-erp.yml`:
- **static** (ruff, pytest U*);
- **integration**: pinned frappe_docker, install, guards, the CD tests, the F flip, a feature-off run that must FAIL, stop/start survival, then uninstall-app with the stock POS still working;
- **compat** (dispatch): with POS Awesome installed, and on the next 16.x patch.

Rules:
- Every result is reported as name | PASS/FAIL/NOT TESTED/BLOCKED | environment | evidence | limits.
- An independent tester reviews the diff against this plan.
- Work happens on a branch with a PR. **Merging to main needs Michael's approval.**

## 6. Tasks
| # | Task | Effort |
|---|---|---|
| T0 | Check the VERIFY points in the ERPNext v16.60.0 source | 0.5 d |
| T1 | Skeleton, app_runtime/apps_txt, EXTRA_APPS, workflow | 1–1.5 d |
| T2 | Tests first; show they FAIL on stock ERPNext | 1 d |
| T3 | Implementation until PASS; feature-off FAIL; review | 1.5–2 d |
| T4 | Compat with POS Awesome / phase 1b | 0.5–1 d |
| T5 | demo_up integration | 0.5 d |
| T6 | Not found diagnosis (time-boxed) | ≤1 d |
| T7–T8 | Our cashier screen (API, then UI and e2e) | 3–5 wk |
| T9 | Michael tries it himself | Michael |
| T10–T11 | AI reports, then a real LLM after approval | ~2 wk |
| — | ETA | deferred until the accountant confirms it is required |

## Cashier screen requirements, confirmed by Michael (28 Nov 2026)
Required in the first version of our cashier screen:
1. Several open invoices at the same time (tabs).
2. Large number pad for quantity, discount and price.
3. Model pictures in the item picker.
4. Returns by looking up the invoice (number or date), choosing only the pieces coming back.
5. Cash in/out of the drawer with a written reason.
6. A note on a line or on the whole invoice.
7. **Loyalty points** for customers.
8. **Gift cards.**
9. **Working without internet is essential:** the internet drops sometimes in the branches.

Effect on the design (needs a separate review before building):
- **Offline:**
  - Local storage in the browser (IndexedDB): items, prices, branch stock, and customers with their points balance.
  - Invoices waiting to sync.
  - Each invoice gets a client UUID so it can't be recorded twice when it syncs.
  - Sync as soon as the internet comes back.
  - Shortages that show up at sync time (stock sold in two branches) go into a review report instead of failing silently.
- **Risks of working offline:**
  - Stock is not live between branches.
  - The loyalty points or gift card balance may have been spent in another branch meanwhile.
  - Suggested rule (needs Michael's decision): redeem points and gift cards only while online, and earn them offline.
- The MVP estimate (3–5 weeks) **goes up** because of offline mode, loyalty and gift cards. Re-estimate after checking what ERPNext already offers (Loyalty Program, Gift Card / Coupon Code) — **VERIFY**.
- Reference: AE System, which Michael tried before. He liked its detailed screens and its well-organised sales invoice. The screen videos are not in this session; waiting for him to resend them.

### More requirements from Michael (28 Nov 2026)
10. **Send the invoice to the customer on WhatsApp after the purchase.**
    - Michael previously wanted to try Green-API with WhatsApp Business.
    - The final service and its cost need his approval before connecting it (the zero-cost rule applies).
    - Offline, the message waits and is sent once the internet is back.
11. **The customer's name and phone number appear on the invoice.**
12. **Credit sales:** the customer's name and phone number are **mandatory**. The server refuses a credit invoice without them, not only the screen.
    - Proposed: on a normal cash sale, name and phone are optional.
    - Phone validation: an Egyptian mobile number, 11 digits starting with 01.
    - Credit offline: Michael's decision is needed on the credit limit, which cannot be checked without the internet.
