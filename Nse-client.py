"""
nse_client.py
=============
NSE API client for IndiaQuant MCP.
Implements: get_live_price(), get_options_chain()

Data source: NSE public APIs (free, no auth required beyond cookies)
Anti-bot: Proper headers + two-step cookie initialization
Caching:  In-memory, 10-second TTL per cache key
"""

import time
import json
import requests
from datetime import datetime, timezone
from functools import wraps
from typing import Optional


# ── Constants ─────────────────────────────────────────────────────────────────

NSE_BASE      = "https://www.nseindia.com"
NSE_QUOTE_EQ  = NSE_BASE + "/api/quote-equity?symbol={symbol}"
NSE_OC_INDEX  = NSE_BASE + "/api/option-chain-indices?symbol={symbol}"
NSE_OC_EQUITY = NSE_BASE + "/api/option-chain-equities?symbol={symbol}"

# NSE index symbols that use the indices option-chain endpoint
_INDEX_SYMBOLS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}

# NSE index quote endpoint (different from equity)
NSE_QUOTE_INDEX = NSE_BASE + "/api/allIndices"

# Headers that mimic a real browser — required to avoid 401/403
_HEADERS = {
    "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0.0.0 Safari/537.36",
    "Accept":          "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection":      "keep-alive",
    "Referer":         NSE_BASE + "/",
    "DNT":             "1",
}

CACHE_TTL_SECONDS = 10  # In-memory cache TTL


# ── Simple in-memory cache ────────────────────────────────────────────────────

class _TTLCache:
    """Thread-safe-enough in-memory cache with per-key TTL."""

    def __init__(self, ttl: float = CACHE_TTL_SECONDS):
        self._store: dict = {}
        self._ttl   = ttl

    def get(self, key: str):
        """Return cached value or None if expired/missing."""
        entry = self._store.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if time.monotonic() > expires_at:
            del self._store[key]
            return None
        return value

    def set(self, key: str, value) -> None:
        """Store value with TTL expiry."""
        self._store[key] = (value, time.monotonic() + self._ttl)

    def clear(self) -> None:
        self._store.clear()


# ── NSE Client ────────────────────────────────────────────────────────────────

class NSEClient:
    """
    Reusable NSE API client.

    Usage:
        client = NSEClient()
        price  = client.get_live_price("TCS")
        chain  = client.get_options_chain("NIFTY")
    """

    def __init__(self, cache_ttl: float = CACHE_TTL_SECONDS):
        self._session      = requests.Session()
        self._session.headers.update(_HEADERS)
        self._cache        = _TTLCache(ttl=cache_ttl)
        self._cookies_ok   = False

    # ── Cookie initialization ─────────────────────────────────────────────────

    def _init_cookies(self) -> None:
        """
        Step 1: GET the NSE homepage to receive session cookies.
        NSE's Akamai bot-protection layer sets cookies (_abck, AKA_A2 etc)
        that must be present in subsequent API calls or they return empty {}.

        Called automatically before the first API request and re-called
        if a subsequent request returns an empty/invalid response.
        """
        try:
            # Hit homepage first
            r1 = self._session.get(NSE_BASE, timeout=10)
            r1.raise_for_status()
            time.sleep(0.5)  # brief pause — Akamai fingerprints request timing

            # Hit a market-data page to deepen the cookie chain
            r2 = self._session.get(
                NSE_BASE + "/market-data/pre-open-market?series=[%22EQ%22]&",
                timeout=10
            )
            time.sleep(0.5)

            self._cookies_ok = True
        except Exception as e:
            # Non-fatal: we'll still try API calls, they may still work
            self._cookies_ok = False

    def _get(self, url: str) -> Optional[dict]:
        """
        Internal GET with automatic cookie refresh on first call.
        Returns parsed JSON dict, or None on any failure.
        """
        if not self._cookies_ok:
            self._init_cookies()

        try:
            resp = self._session.get(url, timeout=12)

            # NSE returns 200 with empty {} when cookies are stale
            if resp.status_code == 200 and len(resp.text.strip()) <= 2:
                # Refresh cookies and retry once
                self._cookies_ok = False
                self._init_cookies()
                resp = self._session.get(url, timeout=12)

            resp.raise_for_status()
            return resp.json()

        except requests.exceptions.Timeout:
            return None
        except requests.exceptions.HTTPError:
            return None
        except Exception:
            return None

    # ── Timestamp helper ──────────────────────────────────────────────────────

    @staticmethod
    def _now_utc() -> str:
        """Current time as ISO 8601 UTC string."""
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # ── Tool 1: get_live_price ────────────────────────────────────────────────

    def get_live_price(self, symbol: str) -> dict:
        """
        Fetch live market price for a symbol from NSE.

        For equities: uses /api/quote-equity
        For indices (NIFTY, BANKNIFTY etc): uses /api/allIndices

        Returns:
            {symbol, price, change_percent, volume, timestamp, source}
            or {"error": "DATA_UNAVAILABLE"} on failure.
        """
        sym       = symbol.upper().strip()
        cache_key = f"price:{sym}"

        # Return cached result if still fresh
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        result = self._fetch_price(sym)

        # Cache successful results only
        if "error" not in result:
            self._cache.set(cache_key, result)

        return result

    def _fetch_price(self, sym: str) -> dict:
        """Internal price fetch — chooses correct endpoint per symbol type."""

        if sym in _INDEX_SYMBOLS:
            return self._fetch_index_price(sym)
        else:
            return self._fetch_equity_price(sym)

    def _fetch_equity_price(self, sym: str) -> dict:
        """Fetch equity price via /api/quote-equity."""
        url  = NSE_QUOTE_EQ.format(symbol=sym)
        data = self._get(url)

        if not data:
            return {"error": "DATA_UNAVAILABLE"}

        try:
            # NSE equity quote nests data under 'priceInfo'
            price_info = data.get("priceInfo", {})
            trade_info = data.get("tradeInfo", {})
            meta       = data.get("metadata", {})

            price          = float(price_info.get("lastPrice",    0))
            change_pct     = float(price_info.get("pChange",      0))
            total_traded   = trade_info.get("totalTradedVolume",  0)
            volume         = int(total_traded) if total_traded else 0
            symbol_out     = meta.get("symbol", sym)

            if price <= 0:
                return {"error": "DATA_UNAVAILABLE"}

            return {
                "symbol":         symbol_out,
                "price":          round(price,      2),
                "change_percent": round(change_pct, 2),
                "volume":         volume,
                "timestamp":      self._now_utc(),
                "source":         "NSE",
            }

        except (KeyError, TypeError, ValueError):
            return {"error": "DATA_UNAVAILABLE"}

    def _fetch_index_price(self, sym: str) -> dict:
        """Fetch index price via /api/allIndices (indices don't have quote-equity)."""
        # Map symbol → NSE index name as it appears in allIndices response
        _index_name_map = {
            "NIFTY":       "NIFTY 50",
            "BANKNIFTY":   "NIFTY BANK",
            "FINNIFTY":    "NIFTY FIN SERVICE",
            "MIDCPNIFTY":  "NIFTY MIDCAP SELECT",
            "NIFTYNXT50":  "NIFTY NEXT 50",
        }

        target_name = _index_name_map.get(sym, sym)
        data        = self._get(NSE_BASE + "/api/allIndices")

        if not data:
            return {"error": "DATA_UNAVAILABLE"}

        try:
            indices = data.get("data", [])
            for idx in indices:
                if idx.get("index", "").upper() == target_name.upper():
                    price      = float(idx.get("last",           0))
                    change_pct = float(idx.get("percentChange",  0))

                    if price <= 0:
                        continue

                    return {
                        "symbol":         sym,
                        "price":          round(price,      2),
                        "change_percent": round(change_pct, 2),
                        "volume":         0,   # indices don't have volume in allIndices
                        "timestamp":      self._now_utc(),
                        "source":         "NSE",
                    }

            return {"error": "DATA_UNAVAILABLE"}

        except (KeyError, TypeError, ValueError):
            return {"error": "DATA_UNAVAILABLE"}

    # ── Tool 2: get_options_chain ─────────────────────────────────────────────

    def get_options_chain(self, symbol: str,
                          expiry: Optional[str] = None) -> dict:
        """
        Fetch options chain for an index or equity from NSE.

        Args:
            symbol: e.g. "NIFTY", "BANKNIFTY", "TCS", "RELIANCE"
            expiry: optional filter e.g. "26-Mar-2026" (NSE format)
                    or "2026-03-26" (ISO format — auto-converted)

        Returns:
            {symbol, expiry, strikes[], timestamp, source}
            Each strike: {strike, call_oi, put_oi}
            or {"error": "DATA_UNAVAILABLE"} on failure.
        """
        sym       = symbol.upper().strip()
        cache_key = f"oc:{sym}:{expiry or 'nearest'}"

        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        result = self._fetch_options_chain(sym, expiry)

        if "error" not in result:
            self._cache.set(cache_key, result)

        return result

    def _fetch_options_chain(self, sym: str,
                             expiry: Optional[str]) -> dict:
        """Internal options chain fetch."""

        # Choose correct endpoint
        if sym in _INDEX_SYMBOLS:
            url = NSE_OC_INDEX.format(symbol=sym)
        else:
            url = NSE_OC_EQUITY.format(symbol=sym)

        data = self._get(url)
        if not data:
            return {"error": "DATA_UNAVAILABLE"}

        try:
            records    = data.get("records", {})
            all_expiry = records.get("expiryDates", [])
            raw_data   = records.get("data", [])

            if not raw_data:
                return {"error": "DATA_UNAVAILABLE"}

            # Normalize expiry format: accept "2026-03-26" or "26-Mar-2026"
            selected_expiry = self._resolve_expiry(expiry, all_expiry)

            # Parse strikes filtered by expiry
            strikes = self._parse_strikes(raw_data, selected_expiry)

            if not strikes:
                return {"error": "DATA_UNAVAILABLE"}

            return {
                "symbol":    sym,
                "expiry":    selected_expiry,
                "strikes":   strikes,
                "timestamp": self._now_utc(),
                "source":    "NSE",
            }

        except (KeyError, TypeError, ValueError):
            return {"error": "DATA_UNAVAILABLE"}

    def _resolve_expiry(self, requested: Optional[str],
                        available: list) -> str:
        """
        Match requested expiry string against NSE's available expiry dates.
        NSE uses format: "26-Mar-2026"
        We accept ISO "2026-03-26" and convert automatically.
        Falls back to nearest (first) expiry if not specified or not found.
        """
        if not available:
            return ""

        if not requested:
            return available[0]  # nearest expiry

        # Try ISO → NSE conversion
        try:
            dt     = datetime.strptime(requested, "%Y-%m-%d")
            nse_fmt = dt.strftime("%-d-%b-%Y")   # "26-Mar-2026"
        except ValueError:
            nse_fmt = requested  # assume already in NSE format

        # Find exact match (case-insensitive)
        for exp in available:
            if exp.lower() == nse_fmt.lower():
                return exp

        # Fallback: nearest
        return available[0]

    def _parse_strikes(self, raw_data: list,
                       expiry: str) -> list:
        """
        Extract strike, CE OI, PE OI for a given expiry.
        NSE data format: each row may have 'CE' key, 'PE' key, or both.
        """
        # Aggregate OI per strike (a strike can appear in multiple rows)
        oi_map: dict = {}

        for row in raw_data:
            if expiry and row.get("expiryDate", "") != expiry:
                continue

            strike = row.get("strikePrice", 0)
            if strike <= 0:
                continue

            if strike not in oi_map:
                oi_map[strike] = {"call_oi": 0, "put_oi": 0}

            ce = row.get("CE", {})
            pe = row.get("PE", {})

            if ce:
                oi_map[strike]["call_oi"] += int(ce.get("openInterest", 0) or 0)
            if pe:
                oi_map[strike]["put_oi"]  += int(pe.get("openInterest", 0) or 0)

        # Return sorted by strike ascending
        return [
            {
                "strike":  int(strike),
                "call_oi": entry["call_oi"],
                "put_oi":  entry["put_oi"],
            }
            for strike, entry in sorted(oi_map.items())
        ]


# ── Module-level convenience functions ───────────────────────────────────────
# These are the functions registered as MCP tools in server.py

_client = NSEClient()


def get_live_price(symbol: str) -> dict:
    """
    MCP Tool: Get live NSE market price for a stock or index.

    Args:
        symbol: NSE symbol e.g. "TCS", "RELIANCE", "NIFTY", "BANKNIFTY"

    Returns:
        {symbol, price, change_percent, volume, timestamp, source}
        or {"error": "DATA_UNAVAILABLE"}
    """
    return _client.get_live_price(symbol)


def get_options_chain(symbol: str,
                      expiry: Optional[str] = None) -> dict:
    """
    MCP Tool: Get NSE options chain for an index or stock.

    Args:
        symbol: NSE symbol e.g. "NIFTY", "BANKNIFTY", "TCS"
        expiry: optional expiry date "2026-03-26" or "26-Mar-2026"
                defaults to nearest expiry

    Returns:
        {symbol, expiry, strikes[], timestamp, source}
        Each strike: {strike, call_oi, put_oi}
        or {"error": "DATA_UNAVAILABLE"}
    """
    return _client.get_options_chain(symbol, expiry)


# ── Example usage ─────────────────────────────────────────────────────────────

if __name__ == "__main__":

    def pretty(label: str, data: dict) -> None:
        print(f"\n{'='*50}")
        print(f"  {label}")
        print('='*50)
        print(json.dumps(data, indent=2))

    print("IndiaQuant NSE Client — Live Test")
    print("All data from NSE public API. No mock values.")

    # ── Test 1: Equity price
    pretty("TCS Live Price", get_live_price("TCS"))

    time.sleep(1)

    # ── Test 2: Index price
    pretty("NIFTY 50 Live Price", get_live_price("NIFTY"))

    time.sleep(1)

    # ── Test 3: Another equity
    pretty("RELIANCE Live Price", get_live_price("RELIANCE"))

    time.sleep(1)

    # ── Test 4: NIFTY options chain (nearest expiry)
    oc = get_options_chain("NIFTY")
    if "error" not in oc:
        # Show summary + top 5 strikes by combined OI
        top5 = sorted(oc["strikes"],
                      key=lambda x: x["call_oi"] + x["put_oi"],
                      reverse=True)[:5]
        summary = {
            "symbol":           oc["symbol"],
            "expiry":           oc["expiry"],
            "total_strikes":    len(oc["strikes"]),
            "top_5_by_oi":      top5,
            "timestamp":        oc["timestamp"],
            "source":           oc["source"],
        }
        pretty("NIFTY Options Chain (top 5 strikes by OI)", summary)
    else:
        pretty("NIFTY Options Chain", oc)

    time.sleep(1)

    # ── Test 5: BANKNIFTY options chain
    pretty("BANKNIFTY Options Chain",
           get_options_chain("BANKNIFTY"))

    time.sleep(1)

    # ── Test 6: Stock options chain
    pretty("TCS Options Chain",
           get_options_chain("TCS"))

    # ── Test 7: Cache demo (should return instantly, same timestamp)
    print("\n" + "="*50)
    print("  Cache Demo (second call — should be instant)")
    print("="*50)
    t0 = time.monotonic()
    r  = get_live_price("TCS")
    elapsed = time.monotonic() - t0
    print(f"  Elapsed: {elapsed*1000:.1f}ms  (cached = {elapsed < 0.01})")
    print(f"  Price:   Rs{r.get('price','ERROR')}")