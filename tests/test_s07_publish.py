"""Stage 7 tests: credited captions, publish sequence, idempotency, dry-run."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from common.config import Settings
from common.context import StageContext
from common.models import ComposeResult, LipSyncResult, Narration, Script
from common.state import StateStore
from stages.s07_publish import INSTAGRAM_CAPTION_LIMIT, build_caption, run


def composed(tmp_path: Path, language: str = "en", article_id: str = "abc123") -> ComposeResult:
    script = Script(
        article_id=article_id,
        language=language,
        title="AI maps reservoirs",
        narration="AI mapped three reservoirs.",
        caption="A short caption about AI in energy.",
        hashtags=["#AI", "#Energy"],
        source_url="https://news.test/a1",
        source_name="Energy Monitor",
        claims=[],
    )
    audio = tmp_path / f"{article_id}_{language}.wav"
    audio.write_bytes(b"wav")
    video = tmp_path / f"{article_id}_{language}.mp4"
    video.write_bytes(b"video")
    return ComposeResult(
        lipsync=LipSyncResult(Narration(script, str(audio), 10.0, "Kore", "tts"), str(video), "musetalk"),
        video_path=str(video),
        caption_path=str(tmp_path / "c.srt"),
        duration_seconds=10.0,
        broll_sources=["B-roll: Jane / Pexels — https://pexels.com/video/1/"],
    )


class FakeCloud:
    def __init__(self):
        self.uploads: list[dict] = []

    def upload_file(self, path, *, public_id, folder, resource_type="auto"):
        self.uploads.append({"public_id": public_id, "folder": folder, "resource_type": resource_type})
        return f"https://cdn.test/{public_id}.mp4"


class FakeInstagram:
    def __init__(self):
        self.created: list[dict] = []
        self.waited: list[str] = []
        self.published: list[str] = []

    def create_media(self, *, video_url, caption, thumb_offset=1.0):
        self.created.append({"video_url": video_url, "caption": caption, "thumb_offset": thumb_offset})
        return "creation_1"

    def wait_for_media(self, creation_id, *, timeout=600, interval=10):
        self.waited.append(creation_id)

    def publish(self, creation_id):
        self.published.append(creation_id)
        return "ig_media_1"


def test_build_caption_always_credits_source_and_fits_limit(tmp_path):
    item = composed(tmp_path)
    item.lipsync.narration.script.caption = "x" * 3000

    caption = build_caption(item)

    assert len(caption) <= INSTAGRAM_CAPTION_LIMIT
    assert "https://news.test/a1" in caption
    assert "Source: Energy Monitor" in caption
    assert "B-roll: Jane / Pexels" in caption
    assert "#AI #Energy" in caption


def test_live_run_uploads_publishes_and_marks_state(tmp_path):
    state_path = tmp_path / "state.json"
    ctx = StageContext(
        settings=replace(Settings(), output_dir=str(tmp_path / "out")),
        state=StateStore(state_path),
    )
    ctx.data["composed"] = [composed(tmp_path)]
    cloud, ig = FakeCloud(), FakeInstagram()

    results = run(ctx, cloud=cloud, instagram=ig)

    assert len(results) == 1
    assert results[0].media_id == "ig_media_1"
    assert results[0].cloud_url == "https://cdn.test/abc123_en_reel.mp4"
    assert cloud.uploads[0]["resource_type"] == "video"
    assert ig.created[0]["video_url"] == results[0].cloud_url
    assert "https://news.test/a1" in ig.created[0]["caption"]
    assert ig.waited == ["creation_1"]
    assert ig.published == ["creation_1"]
    assert StateStore(state_path).is_posted("abc123")


def test_dry_run_does_not_publish_or_change_state(tmp_path):
    state_path = tmp_path / "state.json"
    ctx = StageContext(
        settings=Settings(),
        state=StateStore(state_path, dry_run=True),
        dry_run=True,
    )
    ctx.data["composed"] = [composed(tmp_path)]

    results = run(ctx, cloud=FakeCloud(), instagram=FakeInstagram())

    assert results[0].media_id == "dry-run"
    assert not state_path.exists()
    assert "https://news.test/a1" in results[0].caption


def test_second_language_is_skipped_unless_post_all_languages(tmp_path):
    ctx = StageContext(settings=Settings(), state=StateStore(tmp_path / "state.json"))
    ctx.data["composed"] = [composed(tmp_path, "en"), composed(tmp_path, "hi")]
    results = run(ctx, cloud=FakeCloud(), instagram=FakeInstagram())
    assert len(results) == 1

    ctx2 = StageContext(
        settings=replace(Settings(), post_all_languages=True),
        state=StateStore(tmp_path / "state2.json"),
    )
    ctx2.data["composed"] = [composed(tmp_path, "en"), composed(tmp_path, "hi")]
    results2 = run(ctx2, cloud=FakeCloud(), instagram=FakeInstagram())
    assert len(results2) == 2