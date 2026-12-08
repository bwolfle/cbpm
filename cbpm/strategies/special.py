"""Bots E–G: Grid, Buy & Hold, Cash (eigene Simulationslogik in der Engine)."""
from __future__ import annotations

from .base import Strategy


class GridTrading(Strategy):
    """Bot E: Grid nur im Range-Regime; Abstand muss Maker-Round-Trip deutlich übersteigen."""
    key, label, kind = "E_grid", "E – Grid Trading", "grid"
    default_params = {"levels": 4, "atr_mult": 1.0, "min_edge_mult": 2.0, "products": ["BTC-EUR", "ETH-EUR"]}
    param_grid = {"levels": [3, 5], "atr_mult": [0.75, 1.5]}


class BuyAndHold(Strategy):
    key, label, kind = "F_buyhold", "F – Buy & Hold", "buyhold"
    default_params = {"products": ["BTC-EUR", "ETH-EUR"]}  # 50/50 – Standardvergleich


class Cash(Strategy):
    key, label, kind = "G_cash", "G – Cash (EUR)", "cash"
