import numpy as np
import pandas as pd

from cbpm import reports
from cbpm.backtest import Backtester, prepare
from cbpm.portfolio.tax import Ledger, Tx
from cbpm.store import Store
from cbpm.strategies import RegimeAllocationHyst, maker_variant


def test_reports_once_per_period(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(reports.notify, "send", lambda *a, **k: sent.append(a[0]) or True)
    db = Store(tmp_path / "t.db")
    db.put("paper", {"start": "2026-12-01", "regimes": {"BTC-EUR": "bear"}, "bots": {"G_cash": {"metrics": {"final_equity": 100}}}})
    now = pd.Timestamp("2026-12-06 10:00", tz="UTC")  # Sonntag
    assert set(reports.maybe_send(db, now)) == {"Tag", "Woche", "Monat"}
    assert reports.maybe_send(db, now + pd.Timedelta(hours=4)) == []
    assert reports.maybe_send(db, now + pd.Timedelta(days=1)) == ["Tag", "Woche"]  # Montag = neue ISO-Woche


def test_freigrenze_buffer_warning():
    T = lambda s: pd.Timestamp(s, tz="UTC")
    L = Ledger().process([Tx(T("2026-01-02"), "BUY", "SOL", 10, 1000)])
    sim = L.simulate_sale("SOL", 5, 270, T("2026-03-01"), fee_rate=0)  # Gewinn 850 € ≥ 80 %
    assert any("80" in w for w in sim["warnings"])


def test_maker_variant_misses_fill_when_no_dip(candles):
    closes = 100 * np.cumprod(np.full(6 * 500, 1.001))
    df = candles(closes, spread=0.0)  # Tief = min(open, close) → nie unter Vorschluss
    d = prepare({"BTC-EUR": df, "ETH-EUR": df})
    for f in d.values():
        f["regime"] = "bull"
    bt = Backtester(d)
    base = RegimeAllocationHyst()
    m = maker_variant(base, "I2M_test", "test")
    assert m.entry_maker and not base.entry_maker
    r = bt.run(m, start=df.index[2000])
    assert len(r.trades) == 0 and r.rejections.get("Maker-Limit nicht gefüllt", 0) > 0
