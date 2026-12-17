"""Stage 7 - stage the Reel on Cloudinary and publish it via the Instagram API."""

from __future__ import annotations

from common.cloudinary_client import CloudinaryClient, CloudinaryProtocol
from common.config import Settings
from common.context import StageContext
from common.instagram import InstagramClient, InstagramProtocol
from common.logging import get_logger
from common.models import ComposeResult, PublishResult, utcnow

log = get_logger("s07_publish")

INSTAGRAM_CAPTION_LIMIT = 2200


def build_caption(item: ComposeResult) -> str:
    """Always include the original source URL and B-roll credits."""
    script = item.lipsync.narration.script
    credit = f"Source: {script.source_name} — {script.source_url}"
    extras = list(item.broll_sources)
    hashtags = " ".join(script.hashtags)
    if hashtags:
        extras.append(hashtags)

    body = script.caption.strip()
    parts = [body, credit, *extras]
    caption = "\n\n".join(part for part in parts if part)
    if len(caption) > INSTAGRAM_CAPTION_LIMIT:
        reserved = len("\n\n".join(["", credit, *extras]))  # includes the separator before the body
        body = body[: max(0, INSTAGRAM_CAPTION_LIMIT - reserved - 4)].rstrip() + "..."
        caption = "\n\n".join(part for part in [body, credit, *extras] if part)

    if script.source_url not in caption:
        raise ValueError("Source credit missing from Instagram caption")
    return caption[:INSTAGRAM_CAPTION_LIMIT]


def run(
    ctx: StageContext,
    cloud: CloudinaryProtocol | None = None,
    instagram: InstagramProtocol | None = None,
) -> list[PublishResult]:
    settings = ctx.settings
    if not ctx.dry_run:
        cloud = cloud or CloudinaryClient(settings)
        instagram = instagram or InstagramClient(settings, ctx.http)

    results: list[PublishResult] = []
    published_articles: set[str] = set()

    for item in ctx.data.get("composed", []):
        script = item.lipsync.narration.script
        if script.article_id in published_articles and not settings.post_all_languages:
            log.info("Story %s already published today; skipping %s", script.article_id, script.language)
            continue

        caption = build_caption(item)
        stem = f"{script.article_id}_{script.language}"
        if ctx.dry_run:
            cloud_url = f"https://dry-run.invalid/reels/{stem}.mp4"
            creation_id = media_id = "dry-run"
            log.info("[dry-run] would upload %s and publish Reel for %s", item.video_path, script.article_id)
        else:
            assert cloud is not None and instagram is not None
            cloud_url = cloud.upload_file(
                item.video_path, public_id=f"{stem}_reel", folder="reels", resource_type="video"
            )
            creation_id = instagram.create_media(video_url=cloud_url, caption=caption, thumb_offset=1.0)
            instagram.wait_for_media(
                creation_id, timeout=max(60, settings.ig_media_timeout_seconds), interval=10
            )
            media_id = instagram.publish(creation_id)
            ctx.state.mark_posted(
                script.article_id,
                {
                    "article_url": script.source_url,
                    "title": script.title,
                    "language": script.language,
                    "ig_media_id": media_id,
                    "caption": caption,
                    "posted_at": utcnow().isoformat(),
                },
            )
            published_articles.add(script.article_id)

        results.append(PublishResult(item, cloud_url, creation_id, media_id, caption))

    ctx.data["published"] = results
    log.info("Stage 7 published %d Reel(s)", len(results))
    return results
