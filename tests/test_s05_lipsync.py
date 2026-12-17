"""Stage 5 tests: generated notebook, GPU metadata, output retrieval, dry-run."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from common.config import Settings
from common.context import StageContext
from common.models import Narration, WordTiming
from common.state import StateStore
from stages.s05_lipsync import (
    DEFAULT_CONFIG_YAML,
    build_notebook,
    kernel_slug,
    render_musetalk_config,
    run,
    validate_inference_config,
    validate_notebook,
)

SCRIPT_KWARGS = dict(
    article_id="abc123",
    language="en",
    title="AI maps reservoirs",
    narration="AI mapped three reservoirs.",
    caption="Source: Energy Monitor — https://news.test/a1",
    hashtags=["#AI"],
    source_url="https://news.test/a1",
    source_name="Energy Monitor",
    claims=[],
)


def narration() -> Narration:
    from common.models import Script

    return Narration(
        script=Script(**SCRIPT_KWARGS),
        audio_path="/fake/audio.wav",
        duration_seconds=12.0,
        voice="Kore",
        model="gemini-tts",
        word_timings=[WordTiming("AI", 0.0, 1.0)],
    )


class FakeCloud:
    def __init__(self):
        self.uploads: list[dict] = []

    def upload_file(self, path, *, public_id, folder, resource_type="auto"):
        self.uploads.append({"path": str(path), "public_id": public_id, "folder": folder, "resource_type": resource_type})
        return f"https://cdn.test/{public_id}"


class FakeKaggle:
    def __init__(self):
        self.pushes: list[tuple[str, str, bool]] = []
        self.polls: list[tuple[str, int]] = []
        self.downloads: list[str] = []

    def push(self, slug, source, *, gpu=True):
        self.pushes.append((slug, source, gpu))

    def poll(self, slug, *, timeout):
        self.polls.append((slug, timeout))

    def download_output(self, slug, destination):
        self.downloads.append(slug)
        destination.mkdir(parents=True, exist_ok=True)
        result = destination / "raw_musetalk.mp4"
        result.write_bytes(b"fake mp4")
        return result


def settings_for(tmp_path: Path) -> Settings:
    presenter = tmp_path / "presenter.jpg"
    presenter.write_bytes(b"presenter")
    return replace(
        Settings(),
        kaggle_slug="tester/musetalk-reel",
        presenter_image=str(presenter),
        output_dir=str(tmp_path / "out"),
    )


def test_kernel_slug_is_sanitised_and_bounded():
    slug = kernel_slug("Tester/My_Reel", "abc123", "hi")
    assert slug.startswith("tester-my-reel-abc123-hi")
    assert len(slug) <= 96
    assert slug == slug.lower()


def test_generated_notebook_has_inputs_weights_and_inference(tmp_path):
    source = build_notebook(
        settings_for(tmp_path),
        presenter_url="https://cdn.test/presenter",
        audio_url="https://cdn.test/audio",
        output_name="abc123_en_lipsync",
    )
    assert '"git", "clone", REPO_URL' in source
    assert '"-m", "scripts.inference"' in source
    assert '"--version", "v15"' in source
    assert 'PRESENTER_URL = "https://cdn.test/presenter"' in source
    assert 'AUDIO_URL = "https://cdn.test/audio"' in source
    assert "hf_hub_download" in source
    assert "mmpose==1.1.0" in source
    assert "OUTPUT_NAME}.mp4" in source
    assert "enable_gpu" not in source  # GPU flag lives in kernel metadata, not the script
    assert "$" not in source  # Template placeholders were all substituted


def test_default_commit_is_pinned_and_config_matches_upstream_schema(tmp_path):
    settings = settings_for(tmp_path)
    assert settings.musetalk_commit == "c7513c27150a86d8c11222a5058940269fd06196"
    assert "video_path" in DEFAULT_CONFIG_YAML
    assert "audio_path" in DEFAULT_CONFIG_YAML
    assert "result_name" in DEFAULT_CONFIG_YAML
    config = render_musetalk_config(settings, "abc123_en_lipsync")
    parsed = validate_inference_config(config, "abc123_en_lipsync")
    assert set(parsed) == {"task_0"}
    assert parsed["task_0"]["video_path"] == "/kaggle/working/input/presenter.jpg"
    assert parsed["task_0"]["audio_path"] == "/kaggle/working/input/audio.wav"
    assert parsed["task_0"]["result_name"] == "abc123_en_lipsync.mp4"
    validate_notebook(
        build_notebook(
            settings,
            presenter_url="https://cdn.test/presenter",
            audio_url="https://cdn.test/audio",
            output_name="abc123_en_lipsync",
        )
    )


def test_invalid_inference_config_is_rejected(tmp_path):
    settings = replace(settings_for(tmp_path), musetalk_config_yaml="legacy:\n  image_path: x\n")
    with pytest.raises(ValueError, match="video_path and audio_path"):
        render_and_validate(settings, "abc123_en_lipsync")


def render_and_validate(settings: Settings, output_name: str) -> None:
    from stages.s05_lipsync import render_musetalk_config

    validate_inference_config(render_musetalk_config(settings, output_name), output_name)


def test_live_run_uploads_inputs_pushes_gpu_job_and_saves_video(tmp_path):
    settings = settings_for(tmp_path)
    ctx = StageContext(settings=settings, state=StateStore(tmp_path / "state.json"))
    ctx.data["narrations"] = {"en": [narration()]}
    cloud, kaggle = FakeCloud(), FakeKaggle()

    results = run(ctx, cloud=cloud, kaggle=kaggle)

    assert len(results) == 1
    assert Path(results[0].video_path).is_file()
    assert results[0].backend == "musetalk"
    assert results[0].kernel_slug == kernel_slug(settings.kaggle_slug, "abc123", "en")
    assert [u["resource_type"] for u in cloud.uploads] == ["image", "video"]
    assert kaggle.pushes[0][2] is True
    assert "https://cdn.test/abc123_en_audio" in kaggle.pushes[0][1]
    assert kaggle.polls[0][1] == settings.kaggle_timeout_seconds
    assert ctx.data["lipsync"] == results


def test_dry_run_generates_no_files_and_calls_no_api(tmp_path):
    settings = settings_for(tmp_path)
    ctx = StageContext(settings=settings, state=StateStore(tmp_path / "state.json"), dry_run=True)
    ctx.data["narrations"] = {"en": [narration()]}

    results = run(ctx)

    assert results[0].video_path.endswith("abc123_en_lipsync.mp4")
    assert not (tmp_path / "out").exists()
