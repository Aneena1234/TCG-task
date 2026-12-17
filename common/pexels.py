"""Pexels video search via the REST API (read-only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from common.config import Settings
from common.http import HttpClientProtocol
from common.logging import get_logger

log = get_logger("pexels")
SEARCH_URL = "https://api.pexels.com/videos/search"


@dataclass(frozen=True)
class Clip:
    url: str
    width: int
    height: int
    duration: int
    photographer: str
    page_url: str


class PexelsClient:
    def __init__(self, settings: Settings, http: HttpClientProtocol):
        if not settings.pexels_api_key:
            raise ValueError("PEXELS_API_KEY is required for live B-roll")
        self.settings = settings
        self.http = http

    def search(self, query: str | None = None, count: int | None = None) -> list[Clip]:
        params = {
            "query": query or self.settings.pexels_query,
            "per_page": max(1, min(15, count or self.settings.broll_clips)),
            "orientation": "portrait",
            "size": "medium",
        }
        headers = {"Authorization": self.settings.pexels_api_key}
        payload: dict[str, Any] = self._request_json(
            f"{SEARCH_URL}?{urlencode(params)}", headers=headers
        )
        clips: list[Clip] = []
        for item in payload.get("videos", []):
            files = item.get("video_files", [])
            candidates = [f for f in files if str(f.get("file_type", "")).startswith("video/")]
            if not candidates:
                continue
            best = max(candidates, key=lambda f: (int(f.get("height") or 0), int(f.get("width") or 0)))
            clips.append(
                Clip(
                    url=str(best.get("link", "")),
                    width=int(best.get("width") or 0),
                    height=int(best.get("height") or 0),
                    duration=int(item.get("duration") or 0),
                    photographer=str(item.get("user", {}).get("name", "Pexels contributor")),
                    page_url=str(item.get("url", "")),
                )
            )
            if len(clips) >= (count or self.settings.broll_clips):
                break
        log.info("Pexels returned %d usable clip(s)", len(clips))
        return [c for c in clips if c.url]

    def _request_json(self, url: str, *, headers: dict[str, str]) -> dict[str, Any]:
        import json

        data = json.loads(self.http.get_text(url, headers=headers))
        if not isinstance(data, dict):
            raise ValueError("Pexels returned non-object JSON")
        return data
