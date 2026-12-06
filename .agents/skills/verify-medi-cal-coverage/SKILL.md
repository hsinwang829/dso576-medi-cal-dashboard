---
name: verify-medi-cal-coverage
description: Validate the Medi-Cal dashboard's reporting-county share and missing-data behavior when reviewing a release or investigating statewide coverage feedback.
---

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
