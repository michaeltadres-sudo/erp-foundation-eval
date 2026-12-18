# R2: independent review (D-072) of the T2 commit: R1 fixes + D-075 part 2 (chain-wide stock grant)

- Branch: `paris-d075`. Reviewed range: `dbae5f6..4637298` (one commit, 4637298, "D-076 T2"). Reviewer: D-076 agent, task R2. I did not write this code and I changed no code.
- Sources read: the full diff `git diff 44f74c3..4637298` (apps and tests), `docs/reviews/R1_D075_part1.md`, `docs/reviews/T2_ci_workflow.patch`, `docs/AGENT_STATUS.md`, and the
  surrounding code that was not changed (`capabilities.has_capability`, `stepup.needed / fresh / required`, `audit_log.auth_method`, `access_control.decide / guard`,
  `paris_figures_grant.py` for comparison, `stock_transfer.confirm_receipt`).
- Unit tests run locally (pytest 8.3.4): `tests/paris/test_stock_chain_grant.py` + `tests/paris/test_stock_keeper_logic.py` give **90 passed**.

## CI for HEAD 4637298 (`gh run list -b paris-d075`)

| Workflow | Run | Static | Integration |
|---|---|---|---|
| paris-erp | 48546037498 | success (`ruff=PASS`) | success. erpnext 13/0, erpnext 31/0 (3 not tested), paris 22/0 (1 not tested), paris_cc 9/0, paris 2/0, paris 3/0. The `=FAIL` lines are the feature-off negative controls, which are expected to fail. |
| paris-pos-api | 48546041138 | success | success. erpnext 13/0, paris_pos 55/0 |
| paris-audit | 48546033516 | success | **failure** |

- **The paris-audit failure is the same as on the base commit.** I took every `CHECK …=FAIL` and `RESULT` line from run 48546033516 and diffed them against paris-audit run 48461556096 on `bb4e25f`,
  the commit before D-075. The failure set is identical: review11 T01/T02, review13 X01, reviewB RB13a/RB_REC/RB6b/RBZ, reviewC RC_B01/RCZ, reviewD RD00/RD_Y1/RDZ. The one
  difference is an improvement: `paris_a2_drill_rollback_repairA` goes from 75/1 to 76/0. So T2 adds no new failure to the existing suites.
- These runs also show three things about the new code:
  - the new doctype installs through migrate, and is dropped on uninstall (`dropping Table for 'PARIS Stock Chain Grant'`);
  - the new `after_request` hook does not break any request in any suite;
  - `A2_I09_census_every_whitelisted_method_that_touches_a_cost_is_classified=PASS`, with `confirm_receipt` present. **This closes R1-m8.**
- **What CI does not show:** no step in any workflow runs `test_stock_keeper_logic.py` or `test_stock_chain_grant.py`, because the workflow patch was not applied (see R2-M2). No suite
  makes a single request as a stock keeper, as a chain-wide grant holder, or against `PARIS Stock Chain Grant` / `confirm_receipt` (see R2-M1). The green and baseline-equal results above
  prove that nothing else regressed. They prove nothing about D-075.

## Verdict: **FAIL (not ready to merge). No code BLOCKER found; the proof D-072 requires is missing.**

- Reading the code, the part 2 design holds and is careful. The grant is owner-only on the server, at two independent layers. It is sealed, it fails closed, it is logged, it is revoked
  at once, and it is read only.
- The R1 code fixes (B1, M1, M2, M4 and the minors) look correct in the code.
- What fails D-072 is the evidence, not the logic:
  - R1-M5 is still open. Every "attack test" for D-075 is a pure-function test or a grep of the source, and CI does not run them.
  - No claim of part 1 or part 2 has been exercised against a Frappe server.
  - R1-M3 (cost in write responses) is mitigated but not proven.
  - One functional risk (R2-M3) could make every real grant open nothing, and no test would notice.
- To pass:
  - apply the CI patch;
  - write the live REST attack script and run it green in paris-erp or paris-audit integration (a minimum list is under R2-M1);
  - fix or test R2-M3.

  After that, a short re-review of the live script is enough.

## Findings

### BLOCKER
None.

### MAJOR

**R2-M1: there is still no live (server) attack test for D-075, so R1-M5(c) is open. This covers part 1, the R1 fixes and part 2.**
- Evidence:
  - `tests/paris/test_stock_chain_grant.py` tests the pure functions `may_change_grant(is_owner, stepup_fresh, auth_method, impersonated)` and `grant_valid(...)` with hand-made
    booleans and dicts. Its E-section tests are greps of the source text.
  - `test_stock_keeper_logic.py` is in the same state.
  - Nothing calls `PARISStockChainGrant.validate/on_trash`, `capabilities._granted`, `branch.has_permission_by_warehouse`, `guard_receipt_fields`, `mark_receipt_pending`,
    `strip_keeper_response` or `confirm_receipt` on a real site. The author says so too (AGENT_STATUS "Left").
- Why it matters: the wiring is where a real attack lands, and none of it is tested. Examples:
  - `fresh = owner and (method == "bench" or not stepup.needed())`;
  - the order of the access-control guard and the doctype `validate`;
  - whether `frappe.db.get_value` returns values whose `str()` matches the seal (see R2-M3);
  - whether a has_permission hook returning True opens anything without a DocPerm (see R2-m1);
  - whether REST, v2 and savedocs answers are really stripped of cost (R1-M3).
- Minimum live script, run in CI integration with the existing owner fixture and the `stepup_auto` helpers:
  - **Grant, refused paths:** a non-owner System Manager, and Administrator, try to grant, change and delete through `/api/resource`, `/api/v2/document`, `frappe.client.insert/set_value/delete`
    and Data Import. Each must be refused, with a `control_change_refused` row.
  - **Grant, owner without proof:** the owner without a step-up must be refused. The owner with an API key, and an impersonated owner, must be refused.
  - **Grant, owner with step-up:** the owner with a step-up must succeed, with a `stock_chain_grant` row and a Notification Log entry.
  - **Grant row integrity:** a row inserted by SQL opens nothing. A row whose `valid_until` was edited by SQL opens nothing. An expired grant opens nothing. A forbidden role added
    after the grant opens nothing.
  - **Holder's reach:** the holder reads and lists BR2's Stock Entry, with no cost key in the answer. He cannot write, submit, cancel, print or export it, and he cannot read Stock Ledger Entry or Bin.
  - **Revocation:** after the owner's revocation, the very next request is refused.
  - **R1 receipt fixes:** a forged receipt on insert and on save is refused. The real receiver then records the difference.
  - **R1-M1 and R1-M2:** Material Issue, Material Receipt and Repack by SK1 are refused. A takeover of BR2's draft is refused.
  - **R1-M3:** the insert, save and submit answers of SK1 contain no cost key.

**R2-M2: the two D-075 unit files are still not run by CI, so R1-M5(b) is open.**
- `.github/workflows/*.yml` is unchanged on the branch. The author could not push workflow files, so he left `docs/reviews/T2_ci_workflow.patch`. I checked the patch: it adds both files to the
  pytest step of all three workflows, and the step's `exit $rc` fails the job if any test fails.
- Minor problem in the patch: in paris-erp and paris-pos-api, the `sed` that emits per-test CHECK lines matches only `test_[UR][0-9]+_` / `test_(PU|U)[0-9]+_`. The `SK_*` / `CG_*` tests
  therefore produce no individual CHECK lines (only the `R1_*` ones match in paris-erp).
- Until a token with the `workflows` permission applies the patch, a regression in these files is invisible to CI.

**R2-M3: the seal is computed before Frappe normalises and sanitises the row, so a real grant may store a seal that never verifies, and it then silently opens nothing.**
- Where: `paris_stock_chain_grant.py` `validate()` ends with `self.seal = compute_seal(seal_key(), self.as_dict())`. `stock_chain_logic._payload` uses `str(row.get(f))`.
  `capabilities._granted` recomputes the seal over `frappe.db.get_value(...)`.
- Why: in Frappe, `Document.insert/save` runs `run_before_save_methods()` (our `validate`) **before** `_validate()`. That second step sanitises text fields such as `reason` (Small Text) when they
  contain `<` or `>`. Field values that do not round-trip as the same string therefore give a different payload after save:
  - a `reason` such as "stock < 10 at BR2, check transfers";
  - a `valid_until` sent as `"2026-12-31 00:00:00"` or in another accepted date format, which the DB stores as a date and returns as `2026-12-31`;
  - any Datetime returned with a precision different from the one `now_datetime()` had in memory.
- Effect: this fails closed, so it is not a security hole. But the owner believes he granted something that does nothing. The daily-report warning drops the holder, because it lists only
  rows for which `has_capability` is true, and nothing tells the owner why (see R2-m4).
- No test covers this: `test_CG_B1_valid_grant` builds the row and checks it in the same Python dict.
- Fix, either one:
  - compute the seal in `before_save` / `on_update` from the row re-read from the DB (`frappe.db.get_value` with the same fields), then write it with `db_set`; or
  - normalise every sealed field to a canonical form on both sides (date to ISO date, datetime to ISO at the stored precision, text as stored).

  Then add a live test that grants with a `reason` containing `<` and a `valid_until` with a time part, and checks that the holder can read.

### MINOR

- **R2-m1: a grant to a PARIS Branch Manager is accepted but opens nothing, and the report says it does.**
  - `HOLDER_ROLES` includes the Branch Manager, and `validate` accepts him. But the manager has no Stock Entry / Material Request DocPerm (`install.MANAGER_PERMS` covers Customer only;
    R1-m6 is still open). A `has_permission` hook returning True cannot add a permission that Frappe's DocPerm layer denies.
  - `chain_stock_warning` would still say "CHAIN-WIDE STOCK is granted to … It lets them read the stock documents of every branch."
  - Fix, one of:
    - give the manager a read-only DocPerm, which the warehouse hook then narrows;
    - drop the Branch Manager from `HOLDER_ROLES` until m6 is decided.
- **R2-m2: the step-up is required only when the owner guard is in force.**
  - `_only_owner` sets `fresh = owner and (bench or not stepup.needed())`. `stepup.needed()` is False:
    - in audit mode;
    - when `stepup_required` is "0" (only the bench can set this);
    - or when no owner is designated (but then `is_owner` is False, so the grant is refused anyway).
  - So in audit mode the owner grants with his password alone. This is the same as every other owner action in the app, and `access_control.decide` refuses for want of a step-up only in
    enforce mode too.
  - Note: `test_CG_A3_ATTACK_grant_without_stepup` tests only the pure function. Production must run in enforce mode, which is the D-046 WP3 state.
- **R2-m3: revocation is owner-only (with step-up) or from the bench.**
  - Revocation is immediate: `_granted` reads the DB on every call and there is no cache. Disabling the holder, or giving him a forbidden role, also ends the grant at once.
  - But only the owner can do either, because User and Has Role are owner-only enforced.
  - No other actor can stop a grant in an emergency. This is consistent with D-075 ("owner only"). It is recorded here so the owner knows the bench path in `docs/PARIS_WP3_ROLLBACK.md`
    is the only fallback.
- **R2-m4: grant rows that open nothing are not reported.**
  - The docstring of `exceptions_report.chain_stock_warning` says "Rows whose seal or user no longer holds are named too". The code names only the rows for which `has_capability` is true.
  - A broken, stale or renamed-user row is therefore invisible in the daily report. It is listed only in `inventory.report()["stock_chain_grants"]`.
  - Fix: name those rows as "inactive (seal / user / expiry)". This matters together with R2-M3.
- **R2-m5: R1-m2 is not fully closed. `NaN` passes `count_received`.**
  - `json.loads` accepts `NaN`. `count_received([{"item_code":"A","received":NaN}])` returns `{'A': nan}`, and `receipt_differences` accepts it because every comparison with NaN is False.
    I checked this locally with the module.
  - On a server, `db.set_value(..., nan)` then raises a 500 instead of `[RECEIPT_REFUSED]`, or stores a NaN difference.
  - Fix: refuse values that are not finite (`math.isfinite`).
- **R2-m6 (existing before T2):** the `confirm_receipt` docstring says that rows left out mean the full quantity arrived. When `items` is given, a row left out is recorded as received 0
  (the split loop uses `left.get(code, 0)`). This errs on the safe side, because it records a shortage. But the docstring or the code should change.
- **R2-m7: `strip_keeper_response` fails closed for every user, not only for keepers.**
  - The whole body, including `_is_keeper(user)`, is inside `try`. If `_is_keeper` raised for a non-keeper (for example a DB error), the `except` would replace that user's answer with `{}` as well.
  - The hook also removes generic keys (`amount`, `rate`, `total_amount`) at every depth of every JSON answer the keeper gets. This may break desk features that need those keys.
  - Neither effect has been shown on a server (R2-M1).
- **R2-m8: weak test assertions in `test_stock_chain_grant.py`.**
  - In `test_CG_E5`, the last assert is `"return False" == … or "return False" in body`. The second half was already asserted, so this line can never fail.
  - `test_CG_E6` ends with `assert not any(… if False)`, which is vacuous.
  - The E tests are greps of the source text. They prove the wiring exists, not that it works.
  - None of this weakens an older test. These new tests should be made real or removed.
- **R2-m9: process.**
  - The AGENT_STATUS T2 entry says "tests first: commit 'failing tests first', then the code". The history has **one** commit, 4637298, with tests and code together. The commit message only
    says "Tests were written first". Tests-first therefore cannot be checked from the history.
  - The one old-test change is recorded properly: `test_SK_B1_receipt_into_own_branch`, which was not an ATTACK test and is now stricter, has its reason in both the comment and the commit
    message. No attack test was weakened (D-072 holds).
  - The commit trailer is the required `Co-Authored-By: Claude <noreply@anthropic.com>`.

## R1 follow-up

| R1 | Status after T2 (in the code; live proof missing unless stated) |
|---|---|
| B1 forged receipt fields | **Fixed in code.** `guard_receipt_fields` runs at Stock Entry `validate` for every user, before the other validate hooks. It compares the header fields with the DB row and the child `paris_received_qty` by row name. `mark_receipt_pending` runs at `before_submit` (after validate). The fields are `no_copy`, so an amend carries none. `confirm_receipt` writes with `db.set_value` (no validate). Not proven live. |
| M1 purposes | **Fixed in code.** `may_write` accepts a Stock Entry only when it is a Material Transfer whose sources are all his branch. `purpose` is derived from `purpose or stock_entry_type`. |
| M2 stored version | **Fixed in code.** `may_change(old, new)` uses `get_doc_before_save()` or the DB copy. A draft of BR2 is refused before any rewrite. |
| M3 cost in write responses / print | **Mitigated, not proven.** Print is removed from the keeper DocPerms. The `after_request` strip fails closed. There is no live test. |
| M4 Project / Serial No / Bin | **Fixed.** Project and Serial No are `select` only. The Bin DocPerm is dropped. |
| M5 attack tests real + CI | **Open.** (a) ruff fixed (CI static is green). (b) CI wiring is only in a patch (R2-M2). (c) There is no live script (R2-M1). |
| m1 lock | Fixed (`select … for update` before the status check). |
| m2 numbers | Partly fixed (R2-m5, NaN). |
| m3 UOM | Documented (counted in the line UOM). |
| m4 Bin | Fixed (DocPerm dropped). |
| m5 group warehouse | Fixed (`keeper_branch` checks `is_group`). The docstring still mentions "a disabled user", which is not checked there; a disabled user cannot sign in anyway. |
| m6 manager cannot read incoming transfers | Open. It also affects part 2 (R2-m1). |
| m7 trailer / reason | The trailer is correct from T2 on. The older history cannot be rewritten. |
| m8 census | **Closed by CI:** A2_I09 PASS in run 48546033516. |

## D-075 part 2 checks that hold (in the code)

- **Owner-only, server-side, two independent layers.**
  - (1) The doctype: `validate` / `on_trash` → `_only_owner`, which requires `may_change_grant`. That means the designated owner, cookie session, not impersonated, and a fresh step-up
    (passkey-bound once a device is registered, through `stepup.fresh`). Otherwise the attempt is refused with `[OWNER_ONLY]`, as a PermissionError, and logged as `control_change_refused`.
  - (2) `access_control`: `AC-STOCK-CHAIN-GRANT` is in `ENFORCED` and `PROTECTED_DOCTYPES`. `decide()` lets through only the owner (with a step-up in enforce mode) or the bench.
    `_capability_for` maps no capability to this rule, so a STK-CHAIN holder cannot use his own grant to change grants.
  - An API key, Basic or OAuth answers `auth_method` ≠ cookie, so it is refused. A Data Import or a job answers `auth_method = job`, so it is refused.
  - Rename is refused (`before_rename`). Self-grant and a grant to the owner are refused. The user field cannot be changed.
  - `granted_by`, `granted_on` and `user_creation` are set by the server and are kept on change.
- **Fail-closed reading.**
  - `_granted` returns False in all of these cases:
    - a capability other than STK-CHAIN;
    - no table, no row, or a disabled user;
    - no key, or an empty or wrong seal (the comparison uses `hmac.compare_digest`);
    - a different user, or a re-created user id (`user_creation`);
    - an expired grant, or a holder with a forbidden role;
    - any exception.
  - `has_capability` also refuses the holder in a token, Basic, OAuth or impersonated session.
  - The seal key is derived from the site encryption key and is never stored or printed.
- **Read only, no cost.**
  - `chain_read` allows only `read` / `select` on Stock Entry and Material Request. Write, submit, cancel, delete, print and export go through the keeper rules unchanged. Stock Ledger
    Entry and Bin stay closed.
  - `sees_cost` ignores the grant. The keeper stays in `STAFF_ROLES`. The cost fields stay at level 2, and `strip_keeper_response` also applies to a holder who is a keeper.
- **Logging.**
  - Grant, change and revoke each write a `stock_chain_grant` row. The event is in `OWNER_EVENTS` and `URGENT`, and has a label in the daily report.
  - Each also sends a Notification Log alert to the owner.
  - The details carry before/after, the granter and revoker, the duration and `valid_until`. The current holders are named in the daily report and in the digest warnings.
- **Revocation is immediate.** Deleting the row is enough: there is no cache in `chain_stock_reader` or `_granted`. Expiry is checked on every call against `clock.today()`.
- **Never on by default.** No fixture, install step or patch creates a row. No stock role was added to `CHAIN_WIDE_ROLES`.
- **D-057 role separation.** `HOLDER_FORBIDDEN` is enforced both at grant time and at read time.
