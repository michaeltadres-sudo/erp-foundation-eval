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
