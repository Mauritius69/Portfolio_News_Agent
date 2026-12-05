from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional when env vars are set directly
    load_dotenv = None


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def default_lookback_hours(now: datetime | None = None) -> int:
    """Use a 72h lookback on Mondays to cover weekend news; 36h otherwise."""
    current = now or datetime.now(timezone.utc)
    return 72 if current.weekday() == 0 else 36


@dataclass
class AppConfig:
    gemini_api_key: str
    gemini_model: str
    gemini_search_grounding: bool
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    email_from: str
    email_to: list[str]
    portfolio_csv: Path
    state_file: Path
    output_dir: Path
    lookback_hours: int
    max_articles_per_holding: int
    state_retention_days: int
    news_hl: str
    news_gl: str
    news_ceid: str
    report_language: str = "en"

    @classmethod
    def from_env(
        cls,
        *,
        portfolio_override: str | None = None,
        lookback_override: int | None = None,
        search_grounding_override: bool | None = None,
    ) -> "AppConfig":
        if load_dotenv is not None:
            load_dotenv()

        raw_lookback = os.getenv("LOOKBACK_HOURS", "").strip()
        if lookback_override is not None:
            lookback_hours = lookback_override
        elif raw_lookback:
            lookback_hours = int(raw_lookback)
        else:
            lookback_hours = default_lookback_hours()

        raw_recipients = os.getenv("EMAIL_TO", "")
        email_to = [addr.strip() for addr in raw_recipients.split(",") if addr.strip()]

        search_grounding = (
            search_grounding_override
            if search_grounding_override is not None
            else _parse_bool(os.getenv("GEMINI_SEARCH_GROUNDING"), default=False)
        )

        return cls(
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip(),
            gemini_search_grounding=search_grounding,
            smtp_host=os.getenv("SMTP_HOST", "smtp.gmail.com").strip(),
            smtp_port=int(os.getenv("SMTP_PORT", "587")),
            smtp_username=os.getenv("SMTP_USERNAME", "").strip(),
            smtp_password=os.getenv("SMTP_PASSWORD", "").strip(),
            email_from=os.getenv("EMAIL_FROM", os.getenv("SMTP_USERNAME", "")).strip(),
            email_to=email_to,
            portfolio_csv=Path(portfolio_override or os.getenv("PORTFOLIO_CSV", "portfolio.csv")),
            state_file=Path(os.getenv("STATE_FILE", "state.json")),
            output_dir=Path(os.getenv("OUTPUT_DIR", "output")),
            lookback_hours=lookback_hours,
            max_articles_per_holding=int(os.getenv("MAX_ARTICLES_PER_HOLDING", "8")),
            state_retention_days=int(os.getenv("STATE_RETENTION_DAYS", "7")),
            news_hl=os.getenv("NEWS_HL", "en-US").strip(),
            news_gl=os.getenv("NEWS_GL", "US").strip(),
            news_ceid=os.getenv("NEWS_CEID", "US:en").strip(),
            report_language=os.getenv("REPORT_LANGUAGE", "en").strip().lower(),
        )
