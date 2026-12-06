"""Sitemap discovery (via robots.txt) and parsing, preferring the news sitemap."""
from __future__ import annotations

import gzip
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from . import config
from .http import Fetcher
from .textutil import canonical_url, html_to_text, is_article_url, parse_iso, section_from_url, to_iso, url_month


def sitemaps_from_robots(text: str) -> list[str]:
    urls = []
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() == "sitemap" and value.strip():
            urls.append(value.strip())
    return list(dict.fromkeys(urls))


def choose_sitemaps(urls: list[str]) -> tuple[list[str], bool]:
    """Return (sitemaps to read, whether they are news sitemaps). Sponsored
    (advertiser) sitemaps are never read."""
    urls = [u for u in urls if "sponsored" not in u.lower()]
    news = [u for u in urls if "news" in u.lower()]
    return (news, True) if news else (urls, False)


def _recent_months(today: datetime) -> list[tuple[int, int]]:
    prev = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return [(today.year, today.month), prev]


def pick_children(children: list[dict], news: bool, today: datetime | None = None) -> list[dict]:
    """Choose which child sitemaps of an index to read.

    The Atlantic splits its sitemap by period (web-2026-12.xml,
    magazine-2026.xml). Pick the ones for this month and last month (and this
    year's magazine), by name. Old periods also get fresh <lastmod> values when
    an old article is edited, so "newest lastmod" alone would pull in years-old
    articles. Without period names, fall back to the newest by lastmod.
    """
    today = (today or datetime.now(timezone.utc)).astimezone(config.TZ)
    if news:
        preferred = [c for c in children if "news" in c["loc"].lower()]
        children = preferred or children
    months = _recent_months(today)
    tokens = [f"-{y}-{m:02d}." for y, m in months] + [f"-{y}." for y in {y for y, _ in months}]
    by_period = [c for c in children
                 if "sponsored" not in c["loc"].lower()
                 and any(t in c["loc"].rsplit("/", 1)[-1] for t in tokens)
                 and not re.search(r"(categor|landing|series|special|issues)", c["loc"])]
    if by_period:
        # Monthly web sitemaps first, then yearly ones (magazine).
        by_period.sort(key=lambda c: (0 if re.search(r"-\d{4}-\d{2}\.", c["loc"]) else 1, c["loc"]),)
        return by_period[: config.MAX_CHILD_SITEMAPS]
    ordered = sorted(children, key=lambda i: i.get("lastmod") or "", reverse=True)
    return ordered[: config.MAX_CHILD_SITEMAPS]


def _sitemap_date(value: str | None) -> datetime | None:
    """Sitemaps often give a bare date. Read it as noon US Eastern so the
    article lands on the right day (midnight UTC is the evening before in ET)."""
    if value and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        d = datetime.strptime(value.strip(), "%Y-%m-%d")
        return d.replace(hour=12, tzinfo=config.TZ)
    return parse_iso(value)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(el, name: str) -> str | None:
    for c in el.iter():
        if _local(c.tag) == name and c.text:
            return c.text.strip()
    return None


def _decode(body: bytes) -> bytes:
    return gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body


def parse_sitemap(body: bytes) -> tuple[str, list[dict]]:
    """Return ("index", [{loc, lastmod}]) or ("urlset", [{loc, lastmod, pubdate, title}])."""
    root = ET.fromstring(_decode(body))
    kind = _local(root.tag)
    items = []
    if kind == "sitemapindex":
        for sm in root:
            if _local(sm.tag) == "sitemap":
                items.append({"loc": _child_text(sm, "loc"), "lastmod": _child_text(sm, "lastmod")})
        return "index", [i for i in items if i["loc"]]
    for u in root:
        if _local(u.tag) != "url":
            continue
        items.append({
            "loc": _child_text(u, "loc"),
            "lastmod": _child_text(u, "lastmod"),
            "pubdate": _child_text(u, "publication_date"),
            "title": _child_text(u, "title"),
        })
    return "urlset", [i for i in items if i["loc"]]


def _to_articles(items: list[dict], source: str, news: bool) -> list[dict]:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=config.SITEMAP_LOOKBACK_DAYS)
    months = _recent_months(now.astimezone(config.TZ))
    out = []
    for it in items:
        url = canonical_url(it["loc"])
        if not is_article_url(url):
            continue
        when = _sitemap_date(it.get("pubdate")) or _sitemap_date(it.get("lastmod"))
        if not news:
            # Regular sitemaps go back years, and <lastmod> moves when an old
            # article is edited: keep entries that are both recently modified
            # and dated (by URL) this month or last.
            if when is None or when < cutoff or url_month(url) not in months:
                continue
        section = section_from_url(url)
        out.append({
            "url": url,
            "title": html_to_text(it.get("title")),
            "author": "",
            "sections": [section] if section else [],
            "published": to_iso(when),
            "summary": "",
            "sources": [source],
        })
    return out


def fetch_sitemap_articles(fetcher: Fetcher, url: str, news: bool, source: str) -> tuple[list[dict] | None, int]:
    """Read one sitemap (following an index down one level, newest children
    first). Returns (articles or None if not modified, number of documents read)."""
    body = fetcher.get(url)
    if body is None:
        return None, 1
    kind, items = parse_sitemap(body)
    if kind == "urlset":
        return _to_articles(items, source, news), 1
    articles, docs = [], 1
    for child in pick_children(items, news):
        cbody = fetcher.get(child["loc"], conditional=False)
        docs += 1
        ckind, citems = parse_sitemap(cbody)
        if ckind == "urlset":
            articles.extend(_to_articles(citems, source, news))
    return articles, docs
