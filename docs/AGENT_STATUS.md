# AGENT STATUS (branch paris-reports)

## F20 MORNING OWNER SUMMARY ON WHATSAPP (D-084), built by Claude Duet on top of T3 (0f08151)

Done
- Tests first (`tests/paris/test_morning_summary_logic.py`, `tests/paris/f20_runtime_attacks.py`, commit ad6563a), then the code (6e45ce0):
  `morning_summary_logic.py` (pure), `morning_summary.py` (sources with feature detection, owner-only settings guard, once-a-day queue under a
  lock, owner-only row guards on every route), PARIS Settings section «ملخص الصباح على واتساب», `owner_only` on PARIS WhatsApp Message, desk page
  `paris-morning-summary` (preview), scheduler every 15 minutes. Queued only (Pending), never sent.
- `docs/features/F20.md`: what it does, phone use, settings, D-097 table (fixed owner-only, D-036), merge points of F25 / F15 / F7 / F10 / F19 /
  F4 / F12, tests, limits.
- T3's tests unchanged.

Left
- Sending (official WhatsApp decision). The future sender must read rows with `frappe.get_all` and set `frappe.flags.paris_whatsapp_sender`.
- The F25 / F15 / F7 / F10 / F19 / F4 / F12 numbers go live only when those branches are merged with this one.

Not tested
- The readers of F25 / F15 / F7 / F10 / F19 / F4 / F12 against their real doctypes (not on this branch; skipped-cleanly is tested).
- The real scheduler firing at the owner's time (the job function is tested with a fixed time); the step-up prompt on a settings change in
  enforce mode with a designated owner (the change is refused to Administrator after designation; the owner's own step-up path is limits.py's,
  already tested there); the page rendered on a real phone; HTTP-level requests (the route guard is tested with the request shapes directly).

## T3 DAILY BRANCH REPORT, built by Claude Duet (D-094 / D-108) from paris-audit d51a473

Done
- Tests first: `tests/paris/test_daily_report_logic.py` and `tests/paris/t3_runtime_attacks.py` (commit ce343ee), then the code.
- `daily_report_logic.py` (pure), `daily_report.py` (gate + reads), desk page `paris-daily-report` (Arabic, RTL, phone), hook
  `permission_rules.flush_asks`; `permission_rules.py` and PARIS Permission Rule copied byte-identical from paris-f-cheques (D-097).
- `docs/features/T3.md`: what it does, phone use, D-097 table, tests, limits.
- Local: 124 pure tests pass; `audit_static.py` 4 PASS; ruff clean.

Left
- WhatsApp sending of the report (waits for the official WhatsApp decision, D-067); no scheduled daily snapshot.
- Partners' phone access (D-048): a person who is neither owner nor branch manager needs a role plus an owner grant (open for Michael).

Not tested
- Card / other payment modes and gift-card or cash-move amounts inside a real closing (only Cash used in the runtime run); a shift closed after
  midnight; many branches at scale; the page rendered on a real phone (only the server and the page's access are tested); HTTP-level type
  validation of the parameters (the runtime test calls the method directly).
