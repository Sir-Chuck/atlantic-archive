"""One polling run: every feed, then the sitemaps, each isolated so one
failure never stops the rest."""
from __future__ import annotations

import os
import traceback
from dataclasses import dataclass, field
from datetime import timedelta

from . import config
from .feeds import fetch_feed, load_feed_list, verify_feeds
from .http import Fetcher
from .sitemaps import choose_sitemaps, fetch_sitemap_articles, sitemaps_from_robots
from .store import Store, load_state, save_state
from .textutil import now_iso, parse_iso


@dataclass
class SourceResult:
    name: str
    kind: str              # "feed" or "sitemap"
    status: str = "ok"     # ok | not-modified | failed
    seen: int = 0          # entries read from this source
    new: int = 0           # articles first discovered via this source
    updated: int = 0       # existing articles this source added data to
    old: int = 0           # skipped: published more than MAX_AGE_DAYS ago
    error: str = ""


@dataclass
class RunReport:
    sources: list[SourceResult] = field(default_factory=list)
    skipped_reason: str = ""
    weeks_written: list[str] = field(default_factory=list)

    @property
    def feeds(self):
        return [s for s in self.sources if s.kind == "feed"]

    @property
    def failed(self):
        return [s for s in self.sources if s.status == "failed"]

    @property
    def new_total(self):
        return sum(s.new for s in self.sources)

    def summary_line(self) -> str:
        sm = [s for s in self.sources if s.kind == "sitemap"]
        failed_feeds = [s.name for s in self.feeds if s.status == "failed"]
        return (
            f"Feeds checked: {len(self.feeds)} | sitemaps checked: {len(sm)} | "
            f"new articles: {self.new_total} | feeds failed: {len(failed_feeds)}"
            + (f" ({', '.join(failed_feeds)})" if failed_feeds else "")
            + (f" | sitemap failures: {len([s for s in sm if s.status == 'failed'])}"
               if any(s.status == "failed" for s in sm) else "")
        )

    def table(self) -> str:
        rows = [f"{'source':<26} {'status':<13} {'seen':>5} {'new':>5} {'merged':>6} {'old':>5}"]
        for s in self.sources:
            rows.append(f"{s.name:<26} {s.status:<13} {s.seen:>5} {s.new:>5} {s.updated:>6} {s.old:>5}"
                        + (f"  {s.error}" if s.error else ""))
        return "\n".join(rows)

    def markdown(self) -> str:
        lines = ["### Atlantic poll", "", self.summary_line(), "",
                 "| source | status | seen | new | merged | too old | error |", "|---|---|--:|--:|--:|--:|---|"]
        for s in self.sources:
            lines.append(f"| {s.name} | {s.status} | {s.seen} | {s.new} | {s.updated} | {s.old} | {s.error} |")
        return "\n".join(lines) + "\n"


def _ingest(store: Store, result: SourceResult, articles, seen_at: str):
    if articles is None:
        result.status = "not-modified"
        return
    result.seen = len(articles)
    cutoff = parse_iso(seen_at) - timedelta(days=config.MAX_AGE_DAYS)
    for a in articles:
        published = parse_iso(a.get("published"))
        if published and published < cutoff and a["url"] not in store.articles:
            result.old += 1
            continue
        outcome = store.add(a, seen_at)
        if outcome == "new":
            result.new += 1
        elif outcome == "updated":
            result.updated += 1


def run_poll(paths: config.Paths, force: bool = False, fetcher: Fetcher | None = None,
             log=print) -> RunReport:
    report = RunReport()
    state = load_state(paths.state_json)
    last = parse_iso(state.get("last_poll"))
    started = now_iso()
    if last and not force:
        elapsed = (parse_iso(started) - last).total_seconds()
        if elapsed < config.MIN_POLL_INTERVAL:
            report.skipped_reason = (f"last poll was {int(elapsed // 60)} min ago; "
                                     f"minimum interval is {config.MIN_POLL_INTERVAL // 60} min (use --force)")
            return report

    fetcher = fetcher or Fetcher(cache=state.setdefault("http_cache", {}))
    if fetcher.cache is not state.get("http_cache"):
        state["http_cache"] = fetcher.cache

    if not paths.feeds_json.exists():
        log("feeds.json missing: verifying candidate feeds first")
        verify_feeds(fetcher, paths.feeds_json, log=log)

    store = Store(paths.weeks_dir)

    # 1. Feeds: the all-articles feed, then each section.
    for name, url in load_feed_list(paths.feeds_json).items():
        res = SourceResult(name=f"feed:{name}", kind="feed")
        report.sources.append(res)
        try:
            section = None if name == "all" else name
            _ingest(store, res, fetch_feed(fetcher, url, section, res.name), started)
        except Exception as exc:  # isolate every failure
            res.status, res.error = "failed", _short(exc)

    # 2. Sitemaps, found via robots.txt; the news sitemap when there is one.
    try:
        robots = fetcher.get(config.ROBOTS_URL, conditional=False) or b""
        found = sitemaps_from_robots(robots.decode("utf-8", "replace"))
        chosen, news = choose_sitemaps(found)
        if not chosen:
            raise RuntimeError("robots.txt lists no sitemaps")
    except Exception as exc:
        report.sources.append(SourceResult("robots.txt", "sitemap", "failed", error=_short(exc)))
        chosen, news = [], False
    for sm_url in chosen:
        label = "sitemap:" + sm_url.rstrip("/").rsplit("/", 1)[-1]
        res = SourceResult(name=label, kind="sitemap")
        report.sources.append(res)
        try:
            arts, _docs = fetch_sitemap_articles(fetcher, sm_url, news, "sitemap:news" if news else "sitemap")
            _ingest(store, res, arts, started)
        except Exception as exc:
            res.status, res.error = "failed", _short(exc)

    report.weeks_written = store.save()
    state["last_poll"] = started
    save_state(paths.state_json, state)
    return report


def _short(exc: Exception) -> str:
    if os.environ.get("ARCHIVER_DEBUG"):
        traceback.print_exception(exc)
    msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
    return msg[:160]
