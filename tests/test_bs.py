"""
tests/test_bs.py — Black-Scholes Unit Tests
============================================
These tests run OFFLINE — no internet, no API keys, no yfinance.
Run: pytest tests/ -v -k test_bs

Tests verify the mathematical correctness of our Black-Scholes
implementation against known analytical properties.
"""

import math
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from modules.options import black_scholes_greeks, _norm_cdf, _norm_pdf


class TestNormCDF:
    """Verify our _norm_cdf against known values."""

    def test_bs_cdf_at_zero(self):
        """Φ(0) = 0.5 exactly by symmetry."""
        assert abs(_norm_cdf(0.0) - 0.5) < 1e-10

    def test_bs_cdf_positive(self):
        """Φ(1.96) ≈ 0.975 (standard 95% CI value)."""
        assert abs(_norm_cdf(1.96) - 0.975) < 0.001

    def test_bs_cdf_negative(self):
        """Φ(−1.96) ≈ 0.025 by symmetry."""
        assert abs(_norm_cdf(-1.96) - 0.025) < 0.001

    def test_bs_cdf_symmetry(self):
        """Φ(x) + Φ(−x) = 1 for all x."""
        for x in [0.5, 1.0, 2.0, -0.5]:
            assert abs(_norm_cdf(x) + _norm_cdf(-x) - 1.0) < 1e-10

    def test_bs_pdf_at_zero(self):
        """φ(0) = 1/√(2π) ≈ 0.3989"""
        expected = 1.0 / math.sqrt(2 * math.pi)
        assert abs(_norm_pdf(0) - expected) < 1e-10


class TestBlackScholesGreeks:
    """Test Black-Scholes pricing and Greeks against known analytical properties."""

    # Standard test contract: ATM, 1 year, r=5%, sigma=20%
    S, K, T, r, sigma = 100.0, 100.0, 1.0, 0.05, 0.20

    def test_bs_call_price_positive(self):
        """Call price must be positive."""
        g = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "CE")
        assert g["price"] > 0

    def test_bs_put_price_positive(self):
        """Put price must be positive."""
        g = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "PE")
        assert g["price"] > 0

    def test_bs_put_call_parity(self):
        """
        Put-call parity: C − P = S − K·e^(−rT)
        This is a fundamental no-arbitrage identity.
        """
        call = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "CE")
        put  = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "PE")
        lhs = call["price"] - put["price"]
        rhs = self.S - self.K * math.exp(-self.r * self.T)
        assert abs(lhs - rhs) < 0.01, f"Put-call parity violated: C-P={lhs:.4f}, S-Ke^(-rT)={rhs:.4f}"

    def test_bs_call_delta_range(self):
        """Call delta must be in (0, 1)."""
        g = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "CE")
        assert 0 < g["delta"] < 1, f"Call delta {g['delta']} not in (0,1)"

    def test_bs_put_delta_range(self):
        """Put delta must be in (−1, 0)."""
        g = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "PE")
        assert -1 < g["delta"] < 0, f"Put delta {g['delta']} not in (-1,0)"

    def test_bs_deep_itm_call_delta(self):
        """Deep ITM call delta → 1."""
        g = black_scholes_greeks(200, 100, self.T, self.r, self.sigma, "CE")
        assert g["delta"] > 0.95, f"Deep ITM call delta {g['delta']} not near 1"

    def test_bs_deep_otm_call_delta(self):
        """Deep OTM call delta → 0."""
        g = black_scholes_greeks(50, 100, self.T, self.r, self.sigma, "CE")
        assert g["delta"] < 0.05, f"Deep OTM call delta {g['delta']} not near 0"

    def test_bs_call_put_delta_sum(self):
        """
        Call delta − Put delta = 1 (always, by definition).
        Because: Δ_call = N(d1), Δ_put = N(d1) − 1
        So Δ_call − Δ_put = 1
        """
        call = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "CE")
        put  = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "PE")
        diff = call["delta"] - put["delta"]
        assert abs(diff - 1.0) < 0.001, f"Call delta - Put delta = {diff}, expected 1.0"

    def test_bs_gamma_positive(self):
        """Gamma is always positive for both calls and puts."""
        call = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "CE")
        put  = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "PE")
        assert call["gamma"] > 0, f"Call gamma {call['gamma']} not positive"
        assert put["gamma"]  > 0, f"Put gamma {put['gamma']} not positive"

    def test_bs_gamma_equal_for_call_and_put(self):
        """Gamma is identical for calls and puts at same strike/expiry."""
        call = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "CE")
        put  = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "PE")
        assert abs(call["gamma"] - put["gamma"]) < 1e-6

    def test_bs_theta_negative(self):
        """Theta must be negative (time decay erodes option value)."""
        call = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "CE")
        put  = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "PE")
        assert call["theta"] < 0, f"Call theta {call['theta']} not negative"
        assert put["theta"]  < 0, f"Put theta {put['theta']} not negative"

    def test_bs_vega_positive(self):
        """Vega must be positive (higher IV → higher option price)."""
        call = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "CE")
        put  = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "PE")
        assert call["vega"] > 0, f"Call vega {call['vega']} not positive"
        assert put["vega"]  > 0, f"Put vega {put['vega']} not positive"

    def test_bs_vega_equal_for_call_and_put(self):
        """Vega is identical for calls and puts (same underlying exposure)."""
        call = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "CE")
        put  = black_scholes_greeks(self.S, self.K, self.T, self.r, self.sigma, "PE")
        assert abs(call["vega"] - put["vega"]) < 1e-4

    def test_bs_expired_itm_call_intrinsic(self):
        """Expired ITM call = max(S-K, 0) = intrinsic value."""
        g = black_scholes_greeks(110, 100, 0, self.r, self.sigma, "CE")
        assert g["price"] == 10.0

    def test_bs_expired_otm_call_worthless(self):
        """Expired OTM call = 0."""
        g = black_scholes_greeks(90, 100, 0, self.r, self.sigma, "CE")
        assert g["price"] == 0.0

    def test_bs_expired_itm_put_intrinsic(self):
        """Expired ITM put = max(K-S, 0) = intrinsic value."""
        g = black_scholes_greeks(90, 100, 0, self.r, self.sigma, "PE")
        assert g["price"] == 10.0

    def test_bs_higher_vol_higher_price(self):
        """Higher implied volatility → higher option price (monotone)."""
        low_vol  = black_scholes_greeks(self.S, self.K, self.T, self.r, 0.10, "CE")
        high_vol = black_scholes_greeks(self.S, self.K, self.T, self.r, 0.40, "CE")
        assert high_vol["price"] > low_vol["price"]

    def test_bs_longer_expiry_higher_price(self):
        """Longer time to expiry → higher option price."""
        short = black_scholes_greeks(self.S, self.K, 0.1, self.r, self.sigma, "CE")
        long  = black_scholes_greeks(self.S, self.K, 1.0, self.r, self.sigma, "CE")
        assert long["price"] > short["price"]

    def test_bs_nifty_realistic_values(self):
        """
        Realistic Nifty scenario: S=24000, K=24000, T=7 days, r=6.5%, sigma=15%
        Verify ATM call is reasonably priced and Greeks make sense.
        """
        g = black_scholes_greeks(24000, 24000, 7/365, 0.065, 0.15, "CE")
        # ATM call should cost roughly 0.5-3% of spot
        assert 100 < g["price"] < 1500, f"Nifty ATM call price {g['price']} seems unrealistic"
        # Delta should be ~0.5 for near-ATM short-dated
        assert 0.45 < g["delta"] < 0.65, f"Nifty ATM delta {g['delta']} unexpected"
        # Theta decay meaningful for 7-day option
        # Theta per day for a Nifty ATM option: ~-16 per unit (per lot of 75 = -1229/day)
        # Per-unit theta is modest; the test checks it is meaningfully negative
        assert g["theta"] < -5, f"Nifty ATM theta {g['theta']} seems too low"


class TestSymbolFormatting:
    """Test NSE symbol normalization."""

    def test_bs_nifty_maps_to_index(self):
        from modules.market_data import nse_symbol
        assert nse_symbol("NIFTY") == "^NSEI"

    def test_bs_banknifty_maps_to_index(self):
        from modules.market_data import nse_symbol
        assert nse_symbol("BANKNIFTY") == "^NSEBANK"

    def test_bs_sensex_maps_to_index(self):
        from modules.market_data import nse_symbol
        assert nse_symbol("SENSEX") == "^BSESN"

    def test_bs_stock_appends_ns(self):
        from modules.market_data import nse_symbol
        assert nse_symbol("RELIANCE") == "RELIANCE.NS"
        assert nse_symbol("TCS") == "TCS.NS"

    def test_bs_already_formatted_passthrough(self):
        from modules.market_data import nse_symbol
        assert nse_symbol("RELIANCE.NS") == "RELIANCE.NS"
        assert nse_symbol("^NSEI") == "^NSEI"

    def test_bs_case_insensitive(self):
        from modules.market_data import nse_symbol
        assert nse_symbol("reliance") == "RELIANCE.NS"
        assert nse_symbol("nifty") == "^NSEI"
