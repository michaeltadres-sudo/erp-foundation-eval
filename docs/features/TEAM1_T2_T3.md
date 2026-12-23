# TEAM-1 pieces T2 and T3 (D-139), 23 Dec 2026

Branches: paris-f-team-t2 (from paris-f-team), paris-f-team-t3 (from T2). Tests first on paris-f-team-t2-red and paris-f-team-t3-red .. t3e-red.

## T2: the «فريقك» desk page
`/desk/paris-team` (roles PARIS Owner, System Manager; the data stays owner-only on the server): the summary, the 11 managers, open cards with
their actions (POST from a press only, `expected_state` sent), the closed list, an offline line (cards taken off, last update time only), a refused
state. Owner home: a «فريقك» link with the open-card count (count only). Independent review: 1 Medium (refused state), Lows fixed.
Pictures with fake data: not possible from the build container (browser download is closed there); they come with the trial copy.

## T3: the finance and purchasing managers
Built: FI1, FI2, FI3, FI4, FI5, FI6, FI7, FI9, ST5, ST6, PU1, PU2, PU3, PU4. Not built yet: FI8 (its source is a gated function; the reading core
must be split out first) and PU5 (needs last month's grades kept). A check whose function is not written shows «لسه ما اتبناش», never fine.

Choices against the design table, for review:
- FI9 runs daily (the design says monthly; a run on day 1 could never see day 5) and checks every month since the switch-on, at most 3.
- FI4 is a standing card per branch while any customer is overdue; a new message only when it grows (2.6 worth_telling_again), not a new card.
- FI2's "confirmed with a difference" is standing while the difference is not booked to anyone (then it closes), not one-off.
- PU1 to PU4 headlines name the supplier: under 2.6 (a) their messages go as notice-only text.

Independent review (23 Dec): 1 High (FI9 closed an open month on days 1 to 4), 1 Medium (FI7 closed on an empty list with uncosted sales),
Lows (FI1 cancelled closing, FI2 rounding, PU1 label, runtime checks too loose): all fixed with tests first.
