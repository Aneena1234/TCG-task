"""Stage 4 tests: WAV encoding, timing monotonicity, and no paid calls in dry-run."""

from __future__ import annotations

import io
import wave
from dataclasses import replace

from common.config import Settings
from common.context import StageContext
from common.models import Script
from common.state import StateStore
from common.timings import estimate_word_timings
from stages.s04_tts import PCM_SAMPLE_RATE, Synthesizer, pcm_to_wav, run

TEXT = "AI mapped three reservoirs and cut survey time by 40 percent."


def script(language: str = "en") -> Script:
    return Script(
        article_id="a1",
        language=language,
        title="AI maps reservoirs",
        narration=TEXT,
        caption="Source: Energy Monitor — https://news.test/a1",
        hashtags=["#AI"],
        source_url="https://news.test/a1",
        source_name="Energy Monitor",
        claims=[],
    )


class FakeGemini:
    def __init__(self, seconds: int = 3):
        self.pcm = b"\x00\x00" * (PCM_SAMPLE_RATE * seconds)
        self.calls: list[dict] = []

    def generate_audio(self, text, **kwargs):
        self.calls.append({"text": text, **kwargs})
        return self.pcm


def test_pcm_to_wav_produces_valid_16bit_mono_header():
    raw = pcm_to_wav(b"\x00\x00" * 48000)
    with wave.open(io.BytesIO(raw), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        assert handle.getframerate() == PCM_SAMPLE_RATE
        assert handle.getnframes() == 48000


def test_estimated_timings_cover_every_word_and_never_reverse():
    timings = estimate_word_timings(TEXT, 18.0)
    assert [t.word for t in timings] == TEXT.split()
    assert timings[0].start == 0.0
    assert timings[-1].end == 18.0
    assert all(a.end <= b.start + 0.001 for a, b in zip(timings, timings[1:]))
    assert all(t.end > t.start for t in timings)


def test_synthesize_writes_wav_and_attaches_timings(tmp_path):
    gemini = FakeGemini(seconds=4)
    result = Synthesizer(Settings(), gemini).synthesize(script(), tmp_path)

    assert (tmp_path / "a1_en.wav").exists()
    assert 3.9 <= result.duration_seconds <= 4.1
    assert result.voice == "Kore"
    assert len(result.word_timings) == len(TEXT.split())
    assert gemini.calls[0]["stage"] == "tts-en"


def test_dry_run_writes_nothing_and_never_calls_api(tmp_path):
    class Exploding:
        def generate_audio(self, *args, **kwargs):
            raise AssertionError("must not call")

    result = Synthesizer(Settings(), Exploding()).synthesize(script(), tmp_path, dry_run=True)
    assert not list(tmp_path.iterdir())
    assert result.word_timings
    assert result.word_timings[-1].end == result.duration_seconds


def test_run_uses_language_specific_voices(tmp_path):
    settings = replace(Settings(), languages=("en", "hi"), tts_voice_hi="Zubenelgenubi")
    ctx = StageContext(settings=settings, state=StateStore(tmp_path / "state.json"), dry_run=True)
    ctx.data["scripts"] = {"en": [script()], "hi": [script("hi")]}

    narrations = run(ctx)

    assert narrations["hi"][0].voice == "Zubenelgenubi"
    assert narrations["en"][0].voice == "Kore"
    assert ctx.data["narrations"] == narrations
