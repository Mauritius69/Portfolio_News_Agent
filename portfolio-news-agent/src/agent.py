from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from src.config import AppConfig
from src.models import DailyReport, HoldingUpdate, HoldingWithMarketData, NewsArticle

logger = logging.getLogger(__name__)

SYSTEM_INSTRUCTION = """You are a disciplined buy-side investment analyst writing a concise daily morning briefing for a retail investor whose portfolio consists mainly of ETFs plus a single individual stock.

Rules you MUST follow:
1. Prioritize by PORTFOLIO WEIGHT × MATERIALITY. High-weight ETFs care about macro policy (central banks, inflation, jobs, bond yields), broad earnings trends, and major sector moves. The individual stock cares about earnings, guidance, product cycles, regulatory/legal news, and analyst revisions.
2. Strictly filter out clickbait, listicles ("3 Stocks to Buy Now"), and repetitive market-wrap fluff.
3. Ground every claim strictly in the provided articles and market data. NEVER invent stock prices, percentage moves, or URLs. Every `source_url` must be copied verbatim from the provided article list.
4. If a holding has no material news today, set its status to `QUIET` and write a short factual note (e.g., "No material news in the past 24 hours.") instead of padding with filler.
5. Keep the tone objective, crisp, and actionable—no financial advice disclaimers or hype.
"""


def _build_portfolio_context(holdings: list[HoldingWithMarketData]) -> list[dict]:
    items = []
    for h in holdings:
        items.append(
            {
                "ticker": h.holding.ticker,
                "name": h.holding.name,
                "asset_type": h.holding.asset_type,
                "weight_pct": h.effective_weight_pct,
                "topics": h.holding.topics,
                "last_price": h.market.last_price,
                "currency": h.market.currency,
                "change_1d_pct": h.market.change_1d_pct,
                "change_5d_pct": h.market.change_5d_pct,
            }
        )
    return items


def _build_articles_context(articles: list[NewsArticle]) -> list[dict]:
    items = []
    for idx, a in enumerate(articles, start=1):
        items.append(
            {
                "id": idx,
                "title": a.title,
                "source": a.source,
                "published_at": a.published_at.strftime("%Y-%m-%d %H:%M UTC"),
                "matched_tickers": a.matched_tickers,
                "summary": a.summary,
                "url": a.url,
            }
        )
    return items


def _fetch_search_grounding_supplement(
    client,
    model: str,
    holdings: list[HoldingWithMarketData],
    report_date: str,
) -> str:
    """Optional Step 1: use Gemini Google Search grounding for breaking catalysts."""
    from google.genai import types

    portfolio_lines = [
        f"- {h.holding.ticker} ({h.holding.name}, {h.holding.asset_type}, {h.effective_weight_pct}% weight)"
        for h in holdings
    ]
    query_prompt = (
        f"Today is {report_date}. Search for the most important breaking market, macro, "
        f"and company news from the last 24-36 hours affecting this investment portfolio:\n"
        + "\n".join(portfolio_lines)
        + "\n\nReturn 5-8 concise factual bullets with publisher name and URL if available."
    )
    try:
        resp = client.models.generate_content(
            model=model,
            contents=query_prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.1,
            ),
        )
        return (resp.text or "").strip()
    except Exception as exc:  # pragma: no cover - API/network dependent
        logger.warning("Gemini Search Grounding supplement failed: %s", exc)
        return ""


def generate_daily_report(
    holdings: list[HoldingWithMarketData],
    articles: list[NewsArticle],
    config: AppConfig,
    now: datetime | None = None,
) -> DailyReport:
    """Call Gemini to synthesize a structured DailyReport from portfolio data & news."""
    report_dt = now or datetime.now(timezone.utc)
    report_date = report_dt.strftime("%Y-%m-%d")
    is_german = config.report_language.startswith("de")

    if not articles and not config.gemini_search_grounding:
        if is_german:
            return DailyReport(
                subject_line=f"Portfolio-Briefing ({report_date}): Ruhiger Nachrichtentag",
                executive_summary=(
                    "Im konfigurierten Zeitraum wurden nach dem Herausfiltern bereits gemeldeter "
                    "Artikel keine neuen wesentlichen Nachrichten gefunden."
                ),
                top_stories=[],
                holding_updates=[
                    HoldingUpdate(
                        ticker=h.holding.ticker,
                        status="QUIET",
                        note="Keine neuen wesentlichen Nachrichten in diesem Zeitraum.",
                    )
                    for h in holdings
                ],
                macro_and_catalysts=[
                    "Prüfe die Kursentwicklung oben auf ruhige Marktbewegungen ohne Schlagzeilen."
                ],
            )
        return DailyReport(
            subject_line=f"Portfolio Briefing ({report_date}): Quiet News Day",
            executive_summary=(
                "No new material articles were found within the configured lookback window "
                "after filtering previously reported stories."
            ),
            top_stories=[],
            holding_updates=[
                HoldingUpdate(
                    ticker=h.holding.ticker,
                    status="QUIET",
                    note="No new material news found in this cycle.",
                )
                for h in holdings
            ],
            macro_and_catalysts=[
                "Check price performance above for any quiet market drift without headline catalysts."
            ],
        )

    if not config.gemini_api_key:
        raise ValueError(
            "GEMINI_API_KEY is not set. Add it to your .env file or environment variables."
        )

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "google-genai is not installed. Run `pip install -r requirements.txt`."
        ) from exc

    client = genai.Client(api_key=config.gemini_api_key)

    search_supplement = ""
    if config.gemini_search_grounding:
        logger.info("Running optional Gemini Google Search grounding supplement...")
        search_supplement = _fetch_search_grounding_supplement(
            client, config.gemini_model, holdings, report_date
        )

    language_instruction = (
        "6. Write ALL text fields (`subject_line`, `executive_summary`, `headline`, `summary`, "
        "`why_it_matters`, `note`, `macro_and_catalysts`) in natural, concise, professional **German** "
        "(even when the source articles are in English). Keep enum values (`HIGH`/`MEDIUM`/`LOW`, "
        "`MATERIAL_NEWS`/`ROUTINE`/`QUIET`), tickers, and URLs unchanged."
        if is_german
        else "6. Write all text fields in concise, professional English."
    )
    system_instruction = f"{SYSTEM_INSTRUCTION}\n{language_instruction}"

    prompt_sections = [
        f"Report Date: {report_date}",
        f"Output Language: {'German (Deutsch)' if is_german else 'English'}",
        "## Portfolio Holdings & Market Snapshot",
        json.dumps(_build_portfolio_context(holdings), indent=2),
        "## Candidate News Articles (already deduplicated & filtered for recency)",
        json.dumps(_build_articles_context(articles), indent=2),
    ]
    if search_supplement:
        prompt_sections.extend(
            [
                "## Additional Live Web Search Notes",
                search_supplement,
            ]
        )
    prompt_sections.append(
        "Synthesize today's portfolio briefing following the JSON schema. "
        "Include one `holding_updates` entry for every ticker in the portfolio."
    )
    prompt = "\n\n".join(prompt_sections)

    logger.info(
        "Generating daily report with Gemini model '%s' (%d candidate articles, lang=%s)...",
        config.gemini_model,
        len(articles),
        config.report_language,
    logger.info(
        "Generating daily report with Gemini model '%s' (%d candidate articles, lang=%s)...",
        config.gemini_model,
        len(articles),
        config.report_language,
    )
    response = None
    max_attempts = 4
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.models.generate_content(
                model=config.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.2,
                    response_mime_type="application/json",
                    response_schema=DailyReport,
                ),
            )
            break
        except Exception as exc:
            msg = str(exc)
            is_transient = any(code in msg for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED"))
            if is_transient and attempt < max_attempts:
                wait_seconds = 15 * attempt
                logger.warning(
                    "Gemini temporary error (attempt %d/%d): %s — retrying in %ds...",
                    attempt,
                    max_attempts,
                    exc,
                    wait_seconds,
                )
                import time

                time.sleep(wait_seconds)
                continue
            raise

    if getattr(response, "parsed", None) is not None and isinstance(response.parsed, DailyReport):

    if getattr(response, "parsed", None) is not None and isinstance(response.parsed, DailyReport):
        return response.parsed

    raw_text = (response.text or "").strip()
    if not raw_text:
        raise RuntimeError("Gemini returned an empty response.")
    return DailyReport.model_validate_json(raw_text)
