"""Stage 6 tests: filter graph shape, Pexels parsing, captions, dry-run writes."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from common.config import Settings
from common.context import StageContext
from common.models import LipSyncResult, Narration, Script, WordTiming
from common.pexels import PexelsClient, SEARCH_URL
from common.state import StateStore
from common.timings import to_srt
from stages.s06_compose import build_ffmpeg_command, run

SCRIPT_KWARGS = dict(
    article_id="abc123",
    language="en",
    title="AI maps reservoirs",
    narration="AI mapped three reservoirs and cut survey time by 40 percent.",
    caption="Source: Energy Monitor — https://news.test/a1",
    hashtags=["#AI"],
    source_url="https://news.test/a1",
    source_name="Energy Monitor",
    claims=[],
)


def lipsync(tmp_path: Path) -> LipSyncResult:
    script = Script(**SCRIPT_KWARGS)
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"wav")
    head = tmp_path / "head.mp4"
    head.write_bytes(b"head")
    return LipSyncResult(
        narration=Narration(
            script=script,
            audio_path=str(audio),
            duration_seconds=12.0,
            voice="Kore",
            model="tts",
            word_timings=[
                WordTiming("AI", 0.0, 0.5),
                WordTiming("mapped", 0.5, 1.0),
                WordTiming("three", 1.0, 1.5),
                WordTiming("reservoirs", 1.5, 2.0),
            ],
        ),
        video_path=str(head),
        backend="musetalk",
    )


def settings_for(tmp_path: Path) -> Settings:
    return replace(Settings(), output_dir=str(tmp_path / "out"))


def test_build_command_with_broll_concatenates_and_maps_audio():
    command = build_ffmpeg_command(
        Settings(),
        ffmpeg="ffmpeg",
        head_path="head.mp4",
        audio_path="audio.wav",
        output_path="out.mp4",
        caption_file="c.srt",
        credit_file="c.txt",
        duration=60.0,
        broll_paths=["b0.mp4", "b1.mp4"],
    )
    joined = " ".join(command)
    assert command.count("-stream_loop") == 2
    assert command.count("-i") == 4
    assert "1080:1920" in joined
    assert "concat=n=2:v=1:a=0" in joined
    assert "subtitles=c.srt" in joined
    assert "drawtext=textfile=c.txt" in joined
    assert "-map 3:a" in joined
    assert "-t 60.000" in joined
    assert command[-1] == "out.mp4"


def test_build_command_without_broll_uses_lavfi_background():
    command = build_ffmpeg_command(
        Settings(),
        ffmpeg="ffmpeg",
        head_path="head.mp4",
        audio_path="audio.wav",
        output_path="out.mp4",
        caption_file="c.srt",
        credit_file="c.txt",
        duration=30.0,
    )
    joined = " ".join(command)
    assert "color=c=0x0a1524:s=1080x1920" in joined
    assert "-map 2:a" in joined


def test_srt_groups_words_with_timestamps():
    srt = to_srt([WordTiming("one", 0, 1), WordTiming("two", 1, 2), WordTiming("three", 2, 3), WordTiming("four", 3, 4)], words_per_cue=3)
    assert "00:00:00,000 --> 00:00:03,000" in srt
    assert "one two three" in srt
    assert "00:00:03,000 --> 00:00:04,000" in srt
    assert "four" in srt


class FakeHttp:
    def __init__(self):
        self.payload = {
            "videos": [
                {
                    "duration": 20,
                    "url": "https://pexels.com/video/1/",
                    "user": {"name": "Jane Doe"},
                    "video_files": [
                        {"link": "https://cdn.test/low.mp4", "width": 640, "height": 360, "file_type": "video/mp4"},
                        {"link": "https://cdn.test/hi.mp4", "width": 1080, "height": 1920, "file_type": "video/mp4"},
                    ],
                }
            ]
        }

    def get_text(self, url, *, headers=None):
        assert url.startswith(SEARCH_URL)
        assert headers and headers.get("Authorization") == "pexels-key"
        return json.dumps(self.payload)

    def get_bytes(self, url, *, headers=None):
        assert url == "https://cdn.test/hi.mp4"
        return b"video bytes"


class FakeRunner:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, args, **kwargs):
        self.calls.append(list(args))
        if not kwargs.get("dry_run"):
            Path(args[-1]).write_bytes(b"final reel")


def test_picks_highest_resolution_pexels_file(tmp_path):
    client = PexelsClient(replace(Settings(), pexels_api_key="pexels-key", broll_clips=1), FakeHttp())
    clips = client.search()
    assert len(clips) == 1
    assert clips[0].url == "https://cdn.test/hi.mp4"
    assert clips[0].height == 1920


def test_live_run_writes_captions_credit_and_downloads_broll(tmp_path):
    settings = replace(settings_for(tmp_path), pexels_api_key="pexels-key", broll_clips=1)
    ctx = StageContext(settings=settings, state=StateStore(tmp_path / "state.json"))
    ctx.data["lipsync"] = [lipsync(tmp_path)]
    runner = FakeRunner()

    results = run(ctx, pexels=PexelsClient(settings, FakeHttp()), ffmpeg_runner=runner, http=FakeHttp())

    assert Path(results[0].video_path).is_file()
    assert (settings.output_path / "captions" / "abc123_en.srt").is_file()
    assert "https://news.test/a1" in (settings.output_path / "captions" / "abc123_en_credit.txt").read_text()
    assert (settings.output_path / "captions" / "abc123_broll_0.mp4").is_file()
    assert results[0].broll_sources
    assert len(runner.calls) == 1


def test_dry_run_writes_nothing_and_skips_ffmpeg(tmp_path):
    settings = settings_for(tmp_path)
    ctx = StageContext(settings=settings, state=StateStore(tmp_path / "state.json"), dry_run=True)
    ctx.data["lipsync"] = [lipsync(tmp_path)]
    runner = FakeRunner()

    results = run(ctx, ffmpeg_runner=runner)

    assert not (tmp_path / "out").exists()
    assert len(runner.calls) == 1  # command built and logged, not executed
    assert results[0].duration_seconds == 12.0
