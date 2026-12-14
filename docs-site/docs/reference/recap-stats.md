---
title: Recap statistics
---

# Recap statistics

## `recap stats`

Counts a month or a calendar year of the library: photos and videos, the people and places seen
most, the longest run of days with pictures, and the busiest month and day.

```bash
immich-memories recap stats --year 2025
immich-memories recap stats --year 2025 --month 7 --json
```

`--top` sets how many people and places are listed (5 by default, up to 50).

Every date is the picture's own local date, the day Immich's timeline files it under: a picture
taken at 00:30 on New Year's Day in Brussels counts for 1 January, though it is still 31 December
in UTC. Trashed, hidden and locked pictures are left out, and so are the films this app uploaded.
Archived pictures count.

## The JSON shape

`--json` prints one object. Recap cards and scripts read it; `schema_version` changes only when a
key is removed or changes meaning.

```json
{
  "schema_version": 1,
  "period": {"kind": "month", "year": 2025, "month": 7, "start": "2025-07-01", "end": "2025-07-31"},
  "counts": {"photos": 99, "videos": 7, "total": 106},
  "days_with_pictures": 27,
  "top_people": [{"id": "…", "name": "Kit", "count": 12}],
  "top_places": [{"city": "Ixelles", "country": "Belgium", "count": 6}],
  "longest_streak": {"days": 12, "start": "2025-07-01", "end": "2025-07-12"},
  "busiest_month": {"month": "2025-07", "count": 106},
  "busiest_day": {"date": "2025-07-06", "count": 9}
}
```

| Key | Meaning |
|---|---|
| `period.kind` | `month` or `year`; `month` is `null` for a year. The recap cards of a weekly job read `week` and `day` too |
| `period.start`, `period.end` | First and last day of the period, ISO dates |
| `counts` | Photos, videos and their sum |
| `days_with_pictures` | Distinct local dates with at least one picture or video |
| `top_people` | Named people in Immich, most pictures first; a picture counts once per person. Unnamed and hidden people are left out |
| `top_places` | Immich's city and country, most pictures first. Either may be `null`; pictures with neither are left out |
| `longest_streak` | The longest run of consecutive days with pictures, inside the period |
| `busiest_month` | The month with the most pictures, as `YYYY-MM` |
| `busiest_day` | The day with the most pictures |

Every count covers photos and videos together. Ties go to the earlier date, and people and places
with the same count are sorted by name. An empty period gives zero counts, empty lists and `null`
for `longest_streak`, `busiest_month` and `busiest_day`.
