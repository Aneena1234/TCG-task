"""Gemini TTS uses the free-tier v1beta Interactions API with raw L16 PCM."""

from __future__ import annotations

import base64
from types import SimpleNamespace

from common.gemini import GeminiClient


class FakeInteractions:
    def __init__(self, pcm: bytes):
        self.pcm = pcm
        self.body: dict = {}

    def create(self, **body):
        self.body = body
        return SimpleNamespace(
            output_audio=SimpleNamespace(data=base64.b64encode(self.pcm).decode("ascii"))
        )


class FakeClient:
    last_instance: "FakeClient | None" = None

    def __init__(self, *, api_key: str, http_options: dict):
        self.api_key = api_key
        self.http_options = http_options
        self.interactions = FakeInteractions(b"\x00\x00" * 2400)
        FakeClient.last_instance = self


def test_generate_audio_requests_l16_pcm_via_interactions(monkeypatch) -> None:
    from google import genai

    monkeypatch.setattr(genai, "Client", FakeClient)

    client = GeminiClient("dummy-key", max_retries=1)
    pcm = client.generate_audio(
        "AI mapped reservoirs.", model="gemini-3.8-flash-tts", voice="Kore", sample_rate=16000
    )

    assert pcm == b"\x00\x00" * 2400
    assert FakeClient.last_instance and FakeClient.last_instance.http_options == {
        "api_version": "v1beta"
    }
    body = FakeClient.last_instance.interactions.body
    assert body["model"] == "gemini-3.8-flash-tts"
    assert body["response_format"] == {
        "type": "audio",
        "mime_type": "audio/l16",
        "sample_rate": 16000,
    }
    assert body["generation_config"] == {"speech_config": [{"voice": "Kore"}]}
    assert body["input"][0]["content"][0]["text"] == "AI mapped reservoirs."


def test_audio_extraction_falls_back_to_steps() -> None:
    interaction = SimpleNamespace(
        output_audio=None,
        steps=[
            SimpleNamespace(
                content=[
                    SimpleNamespace(type="text", data="unused"),
                    SimpleNamespace(type="audio", data=base64.b64encode(b"abc").decode()),
                ]
            )
        ],
    )
    assert GeminiClient._audio_from_interaction(interaction) == b"abc"
