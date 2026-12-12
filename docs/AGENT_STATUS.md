# AGENT STATUS (branch paris-f-branch-rank, from paris-audit d51a473)

## F33 MONTHLY BRANCH RANKING (D-086) — Claude Duet, 12 Dec 2026

Done
- `branch_rank_logic.py` (pure) + `branch_rank.py` (Frappe) + phone page /desk/paris-branch-rank «ترتيب الفروع الشهري»: per branch net sales,
  growth vs last month and same month last year, gross margin (FIFO stock ledger, as F24), average ticket, pieces per invoice, returns %, POS
  closing cash differences; stocktake (F4), expenses (F12), cash handover (F25), dead stock (F19) and attendance (F32) by feature detection
  (NOT_AVAILABLE notes on this base). Ranking with per-figure points, Arabic summary of what improved / worsened, chain summary for the owner.
  Monthly owner alert the 1st 08:00 (no figure, WhatsApp Pending, once a month).
- D-097 actions RANK-VIEW-ALL (owner only), RANK-VIEW-OWN (branch manager, per branch), MARGIN-VIEW (shared with F24). Fixed: branch isolation
  (a manager sees only his card and position, never another branch, score, points, margin or cost, whatever his rules), cashier, Guest, D-036.
  `permission_rules.py` + PARIS Permission Rule copied byte-identical from paris-f-cheques.
- Tests first: tests/paris/test_branch_rank_logic.py (38 pass), tests/paris/f33_runtime_attacks.py (64 checks).
- CI on 2aa9d65: paris-features 49001874869 green (unit PASS, f33 64/64).
- Docs: docs/features/F33.md.

Left
- Attendance lights up when F32 provides paris_erp.attendance.branch_month_rates; F4 / F12 / F19 / F25 figures when merged (merge points in F33.md).

Not tested
- Stocktake, expenses, cash handover, dead stock and attendance figures on a site that has those features (this base has none).
- A real POS closing with a cash difference (the check only proves 0 without closings).
- REST route of get_ranking and the phone page in a browser (the gate is inside the function; tested by direct calls as each user).
