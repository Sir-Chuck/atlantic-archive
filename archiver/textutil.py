"""URL canonicalisation and text cleanup."""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

_HOST_ALIASES = {"theatlantic.com": "www.theatlantic.com"}
# Article paths: /section/2026/12/slug/689668/ (current) or
# /section/archive/2016/12/slug/510000/ (older).
_ARTICLE_RE = re.compile(r"/(?:archive/)?(\d{4})/(\d{2})/[^/]+/\d+/?$")


def canonical_url(url: str) -> str:
    """Normalise an article URL so the same article always has one key.

    Forces https, lower-cases the host, maps theatlantic.com to www, collapses
    duplicate slashes, drops the query string (utm_* and every other tracking
    parameter) and the fragment, and gives directory-style paths a trailing slash.
    """
    parts = urlsplit(url.strip())
    host = parts.netloc.lower()
    if host.endswith(":443") or host.endswith(":80"):
        host = host.rsplit(":", 1)[0]
    host = _HOST_ALIASES.get(host, host)
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    last = path.rsplit("/", 1)[-1]
    if not path.endswith("/") and "." not in last:
        path += "/"
    return urlunsplit(("https", host, path, "", ""))


def is_article_url(url: str) -> bool:
    return bool(_ARTICLE_RE.search(urlsplit(url).path))


def url_month(url: str) -> tuple[int, int] | None:
    m = _ARTICLE_RE.search(urlsplit(url).path)
    return (int(m.group(1)), int(m.group(2))) if m else None


def section_from_url(url: str) -> str | None:
    """`/politics/2026/12/slug/123/` -> `politics`."""
    path = urlsplit(url).path
    if not is_article_url(url):
        return None
    first = path.strip("/").split("/", 1)[0].lower()
    return first or None


class _Stripper(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p", "div", "li"):
            self.parts.append(" ")


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    s = _Stripper()
    s.feed(value)
    s.close()
    text = html.unescape("".join(s.parts))
    return re.sub(r"\s+", " ", text).strip()


def to_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip()
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        # Date-only (YYYY-MM-DD) or other partial forms used in sitemaps.
        try:
            dt = datetime.strptime(v[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def now_iso() -> str:
    return to_iso(datetime.now(timezone.utc))
