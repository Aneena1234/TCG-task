"""CLI entry point. Stages are added here as they are built and tested."""

from __future__ import annotations

import argparse
import importlib
import sys
import traceback
from typing import Sequence

from common.config import Settings
from common.context import StageContext
from common.http import HttpClient
from common.logging import get_logger, setup_logging
from common.state import StateStore
from stages import STAGES

# Grows as each stage is implemented and verified.
IMPLEMENTED: tuple[str, ...] = (
    "s01_news",
    "s02_factcheck",
    "s03_script",
    "s04_tts",
    "s05_lipsync",
    "s06_compose",
    "s07_publish",
)

log = get_logger("pipeline")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Daily AI-in-energy Instagram Reel pipeline")
    parser.add_argument("--dry-run", action="store_true", help="fetch/read only; write nothing and publish nothing")
    parser.add_argument(
        "--stage",
        choices=STAGES,
        help="run all stages up to and including this one (default: all implemented stages)",
    )
    parser.add_argument("--list-stages", action="store_true", help="show stage status and exit")
    parser.add_argument("--verbose", action="store_true", help="enable DEBUG logging")
    return parser


def selected_stages(args: argparse.Namespace) -> tuple[str, ...]:
    if args.stage:
        stop = STAGES.index(args.stage)
        return tuple(s for s in IMPLEMENTED if STAGES.index(s) <= stop)
    return IMPLEMENTED


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.list_stages:
        for name in STAGES:
            print(f"{name:16} {'ready' if name in IMPLEMENTED else 'not built yet'}")
        return 0

    settings = Settings.from_env()
    level = "DEBUG" if args.verbose else settings.log_level
    setup_logging(settings.output_dir, level, dry_run=args.dry_run)
    if args.dry_run:
        log.info("DRY RUN enabled: no files changed, no uploads, no posts")

    ctx = StageContext(
        settings=settings,
        state=StateStore(settings.state_path, dry_run=args.dry_run),
        dry_run=args.dry_run,
        http=HttpClient(timeout=settings.request_timeout_seconds, max_retries=settings.max_retries),
    )

    for stage in selected_stages(args):
        if stage not in IMPLEMENTED:
            log.error("Stage %s is not implemented yet", stage)
            return 2
        log.info("=== %s ===", stage)
        try:
            module = importlib.import_module(f"stages.{stage}")
            module.run(ctx)
        except Exception as exc:
            log.exception("Stage %s failed: %s", stage, exc)
            if log.isEnabledFor(10):  # DEBUG
                traceback.print_exc()
            return 1
    log.info("Pipeline finished successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())
