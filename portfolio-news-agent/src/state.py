from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.models import NewsArticle

_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_STOPWORDS = {
    "the",
    "a",
    "an",
    "in",
    "on",
    "of",
    "to",
    "for",
    "with",
    "and",
    "or",
    "as",
    "at",
    "by",
    "is",
    "are",
    "after",
    "from",
    "says",
    "report",
}


def canonicalize_url(url: str) -> str:
    """Strip common tracking query parameters for reliable URL deduplication."""
    parsed = urllib.parse.urlsplit(url.strip())
    query_pairs = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query)
        if not k.lower().startswith(("utm_", "fbclid", "gclid", "ncid", "guccounter"))
    ]
    clean_query = urllib.parse.urlencode(query_pairs)
    return urllib.parse.urlunsplit(
        (parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), clean_query, "")
    )


def normalize_title(title: str) -> str:
    cleaned = _NON_ALNUM_RE.sub(" ", title.lower())
    return " ".join(cleaned.split())


def _title_tokens(title: str) -> set[str]:
    return {tok for tok in normalize_title(title).split() if len(tok) > 2 and tok not in _STOPWORDS}


def _jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def article_fingerprint(article: NewsArticle) -> str:
    """Generate a stable hash for tracking previously sent stories."""
    norm = normalize_title(article.title)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def load_seen_state(
    state_file: Path,
    retention_days: int = 7,
    now: datetime | None = None,
) -> dict[str, dict[str, str]]:
    """Load previously seen article records, pruning expired entries."""
    if not state_file.exists():
        return {}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        seen_raw = data.get("seen_articles", {})
    except (json.JSONDecodeError, OSError):
        return {}

    current = now or datetime.now(timezone.utc)
    cutoff = current - timedelta(days=retention_days)
    pruned: dict[str, dict[str, str]] = {}
    for fp, entry in seen_raw.items():
        if isinstance(entry, str):
            ts, title = entry, ""
        elif isinstance(entry, dict):
            ts = str(entry.get("seen_at", ""))
            title = str(entry.get("title", ""))
        else:
            continue

        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt >= cutoff:
                pruned[fp] = {"seen_at": dt.isoformat(), "title": title}
        except ValueError:
            continue
    return pruned


def save_seen_state(
    state_file: Path,
    existing: dict[str, dict[str, str]],
    new_articles: list[NewsArticle],
    now: datetime | None = None,
) -> None:
    """Persist updated seen article fingerprints and titles to disk."""
    current = (now or datetime.now(timezone.utc)).isoformat()
    merged = dict(existing)
    for article in new_articles:
        merged[article_fingerprint(article)] = {
            "seen_at": current,
            "title": article.title,
        }

    state_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": current,
        "seen_articles": merged,
    }
    state_file.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def filter_and_deduplicate_articles(
    articles: list[NewsArticle],
    *,
    lookback_hours: int,
    seen_fingerprints: dict[str, dict[str, str]],
    max_total: int = 40,
    now: datetime | None = None,
) -> list[NewsArticle]:
    """Filter stale/previously reported stories and merge duplicates across sources."""
    current = now or datetime.now(timezone.utc)
    cutoff = current - timedelta(hours=lookback_hours)

    seen_token_sets = [
        _title_tokens(entry["title"])
        for entry in seen_fingerprints.values()
        if isinstance(entry, dict) and entry.get("title")
    ]

    # Newest articles first so we retain the freshest/most direct link.
    sorted_articles = sorted(articles, key=lambda a: a.published_at, reverse=True)

    kept: list[NewsArticle] = []
    kept_tokens: list[set[str]] = []
    seen_urls: dict[str, NewsArticle] = {}
    seen_norm_titles: dict[str, NewsArticle] = {}

    for article in sorted_articles:
        pub_utc = (
            article.published_at.astimezone(timezone.utc)
            if article.published_at.tzinfo
            else article.published_at.replace(tzinfo=timezone.utc)
        )
        if pub_utc < cutoff:
            continue

        fp = article_fingerprint(article)
        if fp in seen_fingerprints:
            continue

        tokens = _title_tokens(article.title)
        if any(_jaccard_similarity(tokens, prev) >= 0.72 for prev in seen_token_sets):
            continue

        canon_url = canonicalize_url(article.url)
        if canon_url in seen_urls:
            existing = seen_urls[canon_url]
            for ticker in article.matched_tickers:
                if ticker not in existing.matched_tickers:
                    existing.matched_tickers.append(ticker)
            continue

        norm_title = normalize_title(article.title)
        if norm_title in seen_norm_titles:
            existing = seen_norm_titles[norm_title]
            for ticker in article.matched_tickers:
                if ticker not in existing.matched_tickers:
                    existing.matched_tickers.append(ticker)
            continue

        duplicate_match: NewsArticle | None = None
        for idx, prev_tokens in enumerate(kept_tokens):
            if _jaccard_similarity(tokens, prev_tokens) >= 0.72:
                duplicate_match = kept[idx]
                break

        if duplicate_match is not None:
            for ticker in article.matched_tickers:
                if ticker not in duplicate_match.matched_tickers:
                    duplicate_match.matched_tickers.append(ticker)
            continue

        copy = article.model_copy(deep=True)
        kept.append(copy)
        kept_tokens.append(tokens)
        seen_urls[canon_url] = copy
        seen_norm_titles[norm_title] = copy

        if len(kept) >= max_total:
            break

    return kept
