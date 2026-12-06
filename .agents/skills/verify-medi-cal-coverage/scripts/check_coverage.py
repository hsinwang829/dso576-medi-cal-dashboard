"""Recompute the PORTS cases directly from the bundled CSV with the standard library."""

import csv
from decimal import Decimal
from pathlib import Path


def count(value):
    return int(Decimal(value)) if value != "" else None


def audit(rows, month, language, focus_county=None):
    county_rows = [row for row in rows if row["month_of_eligibility"] == month]
    if len(county_rows) != 58 or len({row["county"] for row in county_rows}) != 58:
        raise ValueError(f"Expected 58 unique counties for {month}")

    eligible = []
    excluded = {}
    for row in sorted(county_rows, key=lambda item: item["county"]):
        county = row["county"]
        language_count = count(row[f"language__{language}"])
        county_total = count(row["county_total_eligibles"])
        complete = row["county_total_is_complete"] == "True"
        if language_count is None:
            excluded[county] = "Language count is suppressed or absent"
        elif not complete:
            excluded[county] = "County total is incomplete"
        elif county_total is None:
            excluded[county] = "County total is unavailable"
        elif county_total <= 0:
            excluded[county] = "County total is not positive"
        else:
            age_sex = [count(value) for key, value in row.items() if key.startswith("age_sex__")]
            if len(age_sex) != 8 or None in age_sex or sum(age_sex) != county_total:
                raise ValueError(f"County total disagrees with its age and sex counts for {county}, {month}")
            eligible.append((language_count, county_total))

        if county == focus_county:
            print(f"{county} ({month}, {language}): count={language_count}, "
                  f"county total={county_total}, exclusion={excluded.get(county)}")

    numerator = sum(value for value, _ in eligible)
    denominator = sum(total for _, total in eligible)
    print(f"{month} {language}: {len(eligible)}/58 counties")
    if eligible:
        weighted_share = Decimal(numerator) / denominator
        mean_county_share = sum(Decimal(value) / total for value, total in eligible) / len(eligible)
        print(f"  {numerator:,} / {denominator:,} = {weighted_share:.6%}")
        print(f"  Alternative, mean county share: {mean_county_share:.6%}")
    else:
        print("  Matched count, denominator, and share are unavailable.")

    for reason in sorted(set(excluded.values())):
        counties = [county for county, value in excluded.items() if value == reason]
        print(f"  {len(counties)} excluded ({reason}): {', '.join(counties)}")


if __name__ == "__main__":
    csv_path = Path("dso576/project/medi_cal_merged_county_month.csv")
    with csv_path.open(newline="") as source:
        rows = list(csv.DictReader(source))
    audit(rows, "2026-09", "spanish")
    audit(rows, "2026-09", "unknown")
    audit(rows, "2022-05", "spanish", focus_county="Alpine")
