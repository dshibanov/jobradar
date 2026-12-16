# jobradar

**A local job-search radar: pull postings from boards that offer an API, normalize them into one SQLite table, filter them on your side, and rank them with a transparent, hand-written scoring rule.**

> **Status:** early. Seven job boards and three kinds of company job boards work.
> Everything runs locally. Nothing is scraped from sites that forbid it.

## Why

Job postings are inconsistent and often inflated, and reading hundreds of them
by hand is slow. Instead of trusting any platform's ranking, jobradar:

1. **Fetches** postings from sources with an official API or feed, on demand.
2. **Standardizes** them into one schema, keeping the source link.
3. **Filters** them with hard rules (remote, region, minimum salary, excluded words).
4. **Scores** the rest with a weighted keyword rule you write, and prints a ranked
   report with a one-line reason for each score.

The scoring is deliberately plain: a config file with keyword weights and
penalties, no hidden model. You can read why a posting got its score.

## Sources

| Source | Access | Status |
|---|---|---|
| [Himalayas](https://himalayas.app/docs/remote-jobs-api) | public JSON API | newest jobs plus your search queries |
| [Hacker News "Who is hiring"](https://hn.algolia.com/api) | public Algolia API | whole latest thread |
| [Jobicy](https://jobi.cy/apidocs) | public JSON API | newest 500 |
| [Remotive](https://remotive.com/api-documentation) | public JSON API | fetched at most every 6 h (its terms: max 4 a day) |
| [Remote OK](https://remoteok.com/api) | public JSON API | newest ~100 |
| [We Work Remotely](https://weworkremotely.com/remote-jobs.rss) | public RSS | newest ~100 |
| [Working Nomads](https://www.workingnomads.com/api/exposed_jobs/) | public JSON feed | what the feed returns |
| Greenhouse, Lever, Ashby | public job-board APIs | companies listed in `[companies]` |

The same opening found on several boards is shown once. Arbeitnow was left out: it is
mostly German and mostly on-site.

Each source has its own terms. Typically they require a link back to the
original posting and forbid passing jobs on to other boards. jobradar keeps the
source URL on every record and is meant for **personal, local use only**. Do not
republish the data. Check each source's current terms before adding or relying
on it.

## Quick start

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,tui]"      # tui = Textual, optional
cp config.example.toml config.toml   # edit filters and weights
jobradar update                      # fetch every source, refresh records, prune outdated ones
jobradar fetch himalayas             # or a single source, e.g. himalayas, jobicy, ashby
jobradar tui                         # interactive terminal interface
jobradar report --top 20             # or a plain-text report
pytest
```

`config.toml` and the database are git-ignored, so your personal filters stay local.

## Terminal interface (`jobradar tui`)

A [Textual](https://textual.textualize.io) app: a ranked, full-width table with a short
description of each posting. **Enter** opens the full vacancy, with the reasons for its
score, in a window over the table; **Esc** closes it. `i a x h n o` work in both places.

The **Country** column shows where a posting is open to: your country first (`India +30`),
`anywhere` if it says so, and `?` if it does not say.

The short description is picked from the posting's own text by simple rules (skip the
"about us" boilerplate, prefer sentences about what you would do). No model is used, so
it is sometimes off.

| Key | Action |
|---|---|
| `/` | search title, company and text (Enter returns to the table) |
| `i` `a` `x` `h` `n` | mark interested / applied / rejected / hidden / reset to new |
| `o` | open the posting in your browser |
| `s` | cycle source filter |
| `+` `-` | raise or lower the minimum score |
| `v` | show or hide rejected and hidden jobs |
| `t` | sort by score or by date |
| `r` | reload `config.toml` and rescore (tune weights and watch the ranking move) |
| `u` | run `update` in the background |
| `T` | cycle colour theme (21 built in; set `[ui] theme` to keep one) |
| `q` | quit |

Your marks are stored in a `status` table in the same SQLite file. `update` never
prunes jobs marked interested or applied.

## Coverage: does it take all jobs?

- **Hacker News**: yes, every live posting in the latest "Who is hiring" thread.
- **Himalayas**: no, by design. It lists ~125,000 jobs. `update` takes the newest ~200
  plus everything the search endpoint returns for each query in `[fetch] queries`
  (restricted to your country, newest first, `pages_per_query` x 20 per query). Your
  keywords therefore decide what is pulled; the filters and weights decide the ranking.

## Design

- Standard library only at runtime (`urllib`, `sqlite3`, `tomllib`). Python 3.11+.
- One adapter per source in `src/jobradar/sources/`, each returning `Job` records.
- `db.py` upserts on `(source, source_id)`, so repeated fetches do not duplicate.
- `update` runs every source, upserts, then prunes. A record is removed when its
  source-stated expiry has passed (Himalayas `expiryDate`), or when it has not been
  seen in any fetch for `--max-age` days (default 45). One failing source does not
  stop the others. Old databases are migrated automatically.
- `scoring.py` applies hard filters first, then the weighted keyword score.
- Polite fetching: a descriptive `User-Agent`, small page caps, no logins, no
  evasion of any kind.

## Limits

- Free-text sources (Hacker News) need heuristics to extract fields. Expect noise.
- Salaries are not converted between currencies. A minimum-salary filter only
  applies when the posting's currency matches the config.
- Keyword scoring cannot judge a posting's real requirements. It is a filter
  that saves reading time, not a decision.
