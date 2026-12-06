# PORTS validation of reporting-county coverage

On December 6, 2026, Codex followed the repository's
[`verify-medi-cal-coverage` skill](../.agents/skills/verify-medi-cal-coverage/SKILL.md)
to check Professor Yeganeh's feedback about the unavailable complete statewide
share. The baseline was the Streamlit deployment at commit `3b12526`.

From the repository root, run the independent calculation.

```bash
python .agents/skills/verify-medi-cal-coverage/scripts/check_coverage.py
python -m unittest discover -s tests -v
```

The audit uses the bundled county-month CSV and checks that each included
denominator equals the sum of its eight age and sex counts. The input CSV
has SHA-256 `8bd21b92046753bee440ef290192b8b260fb317953e2e2fca553ff2e3f46d803`.

| Selection | Independent result | What the revised app shows |
| --- | --- | --- |
| September 2026, Spanish, any county | 3,505,796 ÷ 13,130,544 = 26.699549% across 56 of 58 counties. Alpine and Mono lack published Spanish counts. | 26.7%. Coverage details names Alpine and Mono and explains why they are excluded. |
| September 2026, Unknown, any county | 0 of 58 counties have a published count. There is no usable matched denominator or share. | The share is unavailable. Coverage details explains that the reason applies to all 58 counties. |
| May 2022, Spanish, Alpine | Alpine has a published count of 12 and an incomplete county denominator. The reporting-county share is 4,199,812 ÷ 14,933,886 = 28.122700% across the other 57 counties. | Alpine shows 12 and an unavailable county share. Coverage details identifies Alpine's incomplete county total, and the reporting-county share is 28.1%. |

The baseline displayed 26.7% and 56 of 58 counties in the coverage section,
but users had to inspect individual counties elsewhere to learn which counties
were excluded. The audit recommended putting the excluded county names and
reasons beside the coverage card. We accepted that recommendation and added
**Coverage details** under **Statewide coverage**.

The audit also evaluated a simple average of county percentages as an
alternative. We rejected it for this card. It yields 21.9% for September 2026
Spanish because it gives each county the same weight. The dashboard answers
what share of people in the reporting counties have Spanish as their primary
language, so it uses the ratio of summed counts and totals.

On the [deployed dashboard](https://dso576-medi-cal-language-access.streamlit.app/),
select one of the cases above and expand **Coverage details**. For the Alpine
case, also check the county metrics beside the map. The Streamlit regression
test exercises the three cases and the displayed reasons.
