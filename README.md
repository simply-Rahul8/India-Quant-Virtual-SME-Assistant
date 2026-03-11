# IndiaQuant MCP — Indian Stock Market AI Assistant for Claude Desktop

> Ask Claude *"What is Nifty trading at?"* or *"Scan Nifty 50 for oversold stocks"* and get live NSE data, trading signals, Greeks, and paper trades — all from natural language, all from free APIs.

---

## What Is This?

IndiaQuant MCP is a **Model Context Protocol server** that gives Claude Desktop real-time access to Indian stock market data. You talk to Claude normally. Claude calls the tools. You get live numbers.

It is not a trading bot. It does not connect to any broker. It does not spend your money. It is a research and learning tool — a paper trading assistant with real data underneath.

The entire thing runs on your own machine, using only free public APIs. No subscriptions, no API keys required to get started, no cloud bills.

---

## What Can It Do?

There are 10 tools, each mapped to a natural language intent:

| When you ask Claude... | Tool used |
|------------------------|-----------|
| "What is HDFC Bank trading at?" | `get_live_price` |
| "Show me the options chain for Nifty" | `get_options_chain` |
| "What's the news sentiment on Reliance?" | `analyze_sentiment` |
| "Should I buy TCS right now?" | `generate_signal` |
| "How is my portfolio doing?" | `get_portfolio_pnl` |
| "Buy 10 shares of Infosys" | `place_virtual_trade` |
| "Calculate Greeks for Nifty 24000 CE" | `calculate_greeks` |
| "Is there unusual activity on HDFC Bank?" | `detect_unusual_activity` |
| "Scan Nifty 50 for oversold stocks" | `scan_market` |
| "Which sectors are up today?" | `get_sector_heatmap` |

---

## Architecture

The overall design is straightforward. Claude Desktop communicates with the MCP server over stdio using JSON-RPC. The server fetches data, runs calculations, and returns structured JSON. Claude reads that JSON and formats it into a human response.

```
You
 │
 ▼
Claude Desktop  ◄──── natural language
 │
 │  stdio (JSON-RPC)
 ▼
server.py  ──── FastMCP ──── 10 @mcp.tool() handlers
 │
 ├── modules/market_data.py    → yfinance prices + OHLCV
 ├── modules/signals.py        → RSI / MACD / BB / EMA scoring
 ├── modules/options.py        → Black-Scholes Greeks + options chain
 ├── modules/sentiment.py      → news from NewsAPI / Yahoo RSS / AV
 ├── modules/scanner.py        → Nifty 50 scan + sector heatmap
 ├── modules/unusual_activity.py → volume spikes / gap / RSI extremes
 ├── modules/portfolio.py      → virtual trades + P&L (SQLite)
 └── modules/cache.py          → per-key TTL cache (SQLite)
          │
          ▼
     data/portfolio.db    (your virtual trades)
     modules/cache.db     (API response cache)
     indiaquant.log       (server logs)
```

### NSE Client (nse_client.py)

Two of the ten tools — live price and options chain — now use NSE's own public API directly instead of yfinance. This is handled by a standalone `NSEClient` class:

```
NSEClient
 │
 ├── _init_cookies()     → GET nseindia.com → GET market-data page → set cookies
 ├── get_live_price()    → /api/quote-equity (stocks) or /api/allIndices (indices)
 └── get_options_chain() → /api/option-chain-indices or /api/option-chain-equities
          │
          └── _TTLCache  → in-memory 10s TTL, no external dependency
```

The two-step cookie initialization is not optional. NSE uses Akamai Bot Manager, which issues session cookies on the first request to the homepage. Subsequent API calls without those cookies return HTTP 200 with an empty `{}` body — no error code, just silence. The client detects this and re-initializes automatically.

---

## Data Flow Per Tool

### Live Price
```
get_live_price("TCS")
  → check cache (30s TTL)
  → NSEClient: GET nseindia.com/api/quote-equity?symbol=TCS
  → extract priceInfo.lastPrice, pChange, tradeInfo.totalTradedVolume
  → return {symbol, price, change_percent, volume, timestamp, source}
```

### Options Chain
```
get_options_chain("NIFTY")
  → check cache (60s TTL)
  → NSEClient: GET nseindia.com/api/option-chain-indices?symbol=NIFTY
  → parse records.data → aggregate OI per strike per expiry
  → return {symbol, expiry, strikes[], max_pain, pcr, timestamp}
```

### Trading Signal
```
generate_signal("TCS", "1D")
  → get_ohlcv("TCS", period="60d") via yfinance
  → compute RSI(14), MACD(12,26,9), Bollinger(20), EMA(20,50)
  → weighted composite score:
      RSI   × 0.30
      MACD  × 0.35
      BB    × 0.20
      EMA   × 0.15
  → composite ≥ 0.3 → BUY,  ≤ -0.3 → SELL,  else → HOLD
  → confidence = min(|composite|, 0.95)   ← hard cap, never 100%
```

### Black-Scholes Greeks
```
calculate_greeks("NIFTY", 24000, 7, "CE", 0.18)
  → get_live_price("NIFTY") → spot S
  → pure math:
      d1 = [ln(S/K) + (r + σ²/2)·T] / (σ√T)
      d2 = d1 - σ√T
      norm_cdf(x) = 0.5 × (1 + erf(x/√2))   ← math.erf only, no scipy
  → return delta, gamma, theta, vega, rho, theoretical_price
```

### Virtual Portfolio
```
place_virtual_trade("WIPRO", 10, "BUY")
  → get_live_price("WIPRO") → executed_price
  → check cash_balance in SQLite (start: Rs 10,00,000)
  → BUY: deduct cash, insert/update positions table
  → SELL: calculate P&L, close position, credit cash
  → return order_id, status: FILLED
```

---

## Setup Guide

### Step 1 — Prerequisites

You need:
- **Claude Desktop** (not the web version — the desktop app)
- **Anaconda** or Miniconda
- **Python 3.11** (other versions may have yfinance compatibility issues on Windows)
- Internet connection during market hours for live data

### Step 2 — Create the Environment

Open Anaconda Prompt (not PowerShell — conda activate behaves differently there):

```bash
conda create -n AiMCP python=3.11 -y
conda activate AiMCP
```

### Step 3 — Install Dependencies

```bash
# Core scientific stack via conda (avoids BLAS/LAPACK linking issues on Windows)
conda install numpy pandas scipy requests python-dateutil pytz -y
conda install -c conda-forge yfinance -y

# MCP SDK
pip install mcp

# Optional: for richer news data
# pip install newsapi-python  (after getting free key at newsapi.org)
```

### Step 4 — Get the Project

```bash
git clone https://github.com/your-username/indiaSMassist-mcp.git
cd indiaSMassist-mcp
```

Or extract the zip to any folder you prefer.

### Step 5 — Configure Claude Desktop

Run the config generator from inside the project folder with your AiMCP environment active:

```bash
python generate_config.py --write
```

This writes the correct config to:
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`
- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`

If you prefer to do it manually, the config looks like this:

```json
{
  "mcpServers": {
    "indiaquant": {
      "command": "C:\\Users\\YOURNAME\\anaconda3\\envs\\AiMCP\\python.exe",
      "args": ["C:\\path\\to\\project\\server.py"],
      "env": {
        "PYTHONPATH": "C:\\path\\to\\project",
        "PYTHONUNBUFFERED": "1",
        "NEWSAPI_KEY": "",
        "ALPHAVANTAGE_KEY": ""
      }
    }
  }
}
```

Replace paths with your actual paths. The `NEWSAPI_KEY` and `ALPHAVANTAGE_KEY` are optional — leave them empty and sentiment analysis falls back to Yahoo Finance RSS automatically.

### Step 6 — Restart Claude Desktop

This is important. Claude Desktop does not hot-reload MCP config. You need to fully quit it (right-click the tray icon → Quit, not just close the window) and relaunch it.

When it's working, you'll see a small hammer icon (🔨) in the chat input area. That means MCP tools are connected.

### Step 7 — Verify

Type this in Claude Desktop:

Type in the prompt for accuracy:
'''
You are an AI agent that answers only using tools.
Rules:
1. If a user question requires external data, you MUST call the relevant tool.
2. If a tool fails or returns incomplete data, return an explicit error instead of guessing.
3. Never fabricate values such as prices, RSI, Greeks, or market statistics.
4. If data is unavailable, respond:
   ERROR: DATA_UNAVAILABLE
5. Every answer must include:
   - tool name
   - timestamp
   - source
6. Do not combine prior knowledge with tool outputs.
'''

```
What is the current Nifty 50 price?
```

You should see Claude call a tool (indicated by the tool call badge), then respond with a live price and timestamp.

### Step 8 — Optional: Add API Keys

For richer news sentiment, get free keys from:
- **NewsAPI:** https://newsapi.org — 100 requests/day free tier
- **Alpha Vantage:** https://alphavantage.co — 25 requests/day free tier

Add them to the `env` block in your Claude Desktop config, or set them as system environment variables.

---

## Running Tests

```bash
conda activate AiMCP
cd path/to/project

# Offline tests (no internet needed — cache, Black-Scholes, signals, portfolio)
python -m pytest tests/test_core.py -v -m "not live"

# Full test suite including live API calls
python -m pytest tests/test_core.py -v

# Quick validation of all 10 tools against live NSE/yfinance
python validate.py
```

The offline tests cover:
- Cache TTL, expiry, stale fallback, invalidation
- Black-Scholes: ATM delta, put-call parity, Greeks signs, edge cases, deep ITM/OTM
- Signal scoring: BUY/SELL/HOLD logic, confidence cap at 0.95
- RSI/MACD/Bollinger/EMA indicator correctness
- Portfolio: cash management, position averaging, P&L, error cases

---

## Architecture Decisions

### Why FastMCP instead of the low-level MCP Server class?

The low-level `Server` class requires you to implement `get_capabilities()`, handle tool listing, and manage the protocol handshake manually. This API changed three times across MCP SDK minor versions in 2024-2025, causing cryptic `"method not found"` errors on startup. FastMCP handles all of this internally and has stayed stable. For a tool like this — where the value is in the market data, not the protocol plumbing — FastMCP was the right call.

### Why SQLite for cache and portfolio instead of Redis?

Zero infrastructure. Redis requires a running daemon, a port, and admin rights to install as a service on Windows. SQLite is a file. It starts instantly, works offline, and is already installed with Python. For a single-user MCP server with at most a few dozen requests per minute, SQLite throughput is more than sufficient. The cache uses a `expires_at` column for TTL with a stale-data fallback via a separate `get_stale()` method — so if the NSE API goes down during market hours, you still get the last known price rather than an error.

### Why pure math for Black-Scholes instead of scipy?

`scipy.stats.norm.cdf()` is convenient, but `scipy` causes BLAS/LAPACK dynamic linking issues on Windows with conda environments when numpy and scipy are installed from different channels. The identity `norm_cdf(x) = 0.5 × (1 + erf(x/√2))` is mathematically exact — not an approximation. Python's `math.erf` implements this to machine precision (~1e-15 error). All Greeks pass put-call parity within Rs 1 in the test suite, which is the industry standard validation.

### Why is confidence capped at 0.95?

Because no signal system is certain. The composite score can mathematically reach 1.0 when all four indicators align perfectly. Reporting 100% confidence would be misleading — markets can reverse on any single piece of news regardless of how clean the technical setup looks. The cap communicates appropriate uncertainty. HOLD confidence uses a different formula that scales between 0.20 (pure neutral) and 0.80 (borderline signal), which better reflects how ambiguous a neutral reading actually is.

### Why yfinance for most data instead of NSE APIs directly?

NSE's public API is excellent for live quotes and options chains, but yfinance gives us something NSE doesn't expose cleanly for free: **historical OHLCV data**. RSI, MACD, Bollinger Bands, and EMA all need 60+ days of daily candles. yfinance fetches that in one call. The trade-off is that yfinance is technically a scraper of Yahoo Finance's internal API, not an officially supported data vendor. It works reliably during market hours and gives correct historical data — but it can break when Yahoo changes their internal endpoints without notice.

The NSEClient handles the two tools where NSE's own API is objectively better: live quotes (more accurate, lower latency than Yahoo's 15-min delay) and options chains (NSE is the primary source; Yahoo doesn't expose NSE options OI at all).

### Why is the options chain tool "best effort"?

yfinance 1.2.0 dropped NSE options support. The new `NSEClient` attempts NSE's public API first, then falls back to Yahoo's authenticated v7 endpoint via yfinance's internal session. If both fail — which can happen when NSE's Akamai layer is blocking requests aggressively — the tool returns a structured error with the live spot price and suggests using `calculate_greeks` instead. A tool that fails loudly with useful information is better than one that returns stale or fabricated data silently.

---

## Trade-offs and Known Limitations

**yfinance is not an officially supported data vendor.** It works by calling Yahoo Finance's internal APIs, which Yahoo has never published or guaranteed. The library has broken several times over the years when Yahoo changed their endpoints. For production systems that need guaranteed uptime, you would want to use a paid data vendor (Refinitiv, Bloomberg, Zerodha Kite, Upstox).

**NSE's Akamai protection can temporarily block automated requests.** If you run the scanner (which fetches 50 stocks) or validate all 10 tools back-to-back repeatedly, you may hit rate limiting. The cache reduces this significantly, but the 5-minute scanner result is cached precisely because hitting 50 tickers in rapid succession can trigger blocks.

**Options OI data is unavailable via yfinance 1.2.0.** The library dropped NSE options support in this version. The `NSEClient` works around this using NSE's own API, but that API also has anti-bot protection and can be unavailable during high-traffic periods (particularly around expiry). The `calculate_greeks` tool is always available as an alternative because it only needs the live spot price.

**The market scanner takes 20-40 seconds on a cold run.** Fetching 60 days of daily OHLCV for 50 stocks in parallel (5 workers) takes time. Results are cached for 5 minutes, so the second call is instant. The scanner is best used for batch research, not real-time monitoring.

**Outside Indian market hours (9:15am-3:30pm IST, weekdays), prices are last traded values.** Volume will be 0 or the previous session's volume. The `is_live` field in price responses indicates whether the data is from the current session.

**The virtual portfolio is stored locally in SQLite.** If you delete `data/portfolio.db`, your paper trading history is gone. There is no cloud sync.

---

## Project Structure

```
indiaSMassist-mcp/
│
├── server.py                   # Entry point — FastMCP server, 10 tools
├── nse_client.py               # NSEClient class for live price + options chain
├── generate_config.py          # Writes Claude Desktop config automatically
├── validate.py                 # Runs all 10 tools against live APIs
├── requirements.txt            # Dependencies with install instructions
├── README.md                   # This file
│
├── modules/
│   ├── cache.py                # SQLite cache with per-key TTL + stale fallback
│   ├── market_data.py          # yfinance prices, OHLCV, symbol map, retry/backoff
│   ├── signals.py              # RSI, MACD, Bollinger, EMA → weighted signal
│   ├── options.py              # Black-Scholes (pure math) + options chain
│   ├── sentiment.py            # News cascade: NewsAPI → Yahoo RSS → Alpha Vantage
│   ├── scanner.py              # Nifty 50 parallel scan + sector heatmap
│   ├── unusual_activity.py     # Volume/RSI/ATR/gap anomaly detection
│   └── portfolio.py            # Virtual paper trading, SQLite-backed
│
├── data/
│   └── portfolio.db            # Virtual portfolio (auto-created on first run)
│
└── tests/
    └── test_core.py            # 43 unit + integration tests
```

---

## The 10 Test Prompts for Claude Desktop

After setup, try each of these. The 🔧 tool call indicator should appear for each one.

```
1.  What is the current Nifty 50 price?
2.  Show me the options chain for Nifty around 24000 strike
3.  What is the news sentiment on Reliance Industries right now?
4.  Generate a trading signal for TCS on the daily timeframe
5.  Show my portfolio P&L
6.  Buy 5 shares of Infosys at market price
7.  Calculate Greeks for a Nifty 24000 CE expiring in 7 days with 18% IV
8.  Is there any unusual activity on HDFC Bank today?
9.  Scan Nifty 50 for stocks with RSI below 30
10. Show me today's sector heatmap
```

---

## Environment Variables

| Variable | Source | What it enables |
|----------|--------|----------------|
| `NEWSAPI_KEY` | newsapi.org (free, 100 req/day) | Company-specific news queries in sentiment tool |
| `ALPHAVANTAGE_KEY` | alphavantage.co (free, 25 req/day) | Tertiary news source fallback |

Both are optional. Without them, the sentiment tool uses Yahoo Finance RSS which covers most major NSE stocks.

---

## Troubleshooting

**Hammer icon not appearing in Claude Desktop**
→ Check that you fully quit Claude Desktop (tray icon → Quit) before restarting.
→ Verify the path in your config points to the correct Python executable. Run `python generate_config.py` (without `--write`) to see what it would write, and check both paths exist.

**`ModuleNotFoundError: No module named 'mcp'`**
→ Claude Desktop is using a different Python than you expect. Run `python generate_config.py --write` with your AiMCP conda environment active — it uses `sys.executable` so it writes the right path automatically.

**Tools respond but price is stale or 0**
→ This usually means yfinance is rate-limiting. Wait 30 seconds and try again. The cache will serve the last known value in the meantime.

**Options chain returns `DATA_UNAVAILABLE`**
→ NSE's Akamai layer may be blocking requests. This happens most often during heavy market activity around expiry. Use `calculate_greeks` with a manual IV estimate instead.

**Scanner takes forever or times out**
→ Normal on the first run. 50 stocks × 60-day OHLCV = a lot of data. Results are cached for 5 minutes after that. Running multiple scans back-to-back in quick succession can trigger NSE/Yahoo rate limits — wait a minute between scans.

**Server log is full of warnings**
→ Check `indiaquant.log` in the project root. Most warnings are transient API issues (rate limits, empty responses) that the retry+cache layer handles automatically. Persistent errors with no successful requests usually mean a network or path configuration issue.

---

## Acknowledgements

Data from NSE India public APIs and Yahoo Finance via yfinance. This project is for educational and research purposes. Nothing here constitutes financial advice. Paper trades are simulated and do not reflect real market execution.

---

*Built for Claude Desktop using the Model Context Protocol. All computation runs locally on your machine.*