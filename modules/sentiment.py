"""
modules/sentiment.py — News sentiment analysis
Sources (priority): NewsAPI → Yahoo Finance RSS → Alpha Vantage
Fixed RSS parser uses xml.etree for reliability.
"""
import os, re, logging, requests
import xml.etree.ElementTree as ET
from datetime import datetime
import pytz
from modules.cache import get_cache, TTL_NEWS
from modules.market_data import to_yf_symbol

logger = logging.getLogger(__name__)
IST    = pytz.timezone("Asia/Kolkata")
_cache = get_cache()

POSITIVE = ["profit","growth","beat","strong","rally","buy","upgrade","record",
            "expansion","win","partnership","acquisition","dividend","bullish",
            "surge","jump","gains","outperform","raised","positive","increase"]
NEGATIVE = ["loss","decline","miss","weak","fall","sell","downgrade","cut",
            "risk","warning","lawsuit","fraud","penalty","bearish","drop",
            "crash","concern","layoff","slump","below","disappoint","reduce"]

_COMPANY_MAP = {
    "RELIANCE":"Reliance Industries", "TCS":"TCS Tata Consultancy",
    "HDFCBANK":"HDFC Bank", "INFY":"Infosys", "ICICIBANK":"ICICI Bank",
    "WIPRO":"Wipro", "SBIN":"State Bank India SBI", "TATAMOTORS":"Tata Motors",
    "NIFTY":"Nifty 50 NSE India", "BANKNIFTY":"Bank Nifty NSE",
    "BAJFINANCE":"Bajaj Finance", "AXISBANK":"Axis Bank",
    "HCLTECH":"HCL Technologies", "TECHM":"Tech Mahindra",
    "SUNPHARMA":"Sun Pharma", "BHARTIARTL":"Airtel Bharti",
}

def _score(title: str) -> float:
    t   = title.lower()
    pos = sum(1 for w in POSITIVE if w in t)
    neg = sum(1 for w in NEGATIVE if w in t)
    return (pos - neg) / max(pos + neg, 1)

def _parse_rss(xml_text: str) -> list:
    """Robust RSS parser using ElementTree."""
    headlines = []
    try:
        # Strip namespaces for simpler parsing
        xml_clean = re.sub(r'\s+xmlns[^"]*"[^"]*"', '', xml_text)
        root = ET.fromstring(xml_clean)
        items = root.findall(".//item")
        for item in items:
            title = item.findtext("title", "").strip()
            pub   = item.findtext("pubDate", "").strip()
            src   = item.findtext("source", "Yahoo Finance").strip()
            if title and len(title) > 10:
                headlines.append({"title": title, "source": src or "Yahoo Finance",
                                   "published_at": pub})
    except Exception as e:
        logger.debug(f"RSS parse error: {e}")
        # Fallback: regex on CDATA
        titles = re.findall(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", xml_text, re.DOTALL)
        dates  = re.findall(r"<pubDate>(.*?)</pubDate>", xml_text)
        for i, t in enumerate(titles[1:11]):
            t = t.strip()
            if len(t) > 10:
                headlines.append({"title": t, "source": "Yahoo Finance",
                                   "published_at": dates[i] if i < len(dates) else ""})
    return headlines

def analyze_sentiment(symbol: str) -> dict:
    """
    Returns EXACT schema:
    {symbol, score, signal, headline_count, headlines[], source_used, timestamp}
    """
    clean  = symbol.upper().replace(".NS","").replace(".BO","")
    key    = f"sentiment:{clean}"
    cached = _cache.get(key)
    if cached: return cached

    headlines   = []
    source_used = "none"
    company     = _COMPANY_MAP.get(clean, clean)
    yf_sym      = to_yf_symbol(clean)
    newsapi_key = os.environ.get("NEWSAPI_KEY","")
    av_key      = os.environ.get("ALPHAVANTAGE_KEY","")

    # ── Source 1: NewsAPI ─────────────────────────────────────────────────────
    if newsapi_key and not headlines:
        try:
            r = requests.get("https://newsapi.org/v2/everything", timeout=8, params={
                "q": f"{company} stock NSE India",
                "language":"en","sortBy":"publishedAt","pageSize":10,"apiKey":newsapi_key})
            if r.ok:
                for a in r.json().get("articles",[]):
                    if a.get("title") and len(a["title"]) > 10:
                        headlines.append({"title": a["title"],
                                          "source": a.get("source",{}).get("name","NewsAPI"),
                                          "published_at": a.get("publishedAt","")})
                if headlines: source_used = "newsapi"
        except Exception as e:
            logger.warning(f"NewsAPI error: {e}")

    # ── Source 2: Yahoo Finance RSS ───────────────────────────────────────────
    if not headlines:
        for rss_sym in [yf_sym, yf_sym.replace(".NS",""), clean]:
            try:
                url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={rss_sym}&region=IN&lang=en-IN"
                r   = requests.get(url, timeout=10,
                                   headers={"User-Agent":"Mozilla/5.0 (compatible; RSS)"})
                if r.ok and len(r.text) > 100:
                    parsed = _parse_rss(r.text)
                    if parsed:
                        headlines   = parsed
                        source_used = "yahoo_rss"
                        break
            except Exception as e:
                logger.warning(f"Yahoo RSS ({rss_sym}): {e}")

    # ── Source 3: Alpha Vantage ───────────────────────────────────────────────
    if not headlines and av_key:
        try:
            r = requests.get("https://www.alphavantage.co/query", timeout=10, params={
                "function":"NEWS_SENTIMENT","tickers":clean,"apikey":av_key})
            if r.ok:
                for item in r.json().get("feed",[])[:10]:
                    if item.get("title"):
                        headlines.append({"title": item["title"],
                                          "source": item.get("source","AlphaVantage"),
                                          "published_at": item.get("time_published","")})
                if headlines: source_used = "alphavantage"
        except Exception as e:
            logger.warning(f"AlphaVantage error: {e}")

    # ── Score ─────────────────────────────────────────────────────────────────
    scored = [{"title": h["title"], "source": h["source"],
               "published_at": h["published_at"],
               "individual_score": round(_score(h["title"]), 3)}
              for h in headlines[:10]]

    agg    = sum(s["individual_score"] for s in scored) / max(len(scored), 1)
    signal = "BULLISH" if agg > 0.1 else "BEARISH" if agg < -0.1 else "NEUTRAL"

    result = {
        "symbol":         clean,
        "score":          round(agg, 3),
        "signal":         signal,
        "headline_count": len(scored),
        "headlines":      scored[:5],
        "source_used":    source_used,
        "timestamp":      datetime.now(IST).isoformat(),
    }
    _cache.set(key, result, TTL_NEWS)
    return result
