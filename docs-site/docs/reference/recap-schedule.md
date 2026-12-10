---
title: Recap schedule
---

# Recap schedule

A recap job films a whole month or a whole year on its own and uploads the film to an Immich album.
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

"Today" is read in the job's `timezone`, an IANA name such as `Europe/London`. Leave it out and the
host's own zone is used. A run at 00:30 on 1 August in London counts as August there, even though it
is still 31 July in UTC.

## Job options

| Key | Default | Meaning |
|---|---|---|
| `name` | required | Unique; `auto recap --job` picks a job by it |
| `preset` | required | `monthly-recap` or `yearly-recap` |
| `enabled` | `true` | `false` keeps the job in the file without running it |
| `orientations` | `[landscape]` | `landscape`, `portrait`, or both: one film each |
| `recap_cards` | `true` | Adds the [recap cards](recap-cards.md) after the title |
| `album` | `"Recaps {year}"` | Album name; `{year}`, `{month}` (`07`), `{month_name}` (`July`), `{period}` (`2025-07` or `2025`). A yearly job takes `{year}` and `{period}` only |
| `upload` | `true` | Upload the film into the album |
| `timezone` | host zone | What "today" means for this job |
| `duration` | `60` | Target length in seconds, before the recap cards' time is added |
| `music` | film default | Passed to `generate --music` |
| `account` | `primary` | Name of an `immich.accounts` entry. The job reads that account's library and uploads to that account's own album |
| `partner_user_id` | unset | Immich user id of a partner who shares their library with the primary user. The recap uses only that person's photos |

## Whose library a recap uses

By default a job films the primary account. Two options film somebody else, and they trade privacy differently.

- **Their own key (`account`).** Add the person under `immich.accounts` with their own API key. The job reads their library and uploads the film to an album in their own library. Their key is stored on this server.
- **Partner sharing (`partner_user_id`).** The person needs no key here. They share their whole library with the primary user through Immich's partner sharing, and the recap uses only their photos. The film is uploaded to the primary account, and the album is shared with them as a viewer. This needs a primary key with `partner.read` and `albumUser.create`, and "show in timeline" turned on for that partner in Immich.

Pick the first when nobody should have to share a whole library. Pick the second when you would rather keep other people's keys off the server.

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
```

`auto recap` prints one line per film: job, period, orientation, album and what happened
(`done`, `skipped-already-made`, `dry-run` or `failed`). It exits with 1 when a film failed or
another automation run holds the lock.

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
| `beat_sync` | config `audio.beat_sync` | `true` cuts the film to the beat of its music, `false` cuts as usual; unset follows the config. Passed as `generate --beat-sync` or `--no-beat-sync` |
