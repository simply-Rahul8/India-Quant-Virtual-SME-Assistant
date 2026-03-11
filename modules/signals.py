"""
modules/signals.py — Technical indicators + BUY/SELL/HOLD signal
All indicators computed from raw OHLCV via pure pandas.
Confidence capped at 0.95 (no system returns 100% confidence).
"""
import logging
from datetime import datetime
import pandas as pd
import pytz
from modules.market_data import get_ohlcv, get_live_price

logger = logging.getLogger(__name__)
IST = pytz.timezone("Asia/Kolkata")

def compute_rsi(closes: pd.Series, period: int = 14) -> float:
    delta = closes.diff()
    gain  = delta.clip(lower=0).rolling(window=period).mean()
    loss  = (-delta.clip(upper=0)).rolling(window=period).mean()
    rs    = gain / loss.replace(0, float("nan"))
    rsi   = 100 - (100 / (1 + rs))
    vals  = rsi.dropna()
    return round(float(vals.iloc[-1]), 2) if not vals.empty else 50.0

def compute_macd(closes: pd.Series, fast=12, slow=26, signal=9) -> dict:
    ema_f  = closes.ewm(span=fast,   adjust=False).mean()
    ema_s  = closes.ewm(span=slow,   adjust=False).mean()
    macd   = ema_f - ema_s
    sig    = macd.ewm(span=signal, adjust=False).mean()
    hist   = macd - sig
    return {
        "macd":      round(float(macd.iloc[-1]), 4),
        "signal":    round(float(sig.iloc[-1]),  4),
        "histogram": round(float(hist.iloc[-1]), 4),
    }

def compute_bollinger_bands(closes: pd.Series, period=20, std_dev=2) -> dict:
    mid   = closes.rolling(period).mean()
    sigma = closes.rolling(period).std()
    upper = mid + std_dev * sigma
    lower = mid - std_dev * sigma
    m, u, l = float(mid.dropna().iloc[-1]), float(upper.dropna().iloc[-1]), float(lower.dropna().iloc[-1])
    bw    = u - l
    price = float(closes.iloc[-1])
    pb    = (price - l) / bw if bw > 0 else 0.5
    return {"upper": round(u,2), "middle": round(m,2), "lower": round(l,2),
            "bandwidth": round(bw,2), "percent_b": round(pb,4)}

def compute_ema(closes: pd.Series, period: int) -> float:
    return round(float(closes.ewm(span=period, adjust=False).mean().iloc[-1]), 2)

def compute_atr(df: pd.DataFrame, period=14) -> float:
    prev = df["Close"].shift(1)
    tr   = pd.concat([df["High"]-df["Low"],
                      (df["High"]-prev).abs(),
                      (df["Low"] -prev).abs()], axis=1).max(axis=1)
    return round(float(tr.rolling(period).mean().iloc[-1]), 2)

_TIMEFRAME_MAP = {
    "1D": ("60d","1d"), "1d": ("60d","1d"),
    "1W": ("1y","1wk"), "1w": ("1y","1wk"),
    "1H": ("7d","1h"),  "1h": ("7d","1h"),
    "15m":("5d","15m"),
}

def generate_signal(symbol: str, timeframe: str = "1D") -> dict:
    """
    Returns EXACT schema:
    {symbol, timeframe, signal, confidence, rsi, macd, macd_signal,
     macd_histogram, bb_upper, bb_lower, bb_percent_b, ema_20, ema_50,
     price, price_vs_ema20, price_vs_ema50, atr, timestamp}
    """
    period, interval = _TIMEFRAME_MAP.get(timeframe, ("60d","1d"))
    df = get_ohlcv(symbol, period=period, interval=interval)
    if len(df) < 26:
        raise ValueError(f"Insufficient data for {symbol}: {len(df)} bars (need 26+)")

    closes = df["Close"]
    price  = round(float(closes.iloc[-1]), 2)
    rsi    = compute_rsi(closes)
    macd   = compute_macd(closes)
    bb     = compute_bollinger_bands(closes)
    ema20  = compute_ema(closes, 20)
    ema50  = compute_ema(closes, 50)
    atr    = compute_atr(df)

    mh, mv, ms = macd["histogram"], macd["macd"], macd["signal"]
    pb = bb["percent_b"]

    # ── Scoring (each in -1.0 to +1.0) ──────────────────────────────────────
    rsi_score  = (1.0 if rsi<30 else 0.5 if rsi<40 else -1.0 if rsi>70 else -0.5 if rsi>60 else 0.0)
    macd_score = (1.0 if mh>0 and mv>ms else 0.5 if mh>0 else -1.0 if mh<0 and mv<ms else -0.5 if mh<0 else 0.0)
    bb_score   = (1.0 if pb<0.20 else 0.5 if pb<0.35 else -1.0 if pb>0.80 else -0.5 if pb>0.65 else 0.0)
    ema_score  = (1.0 if price>ema20 and price>ema50 else 0.5 if price>ema20
                  else -1.0 if price<ema20 and price<ema50 else -0.5 if price<ema20 else 0.0)

    composite  = rsi_score*0.30 + macd_score*0.35 + bb_score*0.20 + ema_score*0.15

    # ── Map composite → signal + confidence (capped at 0.95) ─────────────────
    if composite >= 0.3:
        signal     = "BUY"
        confidence = round(min(composite, 0.95), 4)
    elif composite <= -0.3:
        signal     = "SELL"
        confidence = round(min(abs(composite), 0.95), 4)
    else:
        signal     = "HOLD"
        # How far from neutral: 0=pure neutral(low conf), 0.3=borderline(high conf)
        confidence = round(min(abs(composite) / 0.3 * 0.60 + 0.20, 0.80), 4)

    return {
        "symbol":         symbol.upper(),
        "timeframe":      timeframe,
        "signal":         signal,
        "confidence":     confidence,
        "rsi":            rsi,
        "macd":           macd["macd"],
        "macd_signal":    macd["signal"],
        "macd_histogram": macd["histogram"],
        "bb_upper":       bb["upper"],
        "bb_lower":       bb["lower"],
        "bb_percent_b":   pb,
        "ema_20":         ema20,
        "ema_50":         ema50,
        "price":          price,
        "price_vs_ema20": "ABOVE" if price > ema20 else "BELOW",
        "price_vs_ema50": "ABOVE" if price > ema50 else "BELOW",
        "atr":            atr,
        "composite_score":round(composite, 4),
        "timestamp":      datetime.now(IST).isoformat(),
    }
