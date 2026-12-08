"""Regelbasierte Strategien A–D."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .base import Strategy


def _frame(f: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"entry": False, "tag": "", "reason": ""}, index=f.index)


class TrendFollowing(Strategy):
    """Bot A: bestätigter Aufwärtstrend + Rücksetzer (Pullback) mit Wiederaufnahme."""
    key, label = "A_trend", "A – Trend Following"
    default_params = {"rsi_dip": 45, "rsi_trigger": 50, "lookback": 4}
    param_grid = {"rsi_dip": [40, 45], "rsi_trigger": [50, 55]}

    def signals(self, f, market):
        p = self.params
        s = _frame(f)
        trend = (f.regime == "bull") & (market.regime.reindex(f.index) != "bear") & (f.close > f.ema50) & (f.ema50 > f.ema200)
        dipped = f.rsi.rolling(p["lookback"]).min() < p["rsi_dip"]
        resume = (f.rsi > p["rsi_trigger"]) & (f.close > f.ema20) & (f.macd_hist > f.macd_hist.shift())
        e = (trend & dipped & resume).fillna(False)
        s.loc[e, "entry"] = True
        s.loc[e, "tag"] = "trend"
        s.loc[e, "reason"] = "Bull-Regime, Kurs>EMA50>EMA200, RSI-Rücksetzer und Wiederaufnahme"
        s["exit_trend"] = (f.close < f.ema50).fillna(False)
        return s


class MeanReversion(Strategy):
    """Bot B: Überdehnung unter das untere Bollinger-Band in Seitwärtsphasen."""
    key, label = "B_meanrev", "B – Mean Reversion"
    default_params = {"rsi_max": 30, "bb_k_exit": "mid"}
    param_grid = {"rsi_max": [25, 30, 35]}

    def signals(self, f, market):
        s = _frame(f)
        ok_regime = (f.regime == "range") & (market.regime.reindex(f.index).isin(["range", "bull", "unclear"]))
        e = (ok_regime & (f.close < f.bb_lo) & (f.rsi < self.params["rsi_max"])).fillna(False)
        s.loc[e, ["entry", "tag", "reason"]] = [True, "mr", "Range-Regime, Schluss unter unterem Bollinger-Band, RSI überverkauft"]
        s["exit_mr"] = (f.close >= f.bb_mid).fillna(False)
        return s


class Breakout(Strategy):
    """Bot C: Ausbruch über 20-Kerzen-Hoch nach Volatilitätskompression mit Volumenbestätigung."""
    key, label = "C_breakout", "C – Breakout"
    default_params = {"squeeze_rank": 0.30, "vol_mult": 1.5}
    param_grid = {"squeeze_rank": [0.2, 0.3, 0.4], "vol_mult": [1.2, 1.5]}

    def signals(self, f, market):
        p = self.params
        s = _frame(f)
        ok = ~f.regime.isin(["bear", "extreme"]) & (market.regime.reindex(f.index) != "bear")
        squeeze = f.bbw_rank.shift(1) < p["squeeze_rank"]
        e = (ok & squeeze & (f.close > f.donch_hi) & (f.volume > p["vol_mult"] * f.vol_sma) & (f.close > f.ema200)).fillna(False)
        s.loc[e, ["entry", "tag", "reason"]] = [True, "bo", "Ausbruch über 20-Kerzen-Hoch nach Kompression, Volumen bestätigt"]
        s["exit_bo"] = (f.close < f.donch_lo).fillna(False)
        return s


class AdaptiveHybrid(Strategy):
    """Bot D: Regime-Router. Bull→Trend, Range→Mean Reversion, Bear/Extrem/Unklar→kein Einstieg."""
    key, label = "D_hybrid", "D – Adaptive Hybrid"
    default_params = {"rsi_dip": 45, "rsi_trigger": 50, "lookback": 4, "rsi_max": 30}
    param_grid = {"rsi_dip": [40, 45], "rsi_max": [25, 30]}

    def signals(self, f, market):
        a = TrendFollowing(self.params).signals(f, market)
        b = MeanReversion(self.params).signals(f, market)
        s = a.copy()
        use_b = b.entry & ~a.entry
        s.loc[use_b, ["entry", "tag", "reason"]] = b.loc[use_b, ["entry", "tag", "reason"]].values
        s["exit_mr"] = b.exit_mr
        return s


class DailyTrend(Strategy):
    """Bot H: Positions-Trendfolge auf TAGESKERZEN (wenige Trades, große Bewegungen).

    Einstieg: Bull-Regime (Tag), Schluss über dem N-Tage-Hoch (Donchian) und über EMA50.
    Ausstieg: Schluss unter EMA(exit_ema) bzw. ATR-Stop / Trailing. Kein fixes Take-Profit.
    Läuft auf 1D-Daten (Engine mit bar_seconds=86400).
    """
    key, label = "H_daily_trend", "H – Daily Trend (Position)"
    timeframe = "1D"
    default_params = {"breakout": 20, "exit_ema": 20}
    param_grid = {"breakout": [10, 20, 30], "exit_ema": [20, 50]}

    def signals(self, f, market):
        p = self.params
        s = _frame(f)
        hi = f.high.rolling(p["breakout"]).max().shift(1)
        ema_exit = f.close.ewm(span=p["exit_ema"], adjust=False, min_periods=p["exit_ema"]).mean()
        ok = (f.regime == "bull") & (market.regime.reindex(f.index) != "bear")
        e = (ok & (f.close > hi) & (f.close > f.ema50)).fillna(False)
        s.loc[e, ["entry", "tag", "reason"]] = [True, "dt", f"Tages-Bull-Regime, Schluss über {p['breakout']}-Tage-Hoch und EMA50"]
        s["exit_dt"] = (f.close < ema_exit).fillna(False)
        return s


class RegimeAllocation(Strategy):
    """Bot I: Trendgefilterte Allokation (BTC/ETH halten, solange BTC-Tagesregime bullisch, sonst EUR).
    Sehr geringe Handelsfrequenz. Benötigt höhere Positionsgrößen → nur mit freigegebener Risikovariante sinnvoll."""
    key, label = "I_regime_alloc", "I – Regime-Allokation BTC/ETH"
    timeframe = "1D"
    default_params = {"products": ["BTC-EUR", "ETH-EUR"], "ema": 100}
    param_grid = {"ema": [50, 100, 150]}

    def signals(self, f, market):
        s = _frame(f)
        if f.attrs.get("product_id") not in self.params["products"]:
            s["exit_ra"] = False
            return s
        m = market.reindex(f.index)
        ema_m = m.close.ewm(span=self.params["ema"], adjust=False, min_periods=self.params["ema"]).mean()
        on = (m.close > ema_m) & (m.regime.isin(["bull", "range"])) & (f.close > f.ema50)
        e = on.fillna(False)
        s.loc[e, ["entry", "tag", "reason"]] = [True, "ra", f"BTC über EMA{self.params['ema']} (Tag), Regime freundlich"]
        s["exit_ra"] = (~on).fillna(False)
        return s


class RegimeAllocationHyst(RegimeAllocation):
    """Bot I2 (v0.2.0, vorab registriert): Regime-Allokation mit Hysterese-Band um die BTC-EMA."""
    key, label = "I2_regime_hyst", "I2 – Regime-Allokation mit Hysterese (v0.2)"
    default_params = {"products": ["BTC-EUR", "ETH-EUR"], "ema": 100, "band": 0.02}
    param_grid = {}  # feste Parameter (keine Optimierung)
    stability_grid = {"ema": [80, 100, 120], "band": [0.01, 0.02, 0.03]}  # nur Robustheitsprüfung

    def __init__(self, *a, version: str = "0.2.0", **kw):
        super().__init__(*a, version=version, **kw)

    def signals(self, f, market):
        s = _frame(f)
        s["exit_ra"] = False
        if f.attrs.get("product_id") not in self.params["products"]:
            return s
        m = market.reindex(f.index)
        e = m.close.ewm(span=self.params["ema"], adjust=False, min_periods=self.params["ema"]).mean()
        b = self.params["band"]
        friendly = m.regime.isin(["bull", "range"])
        entry = (m.close > e * (1 + b)) & friendly & (f.close > f.ema50)
        exit_ = (m.close < e * (1 - b)) | m.regime.isin(["bear", "extreme"])
        entry = entry.fillna(False)
        s.loc[entry, ["entry", "tag", "reason"]] = [True, "ra", f"BTC > EMA{self.params['ema']} +{b:.0%} (Hysterese), Regime freundlich"]
        s["exit_ra"] = exit_.fillna(False)
        return s
