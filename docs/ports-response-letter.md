# Phase 5 response letter section — PORTS workflow

We added [`verify-medi-cal-coverage`](https://github.com/shawnshih21/dso576-medi-cal-dashboard/blob/codex/interactive-county-dashboard/.agents/skills/verify-medi-cal-coverage/SKILL.md) at `.agents/skills/verify-medi-cal-coverage/SKILL.md`. We used it to check the professor’s feedback about the unavailable statewide share. The skill independently recalculated three cases from the bundled CSV, compared them with the Streamlit app, and prompted a change to how the dashboard explains exclusions. The [verification notes](https://github.com/shawnshih21/dso576-medi-cal-dashboard/blob/codex/interactive-county-dashboard/docs/ports-verification.md) give the inputs, results, and commands.

**Suggestion accepted.** Add a coverage breakdown beside the percentage. The September 2026 Spanish result was 3,505,796 ÷ 13,130,544, or 26.7% across 56 reporting counties. The original coverage card showed the number of counties. The revised card has a **Coverage details** section beneath it that names Alpine and Mono and shows why they are excluded.

**Alternative rejected.** The audit evaluated averaging county percentages. That gives 21.9% because every county receives equal weight. We kept the ratio of the summed counts and totals because the card describes the share of people in the reporting counties.

**Where to verify.** Open the [live dashboard](https://dso576-medi-cal-language-access.streamlit.app/), select September 2026 and Spanish, and expand **Coverage details** under **Statewide coverage**. To reproduce the difficult case, select May 2022, Spanish, and Alpine. The county count stays visible at 12, and the share is unavailable because the county total is incomplete.

The following are the exact instructions used, under all five PORTS headings.

## Purpose

Check whether a county health planner can tell which counties contribute to a
language share and interpret an unavailable count or share correctly.

## Outputs

Record the month, language, and county selection for each case. Report the
independent numerator, denominator, coverage, exclusions and reasons, expected
share, observed dashboard result, and any discrepancy. Propose a focused
improvement and a plausible alternative, with evidence for choosing between
them. Record what was actually adopted and why after the recheck.

## Rules

- Use the same counties in the numerator and denominator. A usable county has
  a published count and a complete, positive county total. Divide the sums.
- Keep suppressed or absent values unavailable. Preserve observed counts when
  their denominator is incomplete. A complete statewide share requires
  coverage of all 58 counties.
- Calculate from the CSV before consulting the dashboard's analysis functions.
  Distinguish correct arithmetic from a presentation problem. Check at least
  one normal, all-unavailable, and incomplete-denominator selection.
- Preserve the original workflow and stop after the requested checks and
  recheck. Follow the current user's scope for edits and publication.

## Tools

From the repository root, run
`python .agents/skills/verify-medi-cal-coverage/scripts/check_coverage.py`.
Use the browser to compare its results with the dashboard and
`python -m unittest discover -s tests -v` after changing the app.

## Sources

- Canonical snapshot: `dso576/project/medi_cal_merged_county_month.csv`.
- Metric definitions: `BUILD_SPEC.md` and `DASHBOARD.md`.
- App and tests: `dashboard.py`, `medi_cal_analysis/analysis.py`, and
  `tests/test_dashboard.py`.
- Professor Yeganeh's feedback on the unavailable complete statewide share
  and the [live dashboard](https://dso576-medi-cal-language-access.streamlit.app/).
