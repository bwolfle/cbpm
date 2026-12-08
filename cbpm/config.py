"""Zentrale Konfiguration. Alle Strategieparameter sind UNGETESTETE Hypothesen,
bis sie im Backtest/Walk-Forward/Paper-Trading validiert wurden."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict

# Handelsuniversum: EUR-Spotpaare mit ausreichender Liquidität auf Coinbase (Stand 12/2026).
# Hinweis Survivorship Bias: Die Liste basiert auf HEUTE liquiden Märkten.
UNIVERSE = ["BTC-EUR", "ETH-EUR", "SOL-EUR", "XRP-EUR", "ADA-EUR", "LTC-EUR", "DOT-EUR", "LINK-EUR"]
STABLECOINS = {"USDC", "USDT", "EURC", "DAI"}


@dataclass(frozen=True)
class CostModel:
    """Gebührenannahmen. Konservativ: Coinbase Help Center listet für <10k$ Monatsvolumen
    0,40 % Maker / 0,60 % Taker; Sekundärquellen nennen seit 09/2026 für die EU 0,25 %/0,50 %.
    Der tatsächliche Satz wird später über GET /api/v3/brokerage/transaction_summary geprüft."""
    maker_fee: float = 0.004
    taker_fee: float = 0.006
    slippage: float = 0.0005  # je Seite, für kleine Orders in liquiden EUR-Märkten
    entry_is_maker: bool = False  # konservativ: Einstieg als Taker
    min_order_eur: float = 1.0  # quote_min_size laut Produkt-API

    def entry_cost(self) -> float:
        return (self.maker_fee if self.entry_is_maker else self.taker_fee) + (0 if self.entry_is_maker else self.slippage)

    def exit_cost(self) -> float:  # Stops/Time-Exits sind Taker
        return self.taker_fee + self.slippage

    def round_trip(self) -> float:
        return self.entry_cost() + self.exit_cost()


@dataclass(frozen=True)
class RiskLimits:
    max_position_pct: float = 0.30
    max_exposure_pct: float = 0.60
    risk_per_trade_pct: float = 0.01
    max_positions: int = 2
    daily_loss_limit_pct: float = 0.02
    weekly_loss_limit_pct: float = 0.05
    max_drawdown_pct: float = 0.10
    consecutive_loss_pause: int = 3
    pause_bars_after_losses: int = 6  # 6 × 4h = 24h Pause
    max_correlation: float = 0.85  # darüber gelten zwei Positionen als ein Risikoblock
    max_bar_move_pct: float = 0.15  # extreme Kerze -> keine neuen Positionen
    max_data_age_bars: int = 2
    min_24h_volume_eur: float = 100_000.0


@dataclass(frozen=True)
class ExitParams:
    stop_loss_pct: float = 0.02
    take_profit_pct: float = 0.05
    trail_activation_pct: float = 0.03
    trail_distance_pct: float = 0.015
    max_hold_bars: int = 18  # 72h bei 4h-Kerzen
    atr_stop_mult: float = 0.0  # >0: ATR-basierter Stop statt fixem Prozentwert


@dataclass(frozen=True)
class StrategyConfig:
    name: str
    version: str = "0.1.0"
    exits: ExitParams = field(default_factory=ExitParams)
    params: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def costs_from_fee_tier(fee_tier: dict | None, default: CostModel | None = None) -> CostModel:
    """Echte Coinbase-Gebührenstufe (aus GET transaction_summary) übernehmen; sonst konservative Annahme.
    Plausibilitätsgrenzen schützen vor fehlerhaften API-Werten."""
    base = default or CostModel()
    try:
        maker = float(fee_tier["maker_fee_rate"])
        taker = float(fee_tier["taker_fee_rate"])
    except (TypeError, KeyError, ValueError):
        return base
    if not (0 <= maker <= 0.02 and 0 < taker <= 0.02 and maker <= taker):
        return base
    from dataclasses import replace
    return replace(base, maker_fee=maker, taker_fee=taker)
