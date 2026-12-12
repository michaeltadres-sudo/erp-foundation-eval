# AGENT STATUS (branch paris-f-margin, from paris-audit d51a473)

## F24 WEEKLY GROSS MARGIN (D-085) — Claude Duet, 12 Dec 2026

Done
- `margin_logic.py` (pure) + `margin.py` (Frappe): `get_margin` per item / category / supplier / season / branch / salesperson; this week,
  last full week, month to date, each vs the same days of the period before; flags LOSS / LOSS_SALES / BELOW_MIN and the flagged items list.
  Saturday 07:00 owner alert (no figure, WhatsApp queued Pending, once a week). Owner-only minimum margin `margin_min_percent` in PARIS Settings
  (permission level 1, default 0 = off, fresh reason, logged, own session + step-up once designated).
- D-097 action `MARGIN-VIEW`: owner only by default; Grant / Ask / Block per person, all branches or one. Fixed: branch staff and people who
  read no purchase cost never (even with a Grant, RA-15); D-036. `permission_rules.py` + PARIS Permission Rule copied from paris-f-cheques.
- Tests first: tests/paris/test_margin_logic.py (30 pass), tests/paris/f24_runtime_attacks.py (60 checks).
- CI on 7e5a824: paris-features 48996684933 green (unit PASS, f24 60/60); paris-erp 48996689239 green (40 PASS / 0 FAIL);
  paris-pos-api 48996691202 green (145 PASS / 0 FAIL). Earlier red 48996056439: one check of my own new test (an accountant's level-1 write is
  dropped by Frappe, not refused; value unchanged) corrected in 7e5a824.
- Docs: docs/features/F24.md.

Left
- Season and salesperson dimensions light up when paris-f-seasons (Item.paris_season) and F5 (Sales Invoice Item.paris_sales_person) are
  merged (merge points in F24.md). Phone screen: part of the mobile owner screens (API ready).

Not tested
- Season / salesperson grouping on a site that has those fields (this base has neither).
- Step-up refusal of the minimum-margin change in a real cookie session (the console is a bench session).
- REST route of get_margin (the gate is inside the function; tested by direct calls as each user).
