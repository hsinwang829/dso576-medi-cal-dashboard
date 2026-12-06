# Phase 5 Functional Testing

Tester: Hsin Wang  
Test date: December 6, 2026  
Environment: Chrome on macOS  
Live app: https://dso576-medi-cal-language-access.streamlit.app/

| Test | Steps | Expected result | Actual result | Status |
|---|---|---|---|---|
| Age group labels | Select September 2026 and Los Angeles County. Scroll to Age and sex. | The chart shows readable age groups and labeled axes. | The chart displayed 0–18, 19–44, 45–64, and 65+. The x-axis was labeled Age group, the y-axis was labeled Eligible count, and the legend identified Female and Male. | Pass |
| Cross-language comparison | Select September 2026, Los Angeles County, and Spanish. Under Compare with, remove Vietnamese and add it back. | The comparison table removes and restores the Vietnamese row while keeping the other rows unchanged. | The table showed Spanish (1,129,822, 31.0%) and Mandarin (49,336, 1.4%) when Vietnamese was removed. Adding Vietnamese back restored its row (24,632, 0.7%). The Spanish and Mandarin values stayed the same. | Pass |
| Monthly trend controls | In the Los Angeles County comparison, keep Spanish and Mandarin selected. Open Compare monthly trends and switch from Eligible count to Share of county eligibles, then switch back. | The chart updates for the selected measure and the y-axis switches between counts and percentages. | Both language series remained visible. The y-axis switched from numeric counts to percentages in the share view and returned to counts when switched back. | Pass |
| Missing county denominator | Select May 2022, Alpine County, and Spanish. Check the county detail cards and the trend chart. | The published count of 12 remains visible. The county total and language share are marked unavailable, and the detail view still renders. | The Spanish count was 12. The county total and language share were marked unavailable, and the app displayed “County total is incomplete.” The trend chart remained visible and showed gaps for unavailable counts. | Pass |

## Usability observation

In the Alpine County test, the two unavailable values were visually truncated to `Unavaila…`. The explanatory message below the cards was fully visible. Widening the cards or allowing the status text to wrap would make the values easier to read.

## Verification scope

These manual checks cover the live dashboard’s labels, controls, and missing-data display. The monthly trend test verifies the chart and unit switch. Month-by-month denominator calculations were outside the scope of this manual test.
