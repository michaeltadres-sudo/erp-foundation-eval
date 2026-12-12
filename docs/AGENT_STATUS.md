# Agent status — F36 simple screens per role (branch paris-f-role-screens)

## Done
- `/desk/paris-home` Arabic phone-first screen per role (cashier, branch manager, stock keeper, accountant, salesperson); owner and admins keep the full desk.
- Server-side refusal of everything the screens hide (`[ROLE_SCOPE]`): `*` document and list hooks, before_request / auth route guard (desk URL,
  REST, /api/method, cmd=, reports, pages, workspaces), global search and sidebar overrides, filtered boot.
- Buttons by feature detection (F4, F5, F10, F12, F18, F25, F29 targets appear when merged); D-097 action WS-FULL-DESK; first-day guide.
- docs/features/F36.md.

## Left
- Visual review of the screen on a phone by Michael (D-089 asked for mockups first).

## Not tested
- Browser rendering and the CSS / redirect hiding in the desk (no browser in CI).
