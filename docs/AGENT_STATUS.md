# AGENT STATUS (branch paris-f-approvals)

## F29 OWNER APPROVALS INBOX (D-086), built by Claude Duet from paris-audit d51a473

Done
- Tests first (commit aa6362d), then code (fd629fd): `approvals_logic.py` (pure registry), `approvals.py` (inbox / badge / decide, daily
  reminder), page `paris-approvals` (RTL, phone), PARIS Settings `approvals_reminder_hours` (owner only via limits.py), hooks (cron, settings
  validate, `permission_rules.flush_asks`).
- `permission_rules.py` and the PARIS Permission Rule doctype copied byte-identical from paris-f-cheques (D-097).
- `docs/features/F29.md` (sources, merge points, phone use, settings, permissions, tests, limits).

Left
- After each feature branch merges: run f29_runtime_attacks with it installed; fix adapter names if that feature changed them.
- Advances feature does not exist; its source is a placeholder.

Not tested
- Real decisions through the expense, cheque, discount, stocktake, transfer, PO and cash-move adapters (features not on this base / cash move
  needs an open shift). Only refunds and permission requests are decided for real here, plus a fake source with its own rules and step-up.
- The page in a browser (JS not run in CI).

## V29 — Gemini's second-opinion notes on F29 (13 Dec), each claim proven or disproven by real tests

Done
- `tests/paris/f29g_runtime_attacks.py` (57 checks), in process and over **real HTTP** (password login per user to the site's gunicorn),
  written first (red run 49162452595 on 9889d58). Results and check names: `docs/reviews/F29_gemini_claims.md`.
- Claim 1 (security: a delegated manager of branch A sees / decides a branch B item of a source with no branch field): DISPROVEN with real
  PARIS Cash Moves of branch B and without any POS Profile, and a branch B refund; no change.
- Claim 2 (an Ask approval grants a branch the person does not work in): PROVEN, fixed (cab583c): `NOT_HIS_BRANCH`, the request stays open
  and can be rejected; chain-wide persons unchanged.
- Claim 3 (double tap): PROVEN for permission requests (2 rules / 2 answered events), fixed (cab583c) with row locks and locking re-reads;
  DISPROVEN for a real refund (its own lock already gave one decision), and the inbox now locks document items too.
- Claim 4 (name 'X ' or other case matches the row, logged under another reference): PROVEN, fixed (cab583c): only the exact stored name is
  decided and logged (`BAD_PAYLOAD`).
- f29 runtime setup (86c3878, D-072): its manager is listed on a TEST POS Profile of branch A before his requests; no check changed.
- CI green on cab583c: paris-features 49163314522 (f29 70/70, f29g 57/57, unit PASS), paris-erp 49163969570, paris-pos-api 49163971519.

Left (Michael)
- Visible change: approving from the inbox an Ask for a branch the person does not work in now answers `NOT_HIS_BRANCH` (he rejects it, or
  first lists the person on that branch's POS Profile). Should the PARIS Permission Rule screen refuse such a branch rule too (today he can
  still make it by hand; D-097 says a rule never opens another branch)? Should an owner-enabled PARIS Branch Authority count as "works in"?

Not tested
- Claim 1 for the sources not on this base (expenses, cheques, discounts, stocktake, transfers, purchase-order drafts, advances): rerun f29g
  after each merge; the purchase-order source has no PARIS branch query condition.
- A cash move decided for real through the inbox (needs an open shift); more than two taps at once; a deadlock between answers to two
  different requests at the same instant; Administrator over HTTP; the page in a browser.
