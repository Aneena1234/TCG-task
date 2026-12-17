"""Stage 3 - write the English script, then translate to configured languages.

The script writer only sees claims that passed stage 2. A local numbers guard
stops invented statistics from slipping into a narration or translation.
"""

from __future__ import annotations

import re
from typing import Any

from common.config import Settings
from common.context import StageContext
from common.gemini import GeminiClient, GeminiProtocol
from common.logging import get_logger
from common.models import Article, FactCheck, Script

log = get_logger("s03_script")

LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "ml": "Malayalam"}
_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s?%?\b")

SCRIPT_PROMPT = """You are the scriptwriter for a 60-second science explainer Reel.

Write a spoken narration of about {target_words} words (never fewer than {low} or more
than {high}). Structure: a punchy hook, an explanation of the AI method, the energy
finding, and a one-sentence takeaway. Conversational English. No markdown, no
timestamps, no stage directions, no citations inside the narration.

You may use ONLY these fact-checked claims. Do not add any other number, name,
date, percentage, institution or result.

VERIFIED CLAIMS:
{claims}

SOURCE TEXT (for wording only):
{source}

Return ONLY JSON:
{{"title":"<short headline>","narration":"<the spoken script>","caption":"<2-3 sentence Instagram caption>","hashtags":["<tag>", ...]}}

The caption must mention the source name and include the URL {url}."""

TRANSLATION_PROMPT = """Translate this English Reel narration into {language}.
Keep every number, name, unit and claim EXACTLY as in the original. Do not add,
remove or explain facts. Keep the same conversational tone and approximate length.

ENGLISH TITLE: {title}
ENGLISH NARRATION:
{narration}
ENGLISH CAPTION:
{caption}

Return ONLY JSON with the same keys, in {language}:
{{"title":"...","narration":"...","caption":"...","hashtags":["..."]}}

Preserve this source credit URL verbatim in the translated caption: {url}"""


def numbers_in(text: str) -> set[str]:
    return {match.strip().lower() for match in _NUMBER_RE.findall(text or "")}


def clean_narration(text: str) -> str:
    cleaned = re.sub(r"^\s*(?:#+\s*|\[[^\]]+\]\s*)", "", text or "", flags=re.MULTILINE)
    return re.sub(r"\s+", " ", cleaned).strip()


class ScriptWriter:
    def __init__(self, settings: Settings, gemini: GeminiProtocol | None = None):
        self.settings = settings
        self.gemini = gemini or GeminiClient(
            api_key=settings.gemini_api_key, max_retries=settings.max_retries
        )

    def _allowed_facts(self, factcheck: FactCheck, article: Article) -> str:
        return "\n".join(
            [article.text, *(f"{c.text} {c.evidence}" for c in factcheck.claims)]
        )

    def write(self, article: Article, factcheck: FactCheck) -> Script:
        if not factcheck.approved:
            raise ValueError(f"Refusing to script rejected article {article.id}")
        low = max(60, self.settings.target_words - 25)
        high = self.settings.target_words + 25
        claims = "\n".join(f"- {c.text} (evidence: {c.evidence})" for c in factcheck.claims)
        prompt = SCRIPT_PROMPT.format(
            target_words=self.settings.target_words,
            low=low,
            high=high,
            claims=claims,
            source=article.text[:12000],
            url=article.url,
        )
        allowed = self._allowed_facts(factcheck, article)
        last_error = ""

        for attempt in range(2):
            instruction = f"\nCORRECTION: {last_error}\n" if last_error else ""
            payload = self.gemini.generate_json(
                prompt + instruction,
                model=self.settings.gemini_model,
                temperature=0.4,
                stage="script",
            )
            script = self._build_script(payload, article, "en")
            words = len(script.narration.split())
            invented = numbers_in(script.narration) - numbers_in(allowed)
            if words < low or words > high:
                last_error = f"Narration must be {low}-{high} words; it was {words}."
                continue
            if invented:
                last_error = f"Remove unsupported numbers from narration: {sorted(invented)}."
                continue
            log.info("English script for %s: %d words", article.id, words)
            return script
        raise ValueError(f"Could not produce a compliant script for {article.id}: {last_error}")

    def translate(self, script: Script, language: str) -> Script:
        if language == "en":
            return script
        name = LANGUAGE_NAMES.get(language, language)
        prompt = TRANSLATION_PROMPT.format(
            language=name,
            title=script.title,
            narration=script.narration,
            caption=script.caption,
            url=script.source_url,
        )
        original_numbers = numbers_in(script.narration)
        last_error = ""

        for attempt in range(2):
            instruction = f"\nCORRECTION: {last_error}\n" if last_error else ""
            payload = self.gemini.generate_json(
                prompt + instruction,
                model=self.settings.gemini_model,
                temperature=0.2,
                stage=f"translate-{language}",
            )
            translated = self._build_script(payload, _article_from(script), language)
            if not translated.narration:
                last_error = "Translation is empty."
                continue
            wrong = numbers_in(translated.narration) ^ original_numbers
            if wrong:
                last_error = f"Numbers changed in translation: {sorted(wrong)}."
                continue
            log.info("Translated script %s -> %s", script.article_id, language)
            return translated
        raise ValueError(f"Could not translate {script.article_id} to {language}: {last_error}")

    def _build_script(self, payload: dict[str, Any], article: Article, language: str) -> Script:
        hashtags = payload.get("hashtags", [])
        if isinstance(hashtags, str):
            hashtags = [tag for tag in re.split(r"[,\s]+", hashtags) if tag]
        hashtags = [f"#{str(tag).lstrip('#').strip()}" for tag in hashtags if str(tag).strip()]
        return Script(
            article_id=article.id,
            language=language,
            title=str(payload.get("title", "")).strip(),
            narration=clean_narration(str(payload.get("narration", ""))),
            caption=str(payload.get("caption", "")).strip(),
            hashtags=hashtags[:8],
            source_url=article.url,
            source_name=article.source,
            claims=[],  # filled by `run` from the fact-check result
        )


def _article_from(script: Script) -> Article:
    return Article(
        id=script.article_id,
        title=script.title,
        url=script.source_url,
        source=script.source_name,
        summary="",
        text="",
        feed_name="",
    )


def _mock_script(article: Article, factcheck: FactCheck, settings: Settings) -> Script:
    claims = " ".join(c.text for c in factcheck.claims)
    narration = (
        f"Here is what today's research says. {article.title}. {claims} "
        f"The result: AI is changing how we find energy, one survey at a time."
    )
    words = narration.split()
    if len(words) > settings.target_words:
        narration = " ".join(words[: settings.target_words])
    return Script(
        article_id=article.id,
        language="en",
        title=article.title,
        narration=narration,
        caption=f"{article.title}\nSource: {article.source} — {article.url}",
        hashtags=["#AI", "#Energy", "#Exploration"],
        source_url=article.url,
        source_name=article.source,
        claims=factcheck.claims,
    )


def run(ctx: StageContext) -> dict[str, list[Script]]:
    writer = ScriptWriter(ctx.settings, None if not ctx.dry_run else _DryRunGemini())
    by_language: dict[str, list[Script]] = {lang: [] for lang in ctx.settings.languages}
    factchecks = ctx.data.get("factchecks", {})

    for article in ctx.data.get("verified_articles", []):
        factcheck = factchecks[article.id]
        if ctx.dry_run:
            english = _mock_script(article, factcheck, ctx.settings)
        else:
            english = writer.write(article, factcheck)
        english.claims = factcheck.claims

        for language in ctx.settings.languages:
            if ctx.dry_run and language != "en":
                translated = Script(
                    **{**english.__dict__, "language": language, "narration": f"[{language}] {english.narration}"}
                )
            else:
                translated = writer.translate(english, language)
            translated.claims = factcheck.claims
            by_language[language].append(translated)
            log.info("Stage 3 script ready: %s / %s", article.id, language)

    ctx.data["scripts"] = by_language
    log.info("Stage 3 produced %d script(s)", sum(len(v) for v in by_language.values()))
    return by_language


class _DryRunGemini:
    def generate_json(self, *args, **kwargs) -> dict[str, Any]:
        return {}
