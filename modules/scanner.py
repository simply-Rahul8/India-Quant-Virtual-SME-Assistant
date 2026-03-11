"""
modules/scanner.py — Market scanner + sector heatmap
Scans Nifty 50 universe using ThreadPoolExecutor(5) with jitter.
Sector heatmap uses live NSE sectoral index prices.
"""
import time, logging, random
from datetime import datetime
import concurrent.futures
import pytz
import yfinance as yf
from modules.cache import get_cache, TTL_SECTOR, TTL_SCANNER
from modules.market_data import get_ohlcv, get_live_price, retry_with_backoff
from modules.signals import compute_rsi, compute_macd, compute_ema

logger = logging.getLogger(__name__)
IST    = pytz.timezone("Asia/Kolkata")
_cache = get_cache()

# Verified yfinance-working Nifty 50 symbols (TATAMOTORS removed — 404 on yfinance)
NIFTY50_SYMBOLS = [
    "RELIANCE","TCS","HDFCBANK","INFY","ICICIBANK","HINDUNILVR","KOTAKBANK","LT",
    "SBIN","BAJFINANCE","BHARTIARTL","AXISBANK","ASIANPAINT","MARUTI","NESTLEIND",
    "WIPRO","ULTRACEMCO","TITAN","POWERGRID","NTPC","SUNPHARMA","TECHM","HCLTECH",
    "INDUSINDBK","ONGC","COALINDIA","DIVISLAB","CIPLA","BAJAJFINSV","DRREDDY",
    "EICHERMOT","HEROMOTOCO","ADANIENT","ADANIPORTS","BPCL","GRASIM","HINDALCO",
    "JSWSTEEL","M&M","TATASTEEL","TATACONSUM","UPL","VEDL","ITC","BAJAJ-AUTO",
    "BRITANNIA","SHRIRAMFIN","LTIM","TRENT","COALINDIA",
]

# Verified live NSE sectoral index tickers
_SECTOR_INDICES = {
    "IT":       "^CNXIT",
    "Bank":     "^NSEBANK",
    "Auto":     "^CNXAUTO",
    "Pharma":   "^CNXPHARMA",
    "FMCG":     "^CNXFMCG",
    "Metal":    "^CNXMETAL",
    "Realty":   "^CNXREALTY",
    "Energy":   "^CNXENERGY",
    "Infra":    "^CNXINFRA",
    "Media":    "^CNXMEDIA",
    "PSU Bank": "^CNXPSUBANK",
    "FinServ":  "^CNXFIN",
    "MidCap":   "^NSEMDCP50",
    "Nifty50":  "^NSEI",
}

def scan_market(filter_criteria: dict) -> dict:
    """
    Scan Nifty 50 with technical filters.
    Returns per-symbol RSI, MACD, price with individual timestamps.
    """
    key    = f"scan:{sorted(filter_criteria.items())}"
    cached = _cache.get(key)
    if cached: return cached

    rsi_below       = filter_criteria.get("rsi_below")
    rsi_above       = filter_criteria.get("rsi_above")
    macd_sig        = filter_criteria.get("macd_signal","").upper()
    price_above_ema = filter_criteria.get("price_above_ema")
    price_below_ema = filter_criteria.get("price_below_ema")
    symbols         = NIFTY50_SYMBOLS

    results = []

    def _analyze(sym):
        time.sleep(random.uniform(0.1, 0.5))
        try:
            df     = get_ohlcv(sym, period="60d", interval="1d")
            if df is None or len(df) < 20: return None
            closes = df["Close"]
            price  = round(float(closes.iloc[-1]), 2)
            rsi    = compute_rsi(closes)
            macd   = compute_macd(closes)
            signal = ("BUY"  if macd["histogram"] > 0 and macd["macd"] > macd["signal"]
                      else "SELL" if macd["histogram"] < 0 and macd["macd"] < macd["signal"]
                      else "HOLD")

            if rsi_below is not None and rsi >= float(rsi_below): return None
            if rsi_above is not None and rsi <= float(rsi_above): return None
            if macd_sig and signal != macd_sig: return None
            if price_above_ema is not None:
                ema = compute_ema(closes, int(price_above_ema))
                if price <= ema: return None
            if price_below_ema is not None:
                ema = compute_ema(closes, int(price_below_ema))
                if price >= ema: return None

            return {
                "symbol":    sym,
                "price":     price,
                "rsi":       rsi,
                "macd":      macd["macd"],
                "histogram": macd["histogram"],
                "signal":    signal,
                "data_ts":   datetime.now(IST).isoformat(),
            }
        except Exception as e:
            logger.debug(f"scan skip {sym}: {e}")
            return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        futures = {ex.submit(_analyze, sym): sym for sym in symbols}
        for f in concurrent.futures.as_completed(futures):
            r = f.result()
            if r: results.append(r)

    if rsi_below is not None: results.sort(key=lambda x: x["rsi"])
    elif rsi_above is not None: results.sort(key=lambda x: x["rsi"], reverse=True)

    result = {
        "filter":         filter_criteria,
        "universe":       "nifty50",
        "universe_size":  len(symbols),
        "matched":        len(results),
        "results":        results,
        "scan_timestamp": datetime.now(IST).isoformat(),
        "source":         "yfinance_ohlcv",
    }
    _cache.set(key, result, TTL_SCANNER)
    return result

def get_sector_heatmap() -> dict:
    """
    Live % change for all NSE sectoral indices.
    Source: yfinance fast_info per sector ticker.
    """
    key    = "sector_heatmap"
    cached = _cache.get(key)
    if cached: return cached

    sectors_data = []

    def _fetch_sector(name, yf_sym):
        time.sleep(random.uniform(0.0, 0.3))
        try:
            def _get():
                fi    = yf.Ticker(yf_sym).fast_info
                price = float(getattr(fi, "last_price",     0) or 0)
                prev  = float(getattr(fi, "previous_close", 0) or 0)
                if price <= 0 or prev <= 0:
                    hist = yf.Ticker(yf_sym).history(period="5d", interval="1d")
                    if not hist.empty:
                        price = float(hist["Close"].iloc[-1])
                        prev  = float(hist["Close"].iloc[-2]) if len(hist) >= 2 else price
                return price, prev

            price, prev = retry_with_backoff(_get, max_attempts=2, base_delay=2)
            chg = round((price - prev) / prev * 100, 2) if prev > 0 else 0.0
            return {"name": name, "change_pct": chg, "price": round(price, 2),
                    "source": yf_sym}
        except Exception as e:
            logger.warning(f"Sector {name}: {e}")
            return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        futures = {ex.submit(_fetch_sector, n, s): n for n, s in _SECTOR_INDICES.items()}
        for f in concurrent.futures.as_completed(futures):
            r = f.result()
            if r: sectors_data.append(r)

    sectors_data.sort(key=lambda x: x["change_pct"], reverse=True)
    advancing = sum(1 for s in sectors_data if s["change_pct"] >  0.05)
    declining = sum(1 for s in sectors_data if s["change_pct"] < -0.05)

    result = {
        "date":       datetime.now(IST).strftime("%Y-%m-%d"),
        "sectors":    sectors_data,
        "top_gainer": sectors_data[0]["name"]  if sectors_data else "N/A",
        "top_loser":  sectors_data[-1]["name"] if sectors_data else "N/A",
        "breadth":    {"advancing": advancing, "declining": declining,
                       "unchanged": len(sectors_data) - advancing - declining},
        "source":     "yfinance_nse_sectoral_indices",
        "timestamp":  datetime.now(IST).isoformat(),
    }
    _cache.set(key, result, TTL_SECTOR)
    return result
