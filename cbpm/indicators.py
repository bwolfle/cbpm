"""Technische Indikatoren – rein kausal (jeder Wert nutzt nur Daten bis einschließlich seiner Kerze)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100.0).where(up.notna())


def true_range(df: pd.DataFrame) -> pd.Series:
    pc = df.close.shift()
    return pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    up = df.high.diff()
    dn = -df.low.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    pdi = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    mdi = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def macd(close: pd.Series, fast: int = 12, slow: int = 26, sig: int = 9) -> tuple[pd.Series, pd.Series, pd.Series]:
    m = ema(close, fast) - ema(close, slow)
    s = ema(m, sig)
    return m, s, m - s


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> tuple[pd.Series, pd.Series, pd.Series]:
    mid = close.rolling(n).mean()
    sd = close.rolling(n).std(ddof=0)
    return mid - k * sd, mid, mid + k * sd


def add_all(df: pd.DataFrame, bars_per_day: int = 6) -> pd.DataFrame:
    """Berechnet den Standard-Indikatorsatz (Standard: 4h-Kerzen = 6 pro Tag)."""
    o = df.copy()
    c = o.close
    o["ema20"], o["ema50"], o["ema200"] = ema(c, 20), ema(c, 50), ema(c, 200)
    o["rsi"] = rsi(c, 14)
    o["macd"], o["macd_sig"], o["macd_hist"] = macd(c)
    o["adx"] = adx(o, 14)
    o["atr"] = atr(o, 14)
    o["atr_pct"] = o.atr / c
    o["bb_lo"], o["bb_mid"], o["bb_hi"] = bollinger(c, 20, 2.0)
    o["bb_width"] = (o.bb_hi - o.bb_lo) / o.bb_mid
    o["bbw_rank"] = o.bb_width.rolling(120, min_periods=60).rank(pct=True)
    o["vol_sma"] = o.volume.rolling(20).mean()
    o["vol_eur_24h"] = (o.volume * c).rolling(bars_per_day, min_periods=1).sum()
    o["donch_hi"] = o.high.rolling(20).max().shift(1)  # vorherige 20 Kerzen, ohne aktuelle
    o["donch_lo"] = o.low.rolling(20).min().shift(1)
    o["ret"] = c.pct_change()
    o["bar_move"] = (o.high - o.low) / o.open
    return o
