"""Gemini SDK wrapper with retries and strict JSON/audio contracts.

The SDK is imported lazily so unit tests and ``--dry-run`` need no API key.
TTS uses the v1beta Interactions API required by Gemini 3.8 TTS; plain text
JSON generation keeps using ``models.generate_content``.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any, Protocol

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from common.logging import get_logger

log = get_logger("gemini")


class TransientAPIError(Exception):
    """Retryable API failure (rate limit, 5xx, connection drop)."""


class GeminiProtocol(Protocol):
    def generate_json(
        self, prompt: str, *, model: str, temperature: float = 0.0, stage: str = ""
    ) -> dict[str, Any]: ...

    def generate_audio(
        self,
        text: str,
        *,
        model: str,
        voice: str,
        sample_rate: int = 24_000,
        stage: str = "",
    ) -> bytes: ...


class GeminiClient:
    def __init__(self, api_key: str, max_retries: int = 3):
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required for live Gemini calls")
        from google import genai  # lazy: keeps tests offline

        self._client = genai.Client(
            api_key=api_key, http_options={"api_version": "v1beta"}
        )
        self.max_retries = max(1, max_retries)

    @staticmethod
    def _transient(exc: Exception) -> bool:
        if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
            return True
        code = getattr(exc, "status_code", None)
        if code is None:
            response = getattr(exc, "response", None)
            code = getattr(response, "status_code", None)
        return str(code).startswith(("429", "5")) or "rate" in str(exc).lower()

    def _with_retry(self, fn, *args, **kwargs):
        policy = retry(
            retry=retry_if_exception_type(TransientAPIError),
            stop=stop_after_attempt(self.max_retries),
            wait=wait_exponential(multiplier=2, max=30),
            reraise=True,
        )
        return policy(fn)(*args, **kwargs)

    def _parse_json(self, text: str) -> dict[str, Any]:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Gemini returned invalid JSON: {exc}; raw={text[:300]!r}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"Gemini returned non-object JSON: {type(data).__name__}")
        return data

    @staticmethod
    def _decode_audio(data: Any) -> bytes:
        if isinstance(data, bytes):
            return data
        if isinstance(data, str):
            return base64.b64decode(data, validate=True)
        raise ValueError(f"Gemini audio data has unsupported type: {type(data).__name__}")

    @classmethod
    def _audio_from_interaction(cls, interaction: Any) -> bytes:
        direct = getattr(interaction, "output_audio", None)
        if isinstance(direct, (list, tuple)) and direct:
            direct = direct[-1]
        data = getattr(direct, "data", None)
        if data:
            return cls._decode_audio(data)
        for step in getattr(interaction, "steps", []) or []:
            for content in getattr(step, "content", []) or []:
                if getattr(content, "type", None) == "audio" and getattr(content, "data", None):
                    return cls._decode_audio(content.data)
        raise ValueError("Gemini returned empty audio data")

    def generate_json(
        self, prompt: str, *, model: str, temperature: float = 0.0, stage: str = ""
    ) -> dict[str, Any]:
        from google.genai import types

        def call() -> dict[str, Any]:
            try:
                response = self._client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=temperature,
                        response_mime_type="application/json",
                    ),
                )
                return self._parse_json(response.text or "")
            except (ValueError, TypeError):
                raise  # malformed output will not fix itself on retry
            except Exception as exc:
                if self._transient(exc):
                    log.warning("Gemini %s transient failure (%s); retrying", stage, exc)
                    raise TransientAPIError(str(exc)) from exc
                raise

        log.debug("Gemini %s JSON request to %s (%d chars)", stage, model, len(prompt))
        return self._with_retry(call)

    def generate_audio(
        self, text: str, *, model: str, voice: str, sample_rate: int = 24_000, stage: str = ""
    ) -> bytes:
        def call() -> bytes:
            try:
                interaction = self._client.interactions.create(
                    model=model,
                    input=[
                        {
                            "type": "user_input",
                            "content": [{"type": "text", "text": text}],
                        }
                    ],
                    response_format={
                        "type": "audio",
                        "mime_type": "audio/l16",
                        "sample_rate": max(8000, int(sample_rate)),
                    },
                    generation_config={"speech_config": [{"voice": voice}]},
                )
                return self._audio_from_interaction(interaction)
            except (ValueError, TypeError):
                raise
            except Exception as exc:
                if self._transient(exc):
                    log.warning("Gemini %s transient failure (%s); retrying", stage, exc)
                    raise TransientAPIError(str(exc)) from exc
                raise

        log.debug(
            "Gemini %s audio request to %s, voice=%s, sample_rate=%s",
            stage,
            model,
            voice,
            sample_rate,
        )
        return self._with_retry(call)
