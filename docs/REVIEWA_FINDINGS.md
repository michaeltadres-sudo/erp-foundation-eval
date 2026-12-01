# Independent review A (D-047) — running notes

Target: paris-audit @ 02df3110a9e4f36bc7822c71179adf724192485f (WP0–WP3b + R13 round). Base: 376056b (R13 round), dde49d9 (review 13 target).
Developer runs on 02df311: audit 46645903256 (integration job 142636954356), paris-erp 46645907951, pos-api 46645912070, pos-ui 46645916352.
Reviewer branch: paris-reviewA (from paris-review13 @ 5bd4530). apps/, tests/, scripts/, data/ are byte-identical to 02df311; added:
tests/paris/reviewA_attacks.py and a review A step in .github/workflows/paris-audit.yml (inputs regression=yes|no, only=<ids>, app_commit).

## Runs
(filled in as runs complete)

## Findings
(filled in as findings are confirmed)
