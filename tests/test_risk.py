import pandas as pd
import pytest

from cbpm.config import CostModel, RiskLimits
from cbpm.risk import OrderIntent, RiskEngine, RiskState

TS = pd.Timestamp("2026-01-05 08:00", tz="UTC")


def eng(**kw):
    return RiskEngine(RiskLimits(**kw), CostModel())


def state(eq=100.0):
    return RiskState(equity=eq, cash=eq, peak_equity=eq, day_start_equity=eq, week_start_equity=eq,
                     current_day=TS.date(), current_week=(TS.isocalendar().year, TS.isocalendar().week))


def intent(pid="BTC-EUR", oid="o1", sd=0.02, **kw):
    return OrderIntent(pid, "BUY", TS, 40000.0, sd, oid, "test", **kw)


def test_position_size_respects_risk_and_costs():
    e, s = eng(), state()
    d = e.check(s, intent())
    assert d.approved
    rt = CostModel().round_trip()
    # Verlust bei Stop inkl. Kosten <= 1 % des Kapitals
    assert d.size_eur * (0.02 + rt) <= 1.0 + 1e-9
    assert d.size_eur <= 30.0 + 1e-9


def test_max_position_cap():
    d = eng().check(state(), intent(sd=0.001))
    assert d.size_eur == pytest.approx(30.0)


def test_duplicate_order_rejected():
    e, s = eng(), state()
    assert e.check(s, intent(oid="x")).approved
    d = e.check(s, intent(pid="ETH-EUR", oid="x"))
    assert not d.approved and any("doppelte" in r for r in d.reasons)


def test_kill_switch_blocks_buys_not_sells():
    e, s = eng(), state()
    s.kill_switch = True
    assert not e.check(s, intent()).approved
    sell = OrderIntent("BTC-EUR", "SELL", TS, 40000, 0.02, "s1", "test")
    assert e.check(s, sell).approved


def test_daily_and_weekly_loss_limits():
    e, s = eng(), state()
    s.equity = 97.9  # -2,1 % am Tag
    d = e.check(s, intent())
    assert not d.approved and not d.checks["daily_loss"]
    s2 = state()
    s2.day_start_equity = 95.0
    s2.week_start_equity = 100.0
    s2.equity = 94.9
    d2 = e.check(s2, intent(oid="o2"))
    assert not d2.checks["weekly_loss"]


def test_drawdown_triggers_pause_research_and_kill_live():
    e = RiskEngine(RiskLimits(), CostModel(), research_mode=True)
    s = state()
    e.on_bar(s, TS, 100)
    ev = e.on_bar(s, TS + pd.Timedelta(hours=4), 89)
    assert ev and s.paused_until is not None
    live = RiskEngine(RiskLimits(), CostModel(), research_mode=False)
    s2 = state()
    live.on_bar(s2, TS, 100)
    live.on_bar(s2, TS + pd.Timedelta(hours=4), 89)
    assert s2.kill_switch


def test_three_losses_pause():
    e, s = eng(), state()
    for k in range(3):
        e.on_trade_closed(s, TS, -0.5)
    assert s.paused_until is not None and "Verlusttrades" in s.pause_reason
    assert not e.check(s, intent()).approved


def test_max_positions_and_correlation():
    e, s = eng(max_positions=2), state()
    s.open_positions = {"BTC-EUR": 20.0}
    d = e.check(s, intent(pid="ETH-EUR", correlations={"BTC-EUR": 0.92}))
    assert d.approved and any("halbiert" in r for r in d.reasons)
    s.open_positions = {"BTC-EUR": 20.0, "ETH-EUR": 20.0}
    assert not e.check(s, intent(pid="SOL-EUR", oid="o3")).approved


@pytest.mark.parametrize("field,val,check", [("api_healthy", False, "api_healthy"), ("reconciled", False, "reconciled")])
def test_infrastructure_failures_block(field, val, check):
    e, s = eng(), state()
    setattr(s, field, val)
    d = e.check(s, intent())
    assert not d.approved and not d.checks[check]


def test_stale_data_and_volatility_and_liquidity():
    e, s = eng(), state()
    d = e.check(s, intent(data_ts=TS - pd.Timedelta(hours=24), bar_move_pct=0.2, vol_eur_24h=10))
    assert not d.checks["data_fresh"] and not d.checks["volatility"] and not d.checks["liquidity"]


def test_limits_are_immutable():
    lim = RiskLimits()
    with pytest.raises(Exception):
        lim.risk_per_trade_pct = 0.5
