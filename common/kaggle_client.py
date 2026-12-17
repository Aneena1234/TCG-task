"""Kaggle Kernels API adapter for the MuseTalk GPU job."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Protocol

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from common.config import Settings
from common.logging import get_logger

log = get_logger("kaggle")


class KaggleProtocol(Protocol):
    def push(self, slug: str, source: str, *, gpu: bool = True) -> None: ...

    def poll(self, slug: str, *, timeout: int) -> None: ...

    def download_output(self, slug: str, destination: Path) -> Path: ...


class KaggleClient:
    def __init__(self, settings: Settings):
        if not settings.kaggle_username or not settings.kaggle_key:
            raise ValueError("KAGGLE_USERNAME and KAGGLE_KEY are required for live MuseTalk jobs")
        import kaggle  # lazy

        os.environ["KAGGLE_USERNAME"] = settings.kaggle_username
        os.environ["KAGGLE_KEY"] = settings.kaggle_key
        self.api = kaggle.api
        self.max_retries = settings.max_retries

    def _call(self, label: str, fn, *args, **kwargs) -> Any:
        policy = retry(
            retry=retry_if_exception_type(Exception),
            stop=stop_after_attempt(max(1, self.max_retries)),
            wait=wait_exponential(multiplier=3, max=45),
            reraise=True,
        )
        return policy(fn)(*args, **kwargs)

    def push(self, slug: str, source: str, *, gpu: bool = True) -> None:
        if "/" not in slug:
            raise ValueError("Kaggle slug must be 'owner/kernel-slug'")
        workdir = Path(tempfile.mkdtemp(prefix="kaggle-musetalk-"))
        try:
            metadata = {
                "id": slug,
                "title": slug.split("/")[-1].replace("-", " "),
                "language": "python",
                "kernel_type": "script",
                "is_private": True,
                "enable_gpu": gpu,
                "enable_internet": True,
                "keywords": "musetalk lipsync ai energy reel",
                "dataset_sources": [],
                "kernel_sources": [],
                "competition_sources": [],
            }
            (workdir / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
            (workdir / "run_musetalk.py").write_text(source, encoding="utf-8")
            log.info("Pushing Kaggle kernel %s (gpu=%s)", slug, gpu)
            self._call("push", self.api.kernels_push, str(workdir))
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def poll(self, slug: str, *, timeout: int) -> None:
        log.info("Waiting for Kaggle kernel %s (timeout=%ss)", slug, timeout)
        self._call("poll", self.api.kernels_poll, slug, timeout=timeout)

    def download_output(self, slug: str, destination: Path) -> Path:
        destination.mkdir(parents=True, exist_ok=True)
        log.info("Downloading Kaggle output for %s into %s", slug, destination)
        self._call("output", self.api.kernels_output, slug, path=str(destination), force=True)
        videos = sorted(destination.rglob("*.mp4"))
        if not videos:
            raise FileNotFoundError(f"No .mp4 output found in Kaggle output for {slug}")
        return videos[0]
