"""Zentrale Risk Engine.

Jede Order-Absicht (OrderIntent) muss `RiskEngine.check()` passieren. Die Engine ist
strategieunabhängig, deterministisch und kann von keiner Strategie/KI-Komponente
umgangen oder in ihren Limits erhöht werden (Limits sind frozen dataclasses; eine
Änderung erfordert eine neue, versionierte Konfiguration).

Verkäufe/Schutz-Exits werden NIE blockiert – nur neue Risiken.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .config import CostModel, RiskLimits


@dataclass
class OrderIntent:
    product_id: str
    side: str  # "BUY" | "SELL"
    ts: pd.Timestamp
    price: float
    stop_dist_pct: float  # Abstand Einstieg->Stop als Anteil
    client_order_id: str
    strategy: str
    reason: str = ""
    bar_move_pct: float = 0.0
    vol_eur_24h: float = float("inf")
    data_ts: pd.Timestamp | None = None  # Zeitstempel der letzten Marktdaten
    correlations: dict[str, float] = field(default_factory=dict)  # zu offenen Positionen


@dataclass
class Decision:
    approved: bool
    size_eur: float
    reasons: list[str]
    checks: dict[str, bool]


@dataclass
class RiskState:
    equity: float
    cash: float
    peak_equity: float
    day_start_equity: float
    week_start_equity: float
    open_positions: dict[str, float] = field(default_factory=dict)  # product -> Marktwert EUR
    consecutive_losses: int = 0
    paused_until: pd.Timestamp | None = None
    pause_reason: str = ""
    kill_switch: bool = False
    api_healthy: bool = True
    reconciled: bool = True  # lokaler Stand stimmt mit Börse überein
    seen_order_ids: set[str] = field(default_factory=set)
    current_day: object = None
    current_week: object = None
    drawdown_halts: int = 0


class RiskEngine:
    def __init__(self, limits: RiskLimits, costs: CostModel, bar_seconds: int = 14400,
                 dd_pause_bars: int = 180, research_mode: bool = True):
        self.L = limits
        self.C = costs
        self.bar = pd.Timedelta(seconds=bar_seconds)
        self.dd_pause_bars = dd_pause_bars
        # research_mode: nach DD-Stopp Pause + Peak-Reset (für aussagekräftige Backtests).
        # Live: DD-Stopp ist dauerhaft bis zur manuellen Freigabe.
        self.research_mode = research_mode

    # ---------- Zustandsfortschreibung ----------
    def on_bar(self, st: RiskState, ts: pd.Timestamp, equity: float) -> list[str]:
        events: list[str] = []
        st.equity = equity
        day, week = ts.date(), (ts.isocalendar().year, ts.isocalendar().week)
        if st.current_day != day:
            st.current_day, st.day_start_equity = day, equity
        if st.current_week != week:
            st.current_week, st.week_start_equity = week, equity
        st.peak_equity = max(st.peak_equity, equity)
        dd = 1 - equity / st.peak_equity if st.peak_equity > 0 else 0.0
        if dd >= self.L.max_drawdown_pct and not self._paused(st, ts):
            st.drawdown_halts += 1
            if self.research_mode:
                self._pause(st, ts + self.dd_pause_bars * self.bar, f"Max-Drawdown {dd:.1%} erreicht")
                st.peak_equity = equity
            else:
                st.kill_switch = True
                st.pause_reason = f"Max-Drawdown {dd:.1%} – manuelle Freigabe nötig"
            events.append(st.pause_reason)
        return events

    def on_trade_closed(self, st: RiskState, ts: pd.Timestamp, pnl_eur: float) -> list[str]:
        st.consecutive_losses = st.consecutive_losses + 1 if pnl_eur < 0 else 0
        if st.consecutive_losses >= self.L.consecutive_loss_pause:
            self._pause(st, ts + self.L.pause_bars_after_losses * self.bar,
                        f"{st.consecutive_losses} Verlusttrades in Folge – automatische Pause")
            st.consecutive_losses = 0
            return [st.pause_reason]
        return []

    def _pause(self, st: RiskState, until: pd.Timestamp, reason: str) -> None:
        if st.paused_until is None or until > st.paused_until:
            st.paused_until, st.pause_reason = until, reason

    @staticmethod
    def _paused(st: RiskState, ts: pd.Timestamp) -> bool:
        return st.paused_until is not None and ts < st.paused_until

    # ---------- Positionsgröße ----------
    def position_size(self, st: RiskState, stop_dist_pct: float) -> float:
        """Risikobasiert: Verlust bei Stop inkl. Round-Trip-Kosten = risk_per_trade × Equity."""
        loss_per_eur = max(stop_dist_pct, 0.0) + self.C.round_trip()
        if loss_per_eur <= 0:
            return 0.0
        size = st.equity * self.L.risk_per_trade_pct / loss_per_eur
        exposure = sum(st.open_positions.values())
        size = min(size, st.equity * self.L.max_position_pct,
                   st.equity * self.L.max_exposure_pct - exposure,
                   st.cash / (1 + self.C.entry_cost()))
        return max(size, 0.0)

    # ---------- Prüfung ----------
    def check(self, st: RiskState, o: OrderIntent) -> Decision:
        if o.side == "SELL":  # Risikoreduktion ist immer erlaubt
            dup = o.client_order_id in st.seen_order_ids
            st.seen_order_ids.add(o.client_order_id)
            return Decision(not dup, 0.0, ["doppelte Order-ID"] if dup else [], {"no_duplicate": not dup})
        c: dict[str, bool] = {}
        r: list[str] = []

        def req(name: str, ok: bool, msg: str) -> None:
            c[name] = ok
            if not ok:
                r.append(msg)

        req("kill_switch", not st.kill_switch, f"Not-Aus aktiv{': ' + st.pause_reason if st.pause_reason else ''}")
        req("api_healthy", st.api_healthy, "API-Störung – keine neuen Positionen")
        req("reconciled", st.reconciled, "Abgleich lokal/Coinbase fehlgeschlagen")
        req("not_paused", not self._paused(st, o.ts), f"Handelspause: {st.pause_reason}")
        req("no_duplicate", o.client_order_id not in st.seen_order_ids, "doppelte Order-ID")
        req("not_already_open", o.product_id not in st.open_positions, "Position in diesem Markt bereits offen")
        req("max_positions", len(st.open_positions) < self.L.max_positions, f"max. {self.L.max_positions} Positionen erreicht")
        day_pnl = st.equity / st.day_start_equity - 1 if st.day_start_equity else 0
        week_pnl = st.equity / st.week_start_equity - 1 if st.week_start_equity else 0
        req("daily_loss", day_pnl > -self.L.daily_loss_limit_pct, f"Tagesverlustlimit erreicht ({day_pnl:.2%})")
        req("weekly_loss", week_pnl > -self.L.weekly_loss_limit_pct, f"Wochenverlustlimit erreicht ({week_pnl:.2%})")
        # Kein neues Kapital: Käufe nur aus vorhandenem freien Kapital (Erlöse), niemals Einzahlung/Kredit
        req("self_financed", st.cash > 0, "kein freies Kapital – Kauf nur aus eigenen Verkaufserlösen (keine Einzahlungen)")
        req("price_valid", o.price > 0 and pd.notna(o.price), "ungültiger Preis")
        req("stop_valid", 0 < o.stop_dist_pct < 0.5, "ungültiger Stop-Abstand")
        req("volatility", o.bar_move_pct <= self.L.max_bar_move_pct, f"extreme Kerze ({o.bar_move_pct:.1%})")
        req("liquidity", o.vol_eur_24h >= self.L.min_24h_volume_eur, f"zu geringe Liquidität ({o.vol_eur_24h:,.0f} €/24h)")
        if o.data_ts is not None:
            fresh = (o.ts - o.data_ts) <= self.L.max_data_age_bars * self.bar
            req("data_fresh", fresh, "Marktdaten veraltet")
        size = self.position_size(st, o.stop_dist_pct) if all(c.values()) else 0.0
        corr_hits = [p for p, v in o.correlations.items() if p in st.open_positions and v > self.L.max_correlation]
        if corr_hits and size > 0:
            size *= 0.5
            r.append(f"Größe halbiert: Korrelation >{self.L.max_correlation} mit {', '.join(corr_hits)}")
        if all(c.values()):
            req("min_order", size >= self.C.min_order_eur, f"Ordergröße {size:.2f} € unter Minimum")
        approved = all(c.values())
        if approved:
            st.seen_order_ids.add(o.client_order_id)
        return Decision(approved, size if approved else 0.0, r, c)
