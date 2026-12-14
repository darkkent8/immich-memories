---
title: Recap schedule
---

# Recap schedule

A recap job films a whole week, month or year, or the day's date in earlier years, on its own and uploads the film to an Immich album.
It has no timer of its own: it rides on the daily automation run, so whatever already runs
`auto run` for you (the built-in timer, `auto install`, or `POST /api/trigger`) makes the recaps too.
See [Automation decisions and trigger API](automation-contract.md) for switching that run on.

```yaml
advanced:
  automation:
    enabled: true          # the built-in daily timer (Docker and the web UI)
    daily_at: "09:00"
    recap_jobs:
      - name: monthly
        preset: monthly-recap
        orientations: [landscape, portrait]
        recap_cards: true
        beat_sync: true
        album: "Recaps {year}-{month}"
        timezone: Europe/London
      - name: yearly
        preset: yearly-recap
        orientations: [landscape]
        recap_cards: true
        album: "Recaps {year}"
        timezone: Europe/London
```

With this config, the run on 1 August films July twice, once landscape and once portrait, into the
album `Recaps 2025-07`. The run on 1 January films December into `Recaps 2025-12` and the whole
previous year into `Recaps 2025`.

## The presets

| Preset | Films | Due |
|---|---|---|
| `monthly-recap` | The previous calendar month (`--memory-type monthly_highlights`) | Every day until it is made, so the 1st makes it and a missed 1st catches up |
| `yearly-recap` | The previous calendar year (`--memory-type year_in_review`) | Every day of January until it is made |
| `weekly-recap` | The previous calendar week, Monday to Sunday (`--start` and `--end`) | Every day from Monday until it is made, so a missed Monday is retried daily |
| `on-this-day` | Today's date in earlier years (`--memory-type on_this_day --day <today>`) | Every day, if an earlier year has enough pictures |

"Today" is read in the job's `timezone`, an IANA name such as `Europe/London`. Leave it out and the
host's own zone is used. A run at 00:30 on 1 August in London counts as August there, even though it
is still 31 July in UTC.

A period has a label that names the film in the store, the album and the notification:

| Preset | Label | Example |
|---|---|---|
| `monthly-recap` | `YYYY-MM` | `2025-07` |
| `yearly-recap` | `YYYY` | `2025` |
| `weekly-recap` | `YYYY-Www`, the ISO week | `2026-W50` |
| `on-this-day` | `YYYY-MM-DD`, the day it ran | `2026-12-13` |

### Weekly recap

A weekly job films the previous Monday to Sunday in the job's timezone. The film is 40 seconds by
default. The [recap cards](recap-cards.md) work for weeks, with a heading such as "7–13 December 2026".

To see the week before it ends, film it so far:

```bash
immich-memories auto recap --job weekly --so-far              # Monday to today
immich-memories auto recap --job weekly --so-far --as-of 2026-12-10
```

`--so-far` needs `--job` to name a weekly job. It is remembered under its own key, so it never
stops next Monday's film of the whole week.

### On this day

An on-this-day job counts the pictures taken on today's month and day in each earlier year, up to
30 years back. Trashed, hidden and locked pictures and the films this app uploaded are left out.
When any one year has at least `min_pictures` of them (30 unless you set it), the job makes one
"On this day" film from the days one either side of the date in every earlier year. Otherwise the
status is `skipped-not-enough-pictures` and nothing is made.

- 29 February counts only in leap years. On 28 February the pictures of 29 February are not counted.
- The job makes at most one film per date, orientation and person, and it films 40 seconds by default.
- It adds no stats cards, so `recap_cards` does not apply.

## Job options

| Key | Default | Meaning |
|---|---|---|
| `name` | required | Unique; `auto recap --job` picks a job by it |
| `preset` | required | `monthly-recap`, `yearly-recap`, `weekly-recap` or `on-this-day` |
| `enabled` | `true` | `false` keeps the job in the file without running it |
| `orientations` | `[landscape]` | `landscape`, `portrait`, or both: one film each |
| `recap_cards` | `true` | Adds the [recap cards](recap-cards.md) after the title. Not used by `on-this-day` |
| `recap_card_kinds` | all | Which cards to keep: `totals`, `people`, `places`, `streak`, `busiest` |
| `min_pictures` | `30` | `on-this-day` only: pictures one earlier year needs for a film to be made (1 or more) |
| `album` | `"Recaps {year}"` | Album name; `{year}`, `{month}` (`07`), `{month_name}` (`July`), `{period}` (`2025-07` or `2025`). Yearly, weekly and on-this-day jobs take `{year}` and `{period}` only |
| `upload` | `true` | Upload the film into the album |
| `timezone` | host zone | What "today" means for this job |
| `duration` | `60` (`40` for weekly and on-this-day) | Target length in seconds, before the recap cards' time is added |
| `beat_sync` | config `audio.beat_sync` | `true` cuts the film to the beat of its music, `false` cuts as usual; unset follows the config. Passed as `generate --beat-sync` or `--no-beat-sync` |
| `music` | film default | Passed to `generate --music` |
| `account` | `primary` | Name of an `immich.accounts` entry. The job reads that account's library and uploads to that account's own album |
| `partner_user_id` | unset | Immich user id of a partner who shares their library with the primary user. The recap uses only that person's photos |

## Whose library a recap uses

By default a job films the primary account. Two options film somebody else, and they trade privacy differently.

- **Their own key (`account`).** Add the person under `immich.accounts` with their own API key. The job reads their library and uploads the film to an album in their own library. Their key is stored on this server.
- **Partner sharing (`partner_user_id`).** The person needs no key here. They share their whole library with the primary user through Immich's partner sharing, and the recap uses only their photos. The film is uploaded to the primary account, and the album is shared with them as a viewer. This needs a primary key with `partner.read` and `albumUser.create`, and "show in timeline" turned on for that partner in Immich.

Pick the first when nobody should have to share a whole library. Pick the second when you would rather keep other people's keys off the server.

## Four jobs per person

Each person can have all four presets. This file films the primary account and a person called `alex`
who has their own key under `immich.accounts`. The weekly job shows the totals card only, and the
on-this-day job needs none.

```yaml
advanced:
  automation:
    recap_jobs:
      - name: weekly
        preset: weekly-recap
        orientations: [landscape]
        recap_cards: true
        recap_card_kinds: [totals]
        album: "Recaps {period}"
      - name: on-this-day
        preset: on-this-day
        orientations: [landscape]
        min_pictures: 30
        album: "Recaps {period}"
      - name: alex-weekly
        preset: weekly-recap
        account: alex
        orientations: [landscape]
        recap_cards: true
        recap_card_kinds: [totals]
        album: "Recaps {period}"
      - name: alex-on-this-day
        preset: on-this-day
        account: alex
        orientations: [landscape]
        album: "Recaps {period}"
```

`partner_user_id` works the same way for a partner who shares their library. The web UI's
**Recaps** page sets these up per person.

Each job turns into plain `generate` calls, one per orientation:

```bash
immich-memories generate --memory-type monthly_highlights --year 2025 --month 7 \
  --orientation portrait --recap-cards --upload-to-immich --album "Recaps 2025-07"
```

## Run it by hand

```bash
immich-memories auto recap --dry-run                 # what is due today
immich-memories auto recap                           # make it
immich-memories auto recap --as-of 2026-01-01        # act as if today were 1 January 2026
immich-memories auto recap --job yearly --json       # one job, machine-readable
immich-memories auto recap --remake                  # render again even if already made
immich-memories auto recap --job weekly --so-far     # this week, Monday to today
```

`auto recap` prints one line per film: job, period, orientation, album and what happened
(`done`, `skipped-already-made`, `skipped-not-enough-pictures`, `skipped-nothing-to-film`, `dry-run`
or `failed`). `skipped-nothing-to-film` means the period's pictures made no film, for example when
none of them could be used; the job tries again on its next run. It exits with 1 when a film failed
or another automation run holds the lock.

## Running twice is safe

Each film is recorded under its own key, the period plus the orientation, for example
`monthly_highlights:2025-07-01:2025-07-31::recap-portrait`. A job skips any film the store already
holds, so the timer's later runs that month, a manual `auto recap` and a second trigger make
nothing new. The album is looked up by name and joined before one is created, and an upload already
in Immich is not sent again.

A recap film does not count as the day's automatic film: it is recorded with source `scheduled`, so
the cooldown and the daily pick go on as before. A failed recap is logged and tried again on the
next daily run. When a day's run is spent retrying an earlier upload, the recaps wait for the next
one.

## Run now from the web UI

The Run step of the **Recaps** page films one job on demand. Leave the period empty to film what is
due, or type one:

| Job | Period |
|---|---|
| Weekly | `YYYY-Www`, or the **Run this week** button for the current week so far |
| On this day | `YYYY-MM-DD` |
| Monthly | `YYYY-MM` |
| Yearly | `YYYY` |

## Notifications

When [notifications](../make/automate.md#get-told-when-it-runs) are on, a recap job sends one
message per period and person once its films are made: "Your 2026 recap is ready", "Alex's
7–13 December 2026 recap is ready" or "Your On this day film is ready", or "failed" with the reason
for each orientation. Both orientations share a message, and it names the album and links
to it in Immich. It follows `notifications.on_success`, `on_failure` and `attach_thumbnail`. A film
already made, a dry run and a skipped job send nothing.
