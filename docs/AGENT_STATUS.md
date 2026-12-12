# AGENT STATUS: F37 POS discounts (branch paris-f-discounts, base paris-audit d51a473)

## Done
- Fixed-amount discounts (line per piece, invoice total) next to the existing % discounts, in the cashier API (online and offline)
  and the cashier screen (numpad modes, approval box).
- Invoice discount spread over the lines in whole piastres into one net rate per line (no ERPNext document discount), so FIFO
  margin, F5 commission and returns use the net price; a return refunds the net price.
- Owner caps per role (cashier / branch manager), % and amount, per line and per invoice (POS Profile, permlevel 1, owner-only,
  reason, logged); price floor = cost x PARIS Settings discount_floor_cost_percent (default 100, owner-only).
- Approval above the cap: manager PIN at the till (hash only, lock after 5 wrong) or the approvals inbox (request -> decide -> use
  once, bound to the sale); reasons from the owner's PARIS Discount Reason list; no self-approval, own branch, approver's own caps;
  floor approvals owner-only by default.
- D-097 actions DISC-GIVE / DISC-APPROVE / DISC-FLOOR-APPROVE / DISC-REPORT; daily discount report per branch / cashier /
  salesperson with D-034 / D-036 money rules; audit events for F15.
- Tests: tests/paris/test_discount_logic.py (pure) and tests/paris/f37_runtime_attacks.py (runtime, attack tests).
- Docs: docs/features/F37.md.

## Left
- Phone screens for the approvals inbox, the request flow at the till, the report and the PIN setting (API methods exist).
- Per-person numeric caps (D-061) with the permissions screen.
- Notifying the approver of a pending request.

## Merge notes
- F5 (paris-f-salesteam): see docs/features/F37.md "Merge points with F5" (api/pos.py _build_and_submit, bootstrap, _review_draft,
  paris_pos.js payload map; hooks.py and custom_field.json only append; permission_rules.py identical).
- hooks.py: the F37 block appends to before_request / auth_hooks / DocShare / Version hooks and inserts permission_rules.flush_asks
  into after_request only if absent; other branches adding the same lines must keep a single copy.

## Not tested
- The cashier screen in a real browser (JS checked with node --check only; old UI tests not re-run here).
- after_auth with an API key / token session; approval expiry after 2 hours (logic only); a leftover piastre at runtime.
