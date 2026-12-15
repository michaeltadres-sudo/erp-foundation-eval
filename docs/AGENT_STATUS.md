# AGENT STATUS (branch paris-h-cross-surface)

## D-114 ACCOUNTANTS SEE EVERY BRANCH ONLY WITH THE OWNER'S PERMISSION (Michael, 15 Dec 2026), built by Claude Duet

Done
- Tests first: pure `tests/paris/test_d114_accounts_scope.py` (24 tests) and the D-114 section of H1 part bo1 (`h1b_runtime_attacks.py`,
  ~120 checks over real HTTP, every refusal with a positive control). Red: paris-features 49549395802 on 6763993.
- Code (25feab5): `branch_scope_logic.py` (pure rule), `branch.py` (CHAIN_WIDE_ROLES = System Manager only; accountants chain-wide only with
  the owner's general Grant of ACC-ALL-BRANCHES; per-branch grants; q_accounts / has_permission_accounts; File list), `hooks.py` (appended
  hooks on ACCOUNTS_SCOPED_DOCTYPES), `blind.py` (reports / data export `[ACC_ALL_BRANCHES]`), PARIS Permission Rule + `permission_rules.py`
  copied verbatim from paris-f-cheques. Test fix per D-072: 3d04068.
- Green on 3d04068: paris-features 49552214554 (h1 238, h1b 278, h1c 210, unit), paris-erp 49552218942, paris-pos-api 49552223222.
- Docs: `docs/reviews/H1.md` (D-114 section, evidence, merge notes), `docs/PARIS_POS_API.md` (branch rules).

Left
- Michael: an accountant can never be listed on a POS Profile (D-026 / D-032), so "the branches he works in" is empty for every accountant
  on the core: an Accounts Manager without the grant reads only branches granted one by one. Is that what you want, or should "works in" mean
  something else for him?
- Michael: should switching ACC-ALL-BRANCHES on need your step-up code (as the figures grant and branch authority do)? Today a rule is
  owner-only but PARIS Permission Rule is not in the step-up registry.
- Michael: an Accounts Manager without the grant still reads the whole PARIS Audit Log (D-029) and can repost a shift's cash difference of any
  branch (`cash_difference.repost_cash_difference`, not tested): limit them to his branches too?
- Michael: without the grant an accountant makes / reads no Journal Entry or other chain-level accounting document and runs no standard report;
  with a grant for one branch he still runs no report (they cover every branch). Intended?
- Merge: H4 (paris-h-entities) users with Accounts Manager need the grant in their setup; feature branches using CHAIN_WIDE_ROLES for
  accountants (labels, customer_guard, transfer_suggest) re-read; every feature re-runs H1.

Not tested
- Child-table list routes, Stock Entry / Ledger and Purchase Receipt / Order for a limited accountant, the Data Import export over HTTP, an
  "Ask" rule, repost_cash_difference, Administrator over HTTP.

## H1 CROSS-SURFACE LEAK TEST (D-112, pre-pilot hardening), built by Claude Duet from paris-audit d51a473

Done
- Checks first, over real HTTP (password login per TEST user): `tests/paris/h1_runtime_attacks.py`, `h1b_runtime_attacks.py`,
  `h1c_runtime_attacks.py` (one script, three parts because the CI prints 300 lines per file) and the pure `tests/paris/test_h1_parts.py`.
  599 runtime checks, every refusal with a positive control. Results per surface and check names: `docs/reviews/H1.md`.
- Branch-restricted cashier / manager against another branch (Sales / Purchase Invoice, Payment / Journal / Stock Entry, Stock Ledger,
  GL, Item Price and valuation, PARIS Sync Issue / WhatsApp Message, Version, Deleted Document, files, shares, global search, print / PDF,
  reportview / export, the four standard reports): DISPROVEN, core holds.
- Non-owner System Manager (D-036): aggregates, counts, exports, reports, Company print refused: DISPROVEN. History side channel (Version /
  Deleted Document of a doctype he may not read): PROVEN (red run 49169985363), fixed in `paris_erp/history_guard.py` (be056d7, 5ddcc8f,
  3d1b55f; hooks appended, not replaced).
- Test-only changes with their D-072 reasons in the commit messages: a21cd88, 9db4553, 722c28c, 966de6a (none weakens a check; 722c28c and
  966de6a make checks stricter).
- CI on fa1b642: paris-features 49172893111 green (h1 239/239, h1b 152/152, h1c 208/208, unit PASS); paris-erp 49173688339 green and
  paris-pos-api 49173690390 green.

Left
- (Answered by Michael, D-114, 15 Dec 2026: accountants see every branch only with the owner's ACC-ALL-BRANCHES permission; built above.)
- Michael: no back-office role reads Item Price on this site (only PARIS Cashier, Purchase Master Manager, Sales Master Manager): intended?
- On merge: every feature branch re-runs the three H1 files (list in docs/reviews/H1.md) and adds its new doctypes to them;
  paris-f-version-guard's four Customer-history positive controls must move to a doctype a System-Manager-only user may read (D-072).
- Set H1 done in agent/queue.json on main (left to the session that started this build).

Not tested
- Administrator over HTTP; a rendered PDF (no engine in CI); Document Share Key routes; Gift Card, Cash Move, Return Approval, POS
  Opening / Closing, Comment / Communication / logs; OAuth / API-key requests; concurrency; the feature branches' doctypes.
