import numpy as np
import pandas as pd

from cbpm import indicators as ind
from cbpm.regime import regime_4h


def test_indicators_are_causal(candles):
    """Look-ahead-Test: Änderung zukünftiger Daten darf vergangene Indikatorwerte nicht ändern."""
    rng = np.random.default_rng(1)
    closes = 100 * np.cumprod(1 + rng.normal(0, 0.01, 800))
    df = candles(closes)
    a = ind.add_all(df)
    df2 = df.copy()
    df2.iloc[600:, :4] *= 1.5
    b = ind.add_all(df2)
    cols = ["ema20", "ema50", "ema200", "rsi", "macd", "adx", "atr", "bb_lo", "bb_hi", "donch_hi", "bbw_rank"]
    pd.testing.assert_frame_equal(a[cols].iloc[:600], b[cols].iloc[:600])


def test_regime_is_causal(candles):
    rng = np.random.default_rng(2)
    closes = 100 * np.cumprod(1 + rng.normal(0.001, 0.01, 6 * 400))
    df = candles(closes)
    r1 = regime_4h(df)
    df2 = df.copy()
    df2.iloc[2000:, :4] *= 0.3
    r2 = regime_4h(df2)
    # Tageslabel wird erst ab Folgetag verwendet → alles bis zur Manipulation identisch
    assert (r1.iloc[:2000] == r2.iloc[:2000]).all()


def test_rsi_bounds(candles):
    df = candles(np.linspace(100, 200, 300))
    r = ind.rsi(df.close).dropna()
    assert r.between(0, 100).all() and r.iloc[-1] > 90


def test_regime_labels_bull_and_bear(candles):
    up = candles(100 * np.cumprod(np.full(6 * 400, 1.0015)))
    down = candles(100 * np.cumprod(np.full(6 * 400, 0.9985)))
    assert regime_4h(up).iloc[-1] in ("bull", "range")
    assert regime_4h(down).iloc[-1] in ("bear", "range")
