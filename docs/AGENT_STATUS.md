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

## D-118 (Michael, 15 Dec) and R29 (free Gemini on the pre-fix F29 packet), 15 Dec — Claude Duet

Done
- D-118: a PARIS Permission Rule (Grant / Ask / Block) naming a branch is set only for a branch the person works in (`[NOT_HIS_BRANCH]`, on
  insert and on change; deleting stays possible); a rule with no branch and a chain-wide person (accountant) unchanged. One definition,
  `permission_rules.works_in_branch`, shared with the inbox's `_decide_ask` (same as cab583c). Tests first: red 49547453589 (0dac2aa), code
  0b65a5a. Checks `d118_*` (f29, in process) and `d118_http_*` (f29g, real HTTP).
- R29: each claim tested on the current code; results, check names and the calibration score (1 of 3 known bugs found, plus 2 new minor
  defects) in `docs/reviews/R29_free_gemini_calibration.md`. Proven and fixed (559ffe1, red first in 49548959857): claim 5 (the reminder's
  once-a-day guard is now its own audit row `approval_inbox_reminder`, not message text), claim 6 (decide logs the POS-Profile branch of a
  cash move), claim 4.2 edge (a rule of an earlier User record is not renewed into a Grant that never applies: `ASK_RULE_EDIT`). By design:
  4.2 for an expired rule (history kept in the audit log), 4.1/4.3. Disproven: 10 (no aware datetime path), 8.3 (no unintended commit).
- Green: paris-features 49550756837 (3b276e6: f29 114/114, f29g 62/62, unit PASS); paris-erp 49552603906 and paris-pos-api 49552608256 green (3b276e6).
- No existing check changed; refund_checks now returns its refund (for a positive control); the claim 5 checks run inside the reminder block,
  before its own checks.

Left
- **Carry D-118 to every branch's permission_rules at merge**: `permission_rules.py` (`works_in_branch`) AND the PARIS Permission Rule
  controller (`paris_permission_rule.py`, its NOT_HIS_BRANCH check) are copied across feature branches; take this branch's versions, and
  re-run each branch's runtime tests: any fixture that makes a rule for a branch its person does not work in must list him on that branch first
  (D-072, with the reason in the test).
- R29 claims 1, 2, 3, 7, 9, 11: their text was not available here; the review lists the checks covering each F29 dependency; match them
  when the text is given.
- Open for Michael: D-118 as built also refuses CHANGING an old rule of a branch the person left (he can delete it).
- D-114 (accounts roles' all-branch view as a permission, paris-h-cross-surface) may change who is "chain-wide"; works_in_branch follows
  branch.is_restricted, so it follows D-114 once merged; re-run d118_chain_wide_accountant_rule_for_any_branch_control then.

Not tested
- A real cash move decided through the inbox (needs an open shift; claim 6 uses a TEST source of the same shape); the earlier-User-record
  state reached for real (written directly); two reminder runs at the same instant.

## T29 (RF29 t1) — four eyes through the owner approvals inbox, per source, over real HTTP (16 Dec) — Claude Duet

Done
- `tests/paris/t29_runtime_attacks.py` (suite paris_t29) and `tests/paris/test_t29_four_eyes.py`, tests first (5973498). Per source: a granted
  delegate (APR-VIEW + APR-DECIDE) sees his own item in the inbox, is refused approving it with the source's own four-eyes refusal, the item
  stays unchanged, and a second delegate with the same roles and grants approves the same item (positive control). Results and method:
  `docs/reviews/T29_four_eyes.md`.
- Refund: DISPROVEN (refused by `decide_return_approval`, "cannot approve your own request"). Cash move: DISPROVEN (a real cash move from an
  open shift; refused by `approve_cash_move`; the other delegate approved it for real, Journal Entry posted). No code changed.
- Red runs 49755401519 and 49757599781 were setup only (D-057 RA-15 and D-032 refused the first delegates' roles); fixed in the test
  (1c12b4b, bad28ed); no check weakened. Green paris-features 49758910588 (bad28ed: t29 19/19, f29 114/114, f29g 62/62, unit PASS).

Left
- After paris-f-expenses, paris-f-auto-po and paris-f-discounts merge: the t29 checks for expense, purchase order and discount run by
  themselves (today an INFO "NOT TESTED" line, no CHECK).
- Purchase order, by code reading only: `auto_po.before_submit_purchase_order` checks APO-APPROVE and not who made the draft; the t29 check
  is expected to FAIL once merged. If it does, the fix belongs in that source's own method on paris-f-auto-po (open question for Michael:
  is four eyes his rule for purchase-order approval?).

Not tested
- Expense, purchase order, discount ask (sources absent on this branch). Reject paths. The refund path of a branch manager (he cannot read
  refunds at all).
