from __future__ import annotations

import html
from datetime import datetime, timezone

from src.models import DailyReport, HoldingWithMarketData

_GERMAN_WEEKDAYS = [
    "Montag",
    "Dienstag",
    "Mittwoch",
    "Donnerstag",
    "Freitag",
    "Samstag",
    "Sonntag",
]

_GERMAN_MONTHS = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]

_STRINGS = {
    "en": {
        "html_lang": "en",
        "eyebrow": "Daily Portfolio News Briefing",
        "snapshot_heading": "Portfolio Snapshot",
        "col_holding": "Holding",
        "col_type": "Type",
        "col_weight": "Weight",
        "col_price": "Price",
        "col_1d": "1D",
        "col_5d": "5D",
        "type_etf": "ETF",
        "type_stock": "STOCK",
        "stories_heading": "Most Important News",
        "no_stories": "No high-impact news stories detected in this window.",
        "why_it_matters": "Why it matters:",
        "source": "Source:",
        "holdings_heading": "Holding-by-Holding Notes",
        "macro_heading": "Macro Themes & Upcoming Catalysts",
        "no_macro": "No major catalysts flagged today.",
        "footer": (
            "Generated automatically by your Portfolio News Agent using Gemini &middot; "
            "{count} candidate articles scanned and filtered. "
            "For informational purposes only; not financial advice."
        ),
        "text_header": "DAILY PORTFOLIO BRIEFING",
        "text_footer": "Scanned {count} candidate articles. Informational only; not financial advice.",
        "impact": {
            "HIGH": ("#991b1b", "#fee2e2", "HIGH IMPACT"),
            "MEDIUM": ("#92400e", "#fef3c7", "MEDIUM IMPACT"),
            "LOW": ("#334155", "#e2e8f0", "LOW IMPACT"),
        },
        "status": {
            "MATERIAL_NEWS": ("#1d4ed8", "#dbeafe", "Material News"),
            "ROUTINE": ("#475569", "#f1f5f9", "Routine"),
            "QUIET": ("#64748b", "#f8fafc", "Quiet"),
        },
    },
    "de": {
        "html_lang": "de",
        "eyebrow": "Tägliches Portfolio-Briefing",
        "snapshot_heading": "Portfolio-Übersicht",
        "col_holding": "Position",
        "col_type": "Typ",
        "col_weight": "Gewicht",
        "col_price": "Kurs",
        "col_1d": "1T",
        "col_5d": "5T",
        "type_etf": "ETF",
        "type_stock": "AKTIE",
        "stories_heading": "Wichtigste Nachrichten",
        "no_stories": "In diesem Zeitraum wurden keine wesentlichen Nachrichten erkannt.",
        "why_it_matters": "Warum das für dein Portfolio relevant ist:",
        "source": "Quelle:",
        "holdings_heading": "Hinweise je Position",
        "macro_heading": "Makro-Themen & bevorstehende Termine",
        "no_macro": "Heute wurden keine größeren Katalysatoren hervorgehoben.",
        "footer": (
            "Automatisch erstellt von deinem Portfolio News Agent mit Gemini &middot; "
            "{count} Artikel geprüft und gefiltert. "
            "Nur zu Informationszwecken; keine Anlageberatung."
        ),
        "text_header": "TÄGLICHES PORTFOLIO-BRIEFING",
        "text_footer": "{count} Artikel geprüft und gefiltert. Nur zu Informationszwecken; keine Anlageberatung.",
        "impact": {
            "HIGH": ("#991b1b", "#fee2e2", "HOHER EINFLUSS"),
            "MEDIUM": ("#92400e", "#fef3c7", "MITTLERER EINFLUSS"),
            "LOW": ("#334155", "#e2e8f0", "GERINGER EINFLUSS"),
        },
        "status": {
            "MATERIAL_NEWS": ("#1d4ed8", "#dbeafe", "Wichtige News"),
            "ROUTINE": ("#475569", "#f1f5f9", "Routine"),
            "QUIET": ("#64748b", "#f8fafc", "Ruhig"),
        },
    },
}


def _lang_pack(language: str) -> dict:
    return _STRINGS["de"] if language.strip().lower().startswith("de") else _STRINGS["en"]


def _format_date(dt: datetime, language: str) -> str:
    if language.strip().lower().startswith("de"):
        weekday = _GERMAN_WEEKDAYS[dt.weekday()]
        month = _GERMAN_MONTHS[dt.month - 1]
        return f"{weekday}, {dt.day:02d}. {month} {dt.year}"
    return dt.strftime("%A, %B %d, %Y")


def _fmt_price(price: float | None, currency: str) -> str:
    if price is None:
        return "—"
    symbol = {"USD": "$", "EUR": "€", "GBP": "£"}.get(currency.upper(), f"{currency} ")
    return f"{symbol}{price:,.2f}"


def _fmt_pct_html(value: float | None) -> str:
    if value is None:
        return '<span style="color:#64748b;">—</span>'
    color = "#15803d" if value > 0 else ("#b91c1c" if value < 0 else "#475569")
    sign = "+" if value > 0 else ""
    return f'<span style="color:{color};font-weight:600;">{sign}{value:.2f}%</span>'


def _fmt_pct_text(value: float | None) -> str:
    if value is None:
        return "k.A."
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.2f}%"


def _safe_href(url: str) -> str:
    cleaned = url.strip()
    if cleaned.startswith(("https://", "http://")):
        return html.escape(cleaned, quote=True)
    return "#"


def render_html_email(
    report: DailyReport,
    holdings: list[HoldingWithMarketData],
    *,
    articles_scanned: int,
    report_time: datetime | None = None,
    language: str = "en",
) -> str:
    """Render an email-client-safe HTML briefing in English or German."""
    now = report_time or datetime.now(timezone.utc)
    t = _lang_pack(language)
    date_label = _format_date(now, language)

    # Portfolio snapshot rows
    snapshot_rows = []
    for item in holdings:
        h = item.holding
        m = item.market
        type_bg = "#eff6ff" if h.asset_type == "ETF" else "#f5f3ff"
        type_fg = "#1d4ed8" if h.asset_type == "ETF" else "#6d28d9"
        type_label = t["type_etf"] if h.asset_type == "ETF" else t["type_stock"]
        snapshot_rows.append(
            f"""
            <tr style="border-bottom:1px solid #e2e8f0;">
              <td style="padding:10px 8px;font-weight:600;color:#0f172a;">
                {html.escape(h.ticker)}
                <div style="font-size:12px;font-weight:400;color:#64748b;">{html.escape(h.name)}</div>
              </td>
              <td style="padding:10px 8px;text-align:center;">
                <span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;background:{type_bg};color:{type_fg};">
                  {html.escape(type_label)}
                </span>
              </td>
              <td style="padding:10px 8px;text-align:right;color:#334155;">{item.effective_weight_pct:.1f}%</td>
              <td style="padding:10px 8px;text-align:right;color:#0f172a;">{html.escape(_fmt_price(m.last_price, m.currency))}</td>
              <td style="padding:10px 8px;text-align:right;">{_fmt_pct_html(m.change_1d_pct)}</td>
              <td style="padding:10px 8px;text-align:right;">{_fmt_pct_html(m.change_5d_pct)}</td>
            </tr>
            """
        )

    # Top stories cards
    story_cards = []
    impact_styles = t["impact"]
    for story in report.top_stories:
        fg, bg, label = impact_styles.get(story.impact_level, impact_styles["MEDIUM"])
        ticker_pills = "".join(
            f'<span style="display:inline-block;margin-right:6px;padding:2px 7px;border-radius:4px;font-size:11px;font-weight:600;background:#f1f5f9;color:#0f172a;">{html.escape(tk)}</span>'
            for tk in story.affected_tickers
        )
        story_cards.append(
            f"""
            <div style="border:1px solid #e2e8f0;border-radius:8px;padding:16px;margin-bottom:14px;background:#ffffff;">
              <div style="margin-bottom:8px;">
                <span style="display:inline-block;padding:2px 8px;border-radius:4px;font-size:11px;font-weight:700;letter-spacing:0.03em;background:{bg};color:{fg};margin-right:8px;">{html.escape(label)}</span>
                {ticker_pills}
              </div>
              <div style="font-size:16px;font-weight:700;color:#0f172a;line-height:1.35;margin-bottom:8px;">
                <a href="{_safe_href(story.source_url)}" style="color:#0f172a;text-decoration:none;">{html.escape(story.headline)}</a>
              </div>
              <p style="margin:0 0 8px 0;font-size:14px;line-height:1.55;color:#334155;">
                {html.escape(story.summary)}
              </p>
              <p style="margin:0 0 10px 0;font-size:13px;line-height:1.5;color:#1e293b;background:#f8fafc;border-left:3px solid #2563eb;padding:8px 10px;border-radius:0 4px 4px 0;">
                <strong>{html.escape(t['why_it_matters'])}</strong> {html.escape(story.why_it_matters)}
              </p>
              <div style="font-size:12px;color:#64748b;">
                {html.escape(t['source'])} <a href="{_safe_href(story.source_url)}" style="color:#2563eb;text-decoration:none;">{html.escape(story.source_name)}</a>
                &middot; {html.escape(story.published_at)}
              </div>
            </div>
            """
        )

    if not story_cards:
        story_cards.append(
            f'<p style="font-size:14px;color:#475569;margin:0;">{html.escape(t["no_stories"])}</p>'
        )

    # Holding-by-holding notes
    holding_notes_html = []
    status_badges = t["status"]
    for upd in report.holding_updates:
        fg, bg, label = status_badges.get(upd.status, status_badges["ROUTINE"])
        holding_notes_html.append(
            f"""
            <li style="margin-bottom:10px;line-height:1.5;color:#334155;font-size:14px;">
              <strong style="color:#0f172a;">{html.escape(upd.ticker)}</strong>
              <span style="display:inline-block;margin:0 6px;padding:1px 7px;border-radius:999px;font-size:11px;font-weight:600;background:{bg};color:{fg};">{html.escape(label)}</span>
              {html.escape(upd.note)}
            </li>
            """
        )

    # Macro & catalysts
    macro_items = "".join(
        f'<li style="margin-bottom:8px;line-height:1.5;color:#334155;font-size:14px;">{html.escape(bullet)}</li>'
        for bullet in report.macro_and_catalysts
    )

    return f"""<!DOCTYPE html>
<html lang="{t['html_lang']}">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(report.subject_line)}</title>
</head>
<body style="margin:0;padding:0;background-color:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <div style="max-width:680px;margin:24px auto;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;">
    <!-- Header -->
    <div style="background:#0f172a;color:#ffffff;padding:24px 28px;">
      <div style="font-size:12px;text-transform:uppercase;letter-spacing:0.08em;color:#94a3b8;margin-bottom:6px;">
        {html.escape(t['eyebrow'])} &middot; {html.escape(date_label)}
      </div>
      <h1 style="margin:0 0 10px 0;font-size:22px;line-height:1.3;font-weight:700;">
        {html.escape(report.subject_line)}
      </h1>
      <p style="margin:0;font-size:14px;line-height:1.6;color:#cbd5e1;">
        {html.escape(report.executive_summary)}
      </p>
    </div>

    <div style="padding:24px 28px;">
      <!-- Portfolio Snapshot -->
      <h2 style="margin:0 0 12px 0;font-size:16px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
        {html.escape(t['snapshot_heading'])}
      </h2>
      <table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:13px;margin-bottom:26px;">
        <thead>
          <tr style="background:#f8fafc;color:#475569;text-align:left;border-bottom:1px solid #cbd5e1;">
            <th style="padding:8px;">{html.escape(t['col_holding'])}</th>
            <th style="padding:8px;text-align:center;">{html.escape(t['col_type'])}</th>
            <th style="padding:8px;text-align:right;">{html.escape(t['col_weight'])}</th>
            <th style="padding:8px;text-align:right;">{html.escape(t['col_price'])}</th>
            <th style="padding:8px;text-align:right;">{html.escape(t['col_1d'])}</th>
            <th style="padding:8px;text-align:right;">{html.escape(t['col_5d'])}</th>
          </tr>
        </thead>
        <tbody>
          {''.join(snapshot_rows)}
        </tbody>
      </table>

      <!-- Top Stories -->
      <h2 style="margin:0 0 14px 0;font-size:16px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
        {html.escape(t['stories_heading'])}
      </h2>
      <div style="margin-bottom:26px;">
        {''.join(story_cards)}
      </div>

      <!-- Holding Updates -->
      <h2 style="margin:0 0 12px 0;font-size:16px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
        {html.escape(t['holdings_heading'])}
      </h2>
      <ul style="padding-left:18px;margin:0 0 26px 0;">
        {''.join(holding_notes_html)}
      </ul>

      <!-- Macro & Catalysts -->
      <h2 style="margin:0 0 12px 0;font-size:16px;color:#0f172a;border-bottom:2px solid #e2e8f0;padding-bottom:6px;">
        {html.escape(t['macro_heading'])}
      </h2>
      <ul style="padding-left:18px;margin:0 0 16px 0;">
        {macro_items or f'<li style="font-size:14px;color:#475569;">{html.escape(t["no_macro"])}</li>'}
      </ul>
    </div>

    <!-- Footer -->
    <div style="background:#f8fafc;border-top:1px solid #e2e8f0;padding:16px 28px;font-size:12px;color:#64748b;line-height:1.5;">
      {t['footer'].format(count=articles_scanned)}
    </div>
  </div>
</body>
</html>
"""


def render_plain_text_email(
    report: DailyReport,
    holdings: list[HoldingWithMarketData],
    *,
    articles_scanned: int,
    report_time: datetime | None = None,
    language: str = "en",
) -> str:
    """Render a clean plain-text fallback email in English or German."""
    now = report_time or datetime.now(timezone.utc)
    t = _lang_pack(language)
    date_str = now.strftime("%d.%m.%Y") if language.strip().lower().startswith("de") else now.strftime("%Y-%m-%d")

    lines = [
        f"{t['text_header']} - {date_str}",
        report.subject_line,
        "=" * 60,
        "",
        report.executive_summary,
        "",
        t["snapshot_heading"].upper(),
        "-" * 60,
    ]
    for item in holdings:
        h = item.holding
        m = item.market
        type_label = t["type_etf"] if h.asset_type == "ETF" else t["type_stock"]
        lines.append(
            f"- {h.ticker:<8} ({type_label}, {item.effective_weight_pct:4.1f}%) | "
            f"{_fmt_price(m.last_price, m.currency)} | {t['col_1d']}: {_fmt_pct_text(m.change_1d_pct)} | "
            f"{t['col_5d']}: {_fmt_pct_text(m.change_5d_pct)}"
        )

    lines.extend(["", t["stories_heading"].upper(), "-" * 60])
    if not report.top_stories:
        lines.append(t["no_stories"])
    impact_styles = t["impact"]
    for idx, story in enumerate(report.top_stories, start=1):
        tickers = ", ".join(story.affected_tickers)
        _, _, impact_label = impact_styles.get(story.impact_level, impact_styles["MEDIUM"])
        lines.extend(
            [
                f"{idx}. [{impact_label}] {story.headline} ({tickers})",
                f"   {story.summary}",
                f"   {t['why_it_matters']} {story.why_it_matters}",
                f"   {t['source']} {story.source_name} ({story.published_at}) - {story.source_url}",
                "",
            ]
        )

    lines.extend([t["holdings_heading"].upper(), "-" * 60])
    status_badges = t["status"]
    for upd in report.holding_updates:
        _, _, status_label = status_badges.get(upd.status, status_badges["ROUTINE"])
        lines.append(f"- {upd.ticker} [{status_label}]: {upd.note}")

    lines.extend(["", t["macro_heading"].upper(), "-" * 60])
    for bullet in report.macro_and_catalysts:
        lines.append(f"- {bullet}")

    lines.extend(
        [
            "",
            t["text_footer"].format(count=articles_scanned),
        ]
    )
    return "\n".join(lines)
