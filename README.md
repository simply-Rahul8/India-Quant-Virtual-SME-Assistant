# IndiaQuant MCP — Production Edition v2

Indian stock market AI assistant for Claude Desktop.
10 live data tools via Model Context Protocol (stdio).
All data from free APIs. No broker account. No paid services.

---

## 1. Architecture

```
┌─────────────────────────────────────────────┐
│              Claude Desktop                 │
│  (hammer icon = MCP tools connected)        │
└──────────────────┬──────────────────────────┘
                   │ stdio JSON-RPC
                   ▼
┌─────────────────────────────────────────────┐
│              server.py (FastMCP)            │
│  10 tools registered via @mcp.tool()        │
└──┬───────┬───────┬───────┬──────┬───────────┘
   │       │       │       │      │
   ▼       ▼       ▼       ▼      ▼
market  signals options sentiment scanner
_data   .py    .py     .py      .py
.py      │      │       │        │
   │    RSI    BS      RSS     Nifty50
   │    MACD  Greeks  NewsAPI  Sector
   │    BB    MaxPain  AV      Indices
   ▼    EMA                       │
yfinance ◄──────────────────────────┘
   │
   ▼
┌──────────┐  ┌──────────────┐  ┌──────────┐
│ cache.db │  │ portfolio.db │  │ log file │
│ SQLite   │  │ SQLite       │  │ .log     │
│ TTL keys │  │ positions    │  │          │
└──────────┘  │ trades       │  └──────────┘
              │ account      │
              └──────────────┘
```

---

## 2. Module Responsibilities

**cache.py** — Persistent SQLite key-value cache. Thread-safe (Lock). Per-key TTL (30s prices, 5min OHLCV, 15min news). Stale-data fallback so tools never crash on API timeout.

**market_data.py** — yfinance wrapper. NSE symbol mapping (NIFTY→^NSEI etc). Exponential backoff retry (3 attempts: 2s/4s/8s). Returns exact documented schema with no extra fields.

**signals.py** — Pure pandas RSI, MACD, Bollinger Bands, EMA. Weighted composite score (-1 to +1) → BUY/SELL/HOLD. Confidence capped at 0.95 (no system claims 100%).

**options.py** — Black-Scholes Greeks via pure math (math.erf only, no scipy). Options chain via yfinance with authenticated session fallback. Structured error if unavailable.

**sentiment.py** — News cascade: NewsAPI → Yahoo Finance RSS → Alpha Vantage. Robust XML parser with regex fallback. Keyword scoring with 21 positive + 21 negative terms.

**scanner.py** — Nifty 50 scan with ThreadPoolExecutor(5) + random jitter. Per-symbol timestamps. Verified sector tickers (^CNXIT, ^CNXFIN etc).

**unusual_activity.py** — Volume spike (vs 20-day avg), price gap, RSI extremes, ATR volatility, 52-week proximity. Honest about data source (OHLCV, not options OI).

**portfolio.py** — SQLite virtual paper trading. Rs 10,00,000 starting cash. BUY averages up existing positions. SELL closes at live price with P&L calculation.

---

## 3. Tool Reference

| # | Tool | Required Inputs | Output Fields | Data Source | Cache TTL |
|---|------|----------------|---------------|-------------|-----------|
| 1 | get_live_price | symbol | price, change, change_pct, volume, prev_close, day_high, day_low, is_live | yfinance fast_info | 30s |
| 2 | get_options_chain | symbol, expiry? | calls[], puts[], max_pain, pcr, spot | yfinance + Yahoo v7 | 60s |
| 3 | analyze_sentiment | symbol | score, signal, headline_count, headlines[] | NewsAPI/Yahoo RSS/AV | 15min |
| 4 | generate_signal | symbol, timeframe? | signal, confidence, rsi, macd, bb_*, ema_20, ema_50, composite_score | yfinance OHLCV | 5min |
| 5 | get_portfolio_pnl | — | positions[], total_pnl, cash_balance | SQLite + yfinance | live |
| 6 | place_virtual_trade | symbol, qty, side | order_id, executed_price, status, is_live_price | yfinance + SQLite | — |
| 7 | calculate_greeks | symbol, strike, expiry_days, option_type, implied_vol | delta, gamma, theta, vega, rho, theoretical_price | pure math + live spot | — |
| 8 | detect_unusual_activity | symbol | volume_ratio, rsi, atr_pct, alerts[], overall_sentiment | yfinance OHLCV | — |
| 9 | scan_market | rsi_below/above, macd_signal, price_above/below_ema | results[] with rsi, macd, signal per symbol | yfinance OHLCV | 5min |
| 10 | get_sector_heatmap | — | sectors[] with change_pct, breadth, top_gainer | yfinance sectoral indices | 2min |

---

## 4. Setup Guide

### Step 1 — Create conda environment

```cmd
conda create -n AiMCP python=3.11 -y
conda activate AiMCP
```

### Step 2 — Install packages

```cmd
conda install numpy pandas scipy requests python-dateutil pytz -y
conda install -c conda-forge yfinance -y
pip install mcp
```

### Step 3 — Extract project files

Extract this zip to any folder, e.g.:
`C:\Users\MYSEL\Downloads\indiaSMassist-mcp\indiaSMassist-mcp\`

### Step 4 — Configure Claude Desktop

```cmd
cd C:\path\to\project
python generate_config.py --write
```

Or manually edit `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "indiaquant": {
      "command": "C:\\Users\\MYSEL\\anaconda3\\envs\\AiMCP\\python.exe",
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

### Step 5 — Restart Claude Desktop

Right-click Claude in system tray → **Quit** (not just close window).
Relaunch from Start Menu. Look for 🔨 hammer icon in chat input.

### Step 6 — Verify

In Claude Desktop chat:
```
What is the current Nifty 50 price?
```

---

## 5. Environment Variables

| Variable | Where to get | Effect |
|----------|-------------|--------|
| NEWSAPI_KEY | newsapi.org → free tier (100 req/day) | Richer news sentiment with company-specific queries |
| ALPHAVANTAGE_KEY | alphavantage.co → free tier (25 req/day) | Tertiary news source fallback |

Both optional. Server works without them (falls back to Yahoo Finance RSS).

---

## 6. Running Tests

```cmd
conda activate AiMCP
cd C:\path\to\project

# Offline tests only (no network needed — cache, Greeks, signals, portfolio)
python -m pytest tests/test_core.py -v -m "not live"

# All tests including live data (requires internet)
python -m pytest tests/test_core.py -v

# Quick validation script
python validate.py
```

Test coverage:
- 5 cache tests (set, get, expire, stale, invalidate)
- 14 Black-Scholes tests (ATM delta, put-call parity, Greeks signs, edge cases)
- 5 signal scoring tests (BUY/SELL/HOLD logic, confidence cap)
- 5 pandas indicator tests (RSI, MACD, BB, EMA)
- 10 portfolio tests (cash, positions, P&L, error cases)
- 4 live data tests (marked @pytest.mark.live)

---

## 7. Design Decisions & Trade-offs

**SQLite cache over Redis**
Zero infrastructure. No daemon. Works on Windows without admin rights. Single-user MCP server doesn't need Redis throughput. TTL via `expires_at` column, stale fallback via separate `get_stale()` method.

**Pure math Black-Scholes over scipy**
`scipy.stats` causes version conflicts on Windows+conda (BLAS/LAPACK linking). The identity `norm_cdf(x) = 0.5 * (1 + erf(x/√2))` is machine-precision accurate (~1e-15 error). No approximations. Verified against put-call parity in tests.

**FastMCP over low-level Server class**
`Server.get_capabilities()` API changed three times across minor MCP SDK versions, causing cryptic startup failures. FastMCP handles all protocol negotiation internally and remains stable.

**Confidence capped at 0.95**
No production trading system claims 100% confidence. The composite score can mathematically reach 1.0 (all indicators aligned), but a hard cap of 0.95 ensures the tool communicates appropriate uncertainty. HOLD confidence uses a different formula that scales from 0.20 (pure neutral) to 0.80 (borderline BUY/SELL).

**yfinance over paid NSE APIs**
Free, legal, no registration. Provides OHLCV history, live prices, fast_info. Trade-off: rate limiting (handled via cache + backoff), options data dropped in v1.2.0 (handled with authenticated session fallback and structured error).

**Unusual activity without options OI**
yfinance 1.2.0 dropped NSE options support for all symbols (confirmed via direct test). Tool uses OHLCV-based anomaly detection (volume spikes, price gaps, RSI extremes, ATR, 52w proximity) and is transparent about this in the `data_source` and `note` fields. This is a known data source limitation, not an implementation gap.

---

## 8. Known Limitations

| Issue | Impact | Mitigation |
|-------|--------|-----------|
| yfinance 1.2.0 dropped NSE options | get_options_chain returns structured error for all symbols | Authenticated session fallback attempted; calculate_greeks_tool works fully |
| Yahoo Finance rate limiting | 429 errors on cold start | 30s price cache + 5min OHLCV cache + exponential backoff |
| NSE market hours (9:15am-3:30pm IST) | Prices are last traded, volume=0 outside hours | `is_live` field indicates freshness |
| Full scanner takes 20-40s | Nifty50 = 50 stocks × 60-day OHLCV | 5-worker parallel fetch + 5-min cache |
| TATAMOTORS.NS 404 on yfinance | Excluded from scanner universe | Replaced with BAJAJ-AUTO in NIFTY50_SYMBOLS |
| ^CNXFINANCE 404 | Sector missing from heatmap | Fixed to ^CNXFIN (verified working) |
| Yahoo RSS sometimes empty | Sentiment returns score=0, NEUTRAL | Falls back to AV if key set; returns honest 0-headline result |

---

## 9. The 10 Test Prompts

Type each in Claude Desktop. The tool call indicator (🔧) must appear.

```
1. What is the current Nifty 50 price?
   → price, change%, volume, day high/low

2. Show the options chain for Nifty around 24000 strike
   → CE/PE table OR structured error with live spot + workaround

3. What is the news sentiment score for Reliance Industries?
   → numeric score + BULLISH/NEUTRAL/BEARISH + headlines

4. Generate a trading signal for TCS on daily timeframe
   → BUY/SELL/HOLD + confidence 0.0-0.95 + RSI + MACD

5. Show my portfolio P&L
   → positions (empty if no trades) + cash balance Rs10,00,000

6. Buy 5 shares of Infosys at market price
   → order_id + executed_price + FILLED status

7. Calculate Greeks for Nifty 24000 CE expiring in 7 days with 18% IV
   → delta ~0.52 + gamma + theta (negative) + vega + theoretical_price

8. Is there unusual activity on HDFC Bank today?
   → volume_ratio + RSI + alerts + NORMAL/ELEVATED/UNUSUAL

9. Scan Nifty 50 for stocks with RSI below 30
   → list of symbols with actual RSI values and prices

10. Show the sector heatmap
    → 14 sectors with live % change + top gainer + loser
```

---

## 10. Project Structure

```
indiaSMassist-mcp/
├── server.py                 # FastMCP entry point, 10 tool handlers
├── generate_config.py        # Auto-writes Claude Desktop config
├── validate.py               # Quick health check for all modules
├── requirements.txt          # Package list with install instructions
├── README.md                 # This file
├── indiaquant.log            # Server log (auto-created)
├── modules/
│   ├── cache.py              # SQLite cache with TTL
│   ├── market_data.py        # yfinance prices + OHLCV
│   ├── signals.py            # RSI/MACD/BB/EMA + weighted signal
│   ├── options.py            # Black-Scholes Greeks + options chain
│   ├── sentiment.py          # News sentiment cascade
│   ├── scanner.py            # Nifty50 scanner + sector heatmap
│   ├── unusual_activity.py   # Volume/RSI/ATR anomaly detection
│   └── portfolio.py          # SQLite virtual paper trading
├── data/
│   ├── portfolio.db          # Virtual portfolio (auto-created)
│   └── .gitkeep
└── tests/
    └── test_core.py          # 43 unit + integration tests
```
