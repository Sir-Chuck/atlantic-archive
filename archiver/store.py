"""Article storage: one JSON file per ISO week (git-friendly diffs),
deduplicated by canonical URL across all weeks."""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import config
from .textutil import parse_iso, section_from_url


def week_key(published_iso: str | None) -> str:
    dt = parse_iso(published_iso)
    y, w, _ = dt.astimezone(config.TZ).isocalendar()
    return f"{y}-W{w:02d}"


def primary_section(article: dict) -> str:
    """The section an article is grouped under on the week page: the section
    in its URL when that is one of its tags, otherwise the first tag."""
    url_sec = section_from_url(article["url"])
    secs = article.get("sections") or []
    if url_sec and url_sec in secs:
        return url_sec
    return secs[0] if secs else (url_sec or "uncategorized")


def merge(existing: dict, new: dict) -> bool:
    """Merge `new` into `existing` in place. Returns True if anything changed.

    Section tags and sources are unioned. Feeds carry better metadata than
    sitemaps, so feed data replaces sitemap-only data; otherwise new data only
    fills blanks.
    """
    before = json.dumps(existing, sort_keys=True)
    existing["sections"] = sorted(set(existing.get("sections", [])) | set(new.get("sections", [])))
    had_feed = any(s.startswith("feed:") for s in existing.get("sources", []))
    new_is_feed = any(s.startswith("feed:") for s in new.get("sources", []))
    existing["sources"] = sorted(set(existing.get("sources", [])) | set(new.get("sources", [])))
    for field in ("title", "author", "summary", "published"):
        if new.get(field) and (not existing.get(field) or (new_is_feed and not had_feed)):
            existing[field] = new[field]
    return json.dumps(existing, sort_keys=True) != before


class Store:
    def __init__(self, weeks_dir: Path):
        self.weeks_dir = weeks_dir
        self.articles: dict[str, dict] = {}
        self._on_disk: dict[str, str] = {}  # week -> serialized content
        weeks_dir.mkdir(parents=True, exist_ok=True)
        for path in sorted(weeks_dir.glob("*.json")):
            text = path.read_text(encoding="utf-8")
            self._on_disk[path.stem] = text
            for a in json.loads(text)["articles"]:
                self.articles[a["url"]] = a

    def add(self, article: dict, seen_at: str) -> str:
        """Returns "new", "updated" or "unchanged"."""
        url = article["url"]
        if url not in self.articles:
            rec = {
                "url": url,
                "title": article.get("title", ""),
                "author": article.get("author", ""),
                "sections": sorted(set(article.get("sections", []))),
                "published": article.get("published") or seen_at,
                "summary": article.get("summary", ""),
                "sources": sorted(set(article.get("sources", []))),
                "first_seen": seen_at,
            }
            self.articles[url] = rec
            return "new"
        return "updated" if merge(self.articles[url], article) else "unchanged"

    def by_week(self) -> dict[str, list[dict]]:
        weeks: dict[str, list[dict]] = {}
        for a in self.articles.values():
            weeks.setdefault(week_key(a["published"]), []).append(a)
        for arts in weeks.values():
            arts.sort(key=lambda a: (a["published"], a["url"]), reverse=True)
        return dict(sorted(weeks.items(), reverse=True))

    def save(self) -> list[str]:
        """Write changed week files; return the weeks written."""
        written = []
        weeks = self.by_week()
        for week, arts in weeks.items():
            text = json.dumps({"week": week, "articles": arts}, indent=1, ensure_ascii=False) + "\n"
            if self._on_disk.get(week) != text:
                _atomic_write(self.weeks_dir / f"{week}.json", text)
                self._on_disk[week] = text
                written.append(week)
        for week in list(self._on_disk):
            if week not in weeks:  # every article moved out (date corrected)
                (self.weeks_dir / f"{week}.json").unlink(missing_ok=True)
                del self._on_disk[week]
                written.append(week)
        return written


def _atomic_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_state(path: Path, state: dict):
    _atomic_write(path, json.dumps(state, indent=1, sort_keys=True) + "\n")
