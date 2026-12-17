"""Thin, retrying HTTP client shared by RSS, article, Pexels and publishing calls."""

from __future__ import annotations

from typing import Any, Protocol

import requests

from common.logging import get_logger
from common.retry import network_retry

log = get_logger("http")


class HttpClientProtocol(Protocol):
    def get_text(self, url: str, *, headers: dict[str, str] | None = None) -> str: ...

    def get_bytes(self, url: str, *, headers: dict[str, str] | None = None) -> bytes: ...

    def get_json(self, url: str, *, headers: dict[str, str] | None = None) -> dict[str, Any]: ...

    def post_json(
        self, url: str, *, data: dict[str, Any], headers: dict[str, str] | None = None
    ) -> dict[str, Any]: ...


class HttpClient:
    def __init__(self, timeout: int = 20, max_retries: int = 3):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {"User-Agent": "ai-energy-reel-bot/1.0 (+https://github.com/)"}
        )
        retries = max(1, max_retries)
        self.get_text = network_retry(retries)(self._get_text)  # type: ignore[method-assign]
        self.get_bytes = network_retry(retries)(self._get_bytes)  # type: ignore[method-assign]
        self.get_json = network_retry(retries)(self._get_json)  # type: ignore[method-assign]
        self.post_json = network_retry(retries)(self._post_json)  # type: ignore[method-assign]

    def _get(self, url: str, headers: dict[str, str] | None) -> requests.Response:
        log.debug("GET %s", url)
        response = self.session.get(url, timeout=self.timeout, headers=headers)
        response.raise_for_status()
        return response

    def _get_text(self, url: str, *, headers: dict[str, str] | None = None) -> str:
        response = self._get(url, headers)
        response.encoding = response.encoding or response.apparent_encoding or "utf-8"
        return response.text

    def _get_bytes(self, url: str, *, headers: dict[str, str] | None = None) -> bytes:
        return self._get(url, headers).content

    def _get_json(self, url: str, *, headers: dict[str, str] | None = None) -> dict[str, Any]:
        response = self._get(url, headers)
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object from API")
        return data

    def _post_json(
        self, url: str, *, data: dict[str, Any], headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        log.debug("POST %s", url)
        response = self.session.post(url, data=data, timeout=self.timeout, headers=headers)
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Expected JSON object from API")
        return result
