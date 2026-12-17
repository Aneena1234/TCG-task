"""Cloudinary staging uploads (also reused by the publish stage)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from common.config import Settings
from common.logging import get_logger
from common.retry import api_retry

log = get_logger("cloudinary")


class CloudinaryProtocol(Protocol):
    def upload_file(
        self, path: str | Path, *, public_id: str, folder: str, resource_type: str = "auto"
    ) -> str: ...


class CloudinaryClient:
    def __init__(self, settings: Settings):
        if not all((settings.cloudinary_cloud_name, settings.cloudinary_api_key, settings.cloudinary_api_secret)):
            raise ValueError("Cloudinary credentials missing from environment")
        import cloudinary  # lazy

        cloudinary.config(
            cloud_name=settings.cloudinary_cloud_name,
            api_key=settings.cloudinary_api_key,
            api_secret=settings.cloudinary_api_secret,
            secure=True,
        )
        self.max_retries = settings.max_retries

    @api_retry()
    def upload_file(
        self, path: str | Path, *, public_id: str, folder: str, resource_type: str = "auto"
    ) -> str:
        from cloudinary import uploader

        log.info("Uploading %s to Cloudinary folder %s", path, folder)
        result = uploader.upload(
            str(path),
            public_id=public_id,
            folder=folder,
            resource_type=resource_type,
            overwrite=True,
            invalidate=True,
        )
        url = result.get("secure_url")
        if not url:
            raise OSError(f"Cloudinary returned no secure_url for {path}")
        return url
