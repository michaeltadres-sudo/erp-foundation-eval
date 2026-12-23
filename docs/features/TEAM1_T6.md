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

## Step 2 (built)
- **SA2**: a branch's discounts yesterday 15% or more of the list value (sold + discounted, as F15 measures an invoice), with sales of 2,000
  or more; the daily report's discount and sales blocks. Same branch rule as SA1.
- **RI3**: a single return of 1,000 or more (High, about its cashier, seen by the sweep at once), and a finished branch-day with 5 returns or
  more or returns of 20% of sales or more (Medium). Fact time = the return's creation.
- **One problem, one card**: the checks run in the order ST1, FI1, FI2, RI3, SA2, then RI1, then EX1. An RI1 finding is held by an SA2 card of
  its branch and day (unusual discount), or by owner cards that hold every one of its documents, and only by a card of the same or higher
  severity; a held finding is added to the holding card (its evidence and people), and an RI1 card made for it earlier closes as held. One-off
  owner cards of RI1's 7-day window hold their documents even once closed. Many cancellations are never held by RI3 (they count cancelled sales).
  Known limits: an anomaly's day follows its creation and offline sales synced later can miss the match (a second card, never a lost one);
  evidence is capped at 20 documents per card.

Step 2 review (23 Dec): 2 High (RI3 judged unfinished days; held findings were thrown away and could hide a higher one), 3 Medium (closed
owner cards held nothing; an earlier RI1 card stayed open; a runtime check could not fail), Lows: all fixed with tests first.

## Step 3 (built): the staff view (design 2.7)
Branch paris-f-team-t6s (on top of T7). `team.my_cards` opens to TEAM-VIEW holders (a new D-097 action: default the branch manager, the
owner's to change per person and branch; TEAM-ASSIGN is the owner's). The doctype stays the owner's.
- Only a branch-restricted reader, for his own branches where TEAM-VIEW is Grant. Chain-wide staff and the D-036 readers are refused; a GET
  logs the refusal and never queues an ask to the owner.
- Each card also needs its source's own D-097 action for that branch (table `STAFF_SOURCE`, from the design's Needs column; ST1 uses
  STK-REVIEW, stricter than the STK-VIEW written in the design). Never a chain card, a cost card, an owner-only or learning check, or a card
  about him (people compared without case). Open cards only.
- The card he gets has no amount, no people and no cost figure; a held anomaly shows only on RI1 (ANM-VIEW).
- No card at all during his own open shift (blind count, the daily report's rule); stock cards are hidden from a named counter of an open
  count of that branch.
- The desk page stays the owner's for now: staff read through the endpoint; their page comes with assignment (TEAM-ASSIGN, EX3).
Open for him later: ST5 is about the sending branch's person; the receiving manager who has not confirmed still sees it.

Step 3 review (23 Dec): none High, 3 Medium (people ids compared exactly; a cost finding absorbed into a plain card; stock cards for a counter),
Lows (order of TEAM-VIEW and the blind rule, an ask queued by a GET, closed history readable): all fixed with tests first.

## Not built yet
SA3 and HR3 need their sources' reading cores split out; EX3 comes with assignment; the staff view (TEAM-VIEW) is step 2.

## Independent review (23 Dec): 1 High, 4 Medium, Lows
High: SA1 did not mark skipped branches (no closing, open sync issue) as not checked. Medium: SA1 returned no checked set; RI6 counted routine
events and the owner's own rows; HR2 counted Sales People outside F5; the runtime test could not reach the SA1 and RI6 card paths (C-O2).
All fixed with tests first. Noted for the staff view: HR2 is a chain card; a branch manager must not see it.
