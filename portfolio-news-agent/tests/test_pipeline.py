from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.agent import generate_daily_report
from src.config import AppConfig, default_lookback_hours
from src.market_data import (
    build_google_news_queries,
    parse_google_news_rss,
    parse_yfinance_news_item,
)
from src.models import (
    DailyReport,
    Holding,
    HoldingUpdate,
    NewsArticle,
    PriceSnapshot,
    TopStory,
)
from src.portfolio import combine_with_weights, load_portfolio
from src.renderer import render_html_email, render_plain_text_email
from src.state import (
    article_fingerprint,
    canonicalize_url,
    filter_and_deduplicate_articles,
    load_seen_state,
    save_seen_state,
)


class PortfolioLoaderTests(unittest.TestCase):
    def test_load_portfolio_csv(self) -> None:
        csv_path = Path(__file__).resolve().parent.parent / "portfolio.csv"
        holdings = load_portfolio(csv_path)
        by_ticker = {h.ticker: h for h in holdings}
        self.assertEqual(
            set(by_ticker.keys()),
            {"LYPS.DE", "IUSQ.DE", "EUNL.DE", "IUSN.DE", "AAPL"},
        )
        self.assertAlmostEqual(by_ticker["LYPS.DE"].shares or 0.0, 29.42409)
        self.assertAlmostEqual(by_ticker["IUSQ.DE"].shares or 0.0, 19.21562)
        self.assertAlmostEqual(by_ticker["EUNL.DE"].shares or 0.0, 16.00939)
        self.assertAlmostEqual(by_ticker["IUSN.DE"].shares or 0.0, 75.45927)
        self.assertAlmostEqual(by_ticker["AAPL"].shares or 0.0, 1.0)
        self.assertEqual(by_ticker["AAPL"].asset_type, "STOCK")
        self.assertEqual(by_ticker["LYPS.DE"].asset_type, "ETF")

    def test_combine_weights_from_shares_with_mixed_currencies(self) -> None:
        holdings = [
            Holding(ticker="EUNL.DE", name="MSCI World", asset_type="ETF", shares=10),
            Holding(ticker="AAPL", name="Apple", asset_type="STOCK", shares=10),
        ]
        snapshots = {
            "EUNL.DE": PriceSnapshot(ticker="EUNL.DE", last_price=100.0, currency="EUR"),
            "AAPL": PriceSnapshot(ticker="AAPL", last_price=100.0, currency="USD"),
        }
        # EUR position = 1000 EUR, USD position = 1000 USD * 0.5 = 500 EUR => 66.67% / 33.33%
        combined = combine_with_weights(holdings, snapshots, fx_rates={"EUR": 1.0, "USD": 0.5})
        self.assertEqual(combined[0].holding.ticker, "EUNL.DE")
        self.assertAlmostEqual(combined[0].effective_weight_pct, 66.67)
        self.assertAlmostEqual(combined[1].effective_weight_pct, 33.33)


class NewsParsingTests(unittest.TestCase):
    def test_parse_yfinance_legacy_and_nested_formats(self) -> None:
        legacy = {
            "title": "Fed signals steady path on rates",
            "publisher": "Reuters",
            "link": "https://example.com/fed",
            "providerPublishTime": 1764500000,
        }
        nested = {
            "content": {
                "title": "Apple unveils new services bundle",
                "summary": "Services revenue climbs.",
                "provider": {"displayName": "Bloomberg"},
                "canonicalUrl": {"url": "https://example.com/aapl"},
                "pubDate": "2026-12-01T12:00:00Z",
            }
        }
        art1 = parse_yfinance_news_item(legacy, "VOO")
        art2 = parse_yfinance_news_item(nested, "AAPL")
        self.assertIsNotNone(art1)
        self.assertIsNotNone(art2)
        assert art1 and art2
        self.assertEqual(art1.source, "Reuters")
        self.assertEqual(art2.source, "Bloomberg")
        self.assertEqual(art2.url, "https://example.com/aapl")

    def test_parse_google_news_rss(self) -> None:
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0">
          <channel>
            <item>
              <title>S&amp;P 500 hits record close after inflation report - Financial Times</title>
              <link>https://news.google.com/rss/articles/abc123</link>
              <pubDate>Tue, 01 Dec 2026 13:00:00 GMT</pubDate>
              <source url="https://ft.com">Financial Times</source>
            </item>
          </channel>
        </rss>
        """
        items = parse_google_news_rss(xml, ticker="VOO", limit=5)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "S&P 500 hits record close after inflation report")
        self.assertEqual(items[0].source, "Financial Times")
        self.assertEqual(items[0].matched_tickers, ["VOO"])

    def test_etf_and_stock_queries(self) -> None:
        etf = Holding(
            ticker="VWCE.DE",
            name="Vanguard FTSE All-World",
            asset_type="ETF",
            topics=["global equities", "European stocks", "Federal Reserve"],
        )
        stock = Holding(ticker="AAPL", name="Apple Inc.", asset_type="STOCK", topics=["iPhone"])
        etf_queries = build_google_news_queries(etf)
        stock_queries = build_google_news_queries(stock)
        self.assertTrue(any("global equities" in q for q in etf_queries))
        self.assertTrue(any('"AAPL" stock' in q for q in stock_queries))


class DeduplicationAndStateTests(unittest.TestCase):
    def test_filter_deduplicate_and_state_persistence(self) -> None:
        now = datetime(2026, 12, 1, 14, 0, tzinfo=timezone.utc)
        articles = [
            NewsArticle(
                title="Federal Reserve signals pause in rate hikes amid cooling inflation",
                url="https://example.com/fed?utm_source=rss",
                source="Reuters",
                published_at=now - timedelta(hours=2),
                origin="google_news",
                matched_tickers=["VOO"],
            ),
            # Near-duplicate syndicated headline matching another ETF
            NewsArticle(
                title="Federal Reserve signals pause in rate hikes amid cooling inflation data",
                url="https://other-outlet.com/fed-story",
                source="MarketWatch",
                published_at=now - timedelta(hours=3),
                origin="yfinance",
                matched_tickers=["QQQ"],
            ),
            # Stale article outside 36h window
            NewsArticle(
                title="Old news from last week",
                url="https://example.com/old",
                source="CNBC",
                published_at=now - timedelta(hours=60),
                origin="google_news",
                matched_tickers=["AAPL"],
            ),
        ]

        filtered = filter_and_deduplicate_articles(
            articles,
            lookback_hours=36,
            seen_fingerprints={},
            now=now,
        )
        self.assertEqual(len(filtered), 1)
        self.assertEqual(set(filtered[0].matched_tickers), {"VOO", "QQQ"})
        self.assertEqual(canonicalize_url("https://example.com/fed?utm_source=rss"), "https://example.com/fed")

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            save_seen_state(state_path, {}, filtered, now=now)
            loaded = load_seen_state(state_path, retention_days=7, now=now + timedelta(days=1))
            self.assertIn(article_fingerprint(filtered[0]), loaded)

            # Should be filtered out on next day's run
            next_run = filter_and_deduplicate_articles(
                articles,
                lookback_hours=36,
                seen_fingerprints=loaded,
                now=now + timedelta(hours=1),
            )
            self.assertEqual(len(next_run), 0)

    def test_monday_lookback_extends_to_72h(self) -> None:
        monday = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        tuesday = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(default_lookback_hours(monday), 72)
        self.assertEqual(default_lookback_hours(tuesday), 36)


class RendererAndQuietAgentTests(unittest.TestCase):
    def test_render_html_and_text_escape_unsafe_content(self) -> None:
        holdings = combine_with_weights(
            [Holding(ticker="VOO", name="Vanguard <S&P>", asset_type="ETF", weight_pct=100)],
            {"VOO": PriceSnapshot(ticker="VOO", last_price=500.0, change_1d_pct=0.75, change_5d_pct=-0.2)},
        )
        report = DailyReport(
            subject_line="Daily Test <Report>",
            executive_summary="Markets rose modestly.",
            top_stories=[
                TopStory(
                    headline="CPI cools <script>alert(1)</script>",
                    impact_level="HIGH",
                    affected_tickers=["VOO"],
                    summary="Core CPI came in below forecast.",
                    why_it_matters="Supports broad equity multiples.",
                    source_name="Reuters",
                    source_url="javascript:alert(1)",
                    published_at="2026-12-01 12:00 UTC",
                )
            ],
            holding_updates=[HoldingUpdate(ticker="VOO", status="MATERIAL_NEWS", note="Up on CPI.")],
            macro_and_catalysts=["FOMC meeting next week."],
        )
        html_out = render_html_email(report, holdings, articles_scanned=10)
        text_out = render_plain_text_email(report, holdings, articles_scanned=10)

        self.assertNotIn("<script>", html_out)
        self.assertNotIn("javascript:alert(1)", html_out)
        self.assertIn("Vanguard &lt;S&amp;P&gt;", html_out)
        self.assertIn("DAILY PORTFOLIO BRIEFING", text_out)

    def test_render_german_email(self) -> None:
        holdings = combine_with_weights(
            [Holding(ticker="EUNL.DE", name="iShares Core MSCI World", asset_type="ETF", weight_pct=100)],
            {"EUNL.DE": PriceSnapshot(ticker="EUNL.DE", last_price=129.5, currency="EUR", change_1d_pct=0.5)},
        )
        report = DailyReport(
            subject_line="Portfolio-Briefing: Inflation sinkt",
            executive_summary="Die Märkte legten zu.",
            top_stories=[],
            holding_updates=[HoldingUpdate(ticker="EUNL.DE", status="QUIET", note="Keine neuen News.")],
            macro_and_catalysts=["EZB-Zinsentscheid nächste Woche."],
        )
        dt = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
        html_out = render_html_email(report, holdings, articles_scanned=12, report_time=dt, language="de")
        text_out = render_plain_text_email(report, holdings, articles_scanned=12, report_time=dt, language="de")

        self.assertIn('lang="de"', html_out)
        self.assertIn("Dienstag, 01. Dezember 2026", html_out)
        self.assertIn("Portfolio-Übersicht", html_out)
        self.assertIn("TÄGLICHES PORTFOLIO-BRIEFING - 01.12.2026", text_out)

    def test_quiet_day_without_articles_skips_api_call(self) -> None:
        holdings = combine_with_weights(
            [Holding(ticker="VOO", name="VOO", asset_type="ETF", weight_pct=100)],
            {"VOO": PriceSnapshot(ticker="VOO", last_price=500.0)},
        )
        cfg = AppConfig.from_env()
        cfg.gemini_api_key = ""
        cfg.gemini_search_grounding = False
        report = generate_daily_report(holdings, [], cfg)
        self.assertEqual(len(report.top_stories), 0)
        self.assertEqual(report.holding_updates[0].status, "QUIET")


if __name__ == "__main__":
    unittest.main()
