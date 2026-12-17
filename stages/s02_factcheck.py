"""Stage 2 - Gemini fact-checks candidate claims against the source article.

Nothing reaches the script writer unless every claim survives BOTH Gemini's
verdict and a local evidence check against the fetched article text.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from common.config import Settings
from common.context import StageContext
from common.gemini import GeminiClient, GeminiProtocol
from common.logging import get_logger
from common.models import Article, FactCheck, VerifiedClaim

log = get_logger("s02_factcheck")

SYSTEM_PROMPT = """You are a strict fact-checker for a science newsroom.
The SOURCE TEXT below is the ONLY admissible evidence. Use no outside knowledge.
Extract between 2 and 6 specific, checkable claims from the article that would matter
in a 60-second explainer. For each claim decide if it is supported by the source text.

Return ONLY a JSON object of this shape:
{"claims":[{"text":"<claim, one sentence>","verdict":"supported|unsupported",
"evidence":"<verbatim quote from SOURCE TEXT that proves or disproves it>",
"reason":"<one short sentence>}]}

Rules:
- "evidence" MUST be copied verbatim from SOURCE TEXT, never paraphrased.
- If no exact supporting quote exists, set verdict to "unsupported".
- Do not invent numbers, names, dates, percentages or institutions.
- Include at least one claim about the AI/ML method and one about the energy finding."""

USER_PROMPT = """TITLE: {title}
SOURCE URL: {url}
SOURCE NAME: {source}
SOURCE TEXT:
{text}
"""


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower().strip("\"'`“”‘’")


def evidence_is_in_source(evidence: str, source: str) -> bool:
    """Local guard: reject hallucinated or paraphrased 'evidence' quotes."""
    evidence_norm = normalise(evidence)
    if len(evidence_norm) < 15:
        return False
    source_norm = normalise(source)
    if evidence_norm in source_norm:
        return True
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", source_norm) if len(s.strip()) >= 15]
    return bool(difflib.get_close_matches(evidence_norm, sentences, n=1, cutoff=0.86))


def parse_claims(payload: dict[str, Any], source_text: str) -> list[VerifiedClaim]:
    claims: list[VerifiedClaim] = []
    for raw in payload.get("claims", []) if isinstance(payload.get("claims"), list) else []:
        if not isinstance(raw, dict):
            continue
        claim = VerifiedClaim(
            text=str(raw.get("text", "")).strip(),
            verdict=str(raw.get("verdict", "unsupported")).strip().lower(),
            evidence=str(raw.get("evidence", "")).strip(),
            reason=str(raw.get("reason", "")).strip(),
        )
        if claim.verdict == "supported" and not evidence_is_in_source(claim.evidence, source_text):
            claim.verdict = "unsupported"
            claim.reason = (claim.reason + " Evidence quote not found verbatim in source.").strip()
        claims.append(claim)
    return claims


class FactChecker:
    def __init__(self, settings: Settings, gemini: GeminiProtocol | None = None):
        self.settings = settings
        self.gemini = gemini or GeminiClient(
            api_key=settings.gemini_api_key, max_retries=settings.max_retries
        )

    def check(self, article: Article) -> FactCheck:
        if not article.text.strip():
            return FactCheck(article.id, "rejected", [], "Source article has no usable text")

        prompt = f"{SYSTEM_PROMPT}\n\n{USER_PROMPT.format(title=article.title, url=article.url, source=article.source, text=article.text[:20000])}"
        payload = self.gemini.generate_json(
            prompt, model=self.settings.gemini_model, temperature=0.0, stage="factcheck"
        )
        claims = parse_claims(payload, article.text)
        if not claims:
            return FactCheck(article.id, "rejected", [], "Gemini returned no checkable claims")

        bad = [c for c in claims if c.verdict != "supported"]
        if bad:
            reason = "; ".join(f"{c.text}: {c.reason or c.verdict}" for c in bad)
            log.warning("Article %s rejected: %s", article.id, reason[:300])
            return FactCheck(article.id, "rejected", claims, reason)

        log.info("Article %s approved with %d verified claims", article.id, len(claims))
        return FactCheck(article.id, "approved", claims)


def run(ctx: StageContext) -> list[FactCheck]:
    checker = FactChecker(ctx.settings, None if not ctx.dry_run else _DryRunGemini())
    results: list[FactCheck] = []
    approved: list[Article] = []

    for article in ctx.data.get("articles", []):
        if ctx.dry_run:
            claim = VerifiedClaim(
                text=f"The source reports: {article.title}",
                verdict="supported",
                evidence=article.text[:200] or article.title,
                reason="dry-run: mocked approval",
            )
            result = FactCheck(article.id, "approved", [claim], "dry-run")
        else:
            result = checker.check(article)
        results.append(result)
        if result.approved:
            approved.append(article)

    ctx.data["factchecks"] = {fc.article_id: fc for fc in results}
    ctx.data["verified_articles"] = approved
    log.info("Stage 2 approved %d/%d article(s)", len(approved), len(results))
    return results


class _DryRunGemini:
    """Never called: dry-run builds a mocked approval in `run`, but satisfies the protocol."""

    def generate_json(self, *args, **kwargs) -> dict[str, Any]:
        return {"claims": []}

    def generate_audio(self, *args, **kwargs) -> bytes:
        return b""
