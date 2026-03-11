"""
IndiaQuant MCP Server — FastMCP production edition
All 10 tools return exact schemas. No web search fallback.
"""
import sys, os

if sys.platform == "win32":
    import msvcrt
    msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    msvcrt.setmode(sys.stdin.fileno(),  os.O_BINARY)

import logging, json

_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
_LOG_FILE     = os.path.join(_PROJECT_ROOT, "indiaquant.log")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(_LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stderr),
    ],
)
logger = logging.getLogger("indiaquant-mcp")
logger.info("=" * 60)
logger.info("IndiaQuant MCP Server starting")
logger.info(f"Python: {sys.executable}")

sys.path.insert(0, _PROJECT_ROOT)

from mcp.server.fastmcp import FastMCP
logger.info("FastMCP loaded OK")

from modules.market_data    import get_live_price, get_ohlcv
from modules.signals        import generate_signal
from modules.options        import get_options_chain, black_scholes_greeks
from modules.sentiment      import analyze_sentiment
from modules.portfolio      import init_db, place_virtual_trade, get_portfolio_pnl, get_trade_history
from modules.scanner        import scan_market, get_sector_heatmap
from modules.unusual_activity import detect_unusual_activity

logger.info("All modules loaded OK")
init_db()
logger.info("Portfolio DB ready")

mcp = FastMCP("indiaquant-mcp")

def _ok(data) -> str:
    return json.dumps(data, indent=2, default=str)

def _err(tool: str, msg: str, **kw) -> str:
    logger.error(f"{tool} error: {msg}")
    return json.dumps({"error": str(msg), "tool": tool, **kw}, indent=2)


# ── Tool 1: Live price ────────────────────────────────────────────────────────
@mcp.tool()
def get_live_price_tool(symbol: str) -> str:
    """
    Get live NSE/BSE price for any stock or index.
    Returns: symbol, price, change, change_pct, volume, prev_close,
             day_high, day_low, timestamp, is_live, source.
    Examples: NIFTY, BANKNIFTY, SENSEX, RELIANCE, TCS, HDFCBANK, INFY
    """
    import json
    return json.dumps(get_live_price(symbol), indent=2)


# ── Tool 2: Options chain ─────────────────────────────────────────────────────
@mcp.tool()
def get_options_chain_tool(symbol: str, expiry: str = "") -> str:
    """
    Fetch live options chain for NSE stocks or indices.
    Returns: symbol, expiry, spot, calls[], puts[], max_pain, pcr,
             total_call_oi, total_put_oi, timestamp.
    Each call/put row: strike, ltp, oi, oi_change, volume, iv, side.
    symbol: NIFTY, BANKNIFTY, RELIANCE, HDFCBANK, TCS, INFY
    expiry: optional YYYY-MM-DD, defaults to nearest expiry
    Note: if options unavailable (yfinance limitation), returns structured
          error with live spot price and workaround instructions.
    """
    import json
    return json.dumps(get_options_chain(symbol, expiry or None), indent=2)


# ── Tool 3: Sentiment ─────────────────────────────────────────────────────────
@mcp.tool()
def analyze_sentiment_tool(symbol: str) -> str:
    """
    Analyze news sentiment for any NSE stock.
    Returns: symbol, score (-1.0 to +1.0), signal (BULLISH/NEUTRAL/BEARISH),
             headline_count, headlines[], source_used, timestamp.
    Sources: NewsAPI (if key set) → Yahoo Finance RSS → Alpha Vantage.
    Examples: RELIANCE, INFY, TCS, HDFCBANK, WIPRO
    """
    logger.info(f"[T3] analyze_sentiment({symbol})")
    try:
        return _ok(analyze_sentiment(symbol))
    except Exception as e:
        return _err("analyze_sentiment", e, symbol=symbol)


# ── Tool 4: Trading signal ────────────────────────────────────────────────────
@mcp.tool()
def generate_signal_tool(symbol: str, timeframe: str = "1D") -> str:
    """
    Generate BUY/SELL/HOLD signal with confidence score.
    All indicators (RSI, MACD, Bollinger Bands, EMA) computed from live OHLCV.
    Returns: symbol, timeframe, signal, confidence (0.0-0.95), rsi, macd,
             macd_signal, macd_histogram, bb_upper, bb_lower, bb_percent_b,
             ema_20, ema_50, price, price_vs_ema20, price_vs_ema50, atr,
             composite_score, timestamp.
    Confidence is capped at 0.95 — no system guarantees 100%.
    timeframe: 1D (default), 1W, 1H, 15m
    Examples: RELIANCE 1D, TCS 1W, HDFCBANK 1H
    """
    logger.info(f"[T4] generate_signal({symbol}, {timeframe})")
    try:
        return _ok(generate_signal(symbol, timeframe))
    except Exception as e:
        return _err("generate_signal", e, symbol=symbol)


# ── Tool 5: Portfolio P&L ─────────────────────────────────────────────────────
@mcp.tool()
def get_portfolio_pnl_tool() -> str:
    """
    Show live P&L for all open virtual paper trading positions.
    Reads from local SQLite database — NOT a real brokerage account.
    Returns: positions[], total_invested, current_value, total_pnl,
             total_pnl_pct, cash_balance, timestamp.
    Starting capital: Rs 10,00,000. Use place_virtual_trade_tool to add positions.
    """
    logger.info("[T5] get_portfolio_pnl()")
    try:
        return _ok(get_portfolio_pnl())
    except Exception as e:
        return _err("get_portfolio_pnl", e)


# ── Tool 6: Virtual trade ─────────────────────────────────────────────────────
@mcp.tool()
def place_virtual_trade_tool(symbol: str, qty: int, side: str,
                              stop_loss: float = 0.0,
                              target: float = 0.0) -> str:
    """
    Execute a virtual paper trade at live market price.
    Manages SQLite portfolio — NOT a real brokerage. Paper trading only.
    Returns: order_id, symbol, qty, side, executed_price, total_value,
             is_live_price, status (FILLED), timestamp.
    Starting cash: Rs 10,00,000. BUY reduces cash; SELL closes position.
    symbol: any NSE stock e.g. RELIANCE, TCS, INFY, WIPRO, SBIN
    qty: number of shares (must be > 0)
    side: BUY or SELL
    stop_loss: optional stop price (0 = none)
    target: optional target price (0 = none)
    """
    logger.info(f"[T6] place_virtual_trade({side} {qty} {symbol})")
    try:
        sl  = stop_loss if stop_loss > 0 else None
        tgt = target    if target    > 0 else None
        return _ok(place_virtual_trade(symbol, qty, side.upper(), stop_loss=sl, target=tgt))
    except Exception as e:
        return _err("place_virtual_trade", e, symbol=symbol)


# ── Tool 7: Greeks ────────────────────────────────────────────────────────────
@mcp.tool()
def calculate_greeks_tool(symbol: str, strike: float, expiry_days: int,
                           option_type: str = "CE",
                           implied_vol: float = 0.18) -> str:
    """
    Calculate Black-Scholes Greeks for any option contract.
    Spot price fetched live from yfinance. Greeks via pure math (math.erf).
    Returns: symbol, spot, strike, expiry_days, option_type, implied_vol_pct,
             greeks {delta, gamma, theta, vega, rho, theoretical_price}.
    symbol: underlying e.g. NIFTY, RELIANCE, HDFCBANK
    strike: strike price in INR e.g. 24000
    expiry_days: days to expiry e.g. 7, 14, 30
    option_type: CE (call) or PE (put)
    implied_vol: IV as decimal e.g. 0.18 = 18% IV
    Risk-free rate: 6.5% (RBI repo rate approximation)
    """
    logger.info(f"[T7] calculate_greeks({symbol}, {strike}, {option_type}, {expiry_days}d, IV={implied_vol*100:.0f}%)")
    try:
        spot_data = get_live_price(symbol)
        S  = spot_data["price"]
        T  = max(expiry_days, 1) / 365.0
        g  = black_scholes_greeks(S, strike, T, 0.065, implied_vol, option_type.upper())
        return _ok({
            "symbol":          symbol.upper(),
            "spot":            S,
            "strike":          strike,
            "expiry_days":     expiry_days,
            "option_type":     option_type.upper(),
            "implied_vol_pct": round(implied_vol * 100, 1),
            "greeks":          g,
            "timestamp":       __import__("datetime").datetime.now(
                               __import__("pytz").timezone("Asia/Kolkata")).isoformat(),
        })
    except Exception as e:
        return _err("calculate_greeks", e, symbol=symbol)


# ── Tool 8: Unusual activity ──────────────────────────────────────────────────
@mcp.tool()
def detect_unusual_activity_tool(symbol: str) -> str:
    """
    Detect unusual market activity using price and volume analysis.
    Returns: symbol, price, change_pct, rsi, volume_today, volume_avg_20d,
             volume_ratio, atr_14, atr_pct, high_52w, low_52w,
             pct_from_52w_high, pct_from_52w_low, alerts[], alert_count,
             overall_sentiment (NORMAL/ELEVATED/UNUSUAL), data_source, timestamp.
    Alerts: VOLUME_SPIKE, PRICE_GAP, RSI_OVERBOUGHT/OVERSOLD,
            NEAR_52W_HIGH/LOW, HIGH_VOLATILITY.
    Note: Uses OHLCV data (options OI unavailable via free APIs).
    Examples: HDFCBANK, RELIANCE, INFY, TATASTEEL
    """
    logger.info(f"[T8] detect_unusual_activity({symbol})")
    try:
        return _ok(detect_unusual_activity(symbol))
    except Exception as e:
        return _err("detect_unusual_activity", e, symbol=symbol)


# ── Tool 9: Market scanner ────────────────────────────────────────────────────
@mcp.tool()
def scan_market_tool(rsi_below: float = 0.0, rsi_above: float = 0.0,
                     macd_signal: str = "",
                     price_above_ema: int = 0,
                     price_below_ema: int = 0,
                     universe: str = "nifty50") -> str:
    """
    Scan Nifty 50 stocks with live technical filters.
    All indicators computed locally from yfinance OHLCV — no cached values.
    Returns: filter, universe, universe_size, matched, results[], scan_timestamp.
    Each result: symbol, price, rsi, macd, histogram, signal, data_ts.
    Filter options (set only the ones you need):
      rsi_below=30  → oversold stocks (RSI under 30)
      rsi_above=70  → overbought stocks (RSI over 70)
      macd_signal=BUY  → MACD bullish crossover
      macd_signal=SELL → MACD bearish crossover
      price_above_ema=50 → price above 50-day EMA
      price_below_ema=200 → price below 200-day EMA
    Takes 20-40 seconds for full universe scan.
    """
    logger.info(f"[T9] scan_market(rsi_below={rsi_below}, rsi_above={rsi_above}, macd={macd_signal})")
    try:
        criteria = {"universe": universe}
        if rsi_below       > 0:  criteria["rsi_below"]       = rsi_below
        if rsi_above       > 0:  criteria["rsi_above"]       = rsi_above
        if macd_signal:           criteria["macd_signal"]     = macd_signal
        if price_above_ema > 0:  criteria["price_above_ema"] = price_above_ema
        if price_below_ema > 0:  criteria["price_below_ema"] = price_below_ema
        return _ok(scan_market(criteria))
    except Exception as e:
        return _err("scan_market", e)


# ── Tool 10: Sector heatmap ───────────────────────────────────────────────────
@mcp.tool()
def get_sector_heatmap_tool() -> str:
    """
    Live % change for all 14 NSE sectoral indices.
    Returns: date, sectors[] (name, change_pct, price, source),
             top_gainer, top_loser, breadth {advancing, declining, unchanged},
             source, timestamp.
    Sectors: IT, Bank, Auto, Pharma, FMCG, Metal, Realty, Energy,
             Infra, Media, PSU Bank, FinServ, MidCap, Nifty50.
    Data source: yfinance NSE sectoral index tickers (^CNXIT, ^NSEBANK etc.)
    """
    logger.info("[T10] get_sector_heatmap()")
    try:
        return _ok(get_sector_heatmap())
    except Exception as e:
        return _err("get_sector_heatmap", e)


if __name__ == "__main__":
    logger.info("Starting FastMCP stdio loop")
    mcp.run(transport="stdio")
