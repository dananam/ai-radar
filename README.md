# AI Technology, News & Security Radar

A self-contained, zero-dependency Python pipeline + interactive HTML dashboard for tracking:
- **Frontier & Open-Weight AI Models** (capabilities, context windows, long-context cliffs, and live API pricing across OpenAI, Anthropic, Google, xAI/SpaceXSI, DeepSeek, Alibaba Qwen, and Mistral)
- **Ecosystem Stack Lenses** — toggle the entire radar between **All Ecosystems**, **Microsoft / Azure**, **Google Cloud / Workspace**, and **Open-Weight / Self-Hosted**
- **AI News & Research Releases** — curated snapshot merged with live RSS feeds (OpenAI, Google AI, Microsoft AI, Hugging Face, The Decoder, BleepingComputer)
- **Platform Feature Updates** — Microsoft Copilot, Google Gemini, xAI/SpaceXSI Grok, ChatGPT, Claude, and Open-Weight runtimes
- **AI Security Incidents & CVEs** — live NVD CVE v2.0 queries merged with verified 2026 advisories

## Quick Start

No `pip install` needed — runs on standard Python 3.10+:

```bash
# Fetch live RSS, NVD CVEs, and OpenRouter pricing, then build standalone HTML
python3 /home/antigravity/ai-radar/fetch_updates.py

# Offline rebuild from baseline_data.json only
python3 /home/antigravity/ai-radar/fetch_updates.py --offline

# Output directly to a custom web root or shared folder
python3 /home/antigravity/ai-radar/fetch_updates.py --out /var/www/html/ai-radar.html
```

Outputs:
- `data.json` — merged structured dataset
- `dist/ai_radar_dashboard.html` — standalone single-file HTML dashboard

## Automate Daily / Hourly Updates

### Option A: Linux / macOS Cron (Mon–Fri HKT at 09:00, 12:00, 14:00, 16:00 HKT / 01:00, 04:00, 06:00, 08:00 UTC)
```cron
0 1,4,6,8 * * 1-5 /usr/bin/python3 /home/antigravity/ai-radar/fetch_updates.py >> /home/antigravity/ai-radar/sync.log 2>&1
```

### Option B: Cloudflare Worker Cron + GitHub Actions + GitHub Pages
Configured in `wrangler.toml` / `cloudflare-worker/wrangler.toml` and `.github/workflows/update-radar.yml` to run on **Hong Kong working days (Mon–Fri, excluding Hong Kong public holidays via 1823 API)** at **09:00, 12:00, 14:00, and 16:00 HKT (01:00, 04:00, 06:00, 08:00 UTC)**. Manual triggers (`workflow_dispatch` and `POST /api/refresh`) remain unrestricted for testing.

```yaml
name: Refresh AI Radar
on:
  schedule:
    - cron: "0 1,4,6,8 * * 1-5"
  workflow_dispatch:

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python3 fetch_updates.py
      - uses: actions/upload-pages-artifact@v3
        with:
          path: dist
```

## Enable AI-Written Daily Executive Summaries (~1.5K–2K tokens/day)

By default, the daily refresh runs at **0 tokens** using an automatic extractive digest. To enable **AI-written executive summaries** on every daily 08:45 HKT refresh:

1. Open your GitHub repository **Settings → Secrets and variables → Actions → New repository secret**.
2. Add **any one** of the following secrets:
   - `OPENROUTER_API_KEY` (defaults to `openai/gpt-6-luna`, ~\$0.0005/day)
   - `OPENAI_API_KEY` (defaults to `gpt-6-luna`, ~\$0.0005/day)
   - `GEMINI_API_KEY` (defaults to `gemini-3.8-flash`, free tier or ~\$0.002/day)
3. *(Optional)* Add a repository variable `AI_RADAR_MODEL` if you want to override the default model (for example `deepseek/deepseek-v4.1-flash` or `anthropic/claude-haiku-5.5`).

## Interactive Telegram Q&A Chatbot

Ask your Telegram bot natural-language questions about today's AI news, model pricing, Hong Kong (HKCERT) alerts, and Global (CISA KEV) CVEs, or use quick commands (`/brief`, `/hk`, `/kev`, `/models`).

### Option 1 — Free 24/7 Serverless Cloud (Cloudflare Workers, Recommended)
1. Install Wrangler or use the Cloudflare Dashboard (`Workers & Pages → Create Worker` and paste `cloudflare-worker/worker.js`).
2. Add secrets:
   ```bash
   cd cloudflare-worker
   npx wrangler secret put TELEGRAM_BOT_TOKEN
   npx wrangler secret put GEMINI_API_KEY
   npx wrangler secret put ALLOWED_CHAT_ID
   npx wrangler deploy
   ```
3. Register the Telegram webhook once (replace `<TOKEN>` and `<WORKER_URL>`):
   ```bash
   curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
     -d "url=https://<WORKER_URL>"
   ```

### Option 2 — Local / Always-On VM (Zero Dependencies)
```bash
export TELEGRAM_BOT_TOKEN="your-bot-token"
export GEMINI_API_KEY="your-gemini-key"
export TELEGRAM_CHAT_ID="your-chat-id"   # optional allowlist
python3 telegram_bot.py
```


