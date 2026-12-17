# Agent status (paris-audit-basereg)

## BASE-REG (17 Dec 2026): the 18 red checks of the full regression on paris-audit itself

Full record: docs/reviews/BASE_REG.md.

**Done**
- Diagnosed all 18 FAIL lines of run 48461556096 (and paris-integ 49856506479) from the logs and from history runs back to 30 Nov.
- Verdicts: no real security regression. 3 real open findings that were never green (T01, T02, X01: WP6, deferred by D-043(6) / D-057(8)); 7 test teardown
  faults (RBZ x2, RCZ, RDZ x2, RD00 race run, RD_Y1) fixed in the test harness; 7 stale expectations of byte-identical reviewer files after owner decisions
  (RB_REC x2, RB6b x2, RC_B01, RD00 first run, RB13a first run), each covered by a PASS check of the current behaviour; 1 intermittent fail-closed step in the
  d4189bf rollback drill (RA13_browser).
- Test harness: tests/paris/d041_fixtures.py carries the 6 listed pre-D-066 bench lowerings of reviewB/C/D through the real D-066 approval and shares the used
  owner-code register around it (D-072 note in the file); tests/paris/test_base_reg_harness.py (21 pure tests, written first and red first).
- No application code changed.
- Runs on this branch: narrow 50012239573 (36564a1), narrow 50030596740 (8f9e759), final full regression 50030615765 (8f9e759: 1227 PASS / 10 FAIL, the 10 = T01, T02, X01 + the 7 stale
  expectations), paris-erp 50030619610 (112 PASS), paris-pos-api 50030623349 (131 PASS), paris-features 50030626672 (unit PASS).

**Left**
- T01 / T02 / X01 need Michael's decision (WP6).
- The 7 stale expectations stay red in the full regression until a workflow change records them (agents cannot edit workflows; decision needed).
- Merge into paris-audit and paris-integ (lead).

**Not tested**
- paris-integ with this change (no push there). RA13_browser root cause in the old d4189bf page script.
