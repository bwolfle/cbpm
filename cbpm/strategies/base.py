"""Strategie-Schnittstelle.

Eine regelbasierte Strategie liefert pro Markt einen DataFrame mit (am Kerzenschluss t bekannten) Spalten:
  entry: bool         – Einstiegssignal, Ausführung frühestens zur Eröffnung t+1
  tag: str            – Teilstrategie (für Hybrid)
  reason: str         – Begründung (Dashboard/Audit)
  exit_<tag>: bool    – optionales strategiespezifisches Ausstiegssignal
Die Strategie kennt KEINE Kontostände und kann keine Orders senden – das macht die Engine
nach Prüfung durch die Risk Engine.
"""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

from ..config import ExitParams, StrategyConfig


class Strategy:
    key = "base"
    label = "Basis"
    kind = "rules"  # rules | grid | buyhold | cash
    timeframe = "4h"  # 4h | 1D
    entry_maker = False  # True: Einstieg als Maker-Limit-Order (Vorkerzenschluss)
    default_params: dict = {}
    param_grid: dict = {}  # für Walk-Forward-Optimierung
    stability_grid: dict | None = None  # optional: Nachbarschaft für Stabilitätsprüfung bei festen Parametern

    def __init__(self, params: dict | None = None, exits: ExitParams | None = None, version: str = "0.1.0"):
        self.params = {**self.default_params, **(params or {})}
        self.exits = exits or ExitParams()
        self.version = version

    @property
    def config(self) -> StrategyConfig:
        return StrategyConfig(self.key, self.version, self.exits, dict(self.params))

    def with_params(self, params: dict | None = None, exits: dict | None = None) -> "Strategy":
        new = type(self)({**self.params, **(params or {})}, replace(self.exits, **(exits or {})), version=self.version)
        new.key, new.label, new.entry_maker = self.key, self.label, self.entry_maker
        return new

    def signals(self, f: pd.DataFrame, market: pd.DataFrame) -> pd.DataFrame:
        """f: Indikator-Frame des Marktes inkl. Spalte 'regime'; market: BTC-Frame inkl. 'regime'."""
        raise NotImplementedError

    def __repr__(self) -> str:
        return f"{self.key}({self.params}, {self.exits})"
