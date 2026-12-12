# Liviere/plane fork

A fork of Plane Community Edition with our own changes; it runs `plane.liviere.studio`.

## Branches

- `master`, `preview` – exact mirrors of [makeplane/plane](https://github.com/makeplane/plane). Never commit
  to them, only sync them with upstream.
- `liviere` – our changes on top of an official release (started from tag `v1.4.2`). New features go to
  `feat/*` branches and are merged into `liviere` via PR (note: in a fork GitHub suggests `makeplane/plane`
  as the PR target – change it).

## Releases and images

A `v<official version>-liviere.<n>` tag (e.g. `v1.4.2-liviere.1`) runs `.github/workflows/liviere-images.yml`,
which builds 6 images `ghcr.io/liviere/plane-{frontend,space,admin,live,backend,proxy}:<tag>`.
On the server: `PLANE_IMAGE_REPO=ghcr.io/liviere` and `APP_RELEASE=<tag>` in `plane.env`.

## Updating to a new official release

```sh
git fetch upstream --tags
git switch liviere && git merge v1.5.0   # an official tag, not preview
git tag v1.5.0-liviere.1 && git push origin liviere v1.5.0-liviere.1
```

Never merge `preview` – it carries database migrations that releases do not have yet.

## Rules for our changes

- **Database:** our own models live in a separate Django app (`apps/api/plane/liviere/`) with its own
  migrations. Do not add files to `apps/api/plane/db/migrations/` (numbering clashes with upstream). Instead of
  altering official tables, add separate tables linked 1:1 or by a foreign key.
- **Our code** goes to `liviere` directories next to the official code (`apps/api/plane/liviere/`,
  `apps/live/src/liviere/`, `apps/web/liviere/`); official files only get hook points (a few lines, marked
  `Liviere/plane fork`). Upstream removed the `apps/web/ce/` layer in v1.4 (#9245) and flattened
  `apps/web/core/` into `apps/web/` in v1.5 (`@/*` points at the app root); the leftover stubs (e.g.
  `apps/web/store/pages/extended-base-page.ts`, `packages/types/src/page/extended.ts`) are the intended
  extension points.
- Our app `plane.liviere` (`apps.py`, registered in `INSTALLED_APPS`) holds our models, migrations
  (`plane/liviere/migrations/`), signals and Celery tasks (`plane/liviere/tasks.py`, found by autodiscovery).
  Periodic tasks are scheduled by `django_celery_beat` rows created in our migrations, not in `plane/celery.py`.
- Since v1.5 upstream's `makemigrations` also rewrites `apps/api/migrations_lockfile.txt` (latest migration per
  app) and `makemigrations --check` fails when it does not match; commit our `liviere: <migration>` line with
  every new migration of ours. It sorts last in the file, so upstream changes to the `db:` line do not conflict.
- Going back to the official images: our migrations only add tables, which the official code ignores, so a
  change of `PLANE_IMAGE_REPO`/`APP_RELEASE` still works; disable our periodic tasks first (see the feature
  sections). Removing our tables needs `manage.py migrate liviere zero` on a fork image.
- **Language:** code comments, documentation and commit messages are in English.

## Project pages API (`/api/v1/.../projects/{id}/pages/`)

Our code is in `apps/api/plane/liviere/` (`api/` public API, `app/` app endpoints, `live_client.py`),
`apps/live/src/liviere/` and `apps/web/liviere/`. Tests: `apps/api/plane/tests/contract/api/test_pages.py`,
`apps/live/tests/liviere/` (`redis-publish.test.ts` needs a Redis: `TEST_REDIS_URL=redis://…`); compatibility check against `plane-sdk==0.3.1`:
`apps/api/plane/liviere/scripts/sdk_pages_smoke.py`. The contract follows the SDK: list, retrieve, create,
`PUT`/`PATCH` (both partial), `POST`/`DELETE .../archive/`, `DELETE` (archived pages only).
Permissions are the same as in the UI (`ProjectPagePermission`).

**Content and title of a page opened in the editor.** The editor works on the Yjs document
(`description_binary`, fragments `default` and `title`) that the `live` server stores when a page is first
opened. Once it exists, the API never rebuilds it from HTML (an open editor would overwrite the change and a
browser's y-indexeddb copy would duplicate the content). Instead:

1. Django locks the page row and sends the stored binary and the change to `live`
   (`POST /live/liviere/page-edit/`, header `live-server-secret-key` = `LIVE_SERVER_SECRET_KEY`).
2. `live` computes the change against the stored document with `updateYFragment` (y-prosemirror): only the
   nodes that differ are changed, so unchanged paragraphs keep their Yjs items. If the page is open, the
   change is merged into the in-memory document as a CRDT update – editors see it immediately and text a person
   typed but `live` has not stored yet is kept. `live` returns the resulting binary, HTML and JSON.
3. Django stores binary, HTML, JSON and `name` in one write, then asks `live` to replay the update on a document
   opened in the meantime and on other `live` instances (`POST /live/liviere/page-edit/publish/`, Redis channel
   `hocuspocus:<page id>`).

If `live` cannot be reached, the API answers 503 and writes nothing. Pages without a binary (never opened) get
their HTML written directly; `live` builds the document from it on first open. `live` is found at
`settings.LIVE_URL`, else `LIVIERE_LIVE_URL`, else `http://live:3000/live/` (service name in the compose files).

The API replaces the whole content: text that is already stored but missing from the HTML sent by the client is
removed. Version history keeps the previous content (`track_page_version`; its v1.4.2 bug – it read the
non-existent `Page.description` and silently saved nothing – is fixed in this fork).

**Block API changes.** Page menu (•••) → _Block API changes_, available to the page owner and project admins
(`POST`/`DELETE /api/workspaces/.../pages/{id}/liviere/api-block/`, session only – API keys cannot reach it).
Stored as `view_props.liviere_block_api`; the app does not write page `view_props` (full width and sticky
toolbar are browser-local), but a project member sending a crafted app `PATCH` with `view_props` could
overwrite it. When on, every change through the API (update, archive, unarchive, delete) answers 409 and writes
nothing; reading works and returns `api_changes_blocked: true`.

**Locking.** `is_locked` can be set when creating a page through the API; locking and unlocking afterwards is
done in the app only (403 through the API). A locked page refuses every change through the API.

## Project activity (`/api/v1/.../projects/{id}/activity/`)

A per-project heatmap of when work happens, like GitHub contributions but finer: rows are days, columns are the
96 quarters of the day, the colour says how many actions happened in that quarter. It also gives an approximate
time (quarters with any activity × 15 min) – not logged working time. The current quarter has an amber outline
and the rest of today is dimmed; the page moves both on every quarter, without a reload.

**Period and time zone.** The page shows days and quarters in the project time zone (Project settings → General;
the browser's only until the project is loaded), like the API and `plane-log`; the log entry dialog reads its
times in the same zone. The period is in the URL, for the grid and the _Work log_ tab alike:
`?range=7d|30d|90d|month|prev_month` (default 30 days; `month` is the current month from its first day to today,
`prev_month` the whole previous month, both in the project time zone) or a custom `?from=YYYY-MM-DD&to=YYYY-MM-DD`
(at most 366 days, picked in the date field of the toolbar). The page sends `from`, `to` and `tz` to the same
`heatmap`/`events`/`logs` endpoints as before.

Code: `apps/api/plane/liviere/activity/` (catalog, recording, queries), `liviere/models.py`
(`ActivityEvent`, `ProjectActivitySettings`), `liviere/app/activity.py` and `liviere/api/activity.py`
(endpoints), `apps/web/liviere/activity/` (page, settings, sidebar item), i18n namespace `liviere`
(`packages/i18n/src/locales/*/liviere.json`; only `en` and `pl` are translated). Tests:
`apps/api/plane/tests/contract/api/test_activity.py`.

**Recording.** Every action becomes an `ActivityEvent` (project, actor, time, kind, object):

- Work items: copied from `IssueActivity`, the history Plane keeps anyway, by the Celery task
  `plane.liviere.tasks.sync_issue_activity_events` every minute (django_celery_beat row
  `liviere: sync issue activity to activity events`). Each run takes rows updated since the last copy minus
  10 minutes and skips what it already has (`source_id` is unique), so it is idempotent and needs no change to
  the upstream activity task. Migration `0002` copies the whole existing history once.
- Pages, cycles, modules, views have no history table; Django signals record them (`activity/signals.py`).
  The actor comes from `crum` (the request user, also for API keys and for page content stored by `live`
  with the editor's cookie); saves without a user (background tasks) are skipped. Page content edits count at
  most once a minute per person and page (`live` stores an open page every ~10 s). Page archive/unarchive run
  raw SQL, so `PageViewSet.archive/unarchive` and our API call `record_page_archive` (hook in
  `plane/app/views/page/base.py`).

**Catalog** (`activity/kinds.py`; off by default: reactions/votes, views): work item created, state, property,
description, comment, link/attachment, relation/sub-item, cycle/module membership, archive/delete, intake;
page created, edited, renamed, archived/deleted; cycle changed, module changed; view changed; log entry.

**Settings** – Project settings → Features → Activity (project admins): _Enable Activity_ (shows the item in
the project navigation; events are recorded either way), the counted actions, the series thresholds of the
time report and its skipped periods. Stored in
`ProjectActivitySettings`; the choice of actions applies at read time, so also to the past.

**API.** Project admins and members (not guests – events name work items a guest may not see):

| Endpoint                     |                                                                                                                                   |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `GET .../activity/heatmap/`  | sparse buckets `[{date, slot (0-95), start, count, by_kind}]` + `summary` (`events`, `active_buckets`, `active_hours`, `by_kind`) |
| `GET .../activity/events/`   | the actions, newest first, with actor and referenced work item/page/cycle/module/view (paginated like other v1 lists)             |
| `GET .../activity/settings/` | `enabled`, counted `kinds`, `series_gap_minutes`, `series_padding_minutes` (time report), `catalog`                               |

Parameters: `from`, `to` (local dates, default the last 30 days, at most 366), `tz` (IANA name, default the
project time zone), `actor` (user id), `kinds` (comma-separated, default the project setting); `events` also
takes `start`/`end` (ISO date-times, e.g. one quarter). On the day clocks go back, both copies of the repeated
hour fall into the same slots. The settings change only in the app
(`PATCH /api/workspaces/.../projects/{id}/liviere/activity/settings/`, project admin).

### Activity log (`/api/v1/.../projects/{id}/activity/logs/`)

What a person or an AI agent did and when, for work that leaves no other trace in Plane (code, servers,
research). An entry is an `ActivityEvent` with `source="log"`, `kind="log.entry"`, the text in `note`, the start
in `occurred_at` and an optional end in `ended_at`; it counts once in every quarter of its range and once in the
summary. Rules in `activity/logs.py`; migration `0003` adds the columns and `log.entry` to saved settings.

| Endpoint                                   |                                                                                      |
| ------------------------------------------ | ------------------------------------------------------------------------------------ |
| `GET .../activity/logs/`                   | entries (same parameters and format as `events/`, whatever kinds the project counts) |
| `POST .../activity/logs/`                  | new entry → 201                                                                      |
| `GET/PATCH/DELETE .../activity/logs/{id}/` | one entry                                                                            |

Body: `text` (required, ≤ 4000 characters); time as `started_at` + `ended_at`, `started_at` +
`duration_minutes`, only `duration_minutes` (ends now) or only `started_at`/nothing (a moment, one quarter);
ISO date-times, without an offset in the project time zone; at most 12 h, not in the future. Optional `issue`
(UUID or identifier such as `ORD-12`) and `page` (UUID), both of this project. Admins and members write; the
author or a project admin changes and deletes (hard delete). A `PATCH` with a new start keeps the length. The
same endpoints exist for the app under `/api/workspaces/.../projects/{id}/liviere/activity/logs/`; the
_Activity_ page has _Add entry_ and edit/delete in the list of a quarter; its _Work log_ tab (`?view=log`) lists
the entries of the chosen range by day, with the count and the time covered per day (overlapping entries and
parallel sessions count once; computed from the loaded entries), and loads more while scrolling.

**`liviere/tools/plane-log`** – a command-line client for agents (Python standard library only). It reads the
token from `~/.config/plane-mcp/env`, like the Plane MCP setup, and takes project identifiers:
`plane-log add -p ORD --minutes 40 --issue ORD-12 "…"`, `plane-log list -p ORD --date … [--at HH:MM --events]`,
`plane-log edit`/`rm`. The `plane-mcp-server` package does not know these endpoints.

**Disabling the sync** (e.g. before going back to images without our code, where the worker would log an unknown
task): `docker compose exec api python manage.py shell -c "from django_celery_beat.models import PeriodicTask;
PeriodicTask.objects.filter(name__startswith='liviere:').update(enabled=False)"`.

### Day summaries (`/api/v1/.../projects/{id}/activity/summaries/`)

A few sentences on what happened in a project on one day, mostly written by AI agents at the end of their
work: easier to read than every action or log entry. `ActivityDaySummary` (table
`liviere_activity_day_summaries`, migration `0008`): project, local day in the project time zone, author, text
(≤ 8000 characters); one per project, day and author. Not an activity event, so it adds no time. Rules in
`activity/summaries.py`.

| Endpoint                                        |                                                                                                                                                 |
| ----------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET .../activity/summaries/`                   | summaries of `from`–`to` (default the last 30 days), optionally of one `actor`, newest day first                                                |
| `POST .../activity/summaries/`                  | `{date, text}` (`date` default today, not in the future) → 201 new, or 200 with `"replaced": true` when the author already has one for that day |
| `GET/PATCH/DELETE .../activity/summaries/{id}/` | one summary; `PATCH {text}`                                                                                                                     |

Admins and members write; the author or a project admin changes and deletes. All agents of one account share
an author, so a `POST` of a second session replaces the first one's summary: `plane-log summary add` therefore
asks first and refuses without `--replace` (overwrite) or `--append` (add a paragraph);
`plane-log summary show|edit|rm` do the rest. The same endpoints exist for the app under
`/api/workspaces/.../projects/{id}/liviere/activity/summaries/`; the _Summaries_ tab of the _Activity_ page
(`?view=summaries`) lists them by day with add, edit and delete (your summary of a day opens for editing). The
time report shows the summaries of its days (JSON `days[].summaries`, the _Log entry_ column of the PDF, Markdown
and _Report_ tab; not CSV).

**Missing summaries** (migration `0011`, rules in `activity/missing.py`). With _Remind about missing summaries_ on
in the Activity settings (`remind_missing_summaries`, off by default, changed by project admins in the app only,
read in `GET …/activity/settings/`) and _Activity_ itself on, a project reports its **missing days**: days before
today in the current project time zone that had activity the grid counts and have neither a summary (one of any
author is enough) nor a dismissal. Counted activity is the kinds of the project settings outside the skipped
periods: an action inside a period does not count, a log entry counts for every local day its range `[start, end)`
touches after the periods are cut out of it (an entry 23:30–00:30 counts for both days, one ending at 00:00 only for
the first). The whole history counts, so after switching the reminders on in an older project its old days show up.
Deleting a summary brings its day back, unless the day is dismissed; a dismissal stays when a summary is written
later. Days are local dates of the current project time zone: after a zone change the activity moves to its new
days, dismissals stay on their dates.

| Endpoint                              |                                                                                                                                                                |
| ------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET .../activity/summaries/missing/` | `{enabled, timezone, today, total, results: [{date, events, log_entries, first_at, last_at}]}`, newest first; `limit` (default 100, at most 1000), `from`/`to` |

`events` counts the actions of the day and the log entries touching it (`log_entries`); `first_at`/`last_at` are the
first and last moment of counted activity that day. `total` counts every missing day of the filter, whatever the
limit. With the reminders off: `"enabled": false` and no days. The _Activity_ page and the counter next to it in the
project navigation (one request for the workspace: `GET /api/workspaces/{slug}/liviere/activity/missing-summaries/` →
`{"counts": {project_id: n}}`, the projects where you are an admin or member with both switches on) use the same
rules. **Dismissing** a day ("needs no summary") is possible in the app only, for admins and members – API keys and
`plane-log` cannot: `POST .../liviere/activity/summaries/missing/dismiss/` with `{"dates": [...]}` (days before
today, at most 1000) or `{"all": true}` (every day missing at that moment) → `{"dismissed": n, "dates": [...]}` (newly dismissed
days), `POST .../missing/undismiss/` `{"dates": [...]}` (any number, so undoing a large "dismiss all" works) →
`{"restored": n}`, `GET .../missing/dismissed/`
(`from`/`to`) → who dismissed which day and when. The list and the counter take the same number of database queries
whatever the number of days or projects (the actions are grouped by local day in the database).
`plane-log summary missing -p ORD` lists the missing days one per line (date, first–last activity, number of events),
nothing on standard output when there are none (`wc -l` gives 0; the message goes to standard error), one sentence
on standard error when the reminders are off; `--json` prints the response.

On the _Activity_ page (grid and _Summaries_ views) a banner lists the missing days, the newest few and _Show all_:
a date opens the summary editor of that day, the cross next to it marks it as not needing a summary, _Dismiss all_
asks first with the number of days and sends the dates it showed (`all` only when the list is cut at 1000), so a day
that became missing meanwhile is not dismissed unseen; a toast can undo a dismissal. The grid marks missing days with an amber dot at
their date (it opens the editor too), and the _Summaries_ view lists dismissed days of its period with _Restore_. The
project navigation shows the number next to _Activity_ (`count` of `TNavigationItem`, hook points in
`components/workspace/sidebar/project-navigation.tsx` and `components/navigation/tab-navigation-{root,visible-item,
overflow-menu}.tsx`; the tabs only take text, so there it reads "Activity (2)"). The page and the counter reload
after a summary, a dismissal, a log entry, a skipped period or the settings change, not on a timer: a day that ends
at midnight shows up at the next visit. Code: `apps/web/liviere/activity/activity-missing-banner.tsx`, `missing.ts`
(tests `missing.test.mjs`).

### Time report (`/api/v1/.../projects/{id}/activity/report/`)

How much time went into one project in a period, for weekly and monthly reports. The grid of the page keeps
counting quarters; the report counts real time from one of three sources (`source`):

- `grid` – **series of actions**, not quarter-hours: actions (not log entries; the kinds the project counts) less
  than _gap_ minutes apart form a series that lasts from the first to the last action plus _padding_ minutes, so
  a single action counts _padding_. Defaults 15 and 5, per project in the Activity settings (gap 1–120,
  padding 0–60 and not above the gap). Example: actions at 10:13 and 10:16 are 8 min (two quarters: 30).
- `log` – work log entries; an entry without an end counts 15 min, as in the _Work log_ tab. Entries count
  whatever kinds the project counts.
- `mixed` (default) – both of them per day, the difference (log − series) and as the result the rule
  **"work log + actions outside the log"** (`mixed_rule: "log_plus_actions"`): the time covered by an entry or
  by a series, counted once. Actions outside entries add to it, also those of AI agents (work items created by
  an agent at night count 5 min each unless an entry covers them).

Series are built per person; the project time is the union of everybody's ranges, so parallel work (two people,
or two agent sessions of one account) counts once, and JSON `people` gives each person's own time. Ranges are
split at local midnights of the project time zone (`tz`) and counted in real time, so the day clocks go back
has 25 hours. Every cell (a day of one source, for the project or one person) is rounded to whole minutes, half
up; the difference and totals add up rounded cells, so every format shows the same numbers. Actions just before
and just after the period still shape the series that reach into it (the report reads a margin of the series gap
on both sides): a day counts the same in a report of that day and of its month. Code: `activity/report.py` (counting, pure functions), `report_export.py` (Markdown, CSV, the table rows),
`report_pdf.py` (PDF), `report_grid.py` (levels of the PDF grid), `report_labels.py` (texts of the files in
`en`/`pl`; the app has its own in the i18n namespace, `liviere.activity.report.*` – keep the column names in step); tests `plane/tests/unit/liviere/test_activity_report.py` (hand-counted examples)
and `plane/tests/contract/api/test_activity_report.py`.

`GET .../activity/report/` (admins and members, the same parameters as `heatmap/`: `from`, `to`, `tz`, `actor`,
`kinds`) plus `source=grid|log|mixed`, `entries=0` (leave log entries and their notes out; summaries stay), `export=pdf|md|csv` (a file
instead of JSON; not `format`, which Django REST framework keeps for itself) and `lang=en|pl` (files; default
the language of the Plane profile, else English). JSON: the header fields, `totals`, `days` (`date`,
`log_minutes`, `grid_minutes`, `difference_minutes`, `result_minutes`, `summaries`, `entries`) and `people`.
PDF (A4, the main format) and Markdown: the title, the period (and the person, only with `actor`), then one
table _Date | Log entry | Work_ with a _Total_ row. _Work_ is the time of the chosen source (the source itself is
not printed). _Log entry_ is, for every person, their summary of the day, or without one the notes of their log
entries of that day, each on its own line and without times (none with `entries=0`); when the report is not
narrowed to one person and its texts come from several, every text starts with "name: ". The table (and the
_Report_ tab) leaves out days without time and without texts and says how many it left out ("No activity in this
period." when nothing is left); a day with a summary but no time stays. The totals do not change, and JSON and
CSV keep every day. The PDF draws the table line by line, so a long summary goes on over pages (the heading and,
in grey, the date repeat), and under it the activity grid of the Activity page for the days of the table, oldest
first: 96 quarters a day, the heatmap of the same query (`actor`, `kinds`; computed only for the PDF), levels as in
`grid.ts` (quartiles of the non-empty quarters of the period), Plane's blue on white with empty quarters light
grey, skipped quarters hatched, hours every 3 h repeated on every page, legend _Less … More_ bottom right; up to
366 days take a few pages. In Markdown the texts of people and agents are escaped line by line and joined with
`<br>` in their cell, so they cannot add rows, headings, lists or HTML. CSV: one row per day and a total row, minutes as numbers, UTF-8 with a BOM (spreadsheets then read
Polish letters). The app endpoint is `/api/workspaces/.../projects/{id}/liviere/activity/report/`; the
_Activity_ page shows the report in its _Report_ tab (`?view=report&source=…`, the period of the toolbar) with
_PDF_, _Markdown_ and _CSV_ buttons, and the Activity settings have the two thresholds.
`plane-log report -p ORD --month previous|current` or `--from D --to D`, with `--source`, `--format pdf|md|csv|json`,
`--lang`, `--mine`, `--no-entries`, `-o file` (a PDF needs `-o`; tests:
`python3 -m unittest liviere/tools/test_plane_log.py`).

**Skipped periods** (`.../activity/skipped-periods/`, migration `0009`, table `liviere_activity_skip_periods`,
rules in `activity/skips.py`): single ranges from–to (at most 31 days, may overlap or lie in the future) with an
optional description, e.g. a night of automated tests. The report leaves them out of every source: actions inside
them neither start nor extend a series, and what remains of series (with their padding) and of log entries inside
them is cut, so an entry 21:30–22:30 counts 30 min against a period from 22:00. The report lists the periods it
touches (`skipped`, PDF, Markdown). The grid (of the page and of the PDF) hatches their quarters but keeps counting them (the heatmap response
does not change; the page reads the periods separately). Project admins add, change and delete them in the
Activity settings (`POST`, `PATCH`/`DELETE .../{id}/` in the app; times without an offset in the project time
zone); members and `/api/v1/` (`GET`, optional `from`/`to`) only read them.

**PDF** – `fpdf2` 2.9.0 (pure Python, LGPL-3.0, with `Pillow` and `fontTools`, prebuilt wheels for the Alpine
image: no system packages, no browser, no other service) draws the file in DejaVu Sans 2.37 (regular and bold,
`activity/fonts/` with its licence: Bitstream Vera / Arev, free to use, embed and redistribute; the PDF embeds
only the used glyphs). Characters the font lacks (emoji) print as "?"; the `fpdf` and `fontTools` loggers are
set to errors only (fpdf would name missing characters, fontTools the kept glyphs), so nothing of the texts reaches
the server logs. Tests read the PDF text with `pypdf` (test group only).
`APITokenLogMiddleware` (upstream, `plane/middleware/logger.py`) stores request and response bodies of
`/api/v1/` requests in `api_activity_logs` for 14 days (`API_ACTIVITY_LOG_RETENTION_DAYS`): the PDF as
`[Binary Content]`, but JSON, Markdown and CSV reports and the `logs/` and `summaries/` requests with the texts
of entries and summaries – as the `logs/` endpoints already did before the report.

## Content search (`/api/v1/workspaces/{slug}/liviere/search/`)

Upstream search (`IssueSearchEndpoint`) matches only the title and the number of a work item, so an agent that
does not know the number reads work items one by one. This endpoint finds a phrase in the title, the description
or a comment. It is a plain substring search, not a search by meaning, and nothing leaves the server.

Code: `apps/api/plane/liviere/search/` (`queries.py` rules and queries, `privacy.py` routes kept out of the request
log), `liviere/api/search.py` (endpoint). Tests: `plane/tests/contract/api/test_content_search.py`,
`plane/tests/unit/liviere/test_content_search_snippet.py`; the timing test runs only with
`LIVIERE_SEARCH_BENCH=1` (`docker compose … run -e LIVIERE_SEARCH_BENCH=1 api-tests pytest -k timing …`).

`POST` (API key; any active workspace member) with a JSON body. The phrase is never part of a URL, so it does not
reach the request log of `RequestLoggerMiddleware` (`docker logs`) or proxy logs:

| Field      |                                                                                                                                                |
| ---------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `q`        | the phrase, 3–200 characters after trimming (400 otherwise, e.g. `q must be at least 3 characters`)                                            |
| `project`  | optional identifier (any case) or id; 404 when the key is not an active member or the project is archived; without it every project of the key |
| `limit`    | 1–100, default 20; no paging, narrow the phrase instead                                                                                        |
| `archived` | default `true`; `false` leaves archived work items out                                                                                         |

**What matches.** Case-insensitive `icontains` on `Issue.name`, `Issue.description_stripped` and
`IssueComment.comment_stripped` (plain text Plane keeps next to the HTML). A piece of a word matches, so agents
search by the stem with Polish letters: "oszust" finds "oszustwo", "zapyta" finds "zapytań". There is no
`unaccent`, so "zapytan" does not find "zapytań"; upper and lower case of Polish letters match when the
database's `LC_CTYPE` is a UTF-8 locale (the official Postgres image: `en_US.utf8`), not with `C`. `%` and `_` are
literal. Plane strips tags without adding spaces, so a phrase across two paragraphs may not match. Mentions are
stored as tags, so a mentioned person's name is not in the text.

**Which work items.** The rules of the work item list of the API: `visible_issue_q` (members above guests, guests of
projects sharing all features; restricted guests only their own work items), as an `EXISTS` per row. Deleted work
items, drafts, triage/intake work items and work items of archived projects never match; deleted comments never
match, and neither do comments of a work item that does not (also before the background task marks them
deleted). Unlike `Issue.issue_objects`, archived work items match by default (`archived: true` in the result):
projects with `archive_in` move closed work items to the archive after a month, and old decisions are what agents
look for. Comments are not filtered by `access` (INTERNAL/EXTERNAL), like the upstream comment API.

**Result.** One per work item: `match` is the best place (`title`, then `description`, then `comment`), and
`comment_matches` counts its matching comments in every case. Order: place, then newest first (`updated_at` of
the work item for title and description, the newest matching comment for comments), then id.

```json
{
  "query": "rate limit",
  "project": null,
  "limit": 20,
  "archived": true,
  "total": 1,
  "has_more": false,
  "results": [
    {
      "id": "…",
      "identifier": "LS-5",
      "project_id": "…",
      "project_identifier": "LS",
      "sequence_id": 5,
      "name": "…",
      "state": "Todo",
      "state_group": "unstarted",
      "archived": false,
      "archived_at": null,
      "updated_at": "…",
      "match": "comment",
      "comment_matches": 1,
      "snippet": "…a rate limit of 60 requests a minute…",
      "highlight": [2, 12],
      "comment_id": "…",
      "comment_created_at": "…"
    }
  ]
}
```

`snippet` is the whole title, or up to 80 characters on both sides of the first match with whitespace collapsed and
"…" where it was cut; `highlight` is `[start, end]` of the match in it (`null` when Python's case rules disagree
with the database's and the snippet is the start of the text). `comment_id` and `comment_created_at` (the newest
matching comment) only with `match: "comment"`.

**Cost.** Four queries whatever the number of matches (matching work items as ids only, matching comments counted
per work item, details of the shown work items, their newest matching comment); no index, migration or extension.
Every search scans the text columns of the workspace. Measured on the test stack (1000 work items, 3000 comments,
fresh tables without `ANALYZE`, medians): with the machine under load 13 the whole `search()` took 69 ms (work items
7 ms and comments 38 ms in Postgres, the rest round trips); under load 20–31 the queries alone took 121–287 ms and
the whole request 208–368 ms. Most of the comment query is the visibility subquery, not the text scan (13 ms without
it), so a `pg_trgm` index or `tsvector` would not help much at this size; measure on the server before adding one
(about 300 ms is the threshold).

**Request log.** `APITokenLogMiddleware` (upstream, stores `/api/v1/` requests in `api_activity_logs` for 14 days)
keeps a row for this route without `query_params`, `body` and `response_body` (hook in
`plane/middleware/logger.py`, marked `Liviere/plane fork`; routes listed in `liviere/search/privacy.py`). Other
routes are logged as before.

**`liviere/tools/plane-search`** – the command-line client for agents (Python standard library only, the same
configuration as `plane-log`: `~/.config/plane-mcp/env` or `$PLANE_LOG_ENV`):
`plane-search [-p LS] [-n 20] [--no-archived] [--json] PHRASE…` prints one line per work item
(`LS-5  [Todo]  comment (2)  Title`, archived ones as `[Done, archived]`) with the fragment indented under it
(not for a title match) and `N of TOTAL` at the end; `--json` prints the response. Tests:
`python3 -m unittest liviere/tools/test_plane_search.py`. Install like `plane-log`, as a copy of the file in
`~/.local/bin`.

**Going back** to images without our code: nothing to disable; no tables.

## Decision register (`/api/v1/.../projects/{id}/liviere/decisions/`)

A list of the decisions a project keeps to, one rule each ("Returns are accepted for 30 days"), with a state, an
area, the work items and sources it comes from and a history, so that the owner can look them up and change their
mind, and AI agents can read and write them. The register is the source of truth for the owner's decisions: agent
memory and rule files point to decision numbers, and the register wins when they disagree.

Code: `apps/api/plane/liviere/decisions/` (`rules.py` states, operations and field checks, `services.py` writes,
`queries.py` filters, queues and search, `issues.py` work item links, `importer.py`, `serialize.py`, `endpoints.py`
handlers shared by both trees, `routes.py`), `liviere/app/decisions.py` and `liviere/api/decisions.py` (views),
`liviere/models.py`, migration `0010` (tables `liviere_decision_settings`, `_areas`, `liviere_decisions`, `_issues`,
`_relations`, `_events`). Tests: `plane/tests/contract/api/test_decisions.py`, `test_decisions_import.py` (on
`data/decisions_sample.json`, an invented tea shop), `plane/tests/unit/liviere/test_decision_rules.py`.

**Switch.** Per project, off by default: `PATCH .../liviere/decisions/settings/ {"enabled": true}` (project admins,
also with an API key; the settings page comes with the web app). While off, every other route answers
`404 {"error": "Decisions are not enabled in this project", "code": "decisions_disabled"}` and nothing can be
written. Project admins and members read and write; guests and people outside the project get 403 (a workspace
admin who is a guest of the project gets in, as everywhere in `allow_permission` – also to the switch, which is
otherwise for project admins only). The same routes and responses
exist for the app under `/api/workspaces/.../projects/{id}/liviere/decisions/`, plus
`GET /api/workspaces/{slug}/liviere/decisions/enabled-projects/`.

**A decision** (the fields of the import file): `number` (per project, 1–1,000,000, from a counter row locked for
the write, so parallel writes get different numbers; never handed out again), shown as `identifier` `DEMO-D12`; `title` (the rule,
≤ 500), `rationale`, `rejected`, `note`; `area`, `mechanism` (an area of the project's own two-level list) and an
optional second `area2`; `kind` (`product`, `architecture`, `process`, `operations`); `status`; `decided_by` (`user`
– the owner, `agent`, `unknown`) and `confirmed`; `decided_on`, `review_on`, `review_condition` (a date or a condition
to come back); `issues` (work items such as `DEMO-3`), `sources` (where it is written, e.g. `memory:notes.md`),
`supersedes` and `superseded_by` (a list: a decision split into several rules has several successors), `related`
(symmetric); `pending_rollout` with `rollout` (`reason`, `at`, `by`, `channel`); `needs_review` and `estimated` (the
fields of an imported decision that are guesses); `queues` (the queues it is in).

**States and operations.** `proposed`, `active` (in force), `deferred`, `done` (a one-off decision carried out),
`superseded`, `revoked`. Every change is its own route and leaves a history entry (account, time, channel `app` or
`api`, `kind`, changes `{field: [old, new]}`). "Session" is the app (the owner in the browser), "key" an API key
(agents); `by: "user"` says that the owner decided, `rollout: true` puts a key's change in the coordinator's inbox.

| `POST .../{number}/…` or route                                                                                                                                              | From                                    | Result                              | `decided_by` / `confirmed`                                          | Waits for rollout                                                                       |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------- | ----------------------------------- | ------------------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| `POST decisions/`                                                                                                                                                           | –                                       | `active`                            | session `user`/true; key `agent`/false, with `by: user` `user`/true | session; key with `rollout`                                                             |
| `POST decisions/propose/`                                                                                                                                                   | –                                       | `proposed`                          | `agent`/false (session `user`/false)                                | never                                                                                   |
| `accept/` (optional `title`, `rationale`: change and accept)                                                                                                                | proposed                                | active                              | session `user`/true; key unchanged or `by`                          | session; key with `rollout`                                                             |
| `confirm/`                                                                                                                                                                  | active, deferred, done; not confirmed   | –                                   | `user`/true (the owner's word, also with a key)                     | no                                                                                      |
| `defer/` (`review_on` and/or `review_condition`)                                                                                                                            | active                                  | deferred                            | –                                                                   | session; key with `rollout`                                                             |
| `resume/`                                                                                                                                                                   | deferred                                | active, review fields cleared       | –                                                                   | session; key with `rollout`                                                             |
| `done/`                                                                                                                                                                     | active, deferred                        | done, review fields cleared         | –                                                                   | cleared                                                                                 |
| `revoke/` (optional `reason`)                                                                                                                                               | active, deferred; proposed (= rejected) | revoked                             | –                                                                   | session; key with `rollout` (never for a proposal)                                      |
| `supersede/` (one decision, or `{"decisions": [...]}`, at most 10)                                                                                                          | active, deferred, done                  | old `superseded`, new `active`      | as for a new decision                                               | new: session; old: cleared                                                              |
| `review/` (new `review_on`/`review_condition` or none)                                                                                                                      | active, deferred                        | –                                   | –                                                                   | no                                                                                      |
| `import-review/` (optional `decided_by`, `decided_on`, `status`, and for an active or deferred result `review_on`, `review_condition`; required when corrected to deferred) | `needs_review`                          | `needs_review`, `estimated` cleared | `unknown` → session `user`/true; key must send `decided_by`         | no                                                                                      |
| `link/` (`issues`, `sources` to add)                                                                                                                                        | any                                     | –                                   | –                                                                   | no                                                                                      |
| `ack/` (optional `issues` of the rollout)                                                                                                                                   | waits for rollout                       | cleared                             | –                                                                   | cleared                                                                                 |
| `PATCH {number}/`                                                                                                                                                           | any                                     | –                                   | –                                                                   | when the `title` of an active or deferred decision changes: session; key with `rollout` |

`PATCH` changes `title` (a correction: a change of meaning goes through `supersede/`), `rationale`, `rejected`, `note`,
areas, `kind`, `issues`, `sources`, `related`, `review_on` and `review_condition`; a changed field leaves `estimated`.
`supersede/` is one transaction (counter, the old decision locked and checked, the new ones, both history entries);
new decisions take the areas, kind, rationale, work items and related decisions of the old one unless given. A
change still waiting for rollout is never lost: the successors of a decision that waits inherit the flag (reason
`supersedes`), and an operation on a decision that waits moves the reason and time to itself, also through a key
without `rollout`. Decisions are never deleted, and an area with decisions cannot be deleted (`RESTRICT`; a project
deleted for good takes its areas and decisions with it). Decision rows are locked `FOR NO KEY UPDATE`, so two writes
relating A and B the other way round do not deadlock; should Postgres abort one anyway, the answer is
`409 {"code": "conflict"}` and the write can be retried. A 400 is `{"error", "code", "field", "number"}`; the codes are `ERROR_CODES` in
`rules.py` (e.g. `invalid_transition`, `already_superseded`, `issue_not_found`, `validation_error`).

**Queues** (`GET .../queues/`, counts and `today`; `?queue=` on the list): `confirm` – in force, decided by somebody
else than the owner, not confirmed; `review` – active or deferred with `review_on` at most 14 days from today in the
project time zone, past dates too (a condition alone never enters it); `rollout` – waits for rollout and not
superseded; `proposed`; `imported` – `needs_review`. `GET .../inbox/` is the coordinator's inbox: the `rollout`
queue oldest first, each with `rollout.reason` (`created`, `accepted`, `supersedes`, `revoked`, `deferred`,
`resumed`, `corrected`); `POST .../{number}/ack/` takes it off once rules and code follow.

| Endpoint                                  |                                                                                                                                                                                          |
| ----------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET`, `PATCH settings/`                  | `{enabled, last_number}`                                                                                                                                                                 |
| `GET .../decisions/`                      | in force by default; `area` (also as `area2`), `mechanism`, `status` (comma-separated or `all`), `kind`, `queue`; paginated like other v1 lists (`per_page` ≤ 1000, `cursor`), by number |
| `POST .../decisions/search/`              | `{q, limit (≤ 200), area, mechanism, status, kind, queue}` → `{total, limit, has_more, results}`, newest first, every state by default                                                   |
| `GET`, `PATCH .../{number}/`              | one decision with `history` and `chain: {previous, next}` (number, identifier, title, status, decided_on, supersedes)                                                                    |
| `GET`, `POST areas/`, `PATCH areas/{id}/` | `{results: [{id, key, name, sort_order, mechanisms: [...]}]}`; new area or mechanism (`parent`); `name`, `sort_order`                                                                    |
| `POST import/[?commit=1]`                 | the import file (below)                                                                                                                                                                  |

**Search.** Every word of `q` (3–200 characters) must appear, case-insensitive, in the title, rationale, rejected
options or note (`icontains`, like the content search): agents search by the stem with Polish letters ("zwrot" finds
"zwroty"); there is no `unaccent`, so "zolw" does not find "żółw". The phrase goes in the body: it never reaches a URL
or a request log. A superseded decision in the results names its successors in `superseded_by`.

**Work items.** `issues` are resolved among the work items of the workspace the writer may see (the rules of the
content search, archived work items included: closed work items are archived after a month and old decisions point
to them); one that is not found is a 400 (`issue_not_found`). Reading checks again for the reader: everybody gets the
`identifier`, only a reader who may see the work item gets `id`, `name` and `archived` (`visible: false`
otherwise), so a decision never shows the title of a work item of a project the reader is not in; a work item
deleted after it was linked is not visible to anybody.

**Import** (`POST .../import/`, the file as the body; a dry run unless `?commit=1`). Format 2:
`{"format": 2, "project": "DEMO", "areas": [{"key", "name", "mechanisms": [{"key", "name"}]}], "decisions":
[{...the fields above...}]}`, at most 2000 decisions (250 are about 150 kB, well under `FILE_SIZE_LIMIT`, 5 MB by
default, the limit of Django and of the proxy). All checks come first and every error is listed with the decision
number and the field: known areas and mechanisms, required fields, values, dates, `area2`, an unknown author or date
needs `needs_review`, targets of `supersedes` and `related` exist (in the file or the project), a `supersedes` target
is `superseded`, no cycle, numbers unique and not used in the project (a second run is refused with the list of
collisions, nothing is overwritten). Then one transaction: missing areas are created (existing ones keep their
names), the decisions come in with their numbers, dates, states, authors, `confirmed` and chains as in the file
(the channel does not change `decided_by`, `pending_rollout` is never set), one `imported` history entry each, and
the counter moves past the highest number. The dry run performs the same write and rolls it back. A work item that
cannot be found is a warning: the decision comes in without that link and `ticket:DEMO-99 (not found)` is added to
its `sources`. The answer: `{dry_run, errors, warnings, summary: {decisions, by_status, areas_created,
mechanisms_created, needs_review, issue_links, issues_not_found}, sources: {source: [numbers]}, last_number}`
(400 with `code: "import_rejected"` when there are errors).

**Request log.** Decision routes carry decision text, so `APITokenLogMiddleware` keeps their rows in
`api_activity_logs` without query string and bodies (`liviere/search/privacy.py`), in both trees: a request with an
API key sent to the session routes is refused (401) but logged all the same. Errors name numbers and fields, never
the text; text with NUL characters or lone surrogates (which Postgres cannot store) is refused with
`validation_error`.

**`liviere/tools/plane-decision`** – the command-line client for agents (Python standard library only, the same
configuration as `plane-log`: `~/.config/plane-mcp/env` or `$PLANE_LOG_ENV`). Decisions are given as `12`, `D12`
or `DEMO-D12`.

```sh
plane-decision add -p DEMO --area zamowienia/zwroty --kind product --issue DEMO-3 \
  --rationale "Klienci często otwierają paczkę dopiero po 2–3 tygodniach." "Zwrot przyjmujemy do 30 dni od dostawy"
plane-decision propose -p DEMO --area zamowienia/zwroty --kind operations "Raport ze zwrotów przychodzi mailem raz w tygodniu"
plane-decision list -p DEMO --area zamowienia --brief   # every page: "DEMO-D2  Zwrot przyjmujemy do 30 dni od dostawy"
plane-decision show -p DEMO D2
plane-decision search -p DEMO zwrot dni                # every state; "[superseded → DEMO-D2]"
plane-decision supersede -p DEMO D2 "Zwrot przyjmujemy do 60 dni od dostawy" --by user
plane-decision supersede -p DEMO D9 "Pierwsza reguła" "Druga reguła"   # a split
plane-decision revoke|defer --until D|--when T|done|confirm|accept -p DEMO D7
plane-decision link -p DEMO D2 --issue DEMO-20 --source CLAUDE.md:41
plane-decision inbox -p DEMO; plane-decision ack -p DEMO D10 --issue DEMO-20
plane-decision areas -p DEMO; plane-decision areas add -p DEMO zamowienia/wysylka "Wysyłka"
plane-decision import -p DEMO decisions.json [--commit]  # dry run unless --commit; then "source → decisions"
```

`--json` prints the response of reads. Rules for agents (not permissions – the account is shared): the project
coordinator writes decisions with `add`, `supersede`, `revoke` and the like; an executing session only uses
`propose`, `list`, `show` and `search`; `confirm` and `accept --by user` (and `--by user` in general) only on the
owner's word. Tests: `python3 -m unittest liviere/tools/test_plane_decision.py`. Install like `plane-log`, as a copy
of the file in `~/.local/bin`.

**Going back** to images without our code: nothing to disable; the tables stay unused. `migrate liviere 0009` on a
fork image removes them.

### Decision register page (`/:workspace/projects/:id/decisions`)

The owner reviews the decisions of a project in the browser and changes their mind there; the endpoints are the
session tree of the section above (`/api/workspaces/{slug}/projects/{id}/liviere/decisions/…`).

Code: `apps/web/liviere/decisions/` (page, settings, data hooks, `model.ts` with the logic without React,
`map-geometry.ts`), `apps/web/liviere/navigation.ts` (the one hook adding our items to the project navigation),
routes in `app/routes/extended.ts`, i18n `liviere.decisions.*`. Hook points in official files: the navigation hook
in `components/navigation/use-navigation-items.ts` and `components/workspace/sidebar/projects-list-item.tsx`,
the settings tab `features_decisions` in `packages/types/src/settings.ts`, `packages/constants/src/settings/project.ts`
and `components/settings/project/sidebar/item-icon.tsx`. Tests: `node --test apps/web/liviere/decisions/*.test.mjs`
(Node strips the types of `model.ts` and `map-geometry.ts` itself, so those two files import nothing at run time but
types; `i18n.test.mjs` checks that `pl` and `en` have the same keys).

**Access.** Project settings → Features → _Decisions_ (project admins) turns the register on and the _Decisions_
item of the project navigation with it. The page lets in project admins and members; guests get _No access_ without
a request, a turned-off register (also when it is turned off meanwhile: 404 `decisions_disabled`) _not turned on_.
A workspace admin who is a guest of the project is let in by the API but not by the page, as for _Activity_.

**Data.** The page loads the whole register once (`GET …/decisions/?status=all&per_page=1000`, following
`next_cursor`, at most 5 pages; it warns when the list is cut) and filters it in the browser; queue counts
(`queues/`), areas (`areas/`) and the details of an opened card (`<number>/`, history) come separately, the
search goes to `POST search/` 300 ms after the last keystroke (3–200 characters; a decision number such as
`D12`/`DEMO-D12` or a linked work item identifier also matches, in the browser). Fine up to about 2000 decisions
(the import limit, ~2 MB); beyond that the list should move to the server filters and paging. Every change
reloads the list, the counts, the areas and open details (SWR keys `LIVIERE_DECISIONS_<project>_*`).

**URL.** `?view=areas|map&area=<key>&mech=<key>&queue=<queue>&status=current|proposed|deferred|done|past|all&kind=<kind>&d=<number>`;
defaults are left out, `?d=12` opens decision 12 (and widens the filters when they hide it). The search phrase is
never in the URL, like the API keeps it out of request logs.

**Areas view.** Area tree with counts after the filters (mechanisms unfold under the selected area; on a phone the
tree folds above the list), cards grouped by area, or by mechanism within an area ("General" for none, "From area:
X" for decisions having it as their second area). Badges come from the server's `queues` of each decision; review
and return dates are compared with `today` of `queues/` (the project's day).

**Actions** – one request each; the page never builds a change out of several:

| State                                | Button                              | Request                                                                   |
| ------------------------------------ | ----------------------------------- | ------------------------------------------------------------------------- |
| imported (`needs_review`)            | Reviewed, correct / Correct         | `import-review/` with nothing / with `decided_by`, `decided_on`, `status` |
| active, deferred, done not confirmed | Confirm                             | `confirm/`                                                                |
| active with a review date/condition  | Reviewed, stays                     | `review/` with the next date or condition, or none                        |
| active                               | Change                              | `supersede/`: one new version or a split (`decisions`, ≤ 10)              |
| active                               | Defer                               | `defer/` with a date or a condition                                       |
| active, deferred                     | Done / Revoke                       | `done/` / `revoke/` (confirmed, optional reason)                          |
| proposed                             | Accept / Change and accept / Reject | `accept/` / `accept/` with `title`, `rationale` / `revoke/` (confirmed)   |
| deferred                             | Back to it / Move the return        | `resume/` / `review/`                                                     |

Errors show a text by the API `code` (`invalid_transition`, `already_superseded`, `conflict`, …) and the server
text for others. `ack/` and the import stay in the terminal (`plane-decision`).

**Map.** All areas at once, rows with a number dot coloured by state; dashed lines for "supersedes" (one per
successor), solid ones for "related". Hover highlights a decision's lines, a click opens its card in a side panel
with the same actions. Kind, search and queue dim what does not match; the state filter is off (old versions are
part of the chains). By default no line is drawn (the owner's decision: the full web is unreadable at a few
hundred decisions); pointing at a decision or opening it shows its "supersedes" and "related" lines, and _Show all
lines_ shows every line until the map is left (not remembered); below 768 px the boxes stack without lines. Drawing is measured as `liviere-decisions-map-lines`
(`performance.getEntriesByName(...)` in the console). An invented register to try it on:
`node apps/web/liviere/decisions/fixtures/generate-sample.mjs --decisions 300 --areas 20 > /tmp/sample.json`,
then `plane-decision import` into a project with the register on.

## New work items (`/:workspace/new-work-items`)

Most work items here are created by AI agents (API key, MCP). _New_ lists the work items somebody else created in
my projects that I have not opened yet, with a counter in the workspace sidebar.

Code: `apps/api/plane/liviere/unread/queries.py` (rules), `liviere/models.py` (`WorkItemOpen`,
`UnreadWorkspaceCutoff`, `UnreadProjectCutoff`), `liviere/app/unread.py` (endpoints), `apps/web/liviere/unread/`
(page, sidebar item, `markWorkItemOpened`), i18n namespace `liviere` (`liviere.unread.*`). Tests:
`apps/api/plane/tests/contract/app/test_unread_work_items.py`.

**Rules.** A work item is new for a person when all of these hold:

- it is listed normally (`Issue.issue_objects`: no drafts, triage/intake, archived or deleted items, no archived
  projects), in any state;
- the person is an active member of its project and may see others' work items (guests only with
  `guest_view_all_features`; a restricted guest sees only their own, which never count);
- somebody else created it (a work item without an author counts too);
- it was created after the person's cutoff of the project and there is no `WorkItemOpen` row for it.

The cutoff is the latest of three times: the workspace cutoff (`UnreadWorkspaceCutoff`, set to the migration time
for every existing workspace by migration `0004`, so nothing that existed at deployment is new), the time the
person joined the project (`ProjectMember.created_at`, so a newcomer does not inherit the project's history) and
the person's _Mark all as read_ time for the project (`UnreadProjectCutoff`). No rows are written per work item
except when one is opened.

Plane adds a person to a project again by re-activating the old `ProjectMember` row (`bulk_update`, no signal,
old `created_at`). The periodic task `plane.liviere.tasks.sync_unread_memberships` (every minute,
django_celery_beat row `liviere: sync memberships for new work items`, migration `0006`) compares memberships with
`UnreadMembershipState`; a membership seen inactive and active again moves the person's cutoff of the project to
the last check that saw it inactive, so the time away does not show up as new (at most the last minute before the
re-activation does). It is one cutoff per project, so work items not opened before leaving count as read too.

**Opened = peek or full page.** The web app calls
`POST /api/workspaces/{slug}/projects/{id}/liviere/work-items/{id}/opened/` (session only, idempotent, 204; 404 when
the person may not see the work item) from two hooks: the peek overview (`components/issues/peek-overview/root.tsx`,
after `fetchIssue`; every peek – layouts, _Your work_, Home, Inbox, pages – renders this component) and the full
page (`app/(all)/[workspaceSlug]/(projects)/browse/[workItem]/page.tsx`). The upstream `retrieve` endpoints are not
used: `fetchIssue` also retrieves the parent of the opened item and the edit modal retrieves its item, which would
mark items nobody opened. Reading a work item through `/api/v1/` never marks it, also with the person's own key.
Opening from the edit modal or the intake view does not count.

**Endpoints** (session; any workspace role):

| Endpoint                                             |                                                                                                                                                                                                                                                             |
| ---------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /api/workspaces/{slug}/liviere/new-work-items/` | newest first: `{results, has_more, as_of}`; `projects` (comma-separated ids), `per_page` (≤ 200, default 50), `older_than` + `older_than_id` (`created_at` and `id` of the last item – keyset paging, so items opened meanwhile do not shift the next page) |
| `GET .../new-work-items/count/`                      | `{total, by_project, as_of}`                                                                                                                                                                                                                                |
| `POST .../new-work-items/mark-read/`                 | `{before, project_ids?}` → `{cleared}`; moves the person's cutoff of the projects (all or the given ones) to `before`, never back                                                                                                                           |

`before` must be the `as_of` the server returned (400 when missing or in the future), so the browser clock never
decides what is marked and items created after the list was loaded stay new. Known gap: `created_at` is set before
the creating transaction commits, so a work item committed a few milliseconds after `as_of` with an earlier
`created_at` can be marked read without having been listed.

**Web.** Sidebar item _New_ with the count (hook in `components/workspace/sidebar/sidebar-menu-items.tsx`; always
shown, not part of _Customize navigation_, which would need the upstream `UserPreferenceKeys` enum), refreshed
every minute, on focus and after every change. The page (route in `app/routes/extended.ts`) has a project filter
(`?projects=`) and _Mark all as read_; a row opens the peek (the full page on phones) and disappears once opened.

**Going back** to images without our code: nothing to disable; the tables stay unused. `migrate liviere 0003` on a
fork image removes them.

### Push notifications

A system notification (Web Push, e.g. Firefox on Windows) when somebody else creates a work item in a project I
chose. Code: `apps/api/plane/liviere/push/` (`config.py` VAPID keys, `webpush.py` sending, `notify.py`
recipients and texts, `messages.py`, `signals.py`), `liviere/app/push.py` (endpoints), `liviere/models.py`
(`PushSubscription`, `PushProject`, migration `0005`), `apps/web/liviere/push/` and the service worker
`apps/web/public/liviere/push-sw.js`. Tests: `apps/api/plane/tests/contract/app/test_push_notifications.py`,
`apps/api/plane/tests/unit/liviere/test_webpush.py`.

**Keys** – environment only, never in the repository; all three or push stays off (the profile section then says
it is unavailable, subscribing answers 503 and nothing is queued):

| Variable                        |                                                                                                                                                                                                            |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `LIVIERE_VAPID_PUBLIC_KEY`      | base64url of the uncompressed P-256 public point (65 bytes)                                                                                                                                                |
| `LIVIERE_VAPID_PRIVATE_KEY`     | base64url of the 32-byte private scalar (must match the public key)                                                                                                                                        |
| `LIVIERE_VAPID_SUBJECT`         | `mailto:…` or `https://…` contact for the push services                                                                                                                                                    |
| `LIVIERE_PUSH_COALESCE_SECONDS` | optional: window collecting a project's new work items into one push (empty or invalid = 15, `0` = one push per work item, at most 300: a waiting countdown task holds an unacknowledged RabbitMQ message) |

`api` and `worker` both need them (`x-app-env` in `deployments/cli/community/docker-compose.yml` passes them; the
local `docker-compose-local.yml` reads `apps/api/.env`). The web app gets the public key from the API.

**Flow.** `post_save` of a new `Issue` (app, `/api/v1/` with an API key, MCP) does its work with
`transaction.on_commit`; nothing happens in the request when the keys are missing or the item is a draft, and
neither the receiver nor a broker failure breaks creating the work item. Work items are read from
`Issue.issue_objects` (no drafts, triage, archived, deleted) and sent to every browser of every recipient: people
who chose the project (`PushProject`, per account) who are active members allowed to see others' work items – the
rules of _New_. Own work items are never new, so their author gets nothing about them. Not notified: items created
by `bulk_create` (imports) and intake items accepted later.

**One notification per project and window.** The tag is `liviere-new-<project id>`, so a newer notification
replaces the older one and the notification centre keeps one entry per project. That alone does not stop the
pop-ups: on Windows the toast pops up again on every replacement (live test: a parent and two sub-items 3 s apart
gave 3 pop-ups), even without `renotify`. So the server coalesces: the first work item of a project committed
after a quiet spell takes the cache key `liviere-push-pending-<project id>` (`cache.add`, two windows long) and
queues `plane.liviere.tasks.notify_project_work_items` with a countdown of `LIVIERE_PUSH_COALESCE_SECONDS`
(default 15 s); later work items queue nothing while the key exists. The task deletes the key before it reads
anything, so a work item committed after that queues the next window (never lost; one committed right at the
boundary may give one extra notification). A recipient gets the push only when at least one of their new work
items was created in the window (from 5 s before its first work item), so an older unread item never pops up
again because of somebody's – or their own – new work item. If the cache fails, every work item queues the
project task (no coalescing, nothing lost); with the window `0` every work item queues
`plane.liviere.tasks.notify_new_work_item` at once, as before. The title counts only the recipient's
new work items created in the window (with the window `0`: from that work item on), never the older unread ones of
the project: with one, `LS-7 · Project name` and a click opens the work item (which marks it as read); with more,
`LS: 4 new work items` (Polish for a `pl` profile language: `nowe elementy pracy` / `nowych elementów pracy`) and a
click opens _New_ filtered to the project, which lists the older unread ones too. The body is the title of the
newest one in the window. Nothing else of the work item is sent. Notifications come up to one window late.

**Sending** (`webpush.py`): aes128gcm (RFC 8291, `http-ece`) and a VAPID JWT (RFC 8292, ES256 with `PyJWT`), TTL
24 h. The endpoint comes from the browser, so it must be `https://` on a known push service
(`updates.push.services.mozilla.com`, `fcm.googleapis.com`, `*.notify.windows.com`, `*.push.apple.com`; checked when
subscribing and when sending) and the request goes through `pinned_fetch` like webhooks. 404/410 removes the
subscription, and so do 400/403 (the subscription does not match our keys, e.g. after they changed) and five
failures in a row; a failure is never retried. An error with one subscription never stops the others. Titles and
bodies are cut to 150/500 characters (payload well under the ~4 KB push services accept). A person keeps at most 10
browsers (subscribing another drops the oldest); an endpoint already stored with other keys is refused (409); the
test notification is limited to 5 a minute. All pushes share the default Celery queue; at our volume (tens of work
items a day) a separate queue is not needed.

**Signing out** (`user_logged_out`) removes all push subscriptions of the person – the browser cannot be told apart
from their other browsers. After the next sign-in the web app registers the subscription this browser still has
again, but only for the account that turned push on in it (remembered in `localStorage`); for another account the
profile shows push as off until they turn it on themselves. A subscription made with old VAPID keys is replaced.

**Endpoints** (session, user-level – the profile page is outside a workspace):

| Endpoint                                |                                                                                                                 |
| --------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `GET /api/users/me/liviere/push/`       | `available`, `public_key`, workspaces with the projects one may choose (`selected`)                             |
| `PUT .../push/projects/`                | `{project_ids}` – the whole choice                                                                              |
| `POST`/`DELETE .../push/subscriptions/` | `{endpoint, keys: {p256dh, auth}}`; the same browser signed in with another account takes the subscription over |
| `POST .../push/test/`                   | a test notification to my browsers (queued task)                                                                |

**Web.** Profile settings → Notifications → _Push notifications_ (hook in
`components/settings/profile/content/pages/notifications/root.tsx`): _Enable in this browser_ asks for the browser
permission only on that click, then project switches, _Send a test_ and _Turn off_. The service worker is registered
with the scope `/liviere/push/`, so it controls no page and cannot clash with an app worker at `/` (the old unused
`public/sw.js` is left alone). A click focuses a tab already showing the target or opens a new one.

**Going back** to images without our code: nothing queues the push task there; disable the membership sync first
(the `liviere:` periodic tasks, see _Disabling the sync_ above). To stop pushes while staying on a fork image,
remove one of the three variables.

## Alerts (`/api/v1/.../projects/{id}/liviere/alerts/`)

Messages of scripts and AI agents to the people of a project ("the nightly backup failed", "the disk is 92% full"),
with notifications that get louder with the level, because a lone e-mail is easy to miss. Each project turns the
feature on separately.

Code: `apps/api/plane/liviere/alerts/` (`rules.py` levels, states and field checks, `services.py` writes,
`queries.py` filters and counts, `delivery.py` when notifications are due, `notify.py` push and e-mail,
`email_limit.py` the limit of e-mails, `messages.py` texts, `serialize.py`, `endpoints.py` handlers shared by both
trees, `routes.py`), `liviere/app/alerts.py` and `liviere/api/alerts.py` (views), the e-mail templates
`plane/liviere/templates/liviere/alerts/{alert,digest}.{html,txt}`, `liviere/models.py`, migrations `0012` (tables
`liviere_alert_settings`, `liviere_alerts`, `liviere_alert_push_opt_outs` and the periodic task row) and `0014`
(the e-mail limit: `api_token_id` and `email_deferred_at` of `liviere_alerts`, table `liviere_alert_email_sends`) and
`0015` (flows: `flow` of `liviere_alerts`, `log_flow` and `info_flow` of `liviere_alert_settings`), tasks
`plane.liviere.tasks.notify_alert` and `repeat_alert_notifications`, and `kind: "alert"` in the service worker
`apps/web/public/liviere/push-sw.js`. Tests: `plane/tests/contract/api/test_alerts.py`,
`plane/tests/contract/app/test_alert_notifications.py`, `plane/tests/contract/app/test_alert_email_limit.py`,
`plane/tests/contract/api/test_alert_flows.py`.

**No passwords, tokens or customer data in alerts.** The title and body go out by e-mail (outside the server) and
through the browsers' push services; write what happened and where to look, not the secret itself.

**Levels.**

| Level      | Push                                       | E-mail                                         | Flow (below)                       |
| ---------- | ------------------------------------------ | ---------------------------------------------- | ---------------------------------- |
| `log`      | –                                          | –                                              | per project, default `none`        |
| `info`     | yes                                        | –                                              | per project, default `acknowledge` |
| `warning`  | yes                                        | once                                           | always `full`                      |
| `critical` | yes, again every `critical_repeat_minutes` | at once, again every `critical_repeat_minutes` | always `full`                      |

**States.** `open` → `acknowledged` (a person in the browser saw it: repeats stop) → `resolved` (the source, or a
person, says the problem is over), or `closed` (over without a resolution: closed at once, or closed by acknowledging,
see the flows). An `open` or `acknowledged` alert holds its `key`: the same key reported again bumps it
(`occurrences`, `last_seen_at`) without notifying, also after it was acknowledged, so a check that keeps failing every
5 minutes does not ring again after somebody acknowledged it. A higher level escalates it instead: new level, title,
body, source and `email_to`, `open` again (the acknowledgement is cleared), the flow of the new level by the current
settings, and notified anew. A lower or equal level never lowers it. After `resolve` (or after the acknowledgement
that closes an alert of the `acknowledge` flow) the key is free and the next report creates a new alert.

**Flows** (owner's decision of 2026-12-11). What an alert needs before it is over, chosen per project for
`log` and `info` (`log_flow`, `info_flow` in the settings), fixed for `warning` and `critical`:

| Flow          | After the report | Buttons in the browser    | _Acknowledge_                          |
| ------------- | ---------------- | ------------------------- | -------------------------------------- |
| `none`        | `closed` at once | none                      | – (nothing to acknowledge)             |
| `acknowledge` | `open`           | _Acknowledge_             | `closed`, with `acknowledged_by`/`_at` |
| `full`        | `open`           | _Acknowledge_, _Resolved_ | `acknowledged`, keeps the key          |

- Defaults: log `none` (as before flows), info `acknowledge` (an info is news, not necessarily a problem: taking it in
  is enough). The settings page marks them as recommended.
- An alert keeps the flow it got when it was created (`flow` in the response); a changed setting applies to new
  reports only. Alerts that existed before `.9` (migration `0015`): logs `none`, the rest `full` – they end as they
  would have; existing settings get the defaults, so new info alerts of every project close with _Acknowledge_.
- `resolve` (by id or by key) works on `open` and `acknowledged` alerts in every flow, so a source may close an alert
  of the `acknowledge` flow itself; an alert of the `none` flow is already closed (`changed: false`).
- Level, not flow, decides the notifications: a log never pushes or e-mails, also when it waits for an
  acknowledgement; an info of the `none` flow is stored `closed` and still pushes once.
- Merging by key: a log of the `none` flow never merges. An info of the `none` flow with a key bumps an alert holding
  the key at its level or above (an info from before the setting changed, a warning, a critical) without notifying,
  as before; when nothing holds the key, or an open log does, it is a new alert, closed at once, pushed once, and the
  log stays as it is (not escalated, not closed). Alerts of the `acknowledge` and `full` flows merge as described
  under _States_.
- **Repeated reports.** An info of the `none` flow reported again with the same key while nothing holds it pushes
  every time; an alert of the `acknowledge` flow frees its key when acknowledged, so the next report of a problem
  that still lasts is a new alert that pushes again (the rule "acknowledging does not let it ring again" holds for
  the `full` flow only). For a problem that lasts, report a `warning`, or choose `full` for info.
- `status=closed` therefore means: a log or info closed at once (`acknowledged_at` null) or an alert of the
  `acknowledge` flow closed by a person (`acknowledged_by`/`_at` set). Keyed reports of a project take a lock on its settings row one at a
  time, so two parallel reports of a new key give one alert (`created` and `bumped`) and no rejected insert ever
  writes the alert text into the database server's log; a partial unique index on the key of holding alerts stays as
  the guarantee. **Report repeating checks with a `key`**: without one every call is a new alert with its own
  notifications, limited only by the API key throttle (60 requests a minute).

**Switch and roles.** Settings `{enabled, email_recipients, critical_repeat_minutes, log_flow, info_flow}`: off,
no addresses, 60, `none`, `acknowledge` by default; addresses lower-case, distinct, at most 20; the interval 5–1440
minutes; a flow one of `none`, `acknowledge`, `full` (otherwise `400 invalid_flow`). Read by project admins and
members in both trees, changed only by project admins in the browser (`PATCH` with an API key: 405 – a key must not
add an address of its own). While off, every other route answers
`404 {"error": "Alerts are not enabled in this project", "code": "alerts_disabled"}`. Project admins and members
report, read, acknowledge (browser only) and resolve; guests and people outside the project get 403. Errors are
`400 {error, code, field}` and never quote the content sent.

**Endpoints.** `P` = `workspaces/{slug}/projects/{id}/liviere/alerts/`, under `/api/v1/` (API key) and `/api/`
(session). `{alert}` is the alert's number (`id`).

| Endpoint                                                      | `/api/v1/`             | `/api/` | Result                                                                                                                                       |
| ------------------------------------------------------------- | ---------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET P settings/`                                             | yes                    | yes     | `{enabled, email_recipients, critical_repeat_minutes, log_flow, info_flow}`                                                                  |
| `PATCH P settings/`                                           | 405                    | admins  | any of the five fields                                                                                                                       |
| `POST P`                                                      | yes                    | yes     | `{level, title, body?, source?, key?, email_to?}` → `201 {"result": "created", "alert"}` or `200` with `"bumped"`/`"escalated"`              |
| `GET P`                                                       | yes                    | yes     | the list, newest `last_seen_at` first, pages of 50 (`per_page` ≤ 200, `cursor`); filters below                                               |
| `GET P counts/`                                               | yes                    | yes     | open alerts `{log, info, warning, critical, total}` (not acknowledged; `log` only with a log flow other than `none`)                         |
| `GET P {alert}/`                                              | yes                    | yes     | the alert                                                                                                                                    |
| `POST P {alert}/acknowledge/`                                 | 403 `session_required` | yes     | `{changed, alert}`; `acknowledged`, or `closed` in the `acknowledge` flow; an alert that is not open: `changed: false`                       |
| `POST P {alert}/resolve/`                                     | yes                    | yes     | `{changed, alert}`; an alert already resolved or closed: `changed: false`                                                                    |
| `POST P resolve/` `{key}`                                     | yes                    | yes     | `{resolved: n, results: [alert…]}`; no alert holding the key: `{resolved: 0, results: []}` (a script may call it after every successful run) |
| `GET /api/workspaces/{slug}/liviere/alerts/enabled-projects/` | –                      | yes     | `{project_ids, open_counts: {project id: {log, info, warning, critical}}}` for the menu                                                      |
| `GET`/`PATCH /api/users/me/liviere/alerts/push/`              | –                      | yes     | the profile switches: `{projects: [{id, identifier, name, workspace_slug, workspace_name, push}]}`; `PATCH {project_id, push}`               |

Fields of a report: `level` (required); `title` (required, one line, ≤ 200); `body` (text, ≤ 10,000, lines kept);
`source` (one line, ≤ 100, e.g. `backup-script`); `key` (≤ 200, no spaces); `email_to` (a subset of the project's
addresses; another address: `400 email_not_allowed`; missing: all of them; `[]`: no e-mail). An alert:
`id, project_id, level, status, flow, title, body, source, key, occurrences, first_seen_at, last_seen_at, email_to,
created_by, acknowledged_by, acknowledged_at, resolved_by, resolved_at, notify_count, last_notified_at,
next_notify_at, url` (`url` is the alerts page of the project, `/{slug}/projects/{id}/alerts/?alert={id}`).

List filters: `level=warning,critical`; the state either as `state=open|closed|all` (default `all`; `closed` =
everything not `open`) or as `status=open,acknowledged` (exact states of `open`, `acknowledged`, `resolved`,
`closed`; an unknown or empty value: `400 invalid_filter`); both `status` and `state` at once: `400 invalid_filter`
(field `status`), there is no precedence. `since`, `until`: a date (a whole day in the project's time zone) or an ISO
date and time; an alert is listed when it was seen within the range (first seen not after `until`, last seen not
before `since`).

**Notifications.** Never sent in the request. A new or escalated alert of a level that pushes gets
`next_notify_at = now` (an info closed at once too: delivery takes open alerts and closed ones with a pending
notification, which only such an info has); after the commit
the task `notify_alert(id)` delivers it, and the periodic task `liviere: repeat critical alerts` (every minute, row
in migration `0012`) delivers whatever is due – the repeats of critical alerts and first notifications whose task
was lost. Both first **reserve** the alert with one conditional `UPDATE … WHERE id = … AND status IN ('open',
'closed') AND next_notify_at <= now`, which moves `next_notify_at` to `now + critical_repeat_minutes` for a critical alert (read
from the settings at that moment, so a changed interval applies from the next repeat) and to NULL otherwise, and
counts `notify_count`/`last_notified_at`; only the run that changed the row sends. Two overlapping runs therefore
never notify twice; a worker dying between the reservation and the sending loses that one notification. Acknowledging
or resolving sets `next_notify_at` to NULL. Nothing is reserved while the feature is off or the project is archived:
repeats wait and resume (one notification) when it is on again. Tasks take only the alert id, and errors are logged
by their type only: alert text never reaches the logs, and the alert routes are private in `api_activity_logs`
(`plane/liviere/search/privacy.py`).

- **Push** to every active admin and member of the project (not guests) with a subscribed browser, minus those who
  turned alerts of the project off in their profile (`AlertPushOptOut`, on by default). The choice of projects for
  pushes about new work items (`PushProject`) plays no part, and the author is not left out. Title
  `DEMO · CRITICAL: Backup failed` (Polish for a `pl` profile: `KRYTYCZNY`, `OSTRZEŻENIE`, `INFORMACJA`), body the
  start of the alert body (or its source), tag `liviere-alert-<id>`; critical alerts add `renotify` and
  `requireInteraction`, so every repeat rings and stays until clicked. Needs the VAPID keys of _Push
  notifications_; without them only e-mail goes out. Sending, removal of dead subscriptions and the SSRF checks are
  those of _Push notifications_ (`deliver()`/`send_to()` unchanged).
- **E-mail** (warning, critical) through the instance SMTP configuration (God mode → Email, the same as the password
  reset); without an SMTP host nothing is sent. One message per address of the project's settings (or of the alert's
  `email_to` still in the settings – an address removed from the settings gets no further repeat), HTML and text,
  subject `[CRITICAL] DEMO: Backup failed`, with the level, project, time in the project's time zone, source, count,
  reminder number, the body and a link built from `WEB_URL` (`APP_BASE_URL` as a fallback; without both, no link).
  Polish when the address belongs to a Plane account with a Polish profile. An SMTP error is logged by its type and
  stops neither push nor the other addresses.
- **E-mail limit** (`email_limit.py`, constants in the code, no setting): in a rolling window of 60 minutes at most
  **20 alert e-mails per budget** and **60 per project**. One alert e-mail counts once however many addresses it goes
  to, first e-mails and repeats of critical alerts alike. A budget is the API key that reported (or escalated) the
  alert, or the browser for alerts reported there, so a leaked key flooding a project cannot hold back the e-mails of
  the other services. Over the limit the alert is stored and pushed as usual, but its e-mail waits
  (`email_deferred_at`); while a budget has an open alert waiting, its new e-mails wait too. The periodic task sends
  one **digest** per waiting budget as soon as the window has room for it (it counts as one e-mail): subject
  `[DIGEST] DEMO: 3 alerts`, to each address only the alerts meant for it, with level, time and a link per alert, at
  most 50 listed and "and N more". An alert acknowledged, resolved or closed while it waited is left out (nothing is
  sent when none is left); a waiting critical alert that keeps repeating is one entry. The decision takes the lock of
  the project's settings row for a few queries only (SMTP runs after the commit), so two overlapping runs send a
  digest once and the count never goes over the limit. As with single notifications, a worker dying between claiming a digest and sending it loses that digest, i.e. the e-mails of all its alerts (they stay open on the alerts page). Send rows older than 2 hours are removed by the same task.
  While the feature is off or the project is archived, digests wait. Push is never limited.

**`liviere/tools/plane-alert`** – the command-line client for scripts and agents (Python standard library only, the
same configuration as `plane-log`: `~/.config/plane-mcp/env` or `$PLANE_LOG_ENV`, variables in the environment
win). On a server, use a key with the `alerts` scope pinned to the projects it reports to (one key per service, see
_API key scopes_), not a full key:

```sh
plane-alert add -p DEMO --level critical --key backup --source backup-script "Backup failed"
plane-alert add -p DEMO --level warning --key disk-root --body-file report.txt "Disk 92% full"
plane-alert add -p DEMO --level info --email ops@example.com "Certificate renewed"   # a subset of the addresses
plane-alert list -p DEMO                    # alerts still on: --status open,acknowledged
plane-alert list -p DEMO --state all --level warning,critical --since 2026-12-01 --json
plane-alert resolve -p DEMO --key backup    # after a successful run; nothing to resolve is fine
plane-alert resolve -p DEMO --id 17
```

`add` prints `created #17 critical: Backup failed`, `bumped #17 (3 reports, open)` or `escalated #17 to critical`;
`list` one line per alert (`#17  CRITICAL  open  2026-12-09 03:10  ×3  [backup]  Backup failed  (backup-script)`,
time in the project's time zone) and `N of TOTAL`. Errors go to standard error with exit code 1, e.g.
`Alerts are not enabled in project DEMO (a project admin turns them on in the project settings)`. A key refused by its scope or pin (_API key scopes_) gets `This API key does not allow this operation (its scope is
limited; see Profile → API keys)` or `This API key has no access to project DEMO (it is limited to other projects)`; a
pinned key lists only its own projects, so `-p` with another project of the workspace says `Project OTHER not found
(projects of this key: DEMO)`. Tests:
`python3 -m unittest liviere/tools/test_plane_alert.py`. Install like `plane-log`, as a copy of the file in
`~/.local/bin`.

**`liviere/tools/plane-liviere-mcp`** – an MCP server (stdio) with the tools `alert_create`, `alert_list` (by
default the alerts still on) and `alert_resolve`, for agents in a conversation: the official Plane MCP server does
not know the fork's features. It takes the same configuration and loads `plane-alert` from its own directory for the
API calls, checks and error messages, so install both files side by side (copies in `~/.local/bin`). Agents that use
the official server get these tools in it (`plane-mcp-extended` below); the separate server is for clients that need
only alerts. There is no tool to acknowledge: that stays with people in the browser. API refusals (e.g. alerts
not enabled) come back as tool results with `isError`. Newline-delimited JSON-RPC, protocol versions `2025-03-26`,
`2025-06-18` and `2025-11-25`; standard library only. A client entry in `~/.claude.json` (invented path):

```json
{
  "mcpServers": {
    "plane-liviere": {
      "type": "stdio",
      "command": "/home/demo/.local/bin/plane-liviere-mcp",
      "args": [],
      "env": { "PLANE_LOG_ENV": "/home/demo/.config/plane-mcp/env-alerts" }
    }
  }
}
```

Tests: `python3 -m unittest liviere/tools/test_plane_liviere_mcp.py` (the server process over stdio against a local
fake of the API with recorded responses).

**`liviere/tools/plane-mcp-extended`** – the official Plane MCP server (stdio) with the three alert tools added, so a
client keeps one entry. The published package is not copied or patched: the script takes the server object the package
builds and adds the tools of `plane-liviere-mcp`. Install it next to `plane-liviere-mcp` and `plane-alert`, and start
it with the package's environment, where the official server was started before (`PLANE_API_KEY`,
`PLANE_WORKSPACE_SLUG` and `PLANE_BASE_URL` in the environment):

```bash
exec uvx --from plane-mcp-server@0.3.3 python -P ~/.local/bin/plane-mcp-extended
```

When the fork's tools cannot be added, the official server starts without them and says so on standard error. Keep the
version pinned and run the tests with a new one before raising it:
`uvx --from plane-mcp-server@0.3.3 python -m unittest liviere/tools/test_plane_mcp_extended.py`. Going back: start
`uvx plane-mcp-server@0.3.3 stdio` again.

**Web.** The alerts page of the project, the settings and the profile switches: _Alerts page_ below. The service
worker passes `renotify`/`requireInteraction` and tells open tabs `liviere:alerts`.

**Back to `.8`** (alerts without flows, without the e-mail limit and without key scopes). The columns of `0015` are
`NOT NULL` without a database default, which `.8` does not know: every report and every new settings row would fail
there (and a rejected insert writes the alert text into the database server's log). So the migration back is
required, and comes before `APP_RELEASE` changes. On the `.9` image, in this order:

1. close the logs waiting for an acknowledgement (`.8` has no button for an open log):
   `UPDATE liviere_alerts SET status = 'closed', next_notify_at = NULL WHERE level = 'log' AND status IN ('open', 'acknowledged');`
2. deactivate scoped keys (_API key scopes_);
3. `migrate liviere 0012`: removes the flows (`0015`), the e-mail limit (`0014`) and the key scopes (`0013`).

Alerts closed by an acknowledgement stay closed; open info alerts of the `acknowledge` flow are back in the full flow;
e-mails waiting for a digest are never sent.

**Going back** to images without our code: disable the periodic task first (`liviere: repeat critical alerts`, see
_Disabling the sync_ above); the tables stay unused. `migrate liviere 0011` on a fork image removes them and the
periodic task row. To stop alert notifications while staying on a fork image, turn the feature off in the project
(disabling the periodic task stops only the repeats).

### Alerts page (`/:workspace/projects/:id/alerts`)

People see, acknowledge and resolve the alerts of a project in the browser; the endpoints are the session tree of
the section above (`/api/workspaces/{slug}/projects/{id}/liviere/alerts/…`).

Code: `apps/web/liviere/alerts/` (page, card, settings, profile switches, data hooks, `model.ts` with the logic
without React), the navigation item in `apps/web/liviere/navigation.ts`, the sidebar counter
`apps/web/liviere/navigation-count.tsx`, routes in `app/routes/extended.ts`, i18n `liviere.alerts.*`. Hook points in
official files: the settings tab `features_alerts` in `packages/types/src/settings.ts`,
`packages/constants/src/settings/project.ts` and `components/settings/project/sidebar/item-icon.tsx`;
`liviere_alerts` in `getTabUrl` (`components/navigation/tab-navigation-utils.ts`); `countVariant` in both
`TNavigationItem` types (`components/navigation/tab-navigation-root.tsx`,
`components/workspace/sidebar/project-navigation.tsx`, whose counter line renders `LiviereNavigationCount`); the
project mark `ProjectAlertMark` (`liviere/alerts/project-alert-mark.tsx`) after the label in
`components/workspace/sidebar/projects-list-item.tsx`. The profile part is rendered by our
`liviere/push/push-settings.tsx`, so `notifications/root.tsx` has no new hook.
Tests: `node --test apps/web/liviere/alerts/*.test.mjs` (`model.ts`; `i18n.test.mjs` checks that `pl` and `en` have
the same keys and that every key the code names exists).

**Access.** Project settings → Features → _Alerts_ (project admins): the switch, the e-mail addresses (checked in the
browser with the API limits: valid, distinct, at most 20; API errors shown by `code`) with a note that e-mail leaves
Plane, the flows of info and log (three choices each, the default marked as recommended, a note that warning and
critical always need an acknowledgement and a resolution and that a change applies to new reports), and "repeat
critical alerts every … min" (5–1440, saved when the field loses focus). The page lets in project
admins and members; guests get _No access_ without a request, a project with alerts off (also when they are turned
off meanwhile: 404 `alerts_disabled`) _not turned on_.

**Menu.** _Alerts_ shows for the projects of `enabled-projects/`, with the count of open alerts of every level
(`open_counts`, one request for the workspace; a log is open only in a log flow other than `none`). In the sidebar the
counter takes the colour of the most serious open level (red, yellow, blue; with only logs open, the brand colour,
because the hook of the counter takes no grey); the tabs only take text: "Alerts (3)". A push notification about an alert
(`liviere:alerts`, one listener per tab), the focus and every 60 s while the tab is visible refresh it. The project
row of the sidebar shows a "!" after the name while the project has an open (unacknowledged) critical alert (red) or,
without one, an open warning (yellow); info and log give none (`projectMarkVariant`). It reads the same
`open_counts`, sits inside the project link so a long name still truncates, and goes away after _Acknowledge_ or
_Resolve_.

**List.** Paged through the API (`per_page=50`, _Show more_ follows `next_cursor`), newest seen first. Filters in the
URL: `?state=open|closed|all` (default open = `status=open,acknowledged`, closed = `status=resolved,closed`) and
`?level=warning,critical` (several at once; none = all). A refresh asks every loaded page again and drops the
duplicates a shifted offset brings. Empty: "Nothing needs attention" for the default filter, "No alerts" otherwise.

**Card.** Level as a coloured `Badge` and word, title, source, "3 times, last at 10:20", first seen, state with who
and when, for a critical alert the notifications sent and the next repeat. A closed alert reads "Acknowledged by X, 10:20" when
a person closed it (the `acknowledge` flow), "Log entry" for a log and "Closed at once" for an info closed at once. Times are in the project's time zone (the
date is added when not today). Unfolded: the body as plain text with its lines (never HTML) and the e-mail recipients
_by the current settings_ (the API keeps no record of the addresses reached). Buttons by the alert's flow: `full` –
_Acknowledge_ on an open alert, _Resolved_ on an open or acknowledged one; `acknowledge` – _Acknowledge_ on an open
alert only (it closes it); `none` – none. No confirmation (nothing is deleted). After an action the card, the list and the menu counter reload without reloading the page; errors show a
text by `code` or the server text.

**Link.** `?alert=<id>` (push and e-mail) unfolds, highlights (4 s) and scrolls to the alert; when the list does not
show it (a later page, or the filter hides it), it is loaded by id and pinned above the list with _Close_, which drops
the parameter. A missing alert gets a plain notice.

## API key scopes (`/api/users/me/liviere/api-tokens/`)

Upstream API keys can do everything their account can. A key may get a **scope** when it is created, and optionally a
**pin** to projects, so that a service gets a key of its own that can only report alerts in one project. The scope
cannot be changed or widened afterwards: to change it, create a new key and delete the old one.

Code: `apps/api/plane/liviere/api_scopes/` (`rules.py` what each scope allows, `enforce.py` the check, `tokens.py`
creating keys and reading scopes), `liviere/app/api_tokens.py` (session endpoints), `liviere/models.py`
(`ApiTokenScope`), migration `0013` (table `liviere_api_token_scopes`). Hook points in official files: `check_permissions`
of `BaseAPIView` and `BaseViewSet` in `plane/api/views/base.py` (the scope is checked after authentication and before
the view's permissions), and the filter of the project list in `ProjectListCreateAPIEndpoint.get_queryset`
(`plane/api/views/project.py`). Tests: `plane/tests/contract/api/test_token_scopes.py` (a walk over every route of
`plane.api.urls` with a key of each scope), `plane/tests/contract/app/test_api_token_scopes_app.py`.

**Scopes.** A key without a row in `liviere_api_token_scopes` is a **full** key and works exactly as upstream; all keys
created before `.9` are full. A key with a row is **denied by default**: every route that is not explicitly allowed
for its scope answers 403. A scope never adds rights: the account's roles still apply (a guest's `alerts` key still
gets the usual 403 from the view).

| Scope       | Allowed                                                                                                                         | Pin            |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| (none)      | everything the account may do (upstream)                                                                                        | –              |
| `read_only` | `GET` and `HEAD` on every route of `/api/v1/`; any other method (also `OPTIONS` and the `POST` of the content search) is denied | optional       |
| `alerts`    | the table below, nothing else (no alert settings, no acknowledging, no `users/me/`)                                             | required (≥ 1) |

Allowed for `alerts` (`P` = `workspaces/{slug}/projects/{id}/liviere/alerts/` under `/api/v1/`). Fork views declare it
in a class attribute `liviere_token_scopes`; the one upstream view is listed in `api_scopes/rules.py`
(`upstream_allowed()`). The match is on the exact view class and method, never on the path or the route name.

| View                           | Route                                    | Methods   |
| ------------------------------ | ---------------------------------------- | --------- |
| `AlertsAPIEndpoint`            | `P`                                      | GET, POST |
| `AlertCountsAPIEndpoint`       | `P counts/`                              | GET       |
| `AlertDetailAPIEndpoint`       | `P {alert}/`                             | GET       |
| `AlertResolveAPIEndpoint`      | `P {alert}/resolve/`                     | POST      |
| `AlertResolveByKeyAPIEndpoint` | `P resolve/`                             | POST      |
| `ProjectListCreateAPIEndpoint` | `workspaces/{slug}/projects/` (filtered) | GET       |

**Pin.** A pinned key reaches only routes of its workspace that name one of its projects (`project_id` in the route,
or the `pk` of the project detail), plus the list of projects `GET workspaces/{slug}/projects/`, which then lists only
its projects (so `plane-alert -p DEMO` finds the project without seeing the others). Every other route – another
workspace, another project, routes without a project such as `projects-lite/`, `users/me/`, members of the workspace
or a work item by its identifier `DEMO-12` – answers `token_project_denied`. The pinned projects are stored as ids
without foreign keys: deleting a project or a workspace never removes the row (a key without a row would become a full
key). A deleted project stays pinned and leads nowhere; a pin with no project left reaches nothing.

**Errors** (403, the body names neither the key nor its scope or projects; the scope is checked first):

| Code                   | Body                                                                                      |
| ---------------------- | ----------------------------------------------------------------------------------------- |
| `token_scope_denied`   | `{"error": "This API key does not allow this operation", "code": "token_scope_denied"}`   |
| `token_project_denied` | `{"error": "This API key has no access to this project", "code": "token_project_denied"}` |

An invalid, expired or deleted key answers as upstream: `{"detail": "Given API token is not valid"}` with 403 (DRF turns the 401 into 403, the key authentication sends no `WWW-Authenticate` header). Refusals of the scope come before the throttle (DRF checks permissions
before throttles), like the view's own permission errors.

**Endpoints** (session, `/api/`):

| Endpoint                                           | Result                                                                                                                                                                                                      |
| -------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST users/me/liviere/api-tokens/`                | `{label, description?, expired_at?, scope: full\|read_only\|alerts, workspace_slug?, project_ids?}` → `201` upstream's key fields with `token` (shown only now) and `liviere_scope` (`null` for a full key) |
| `GET users/me/liviere/api-tokens/scopes/`          | `{token id: {scope, pinned, workspace_slug, projects: [{id, identifier, name}]}}` of the person's own keys; full keys are not listed                                                                        |
| `GET users/me/liviere/api-tokens/project-choices/` | `{workspaces: [{slug, name, projects: [{id, identifier, name}]}]}`: the projects the person is an active admin or member of                                                                                 |

Creating checks: `scope` one of the three; `project_ids` required for `alerts`, optional for `read_only`, refused for
`full`; all projects in the workspace `workspace_slug`, not archived, and the person an active admin or member of each.
Errors `400 {error, code, field?}`: `invalid_scope`, `projects_required`, `projects_not_allowed`, `invalid_projects`,
`workspace_not_found`, `project_not_found`, `not_a_member`, `invalid_label`, `invalid_expired_at`. The key and its
scope row are written in one transaction. `expired_at` and `user_type` work as upstream. Listing, renaming and
deleting keys stay with upstream's `/api/users/api-tokens/`; its `PATCH` never touches the scope. The creating route is
private in `api_activity_logs` (`plane/liviere/search/privacy.py`).

**Alert source.** A report sent with an API key and without `source` takes the key's label (one line, cut to 100
characters) – also for full keys – unless the label is upstream's random default (32 hex characters). Name keys after
the service (`backup-script`).

**Web** (Profile → Personal Access Tokens, `/settings/profile/api-tokens`). The token dialog asks for the scope (Full
by default, Read only, Alerts; the note says the scope cannot be changed later and a new key is the way to change it).
For Read only and Alerts it lists the projects the person is an admin or member of (`project-choices/`; a workspace
picker when there is more than one workspace, all chosen projects from one workspace); Alerts needs at least one,
Read only without any reads everything the account can. The key is created through `POST users/me/liviere/api-tokens/`
and shown once, as upstream. The list of keys has a _Scope_ column: Full for a key without a scope, otherwise the scope
and the identifiers of its pinned projects. Code: `apps/web/liviere/api-token-scopes/` (`model.ts` the logic without
React, the service, data hooks, `scope-fields.tsx`, `scope-badge.tsx`), i18n `liviere.api_token_scopes.*`. Hook points
in official files: the fields and the payload in `components/api-token/modal/form.tsx`, the service in
`components/api-token/modal/create-token-modal.tsx`, the column in `components/api-token/tokens-table.tsx`. Tests:
`node --test apps/web/liviere/api-token-scopes/*.test.mjs`.

**Deleting a key** (Profile → Personal Access Tokens) is upstream's soft delete: the key stops authenticating at once; its scope row
goes away with the key's row (`CASCADE`) when it is finally removed.

**Going back** to `.8` or to images without our code: the scope table is ignored there, so **scoped keys become full
keys**. Deactivate them first:

```sql
UPDATE api_tokens SET is_active = false WHERE id IN (SELECT api_token_id FROM liviere_api_token_scopes);
```

then `migrate liviere 0012` on the `.9` image, which removes the table (and with it the knowledge of which keys were
scoped, so run the `UPDATE` before); back to `.8` the migration is required because of the alert flows (_Alerts_,
"Back to `.8`"). Then change `APP_RELEASE`.
