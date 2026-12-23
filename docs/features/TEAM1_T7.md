# TEAM-1 piece T7 (D-139): customers, marketing and strategy, learning mode, 23 Dec 2026

Branch paris-f-team-t7 (from paris-f-team-t6). Tests first on paris-f-team-t7-red and paris-f-team-t7b-red.

## Step 1 (built)
- **Learning mode**: CU2, MK1, MK3 and SG2 are learning checks (design 2.4). Their cards stay on the screen only: never to be told, never in
  the morning message, an urgent notice or a merged one, and their results never decide «كله تمام» nor the «ما قدرتش أراجع» line.
  Learning is fixed per check for now; the design's per-manager learning switch is a setting still to come.
- **CU1**: open reservations (F21) past their pickup date, one standing card per branch: the count, the deposits held and the oldest date;
  no customer name or phone (the same "late" as the reservation's own alert: status Open, pickup date before today).
- **SG1**: last month's branch ranking (F33): how many branches rose and fell against the month before; the owner's alone (its scores hold
  cost). No card when nobody moved or the month before had no sales; uncosted sales stay a note, as on the ranking screen.
- **Catch-up (all weekly and monthly checks)**: a check missed on its day now runs when it has had no good run since its period began (the 1st;
  the last Saturday). Before, a run up to 31 days back could make a missed 1st wait weeks.

## Not built yet
CU2, MK1, MK2, MK3 and SG2: their sources are gated screens whose reading cores must be split out first (F28, F27), and SG2 needs rent and
budget figures he types in.

## Independent review (23 Dec): none High, 4 Medium, Lows
Fixed with tests first: the catch-up rule; no SG1 card without a move; learning left out of the morning state and the notices; the tests now
use a real learning card and compare SG1 with the ranking screen.
