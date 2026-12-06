"""A polite HTTP client: descriptive User-Agent, spacing between requests,
and conditional GETs (ETag / Last-Modified) so unchanged feeds cost a 304."""
from __future__ import annotations

import time

import requests

from . import config


class FetchError(Exception):
    pass


class Fetcher:
    def __init__(self, cache: dict | None = None, delay: float = config.REQUEST_DELAY):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": config.USER_AGENT,
            "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.5",
        })
        self.cache = cache if cache is not None else {}
        self.delay = delay
        self._last = 0.0

    def _wait(self):
        gap = time.monotonic() - self._last
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last = time.monotonic()

    def get(self, url: str, conditional: bool = True) -> bytes | None:
        """Return the body, or None when the server answers 304 Not Modified.

        Raises FetchError for network errors and non-2xx answers.
        """
        headers = {}
        cached = self.cache.get(url, {}) if conditional else {}
        if cached.get("etag"):
            headers["If-None-Match"] = cached["etag"]
        if cached.get("last_modified"):
            headers["If-Modified-Since"] = cached["last_modified"]
        self._wait()
        try:
            resp = self.session.get(url, headers=headers, timeout=config.REQUEST_TIMEOUT)
        except requests.RequestException as exc:
            raise FetchError(f"{type(exc).__name__}: {exc}") from exc
        if resp.status_code == 304:
            return None
        if resp.status_code >= 400:
            raise FetchError(f"HTTP {resp.status_code}")
        entry = {}
        if resp.headers.get("ETag"):
            entry["etag"] = resp.headers["ETag"]
        if resp.headers.get("Last-Modified"):
            entry["last_modified"] = resp.headers["Last-Modified"]
        if entry:
            self.cache[url] = entry
        else:
            self.cache.pop(url, None)
        return resp.content
