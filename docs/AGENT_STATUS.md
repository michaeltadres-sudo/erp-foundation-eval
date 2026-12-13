# AGENT STATUS (branch paris-h-cross-surface)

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
- Michael: Accounts Manager / Accounts User are chain-wide by holding the role (D-025); there is no per-person chain-wide grant on core
  (PERM-1 / D-097). Keep, or require an owner grant? (`design_d025_*` checks become refusals if so.)
- Michael: no back-office role reads Item Price on this site (only PARIS Cashier, Purchase Master Manager, Sales Master Manager): intended?
- On merge: every feature branch re-runs the three H1 files (list in docs/reviews/H1.md) and adds its new doctypes to them;
  paris-f-version-guard's four Customer-history positive controls must move to a doctype a System-Manager-only user may read (D-072).
- Set H1 done in agent/queue.json on main (left to the session that started this build).

Not tested
- Administrator over HTTP; a rendered PDF (no engine in CI); Document Share Key routes; Gift Card, Cash Move, Return Approval, POS
  Opening / Closing, Comment / Communication / logs; OAuth / API-key requests; concurrency; the feature branches' doctypes.
