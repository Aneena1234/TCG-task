"""Word-level timings for captions.

Gemini TTS returns audio only, so captions need timings. The default estimator
allocates time by syllable/character weight with punctuation pauses. Set
WORD_ALIGNER=whisperx to use forced alignment instead when that optional
dependency is installed.
"""

from __future__ import annotations

import re
from typing import Sequence

from common.logging import get_logger
from common.models import WordTiming

log = get_logger("timings")

_DEVANAGARI = re.compile(r"[\u0900-\u097f]")
_MALAYALAM = re.compile(r"[\u0d00-\u0d7f]")
_VOWELS = re.compile(r"[aeiouy]+", re.IGNORECASE)


def _weight(word: str) -> float:
    stripped = re.sub(r"[^\w]", "", word, flags=re.UNICODE)
    if not stripped:
        return 0.35
    if _DEVANAGARI.search(stripped) or _MALAYALAM.search(stripped):
        return max(1.0, len(stripped) / 4.5)
    syllables = len(_VOWELS.findall(stripped.lower()))
    if stripped.lower().endswith("e") and syllables > 1:
        syllables -= 1
    return max(1.0, float(syllables))


def _pause(word: str) -> float:
    if re.search(r"[.!?]", word):
        return 0.35
    if re.search(r"[,;:]", word):
        return 0.18
    return 0.0


def estimate_word_timings(text: str, duration_seconds: float) -> list[WordTiming]:
    words = text.split()
    if not words or duration_seconds <= 0:
        return []
    units = sum(_weight(word) + _pause(word) for word in words)
    seconds_per_unit = duration_seconds / units
    timings: list[WordTiming] = []
    cursor = 0.0
    for index, word in enumerate(words):
        spoken = _weight(word) * seconds_per_unit
        start = cursor
        end = min(duration_seconds, start + spoken)
        timings.append(WordTiming(word=word, start=round(start, 3), end=round(end, 3)))
        cursor = min(duration_seconds, end + _pause(word) * seconds_per_unit)
        if index == len(words) - 1:
            timings[-1].end = round(duration_seconds, 3)
    return timings


def align_with_whisperx(audio_path: str, text: str, language: str) -> list[WordTiming] | None:
    """Optional forced alignment. Returns None when unavailable so callers can fall back."""
    try:
        import whisperx  # type: ignore[import-not-found]
    except Exception as exc:
        log.warning("WhisperX not available (%s); using estimated timings", exc)
        return None
    try:
        audio = whisperx.load_audio(audio_path)
        model = whisperx.load_model("tiny", device="cpu", compute_type="int8")
        result = model.transcribe(audio, language=language if language != "en" else "en")
        align_model, metadata = whisperx.load_align_model(language_code=language, device="cpu")
        aligned = whisperx.align(result["segments"], align_model, metadata, audio, "cpu")
        words = [
            WordTiming(word=w["word"].strip(), start=float(w["start"]), end=float(w["end"]))
            for w in aligned.get("word_segments", [])
            if w.get("word", "").strip()
        ]
        if not words:
            raise ValueError("WhisperX produced no word segments")
        return words
    except Exception as exc:
        log.warning("WhisperX alignment failed (%s); using estimated timings", exc)
        return None


def resolve_timings(
    text: str,
    duration_seconds: float,
    *,
    audio_path: str = "",
    language: str = "en",
    aligner: str = "estimate",
) -> list[WordTiming]:
    if aligner == "whisperx" and audio_path:
        aligned = align_with_whisperx(audio_path, text, language)
        if aligned:
            return aligned
    return estimate_word_timings(text, duration_seconds)


def srt_timestamp(seconds: float) -> str:
    millis = max(0, int(round(seconds * 1000)))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def to_srt(timings: Sequence[WordTiming], words_per_cue: int = 3) -> str:
    """Group word timings into short reading-friendly subtitle cues."""
    lines: list[str] = []
    for index in range(0, len(timings), words_per_cue):
        chunk = timings[index : index + words_per_cue]
        lines.append(
            f"{index // words_per_cue + 1}\n{srt_timestamp(chunk[0].start)} --> {srt_timestamp(chunk[-1].end)}\n"
            + " ".join(t.word for t in chunk)
            + "\n"
        )
    return "\n".join(lines)
