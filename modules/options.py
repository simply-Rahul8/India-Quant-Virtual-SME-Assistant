"""
modules/options.py — Black-Scholes Greeks (pure math) + Options chain
Options chain: attempts yfinance, then Yahoo Finance v8 direct API.
yfinance 1.2.0 dropped NSE options — we use yfinance's internal session
to call the authenticated Yahoo endpoint directly.
"""
import math, logging, time
from datetime import datetime
from typing import Optional
import pytz
import yfinance as yf
from modules.cache import get_cache, TTL_OPTIONS_CHAIN
from modules.market_data import to_yf_symbol, get_live_price, retry_with_backoff

logger = logging.getLogger(__name__)
IST    = pytz.timezone("Asia/Kolkata")
_cache = get_cache()

# ── Pure math Black-Scholes (math module only) ────────────────────────────────

def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

def norm_pdf(x: float) -> float:
    return (1.0 / math.sqrt(2.0 * math.pi)) * math.exp(-0.5 * x * x)

def black_scholes_greeks(S: float, K: float, T: float, r: float,
                         sigma: float, option_type: str = "CE") -> dict:
    """
    Exact Black-Scholes implementation using math.erf only.
    S=spot, K=strike, T=years to expiry, r=risk-free rate, sigma=IV decimal
    Returns: {delta, gamma, theta, vega, rho, theoretical_price}
    """
    if T <= 0:     raise ValueError("Option has expired (T <= 0)")
    if sigma <= 0: raise ValueError("sigma must be positive")
    if S <= 0 or K <= 0: raise ValueError("S and K must be positive")

    sqrt_T   = math.sqrt(T)
    d1       = (math.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * sqrt_T)
    d2       = d1 - sigma * sqrt_T
    discount = math.exp(-r * T)
    gamma    = norm_pdf(d1) / (S * sigma * sqrt_T)
    vega     = S * norm_pdf(d1) * sqrt_T / 100.0

    if option_type.upper() == "CE":
        price = S * norm_cdf(d1) - K * discount * norm_cdf(d2)
        delta = norm_cdf(d1)
        theta = (-(S * norm_pdf(d1) * sigma) / (2 * sqrt_T) - r * K * discount * norm_cdf(d2)) / 365.0
        rho   = K * T * discount * norm_cdf(d2) / 100.0
    else:
        price = K * discount * norm_cdf(-d2) - S * norm_cdf(-d1)
        delta = norm_cdf(d1) - 1.0
        theta = (-(S * norm_pdf(d1) * sigma) / (2 * sqrt_T) + r * K * discount * norm_cdf(-d2)) / 365.0
        rho   = -K * T * discount * norm_cdf(-d2) / 100.0

    return {
        "delta":             round(delta, 4),
        "gamma":             round(gamma, 6),
        "theta":             round(theta, 4),
        "vega":              round(vega,  4),
        "rho":               round(rho,   4),
        "theoretical_price": round(max(price, 0.0), 2),
    }

# ── Max pain ──────────────────────────────────────────────────────────────────

def _max_pain(calls: list, puts: list) -> float:
    strikes = sorted(set(c["strike"] for c in calls) | set(p["strike"] for p in puts))
    if not strikes: return 0.0
    pain = {}
    for K in strikes:
        pain[K] = (sum(max(0, K - c["strike"]) * c["oi"] for c in calls) +
                   sum(max(0, p["strike"] - K) * p["oi"] for p in puts))
    return float(min(pain, key=pain.get))

# ── Options chain via yfinance internal session ───────────────────────────────

def _fetch_via_yfinance_session(yf_sym: str, expiry: Optional[str]) -> dict:
    """
    Use yfinance 1.2.0's internal authenticated session (curl_cffi with
    browser impersonation) to call Yahoo Finance options API directly.
    """
    ticker = yf.Ticker(yf_sym)

    # Try standard yfinance first (works for some symbols)
    try:
        exps = ticker.options
        if exps:
            selected = expiry if (expiry and expiry in exps) else exps[0]
            chain    = ticker.option_chain(selected)
            return _parse_yf_chain(ticker, chain, selected, yf_sym)
    except Exception as e:
        logger.debug(f"Standard yfinance options failed for {yf_sym}: {e}")

    # Fallback: use yfinance's internal data object to call Yahoo v7 API
    try:
        # yfinance 1.2.0 exposes _data which has an authenticated session
        data_obj = getattr(ticker, "_data", None)
        session  = getattr(data_obj, "session", None) if data_obj else None

        if session is None:
            # Try getting session from the shared YfData singleton
            try:
                from yfinance.data import YfData
                yfdata  = YfData(session=None)
                session = yfdata.session
            except Exception:
                import requests as _r
                session = _r.Session()
                session.headers.update({"User-Agent": "Mozilla/5.0"})

        url  = f"https://query2.finance.yahoo.com/v7/finance/options/{yf_sym}"
        resp = session.get(url, timeout=15)
        if resp.status_code == 200:
            data   = resp.json()
            result = data.get("optionChain", {}).get("result", [])
            if result:
                return _parse_yahoo_v7(result[0], yf_sym)
    except Exception as e:
        logger.debug(f"Yahoo v7 direct call failed for {yf_sym}: {e}")

    raise ValueError(f"No options data available for {yf_sym} via any method")

def _parse_yf_chain(ticker, chain, selected: str, yf_sym: str) -> dict:
    spot_data = get_live_price(yf_sym.replace(".NS","").replace("^NSEI","NIFTY").replace("^NSEBANK","BANKNIFTY"))
    spot      = spot_data["price"]
    lo, hi    = spot * 0.85, spot * 1.15

    def parse(df, side):
        rows = []
        for _, row in df.iterrows():
            strike = float(row.get("strike", 0))
            if not (lo <= strike <= hi): continue
            rows.append({"strike": strike,
                         "ltp":       float(row.get("lastPrice",          0) or 0),
                         "oi":        int(  row.get("openInterest",        0) or 0),
                         "oi_change": int(  row.get("openInterestChange",  0) or 0),
                         "volume":    int(  row.get("volume",              0) or 0),
                         "iv":        round(float(row.get("impliedVolatility", 0) or 0), 4),
                         "side":      side})
        return rows

    calls = parse(chain.calls, "CE")
    puts  = parse(chain.puts,  "PE")
    return _build_result(yf_sym, selected, spot, calls, puts)

def _parse_yahoo_v7(result: dict, yf_sym: str) -> dict:
    from datetime import datetime as dt, timezone
    spot      = float(result.get("quote", {}).get("regularMarketPrice", 0) or 0)
    exps_ts   = result.get("expirationDates", [])
    options   = result.get("options", [{}])[0]
    selected  = (dt.fromtimestamp(exps_ts[0], tz=timezone.utc).strftime("%Y-%m-%d")
                 if exps_ts else "unknown")
    lo, hi    = spot * 0.85, spot * 1.15

    def parse(contracts, side):
        rows = []
        for c in contracts:
            strike = float(c.get("strike", 0))
            if not (lo <= strike <= hi): continue
            rows.append({"strike": strike,
                         "ltp":       float(c.get("lastPrice",          0) or 0),
                         "oi":        int(  c.get("openInterest",        0) or 0),
                         "oi_change": int(  c.get("openInterestChange",  0) or 0),
                         "volume":    int(  c.get("volume",              0) or 0),
                         "iv":        round(float(c.get("impliedVolatility", 0) or 0), 4),
                         "side":      side})
        return rows

    calls = parse(options.get("calls", []), "CE")
    puts  = parse(options.get("puts",  []), "PE")
    return _build_result(yf_sym, selected, spot, calls, puts)

def _build_result(yf_sym: str, selected: str, spot: float,
                  calls: list, puts: list) -> dict:
    total_call_oi = sum(c["oi"] for c in calls)
    total_put_oi  = sum(p["oi"] for p in puts)
    pcr           = round(total_put_oi / total_call_oi, 3) if total_call_oi > 0 else 0.0
    mp            = _max_pain(calls, puts)
    sym_clean     = (yf_sym.replace("^NSEI","NIFTY").replace("^NSEBANK","BANKNIFTY")
                           .replace(".NS",""))
    return {
        "symbol":        sym_clean,
        "expiry":        selected,
        "spot":          round(spot, 2),
        "calls":         sorted(calls, key=lambda x: x["strike"]),
        "puts":          sorted(puts,  key=lambda x: x["strike"]),
        "max_pain":      mp,
        "pcr":           pcr,
        "total_call_oi": total_call_oi,
        "total_put_oi":  total_put_oi,
        "timestamp":     datetime.now(IST).isoformat(),
    }

# ── Public API ────────────────────────────────────────────────────────────────

def get_options_chain(symbol: str, expiry: Optional[str] = None) -> dict:
    """
    Fetch options chain. Tries yfinance standard, then Yahoo v7 direct.
    Returns structured data if available, structured error if not.
    """
    sym   = symbol.upper().strip()
    key   = f"options:{sym}:{expiry or 'nearest'}"
    cached = _cache.get(key)
    if cached: return cached

    yf_sym = to_yf_symbol(sym)

    def _fetch():
        return _fetch_via_yfinance_session(yf_sym, expiry)

    try:
        result = retry_with_backoff(_fetch, max_attempts=2, base_delay=3)
        _cache.set(key, result, TTL_OPTIONS_CHAIN)
        return result
    except Exception as e:
        logger.warning(f"Options chain unavailable for {sym}: {e}")
        stale = _cache.get_stale(key)
        if stale: return stale

        # Structured error with live spot — never returns None
        try:
            spot = get_live_price(sym)["price"]
        except Exception:
            spot = 0.0
        return {
            "symbol":         sym,
            "spot":           spot,
            "data_available": False,
            "reason":         "NSE options data unavailable via yfinance 1.2.0. "
                              "Use calculate_greeks_tool for live BS pricing.",
            "workaround":     f"Try: Calculate Greeks for {sym} [strike] CE expiring in [N] days with IV [X]%",
            "timestamp":      datetime.now(IST).isoformat(),
        }
