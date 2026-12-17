"""Instagram Graph API client: upload container -> wait -> publish Reel."""

from __future__ import annotations

import time
from typing import Protocol

from common.config import Settings
from common.http import HttpClient, HttpClientProtocol
from common.logging import get_logger

log = get_logger("instagram")


class InstagramError(RuntimeError):
    pass


class InstagramProtocol(Protocol):
    def create_media(self, *, video_url: str, caption: str, thumb_offset: float = 1.0) -> str: ...

    def wait_for_media(self, creation_id: str, *, timeout: int = 600, interval: int = 10) -> None: ...

    def publish(self, creation_id: str) -> str: ...


class InstagramClient:
    def __init__(self, settings: Settings, http: HttpClientProtocol | None = None):
        if not settings.ig_access_token or not settings.ig_user_id:
            raise ValueError("IG_ACCESS_TOKEN and IG_USER_ID are required to publish")
        self.settings = settings
        self.http = http or HttpClient(
            timeout=settings.request_timeout_seconds, max_retries=settings.max_retries
        )
        self.base = f"https://graph.facebook.com/{settings.ig_graph_version}"

    def _post(self, endpoint: str, data: dict[str, object]) -> dict[str, object]:
        result = self.http.post_json(f"{self.base}/{endpoint}", data={"access_token": self.settings.ig_access_token, **data})
        if "error" in result:
            raise InstagramError(f"Instagram API error: {result['error']}")
        return result

    def create_media(self, *, video_url: str, caption: str, thumb_offset: float = 1.0) -> str:
        result = self._post(
            f"{self.settings.ig_user_id}/media",
            {
                "media_type": "REELS",
                "video_url": video_url,
                "caption": caption,
                "thumb_offset": thumb_offset,
            },
        )
        creation_id = result.get("id")
        if not creation_id:
            raise InstagramError("Instagram did not return a media container id")
        log.info("Instagram media container %s created", creation_id)
        return str(creation_id)

    def status(self, creation_id: str) -> str:
        url = f"{self.base}/{creation_id}?fields=status_code&access_token={self.settings.ig_access_token}"
        result = self.http.get_json(url)
        if "error" in result:
            raise InstagramError(f"Instagram status error: {result['error']}")
        return str(result.get("status_code", "UNKNOWN"))

    def wait_for_media(self, creation_id: str, *, timeout: int = 600, interval: int = 10) -> None:
        log.info("Waiting for Instagram media container %s (timeout=%ss)", creation_id, timeout)
        deadline = time.monotonic() + timeout
        while True:
            status = self.status(creation_id)
            if status == "FINISHED":
                return
            if status in {"ERROR", "EXPIRED"}:
                raise InstagramError(f"Media container {creation_id} ended in {status}")
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Media container {creation_id} still {status} after {timeout}s")
            time.sleep(max(1, interval))

    def publish(self, creation_id: str) -> str:
        result = self._post(
            f"{self.settings.ig_user_id}/media_publish", {"creation_id": creation_id}
        )
        media_id = result.get("id")
        if not media_id:
            raise InstagramError("Instagram did not return a published media id")
        log.info("Published Instagram Reel %s", media_id)
        return str(media_id)
