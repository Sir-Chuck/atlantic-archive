# Atlantic weekly archive

Collects the metadata of every article The Atlantic publishes (title, URL,
author, section, publish date, feed summary) and turns it into one static page
and one CSV per ISO week, so a whole week can be reviewed at once. Each page
links to the article on theatlantic.com; reading it there is up to you as a
subscriber. The archiver never fetches article pages, never logs in, and does
nothing to get around the paywall.

## How it works

| Step | What happens |
|---|---|
| Feeds | Reads `https://www.theatlantic.com/feed/all/` and every section feed in `feeds.json`. |
| Sitemaps | Reads `robots.txt`, takes the `Sitemap:` lines (skipping the sponsored-content one), and uses a news sitemap if one is listed. As of December 2026 The Atlantic lists none; its `sitemap.xml` is an index of monthly (`web-2026-12.xml`) and yearly magazine sitemaps, so the poller reads this month's, last month's and this year's magazine sitemap, keeping entries modified in the last 8 days. This catches articles the feeds miss. |
| Age cutoff | Entries published more than 14 days before a run are skipped (the `old` column). Several section feeds are dormant (`events` last posted in 2014, `personal` in 2023, `sexes` in 2020) and would otherwise fill the archive with years-old weeks. |
| Dedup | Each article is keyed by its canonical URL: https, `www.` host, query string and fragment removed (so `utm_*` and other tracking parameters disappear), trailing slash. |
| Merge | An article found in several feeds is stored once, and its section tags (plus the section in its URL) are merged. Feed metadata wins over the sparser sitemap metadata. |
| Storage | `data/weeks/YYYY-Www.json`, one file per ISO week (weeks are counted in US Eastern time). Small per-week files diff cleanly in git. |
| Output | `site/index.html`, `site/YYYY-Www.html` and `site/YYYY-Www.csv`. |

Week pages group articles by section (A–Z) and put the newest first within
each section. Each article has a checkbox saved in the browser's
`localStorage`, and the page has a progress bar and a "Hide reviewed" toggle.
The layout is a single column that works on a phone. Reviewed marks belong to
one browser, so marks made on your phone don't show up on your laptop.
Articles found only in a sitemap have no author or summary, show the date
without a time, and are labelled "sitemap only".

### Politeness

- Requests carry a descriptive User-Agent:
  `AtlanticWeeklyArchiver/1.0 (personal metadata archive …; +<your repo URL>)`.
  In Actions, the repo URL is filled in automatically from `ARCHIVER_CONTACT`.
- Requests are spaced 2 seconds apart, and feeds are fetched with conditional
  GETs (ETag / Last-Modified), so an unchanged feed costs a `304`.
- The workflow runs once an hour. The poller also refuses to run within 55
  minutes of its last recorded run unless you pass `--force`. The margin is 55
  minutes rather than 60 because GitHub starts scheduled runs a few minutes
  late.
- A normal run makes about 27 requests: 22 feeds, `robots.txt`, the sitemap
  index and three child sitemaps. It takes about a minute.

### Failures

Every feed and sitemap is fetched inside its own error handler, so a 404, a
timeout or a malformed feed is logged and the run moves on. Each run prints a
per-source table and a summary line like this:

```
source                     status         seen   new merged   old
feed:all                   ok               25     3      0     0
feed:politics              not-modified      0     0      0     0
feed:health                failed            0     0      0     0  HTTP 500
sitemap:sitemap.xml        ok               95     1      2     0

Feeds checked: 14 | sitemaps checked: 1 | new articles: 4 | feeds failed: 1 (feed:health)
```

In Actions, the same table also appears in the run's summary. A run exits
non-zero only when *every* source failed.

## Setup

### 1. Create the repository

1. On GitHub, create a new **public** repository, for example
   `atlantic-archive`. GitHub Pages on a free plan needs a public repo; with
   Pro, Team or Enterprise a private repo works too. The site only shows
   titles, links and the short summaries from the public feeds, and every page
   carries `noindex`.
2. Push this project to it:

   ```bash
   git remote add origin https://github.com/<you>/atlantic-archive.git
   ```

   ```bash
   git push -u origin main
   ```

### 2. Enable Actions

1. **Settings → Actions → General**: allow actions to run. Under **Workflow
   permissions**, choose **Read and write permissions**, so the workflow can
   commit data back to the repo.
2. **Actions** tab: if GitHub asks, click to enable workflows for the repo.

### 3. Enable Pages

**Settings → Pages → Build and deployment → Source: GitHub Actions.**

### 4. First run

**Actions → Poll The Atlantic → Run workflow.** On the first run, `feeds.json`
does not exist yet, so the workflow starts with `verify-feeds`. That step
fetches the all-articles feed and each candidate section feed in
`archiver/config.py`, keeps only those that return entries, and drops any that
404 or are empty. It then commits the result as `feeds.json`. After that, the
workflow runs every hour at :17. The site URL appears on the `deploy` job and
under Settings → Pages, usually `https://<you>.github.io/atlantic-archive/`.

To re-probe the section list later (for example if The Atlantic adds or
retires a section), run the workflow by hand with **Re-probe the section
feeds** ticked, or run `python -m archiver verify-feeds` locally and commit
`feeds.json`.

GitHub turns off scheduled workflows in repos with no activity for 60 days.
The hourly commits count as activity, but if a quiet stretch ever pauses the
schedule, re-enable it from the Actions tab.

## Run it locally once to test

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements-dev.txt
```

```bash
python -m pytest -q
```

```bash
python -m archiver verify-feeds
```

```bash
python -m archiver poll --force
```

```bash
open site/index.html
```

Use `xdg-open` on Linux, or just open the file in a browser. `poll` prints how
many articles each source supplied (`seen`) and how many it was first to find
(`new`). Feeds come first and sitemaps last, so the sitemap's `new` column
counts the articles the feeds missed.

Other commands:

```bash
python -m archiver build
```

`build` rebuilds `site/` from `data/` without any network access. To print
stack traces for failing sources, set `ARCHIVER_DEBUG=1`.

## Layout

```
archiver/        poller package (config, http, feeds, sitemaps, store, render, poll)
feeds.json       verified feed list (generated by verify-feeds)
data/weeks/      one JSON file of articles per ISO week
data/state.json  last poll time + ETag/Last-Modified cache
site/            generated pages and CSVs, deployed to GitHub Pages
tests/           offline tests using synthetic feed/sitemap fixtures
```

The CSV columns are `week, published, section, sections, title, author, url,
summary, sources, first_seen`. `sections` and `sources` are separated by `;`.
