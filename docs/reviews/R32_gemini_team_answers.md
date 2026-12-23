# R32: Gemini's second answer on the management team, step 1 (23 Dec 2026)

Michael pasted 7 claims (08:44Z, 23 Dec) on the step-1 packet (`R31_team_step1_review_packet.md`). Each is answered against the code on
`paris-f-team-t6s` (the line carrying T1 to T7). Tests first: `paris-f-team-r32-red` (072974c); fix: `paris-f-team-r32` (9e5ac0a).

| # | Claim | Verdict | What was done |
|---|---|---|---|
| 1 | The request hook is fail-open; the doctype JSON gives System Manager read | **Not confirmed** (one part hardened by tests) | An exception in `refuse_request` is not swallowed: it ends the request with an error (fail closed). The JSON read row is metadata only: every read also passes `has_permission` (owner only) and `permission_query_conditions` (`1=0` for anybody else), so a route the hook does not name still returns nothing. Already proved by `a2_list_empty_*`, `a2_get_refused_*`, `a2_count_zero_or_refused_*` for cashier, manager, accountant, System Manager and a plain user. Added (D-072, no old check changed): child rows and events through their parent (`parent_doctype`), the run list and `reportview.get_count`, for the same users (`r32_c1_*`). Administrator skips Frappe's permission layer by design; once the owner is designated the request hook refuses him (`a2_request_route_refused_administrator`). |
| 2 | One lock for the round and the sweep: a long round drops urgent sweeps | **Partly true, by design (review M5)** | A sweep that finds the lock busy returns without moving its cursor, so the next sweep after the round reads the same window again: the urgent card is late by the round's length (minutes), never lost. The round itself reads ST1 over 7 days. One lock is kept on purpose: two writers of the same new card at once was the M5 finding. |
| 3 | The sweep moves its cursor even when a check failed or ran out of time | **Confirmed, fixed** | The cursor moves only when every urgent check finished (`outcome != failed` and `complete`); a held cursor reads at most one day back. Tests: `r32_c3_a_failed_sweep_keeps_the_cursor` (ST1 made to fail), `r32_c3_a_clean_sweep_moves_the_cursor_positive_control`, static `test_r32_a_failed_sweep_keeps_the_cursor`. |
| 4 | «شغّلهم دلوقتي» spends the 10 minutes when the round was busy; two taps at once | **First part already fixed (R31 claim 2); second harmless** | A busy tap gives the stamp back (`run_now`). Two taps at the same moment can both pass the check, but the lock lets only one round run; the other answers busy. |
| 5 | People rows deleted and inserted without a lock; key truncation | **Not confirmed** | The delete and the inserts are in the same transaction, under the card row's `FOR UPDATE` (`upsert` / `_locked_open`); another reader sees the committed rows, never the empty moment (MariaDB repeatable read). A 128-bit key over our own fields is ample (no attacker chooses it). |
| 6 | Source parity | No finding | — |
| 7 | Late / missed round, all clear | No finding | — |

Not done: claim 2 stays by design; if a round ever runs long on the real site, the sweep can get its own lock for ST1/RI5 (a design change, after the trial copy shows real round times).
