"""Offline tests. All feed/sitemap content here is synthetic test data,
shaped like Atom/RSS/sitemap XML, not real Atlantic output."""
import csv
import io
import json
from datetime import datetime, timedelta, timezone

import pytest

from archiver import config
from archiver.http import FetchError
from archiver.poll import run_poll
from archiver.render import build_site, render_csv
from archiver.sitemaps import choose_sitemaps, sitemaps_from_robots
from archiver.store import Store, merge, week_key
from archiver.textutil import canonical_url

NOW = datetime.now(timezone.utc).replace(microsecond=0)
T1 = (NOW - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
T2 = (NOW - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
B = "https://www.theatlantic.com"
A1 = f"{B}/politics/archive/2026/12/test-one/100001/"
A2 = f"{B}/ideas/archive/2026/12/test-two/100002/"
A3 = f"{B}/science/archive/2026/12/test-three/100003/"

ATOM_ALL = f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>All</title>
<entry><title>Test One &amp; Friends</title><link rel="alternate" href="{A1}?utm_source=feed&amp;utm_medium=rss"/>
<id>{A1}</id><author><name>Writer A</name></author><published>{T1}</published>
<summary type="html">&lt;p&gt;Summary &lt;em&gt;one&lt;/em&gt;.&lt;/p&gt;</summary></entry>
<entry><title>Test Two</title><link rel="alternate" href="{A2}"/><id>{A2}</id>
<author><name>Writer B</name></author><author><name>Writer C</name></author>
<published>{T2}</published><summary>Summary two.</summary></entry>
</feed>""".encode()

RSS_POLITICS = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>Politics</title>
<item><title>Test One &amp; Friends</title><link>{A1.replace('https://www.', 'http://')}#comments</link>
<author>Writer A</author><pubDate>{(NOW - timedelta(hours=3)).strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>
<description>Summary one.</description></item></channel></rss>""".encode()

ROBOTS = b"User-agent: *\nDisallow: /search\nSitemap: https://www.theatlantic.com/sitemaps/sitemap.xml\nSitemap: https://www.theatlantic.com/sitemaps/news.xml\n"
NEWS = f"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
 xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">
<url><loc>{A1}</loc><news:news><news:publication_date>{T1}</news:publication_date><news:title>Test One</news:title></news:news></url>
<url><loc>{A3}</loc><news:news><news:publication_date>{T2}</news:publication_date><news:title>Test Three</news:title></news:news></url>
<url><loc>{B}/newsletters/</loc></url>
</urlset>""".encode()


class FakeFetcher:
    def __init__(self, routes):
        self.routes, self.cache, self.calls = routes, {}, []

    def get(self, url, conditional=True):
        self.calls.append(url)
        r = self.routes.get(url)
        if isinstance(r, Exception):
            raise r
        if r is None:
            raise FetchError("HTTP 404")
        return r


@pytest.fixture
def project(tmp_path):
    (tmp_path / "feeds.json").write_text(json.dumps({"feeds": {
        "all": config.ALL_FEED,
        "politics": config.CHANNEL_FEED.format(section="politics"),
        "health": config.CHANNEL_FEED.format(section="health"),
    }}))
    return config.Paths(tmp_path)


def routes(**over):
    r = {config.ALL_FEED: ATOM_ALL,
         config.CHANNEL_FEED.format(section="politics"): RSS_POLITICS,
         config.CHANNEL_FEED.format(section="health"): FetchError("HTTP 500"),
         config.ROBOTS_URL: ROBOTS,
         f"{B}/sitemaps/news.xml": NEWS}
    r.update(over)
    return r


def test_canonical_url():
    assert canonical_url("http://theatlantic.com/a/archive/2026/12/x/1?utm_source=x#c") == \
        "https://www.theatlantic.com/a/archive/2026/12/x/1/"
    assert canonical_url("https://WWW.theatlantic.com//a/b/?ref=y") == "https://www.theatlantic.com/a/b/"


def test_robots_prefers_news_sitemap():
    found = sitemaps_from_robots(ROBOTS.decode())
    assert choose_sitemaps(found) == ([f"{B}/sitemaps/news.xml"], True)
    assert choose_sitemaps([f"{B}/s.xml"]) == ([f"{B}/s.xml"], False)


def test_merge_prefers_feed_over_sitemap():
    rec = {"url": A1, "title": "Short", "author": "", "sections": ["politics"], "summary": "",
           "published": T2, "sources": ["sitemap:news"]}
    assert merge(rec, {"title": "Long title", "author": "W", "sections": ["ideas"], "summary": "S",
                       "published": T1, "sources": ["feed:ideas"]})
    assert rec["title"] == "Long title" and rec["author"] == "W" and rec["published"] == T1
    assert rec["sections"] == ["ideas", "politics"]
    assert rec["sources"] == ["feed:ideas", "sitemap:news"]


def test_poll_end_to_end(project):
    fake = FakeFetcher(routes())
    report = run_poll(project, fetcher=fake, log=lambda *_: None)
    by = {s.name: s for s in report.sources}
    assert by["feed:all"].new == 2
    assert by["feed:politics"].new == 0 and by["feed:politics"].seen == 1   # duplicate merged
    assert by["feed:health"].status == "failed"                              # isolated failure
    assert by["sitemap:news.xml"].new == 1                                   # caught what feeds missed
    assert report.new_total == 3 and len(report.feeds) == 3
    assert "feeds failed: 1 (feed:health)" in report.summary_line()

    store = Store(project.weeks_dir)
    assert len(store.articles) == 3
    a1 = store.articles[A1]
    assert a1["title"] == "Test One & Friends" and a1["summary"] == "Summary one."
    assert a1["sources"] == ["feed:all", "feed:politics", "sitemap:news"]
    assert store.articles[A2]["author"] == "Writer B, Writer C"

    # The guard refuses a second poll within the hour; --force overrides it.
    assert run_poll(project, fetcher=fake, log=lambda *_: None).skipped_reason
    again = run_poll(project, force=True, fetcher=fake, log=lambda *_: None)
    assert again.new_total == 0


def test_site_and_csv(project):
    run_poll(project, fetcher=FakeFetcher(routes()), log=lambda *_: None)
    weeks = Store(project.weeks_dir).by_week()
    assert build_site(weeks, project.site_dir) > 0
    week = next(iter(weeks))
    assert week == week_key(T1)
    page = (project.site_dir / f"{week}.html").read_text()
    assert 'name="viewport"' in page and "localStorage" in page
    assert page.index('id="s-ideas"') < page.index('id="s-politics"') < page.index('id="s-science"')
    assert f'href="{week}.html"' in (project.site_dir / "index.html").read_text()
    rows = list(csv.DictReader(io.StringIO(render_csv(week, weeks[week]))))
    assert [r["section"] for r in rows] == ["ideas", "politics", "science"]
    # Building again changes nothing on disk (so git sees no diff).
    assert build_site(weeks, project.site_dir) == 0


def test_all_sources_failing(project):
    report = run_poll(project, fetcher=FakeFetcher({}), log=lambda *_: None)
    assert len(report.failed) == len(report.sources)


def test_verify_feeds_never_writes_empty_list(tmp_path):
    from archiver.feeds import FeedError, verify_feeds
    with pytest.raises(FeedError):
        verify_feeds(FakeFetcher({}), tmp_path / "feeds.json", log=lambda *_: None)
    assert not (tmp_path / "feeds.json").exists()
