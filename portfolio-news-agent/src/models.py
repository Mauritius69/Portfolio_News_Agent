from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Holding(BaseModel):
    """A single portfolio holding parsed from portfolio.csv."""

    ticker: str
    name: str
    asset_type: Literal["ETF", "STOCK"] = "ETF"
    weight_pct: float | None = None
    shares: float | None = None
    topics: list[str] = Field(default_factory=list)


class PriceSnapshot(BaseModel):
    """Latest price and short-term return metrics for a holding."""

    ticker: str
    last_price: float | None = None
    change_1d_pct: float | None = None
    change_5d_pct: float | None = None
    currency: str = "USD"
    error: str | None = None


class HoldingWithMarketData(BaseModel):
    """Combined holding metadata, effective portfolio weight, and market snapshot."""

    holding: Holding
    effective_weight_pct: float
    market: PriceSnapshot


class NewsArticle(BaseModel):
    """A single candidate news item gathered from Yahoo Finance or Google News RSS."""

    title: str
    url: str
    source: str
    published_at: datetime
    origin: Literal["yfinance", "google_news"]
    matched_tickers: list[str] = Field(default_factory=list)
    summary: str = ""


class TopStory(BaseModel):
    """A high-signal news item ranked by impact on the user's portfolio."""

    headline: str = Field(description="Concise, factual headline.")
    impact_level: Literal["HIGH", "MEDIUM", "LOW"] = Field(
        description="Materiality to this specific portfolio."
    )
    affected_tickers: list[str] = Field(
        description="Portfolio tickers affected by this story."
    )
    summary: str = Field(
        description="1-2 sentence factual summary grounded in the provided article(s)."
    )
    why_it_matters: str = Field(
        description="1 sentence explaining why this matters given the portfolio's holdings and weights."
    )
    source_name: str = Field(description="Publisher name from the provided article.")
    source_url: str = Field(
        description="Exact URL copied verbatim from one of the provided articles."
    )
    published_at: str = Field(
        description="Publication date/time string from the provided article."
    )


class HoldingUpdate(BaseModel):
    """Concise per-holding briefing."""

    ticker: str = Field(description="Portfolio ticker symbol.")
    status: Literal["MATERIAL_NEWS", "ROUTINE", "QUIET"] = Field(
        description="Whether there was meaningful news for this holding."
    )
    note: str = Field(
        description="1-2 concise sentences summarizing key developments or confirming no material news."
    )


class DailyReport(BaseModel):
    """Structured output schema returned by Gemini."""

    subject_line: str = Field(
        description="Short email subject line (max 75 chars) highlighting today's top portfolio theme."
    )
    executive_summary: str = Field(
        description="2-3 sentences summarizing the most important takeaways for this portfolio today."
    )
    top_stories: list[TopStory] = Field(
        default_factory=list,
        description="3-6 highest-impact news stories ranked by portfolio weight and materiality.",
    )
    holding_updates: list[HoldingUpdate] = Field(
        default_factory=list,
        description="One concise update per holding in the portfolio.",
    )
    macro_and_catalysts: list[str] = Field(
        default_factory=list,
        description="2-4 concise bullet points on broader macro themes or upcoming catalysts relevant to the ETFs/stock.",
    )
