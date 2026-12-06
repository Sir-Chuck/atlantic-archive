"""Sitemap discovery (via robots.txt) and parsing, preferring the news sitemap."""
from __future__ import annotations

import gzip
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from . import config
from .http import Fetcher
from .textutil import canonical_url, html_to_text, is_article_url, parse_iso, section_from_url, to_iso


def sitemaps_from_robots(text: str) -> list[str]:
    urls = []
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() == "sitemap" and value.strip():
            urls.append(value.strip())
    return list(dict.fromkeys(urls))


def choose_sitemaps(urls: list[str]) -> tuple[list[str], bool]:
    """Return (sitemaps to read, whether they are news sitemaps)."""
    news = [u for u in urls if "news" in u.lower()]
    return (news, True) if news else (urls, False)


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
    cutoff = datetime.now(timezone.utc) - timedelta(days=config.SITEMAP_LOOKBACK_DAYS)
    out = []
    for it in items:
        url = canonical_url(it["loc"])
        if not is_article_url(url):
            continue
        when = parse_iso(it.get("pubdate")) or parse_iso(it.get("lastmod"))
        if not news and (when is None or when < cutoff):
            continue  # regular sitemaps go back years; only recent entries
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
    children = sorted(items, key=lambda i: i.get("lastmod") or "", reverse=True)
    if news:
        preferred = [c for c in children if "news" in c["loc"].lower()]
        children = preferred or children
    articles, docs = [], 1
    for child in children[: config.MAX_CHILD_SITEMAPS]:
        cbody = fetcher.get(child["loc"], conditional=False)
        docs += 1
        ckind, citems = parse_sitemap(cbody)
        if ckind == "urlset":
            articles.extend(_to_articles(citems, source, news))
    return articles, docs
