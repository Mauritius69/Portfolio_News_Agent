from __future__ import annotations

import email.utils
import logging
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

from src.config import AppConfig
from src.models import Holding, NewsArticle, PriceSnapshot

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (compatible; PortfolioNewsAgent/1.0; +https://github.com/portfolio-news-agent)"
)


def _parse_datetime(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return datetime.fromtimestamp(raw, tz=timezone.utc)
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            dt = email.utils.parsedate_to_datetime(text)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except (TypeError, ValueError):
            pass
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            return None
    return None


def parse_yfinance_news_item(item: dict[str, Any], ticker: str) -> NewsArticle | None:
    """Parse both legacy and v0.2.50+ nested yfinance news item schemas."""
    content = item.get("content") if isinstance(item.get("content"), dict) else None
    if content is not None:
        title = (content.get("title") or "").strip()
        summary = (content.get("summary") or content.get("description") or "").strip()
        provider = content.get("provider") or {}
        source = (provider.get("displayName") or "Yahoo Finance").strip()
        canonical = content.get("canonicalUrl") or content.get("clickThroughUrl") or {}
        url = (canonical.get("url") or "").strip()
        published_at = _parse_datetime(content.get("pubDate") or content.get("displayTime"))
    else:
        title = (item.get("title") or "").strip()
        summary = (item.get("summary") or "").strip()
        source = (item.get("publisher") or "Yahoo Finance").strip()
        url = (item.get("link") or "").strip()
        published_at = _parse_datetime(item.get("providerPublishTime"))

    if not title or not url or published_at is None:
        return None

    return NewsArticle(
        title=title,
        url=url,
        source=source,
        published_at=published_at,
        origin="yfinance",
        matched_tickers=[ticker],
        summary=summary[:400],
    )


def parse_google_news_rss(xml_bytes: bytes, ticker: str, limit: int = 8) -> list[NewsArticle]:
    """Parse Google News RSS XML bytes into NewsArticle objects."""
    articles: list[NewsArticle] = []
    root = ET.fromstring(xml_bytes)
    channel = root.find("channel")
    if channel is None:
        return articles

    for item in channel.findall("item"):
        if len(articles) >= limit:
            break
        raw_title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date = _parse_datetime(item.findtext("pubDate"))
        source_el = item.find("source")
        source = (source_el.text or "").strip() if source_el is not None and source_el.text else ""

        # Google News titles typically end with " - Publisher Name"
        title = raw_title
        if " - " in raw_title:
            head, tail = raw_title.rsplit(" - ", 1)
            if not source:
                source = tail.strip()
            if tail.strip() == source:
                title = head.strip()

        if not title or not link or pub_date is None:
            continue

        articles.append(
            NewsArticle(
                title=title,
                url=link,
                source=source or "Google News",
                published_at=pub_date,
                origin="google_news",
                matched_tickers=[ticker],
            )
        )

    return articles


def build_google_news_queries(holding: Holding) -> list[str]:
    """Build targeted search queries tailored to stocks vs. ETFs."""
    queries: list[str] = []

    if holding.asset_type == "STOCK":
        base_ticker = holding.ticker.split(".")[0]
        queries.append(f'"{holding.name}" OR "{base_ticker}" stock')
        if holding.topics:
            topic_expr = " OR ".join(f'"{t}"' for t in holding.topics[:3])
            queries.append(f'"{base_ticker}" ({topic_expr})')
    else:
        # ETFs often have sparse ticker-only news; combine ETF name with macro/sector topics.
        if holding.topics:
            chunk = " OR ".join(f'"{t}"' for t in holding.topics[:3])
            queries.append(chunk)
            if len(holding.topics) > 3:
                second_chunk = " OR ".join(f'"{t}"' for t in holding.topics[3:6])
                queries.append(second_chunk)
        else:
            queries.append(f'"{holding.name}" OR "{holding.ticker}" ETF')

    return queries


def fetch_google_news_for_holding(
    holding: Holding,
    config: AppConfig,
    timeout: int = 12,
) -> list[NewsArticle]:
    """Fetch recent news via Google News RSS for a holding's ticker/topics."""
    days = max(1, (config.lookback_hours + 23) // 24)
    collected: list[NewsArticle] = []

    for query in build_google_news_queries(holding):
        full_query = f"{query} when:{days}d"
        params = urllib.parse.urlencode(
            {
                "q": full_query,
                "hl": config.news_hl,
                "gl": config.news_gl,
                "ceid": config.news_ceid,
            }
        )
        url = f"https://news.google.com/rss/search?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                xml_bytes = resp.read()
            collected.extend(
                parse_google_news_rss(
                    xml_bytes,
                    ticker=holding.ticker,
                    limit=config.max_articles_per_holding,
                )
            )
        except Exception as exc:  # pragma: no cover - network dependent
            logger.warning("Google News RSS failed for %s (%s): %s", holding.ticker, query, exc)

    return collected


def fetch_yfinance_snapshot_and_news(
    holding: Holding,
    max_articles: int = 8,
) -> tuple[PriceSnapshot, list[NewsArticle]]:
    """Fetch price performance and Yahoo Finance news for a single ticker."""
    try:
        import yfinance as yf
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "yfinance is not installed. Run `pip install -r requirements.txt`."
        ) from exc

    snapshot = PriceSnapshot(ticker=holding.ticker)
    articles: list[NewsArticle] = []

    try:
        ticker_obj = yf.Ticker(holding.ticker)
        hist = ticker_obj.history(period="10d", auto_adjust=True)
        if hist is not None and not hist.empty and "Close" in hist:
            closes = hist["Close"].dropna()
            if len(closes) >= 1:
                last_close = float(closes.iloc[-1])
                snapshot.last_price = round(last_close, 2)
                if len(closes) >= 2 and float(closes.iloc[-2]) != 0:
                    prev_close = float(closes.iloc[-2])
                    snapshot.change_1d_pct = round((last_close - prev_close) / prev_close * 100.0, 2)
                if len(closes) >= 6 and float(closes.iloc[-6]) != 0:
                    five_day_close = float(closes.iloc[-6])
                    snapshot.change_5d_pct = round(
                        (last_close - five_day_close) / five_day_close * 100.0, 2
                    )
                elif len(closes) >= 2 and float(closes.iloc[0]) != 0:
                    first_close = float(closes.iloc[0])
                    snapshot.change_5d_pct = round(
                        (last_close - first_close) / first_close * 100.0, 2
                    )

        try:
            fast_info = ticker_obj.fast_info
            currency = fast_info.get("currency") if hasattr(fast_info, "get") else getattr(fast_info, "currency", None)
            if currency:
                snapshot.currency = str(currency)
        except Exception:
            pass

        raw_news = ticker_obj.news or []
        for item in raw_news[:max_articles]:
            parsed = parse_yfinance_news_item(item, ticker=holding.ticker)
            if parsed is not None:
                articles.append(parsed)
    except Exception as exc:  # pragma: no cover - network dependent
        logger.warning("yfinance fetch failed for %s: %s", holding.ticker, exc)
        snapshot.error = str(exc)

    return snapshot, articles


def fetch_fx_rates(currencies: set[str], base_currency: str = "EUR") -> dict[str, float]:
    """Fetch spot FX multipliers converting each currency into `base_currency`."""
    base = base_currency.upper()
    rates: dict[str, float] = {base: 1.0}
    others = {c.upper() for c in currencies if c and c.upper() != base}
    if not others:
        return rates

    try:
        import yfinance as yf
    except ImportError:  # pragma: no cover
        return rates

    for ccy in others:
        pair = f"{ccy}{base}=X"
        try:
            hist = yf.Ticker(pair).history(period="5d")
            if hist is not None and not hist.empty and "Close" in hist:
                closes = hist["Close"].dropna()
                if len(closes) >= 1 and float(closes.iloc[-1]) > 0:
                    rates[ccy] = float(closes.iloc[-1])
                    continue
        except Exception as exc:  # pragma: no cover - network dependent
            logger.warning("FX rate fetch failed for %s: %s", pair, exc)
        rates[ccy] = 1.0

    return rates


def fetch_all_market_data(
    holdings: list[Holding],
    config: AppConfig,
) -> tuple[dict[str, PriceSnapshot], list[NewsArticle]]:
    """Fetch price snapshots and candidate news articles for all portfolio holdings."""
    snapshots: dict[str, PriceSnapshot] = {}
    all_articles: list[NewsArticle] = []

    for holding in holdings:
        logger.info("Fetching market data & news for %s (%s)...", holding.ticker, holding.asset_type)
        snap, yf_articles = fetch_yfinance_snapshot_and_news(
            holding,
            max_articles=config.max_articles_per_holding,
        )
        snapshots[holding.ticker] = snap
        all_articles.extend(yf_articles)

        rss_articles = fetch_google_news_for_holding(holding, config)
        all_articles.extend(rss_articles)

    return snapshots, all_articles
