# R29 — free Gemini on the F29 packet (pre-fix code, cab583c^): calibration and claims proven / disproven (15 Dec 2026)

Branch `paris-f-approvals`. Gemini (free plan) reviewed the F29 owner approvals inbox as it was BEFORE the V29 fix (cab583c^), a calibration
packet with three bugs we already knew. Each of its claims was tested here against the CURRENT code (after cab583c) with real runtime checks
on a real ERPNext 16.60.0 / Frappe 16 site (fake data only), written before any fix. This is a second opinion only; it does not replace the
D-072 independent review.

Test files: `tests/paris/f29_runtime_attacks.py` (`CHECK paris_f29 c*` in process, as each user with `frappe.set_user`),
`tests/paris/f29g_runtime_attacks.py` (`CHECK paris_f29g c83_http_*`, real HTTP with a password login), `tests/paris/test_f29_approvals.py`
(pure). The same branch also carries D-118 (Part A below).

## Evidence runs (paris-features)

| Run | Head | Result |
|---|---|---|
| 49547453589 | 0dac2aa (D-118 tests only) | red: the D-118 refusals FAIL (rules for another branch stored), every other check PASS |
| 49548959857 | d6c45c7 (D-118 code + R29 tests, no R29 fix) | D-118 all PASS (in process and HTTP); R29: **4 FAIL** (claims 5, 6 and the 4.2 edge) -> PROVEN; unit PASS |
| 49550473422 | 559ffe1 (R29 fixes) | cancelled by the next push (one more positive control, no code change) |
| 49550756837 | 3b276e6 (fixes + the claim 6 HTTP control) | **green**: f29 114/114, f29g 62/62, unit PASS (181 checks, 0 FAIL) |
| paris-erp 49552603906 / paris-pos-api 49552608256 | 3b276e6 | **green** / **green** |

## Calibration score

The packet held three known pre-fix bugs:
1. an Ask approved for a branch the person does not work in creates a Grant there (V29 claim 2) — **not found** by Gemini (its 4.2 is about
   an expired rule of the asked branch, not about the person's branches);
2. a double tap creates two Grant rules / two answered events (V29 claim 3) — **found** (its 8.2; 8.1 is the document-item race of the same
   lock problem);
3. a padded name or another letter case decides the real item but logs another reference (V29 claim 4) — **not found**.

Score: **1 of 3 known bugs**. The coordinator's reading is confirmed, with the limit that the wording of 8.1 / 8.2 was not in this task's
brief; the mapping rests on the brief's summary. Besides, Gemini found **two real defects we did not know** (claims 5 and 6, minor) and its
4.2 led to a third, an edge case (below). It made two wrong claims (8.3 and 10), both of the "a library call might..." kind, as in RF24.

## Claim by claim

### 4.2 — approving an Ask overwrites an expired / non-live rule of that branch (a Block becomes a Grant): **fact TRUE, BY DESIGN for an expired rule; an EDGE defect PROVEN and fixed**
- Fact (`c42_setup_an_expired_block_counts_as_none`, `c42_fact_approving_renews_the_owners_expired_block_as_a_grant_for_today`, PASS in
  49548959857): the owner's Block for branch A that ended yesterday counts as no rule (`permission_rules.decide` gives the general Ask);
  approving the person's Ask for branch A renews THAT rule as `Grant`, valid today only. An expired Block is no longer in force, so this is the
  intended "a Grant for that branch, today only" (D-097 / F29), not a loosening.
- History is not lost (`c42_the_old_block_stays_in_the_audit_log`, PASS): the rule's own audit rows keep the Block — the creation row (after =
  Block, its reason, its end date) and the change row (before = Block, after = Grant, the inbox's note). Only the rule record itself shows the
  new values; the old reason and end date are in the audit log, not on the rule.
- A LIVE Block stops the approval (`c42_live_block_stops_the_approval` `[ASK_RULE_EDIT]`, `c42_live_block_unchanged`, positive control
  `c42_request_under_a_live_block_can_be_rejected_positive_control`, all PASS before and after): `grant_plan` sees the live branch rule.
- **Edge defect PROVEN** (`c42_approval_never_reports_a_grant_that_does_not_apply`, `c42_rule_of_an_earlier_user_record_not_renewed`, FAIL in
  49548959857): a rule of that branch made for an EARLIER User record with the same id (R9-3: it never applies to the new record; the state was
  written directly in the test) was renewed as Grant; the rule keeps its old binding when saved, so the inbox answered "approved", the person
  was told so, and he was still asked (`decide` = Ask). Reaching this state needs a user deleted with force and re-created with the same id.
  **Fix (559ffe1)**: `_decide_ask` refuses with `[ASK_RULE_EDIT]` (delete the old rule on its screen, then approve); the old rule stays
  unchanged. Setup check: `c42_setup_a_rule_of_an_earlier_user_record_counts_as_none`.

### 4.1 / 4.3 — several open asks of the same person / action / branch: only the newest is shown; approving answers all and sends one notice: **BY DESIGN, confirmed**
`c41_only_the_newest_of_duplicate_asks_is_listed`, `c43_one_answer_covers_every_duplicate` (one answered event for each), `c43_one_rule_for_the_duplicates`,
`c43_one_notice_to_the_person`, `c43_the_older_duplicate_cannot_be_answered_again` (`[ALREADY_ANSWERED]`): all PASS in 49548959857, no change.
One answer covers the repeats of the same request (the person tapped twice); one notice is what he should get.

### 5 — the once-a-day reminder guard matches any message that starts with the reminder's words: **PROVEN and fixed**
`c5_another_sources_message_with_the_same_words_does_not_suppress_the_reminder` FAIL in 49548959857 (`scheduled() returned None`): a Pending
PARIS WhatsApp Message of another source, created today and starting with `PARIS - موافقات`, suppressed the owner's reminder of the day.
Setup `c5_setup_no_reminder_yet_today`; positive control `c5_the_reminder_is_still_once_a_day_positive_control` (a second run the same day
queues nothing). **Fix (559ffe1)**: the guard is the inbox's own audit row `approval_inbox_reminder` (written in the same savepoint as the
queued message, reference = that message), never the text of a message. The old reminder checks (`reminder_queued_once`,
`reminder_not_repeated_the_same_day`, ...) are unchanged; the claim 5 checks run inside their block, before them (D-072: nothing changed).
Note: on the first day after this change reaches a site, one extra reminder can be queued if the old code already reminded that day.

### 6 — decide() logs branch = None for a source whose branch comes from its POS Profile: **PROVEN and fixed**
Registry fact: `c6_fact_the_cash_move_source_takes_its_branch_from_the_pos_profile` (cash_move: `branch` None, `branch_from_profile` =
`pos_profile`). The listing gives the right branch (`c6_listing_gives_the_cash_move_its_branch_positive_control`), but the decision row had
`branch: None` (`c6_decision_logged_with_the_branch_of_its_pos_profile` FAIL in 49548959857, `[{'branch': None}]`). A real cash move cannot be
decided through the inbox in CI (its controller needs an open shift), so the check uses a TEST source on PARIS Cash Move with the registry's
own shape (`branch_from_profile`) and a fake approve method that writes nothing; the logging code under test is the inbox's. Positive control:
a refund (branch field) decided by the owner over real HTTP is logged with its branch (f29g
`c6_http_refund_decision_logged_with_its_branch_positive_control`; the in-process twin `c6_refund_decision_logged_with_its_branch_positive_control`
runs only on a site that already has a Sales Invoice when f29 starts, which the CI site has not). **Fix (559ffe1)**: `decide`
resolves the branch as the listing does (`branch_of_profile` of the item's POS Profile).

### 10 — age_hours(): naive vs aware datetime TypeError: **DISPROVEN (no path)**
Mixing an aware and a naive datetime does raise TypeError, both ways (`test_r29_claim10_mixed_naive_and_aware_is_a_typeerror_no_path_gives_it`,
pure). But nothing in the inbox passes an aware value: Frappe 16 `now_datetime()` is naive on the site (`c10_now_datetime_is_naive`), stored
datetimes read back naive (`c10_stored_datetimes_are_read_back_naive`), a string is cut to 19 characters and parsed naive
(`test_r29_claim10_age_hours_naive_values_work`), and every source's `on` is a Datetime column, `creation`, or the first of the month
(`c10_every_inbox_item_has_an_age_positive_control`). No defensive change. Limit: a string WITH an offset would be read as local time
(offset dropped); no source gives one.

### 8.3 — scheduled() calls frappe.db.commit(): **DISPROVEN (nothing unintended)**
A Frappe scheduler job runs in its own connection and transaction and the job runner commits after it anyway; in that transaction
`scheduled()` writes only its own rows (the desk alert, the queued message, now its audit row, or an Error Log). `collect()` only reads
(savepoints around each source). The function is not whitelisted, so no web request can run it inside its own transaction:
`c83_scheduled_is_not_whitelisted` (in process, `frappe.is_whitelisted`), positive control `c83_inbox_is_whitelisted_positive_control`, and
over real HTTP `c83_http_scheduled_not_callable` (403). The explicit commit is redundant, not harmful. Only a bench console caller (tests)
would have its own open work committed by it.

### 8.2 / 8.1 — double tap: **already PROVEN and fixed in V29** (claim 3, cab583c)
Covered by `c3_double_tap_approve_one_grant_rule_one_answered_event`, `c3_double_tap_reject_one_answered_event`,
`c3_double_tap_on_a_real_refund_one_decision_one_inbox_log` (f29g, real HTTP, barrier), green again in this branch's runs.

### Claims 1, 2, 3, 7, 9, 11 — hedged ("depends on ..., not shown")
The text of these six claims was not in this task's brief nor anywhere in the repository, so they cannot be matched one by one here. What
F29 depends on outside the packet, and the existing checks that already cover each dependency (all PASS in 49548959857):
- who sees the inbox (owner, D-097 rules, D-036, cashier): `plain_user_refused`, `branch_manager_without_grant_refused`, `cashier_refused`,
  `cashier_refused_even_with_a_grant`, `ask_rule_refuses_with_ask_owner`, `block_rule_refuses`, `d036_system_manager_refused`,
  `d036_administrator_refused`, `d036_owner_reads_the_inbox_positive_control`;
- the source's own list rules / branch isolation for a delegated person: `granted_manager_never_sees_another_managers_items`,
  `granted_manager_refused_another_managers_item`, f29g `c1_*` (in process and HTTP);
- the document's own approve / reject and step-up (never weaker): `document_step_up_refusal_comes_back_unchanged`,
  `refund_approved_by_its_own_method`, `refund_records_who_decided`, f29g `c1_manager_a_own_branch_cash_move_reaches_the_documents_own_method_positive_control`;
- owner-only kinds and nobody granting himself: `granted_manager_never_sees_owner_only_sources`, `granted_manager_refused_owner_only_kind`,
  `granted_manager_cannot_answer_an_ask`, `nobody_grants_himself`, `no_self_grant_stored`;
- states and repeats: `decided_item_cannot_be_decided_again`, `inbox_decides_only_what_it_lists`, `ask_answered_twice_refused`;
- feature detection: `missing_source_skipped_cleanly`, `broken_source_shows_error_and_hides_nothing`, `missing_source_decide_refused`;
- the audit log: `decisions_logged`, f29g `c4_exact_name_logged_as_stored_positive_control`, and here `c6_*`, `c42_the_old_block_stays_in_the_audit_log`;
- the reminder (queued Pending, counts only, once a day): `reminder_queued_once`, `reminder_is_pending_not_sent`, `reminder_has_counts_only`,
  `reminder_not_repeated_the_same_day`, and `c5_*`;
- the owner-only setting: `non_owner_system_manager_cannot_change_the_setting`, `setting_range_checked`.
No new check was added for them. To close them, give the six claims' text; each will then be matched to the checks above or tested.

## Part A on the same branch — D-118 (Michael, 15 Dec): a Permission Rule only for a branch the person works in

`permission_rules.works_in_branch(user, branch)` is the one definition, the same as the V29 `NOT_HIS_BRANCH` fix (cab583c), now used by
both the rule and `_decide_ask`: no branch always passes; a chain-wide person (`branch.is_restricted` False: System Manager, Accounts
Manager, Accounts User, Administrator) is not limited (D-114 is built separately on paris-h-cross-surface; accounts behaviour unchanged
here); a branch-restricted person works only in the warehouses of his POS Profiles; a PARIS Branch Authority does not count. The PARIS
Permission Rule controller refuses a rule naming another branch with `[NOT_HIS_BRANCH]` (ValidationError), on insert AND on change; deleting
it stays possible.
- Red in 49547453589, green in 49548959857: `d118_grant_rule_for_a_branch_he_does_not_work_in_refused`, `d118_ask_..._refused`,
  `d118_block_..._refused`, `d118_no_rule_stored_for_the_other_branch`, `d118_person_on_no_branch_refused_a_branch_rule`,
  `d118_rule_of_a_branch_he_left_cannot_be_changed`, `d118_rule_of_a_branch_he_left_unchanged`, over HTTP
  `d118_http_owner_rule_for_a_branch_he_does_not_work_in_refused`, `d118_http_no_rule_stored_for_the_other_branch`;
  `d118_rule_without_branch_applies_elsewhere_positive_control` was also red before the code, only because the wrongly stored Grant for
  branch B beat the general Ask rule there.
- Positive controls (PASS before and after): `d118_rule_for_his_own_branch_positive_control`, `d118_rule_for_his_own_branch_applies_positive_control`,
  `d118_rule_without_branch_unchanged_positive_control`, `d118_person_on_no_branch_rule_without_branch_positive_control`,
  `d118_chain_wide_accountant_rule_for_any_branch_control`, `d118_rule_for_the_branch_he_works_in_positive_control`,
  `d118_rule_of_a_branch_he_left_can_be_deleted_positive_control`, `d118_http_owner_rule_for_his_own_branch_positive_control`; setups
  `d118_setup_*`.
- Existing rule fixtures on this branch (f29, f29g) name no branch, or the person's own branch (the inbox's Grant for branch A, and an
  accountant's for branch B): all still PASS; no old check changed.
- Not changed: existing rules for another branch made before D-118 stay and are still read by `permission_rules.decide` (each feature checks
  branch isolation on its own); the rule screen only refuses setting or changing them.

## Open for Michael
- D-118 as built refuses CHANGING an existing rule of a branch the person no longer works in (e.g. Grant -> Block); the owner can delete it.
  If he wants to be able to tighten such a rule to Block instead, that is his choice.

## Not tested
- A real cash move decided through the inbox (needs an open shift); the claim 6 path is tested with a TEST source of the same shape.
- The rule of an earlier User record reached for real (needs a forced user deletion and re-creation); its state was written directly.
- Two scheduler runs of the reminder at the same instant.
