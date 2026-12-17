"""Stage 1 - discover fresh AI-in-energy-exploration stories from RSS feeds."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser

from common.config import Settings
from common.context import StageContext
from common.http import HttpClient, HttpClientProtocol
from common.logging import get_logger
from common.models import Article, utcnow
from common.state import StateStore

log = get_logger("s01_news")

_TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid", "ref")


def canonical_url(url: str) -> str:
    """Normalise tracking parameters so one story has one stable id."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith(_TRACKING_PREFIXES)]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), host, path, urlencode(sorted(query)), ""))


def article_id(url: str) -> str:
    return hashlib.sha256(canonical_url(url).encode("utf-8")).hexdigest()[:16]


def _published(entry: object) -> datetime | None:
    parsed = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if not parsed:
        return None
    try:
        return datetime(*parsed[:6], tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


class NewsFetcher:
    def __init__(
        self,
        settings: Settings,
        state: StateStore,
        http: HttpClientProtocol | None = None,
        *,
        now: Callable[[], datetime] | None = None,
    ):
        self.settings = settings
        self.state = state
        self.http = http or HttpClient(
            timeout=settings.request_timeout_seconds, max_retries=settings.max_retries
        )
        self._now = now or utcnow

    def _terms_in(self, text: str) -> list[str]:
        lowered = text.lower()
        return [
            term
            for term in (*self.settings.ai_terms, *self.settings.energy_terms)
            if term.lower() in lowered
        ]

    def is_relevant(self, title: str, summary: str) -> tuple[bool, list[str]]:
        text = f"{title} {summary}"
        matches = self._terms_in(text)
        if not self.settings.require_both_terms:
            return bool(matches), matches
        has_ai = any(term.lower() in text.lower() for term in self.settings.ai_terms)
        has_energy = any(term.lower() in text.lower() for term in self.settings.energy_terms)
        return has_ai and has_energy, matches

    def _extract_text(self, url: str, summary: str) -> str:
        try:
            html = self.http.get_text(url)
        except Exception as exc:  # a dead article must not kill the run
            log.warning("Article fetch failed for %s: %s; using RSS summary", url, exc)
            return summary
        try:
            import trafilatura

            text = trafilatura.extract(
                html, include_comments=False, include_tables=False, favor_recall=True
            )
        except Exception as exc:
            log.warning("Text extraction failed for %s: %s", url, exc)
            return summary
        if text and len(text) >= max(120, len(summary)):
            return text.strip()
        return summary

    def _source_name(self, entry: object, parsed_feed: object, url: str) -> str:
        source = getattr(entry, "source", None) or {}
        name = getattr(source, "title", None) or getattr(parsed_feed.feed, "title", "")
        return name or urlsplit(url).netloc or "RSS"

    def fetch(self) -> list[Article]:
        """Return new, relevant, recent articles sorted newest-first."""
        now = self._now()
        candidates: list[Article] = []
        seen: set[str] = set()

        for feed_url in self.settings.rss_feeds:
            try:
                xml = self.http.get_text(feed_url)
                feed = feedparser.parse(xml)
            except Exception as exc:
                log.error("RSS feed failed: %s (%s)", feed_url, exc)
                continue

            log.info("Feed %s returned %d entries", feed_url, len(feed.entries))
            for entry in feed.entries:
                link = getattr(entry, "link", "")
                if not link:
                    continue
                ident = article_id(link)
                if ident in seen:
                    continue
                seen.add(ident)
                if self.state.is_posted(ident):
                    log.info("Skipping already posted story %s (%s)", ident, link)
                    continue

                title = getattr(entry, "title", "").strip()
                summary = getattr(entry, "summary", "") or ""
                relevant, matches = self.is_relevant(title, summary)
                if not relevant:
                    log.debug("Skipping off-topic entry: %s", title[:80])
                    continue

                published = _published(entry)
                if published and published > now + timedelta(minutes=5):
                    log.debug("Skipping future-dated entry: %s", title[:80])
                    continue
                if published and now - published > timedelta(days=self.settings.max_article_age_days):
                    log.debug("Skipping stale entry: %s", title[:80])
                    continue

                article = Article(
                    id=ident,
                    title=title,
                    url=link,
                    source=self._source_name(entry, feed, link),
                    summary=summary,
                    text=self._extract_text(link, summary),
                    feed_name=feed_url,
                    published_at=published,
                    matched_terms=matches,
                )
                candidates.append(article)
                log.info("Candidate %s: %s", ident, article.title[:90])

        candidates.sort(key=lambda a: a.published_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        selected = candidates[: max(0, self.settings.max_articles_per_run)]
        log.info("Stage 1 selected %d article(s)", len(selected))
        return selected


def run(ctx: StageContext) -> list[Article]:
    articles = NewsFetcher(ctx.settings, ctx.state, ctx.http).fetch()
    ctx.data["articles"] = articles
    return articles
