"""Stage 1 tests: no network access, no API keys required."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from email.utils import format_datetime
from html import escape

from common.config import Settings
from common.models import utcnow
from common.state import StateStore
from stages.s01_news import NewsFetcher, article_id, canonical_url


class FakeHttp:
    def __init__(self, pages: dict[str, str]):
        self.pages = pages
        self.calls: list[str] = []

    def get_text(self, url: str, *, headers: dict[str, str] | None = None) -> str:
        self.calls.append(url)
        if url not in self.pages:
            raise ConnectionError(f"no fake page for {url}")
        return self.pages[url]


def rss_item(title: str, link: str, published, summary: str = "A short summary.") -> str:
    return (
        "<item>"
        f"<title>{escape(title)}</title><link>{escape(link)}</link>"
        f"<guid>{escape(link)}</guid>"
        f"<pubDate>{format_datetime(published)}</pubDate>"
        f"<description>{escape(summary)}</description>"
        "<source url='https://feed.test'>Test Feed</source>"
        "</item>"
    )


def rss_feed(items: list[str]) -> str:
    return "<?xml version='1.0'?><rss version='2.0'><channel><title>Test Feed</title>" + "".join(items) + "</channel></rss>"


def test_canonical_url_strips_tracking_and_normalises_host():
    assert canonical_url("https://WWW.Example.com/a/b/?utm_source=x&id=7#frag") == "https://example.com/a/b?id=7"
    assert article_id("https://example.com/a?utm_source=1") == article_id("https://example.com/a")


def test_fetch_selects_only_new_relevant_unposted_stories(tmp_path):
    now = utcnow()
    feed_url = "https://feed.test/rss"
    fresh = "https://news.test/ai-seismic"
    posted = "https://news.test/ml-reservoir"
    duplicate = f"{fresh}?utm_source=google"
    stale = "https://news.test/old-ai-energy"

    xml = rss_feed(
        [
            rss_item("AI seismic imaging finds new reservoirs", fresh, now - timedelta(hours=2)),
            rss_item("Machine learning maps oil reservoirs", posted, now - timedelta(hours=3)),
            rss_item("Neighbourhood bakery opens", "https://news.test/bakery", now - timedelta(hours=1)),
            rss_item("AI energy startup closes down", stale, now - timedelta(days=30)),
            rss_item("AI seismic imaging finds new reservoirs (dup)", duplicate, now - timedelta(hours=1)),
        ]
    )
    http = FakeHttp(
        {
            feed_url: xml,
            fresh: "<html><body><article>"
            + ("Machine learning analysed seismic surveys and mapped underground reservoirs. " * 12)
            + "</article></body></html>",
            stale: "<html><body>old</body></html>",
        }
    )
    state = StateStore(tmp_path / "posted.json")
    state.mark_posted(article_id(posted))
    settings = replace(Settings(), rss_feeds=(feed_url,), max_articles_per_run=3)

    articles = NewsFetcher(settings, state, http).fetch()

    assert [a.url for a in articles] == [fresh]
    assert articles[0].id == article_id(fresh)
    assert articles[0].source == "Test Feed"
    assert "Machine learning analysed seismic surveys" in articles[0].text
    assert set(articles[0].matched_terms) & {"ai", "seismic", "reservoir"}
    assert state.posted_ids == {article_id(posted)}  # stage 7 owns the "posted" transition


def test_extract_text_falls_back_to_rss_summary(tmp_path):
    now = utcnow()
    url = "https://news.test/dead-link"
    http = FakeHttp({"https://feed.test/rss": rss_feed([rss_item("AI oil exploration", url, now)])})  # 404 for article
    state = StateStore(tmp_path / "state.json", dry_run=True)
    settings = replace(Settings(), rss_feeds=("https://feed.test/rss",))

    articles = NewsFetcher(settings, state, http).fetch()

    assert len(articles) == 1
    assert articles[0].text == "A short summary."


def test_relevance_requires_ai_and_energy_terms(tmp_path):
    fetcher = NewsFetcher(Settings(), StateStore(tmp_path / "state.json"), FakeHttp({}))
    assert fetcher.is_relevant("AI finds oil", "")[0]
    assert not fetcher.is_relevant("AI chatbot launched", "")[0]
    assert not fetcher.is_relevant("Oil prices rise", "")[0]
