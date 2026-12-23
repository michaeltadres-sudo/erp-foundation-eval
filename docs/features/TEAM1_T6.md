# TEAM-1 piece T6 (D-139): sales, staff and risk managers, 23 Dec 2026

Branch paris-f-team-t6 (from paris-f-team-t4). Tests first on paris-f-team-t6-red and paris-f-team-t6b-red.

## Step 1 (built)
- **SA1**: a branch's net sales yesterday under 60% (Medium) / 40% (High) of its 4 same weekdays before, with an average of 2,000 or more over at
  least 3 of them; the daily report's own sales block on the same invoices. A branch with no closing that day, or with an open sync issue on its
  tills, makes no card and is named as not checked (its day may still miss sales). A weekday with no sale at all is left out of the average.
- **HR1**: branch attendance this month under 85% (F32 `branch_month_rates`, the rate F33 ranks with). Saturday, standing per branch and month.
- **HR2**: from day 3, F5's branch salespeople with no target this month, one chain card (a count). Daily (the design's monthly run on day 1
  could never see day 3).
- **RI4**: open sync issues after a till reconnects, one standing High card per till. A silent till is seen only as no closing or no sales.
- **RI6**: yesterday's exceptions and refused attempts, owner only. Left out: routine events (an exchange at the till, his own second-factor code,
  a privileged sign-in, an own password change, an approved return executed) and his own rows. The card names this subset; the digest screen
  counts every row.

## Not built yet
SA2 (discounts) and RI3 (big returns) need the "one problem, one card" rule (2.4: ST1, FI1, FI2, RI3, SA2, then RI1, then EX1) so that RI1 does
not repeat them; SA3 and HR3 need their sources' reading cores split out; EX3 comes with assignment; the staff view (TEAM-VIEW) is step 2.

## Independent review (23 Dec): 1 High, 4 Medium, Lows
High: SA1 did not mark skipped branches (no closing, open sync issue) as not checked. Medium: SA1 returned no checked set; RI6 counted routine
events and the owner's own rows; HR2 counted Sales People outside F5; the runtime test could not reach the SA1 and RI6 card paths (C-O2).
All fixed with tests first. Noted for the staff view: HR2 is a chain card; a branch manager must not see it.
