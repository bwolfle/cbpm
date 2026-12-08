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


def _v2(typ, amt, cur, eur, ts, tid, **extra):
    return {"id": tid, "type": typ, "amount": {"amount": str(amt), "currency": cur},
            "native_amount": {"amount": str(eur), "currency": "EUR"}, "created_at": ts, **extra}


def test_eth2_migration_reward_and_dedupe():
    from collections import Counter
    from scripts.analyze_portfolio import v2_to_tx
    from cbpm.portfolio.tax import Ledger
    raw = [
        _v2("buy", "0.01", "ETH", "20", "2023-01-01T00:00:00Z", "a"),
        _v2("staking_transfer", "-0.01", "ETH", "20", "2023-01-02T00:00:00Z", "b"),
        _v2("staking_transfer", "0.01", "ETH2", "20", "2023-01-02T00:00:00Z", "c"),
        _v2("staking_reward", "0.0002", "ETH2", "0.4", "2023-02-01T00:00:00Z", "d"),
        _v2("retail_eth2_deprecation", "-0.0102", "ETH2", "30", "2024-01-01T00:00:00Z", "e"),
        _v2("retail_eth2_deprecation", "0.0102", "ETH", "30", "2024-01-01T00:00:00Z", "f"),
        _v2("buy", "10", "MATIC", "8", "2023-03-01T00:00:00Z", "g"),
        _v2("asset_migration", "-10", "MATIC", "5", "2024-09-10T00:00:00Z", "h"),
        _v2("asset_migration", "10", "POL", "5", "2024-09-10T00:00:00Z", "i"),
        _v2("send", "19.5", "AMP", "1", "2021-11-18T00:00:00Z", "j", details={"subtitle": "From Coinbase Earn"}),
        _v2("tx", "3", "XLM", "1", "2021-11-18T00:00:00Z", "k"),
    ]
    unknown = Counter()
    txs = [x for x in (v2_to_tx(t, unknown) for t in raw) if x]
    assert not unknown
    led = Ledger().process(txs)
    eth = sum(l.qty for l in led.lots["ETH"])
    assert abs(eth - 0.0102) < 1e-12  # ETH2 vollständig in ETH aufgegangen
    pol = led.lots["POL"]
    assert abs(sum(l.qty for l in pol) - 10) < 1e-9 and str(pol[0].acquired.date()) == "2023-03-01" and pol[0].cost_eur == 8
    assert not led.lots["MATIC"] and not led.disposals
    assert led.lots["AMP"][0].cost_eur == 1 and any(i["asset"] == "AMP" and i["kind"].startswith("§22 Nr.3 Prämie") for i in led.income)
    xlm_w = [w for w in led.warnings if w.startswith("XLM:")]
    assert len(xlm_w) == 1 and "steuerfrei" in xlm_w[0]


def test_capital_policy_swap_only(tmp_path):
    import pandas as pd
    from cbpm.portfolio.permissions import Permissions
    from cbpm.portfolio.tax import Ledger, Tx
    p = Permissions.load(tmp_path / "missing.json")
    assert p.frozen and not p.capital.new_capital_allowed  # sicherer Standard auch ohne Datei
    assert not p.may_buy("ETH", 10, 100)[0]  # eingefroren
    p.frozen = False
    assert not p.may_buy("ETH", 50, 20)[0]  # über Verkaufserlöse hinaus = neues Kapital
    assert p.may_buy("ETH", 20, 20)[0]
    p.save(tmp_path / "p.json")
    assert Permissions.load(tmp_path / "p.json").capital.swap_via == ("EUR", "USDC")
    led = Ledger().process([Tx(pd.Timestamp("2022-01-01", tz="UTC"), "BUY", "BTC", 0.01, 300.0)])
    sw = led.simulate_swap("BTC", 0.01, 80000, "ETH", 2500, pd.Timestamp("2026-12-08", tz="UTC"), 0.005)
    assert sw["new_capital_eur"] == 0 and sw["taxable_gain_eur"] == 0
    assert sw["to_value_eur"] < 800 and sw["to_tax_free_from"] == "2027-12-09"
    assert any("NEUE Haltefrist" in w for w in sw["warnings"])


def test_risk_engine_no_buy_without_cash():
    import pandas as pd
    from cbpm.config import CostModel, RiskLimits
    from cbpm.risk import OrderIntent, RiskEngine, RiskState
    st = RiskState(equity=100, cash=0, peak_equity=100, day_start_equity=100, week_start_equity=100)
    d = RiskEngine(RiskLimits(), CostModel()).check(st, OrderIntent("BTC-EUR", "BUY", pd.Timestamp("2026-12-08", tz="UTC"), 80000, 0.02, "x1", "t"))
    assert not d.approved and not d.checks["self_financed"]
