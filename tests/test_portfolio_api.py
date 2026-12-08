"""Ende-zu-Ende-Test der Portfolioanalyse mit simuliertem Coinbase-Client (realistische Antwortformate)."""
import numpy as np
import pandas as pd

from cbpm.broker import readonly
from cbpm.portfolio.analysis import analyze
from cbpm.portfolio.tax import Ledger
from scripts.analyze_portfolio import collect_from_api, v2_to_tx


def tx(id_, typ, cur, amt, eur, ts):
    return {"id": id_, "type": typ, "amount": {"amount": str(amt), "currency": cur},
            "native_amount": {"amount": str(eur), "currency": "EUR"}, "created_at": ts}


class FakeClient(readonly.ReadOnlyClient):
    def __init__(self):
        self.allow_trade_permission = False
        self.pages = {
            "/api/v3/brokerage/key_permissions": {"can_view": True, "can_trade": False, "can_transfer": False,
                                                  "portfolio_uuid": "p1", "portfolio_type": "DEFAULT"},
            "/api/v3/brokerage/accounts": {"accounts": [
                {"currency": "BTC", "available_balance": {"value": "0.01"}, "hold": {"value": "0"}},
                {"currency": "ETH", "available_balance": {"value": "0.2"}, "hold": {"value": "0.05"}},
                {"currency": "EUR", "available_balance": {"value": "12.5"}, "hold": {"value": "0"}}], "has_next": False},
            "/api/v3/brokerage/transaction_summary": {"fee_tier": {"maker_fee_rate": "0.0025", "taker_fee_rate": "0.005"}},
            "/v2/accounts": [{"data": [{"id": "a-btc"}], "pagination": {"next_uri": "/v2/accounts?limit=100&starting_after=a%2Dbtc"}},
                             {"data": [{"id": "a-eth"}], "pagination": {"next_uri": None}}],
            "/v2/accounts/a-btc/transactions": [{"data": [
                tx("1", "buy", "BTC", 0.02, 400, "2023-03-01T10:00:00Z"),
                tx("2", "sell", "BTC", -0.01, 600, "2024-06-01T10:00:00Z"),
                tx("3", "exchange_deposit", "BTC", -0.001, 30, "2024-07-01T10:00:00Z"),
                tx("4", "mystery_type", "BTC", 0.001, 30, "2024-07-02T10:00:00Z")], "pagination": {}}],
            "/v2/accounts/a-eth/transactions": [{"data": [
                tx("5", "trade", "ETH", 0.25, 500, "2025-05-01T10:00:00Z"),
                tx("6", "staking_reward", "ETH", 0.001, 2.5, "2026-02-01T10:00:00Z")], "pagination": {}}],
        }
        self.calls = []

    def _get(self, path, params=None):
        self.calls.append((path, params))
        v = self.pages[path]
        if isinstance(v, list):  # paginiert
            idx = 1 if params and "starting_after" in params else 0
            return v[idx]
        return v


def test_collect_and_analyze_end_to_end(candles):
    cli = FakeClient()
    balances, txs, warnings, fee = collect_from_api(cli)
    assert balances["ETH"]["qty"] == 0.25 and balances["EUR"]["qty"] == 12.5
    assert fee["taker_fee_rate"] == "0.005"
    assert ("/v2/accounts", {"limit": "100", "starting_after": "a-btc"}) in cli.calls  # URL-dekodiert
    kinds = sorted((t.kind, t.asset) for t in txs)
    assert kinds == [("BUY", "BTC"), ("BUY", "ETH"), ("SELL", "BTC"), ("STAKING_REWARD", "ETH")]
    assert any("mystery_type" in w for w in warnings)
    L = Ledger().process(txs)
    assert L.disposals[0].taxable is False  # > 1 Jahr gehalten
    daily = {p: candles(np.linspace(100, 150, 400), freq="1D") for p in ("BTC-EUR", "ETH-EUR")}
    res = analyze(balances, L, {"BTC": 40000, "ETH": 2500}, daily, {"BTC-EUR": 2e7, "ETH-EUR": 7e6},
                  now=pd.Timestamp("2026-12-08", tz="UTC"))
    h = {x["asset"]: x for x in res["holdings"]}
    assert h["BTC"]["klass_label"] == "Langfristig halten" and h["BTC"]["tax_free_qty"] == 0.01
    assert h["ETH"]["cost_known_share"] == 1.0
    assert any(r.startswith("ETH:") for r in res["reconciliation"])  # 0,251 Historie vs. 0,25 Kontostand
    assert res["tax"]["staking_income_eur"] == 2.5
    assert all(len(x["reasons"]) > 0 for x in res["holdings"])


def test_permission_violation_stops_before_reading_data():
    cli = FakeClient()
    cli.pages["/api/v3/brokerage/key_permissions"]["can_transfer"] = True
    try:
        collect_from_api(cli)
        assert False
    except readonly.PermissionViolation:
        pass
    assert [c[0] for c in cli.calls] == ["/api/v3/brokerage/key_permissions"]


def test_v2_internal_and_fiat_ignored():
    assert v2_to_tx(tx("x", "fiat_deposit", "EUR", 100, 100, "2026-01-01T00:00:00Z")) is None
    assert v2_to_tx(tx("y", "staking_transfer", "ETH", -1, 2500, "2026-01-01T00:00:00Z")) is None
    assert v2_to_tx(tx("z", "send", "ETH", 1, 2500, "2026-01-01T00:00:00Z")).kind == "RECEIVE"


def test_costs_from_fee_tier():
    from cbpm.config import CostModel, costs_from_fee_tier
    c = costs_from_fee_tier({"maker_fee_rate": "0.0025", "taker_fee_rate": "0.005"})
    assert (c.maker_fee, c.taker_fee) == (0.0025, 0.005)
    assert costs_from_fee_tier(None) == CostModel()
    assert costs_from_fee_tier({"maker_fee_rate": "0.5", "taker_fee_rate": "0.9"}) == CostModel()  # unplausibel
