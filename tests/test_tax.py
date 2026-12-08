import pandas as pd
import pytest

from cbpm.portfolio.importer import parse_coinbase_csv
from cbpm.portfolio.permissions import CoinPermission, Permissions
from cbpm.portfolio.tax import Ledger, Tx

T = lambda s: pd.Timestamp(s, tz="UTC")


def test_fifo_and_holding_period():
    L = Ledger().process([
        Tx(T("2024-01-10"), "BUY", "BTC", 1.0, 30000, 30),
        Tx(T("2025-06-01"), "BUY", "BTC", 1.0, 60000, 60),
        Tx(T("2025-07-01"), "SELL", "BTC", 1.5, 90000, 90),
    ])
    d = L.disposals
    assert len(d) == 2
    assert not d[0].taxable and d[0].cost_eur == pytest.approx(30030)
    assert d[1].taxable and d[1].qty == pytest.approx(0.5)
    assert d[1].gain_eur == pytest.approx(0.5 * (60000 - 60) - 30030)


def test_holding_period_boundary():
    L = Ledger().process([Tx(T("2024-03-01"), "BUY", "ETH", 1, 1000)])
    exactly_one_year = L.simulate_sale("ETH", 1, 2000, T("2025-03-01"))
    after = L.simulate_sale("ETH", 1, 2000, T("2025-03-02"))
    assert exactly_one_year["lots"][0]["taxable"] is True
    assert after["lots"][0]["taxable"] is False


def test_freigrenze_warning():
    L = Ledger().process([Tx(T("2026-01-02"), "BUY", "SOL", 10, 1000), Tx(T("2026-02-01"), "SELL", "SOL", 5, 1400)])
    assert L.year_summary(2026)["net_gain_23_eur"] == pytest.approx(900)
    sim = L.simulate_sale("SOL", 5, 300, T("2026-03-01"), fee_rate=0)
    assert any("Freigrenze" in w for w in sim["warnings"])


def test_unknown_cost_never_invented():
    L = Ledger().process([Tx(T("2023-01-01"), "RECEIVE", "ADA", 100, None), Tx(T("2023-06-01"), "SELL", "ADA", 50, 20)])
    assert L.disposals[0].gain_eur is None and L.disposals[0].cost_eur is None
    assert any("Anschaffungskosten" in w for w in L.warnings)


def test_staking_income_and_own_lot():
    L = Ledger().process([Tx(T("2026-01-01"), "STAKING_REWARD", "ETH", 0.01, 30)])
    assert L.year_summary(2026)["staking_income_eur"] == 30
    assert L.holdings()["ETH"][0].source == "Staking-Reward"


CSV = """You can use this transaction report to inform your likely tax obligations.
Transactions
User,x
ID,Timestamp,Transaction Type,Asset,Quantity Transacted,Price Currency,Price at Transaction,Subtotal,Total (inclusive of fees and/or spread),Fees and/or Spread,Notes
a1,2023-02-01 10:00:00 UTC,Buy,BTC,0.01,EUR,€20000.00,€200.00,€202.99,€2.99,Bought
a2,2024-05-01 10:00:00 UTC,Convert,BTC,0.005,EUR,€60000.00,€300.00,€300.00,€0.00,Converted 0.005 BTC to 0.1 ETH
a3,2024-06-01 10:00:00 UTC,Staking Income,ETH,0.001,EUR,€3000.00,€3.00,€3.00,€0.00,
a4,2024-07-01 10:00:00 UTC,Retail Staking Transfer,ETH,0.05,EUR,€3000.00,€150.00,€150.00,€0.00,
"""


def test_csv_import():
    txs, warn = parse_coinbase_csv(CSV)
    kinds = [(t.kind, t.asset) for t in txs]
    assert kinds == [("BUY", "BTC"), ("SELL", "BTC"), ("BUY", "ETH"), ("STAKING_REWARD", "ETH")]
    L = Ledger().process(txs)
    assert not L.disposals[0].taxable  # > 1 Jahr gehalten
    assert L.disposals[0].gain_eur == pytest.approx(300 - 202.99 / 2)


def test_permissions_default_frozen():
    p = Permissions()
    ok, why = p.may_sell("BTC", 0.1, 1.0, taxable=False)
    assert not ok and "eingefroren" in why
    p.frozen = False
    p.coins["BTC"] = CoinPermission(mode="allow_partial_sell", min_holding_qty=0.5, max_tradable_share=0.3)
    assert p.may_sell("BTC", 0.2, 1.0, taxable=False)[0]
    assert not p.may_sell("BTC", 0.2, 1.0, taxable=True)[0]
    assert not p.may_sell("BTC", 0.6, 1.0, taxable=False)[0]
