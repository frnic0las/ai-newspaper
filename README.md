# 🗞️ The Morning Proof — ai-newspaper

> A private, AI-curated daily newspaper printed automatically on your local printer every morning — no screen required.

## What is this?

**The Morning Proof** is a personal newspaper generator that:

- Collects content from your Bluesky, X/Twitter, Substack and email sources
- Uses Claude AI to curate, deduplicate, score and translate articles into your language
- Fetches live market data (Forex, Commodities, Indices, Crypto)
- Renders a beautifully typeset A4 newspaper (HTML → PDF)
- Prints it automatically on your local network printer via CUPS

No scrolling. No algorithm. No screen. Just ink on paper, every morning.

## Architecture
```
┌─────────────────────────────────────────────────────────────────┐
│  CRON / SCHEDULER  (run.py --schedule)                          │
└────────────────────────────┬────────────────────────────────────┘
                             │ triggers at 06:00
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│  ORCHESTRATOR  (agents/orchestrator.py)                         │
│  Coordinates all agents, logs each step                         │
└──────┬──────────────────────────────────────┬───────────────────┘
       │ asyncio.gather                        │
       │ (parallel)                            │
       ▼                                       ▼
┌─────────────────────┐             ┌──────────────────────┐
│   FETCHER AGENT     │             │   FINANCE AGENT      │
│  agents/fetcher.py  │             │  agents/finance.py   │
│                     │             │                      │
│  ┌───────────────┐  │             │  yfinance API        │
│  │ Bluesky MCP   │  │             │                      │
│  │ (ATProtocol)  │  │             │  • Forex (EUR, GBP)  │
│  ├───────────────┤  │             │  • Commodities       │
│  │ X/Twitter API │  │             │    (Gold, Silver,    │
│  ├───────────────┤  │             │     Oil)             │
│  │ Substack RSS  │  │             │  • Indices (S&P,     │
│  ├───────────────┤  │             │    Nasdaq, Dow)      │
│  │ Email IMAP    │  │             │  • Crypto (BTC, ETH) │
│  └───────────────┘  │             └──────────┬───────────┘
└──────────┬──────────┘                        │
           │ raw articles                       │ market data
           └──────────────────┬────────────────┘
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  EDITOR AGENT  (agents/editor.py)                               │
│  Claude claude-sonnet-4-5 — the AI brain                               │
│                                                                 │
│  1. Deduplicate stories covering the same event                 │
│  2. Score each item 1–10 (relevance & interest)                 │
│  3. Discard items scoring < 6                                   │
│  4. Select top 3 → Must-Read section                            │
│  5. Group remaining by section (Tech & AI, Finance, Long Reads) │
│  6. Translate everything → language set in config.yaml          │
│  7. Write editorial summaries for each article                  │
│  └─► Returns structured JSON                                    │
└──────────────────────────────┬──────────────────────────────────┘
                               │ curated JSON
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│  RENDERER  (agents/renderer.py)                                 │
│                                                                 │
│  Jinja2 template injection → output/latest.html                 │
│       └─► WeasyPrint → output/latest.pdf  (A4, ink-optimized)  │
│                └─► Archive → output/archive/YYYY-MM-DD.pdf      │
└──────────────────────────────┬──────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│  CUPS PRINT  (local network printer)                            │
│  lp -d {printer_name} output/latest.pdf                        │
└─────────────────────────────────────────────────────────────────┘
```

## Prerequisites

- Python 3.11+
- Node.js 18+ (for Bluesky MCP server)
- CUPS (pre-installed on macOS/Linux)
- An [Anthropic API key](https://console.anthropic.com/)

## Quick Start
```bash
# 1. Clone
git clone https://github.com/YOUR_USERNAME/ai-newspaper.git
cd ai-newspaper

# 2. Install dependencies
pip install -r requirements.txt
npm install -g @brianellin/bsky-mcp-server

# 3. Configure
cp config.example.yaml config.yaml
cp .env.example .env
# → Edit config.yaml with your sources and assets
# → Edit .env with your API keys

# 4. Run once (dry run, no printing)
python run.py --dry-run

# 5. Schedule daily printing
python run.py --schedule
```

## Configuration

All settings live in `config.yaml`:
```yaml
language: "fr"        # Language for the final newspaper
schedule: "06:00"     # Daily print time

sources:
  bluesky:
    - handle: "@someone.bsky.social"
  substack:
    - url: "https://example.substack.com/feed"
  email:
    imap_host: "127.0.0.1"
    imap_port: 1143

finance:
  assets:
    - { symbol: "EURUSD=X", label: "EUR/USD", category: "Forex" }
    # ... see config.example.yaml for full list

printer:
  name: "My_Printer"  # CUPS printer name
  copies: 1
```

Secrets go in `.env` (never committed):
```
ANTHROPIC_API_KEY=sk-ant-...
BLUESKY_IDENTIFIER=you.bsky.social
BLUESKY_PASSWORD=your-app-password
TWITTER_BEARER_TOKEN=...
IMAP_PASSWORD=...
```

## Usage

| Command | Description |
|---------|-------------|
| `python run.py` | Run pipeline once and print |
| `python run.py --dry-run` | Run pipeline, open HTML in browser (no print) |
| `python run.py --schedule` | Run daily at time set in config |
| `make test` | Run test suite |

## Project Structure
```
ai-newspaper/
├── config.yaml          # Your config (gitignored)
├── config.example.yaml  # Template config
├── run.py               # CLI entrypoint
├── agents/
│   ├── config.py        # Config loader
│   ├── orchestrator.py  # Pipeline coordinator
│   ├── fetcher.py       # Content fetchers (Bluesky, RSS, Email)
│   ├── editor.py        # AI curation & translation agent
│   ├── finance.py       # Market data fetcher
│   ├── renderer.py      # HTML/PDF renderer + CUPS print
│   └── mcp_client.py    # MCP subprocess client helper
├── templates/
│   └── newspaper.html   # The Morning Proof Jinja2 template
├── output/              # Generated files (gitignored)
│   ├── latest.html
│   ├── latest.pdf
│   └── archive/
├── logs/                # Daily logs (gitignored)
└── tests/               # Test suite
```

## License

MIT — Private use only. This project is designed for local, personal use and is not intended for public deployment.
