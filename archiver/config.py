"""Static configuration for the Atlantic archiver."""
from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = "https://www.theatlantic.com"
ALL_FEED = f"{BASE}/feed/all/"
CHANNEL_FEED = BASE + "/feed/channel/{section}/"
ROBOTS_URL = f"{BASE}/robots.txt"

# Candidate section feeds. `python -m archiver verify-feeds` fetches every one
# of these and writes only the ones that answer 200 with at least one entry to
# feeds.json, which is the list the poller actually uses.
CANDIDATE_SECTIONS = [
    "politics", "ideas", "culture", "technology", "science", "health",
    "books", "family", "international", "national", "economy", "education",
    "business", "entertainment", "global", "magazine", "photo", "video",
    "podcasts", "newsletters", "projects", "sexes", "notes", "national-security",
    "personal", "letters", "fiction", "poetry", "events", "jobs",
]

# Requests identify the tool. Set ARCHIVER_CONTACT (for example, your repo URL)
# so The Atlantic can see who runs it; nothing personal is sent by default.
CONTACT = os.environ.get("ARCHIVER_CONTACT", "").strip()
USER_AGENT = (
    "AtlanticWeeklyArchiver/1.0 (personal metadata archive of RSS feeds and "
    "sitemaps for a subscriber; polls at most hourly"
    + (f"; +{CONTACT}" if CONTACT else "")
    + ")"
)

REQUEST_TIMEOUT = 30          # seconds per request
REQUEST_DELAY = 2.0           # seconds between requests, to spread load
MIN_POLL_INTERVAL = 55 * 60   # refuse to poll again sooner than this (seconds)

# Sitemap handling: never follow more than this many child sitemaps per run,
# and from non-news sitemaps only keep entries modified in the last N days.
MAX_CHILD_SITEMAPS = 3
SITEMAP_LOOKBACK_DAYS = 8

# Ignore entries published more than this many days before a run. Some section
# feeds are dormant and still list posts from years ago; without this the first
# run would scatter a backlog of old articles across ancient week pages.
MAX_AGE_DAYS = 14

# Weeks are assigned in The Atlantic's home time zone.
TZ = ZoneInfo("America/New_York")


class Paths:
    def __init__(self, root: Path):
        self.root = root
        self.feeds_json = root / "feeds.json"
        self.state_json = root / "data" / "state.json"
        self.weeks_dir = root / "data" / "weeks"
        self.site_dir = root / "site"
