"""Stage 2 tests: fabricated evidence must never pass the local guard."""

from __future__ import annotations

from dataclasses import replace

from common.config import Settings
from common.context import StageContext
from common.models import Article
from common.state import StateStore
from stages.s02_factcheck import FactChecker, evidence_is_in_source, parse_claims, run

SOURCE = (
    "Researchers used a convolutional neural network to interpret seismic surveys. "
    "The model identified three previously unmapped oil reservoirs in the North Sea. "
    "The company said the method cut survey interpretation time by 40 percent."
)


def article() -> Article:
    return Article(
        id="abc123",
        title="AI maps North Sea reservoirs",
        url="https://news.test/ai-reservoirs",
        source="Energy Monitor",
        summary="AI found reservoirs.",
        text=SOURCE,
        feed_name="https://feed.test/rss",
    )


class FakeGemini:
    def __init__(self, payload):
        self.payload = payload
        self.prompts: list[str] = []

    def generate_json(self, prompt, **kwargs):
        self.prompts.append(prompt)
        return self.payload


def test_evidence_guard_requires_verbatim_quote():
    assert evidence_is_in_source("The model identified three previously unmapped oil reservoirs", SOURCE)
    assert not evidence_is_in_source("The model discovered six giant new oil fields", SOURCE)
    assert not evidence_is_in_source("AI", SOURCE)


def test_supported_claims_approve_and_include_verified_quotes():
    gemini = FakeGemini(
        {
            "claims": [
                {
                    "text": "A neural network interpreted seismic surveys.",
                    "verdict": "supported",
                    "evidence": "Researchers used a convolutional neural network to interpret seismic surveys.",
                    "reason": "stated in source",
                },
                {
                    "text": "Three reservoirs were mapped.",
                    "verdict": "supported",
                    "evidence": "The model identified three previously unmapped oil reservoirs in the North Sea.",
                    "reason": "stated in source",
                },
            ]
        }
    )
    result = FactChecker(Settings(), gemini).check(article())

    assert result.approved
    assert len(result.claims) == 2
    assert all(c.verdict == "supported" for c in result.claims)
    assert "SOURCE TEXT" in gemini.prompts[0]


def test_fabricated_quote_is_downgraded_and_rejects_story():
    gemini = FakeGemini(
        {
            "claims": [
                {
                    "text": "The model found six reservoirs.",
                    "verdict": "supported",
                    "evidence": "The model identified six reservoirs in the North Sea.",
                    "reason": "invented",
                }
            ]
        }
    )
    result = FactChecker(Settings(), gemini).check(article())

    assert not result.approved
    assert result.claims[0].verdict == "unsupported"
    assert "not found verbatim" in result.reason


def test_empty_claim_list_is_rejected():
    result = FactChecker(Settings(), FakeGemini({"claims": []})).check(article())
    assert not result.approved
    assert "no checkable claims" in result.reason


def test_parse_claims_ignores_malformed_entries():
    claims = parse_claims({"claims": ["oops", {"text": "x", "verdict": "SUPPORTED", "evidence": SOURCE[:100]}]}, SOURCE)
    assert len(claims) == 1
    assert claims[0].verdict == "supported"


def test_run_dry_run_needs_no_api_key_and_passes_articles_through(tmp_path):
    settings = replace(Settings(), rss_feeds=("unused",))
    ctx = StageContext(settings=settings, state=StateStore(tmp_path / "state.json"), dry_run=True)
    ctx.data["articles"] = [article()]

    results = run(ctx)

    assert results[0].approved
    assert ctx.data["verified_articles"] == [article()]
    assert ctx.data["factchecks"]["abc123"] == results[0]
