"""Stage 6 - Pexels B-roll, word-timed captions and 1080x1920 FFmpeg export."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

from common.config import Settings
from common.context import StageContext
from common.ffmpeg import resolve_ffmpeg, run_ffmpeg
from common.http import HttpClientProtocol
from common.logging import get_logger
from common.models import ComposeResult, LipSyncResult
from common.pexels import PexelsClient
from common.timings import to_srt

log = get_logger("s06_compose")

FFmpegRunner = Callable[..., object]


def _font_option(font: str) -> str:
    """FFmpeg filter values escape ':' and prefer forward slashes on Windows."""
    path = Path(font)
    if not path.is_file():
        return ""
    escaped = str(path).replace("\\", "/").replace(":", "\\:")
    return f"fontfile={escaped}:"


def build_ffmpeg_command(
    settings: Settings,
    *,
    ffmpeg: str,
    head_path: str | Path,
    audio_path: str | Path,
    output_path: str | Path,
    caption_file: str,
    credit_file: str,
    duration: float,
    broll_paths: Sequence[str | Path] = (),
) -> list[str]:
    """Build a filter graph: looping B-roll background + talking head + captions + credit."""
    width, height = settings.width, settings.height
    args: list[str] = [ffmpeg, "-y"]
    filters: list[str] = []

    clips = list(broll_paths)
    if clips:
        segment = duration / len(clips)
        for index, clip in enumerate(clips):
            filters.append(
                f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},boxblur=16:2,eq=brightness=-0.14,setsar=1,"
                f"trim=duration={segment:.3f},setpts=PTS-STARTPTS[bg{index}]"
            )
            args += ["-stream_loop", "-1", "-i", str(clip)]
        filters.append(
            "".join(f"[bg{i}]" for i in range(len(clips)))
            + f"concat=n={len(clips)}:v=1:a=0[bg]"
        )
    else:
        args += ["-f", "lavfi", "-i", f"color=c=0x0a1524:s={width}x{height}:r=30:d={duration:.3f}"]
        filters.append("[0:v]setsar=1[bg]")

    head_index = len(clips) if clips else 1
    audio_index = head_index + 1
    filters += [
        f"[{head_index}:v]scale=900:-2,setsar=1,format=rgba[head]",
        f"[bg][head]overlay=(W-w)/2:170:enable='between(t,0,{duration:.3f})',format=yuv420p[base]",
        (
            f"[base]subtitles={caption_file}:force_style='FontName=DejaVu Sans,FontSize=44,"
            "PrimaryColour=&H00FFFFFF,Outline=4,Shadow=2,Alignment=2,MarginV=300'[captioned]"
        ),
        (
            f"[captioned]drawtext=textfile={credit_file}:{_font_option(settings.caption_font)}"
            "fontsize=26:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=8:x=40:y=h-90[out]"
        ),
    ]
    args += ["-i", str(head_path), "-i", str(audio_path)]
    args += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[out]",
        "-map",
        f"{audio_index}:a",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-r",
        "30",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-t",
        f"{duration:.3f}",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    return args


class Composer:
    def __init__(
        self,
        settings: Settings,
        pexels: PexelsClient | None = None,
        http: HttpClientProtocol | None = None,
        ffmpeg_runner: FFmpegRunner | None = None,
    ):
        self.settings = settings
        self.pexels = pexels
        self.http = http
        self.ffmpeg_runner = ffmpeg_runner or run_ffmpeg

    def _broll(
        self, article_id: str, destination: Path, *, dry_run: bool
    ) -> tuple[list[Path], list[str]]:
        if dry_run or self.pexels is None or self.http is None:
            return [], []
        try:
            clips = self.pexels.search(count=self.settings.broll_clips)
        except Exception as exc:
            log.warning("Pexels search failed (%s); using plain background", exc)
            return [], []
        paths: list[Path] = []
        credits: list[str] = []
        for index, clip in enumerate(clips):
            try:
                data = self.http.get_bytes(clip.url)
            except Exception as exc:
                log.warning("Could not download Pexels clip %s: %s", clip.url, exc)
                continue
            path = destination / f"{article_id}_broll_{index}.mp4"
            path.write_bytes(data)
            paths.append(path)
            credits.append(f"B-roll: {clip.photographer} / Pexels — {clip.page_url}")
        return paths, credits

    def compose(self, item: LipSyncResult, *, dry_run: bool = False) -> ComposeResult:
        settings = self.settings
        script = item.narration.script
        stem = f"{script.article_id}_{script.language}"
        work = settings.output_path / "captions"
        reels = settings.output_path / "reels"
        output_path = reels / f"{stem}.mp4"
        caption_file, credit_file = f"{stem}.srt", f"{stem}_credit.txt"

        broll_paths: list[Path] = []
        credits: list[str] = []
        if not dry_run:
            work.mkdir(parents=True, exist_ok=True)
            reels.mkdir(parents=True, exist_ok=True)
            (work / caption_file).write_text(
                to_srt(item.narration.word_timings), encoding="utf-8"
            )
            (work / credit_file).write_text(
                f"Source: {script.source_name} — {script.source_url}", encoding="utf-8"
            )
            broll_paths, credits = self._broll(script.article_id, work, dry_run=False)

        command = build_ffmpeg_command(
            settings,
            ffmpeg=resolve_ffmpeg(settings.ffmpeg_bin) if not dry_run else "ffmpeg",
            head_path=item.video_path,
            audio_path=item.narration.audio_path,
            output_path=output_path,
            caption_file=caption_file,
            credit_file=credit_file,
            duration=item.narration.duration_seconds,
            broll_paths=broll_paths,
        )
        self.ffmpeg_runner(command, cwd=work, dry_run=dry_run)
        if not dry_run and not output_path.is_file():
            raise RuntimeError(f"FFmpeg did not produce {output_path}")
        log.info("Composed reel %s (%.1fs, %d B-roll clip(s))", output_path, item.narration.duration_seconds, len(broll_paths))
        return ComposeResult(
            item,
            str(output_path),
            str(work / caption_file),
            item.narration.duration_seconds,
            credits,
        )


def run(
    ctx: StageContext,
    pexels: PexelsClient | None = None,
    ffmpeg_runner: FFmpegRunner | None = None,
    http: HttpClientProtocol | None = None,
) -> list[ComposeResult]:
    settings = ctx.settings
    http = http or ctx.http
    if not ctx.dry_run and pexels is None:
        pexels = PexelsClient(settings, http)
    composer = Composer(settings, pexels, http, ffmpeg_runner)
    results = [composer.compose(item, dry_run=ctx.dry_run) for item in ctx.data.get("lipsync", [])]
    ctx.data["composed"] = results
    log.info("Stage 6 composed %d reel(s)", len(results))
    return results
