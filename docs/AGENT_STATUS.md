# Agent status (branch paris-study)

## G1: feature gap audit (D-076 agent, 10 Dec 2026)

**Done**
- Wrote `docs/PARIS_FEATURE_GAP.md`. This was a study only: no code, no tests, and no other doc was changed.
- Part A lists 51 asked-for or designed items, each with a status and evidence:
  - 17 BUILT+TESTED: the whole cashier core, audit log, cost hiding, ledger postings.
  - 3 built in part: daily exceptions digest, credit limits, CI restore drill.
  - 2 BUILT NOT TESTED: D-075 on `paris-d075`, independent review FAIL.
  - 15 DESIGN ONLY.
  - 14 NOT STARTED.
- Part B is web research with URLs. It covers ETA e-receipt status, matrix buying, open-to-buy, markdown, ageing, size curve, replenishment, COD, payments and more.
- Part C lists the top 15 additions by value against effort, with effort, dependencies, risk, native vs `paris_erp` code, and the owner decisions in one list (C.2).
- Sources:
  - docs on `main`, `paris-study`, `paris-audit` and `paris-lab`;
  - code on `paris-audit` (`apps/paris_erp`, `tests/paris`);
  - D-075 code and review on `paris-d075`.

**Left**
- Michael to answer the C.2 decisions, starting with:
  - ETA e-receipt listing (with the accountant)
  - FIFO before the first stock move (D-F1, D-F8)
  - season naming
  - WhatsApp provider and budget (DM-15 vs DM-36)
- Update the master plan's R-04 ("cashier screen: none yet"). It is out of date compared with the ledger and the code; the lead does this on `main`.
- Each Part C item needs its own task: tests first, green lane, fake data.
- Not verified by this audit:
  - the 2026 ETA phase lists;
  - WhatsApp per-message rates in EGP;
  - whether the community ETA app has been fixed for v16 since run 45711066549.
