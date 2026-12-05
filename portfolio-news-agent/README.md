# Daily Portfolio News Agent (Python + CSV + Gemini + Email)

A lightweight, automated agent that reads your ETF and stock holdings from a CSV file, fetches recent prices and news (from Yahoo Finance and Google News RSS—no paid financial API key required), uses **Gemini** with structured outputs to rank and synthesize what matters most, and emails you a clean daily HTML briefing.

## Why It Works Well for ETFs + One Stock

- **Macro/topic queries for ETFs:** Pure ticker searches for ETFs (especially UCITS/international ETFs like `VWCE.DE` or `IWDA.AS`) often miss the real drivers. Each row in `portfolio.csv` accepts semicolon-separated `topics` (e.g., `S&P 500;Federal Reserve;US inflation`) so the agent pulls macro and sector news relevant to each ETF.
- **Weight-aware ranking:** Gemini receives your exact portfolio weights and 1D/5D returns, prioritizing news by `weight × materiality`.
- **No hallucinations on numbers or links:** Price tables are rendered directly from market data, and Gemini is restricted to citing URLs from fetched articles.
- **No repeated news:** Previously sent stories are hashed into `state.json` (pruned after 7 days), and Monday runs automatically look back 72 hours to capture weekend news.

---

## Quick Start

### 1. Install dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Preview the email layout immediately (no API keys needed)
```bash
python -m src.main --mock
```
This writes `output/latest_report.html` and `output/latest_report.txt` so you can open the HTML file in your browser and inspect the email design.

### 3. Edit `portfolio.csv`
Replace the sample holdings with your own ETFs and stock:

```csv
ticker,name,asset_type,weight_pct,shares,topics
VOO,Vanguard S&P 500 ETF,ETF,45,,S&P 500;US stock market;Federal Reserve;US inflation
VXUS,Vanguard Total International Stock ETF,ETF,25,,international equities;European stocks;emerging markets
QQQ,Invesco QQQ Trust,ETF,20,,Nasdaq 100;big tech;semiconductors;AI stocks
AAPL,Apple Inc.,STOCK,10,,Apple;iPhone;Apple Services
```

- Use Yahoo Finance ticker symbols (e.g., `VOO`, `AAPL`, or European ETFs like `VWCE.DE`, `CSPX.L`, `EUNL.DE`).
- Fill in **either** `weight_pct` (normalized automatically) **or** `shares` (if `weight_pct` is left blank, weights are computed automatically from `shares × latest_price`).

### 4. Configure `.env`
```bash
cp .env.example .env
```
Fill in:
- **`GEMINI_API_KEY`**: Get one from [Google AI Studio](https://aistudio.google.com/apikey).
- **SMTP settings**: For Gmail, turn on 2-Step Verification and generate a 16-character [App Password](https://myaccount.google.com/apppasswords), then use `SMTP_HOST=smtp.gmail.com` and `SMTP_PORT=587`.

### 5. Test live with `--dry-run`, then send your first email
```bash
# Fetches live prices + news and calls Gemini, writes output/latest_report.html without emailing
python -m src.main --dry-run

# Optional: also enable Gemini Google Search grounding for breaking catalysts
python -m src.main --dry-run --use-search-grounding

# Full live run (sends email and updates state.json)
python -m src.main
```

---

## Free Daily Automation with GitHub Actions

A workflow is already included at `.github/workflows/daily_report.yml`.

1. Push this folder to a **private** GitHub repository.
2. Go to **Settings → Secrets and variables → Actions → New repository secret** and add:
   - `GEMINI_API_KEY`
   - `SMTP_HOST` (e.g. `smtp.gmail.com`)
   - `SMTP_PORT` (e.g. `587`)
   - `SMTP_USERNAME`
   - `SMTP_PASSWORD`
   - `EMAIL_FROM`
   - `EMAIL_TO`
3. Adjust the `cron` schedule in `.github/workflows/daily_report.yml` to match your morning timezone.
4. Trigger a test run under the **Actions** tab → **Daily Portfolio News Report** → **Run workflow**.

---

## Running Tests
```bash
python3 -m unittest discover -s tests -v
```
