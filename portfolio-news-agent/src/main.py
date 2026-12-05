from __future__ import annotations

import argparse
import logging
from datetime import datetime, timezone

from src.agent import generate_daily_report
from src.config import AppConfig
from src.emailer import send_email
from src.market_data import fetch_all_market_data, fetch_fx_rates
from src.models import (
    DailyReport,
    Holding,
    HoldingUpdate,
    HoldingWithMarketData,
    PriceSnapshot,
    TopStory,
)
from src.portfolio import combine_with_weights, load_portfolio
from src.renderer import render_html_email, render_plain_text_email
from src.state import filter_and_deduplicate_articles, load_seen_state, save_seen_state

logger = logging.getLogger(__name__)


def _build_mock_run(
    holdings: list[Holding],
    now: datetime,
) -> tuple[list[HoldingWithMarketData], DailyReport, int]:
    """Generate realistic mock data so users can preview the email without API keys."""
    known_mock_prices = {
        "LYPS.DE": (69.50, 0.72, 1.85, "EUR"),
        "IUSQ.DE": (108.75, 0.47, 1.40, "EUR"),
        "EUNL.DE": (128.70, 0.55, 1.62, "EUR"),
        "IUSN.DE": (8.40, -0.24, 0.95, "EUR"),
        "AAPL": (236.90, 1.54, 3.10, "USD"),
    }
    fallback_moves = [
        (100.00, 0.64, 1.92),
        (63.45, -0.31, 0.48),
        (150.20, 1.18, 2.75),
        (236.90, 1.54, 3.10),
    ]
    snapshots: dict[str, PriceSnapshot] = {}
    for idx, holding in enumerate(holdings):
        if holding.ticker in known_mock_prices:
            price, chg_1d, chg_5d, ccy = known_mock_prices[holding.ticker]
        else:
            price, chg_1d, chg_5d = fallback_moves[idx % len(fallback_moves)]
            ccy = "EUR" if holding.ticker.endswith((".DE", ".AS", ".PA", ".MI")) else "USD"
        snapshots[holding.ticker] = PriceSnapshot(
            ticker=holding.ticker,
            last_price=price,
            change_1d_pct=chg_1d,
            change_5d_pct=chg_5d,
            currency=ccy,
        )

    combined = combine_with_weights(holdings, snapshots, fx_rates={"EUR": 1.0, "USD": 0.92})
    primary_etf = next((h.holding.ticker for h in combined if h.holding.asset_type == "ETF"), combined[0].holding.ticker)
    stock_holding = next((h.holding.ticker for h in combined if h.holding.asset_type == "STOCK"), combined[-1].holding.ticker)
    second_etf = combined[1].holding.ticker if len(combined) > 1 else primary_etf

    report = DailyReport(
        subject_line=f"Portfolio Briefing ({now.strftime('%b %d')}): Soft Inflation Lifts Equities & {stock_holding}",
        executive_summary=(
            f"Cooler-than-expected core inflation pushed Treasury yields lower, supporting your core ETF "
            f"allocations ({primary_etf}, {second_etf}). Meanwhile, {stock_holding} outperformed after "
            f"stronger-than-expected services and margin commentary."
        ),
        top_stories=[
            TopStory(
                headline="Core inflation cools modestly, strengthening expectations for steady rate cuts",
                impact_level="HIGH",
                affected_tickers=[primary_etf, second_etf],
                summary="Latest monthly CPI data came in 0.1 percentage points below consensus, pulling 10-year Treasury yields down 8 bps.",
                why_it_matters="Broad equity ETFs represent the majority of your portfolio and are directly sensitive to interest rate expectations.",
                source_name="Reuters (Mock)",
                source_url="https://www.reuters.com/markets/",
                published_at=now.strftime("%Y-%m-%d 08:30 UTC"),
            ),
            TopStory(
                headline=f"{stock_holding} highlights accelerating recurring revenue growth in latest update",
                impact_level="MEDIUM",
                affected_tickers=[stock_holding],
                summary=f"Analysts raised near-term margin estimates for {stock_holding} following resilient high-margin services demand.",
                why_it_matters=f"As your only single-stock position, company-specific earnings revisions carry outsized idiosyncratic risk.",
                source_name="Bloomberg (Mock)",
                source_url="https://www.bloomberg.com/markets",
                published_at=now.strftime("%Y-%m-%d 07:15 UTC"),
            ),
        ],
        holding_updates=[
            HoldingUpdate(
                ticker=item.holding.ticker,
                status="MATERIAL_NEWS" if item.holding.ticker in {primary_etf, stock_holding} else "QUIET",
                note=(
                    "Benefited from falling yields and broad risk-on sentiment."
                    if item.holding.ticker == primary_etf
                    else (
                        "Positive analyst commentary on margin resilience lifted shares."
                        if item.holding.ticker == stock_holding
                        else "No material holding-specific catalysts in the past 24 hours."
                    )
                ),
            )
            for item in combined
        ],
        macro_and_catalysts=[
            "Central bank rate decision and updated economic projections later this week.",
            "Mega-cap tech earnings next week could drive volatility across US index ETFs.",
        ],
    )
    return combined, report, 18


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate and email a daily portfolio news report using Gemini."
    )
    parser.add_argument(
        "--portfolio",
        help="Path to portfolio CSV file (overrides PORTFOLIO_CSV).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Render report to output/latest_report.html without sending email or updating state.json.",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use mock market/news data to preview the email template without API keys.",
    )
    parser.add_argument(
        "--lookback-hours",
        type=int,
        help="Override news lookback window in hours (default: 72 on Mondays, 36 otherwise).",
    )
    parser.add_argument(
        "--use-search-grounding",
        action="store_true",
        default=None,
        help="Supplement Yahoo/RSS articles with Gemini Google Search grounding.",
    )
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    args = parse_args()
    config = AppConfig.from_env(
        portfolio_override=args.portfolio,
        lookback_override=args.lookback_hours,
        search_grounding_override=args.use_search_grounding,
    )
    now = datetime.now(timezone.utc)

    holdings = load_portfolio(config.portfolio_csv)
    logger.info("Loaded %d holdings from %s", len(holdings), config.portfolio_csv)

    if args.mock:
        logger.info("Running in --mock mode (no external API calls).")
        combined_holdings, report, articles_scanned = _build_mock_run(holdings, now)
        filtered_articles = []
        seen_state = {}
    else:
        snapshots, raw_articles = fetch_all_market_data(holdings, config)
        currencies = {snap.currency for snap in snapshots.values() if snap.currency}
        fx_rates = fetch_fx_rates(currencies, base_currency="EUR") if len(currencies) > 1 else None
        combined_holdings = combine_with_weights(holdings, snapshots, fx_rates=fx_rates)
        seen_state = load_seen_state(
            config.state_file,
            retention_days=config.state_retention_days,
            now=now,
        )
        filtered_articles = filter_and_deduplicate_articles(
            raw_articles,
            lookback_hours=config.lookback_hours,
            seen_fingerprints=seen_state,
            now=now,
        )
        articles_scanned = len(raw_articles)
        logger.info(
            "Filtered %d raw articles down to %d fresh deduplicated candidates.",
            len(raw_articles),
            len(filtered_articles),
        )
        report = generate_daily_report(combined_holdings, filtered_articles, config, now=now)

    html_body = render_html_email(
        report,
        combined_holdings,
        articles_scanned=articles_scanned,
        report_time=now,
        language=config.report_language,
    )
    text_body = render_plain_text_email(
        report,
        combined_holdings,
        articles_scanned=articles_scanned,
        report_time=now,
        language=config.report_language,
    )

    config.output_dir.mkdir(parents=True, exist_ok=True)
    html_path = config.output_dir / "latest_report.html"
    text_path = config.output_dir / "latest_report.txt"
    html_path.write_text(html_body, encoding="utf-8")
    text_path.write_text(text_body, encoding="utf-8")
    logger.info("Saved preview files to %s and %s", html_path, text_path)

    if args.dry_run or args.mock:
        print("\n" + text_body + "\n")
        logger.info("Dry-run/mock complete. Email was NOT sent.")
        return

    send_email(
        subject=report.subject_line,
        html_body=html_body,
        text_body=text_body,
        config=config,
    )

    if filtered_articles:
        save_seen_state(config.state_file, seen_state, filtered_articles, now=now)
        logger.info("Updated seen-articles state in %s", config.state_file)


if __name__ == "__main__":
    main()
