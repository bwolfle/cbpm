from .base import Strategy
from .rules import TrendFollowing, MeanReversion, Breakout, AdaptiveHybrid, DailyTrend, RegimeAllocation, RegimeAllocationHyst
from .special import GridTrading, BuyAndHold, Cash

__all__ = ["Strategy", "TrendFollowing", "MeanReversion", "Breakout", "AdaptiveHybrid", "DailyTrend", "RegimeAllocation", "RegimeAllocationHyst",
           "GridTrading", "BuyAndHold", "Cash", "maker_variant"]


def maker_variant(strat, key: str, label: str, version: str = "0.2.0"):
    """Erzeugt eine Variante mit Maker-Einstieg (vorab registriert in docs/HYPOTHESEN_v0.2.md)."""
    v = strat.with_params()
    v.key, v.label, v.entry_maker, v.version = key, label, True, version
    v.stability_grid = getattr(strat, "stability_grid", None)
    return v
