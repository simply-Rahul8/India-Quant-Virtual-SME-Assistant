"""
Unit + integration tests for IndiaQuant MCP
Run: python -m pytest tests/ -v
Offline tests: cache, Greeks, signal scoring
Online tests: marked with @pytest.mark.live (skip with -m "not live")
"""
import sys, math, json
sys.path.insert(0, __file__.replace("/tests/test_core.py",""))

import pytest
import pandas as pd

# ── Cache tests (offline) ─────────────────────────────────────────────────────
class TestCache:
    def setup_method(self):
        from modules.cache import DataCache
        import tempfile, pathlib
        self.cache = DataCache(pathlib.Path(tempfile.mktemp(suffix=".db")))

    def test_set_get(self):
        self.cache.set("k1", {"v": 1}, 60)
        assert self.cache.get("k1") == {"v": 1}

    def test_expired(self):
        self.cache.set("k2", {"v": 2}, -1)  # already expired
        assert self.cache.get("k2") is None

    def test_stale(self):
        self.cache.set("k3", {"v": 3}, -1)
        assert self.cache.get_stale("k3") == {"v": 3}

    def test_invalidate(self):
        self.cache.set("k4", {"v": 4}, 60)
        self.cache.invalidate("k4")
        assert self.cache.get("k4") is None

    def test_missing(self):
        assert self.cache.get("nonexistent") is None

# ── Black-Scholes tests (offline) ────────────────────────────────────────────
class TestBlackScholes:
    def setup_method(self):
        from modules.options import black_scholes_greeks, norm_cdf
        self.bs  = black_scholes_greeks
        self.cdf = norm_cdf

    def test_norm_cdf_midpoint(self):
        assert abs(self.cdf(0) - 0.5) < 1e-10

    def test_norm_cdf_1sigma(self):
        assert abs(self.cdf(1.0) - 0.8413) < 0.001

    def test_norm_cdf_2sigma(self):
        assert abs(self.cdf(1.96) - 0.975) < 0.001

    def test_atm_call_delta(self):
        g = self.bs(24000, 24000, 30/365, 0.065, 0.20, "CE")
        assert 0.45 < g["delta"] < 0.65, f"ATM call delta should be ~0.5, got {g['delta']}"

    def test_atm_put_delta(self):
        g = self.bs(24000, 24000, 30/365, 0.065, 0.20, "PE")
        assert -0.65 < g["delta"] < -0.35

    def test_gamma_positive(self):
        g = self.bs(24000, 24000, 7/365, 0.065, 0.18, "CE")
        assert g["gamma"] > 0

    def test_theta_negative(self):
        g = self.bs(24000, 24000, 7/365, 0.065, 0.18, "CE")
        assert g["theta"] < 0, "Theta must be negative for long options"

    def test_vega_positive(self):
        g = self.bs(24000, 24000, 7/365, 0.065, 0.18, "CE")
        assert g["vega"] > 0

    def test_put_call_parity(self):
        S,K,T,r,sig = 24000, 24500, 14/365, 0.065, 0.18
        ce = self.bs(S,K,T,r,sig,"CE")["theoretical_price"]
        pe = self.bs(S,K,T,r,sig,"PE")["theoretical_price"]
        parity = ce - pe - (S - K * math.exp(-r*T))
        assert abs(parity) < 1.0, f"Put-call parity violated: {parity:.2f}"

    def test_deep_itm_call_delta_near_1(self):
        g = self.bs(30000, 20000, 30/365, 0.065, 0.20, "CE")
        assert g["delta"] > 0.90

    def test_deep_otm_call_delta_near_0(self):
        g = self.bs(20000, 30000, 7/365, 0.065, 0.20, "CE")
        assert g["delta"] < 0.10

    def test_expired_raises(self):
        with pytest.raises(ValueError, match="expired"):
            self.bs(24000, 24000, 0, 0.065, 0.18, "CE")

    def test_negative_sigma_raises(self):
        with pytest.raises(ValueError, match="sigma"):
            self.bs(24000, 24000, 7/365, 0.065, -0.1, "CE")

    def test_higher_iv_higher_price(self):
        low  = self.bs(24000, 24000, 30/365, 0.065, 0.15, "CE")["theoretical_price"]
        high = self.bs(24000, 24000, 30/365, 0.065, 0.30, "CE")["theoretical_price"]
        assert high > low

    def test_longer_expiry_higher_price(self):
        short = self.bs(24000, 24000, 7/365,  0.065, 0.18, "CE")["theoretical_price"]
        long  = self.bs(24000, 24000, 30/365, 0.065, 0.18, "CE")["theoretical_price"]
        assert long > short

    def test_all_fields_present(self):
        g = self.bs(24000, 24000, 7/365, 0.065, 0.18, "CE")
        for field in ["delta","gamma","theta","vega","rho","theoretical_price"]:
            assert field in g

# ── Signal scoring tests (offline) ───────────────────────────────────────────
class TestSignalScoring:
    def _score(self, rsi, mh, mv, ms, pb, price, ema20, ema50):
        rsi_s  = (1.0 if rsi<30 else 0.5 if rsi<40 else -1.0 if rsi>70 else -0.5 if rsi>60 else 0.0)
        macd_s = (1.0 if mh>0 and mv>ms else 0.5 if mh>0 else -1.0 if mh<0 and mv<ms else -0.5 if mh<0 else 0.0)
        bb_s   = (1.0 if pb<0.20 else 0.5 if pb<0.35 else -1.0 if pb>0.80 else -0.5 if pb>0.65 else 0.0)
        ema_s  = (1.0 if price>ema20 and price>ema50 else 0.5 if price>ema20
                  else -1.0 if price<ema20 and price<ema50 else -0.5 if price<ema20 else 0.0)
        comp   = rsi_s*0.30 + macd_s*0.35 + bb_s*0.20 + ema_s*0.15
        if   comp >= 0.3:  sig,conf = "BUY",  min(comp, 0.95)
        elif comp <= -0.3: sig,conf = "SELL", min(abs(comp), 0.95)
        else:              sig,conf = "HOLD", min(abs(comp)/0.3*0.60+0.20, 0.80)
        return sig, round(conf, 4), round(comp, 4)

    def test_strongly_bullish(self):
        sig,conf,_ = self._score(25, 0.5, 0.1,-0.1, 0.15, 110,105,100)
        assert sig == "BUY" and conf <= 0.95

    def test_strongly_bearish(self):
        sig,conf,_ = self._score(75,-0.5,-0.2, 0.1, 0.85,  90, 95,100)
        assert sig == "SELL" and conf <= 0.95

    def test_neutral_is_hold(self):
        sig,conf,_ = self._score(50, 0.0, 0.0, 0.0, 0.5, 100,100,100)
        assert sig == "HOLD"

    def test_confidence_never_exceeds_095(self):
        # Even with all signals aligned
        sig,conf,_ = self._score(20, 1.0, 0.5,-0.5, 0.05, 120,110,100)
        assert conf <= 0.95, f"Confidence exceeded 0.95: {conf}"

    def test_confidence_positive(self):
        for rsi,mh,mv,ms,pb,p,e20,e50 in [
            (25, 0.5,0.1,-0.1,0.15,110,105,100),
            (75,-0.5,-0.2,0.1,0.85,90,95,100),
            (50, 0.0,0.0,0.0,0.5,100,100,100),
        ]:
            _,conf,_ = self._score(rsi,mh,mv,ms,pb,p,e20,e50)
            assert conf > 0, f"Confidence must be positive, got {conf}"

# ── RSI/MACD/BB indicator tests (offline) ─────────────────────────────────────
class TestIndicators:
    def test_rsi_range(self):
        from modules.signals import compute_rsi
        s = pd.Series([100,102,101,103,105,104,106,108,107,109,
                       111,110,112,114,113,115,117,116,118,120])
        rsi = compute_rsi(s)
        assert 0 <= rsi <= 100

    def test_rsi_uptrend_high(self):
        from modules.signals import compute_rsi
        s = pd.Series(range(100, 125))
        rsi = compute_rsi(s)
        assert rsi > 60, f"Uptrend RSI should be high, got {rsi}"

    def test_macd_fields(self):
        from modules.signals import compute_macd
        s = pd.Series(range(100, 135))
        m = compute_macd(s)
        assert all(k in m for k in ["macd","signal","histogram"])

    def test_bb_fields(self):
        from modules.signals import compute_bollinger_bands
        s = pd.Series([float(x) for x in range(80, 121)])
        bb = compute_bollinger_bands(s)
        assert all(k in bb for k in ["upper","middle","lower","bandwidth","percent_b"])
        assert bb["upper"] > bb["middle"] > bb["lower"]

    def test_ema_calculation(self):
        from modules.signals import compute_ema
        s = pd.Series([100.0] * 30)  # flat series → EMA = 100
        assert abs(compute_ema(s, 20) - 100.0) < 0.01

# ── Portfolio tests (offline) ─────────────────────────────────────────────────
class TestPortfolio:
    def setup_method(self):
        import tempfile, pathlib, sqlite3
        from modules import portfolio as p
        tmp = pathlib.Path(tempfile.mkdtemp()) / "test_portfolio.db"
        p.DB_PATH = str(tmp)
        p.init_db()
        self.p = p

    def test_initial_cash(self):
        pnl = self.p.get_portfolio_pnl()
        assert pnl["cash_balance"] == 1_000_000.0

    def test_empty_positions(self):
        pnl = self.p.get_portfolio_pnl()
        assert pnl["positions"] == []
        assert pnl["total_pnl"] == 0.0

    def test_buy_reduces_cash(self):
        self.p.place_virtual_trade("TEST", 10, "BUY", price=100.0)
        pnl = self.p.get_portfolio_pnl()
        assert pnl["cash_balance"] == 1_000_000.0 - 1000.0

    def test_buy_creates_position(self):
        self.p.place_virtual_trade("TESTX", 5, "BUY", price=200.0)
        pnl = self.p.get_portfolio_pnl()
        pos = [p for p in pnl["positions"] if p["symbol"] == "TESTX"]
        assert len(pos) == 1
        assert pos[0]["qty"] == 5

    def test_sell_closes_position(self):
        self.p.place_virtual_trade("TESTY", 5, "BUY",  price=100.0)
        self.p.place_virtual_trade("TESTY", 5, "SELL", price=110.0)
        pnl = self.p.get_portfolio_pnl()
        pos = [p for p in pnl["positions"] if p["symbol"] == "TESTY"]
        assert len(pos) == 0

    def test_order_id_format(self):
        result = self.p.place_virtual_trade("TESTZ", 1, "BUY", price=50.0)
        assert len(result["order_id"]) == 8
        assert result["order_id"].isupper()

    def test_insufficient_funds_raises(self):
        with pytest.raises(ValueError, match="Insufficient"):
            self.p.place_virtual_trade("BIG", 100000, "BUY", price=10000.0)

    def test_sell_without_position_raises(self):
        with pytest.raises(ValueError):
            self.p.place_virtual_trade("NOPOS", 1, "SELL", price=100.0)

    def test_status_filled(self):
        result = self.p.place_virtual_trade("FILLTEST", 1, "BUY", price=100.0)
        assert result["status"] == "FILLED"

    def test_trade_history(self):
        self.p.place_virtual_trade("HIST", 2, "BUY", price=150.0)
        hist = self.p.get_trade_history()
        assert hist["count"] >= 1

# ── Live data tests (require network) ────────────────────────────────────────
@pytest.mark.live
class TestLiveData:
    def test_nifty_price(self):
        from modules.market_data import get_live_price
        d = get_live_price("NIFTY")
        assert d["price"] > 10000
        assert d["volume"] >= 0
        assert d["is_live"] is True
        assert "timestamp" in d

    def test_live_price_schema(self):
        from modules.market_data import get_live_price
        d = get_live_price("RELIANCE")
        required = ["symbol","price","change","change_pct","volume",
                    "prev_close","day_high","day_low","timestamp","is_live","source"]
        for f in required:
            assert f in d, f"Missing field: {f}"

    def test_signal_schema(self):
        from modules.signals import generate_signal
        d = generate_signal("TCS")
        required = ["symbol","timeframe","signal","confidence","rsi","macd",
                    "bb_upper","bb_lower","ema_20","ema_50","price","timestamp"]
        for f in required:
            assert f in d, f"Missing field: {f}"
        assert d["signal"] in ("BUY","SELL","HOLD")
        assert 0 <= d["confidence"] <= 0.95

    def test_sector_heatmap_count(self):
        from modules.scanner import get_sector_heatmap
        d = get_sector_heatmap()
        assert len(d["sectors"]) >= 10
        assert d["top_gainer"] != "N/A"

if __name__ == "__main__":
    pytest.main([__file__, "-v", "-m", "not live"])
