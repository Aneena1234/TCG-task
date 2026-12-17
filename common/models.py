"""Data contracts passed between pipeline stages."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Article:
    """A single candidate news story discovered by stage 1."""

    id: str
    title: str
    url: str
    source: str
    summary: str
    text: str
    feed_name: str
    published_at: datetime | None = None
    matched_terms: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["published_at"] = self.published_at.isoformat() if self.published_at else None
        return data


@dataclass
class VerifiedClaim:
    text: str
    verdict: str  # supported | unsupported
    evidence: str
    reason: str = ""


@dataclass
class FactCheck:
    article_id: str
    status: str  # approved | rejected
    claims: list[VerifiedClaim]
    reason: str = ""

    @property
    def approved(self) -> bool:
        return self.status == "approved"


@dataclass
class Script:
    article_id: str
    language: str
    title: str
    narration: str
    caption: str
    hashtags: list[str]
    source_url: str
    source_name: str
    claims: list[VerifiedClaim]

    @property
    def word_count(self) -> int:
        return len(self.narration.split())


@dataclass
class WordTiming:
    word: str
    start: float
    end: float


@dataclass
class Narration:
    script: Script
    audio_path: str
    duration_seconds: float
    voice: str
    model: str
    word_timings: list[WordTiming] = field(default_factory=list)


@dataclass
class LipSyncResult:
    narration: Narration
    video_path: str
    backend: str
    kernel_slug: str = ""


@dataclass
class ComposeResult:
    lipsync: LipSyncResult
    video_path: str
    caption_path: str
    duration_seconds: float
    broll_sources: list[str] = field(default_factory=list)


@dataclass
class PublishResult:
    composed: ComposeResult
    cloud_url: str
    creation_id: str
    media_id: str
    caption: str
