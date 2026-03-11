"""
validate.py — Quick health check for all 10 tools
Run: python validate.py
Requires: conda activate AiMCP, internet connection
"""
import sys, time
sys.path.insert(0, __file__.replace("\\validate.py","").replace("/validate.py",""))

results = {}

def run(num, name, fn):
    try:
        r = fn()
        results[num] = ("PASS", r)
        print(f"  [T{num:02d}] PASS  {name}")
    except Exception as e:
        results[num] = ("FAIL", str(e))
        print(f"  [T{num:02d}] FAIL  {name}: {e}")

print("=" * 55)
print("IndiaQuant MCP — Tool Validation")
print("=" * 55)

from modules.market_data import get_live_price
from modules.signals     import generate_signal
from modules.options     import get_options_chain, black_scholes_greeks
from modules.sentiment   import analyze_sentiment
from modules.portfolio   import init_db, place_virtual_trade, get_portfolio_pnl
from modules.scanner     import scan_market, get_sector_heatmap
from modules.unusual_activity import detect_unusual_activity

init_db()

run(1,  "get_live_price(NIFTY)",   lambda: (lambda d: f"Rs{d['price']} ({d['change_pct']:+.2f}%) vol={d['volume']}")(get_live_price("NIFTY")))
time.sleep(1)
run(2,  "get_options_chain(NIFTY)",(lambda: (lambda d: f"spot={d.get('spot')} available={d.get('data_available',True)}")(get_options_chain("NIFTY"))))
time.sleep(1)
run(3,  "analyze_sentiment(RELIANCE)", lambda: (lambda d: f"score={d['score']} signal={d['signal']} headlines={d['headline_count']} src={d['source_used']}")(analyze_sentiment("RELIANCE")))
time.sleep(1)
run(4,  "generate_signal(TCS)",    lambda: (lambda d: f"{d['signal']} conf={d['confidence']} rsi={d['rsi']}")(generate_signal("TCS")))
time.sleep(1)
run(5,  "get_portfolio_pnl()",     lambda: (lambda d: f"positions={len(d['positions'])} cash=Rs{d['cash_balance']:,.0f}")(get_portfolio_pnl()))
time.sleep(1)
run(6,  "place_virtual_trade(WIPRO BUY 1)", lambda: (lambda d: f"order={d['order_id']} price={d['executed_price']} {d['status']}")(place_virtual_trade("WIPRO",1,"BUY")))
time.sleep(1)
run(7,  "calculate_greeks(NIFTY 24000 CE 7d)", lambda: (lambda s,g: f"spot={s} delta={g['delta']} theta={g['theta']}")(get_live_price("NIFTY")["price"], black_scholes_greeks(get_live_price("NIFTY")["price"], 24000, 7/365, 0.065, 0.18, "CE")))
time.sleep(1)
run(8,  "detect_unusual_activity(HDFCBANK)", lambda: (lambda d: f"vol_ratio={d['volume_ratio']} rsi={d['rsi']} overall={d['overall_sentiment']}")(detect_unusual_activity("HDFCBANK")))
time.sleep(2)
run(9,  "scan_market(rsi_below=40)", lambda: (lambda d: f"matched={d['matched']}/{d['universe_size']}")(scan_market({"rsi_below":40})))
time.sleep(1)
run(10, "get_sector_heatmap()",    lambda: (lambda d: f"sectors={len(d['sectors'])} top={d['top_gainer']} bottom={d['top_loser']}")(get_sector_heatmap()))

print()
print("=" * 55)
passed = sum(1 for s,_ in results.values() if s=="PASS")
print(f"Result: {passed}/10 tools operational")
if passed < 10:
    print("Failed:")
    for n,(s,r) in results.items():
        if s == "FAIL": print(f"  T{n:02d}: {r}")
print("=" * 55)
