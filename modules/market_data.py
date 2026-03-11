"""
modules/market_data.py — Live prices + OHLCV via yfinance
Schema is exact: only documented fields returned.
Retry: 3 attempts with 2s/4s/8s backoff. Stale cache fallback.
"""
import time, logging
import pandas as pd
import pytz
import yfinance as yf
from datetime import datetime
from modules.cache import get_cache, TTL_LIVE_PRICE, TTL_OHLCV_DAILY

logger = logging.getLogger(__name__)
IST    = pytz.timezone("Asia/Kolkata")
_cache = get_cache()

# ── Symbol map ────────────────────────────────────────────────────────────────
_SYMBOL_MAP = {
    # Indices
    "NIFTY":"^NSEI","NIFTY50":"^NSEI","NIFTY 50":"^NSEI",
    "BANKNIFTY":"^NSEBANK","BANK NIFTY":"^NSEBANK","NIFTYBANK":"^NSEBANK",
    "SENSEX":"^BSESN","FINNIFTY":"^CNXFIN",
    # Nifty 50
    "RELIANCE":"RELIANCE.NS","TCS":"TCS.NS","HDFCBANK":"HDFCBANK.NS",
    "INFY":"INFY.NS","ICICIBANK":"ICICIBANK.NS","HINDUNILVR":"HINDUNILVR.NS",
    "KOTAKBANK":"KOTAKBANK.NS","LT":"LT.NS","SBIN":"SBIN.NS",
    "BAJFINANCE":"BAJFINANCE.NS","BHARTIARTL":"BHARTIARTL.NS","AXISBANK":"AXISBANK.NS",
    "ASIANPAINT":"ASIANPAINT.NS","MARUTI":"MARUTI.NS","NESTLEIND":"NESTLEIND.NS",
    "WIPRO":"WIPRO.NS","ULTRACEMCO":"ULTRACEMCO.NS","TITAN":"TITAN.NS",
    "POWERGRID":"POWERGRID.NS","NTPC":"NTPC.NS","SUNPHARMA":"SUNPHARMA.NS",
    "TECHM":"TECHM.NS","HCLTECH":"HCLTECH.NS","INDUSINDBK":"INDUSINDBK.NS",
    "ONGC":"ONGC.NS","COALINDIA":"COALINDIA.NS","DIVISLAB":"DIVISLAB.NS",
    "CIPLA":"CIPLA.NS","BAJAJFINSV":"BAJAJFINSV.NS","DRREDDY":"DRREDDY.NS",
    "EICHERMOT":"EICHERMOT.NS","HEROMOTOCO":"HEROMOTOCO.NS","ADANIENT":"ADANIENT.NS",
    "ADANIPORTS":"ADANIPORTS.NS","BPCL":"BPCL.NS","GRASIM":"GRASIM.NS",
    "HINDALCO":"HINDALCO.NS","JSWSTEEL":"JSWSTEEL.NS","M&M":"M&M.NS",
    "TATASTEEL":"TATASTEEL.NS","TATACONSUM":"TATACONSUM.NS","UPL":"UPL.NS",
    "VEDL":"VEDL.NS","ITC":"ITC.NS","BAJAJ-AUTO":"BAJAJ-AUTO.NS",
    "BRITANNIA":"BRITANNIA.NS","SHRIRAMFIN":"SHRIRAMFIN.NS","LTIM":"LTIM.NS",
    "TRENT":"TRENT.NS","CHOLAFIN":"CHOLAFIN.NS","DLF":"DLF.NS",
    "GODREJPROP":"GODREJPROP.NS","LUPIN":"LUPIN.NS","NMDC":"NMDC.NS",
    "HDFCLIFE":"HDFCLIFE.NS","SBILIFE":"SBILIFE.NS",
}

def to_yf_symbol(symbol: str) -> str:
    s = symbol.upper().strip()
    if s in _SYMBOL_MAP: return _SYMBOL_MAP[s]
    if s.startswith("^") or s.endswith(".NS") or s.endswith(".BO"): return s
    return f"{s}.NS"

def _now_ist() -> str:
    return datetime.now(IST).isoformat()

def retry_with_backoff(func, max_attempts=3, base_delay=2.0):
    last_exc = None
    for attempt in range(max_attempts):
        try:
            return func()
        except Exception as e:
            last_exc = e
            delay = base_delay * (2 ** attempt)
            is_rate = any(x in str(e) for x in ["429","Too Many","rate","Unauthorized"])
            if is_rate: delay *= 2
            logger.warning(f"Attempt {attempt+1}/{max_attempts} failed: {e}. Retry {delay}s")
            time.sleep(delay)
    raise last_exc

# ── EXACT SCHEMA: get_live_price ──────────────────────────────────────────────
def get_live_price(symbol: str) -> dict:
    """
    Returns EXACT schema:
    {symbol, price, change, change_pct, volume, prev_close,
     day_high, day_low, timestamp, is_live, source}
    """
    sym   = symbol.upper().strip()
    key   = f"price:{sym}"
    cached = _cache.get(key)
    if cached: return cached

    def _fetch():
        yf_sym = to_yf_symbol(sym)
        ticker = yf.Ticker(yf_sym)
        fi     = ticker.fast_info

        price      = float(getattr(fi, "last_price",     0) or 0)
        prev_close = float(getattr(fi, "previous_close", 0) or 0)
        day_high   = float(getattr(fi, "day_high",       0) or 0)
        day_low    = float(getattr(fi, "day_low",        0) or 0)
        volume     = int(  getattr(fi, "last_volume",    0) or 0)

        # Fallback to history if fast_info gives zeros
        if price <= 0:
            hist = ticker.history(period="5d", interval="1d")
            if hist.empty: raise ValueError(f"No data for {yf_sym}")
            price      = float(hist["Close"].iloc[-1])
            prev_close = float(hist["Close"].iloc[-2]) if len(hist) >= 2 else price
            day_high   = float(hist["High"].iloc[-1])
            day_low    = float(hist["Low"].iloc[-1])
            volume     = int(hist["Volume"].iloc[-1])

        if prev_close <= 0: prev_close = price
        change     = round(price - prev_close, 2)
        change_pct = round(change / prev_close * 100, 2) if prev_close > 0 else 0.0

        # EXACT schema — no extra fields
        return {
            "symbol":     sym,
            "price":      round(price,      2),
            "change":     change,
            "change_pct": change_pct,
            "volume":     volume,
            "prev_close": round(prev_close, 2),
            "day_high":   round(day_high,   2),
            "day_low":    round(day_low,    2),
            "timestamp":  _now_ist(),
            "is_live":    True,
            "source":     "yfinance",
        }

    try:
        result = retry_with_backoff(_fetch)
        _cache.set(key, result, TTL_LIVE_PRICE)
        return result
    except Exception as e:
        stale = _cache.get_stale(key)
        if stale:
            stale["is_live"]   = False
            stale["timestamp"] = _now_ist()
            return stale
        raise ValueError(f"Cannot fetch price for {sym}: {e}")

# ── OHLCV ─────────────────────────────────────────────────────────────────────
def get_ohlcv(symbol: str, period="60d", interval="1d") -> pd.DataFrame:
    sym = symbol.upper().strip()
    key = f"ohlcv:{sym}:{period}:{interval}"
    cached = _cache.get(key)
    if cached:
        df = pd.DataFrame(cached["rows"], columns=["Open","High","Low","Close","Volume"])
        df.index = pd.to_datetime(cached["index"])
        return df

    def _fetch():
        yf_sym = to_yf_symbol(sym)
        hist   = yf.Ticker(yf_sym).history(period=period, interval=interval)
        if hist.empty: raise ValueError(f"Empty OHLCV for {yf_sym}")
        hist = hist.dropna(subset=["Close"])
        if hist.index.tzinfo is not None:
            hist.index = hist.index.tz_convert(IST)
        else:
            hist.index = hist.index.tz_localize("UTC").tz_convert(IST)
        return hist[["Open","High","Low","Close","Volume"]]

    try:
        df = retry_with_backoff(_fetch)
        _cache.set(key, {"rows": df.values.tolist(), "index": [str(i) for i in df.index]}, TTL_OHLCV_DAILY)
        return df
    except Exception as e:
        stale = _cache.get_stale(key)
        if stale:
            df = pd.DataFrame(stale["rows"], columns=["Open","High","Low","Close","Volume"])
            df.index = pd.to_datetime(stale["index"])
            return df
        raise ValueError(f"Cannot fetch OHLCV for {sym}: {e}")
