from __future__ import annotations

import csv
from pathlib import Path

from src.models import Holding, HoldingWithMarketData, PriceSnapshot


def _parse_optional_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    cleaned = raw.strip().replace("%", "").replace(",", "")
    if not cleaned:
        return None
    value = float(cleaned)
    if value < 0:
        raise ValueError(f"Numeric portfolio values must be non-negative, got {value}")
    return value


def load_portfolio(csv_path: Path) -> list[Holding]:
    """Load holdings from a CSV file.

    Expected columns: ticker, name, asset_type, weight_pct, shares, topics
    Only `ticker` is strictly required; `weight_pct` or `shares` can be used for weighting.
    """
    if not csv_path.exists():
        raise FileNotFoundError(f"Portfolio CSV not found: {csv_path}")

    holdings: list[Holding] = []
    seen_tickers: set[str] = set()

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "ticker" not in {f.strip().lower() for f in reader.fieldnames}:
            raise ValueError("Portfolio CSV must include a 'ticker' header column.")

        for row_num, raw_row in enumerate(reader, start=2):
            row = {k.strip().lower(): (v or "").strip() for k, v in raw_row.items() if k}
            ticker = row.get("ticker", "").upper()
            if not ticker:
                continue
            if ticker in seen_tickers:
                raise ValueError(f"Duplicate ticker '{ticker}' on row {row_num} of {csv_path}")
            seen_tickers.add(ticker)

            raw_type = row.get("asset_type", "ETF").upper()
            if raw_type not in {"ETF", "STOCK"}:
                raise ValueError(
                    f"Invalid asset_type '{raw_type}' for {ticker} (row {row_num}); expected ETF or STOCK."
                )

            topics_raw = row.get("topics", "")
            topics = [t.strip() for t in topics_raw.split(";") if t.strip()]

            holdings.append(
                Holding(
                    ticker=ticker,
                    name=row.get("name") or ticker,
                    asset_type=raw_type,  # type: ignore[arg-type]
                    weight_pct=_parse_optional_float(row.get("weight_pct")),
                    shares=_parse_optional_float(row.get("shares")),
                    topics=topics,
                )
            )

    if not holdings:
        raise ValueError(f"No holdings found in {csv_path}")

    return holdings


def combine_with_weights(
    holdings: list[Holding],
    snapshots: dict[str, PriceSnapshot],
    fx_rates: dict[str, float] | None = None,
) -> list[HoldingWithMarketData]:
    """Attach market snapshots and compute normalized effective portfolio weights.

    `fx_rates` maps currency codes (e.g. 'USD', 'EUR') to a common base currency multiplier
    when calculating weights from `shares * last_price` across mixed-currency holdings.
    """
    explicit_weights = [h.weight_pct for h in holdings]
    use_explicit = all(w is not None for w in explicit_weights) and sum(explicit_weights) > 0  # type: ignore[arg-type]

    rates = {k.upper(): v for k, v in (fx_rates or {}).items()}
    effective_weights: dict[str, float] = {}
    if use_explicit:
        total = sum(w for w in explicit_weights if w is not None)
        for h in holdings:
            effective_weights[h.ticker] = round((h.weight_pct or 0.0) / total * 100.0, 2)
    else:
        market_values: dict[str, float] = {}
        for h in holdings:
            snap = snapshots.get(h.ticker)
            if h.shares is not None and snap and snap.last_price is not None:
                fx_multiplier = rates.get(snap.currency.upper(), 1.0)
                market_values[h.ticker] = h.shares * snap.last_price * fx_multiplier

        total_value = sum(market_values.values())
        if len(market_values) == len(holdings) and total_value > 0:
            for h in holdings:
                effective_weights[h.ticker] = round(market_values[h.ticker] / total_value * 100.0, 2)
        else:
            equal_weight = round(100.0 / len(holdings), 2)
            for h in holdings:
                effective_weights[h.ticker] = (
                    round(h.weight_pct, 2) if h.weight_pct is not None else equal_weight
                )

    combined = [
        HoldingWithMarketData(
            holding=h,
            effective_weight_pct=effective_weights[h.ticker],
            market=snapshots.get(h.ticker, PriceSnapshot(ticker=h.ticker)),
        )
        for h in holdings
    ]
    combined.sort(key=lambda item: item.effective_weight_pct, reverse=True)
    return combined
