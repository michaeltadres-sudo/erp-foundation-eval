# R31: Gemini's reviews of the two R31 files, and the answers (23 Dec 2026)

## R31_team_step1 (TEAM-1, step 1 of 8)

| Claim | Answer | Change |
|---|---|---|
| 1 A stocktake card can close as decided_and_seen before he saw the decided state | accepted. housekeeping() read the live stocktake status and only asked whether «شفته» was set. Safe when the stock check ran first in the same pass, not otherwise: a «شغّلهم دلوقتي» of one manager without the stock check, or a stock check that failed and rolled back | paris-f-team: a card closes only when the card itself holds the same decided status (put there by the stock check, which clears an earlier «شفته») and he saw it since. Tests first (red branch paris-f-team-red): pure test_stocktake_waits_until_the_card_shows_the_decision; runtime r31_c1_housekeeping_alone_keeps_it_open, r31_c1_a_run_without_the_stock_check_keeps_it_open, r31_c1_the_card_shows_the_decision_and_waits_for_him, r31_c1_seen_after_the_decision_closes. Old pure test given the third argument (D-072: every old assert keeps its meaning) |
| 2 run_now writes the 10-minute stamp before the lock; a busy answer still blocks him 10 minutes | accepted (minor) | a busy answer puts the earlier stamp back, unless another tap that did run wrote a newer one. Runtime r31_c2_busy_says_busy, r31_c2_after_busy_he_can_run_again_at_once |
| 3 morning_round's summary has no open-card count, unlike overview() | accepted (minor): the run row could say all_clear while older cards were open | the summary counts the open cards, as overview() does. Runtime r31_c3_round_with_open_cards_is_not_all_clear |
| Category 1 note: the other three team doctypes' JSON not shown | they carry the same guards (static test test_doctypes_have_no_write_right_and_one_unique_open_key covers all four) | none |

## R31_hidden_modules (the modules features 1 to 5 depend on)

Gemini marks every open point of R30 features 1 to 5 as holding, except one claim.

| Claim | Answer | Change |
|---|---|---|
| 1 cost_guard.sees_cost returns True for Administrator after an owner is designated | accepted as his decision, not a fault: D-059 (3 Dec, Michael): the Administrator account is trusted and held only by him, attacks that need Administrator are accepted residual risk, no hardening aimed only at Administrator; D-041 (30 Nov): Administrator and full System Manager accounts stay under his sole control, the technician gets PARIS IT. He confirmed it again on 23 Dec («حساب مدير النظام قولنا هنخليه لي»). PARIS's own screens already close cost to Administrator once an owner is designated (anomaly / supplier_watch viewers, margin, damaged, stocktake). Still checked on a real site: the exemption is Administrator's alone, so the PARIS IT role and a non-owner System Manager get no purchase cost (probe branch paris-probe-cost-admin, not for merge) | none to sees_cost |
