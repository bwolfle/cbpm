"""Marktphasen-Erkennung auf Tagesbasis, kausal auf 4h-Kerzen übertragen.

Phasen: bull, bear, range, extreme, unclear.
Ein Tageslabel für Tag D wird erst ab dem Ende von Tag D (=D+1 00:00 UTC) verwendet.
"""
from __future__ import annotations

import pandas as pd

from . import indicators as ind

REGIMES = ("bull", "bear", "range", "extreme", "unclear")


def daily_from_4h(df: pd.DataFrame) -> pd.DataFrame:
    d = df[["open", "high", "low", "close", "volume"]].resample("1D", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    return d.dropna()


def classify_daily(d: pd.DataFrame, adx_range: float = 20.0, extreme_mult: float = 2.0, extreme_day: float = 0.10) -> pd.Series:
    c = d.close
    e50, e200 = ind.ema(c, 50), ind.ema(c, 200)
    adx = ind.adx(d, 14)
    atrp = ind.atr(d, 14) / c
    atr_med = atrp.rolling(90, min_periods=30).median()
    day_ret = c.pct_change().abs()
    lab = pd.Series("unclear", index=d.index)
    bull = (c > e200) & (e50 > e200) & (e50.diff(5) > 0)
    bear = (c < e200) & (e50 < e200)
    rng = adx < adx_range
    extreme = (atrp > extreme_mult * atr_med) | (day_ret > extreme_day)
    lab[bear] = "bear"
    lab[bull] = "bull"
    lab[rng & ~bear] = "range"  # schwacher Trend über/um EMA200
    lab[extreme] = "extreme"
    lab[e200.isna()] = "unclear"
    return lab


def regime_4h(df4h: pd.DataFrame, **kw) -> pd.Series:
    d = daily_from_4h(df4h)
    lab = classify_daily(d, **kw)
    lab.index = lab.index + pd.Timedelta(days=1)  # erst nach Tagesschluss bekannt
    return lab.reindex(df4h.index, method="ffill").fillna("unclear")
