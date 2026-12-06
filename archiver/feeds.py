"""RSS/Atom feed reading and feed-list verification."""
from __future__ import annotations

import calendar
import json
from datetime import datetime, timezone

import feedparser

from . import config
from .http import Fetcher, FetchError
from .textutil import canonical_url, html_to_text, now_iso, section_from_url, to_iso


class FeedError(Exception):
    pass


def _entry_date(e) -> str | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        t = e.get(key)
        if t:
            return to_iso(datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc))
    return None


def _entry_author(e) -> str:
    names = [a.get("name", "").strip() for a in e.get("authors", []) if a.get("name")]
    names = [n for n in names if n]
    if not names and e.get("author"):
        names = [e["author"].strip()]
    # De-duplicate while keeping order.
    return ", ".join(dict.fromkeys(names))


def parse_feed(body: bytes, section: str | None, source: str) -> list[dict]:
    """Turn a feed body into article records. `section` is the channel slug,
    or None for the all-articles feed."""
    parsed = feedparser.parse(body)
    if parsed.bozo and not parsed.entries:
        raise FeedError(f"unparseable feed: {parsed.get('bozo_exception')}")
    articles = []
    for e in parsed.entries:
        link = e.get("link") or e.get("id")
        if not link or not link.startswith("http"):
            continue
        url = canonical_url(link)
        # Tag with the channel the entry came from and with the section in
        # its URL (the only section an entry in the all-articles feed has).
        sections = {s for s in (section, section_from_url(url)) if s}
        articles.append({
            "url": url,
            "title": html_to_text(e.get("title")),
            "author": _entry_author(e),
            "sections": sorted(sections),
            "published": _entry_date(e),
            "summary": html_to_text(e.get("summary") or e.get("description")),
            "sources": [source],
        })
    return articles


def fetch_feed(fetcher: Fetcher, url: str, section: str | None, source: str) -> list[dict] | None:
    """Fetch and parse one feed. None means 304 Not Modified."""
    body = fetcher.get(url)
    if body is None:
        return None
    try:
        return parse_feed(body, section, source)
    except FeedError:
        fetcher.cache.pop(url, None)  # do not 304 our way past a bad copy
        raise


def load_feed_list(path) -> dict[str, str]:
    """{name: url}; name is "all" or a section slug."""
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["feeds"]


def verify_feeds(fetcher: Fetcher, path, log=print) -> dict:
    """Fetch every candidate feed once and keep the ones that answer with at
    least one entry. Writes feeds.json."""
    candidates = {"all": config.ALL_FEED}
    for s in config.CANDIDATE_SECTIONS:
        candidates[s] = config.CHANNEL_FEED.format(section=s)
    kept, dropped = {}, {}
    for name, url in candidates.items():
        try:
            body = fetcher.get(url, conditional=False)
            n = len(feedparser.parse(body).entries) if body else 0
        except FetchError as exc:
            dropped[name] = str(exc)
            log(f"  drop  {name:<18} {exc}")
            continue
        if n == 0:
            dropped[name] = "empty"
            log(f"  drop  {name:<18} empty")
        else:
            kept[name] = url
            log(f"  keep  {name:<18} {n} entries")
    if not kept:
        raise FeedError("no candidate feed answered with entries; feeds.json left unchanged")
    out = {"verified_at": now_iso(), "feeds": kept, "dropped": dropped}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
        fh.write("\n")
    log(f"feeds.json: kept {len(kept)}, dropped {len(dropped)}")
    return out
