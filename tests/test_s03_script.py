"""Stage 3 tests: ground truth and numeric fidelity are enforced locally."""

from __future__ import annotations

from dataclasses import replace

from common.config import Settings
from common.context import StageContext
from common.models import Article, FactCheck, VerifiedClaim
from common.state import StateStore
from stages.s03_script import ScriptWriter, clean_narration, numbers_in, run

SOURCE = "AI mapped three reservoirs. The method cut survey time by 40 percent."
CLAIMS = [
    VerifiedClaim("AI mapped three reservoirs", "supported", "AI mapped three reservoirs."),
    VerifiedClaim("The method cut survey time by 40 percent", "supported", "The method cut survey time by 40 percent."),
]
NARRATION = " ".join(["AI mapped three reservoirs."] * 10 + ["The method cut survey time by 40 percent."] * 12)
assert 120 <= len(NARRATION.split()) <= 170


def article() -> Article:
    return Article(
        id="a1",
        title="AI maps reservoirs",
        url="https://news.test/a1",
        source="Energy Monitor",
        summary="",
        text=SOURCE,
        feed_name="feed",
    )


def factcheck() -> FactCheck:
    return FactCheck("a1", "approved", CLAIMS)


class QueuedGemini:
    def __init__(self, *payloads):
        self.payloads = list(payloads)
        self.prompts: list[str] = []

    def generate_json(self, prompt, **kwargs):
        self.prompts.append(prompt)
        if not self.payloads:
            raise AssertionError("unexpected extra Gemini call")
        return self.payloads.pop(0)


def payload(narration: str, **overrides):
    data = {
        "title": "AI finds energy",
        "narration": narration,
        "caption": "Source: Energy Monitor — https://news.test/a1",
        "hashtags": ["#AI", "Energy", " Oil "],
    }
    data.update(overrides)
    return data


def test_numbers_in_and_clean_narration():
    assert numbers_in("cut by 40 percent and 3 fields") == {"40", "3"}
    assert clean_narration("## Hook\nThis is spoken.") == "Hook This is spoken."


def test_write_retries_when_narration_invents_numbers():
    bad = payload(NARRATION.replace("40", "60"))
    gemini = QueuedGemini(bad, payload(NARRATION))
    script = ScriptWriter(Settings(target_words=145), gemini).write(article(), factcheck())

    assert script.narration == NARRATION
    assert "60" not in numbers_in(script.narration)
    assert "CORRECTION" in gemini.prompts[1]
    assert script.hashtags == ["#AI", "#Energy", "#Oil"]


def test_write_rejects_rejected_article():
    import pytest

    with pytest.raises(ValueError, match="Refusing"):
        ScriptWriter(Settings(), QueuedGemini()).write(article(), FactCheck("a1", "rejected", CLAIMS))


def test_translation_preserves_numbers_and_retries():
    english = ScriptWriter(Settings(target_words=145), QueuedGemini(payload(NARRATION))).write(
        article(), factcheck()
    )
    gemini = QueuedGemini(
        payload(NARRATION.replace("40", "50"), title=" IA "),
        payload("IA mapeó tres reservorios. El método redujo el tiempo de 40 por ciento.", title="IA"),
    )
    translated = ScriptWriter(Settings(), gemini).translate(english, "hi")

    assert translated.language == "hi"
    assert "50" not in numbers_in(translated.narration)
    assert "40" in numbers_in(translated.narration)
    assert "CORRECTION" in gemini.prompts[1]


def test_dry_run_generates_all_configured_languages_without_keys(tmp_path):
    settings = replace(Settings(), languages=("en", "hi", "ml"))
    ctx = StageContext(settings=settings, state=StateStore(tmp_path / "state.json"), dry_run=True)
    fc = factcheck()
    ctx.data["verified_articles"] = [article()]
    ctx.data["factchecks"] = {"a1": fc}

    scripts = run(ctx)

    assert set(scripts) == {"en", "hi", "ml"}
    assert scripts["hi"][0].narration.startswith("[hi]")
    assert scripts["ml"][0].language == "ml"
    assert all(s.claims == fc.claims for group in scripts.values() for s in group)
    assert "https://news.test/a1" in scripts["en"][0].caption
