"""Stage 4 - Gemini text-to-speech (24 kHz PCM -> WAV) with word timings."""

from __future__ import annotations

import io
import wave
from pathlib import Path

from common.config import Settings
from common.context import StageContext
from common.gemini import GeminiClient, GeminiProtocol
from common.logging import get_logger
from common.models import Narration, Script
from common.timings import resolve_timings

log = get_logger("s04_tts")

PCM_SAMPLE_RATE = 24_000
PCM_BYTES_PER_SECOND = PCM_SAMPLE_RATE * 2  # 16-bit mono


def pcm_to_wav(pcm: bytes, sample_rate: int = PCM_SAMPLE_RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm)
    return buffer.getvalue()


class Synthesizer:
    def __init__(self, settings: Settings, gemini: GeminiProtocol | None = None):
        self.settings = settings
        self.gemini = gemini or GeminiClient(
            api_key=settings.gemini_api_key, max_retries=settings.max_retries
        )

    def synthesize(self, script: Script, output_dir: Path, *, dry_run: bool = False) -> Narration:
        voice = self.settings.voice_for(script.language)
        sample_rate = max(8000, self.settings.tts_sample_rate)
        bytes_per_second = sample_rate * 2
        path = output_dir / f"{script.article_id}_{script.language}.wav"
        if dry_run:
            duration = max(10.0, len(script.narration.split()) / 2.5)
            log.info("[dry-run] would write TTS audio to %s (%.1fs)", path, duration)
            timings = resolve_timings(script.narration, duration, language=script.language, aligner="estimate")
        else:
            pcm = self.gemini.generate_audio(
                script.narration,
                model=self.settings.gemini_tts_model,
                voice=voice,
                sample_rate=sample_rate,
                stage=f"tts-{script.language}",
            )
            if len(pcm) < bytes_per_second // 2:
                raise ValueError("Gemini returned suspiciously short audio; refusing to compose video")
            output_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pcm_to_wav(pcm, sample_rate))
            duration = len(pcm) / bytes_per_second
            timings = resolve_timings(
                script.narration,
                duration,
                audio_path=str(path),
                language=script.language,
                aligner=self.settings.word_aligner,
            )
            log.info("TTS saved %s (%.1fs, %d words timed)", path, duration, len(timings))

        return Narration(
            script=script,
            audio_path=str(path),
            duration_seconds=round(duration, 3),
            voice=voice,
            model=self.settings.gemini_tts_model,
            word_timings=timings,
        )


def run(ctx: StageContext) -> dict[str, list[Narration]]:
    synthesizer = Synthesizer(ctx.settings, None if not ctx.dry_run else _DryRunGemini())
    narrations: dict[str, list[Narration]] = {}
    output_dir = ctx.settings.output_path / "audio"

    for language, scripts in ctx.data.get("scripts", {}).items():
        narrations[language] = [
            synthesizer.synthesize(script, output_dir, dry_run=ctx.dry_run) for script in scripts
        ]

    ctx.data["narrations"] = narrations
    log.info("Stage 4 produced %d narration(s)", sum(len(v) for v in narrations.values()))
    return narrations


class _DryRunGemini:
    def generate_audio(self, *args, **kwargs) -> bytes:
        raise AssertionError("dry-run must never call the paid TTS API")
