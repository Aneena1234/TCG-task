"""End-to-end wiring check: dry-run exercises all seven stages with mocked I/O."""

from __future__ import annotations

from argparse import Namespace
from datetime import timedelta
from email.utils import format_datetime
from pathlib import Path

import pipeline
from common.models import utcnow


class FakeHttp:
    def __init__(self, pages):
        self.pages = pages

    def get_text(self, url, *, headers=None):
        return self.pages[url]


def feed_page(article_url: str) -> str:
    now = utcnow() - timedelta(hours=1)
    return (
        "<?xml version='1.0'?><rss version='2.0'><channel><title>Test Feed</title><item>"
        "<title>AI maps new oil reservoirs</title>"
        f"<link>{article_url}</link>"
        f"<pubDate>{format_datetime(now)}</pubDate>"
        "<description>Machine learning detected oil reservoirs in seismic data.</description>"
        "</item></channel></rss>"
    )


def test_selected_stages_runs_through_requested_stage():
    stages = pipeline.selected_stages(Namespace(stage="s04_tts"))
    assert stages == pipeline.IMPLEMENTED[:4]
    assert pipeline.selected_stages(Namespace(stage=None)) == pipeline.IMPLEMENTED


def test_full_pipeline_dry_run_creates_no_files(tmp_path: Path, monkeypatch, capsys):
    feed_url = "https://feed.test/rss"
    article_url = "https://news.test/ai-oil"
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("RSS_FEEDS", feed_url)
    monkeypatch.setattr(
        pipeline,
        "HttpClient",
        lambda **kwargs: FakeHttp(
            {
                feed_url: feed_page(article_url),
                article_url: "<html><article>"
                + ("Machine learning detected oil reservoirs in seismic data. " * 15)
                + "</article></html>",
            }
        ),
    )

    exit_code = pipeline.main(["--dry-run"])

    output = capsys.readouterr().out
    assert exit_code == 0, output
    assert "=== s01_news ===" in output
    assert "=== s07_publish ===" in output
    assert "Stage 7 published 1 Reel(s)" in output
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "state.json").exists()
