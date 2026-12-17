"""FFmpeg binary discovery and command execution helpers."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Sequence

from common.logging import get_logger

log = get_logger("ffmpeg")


def resolve_ffmpeg(configured: str = "") -> str:
    if configured:
        return configured
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        found = shutil.which("ffmpeg")
        if found:
            return found
        raise RuntimeError("FFmpeg not found: set FFMPEG_BIN or install imageio-ffmpeg") from None


def run_ffmpeg(
    args: Sequence[str],
    *,
    cwd: str | Path | None = None,
    dry_run: bool = False,
    check: bool = True,
) -> subprocess.CompletedProcess | None:
    printable = " ".join(str(a) for a in args)
    if dry_run:
        log.info("[dry-run] ffmpeg command (not executed): %s", printable)
        return None
    log.debug("Running ffmpeg: %s", printable)
    result = subprocess.run(
        [str(a) for a in args],
        cwd=str(cwd) if cwd else None,
        check=check,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        log.error("ffmpeg failed (%d): %s", result.returncode, result.stderr[-3000:])
    return result
