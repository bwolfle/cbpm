import numpy as np
import pandas as pd
import pytest

from cbpm.backtest import Backtester, prepare
from cbpm.config import CostModel, ExitParams, RiskLimits
from cbpm.strategies.base import Strategy
from cbpm.strategies import BuyAndHold, Cash


class EntryAt(Strategy):
    """Teststrategie: Einstiegssignal an festen Zeitpunkten."""
    key, label = "test", "Test"

    def __init__(self, when, **kw):
        super().__init__(**kw)
        self.when = set(when)

    def signals(self, f, market):
        s = pd.DataFrame({"entry": f.index.isin(list(self.when)), "tag": "t", "reason": "test"}, index=f.index)
        s["exit_t"] = False
        return s


def flat_market(candles, n=400, price=100.0):
    return candles(np.full(n, price), spread=0.001)


def bt_for(df, **kw):
    data = prepare({"BTC-EUR": df})
    data["BTC-EUR"]["regime"] = "bull"
    return Backtester(data, limits=RiskLimits(min_24h_volume_eur=0, max_bar_move_pct=1), **kw)


def test_entry_executes_next_open_with_costs(candles):
    df = flat_market(candles)
    t = df.index[300]
    bt = bt_for(df)
    r = bt.run(EntryAt([t], exits=ExitParams(max_hold_bars=5, take_profit_pct=0)), start=df.index[250])
    tr = r.trades[0]
    assert pd.Timestamp(tr.entry_ts) == df.index[301]  # nächste Kerze
    c = CostModel()
    assert tr.entry_price == pytest.approx(df.open.iloc[301] * (1 + c.slippage))
    assert tr.pnl_eur < 0  # flacher Markt → Verlust in Höhe der Kosten
    assert tr.exit_reason == "max. Haltedauer"


def test_stop_before_take_profit_same_bar(candles):
    closes = np.full(400, 100.0)
    df = candles(closes, spread=0.001)
    i = 302
    df.iloc[i, df.columns.get_loc("high")] = 110
    df.iloc[i, df.columns.get_loc("low")] = 90
    bt = bt_for(df)
    r = bt.run(EntryAt([df.index[300]]), start=df.index[250])
    assert r.trades[0].exit_reason.startswith("Stop")


def test_gap_through_stop_fills_at_open(candles):
    closes = np.full(400, 100.0)
    closes[302:] = 80.0
    df = candles(closes, spread=0.001)
    df.iloc[302, df.columns.get_loc("open")] = 80.0
    bt = bt_for(df)
    r = bt.run(EntryAt([df.index[300]]), start=df.index[250])
    t = r.trades[0]
    assert t.exit_reason == "Stop (Gap)" and t.exit_price == pytest.approx(80.0 * (1 - CostModel().slippage))


def test_no_lookahead_signal_cannot_use_same_bar(candles):
    """Ein Signal an der letzten Kerze des Fensters darf keinen Trade mehr erzeugen."""
    df = flat_market(candles)
    bt = bt_for(df)
    r = bt.run(EntryAt([df.index[-1]]), start=df.index[250])
    assert len(r.trades) == 0


def test_cash_and_buyhold(candles):
    df = candles(np.linspace(100, 200, 400))
    data = prepare({"BTC-EUR": df, "ETH-EUR": df})
    bt = Backtester(data)
    c = bt.run(Cash(), start=df.index[10])
    assert (c.equity == 100).all()
    b = bt.run(BuyAndHold(), start=df.index[10])
    assert b.equity.iloc[-1] > 150


def test_equity_accounting_consistent(candles):
    rng = np.random.default_rng(3)
    df = candles(100 * np.cumprod(1 + rng.normal(0, 0.02, 600)))
    bt = bt_for(df)
    r = bt.run(EntryAt(list(df.index[250:590:15])), start=df.index[240])
    pnl = sum(t.pnl_eur for t in r.trades)
    assert r.equity.iloc[-1] == pytest.approx(100 + pnl, abs=1e-6)
