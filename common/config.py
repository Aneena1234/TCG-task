"""Environment-driven configuration. No secrets are ever hard-coded."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

_DOTENV_LOADED: set[str] = set()
_PINNED_MUSE_COMMIT = "c7513c27150a86d8c11222a5058940269fd06196"

_DEFAULT_FEEDS = (
    "https://news.google.com/rss/search?q=AI+oil+gas+exploration&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=artificial+intelligence+energy+exploration&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=machine+learning+seismic+exploration&hl=en-US&gl=US&ceid=US:en",
)
_AI_TERMS = ("ai", "artificial intelligence", "machine learning", "deep learning", "neural network")
_ENERGY_TERMS = (
    "energy", "oil", "gas", "exploration", "seismic", "drilling", "reservoir",
    "geothermal", "mineral", "renewable", "hydrogen", "carbon capture",
)


def _env_list(env: Mapping[str, str], key: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    raw = env.get(key, "")
    if not raw.strip():
        return default
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _env_bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = env.get(key)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_dotenv(path: str | Path | None = None) -> None:
    """Load .env into os.environ once, without overriding real/CI env vars.

    The file is never printed or logged. ``DOTENV_PATH`` can point at a
    non-default file; a missing file is a no-op.
    """
    target = Path(path or os.getenv("DOTENV_PATH", ".env")).expanduser()
    try:
        resolved = str(target.resolve())
    except OSError:
        resolved = str(target)
    if resolved in _DOTENV_LOADED or not target.is_file():
        return
    _DOTENV_LOADED.add(resolved)
    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        else:
            for marker in (" #", "\t#"):
                if marker in value:
                    value = value.split(marker, 1)[0].rstrip()
                    break
        os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    # Stage 1: news discovery
    rss_feeds: tuple[str, ...] = _DEFAULT_FEEDS
    ai_terms: tuple[str, ...] = _AI_TERMS
    energy_terms: tuple[str, ...] = _ENERGY_TERMS
    require_both_terms: bool = True
    max_articles_per_run: int = 1
    max_article_age_days: int = 7

    # Stage 3: script + translations (English first)
    languages: tuple[str, ...] = ("en",)
    target_words: int = 145
    reel_duration_seconds: int = 60

    # Stage 4: TTS
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_tts_model: str = "gemini-3.8-flash-tts"
    tts_voice: str = "Kore"
    tts_voice_hi: str = ""
    tts_voice_ml: str = ""
    tts_sample_rate: int = 24_000
    word_aligner: str = "estimate"  # estimate | whisperx

    # Stage 5: MuseTalk on Kaggle
    kaggle_username: str = ""
    kaggle_key: str = ""
    kaggle_slug: str = ""  # e.g. "my-user/musetalk-reel"
    presenter_image: str = "assets/presenter.jpg"
    musetalk_repo: str = "https://github.com/TMElyralab/MuseTalk.git"
    musetalk_commit: str = _PINNED_MUSE_COMMIT
    musetalk_weights_repo: str = "TMElyralab/MuseTalk"
    musetalk_config_yaml: str = ""
    kaggle_timeout_seconds: int = 1800

    # Stage 6: B-roll + composition
    pexels_api_key: str = ""
    pexels_query: str = "oil exploration seismic survey energy"
    broll_clips: int = 2
    ffmpeg_bin: str = ""
    width: int = 1080
    height: int = 1920
    caption_font: str = "DejaVuSans-Bold.ttf"

    # Stage 7: distribution
    cloudinary_cloud_name: str = ""
    cloudinary_api_key: str = ""
    cloudinary_api_secret: str = ""
    ig_access_token: str = ""
    ig_user_id: str = ""
    ig_graph_version: str = "v21.0"
    ig_media_timeout_seconds: int = 600
    post_all_languages: bool = False

    # Shared
    max_retries: int = 3
    request_timeout_seconds: int = 20
    state_path: str = "state/posted.json"
    output_dir: str = "output"
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        if env is None:
            load_dotenv()
            env = os.environ

        def integer(key: str, default: int) -> int:
            try:
                return int(env.get(key, default))
            except (TypeError, ValueError):
                return default

        feeds = _env_list(env, "RSS_FEEDS", _DEFAULT_FEEDS)
        languages = _env_list(env, "LANGUAGES", ("en",)) or ("en",)
        return cls(
            rss_feeds=feeds,
            ai_terms=_env_list(env, "AI_TERMS", _AI_TERMS),
            energy_terms=_env_list(env, "ENERGY_TERMS", _ENERGY_TERMS),
            require_both_terms=_env_bool(env, "NEWS_REQUIRE_BOTH_TERMS", True),
            max_articles_per_run=integer("MAX_ARTICLES_PER_RUN", 1),
            max_article_age_days=integer("MAX_ARTICLE_AGE_DAYS", 7),
            languages=languages,
            target_words=integer("TARGET_WORDS", 145),
            reel_duration_seconds=integer("REEL_DURATION_SECONDS", 60),
            gemini_api_key=env.get("GEMINI_API_KEY", ""),
            gemini_model=env.get("GEMINI_MODEL", "gemini-2.5-flash"),
            gemini_tts_model=env.get("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts"),
            tts_voice=env.get("TTS_VOICE", "Kore"),
            tts_voice_hi=env.get("TTS_VOICE_HI", ""),
            tts_voice_ml=env.get("TTS_VOICE_ML", ""),
            tts_sample_rate=integer("TTS_SAMPLE_RATE", 24_000),
            word_aligner=env.get("WORD_ALIGNER", "estimate"),
            kaggle_username=env.get("KAGGLE_USERNAME", ""),
            kaggle_key=env.get("KAGGLE_KEY", ""),
            kaggle_slug=env.get("KAGGLE_SLUG", ""),
            presenter_image=env.get("PRESENTER_IMAGE", "assets/presenter.jpg"),
            musetalk_repo=env.get("MUSETALK_REPO", _DEFAULT_MUSE),
            musetalk_commit=env.get("MUSETALK_COMMIT", _PINNED_MUSE_COMMIT),
            musetalk_weights_repo=env.get("MUSETALK_WEIGHTS_REPO", "TMElyralab/MuseTalk"),
            musetalk_config_yaml=env.get("MUSETALK_CONFIG_YAML", ""),
            kaggle_timeout_seconds=integer("KAGGLE_TIMEOUT_SECONDS", 1800),
            pexels_api_key=env.get("PEXELS_API_KEY", ""),
            pexels_query=env.get("PEXELS_QUERY", "oil exploration seismic survey energy"),
            broll_clips=integer("BROLL_CLIPS", 2),
            ffmpeg_bin=env.get("FFMPEG_BIN", ""),
            width=integer("REEL_WIDTH", 1080),
            height=integer("REEL_HEIGHT", 1920),
            caption_font=env.get("CAPTION_FONT", "DejaVuSans-Bold.ttf"),
            cloudinary_cloud_name=env.get("CLOUDINARY_CLOUD_NAME", ""),
            cloudinary_api_key=env.get("CLOUDINARY_API_KEY", ""),
            cloudinary_api_secret=env.get("CLOUDINARY_API_SECRET", ""),
            ig_access_token=env.get("IG_ACCESS_TOKEN", ""),
            ig_user_id=env.get("IG_USER_ID", ""),
            ig_graph_version=env.get("IG_GRAPH_VERSION", "v21.0"),
            ig_media_timeout_seconds=integer("IG_MEDIA_TIMEOUT_SECONDS", 600),
            post_all_languages=_env_bool(env, "POST_ALL_LANGUAGES", False),
            max_retries=integer("MAX_RETRIES", 3),
            request_timeout_seconds=integer("REQUEST_TIMEOUT_SECONDS", 20),
            state_path=env.get("STATE_PATH", "state/posted.json"),
            output_dir=env.get("OUTPUT_DIR", "output"),
            log_level=env.get("LOG_LEVEL", "INFO"),
        )

    def voice_for(self, language: str) -> str:
        override = {"hi": self.tts_voice_hi, "ml": self.tts_voice_ml}.get(language, "")
        return override or self.tts_voice

    @property
    def output_path(self) -> Path:
        return Path(self.output_dir)


_DEFAULT_MUSE = "https://github.com/TMElyralab/MuseTalk.git"
