# Agent status (branch paris-f-transfer-suggest, from paris-d075)

## F18 fixes after the Fable review (static, D-072), Claude Duet, 11 Dec 2026
**Done** (tests first: commit 05210e2 "failing tests first", CI run 48860958760 failed on them as expected: approval of a line of a branch excluded
after the run was NOT refused, settings change did not supersede, SQL reset to Open was approved, season-only ran open, accountant granted
TRS-VIEW refused by the doctype roles, one-sided viewers got run_by / decided_by / decision_note / the other side's reason code or benefit)
- BLOCKER 1: approve re-reads the settings and the branches: excluded or no-longer-a-branch -> [TRS_EXCLUDED]; a TRS settings change supersedes open lines.
- SHOULD-FIX 1: `ignore_links_on_delete` + Stock Entry on_trash: a deleted F18 draft marks its lines Draft Deleted (sealed, logged). The finding
  is partly disproved: the sending keeper cannot delete ANY draft (D-075 gives him no delete right on Stock Entry; tested); the LinkExistsError hit
  whoever has the delete right (owner / Administrator). Keeper rejection is Michael's decision #2.
- SHOULD-FIX 2: Bin row locked for update, locking reads of drafts / open transfers; stock changed tested in one call and in two calls.
- SHOULD-FIX 3: run() and a settings change take a row lock first; two lines of the same item and pair in one call -> [TRS_DUPLICATE].
- SHOULD-FIX 4: make_draft_transfer requires two enabled POS-profile branches of one company (non-branch and other-company tested).
- SHOULD-FIX 5: season-only without Item.paris_season -> [TRS_SETUP] (run and settings).
- SHOULD-FIX 6: role gate `frappe.only_for(GATE_ROLES)` = doctype roles + Accounts Manager / Accounts User (like supplier_watch); fixed guards unchanged.
- SHOULD-FIX 7: one-sided view is a keep-list (own side only; no reason text, run_by, decided_by, decision_note).
- SHOULD-FIX 8: seal covers name, status, stock_entry, decided_by; every server change re-seals; reset with the old seal refused via the audit log.
- exceptions_report chain-grant text made true (holders approve F18 drafts by default) = Michael's decision #1.
- Test gaps closed (see F18.md "Tests"); the three cashier checks now also assert the fixed guard (D-072, reason in commit 05210e2).

- CI paris-features run 48862021726 at 5cbb12b: green, 151 F18 runtime CHECKs PASS, 0 FAIL; unit 237 passed.

**Left / not tested**: real concurrency of two sessions (the lock query is proven, not two live sessions); season filter with the field present (pure tests only).

## F18: D-084 smart branch transfer suggestions, Claude Duet, 11 Dec 2026
**Done** (tests first: commit "F18 failing tests", then the code; doc `docs/features/F18.md`)
- Pure logic `transfer_suggest_logic.py` (43 unit tests): velocity, min / target / max cover, season, minimum quantity, excluded branches, no
  same branch, free stock minus reserved and in-transit drafts, no item with an open D-075 transfer for the same pair, deterministic ties, seal,
  branch-scoped view, approval problems.
- `transfer_suggest.py`: weekly run (cron daily 06:30, runs on the owner's weekday), sealed PARIS Transfer Suggestion lines, list / run_now /
  approve / dismiss API, D-097 actions TRS-VIEW / TRS-APPROVE / TRS-RUN (owner + chain-wide stock grant holders by default; branch managers
  Block by default, branch-scoped when granted), TRS settings owner-only (permlevel 1, fresh reason, limit_change log, step-up when designated
  and enforced), D-036 route guard, line locked against edit / delete / rename / share / file / insert.
- Approval makes ordinary D-075 DRAFTS through the new `stock_transfer.make_draft_transfer`; D-075 submit / confirmation rules unchanged.
- Runtime attack file `tests/paris/f18_runtime_attacks.py` (CI paris-features).
- CI paris-features run 48855177486 at a258aa5: green, 85 runtime CHECKs PASS, 0 FAIL, unit PASS (231 unit tests). Run 48853629869 had 2 FAIL: the cashier refusals came from the role gate, not the D-097 code; the checks now accept any refusal (recorded in the commit).

**Left / open questions for Michael**
- Should branch managers see their own branch's suggestions by default (now: Block, he can grant TRS-VIEW)?
- Default weekday Saturday and thresholds 4 weeks / cover 2-4-8 / speed 0.5 / min 3: keep?
- Season source: Item.paris_season from F1 (other branch); until merged "this season only" does nothing on a site.
- No dedicated phone page (API + desk list only).

**Not tested**
- Season filter on a site (field absent on this base); two analyses at the same moment; the WhatsApp queue row content on a site.

**Merge notes**
- Conflicts likely in `hooks.py` (appended block), `limits.py` (SETTINGS_FIELDS += TRS fields), `install.py` defaults, `paris_settings.json`
  (new section), `exceptions_report.py` LABELS, `branch.py` guard_stock_document (3 lines).
- `permission_rules.py` + PARIS Permission Rule doctype are byte-identical copies of the F10 branch: keep one copy on merge.
  `after_request.insert(0, flush_asks)` may then appear twice: keep one.


## R2: independent review (D-072) of T2 (R1 fixes + D-075 part 2), D-076 agent, 11 Dec 2026
**Done**
- Reviewed `dbae5f6..4637298` and the CI runs for HEAD 4637298. No code changed.
- Report: `docs/reviews/R2_D075_part2.md`. **Verdict: FAIL (no code BLOCKER; proof missing).** Findings: 0 BLOCKER, 3 MAJOR, 9 MINOR.
- CI at 4637298:
  - paris-erp and paris-pos-api are green.
  - paris-audit fails, but its FAIL set is identical to the base bb4e25f run 48461556096, so T2 adds no regression.
  - The doctype installs and uninstalls. A2_I09 census PASS, which closes R1-m8.
- R1 fixes B1, M1, M2, M4 and the minors hold in the code. M3 is mitigated but not proven. M5 is still open.
- Part 2 in the code:
  - owner-only at two layers (the doctype and access_control);
  - fresh step-up, passkey-bound once bound;
  - sealed, and fail-closed;
  - read only, no cost;
  - logged (audit row, owner alert, daily report);
  - revocation immediate.

**Left (for the implementer, then a short re-review)**
- R2-M1: write the live REST attack script (owner-only grant via every route, no step-up, API key, SQL row, edited row, expiry, forbidden role, revocation at once, holder read-only and no cost; R1 B1/M1/M2/M3 live). Run it green in CI.
- R2-M2: apply `docs/reviews/T2_ci_workflow.patch` with a token that may change workflows (and widen its CHECK-line sed to SK_/CG_).
- R2-M3: the seal is computed before Frappe sanitises and normalises the row (`reason` with `<` or `>`, a date with a time part). Seal the stored values, then add a live test.
- Minors: R2-m1 (a Branch Manager grant opens nothing; R1-m6), R2-m4 (rows that open nothing are not reported), R2-m5 (NaN in confirm_receipt), R2-m6 (docstring vs left-out rows), R2-m7 (strip hook scope), R2-m8 (vacuous test asserts).

## T2: R1 fixes + D-075 part 2 (chain-wide stock), D-076 agent, 10 Dec 2026
**Done (tests first: commit "failing tests first", then the code; 90 unit tests pass locally, ruff and `audit_static.py` clean)**
- R1 B1: `branch.guard_receipt_fields` (Stock Entry validate, every user) refuses any value of `paris_receipt_*` / `paris_received_*` / `paris_received_qty` that the server did not set; `mark_receipt_pending` sets Pending on submit of an inter-branch transfer. `confirm_receipt` still writes with `db.set_value`.
- R1 M1: a keeper's Stock Entry must be a Material Transfer (no Issue / Receipt / Repack). Old test `test_SK_B1_receipt_into_own_branch` changed on purpose (reason in its comment and in the commit message).
- R1 M2: `may_change` judges the stored version too (a BR2 draft cannot be taken over by rewriting its warehouses).
- R1 M3: `after_request` hook `branch.strip_keeper_response` removes cost keys from a keeper's JSON answers (fail closed); Stock Entry / Material Request print removed from the keeper's DocPerms. NOT proven on a server.
- R1 M4: Project and Serial No are `select` only; Bin DocPerm dropped (m4). M5: ruff E402 fixed, the push of `.github/workflows/*` was refused (the app lacks the `workflows` permission), so the CI wiring of the two unit files is NOT applied: apply `docs/reviews/T2_ci_workflow.patch` (git apply) with a token that may change workflows.
- R1 minors: m1 row lock (`for update`), m2 numbers only (`count_received`), m3 documented (count is in the line UOM), m5 group warehouse ends the assignment, `confirm_receipt` now has a role gate (`audit_static` check `every_whitelisted_method_has_a_permission_gate` failed on it).
- D-075 part 2: capability `STK-CHAIN` and the grant store `PARIS Stock Chain Grant` (one row per person, autoname = user). Owner only, server side on the document (`may_change_grant`: designated owner, own cookie session, fresh step-up, not impersonated; bench exempt), also registered as `AC-STOCK-CHAIN-GRANT` (ENFORCED, PROTECTED_DOCTYPES). Row is sealed (HMAC with a key derived from the site encryption key): a row made by SQL, an edited row, a re-created user id, an expired row or a holder with a forbidden role opens nothing. `capabilities._granted` fails closed (no table, no row, no key). Revocation = delete the row, immediate (no cache). Granted/changed/revoked: `stock_chain_grant` audit row (owner event), alert to the owner, first in the daily report; the daily report and digest warnings name the current holders. Never on by default (nothing creates a row). No stock role added to CHAIN_WIDE_ROLES.
- Effect of a grant: READ of Stock Entry / Material Request of every branch (`branch.has_permission_by_warehouse`, `q_by_warehouse` via `chain_stock_reader`). Never a write; cost rules untouched (`sees_cost` ignores the grant; keeper stays in STAFF_ROLES).
- Attack tests: `tests/paris/test_stock_chain_grant.py` (non-owner/System Manager, no step-up, API key/impersonation, direct DB row, tampered row, revoked/expired, role combination, no cost) and the R1 tests in `tests/paris/test_stock_keeper_logic.py`.

**Left**
- **CI does not run the two new unit files until the patch above is applied.**
- No server was available: nothing here ran against Frappe. The live REST attack script R1-M5(c) (SK1 vs BR2, forge on insert/save, M1-M3 responses and print, grant by System Manager / without step-up through /api/resource, revoked grant, grant via SQL) is NOT written. It needs the owner fixture and step-up helpers (tests/paris/owner_fixture.py, stepup_auto.py). Until it runs green in CI, "enforced server side" is shown by unit and static tests only.
- Verify in CI: the new doctype installs (migrate), the `after_request` hook signature, `get_encryption_key` in a request, A2_I09 census with `confirm_receipt`.
- A user rename does not delete a chain grant (the row then opens nothing: name and user_creation no longer match). Renaming the user id the grant belongs to is refused by the doctype only for the grant itself.
- Chain-wide stock lets a holder read Stock Entry / Material Request only; Bin / stock balance reports across branches are not opened (they carry valuation). Owner to decide.
- m6 (receiving branch manager cannot list the incoming transfer), m8 (census) open. m7: the earlier commits' co-author trailer cannot be rewritten (history is published); this task's commits use the required trailer.
- Re-review (R2) of part 1 and part 2 needed.

## R1: independent review (D-072) of D-075 part 1, D-076 agent, 10 Dec 2026
**Done**
- Reviewed `bb4e25f..44f74c3` against D-075 (origin/main master plan) and the CI runs for HEAD 44f74c3. No code changed.
- Report: `docs/reviews/R1_D075_part1.md`. **Verdict: FAIL.** Findings: 1 BLOCKER, 5 MAJOR, 8 MINOR.
  - B1: the sender can forge the receipt-confirmation fields (they are read_only in the form only), so the real receiver cannot record a shortfall.
  - M1: the keeper can submit Material Issue / Receipt / Repack in his own branch, with nothing logged.
  - M2: the write check looks only at the new state, so a keeper can rewrite another branch's draft he can read.
  - M3: cost in write responses and prints has not been checked.
  - M4: the keeper can read Project, which carries purchase cost.
  - M5: the attack tests are pure-function tests only, they are not in CI, and CI static is red (ruff E402 at cost_guard.py:23).
- Holding in the code: deny-by-default, the D-057 role allow-list, owner-only keeper assignment, and the receipt rule logic (apart from B1).

**Left (for the D-075 implementer, then a re-review)**
- Fix B1, M1 to M5. Wire `tests/paris/test_stock_keeper_logic.py` into CI. Write and run the live REST keeper attack script.
- Check the paris-audit run 48509768723 (integration was still running at review time) and the A2_I09 census for `paris_erp.stock_transfer.confirm_receipt`.
- Part 2 of D-075 (owner-only chain-wide stock permission) has not started.
