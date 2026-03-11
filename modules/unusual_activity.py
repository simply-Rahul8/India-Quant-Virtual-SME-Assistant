"""
modules/unusual_activity.py — Unusual market activity detection
Uses yfinance OHLCV + volume (options data unavailable via free APIs).
Detects: volume spikes, price gaps, RSI extremes, ATR breakouts, 52w proximity.
"""
import logging
from datetime import datetime
import pandas as pd
import pytz
from modules.market_data import get_ohlcv, get_live_price
from modules.signals import compute_rsi

logger = logging.getLogger(__name__)
IST = pytz.timezone("Asia/Kolkata")

def detect_unusual_activity(symbol: str) -> dict:
    """
    Returns EXACT schema:
    {symbol, price, change_pct, rsi, volume_vs_avg, volume_ratio,
     high_52w, low_52w, pct_from_52w_high, atr_pct,
     alerts[], alert_count, overall_sentiment, data_source, timestamp}
    """
    df   = get_ohlcv(symbol, period="60d", interval="1d")
    live = get_live_price(symbol)

    if df is None or len(df) < 20:
        raise ValueError(f"Insufficient OHLCV data for {symbol}")

    price      = live["price"]
    change_pct = live["change_pct"]
    closes     = df["Close"]
    volumes    = df["Volume"]
    highs      = df["High"]
    lows       = df["Low"]

    # ── Volume analysis ───────────────────────────────────────────────────────
    avg_vol_20  = float(volumes.iloc[-21:-1].mean())
    today_vol   = float(volumes.iloc[-1])
    vol_ratio   = round(today_vol / avg_vol_20, 2) if avg_vol_20 > 0 else 1.0

    # ── ATR ───────────────────────────────────────────────────────────────────
    prev = closes.shift(1)
    tr   = pd.concat([highs - lows,
                      (highs - prev).abs(),
                      (lows  - prev).abs()], axis=1).max(axis=1)
    atr_14  = float(tr.rolling(14).mean().iloc[-1])
    atr_pct = round(atr_14 / price * 100, 2) if price > 0 else 0.0

    # ── Price gap ─────────────────────────────────────────────────────────────
    prev_c  = float(closes.iloc[-2]) if len(closes) >= 2 else price
    gap_pct = round((price - prev_c) / prev_c * 100, 2) if prev_c > 0 else 0.0

    # ── RSI ───────────────────────────────────────────────────────────────────
    rsi = compute_rsi(closes)

    # ── 52-week range ─────────────────────────────────────────────────────────
    high_52w       = round(float(highs.max()), 2)
    low_52w        = round(float(lows.min()),  2)
    pct_from_high  = round((price - high_52w) / high_52w * 100, 2) if high_52w > 0 else 0.0
    pct_from_low   = round((price - low_52w)  / low_52w  * 100, 2) if low_52w  > 0 else 0.0

    # ── Build alerts ──────────────────────────────────────────────────────────
    alerts = []

    if vol_ratio >= 5.0:
        alerts.append({"type":"VOLUME_SPIKE","severity":"HIGH",
                        "detail":f"Volume {vol_ratio:.1f}x the 20-day average"})
    elif vol_ratio >= 3.0:
        alerts.append({"type":"VOLUME_SPIKE","severity":"MEDIUM",
                        "detail":f"Volume {vol_ratio:.1f}x the 20-day average"})
    elif vol_ratio >= 2.0:
        alerts.append({"type":"ELEVATED_VOLUME","severity":"LOW",
                        "detail":f"Volume {vol_ratio:.1f}x the 20-day average"})

    if abs(gap_pct) >= 4.0:
        alerts.append({"type":"PRICE_GAP","severity":"HIGH",
                        "detail":f"Price gap {gap_pct:+.2f}% from previous close"})
    elif abs(gap_pct) >= 2.0:
        alerts.append({"type":"PRICE_GAP","severity":"MEDIUM",
                        "detail":f"Price gap {gap_pct:+.2f}% from previous close"})

    if rsi >= 80:
        alerts.append({"type":"RSI_EXTREME_OVERBOUGHT","severity":"HIGH",
                        "detail":f"RSI {rsi:.1f} — extreme overbought"})
    elif rsi >= 70:
        alerts.append({"type":"RSI_OVERBOUGHT","severity":"MEDIUM",
                        "detail":f"RSI {rsi:.1f} — overbought"})
    elif rsi <= 20:
        alerts.append({"type":"RSI_EXTREME_OVERSOLD","severity":"HIGH",
                        "detail":f"RSI {rsi:.1f} — extreme oversold"})
    elif rsi <= 30:
        alerts.append({"type":"RSI_OVERSOLD","severity":"MEDIUM",
                        "detail":f"RSI {rsi:.1f} — oversold"})

    if pct_from_high >= -1.5:
        alerts.append({"type":"NEAR_52W_HIGH","severity":"LOW",
                        "detail":f"Within {abs(pct_from_high):.1f}% of 52w high Rs{high_52w}"})
    elif pct_from_low <= 1.5:
        alerts.append({"type":"NEAR_52W_LOW","severity":"LOW",
                        "detail":f"Within {pct_from_low:.1f}% of 52w low Rs{low_52w}"})

    if atr_pct >= 3.0:
        alerts.append({"type":"HIGH_VOLATILITY","severity":"LOW",
                        "detail":f"ATR {atr_14:.2f} = {atr_pct:.1f}% of price"})

    high_alerts = sum(1 for a in alerts if a["severity"] == "HIGH")
    overall = ("UNUSUAL"  if high_alerts >= 1 or len(alerts) >= 3
               else "ELEVATED" if len(alerts) >= 1
               else "NORMAL")

    return {
        "symbol":            symbol.upper(),
        "price":             round(price, 2),
        "change_pct":        round(change_pct, 2),
        "rsi":               rsi,
        "volume_today":      int(today_vol),
        "volume_avg_20d":    int(avg_vol_20),
        "volume_ratio":      vol_ratio,
        "atr_14":            round(atr_14, 2),
        "atr_pct":           atr_pct,
        "high_52w":          high_52w,
        "low_52w":           low_52w,
        "pct_from_52w_high": pct_from_high,
        "pct_from_52w_low":  pct_from_low,
        "alerts":            alerts,
        "alert_count":       len(alerts),
        "overall_sentiment": overall,
        "data_source":       "yfinance_ohlcv_volume",
        "note":              "Options OI-based detection unavailable (yfinance 1.2.0 dropped NSE options)",
        "timestamp":         datetime.now(IST).isoformat(),
    }
