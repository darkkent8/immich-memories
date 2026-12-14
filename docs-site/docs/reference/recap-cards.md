---
title: Recap cards
---

# Recap cards

`--recap-cards` adds a few animated cards with the period's numbers to a film, right after the
opening title. They read the same statistics as [`recap stats`](recap-stats.md).

```bash
immich-memories generate --year 2025 --month 7 --recap-cards
immich-memories generate --year 2025 --recap-cards --orientation portrait
```

The flag is off by default; without it a film is made exactly as before.

## The cards

| Card | Shows |
|---|---|
| Totals | Photos and videos, counting up from zero |
| People | The people seen most, each with their face from Immich |
| Places | The cities and countries seen most |
| Streak | The longest run of days with pictures, with its first and last day |
| Busiest | The busiest month for a year, the busiest day for a month |

A card with nothing to show is left out: a month with no named people has no people card, and
pictures with no place give no places card. Each card holds for 3 seconds, so five cards add 15
seconds to the film.

Faces come from your own Immich server, the same thumbnail its People page shows. A face that
can't be read is drawn as a circle with the person's initial.

## Periods

Cards need a film that covers exactly one calendar month (`--year 2025 --month 7`), one
calendar year (`--year 2025`) or one calendar week from Monday to Sunday (`--start` and `--end`;
the heading reads "7–13 December 2026"). For any other range, such as a trip, the
film is made without cards and the log says why.

The numbers count the whole period in the library, not only the clips the film keeps: a month of
106 pictures says 106 even when the film shows 30 of them. Counting follows the
[recap statistics](recap-stats.md) rules: each picture's own local date, with trashed, hidden and
locked pictures and this app's own films left out.

## Layout

Cards follow the film's orientation. In landscape, faces sit side by side; in portrait, people
and places are stacked one per line. Text stays inside the same safe margins as the titles, and
the cards use the film's title style and background.
