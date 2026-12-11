# DVG The change history of PARIS Settings is the owner's / سجل تغييرات الإعدادات للمالك بس (D-098)

Built by Claude Duet (D-094) on `paris-f-version-guard`, from `paris-audit` f157429. Test site only, fake data only.

## Why (D-098, Michael, 11 Dec)
Frappe keeps a **Version** row for every save of a document whose doctype has "Track Changes" on: the old and the new value of every changed
field, who changed it and when. PARIS Settings has Track Changes on, so its history holds every owner-only setting as it was (the limits, the
owner designation, the access-guard mode, the step-up switch, the reasons typed for each change).
F9's CI proved the leak: a System Manager who is **not** the owner, with the owner designated, read 2 of 2 Version rows of PARIS Settings through
`frappe.get_list("Version", filters={"ref_doctype": "PARIS Settings"}, fields=["data"])`. This branch's first run (tests only, no guard) proved it on
every route: lists, `frappe.client.get_list`, `frappe.desk.reportview.get`, a `like` filter, count, group-by count, by name, the form's docinfo
(System Manager, Accounts Manager, Administrator) and the form's activity timeline (Frappe 16).
Michael decided: the history of PARIS Settings is readable by the owner only.

## What it does (paris_erp/version_guard.py)
For anybody but the designated owner (before an owner is designated: Administrator, D-033), on every route:

| Route | Guard |
|---|---|
| Lists, values, counts, group-by counts, Report view, search (any filter, `like` included) | `permission_query_conditions` on Version: no row whose `ref_doctype` is guarded. Frappe applies it to Administrator too. |
| One row by name (`frappe.client.get`, form of the Version, REST) | `has_permission` hook on Version (it only refuses: True = no objection). Administrator skips Frappe's hooks: the route guard. |
| Every request about Version that names PARIS Settings or a Version row of it (REST v1 / v2, `/api/method/...`, `cmd=`, printview, count route) | Route guard (`before_request`, and `after_auth` for API key / token requests): `[VERSION_HISTORY]`, Administrator included (D-036). |
| The PARIS Settings form: docinfo (`getdoc`, `get_docinfo`) and the activity timeline (`frappe.desk.form.activity.get_activity_timeline`) | Wrappers (`override_whitelisted_methods`, through `overrides._guarded_original`, so every existing PARIS check of those methods still runs): the answer comes back without the versions. Frappe reads them with `get_all`, without any permission check, so the accountant who may open PARIS Settings saw them too. |
| Shares | DocShare `validate`: a Version row of PARIS Settings is never shared, by anybody (a share opens a row past the hook and the query condition; F9 / F11 lesson). |

Not changed: who may read PARIS Settings itself (System Manager and Accounts Manager open it as before), the history of every other doctype
(a System Manager still reads the history of a Customer, an item, ...), and the PARIS audit log of each settings change (limit_change rows), which
keeps its own rules.

## How Michael uses it from his phone
Nothing to do. When he opens **PARIS Settings** (إعدادات باريس) on his account, the form's activity (النشاط / السجل) at the bottom shows every
change as before. Any other account, Administrator included, sees the form without that history, and gets
`[VERSION_HISTORY] The change history of the PARIS settings is open to the owner only.` when it asks for it in a list or a report
(Version / الإصدارات).

## Which doctypes are guarded, and why
`GUARDED = ("PARIS Settings",)`: Michael's decision D-098.

The other PARIS doctypes with Track Changes on in `paris-audit` were measured by the runtime test, not assumed: PARIS Branch Authority, PARIS Cash Move,
PARIS Cash Move Reason, PARIS Emergency Approver, PARIS Figures Grant, PARIS Gift Card, PARIS Gift Card Entry, PARIS Price Change,
PARIS Return Approval, PARIS Sync Issue, PARIS WhatsApp Message (PARIS Permission Rule is not on this branch). For each one the non-owner
System Manager **reads the history and the document itself**, and none of them has a field at a higher permission level (checks
`history_of_<doctype>_shows_nothing_the_document_hides`, all PASS: `history=1 doc=1 hidden=[]`). Their history therefore shows nothing that the same
person cannot already read in the document, so they are **not** guarded here (the instruction: guard only owner-only data, and do not change who reads the
documents). The candidates named in the brief (Figures Grant, Emergency Approver, Branch Authority) are written by the owner only, but read by
System Manager (and Accounts Manager for two of them) by their DocType permissions.
Question for Michael: if the grants themselves (Figures Grant, Emergency Approver, Branch Authority) should be read by the owner only, that is a change
of who reads the documents, a separate decision; their history would then join `GUARDED` (one line).

## Tests
- `tests/paris/dvg_runtime_attacks.py` (CI paris-features, `CHECK paris_dvg ...`): the owner designated for the run and Version rows written by the
  owner's own two changes of PARIS Settings (each with a fresh reason; the first reason is the marker looked for in every answer). Positive
  controls first (the owner reads the rows by list and by name, sees them in the form's docinfo and timeline, passes the route guard; a System Manager
  still reads Customer history by list, name, count and Report view; the accountant still opens PARIS Settings). Then a non-owner System Manager:
  0 rows by get_list, client.get_list, a docname filter, a `like` filter, by name filter, reportview.get; refused by name (client.get, getdoc of the
  Version), empty get_value; count 0; no PARIS Settings group in a group-by count and in listview.get_group_by_count (with a Customer group present);
  no version, no Version name and no marker in getdoc / get_docinfo / get_activity_timeline / every other whitelisted getter of
  frappe.desk.form.load / activity / utils that takes a doctype and a name (System Manager, accountant, Administrator); the route guard refuses
  11 route forms for the System Manager and for Administrator; Administrator's lists and count empty; the hook refuses and has no objection to a
  Customer row; shares refused (Administrator and a DocShare insert by the guard `[VERSION_HISTORY]`; the owner's attempt by Frappe's own share permission on Version) with a Customer share as the positive control; the 11 other doctypes
  decided as above.
  The first run (commit b1a46de, tests only) failed on every leak check; the run with the guard is green (run 48822383940: 79 checks, 0 failed).
- `tests/paris/test_version_guard.py` (pure, no Frappe): the route guard's reading of 10 route forms for 3 users, the owner and Customer requests
  left alone, the bootstrap (Administrator before a designation), the query condition, the hook, the docinfo / timeline scrub.

## Known limits
- The rows stay in the database: the server console (bench) and direct SQL read them, as they read everything (outside the application).
- A Python call inside the server as Administrator (bench console, a Server Script is not a route) skips the has_permission hook: the route guard is for
  requests. The query condition still applies to his lists.
- The route guard refuses a non-owner's Version request that merely mentions "PARIS Settings" in any parameter, even one that would return nothing.
- The timeline scrub removes every entry that is marked as a version or carries the name of a Version row of the document; a future Frappe that shows
  the history under another shape is caught by the runtime test (the marker and the row names are looked for in the whole answer).
- Merge with F9 (`paris-f-bank`): F9 sets `permission_query_conditions["Version"]` and `has_permission["Version"]` by assignment. Whichever line runs
  later in hooks.py replaces the other. On merge, F9's two lines must append (the idiom used here), or F9's doctypes join `version_guard.GUARDED`
  and F9's own Version hooks and `_refuse_version` go (one guard, one list). See docs/AGENT_STATUS.md.
