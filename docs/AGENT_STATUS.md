# AGENT STATUS (branch paris-f-cheques)

## F10 POST-DATED CHEQUES (D-083), built by Claude Duet (D-094) from paris-audit f157429

Done
- Tests first: `tests/paris/test_cheque_logic.py` (red commit d6aa069, then green). All pure tests of `tests/paris/test_*.py` pass locally;
  `tests/paris/audit_static.py` passes.
- Design checked by an independent Fable review before coding (money and permissions, Michael's 11 Dec instruction); its 11 findings are in the
  design (pending cheques touch no ledger; a reversing entry instead of cancelling; the cheque's entries guarded; settings owner-only; D-036; own
  permission check; locked fields; one move at a time).
- `cheque_logic.py` (pure), `cheques.py` (Frappe side), doctype PARIS Cheque, PARIS Settings fields (owner only, limits.CHEQUE_OWNER_FIELDS),
  Customer fields `paris_bounced_cheques` / `paris_last_bounced_on` (read-only), hooks, `blind.MONEY_DOCTYPES` (+ PARIS Cheque), the F7 D-036 line
  of `branch.q_whatsapp` (byte-identical).
- D-097 (Michael, 11 Dec): `permission_rules.py` and the PARIS Permission Rule doctype: every F10 action is a per-person choice of the owner
  (Grant / Ask / Block), the roles above are only defaults. The same two files go into F7 and F8 next.
- `docs/features/F10.md`: what it does, how Michael uses it, settings, tests, limits.
- Posting fix after CI: ERPNext's own per-user look-ups (Account read in get_party_account, Payment Entry read in get_account_details) refused a
  branch manager whom Michael granted CHQ-CONFIRM. The party account is now read from the Party Account table (party, its group, the company
  default) and the Payment Entry's account fields from the Account itself. Fable reviewed this fix: no blocker; its should-fix points are in
  (the branch's own company only, [NOT_YOUR_BRANCH]; posting refused when an account is not in the company currency, [CHEQUE_SETUP]).

Left
- Form buttons / phone screen for the cheque actions (server methods only today).
- Open question for Michael: confirmed post-dated cheques lower the customer's balance before the money is in the bank (credit check unchanged).
- An "approve" tap for an [ASK_OWNER] request comes with the owner permissions screen; today he answers by changing the rule.

Not tested
- Multi-currency cheques (refused at posting, not tested); a cheque allocated to invoices; two people moving the same cheque at the same second (the row is locked `for update`,
  not exercised by a concurrent test); the HTTP-level D-036 refusal of totals (covered by the existing blind tests for MONEY_DOCTYPES).
