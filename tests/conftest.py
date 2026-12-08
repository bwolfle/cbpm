import numpy as np
import pandas as pd
import pytest


def make_candles(closes, start="2024-01-01", freq="4h", spread=0.002, volume=1000.0):
    idx = pd.date_range(start, periods=len(closes), freq=freq, tz="UTC")
    c = pd.Series(closes, index=idx, dtype=float)
    o = c.shift(1).fillna(c.iloc[0])
    hi = np.maximum(o, c) * (1 + spread)
    lo = np.minimum(o, c) * (1 - spread)
    df = pd.DataFrame({"open": o, "high": hi, "low": lo, "close": c, "volume": volume}, index=idx)
    df.index.name = "ts"
    return df


@pytest.fixture
def candles():
    return make_candles
