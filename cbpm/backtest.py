"""Ereignisgetriebener Multi-Asset-Backtester mit gemeinsamem Kapital pro Bot.

Annahmen (konservativ, dokumentiert):
* Signal am Kerzenschluss t → Ausführung zur Eröffnung t+1 (kein Look-ahead).
* Einstieg als Taker (Gebühr + Slippage); optional Maker-Limit zum Schlusskurs t, nur
  gefüllt, wenn das Tief von t+1 den Limitpreis UNTERSCHREITET (sonst verpasst).
* Stop: Taker + Slippage; Kurslücke unter Stop → Ausführung zur (schlechteren) Eröffnung.
* Stop und Take-Profit in derselben Kerze → Stop wird angenommen.
* Take-Profit als ruhende Limit-Order → Maker-Gebühr.
* Trailing-Stop wird nur mit Hochs ABGESCHLOSSENER Kerzen nachgezogen.
* Nicht handelbare Phasen (Datenlücken > 6 Kerzen, z. B. XRP 2021–2023) → keine Einstiege,
  offene Positionen werden zum letzten Kurs geschlossen.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, asdict

import numpy as np
import pandas as pd

from . import indicators as ind
from .config import CostModel, RiskLimits
from .data.quality import fill_gaps
from .regime import daily_from_4h, regime_4h
from .risk import Decision, OrderIntent, RiskEngine, RiskState
from .strategies.base import Strategy

BAR_SECONDS = 14400
CORR_WINDOW = 180  # 30 Tage 4h-Kerzen


# ---------------------------------------------------------------- Datenaufbereitung
def resample_daily(raw: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    return {p: daily_from_4h(d) for p, d in raw.items()}


def prepare(raw: dict[str, pd.DataFrame], max_fill_bars: int = 6, bar_seconds: int = BAR_SECONDS) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    bpd = max(int(86400 // bar_seconds), 1)
    for pid, df in raw.items():
        full = fill_gaps(df, bar_seconds)
        # lange Lücken = nicht handelbar → auf NaN setzen
        was_missing = ~full.index.isin(df.index)
        run_id = (~was_missing).cumsum()
        run_len = pd.Series(was_missing, index=full.index).groupby(run_id).transform("sum")
        long_gap = was_missing & (run_len > max_fill_bars)
        f = ind.add_all(full, bpd)
        f["regime"] = regime_4h(full)
        f["tradable"] = ~long_gap
        f.attrs["product_id"] = pid
        if long_gap.any():
            # Indikatoren nach Wiederaufnahme neu einschwingen lassen (200 Kerzen)
            resume = (~long_gap) & pd.Series(long_gap, index=f.index).shift(1, fill_value=False)
            for t in f.index[resume]:
                f.loc[t: t + pd.Timedelta(seconds=bar_seconds * 200), "tradable"] = False
            f.loc[long_gap, ["open", "high", "low", "close"]] = np.nan
        out[pid] = f
    return out


# ---------------------------------------------------------------- Datenklassen
@dataclass
class Position:
    product_id: str
    tag: str
    entry_ts: pd.Timestamp
    entry_price: float
    qty: float
    cost_eur: float  # inkl. Einstiegsgebühr
    entry_fee: float
    stop: float
    tp: float | None
    high_water: float
    reason: str
    regime: str
    bars: int = 0
    pending_exit: str = ""


@dataclass
class Trade:
    strategy: str
    product_id: str
    tag: str
    entry_ts: str
    exit_ts: str
    entry_price: float
    exit_price: float
    qty: float
    pnl_eur: float
    pnl_pct: float
    fees_eur: float
    bars_held: int
    exit_reason: str
    entry_reason: str
    regime: str


@dataclass
class Result:
    strategy: str
    label: str
    config: dict
    equity: pd.Series
    trades: list[Trade]
    exposure: pd.Series
    rejections: Counter = field(default_factory=Counter)
    rejection_samples: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    decisions: list[dict] = field(default_factory=list)
    open_positions: list[dict] = field(default_factory=list)
    pending_orders: list[dict] = field(default_factory=list)
    risk_state: dict = field(default_factory=dict)

    def trades_df(self) -> pd.DataFrame:
        return pd.DataFrame([asdict(t) for t in self.trades])


# ---------------------------------------------------------------- Engine
class Backtester:
    def __init__(self, data: dict[str, pd.DataFrame], costs: CostModel | None = None,
                 limits: RiskLimits | None = None, initial: float = 100.0, market: str = "BTC-EUR",
                 max_log: int = 300, bar_seconds: int = BAR_SECONDS):
        self.data = data
        self.bar_seconds = bar_seconds
        self.corr_window = int(30 * 86400 // bar_seconds)
        self.costs = costs or CostModel()
        self.limits = limits or RiskLimits()
        self.initial = initial
        self.market_id = market
        idx = sorted(set().union(*[d.index for d in data.values()]))
        self.index = pd.DatetimeIndex(idx)
        self.frames = {p: d.reindex(self.index) for p, d in data.items()}
        self.market = self.frames[market]
        self.rets = pd.DataFrame({p: d.close.pct_change(fill_method=None) for p, d in self.frames.items()})
        self.max_log = max_log
        for p, fr in self.frames.items():
            fr.attrs["product_id"] = p
        self._sig_cache: dict = {}

    def signals(self, strat: Strategy) -> dict[str, pd.DataFrame]:
        key = (type(strat).__name__, repr(sorted(strat.params.items())))
        if key not in self._sig_cache:
            self._sig_cache[key] = {p: strat.signals(self.frames[p], self.market) for p in self.frames}
        return self._sig_cache[key]

    def run(self, strat: Strategy, start=None, end=None, initial: float | None = None, close_at_end: bool = True) -> Result:
        kind = strat.kind
        if kind == "cash":
            return self._run_cash(strat, start, end, initial)
        if kind == "buyhold":
            return self._run_buyhold(strat, start, end, initial)
        if kind == "grid":
            return self._run_grid(strat, start, end, initial)
        return self._run_rules(strat, start, end, initial, close_at_end)

    # ---------- Hilfen
    @staticmethod
    def _ts(x) -> pd.Timestamp:
        t = pd.Timestamp(x)
        return t.tz_localize("UTC") if t.tzinfo is None else t

    def _window(self, start, end) -> tuple[int, int]:
        i0 = 0 if start is None else int(self.index.searchsorted(self._ts(start)))
        i1 = len(self.index) if end is None else int(self.index.searchsorted(self._ts(end)))
        return i0, i1

    def _new_state(self, initial: float) -> tuple[RiskEngine, RiskState]:
        eng = RiskEngine(self.limits, self.costs, self.bar_seconds, dd_pause_bars=int(30 * 86400 // self.bar_seconds))
        st = RiskState(equity=initial, cash=initial, peak_equity=initial, day_start_equity=initial, week_start_equity=initial)
        return eng, st

    def _corr(self, i: int, pid: str, others: list[str]) -> dict[str, float]:
        n = self.corr_window
        if not others or i < n:
            return {}
        w = self.rets.iloc[i - n + 1: i + 1]
        return {o: float(w[pid].corr(w[o])) for o in others if o != pid and w[[pid, o]].notna().sum().min() > n // 3}

    def _close_pos(self, pos: Position, ts, price: float, fee_rate: float, reason: str, strat_key: str) -> tuple[float, Trade]:
        proceeds = pos.qty * price
        fee = proceeds * fee_rate
        net = proceeds - fee
        pnl = net - pos.cost_eur
        t = Trade(strat_key, pos.product_id, pos.tag, str(pos.entry_ts), str(ts), pos.entry_price, price, pos.qty,
                  pnl, pnl / pos.cost_eur, pos.entry_fee + fee, pos.bars, reason, pos.reason, pos.regime)
        return net, t

    # ---------- regelbasierte Bots
    def _run_rules(self, strat: Strategy, start, end, initial, close_at_end: bool = True) -> Result:
        C, X = self.costs, strat.exits
        if getattr(strat, "entry_maker", False):
            from dataclasses import replace as _r
            C = _r(C, entry_is_maker=True)
        initial = initial or self.initial
        eng, st = self._new_state(initial)
        sig = self.signals(strat)
        i0, i1 = self._window(start, end)
        positions: dict[str, Position] = {}
        pending: list[tuple[str, float, float, str, str, str]] = []  # pid, size, stop_dist, tag, reason, regime
        trades: list[Trade] = []
        eq = np.full(i1 - i0, np.nan)
        expo = np.zeros(i1 - i0)
        rej: Counter = Counter()
        rej_samples: list[dict] = []
        decisions: list[dict] = []
        events: list[dict] = []
        oid = 0

        def book_close(pos, ts, price, fee_rate, reason):
            net, t = self._close_pos(pos, ts, price, fee_rate, reason, strat.key)
            st.cash += net
            trades.append(t)
            for e in eng.on_trade_closed(st, ts, t.pnl_eur):
                events.append({"ts": str(ts), "event": e})
            del positions[pos.product_id]

        for k, i in enumerate(range(i0, i1)):
            ts = self.index[i]
            # (a) ausstehende Exits zur Eröffnung
            for pid, pos in list(positions.items()):
                b = self.frames[pid].iloc[i]
                if np.isnan(b.open):
                    book_close(pos, ts, self._last_close(pid, i), C.exit_cost(), "Markt nicht handelbar")
                    continue
                if pos.pending_exit:
                    book_close(pos, ts, b.open * (1 - C.slippage), C.taker_fee, pos.pending_exit)
            # (b) ausstehende Einstiege zur Eröffnung
            for pid, size, sd, tag, reason, regime in pending:
                b = self.frames[pid].iloc[i]
                if np.isnan(b.open) or pid in positions:
                    continue
                if C.entry_is_maker:
                    limit = self.frames[pid].close.iloc[i - 1]
                    if not (b.low < limit):
                        rej["Maker-Limit nicht gefüllt"] += 1
                        continue
                    price, fee_rate = limit, C.maker_fee
                else:
                    price, fee_rate = b.open * (1 + C.slippage), C.taker_fee
                size = min(size, st.cash / (1 + fee_rate))
                if size < C.min_order_eur:
                    continue
                fee = size * fee_rate
                st.cash -= size + fee
                stop = price * (1 - sd)
                tp = price * (1 + X.take_profit_pct) if X.take_profit_pct > 0 else None
                positions[pid] = Position(pid, tag, ts, price, size / price, size + fee, fee, stop, tp, price, reason, regime)
            pending = []
            # (c) Intrabar-Stops / Take-Profit
            for pid, pos in list(positions.items()):
                b = self.frames[pid].iloc[i]
                if b.open <= pos.stop:
                    book_close(pos, ts, b.open * (1 - C.slippage), C.taker_fee, "Stop (Gap)")
                elif b.low <= pos.stop:
                    book_close(pos, ts, pos.stop * (1 - C.slippage), C.taker_fee,
                               "Trailing-Stop" if pos.stop > pos.entry_price else "Stop-Loss")
                elif pos.tp is not None and b.high >= pos.tp:
                    px = max(pos.tp, b.open)
                    book_close(pos, ts, px, C.maker_fee, "Take-Profit")
            # (d) Bewertung zum Schluss
            mv = {pid: pos.qty * self.frames[pid].close.iloc[i] for pid, pos in positions.items()}
            st.open_positions = mv
            equity = st.cash + sum(mv.values())
            eq[k], expo[k] = equity, (sum(mv.values()) / equity if equity > 0 else 0)
            for e in eng.on_bar(st, ts, equity):
                events.append({"ts": str(ts), "event": e})
            last_bar = (i == i1 - 1) and close_at_end
            # (e) Positionspflege am Kerzenschluss
            for pid, pos in positions.items():
                f = self.frames[pid].iloc[i]
                pos.bars += 1
                pos.high_water = max(pos.high_water, f.high)
                if pos.high_water >= pos.entry_price * (1 + X.trail_activation_pct):
                    pos.stop = max(pos.stop, pos.high_water * (1 - X.trail_distance_pct))
                s = sig[pid]
                col = f"exit_{pos.tag}"
                if col in s and bool(s[col].iloc[i]):
                    pos.pending_exit = f"Strategie-Exit ({pos.tag})"
                elif pos.bars >= X.max_hold_bars:
                    pos.pending_exit = "max. Haltedauer"
                if last_bar:
                    pos.pending_exit = "Testfenster-Ende"
            if last_bar:
                for pid, pos in list(positions.items()):
                    book_close(pos, ts, self.frames[pid].close.iloc[i] * (1 - C.slippage), C.taker_fee, "Testfenster-Ende")
                eq[k] = st.cash
                break
            # (f) neue Signale
            cands = []
            for pid in self.frames:
                s = sig[pid]
                if not bool(s.entry.iloc[i]):
                    continue
                f = self.frames[pid].iloc[i]
                if not f.tradable or np.isnan(f.close):
                    continue
                cands.append((f.vol_eur_24h, pid, f, s.iloc[i]))
            for _, pid, f, srow in sorted(cands, key=lambda x: -x[0]):
                sd = float(np.clip(X.atr_stop_mult * f.atr_pct, 0.01, 0.15)) if X.atr_stop_mult > 0 else X.stop_loss_pct
                oid += 1
                intent = OrderIntent(pid, "BUY", ts, f.close, sd, f"{strat.key}-{oid}", strat.key, srow.reason,
                                     bar_move_pct=f.bar_move, vol_eur_24h=f.vol_eur_24h, data_ts=ts,
                                     correlations=self._corr(i, pid, list(st.open_positions)))
                reserved = dict(st.open_positions)
                for p_, sz, *_ in pending:
                    reserved[p_] = sz
                st_view_positions = st.open_positions
                st.open_positions = reserved
                d: Decision = eng.check(st, intent)
                st.open_positions = st_view_positions
                rec = {"ts": str(ts), "product_id": pid, "strategy": strat.key, "signal": srow.reason,
                       "regime": f.regime, "approved": d.approved, "size_eur": round(d.size_eur, 2), "reasons": d.reasons}
                if d.approved:
                    pending.append((pid, d.size_eur, sd, srow.tag, srow.reason, f.regime))
                    if len(decisions) < self.max_log * 10:
                        decisions.append(rec)
                else:
                    for r in d.reasons:
                        rej[r.split(" (")[0].split(":")[0]] += 1
                    if len(rej_samples) < self.max_log:
                        rej_samples.append(rec)
        equity = pd.Series(eq, index=self.index[i0:i1]).ffill()
        res = Result(strat.key, strat.label, strat.config.to_dict(), equity, trades,
                     pd.Series(expo, index=self.index[i0:i1]), rej, rej_samples, events, decisions)
        last = i1 - 1
        res.open_positions = [{"product_id": p.product_id, "entry_ts": str(p.entry_ts), "entry_price": p.entry_price,
                               "qty": p.qty, "cost_eur": round(p.cost_eur, 2), "stop": p.stop, "tp": p.tp,
                               "last": float(self.frames[p.product_id].close.iloc[last]),
                               "unrealized_eur": round(p.qty * float(self.frames[p.product_id].close.iloc[last]) - p.cost_eur, 2),
                               "reason": p.reason, "pending_exit": p.pending_exit} for p in positions.values()]
        res.pending_orders = [{"product_id": p[0], "size_eur": round(p[1], 2), "reason": p[4]} for p in pending]
        res.risk_state = {"paused_until": str(st.paused_until) if st.paused_until else None, "pause_reason": st.pause_reason,
                          "consecutive_losses": st.consecutive_losses, "peak_equity": round(st.peak_equity, 2),
                          "drawdown_halts": st.drawdown_halts}
        return res

    def _last_close(self, pid: str, i: int) -> float:
        c = self.frames[pid].close.iloc[:i].dropna()
        return float(c.iloc[-1])

    # ---------- Cash
    def _run_cash(self, strat, start, end, initial) -> Result:
        i0, i1 = self._window(start, end)
        idx = self.index[i0:i1]
        initial = initial or self.initial
        return Result(strat.key, strat.label, strat.config.to_dict(), pd.Series(initial, index=idx), [], pd.Series(0.0, index=idx))

    # ---------- Buy & Hold
    def _run_buyhold(self, strat, start, end, initial) -> Result:
        C = self.costs
        initial = initial or self.initial
        i0, i1 = self._window(start, end)
        idx = self.index[i0:i1]
        prods = [p for p in strat.params["products"] if p in self.frames]
        w = 1 / len(prods)
        qty = {}
        cash = initial
        for p in prods:
            px = self.frames[p].open.iloc[i0] * (1 + C.slippage)
            spend = initial * w / (1 + C.taker_fee)
            qty[p] = spend / px
            cash -= spend * (1 + C.taker_fee)
        val = sum(self.frames[p].close.iloc[i0:i1].ffill() * q for p, q in qty.items()) + cash
        # Schlussbewertung netto nach hypothetischem Verkauf (Vergleichbarkeit)
        val.iloc[-1] = cash + sum(self.frames[p].close.iloc[i1 - 1] * q * (1 - C.exit_cost()) for p, q in qty.items())
        trades = [Trade(strat.key, p, "hold", str(idx[0]), str(idx[-1]), self.frames[p].open.iloc[i0], self.frames[p].close.iloc[i1 - 1],
                        q, 0, 0, 0, i1 - i0, "Bewertung", "Buy & Hold", "") for p, q in qty.items()]
        return Result(strat.key, strat.label, strat.config.to_dict(), val, [], val * 0 + 1.0, events=[{"ts": str(idx[0]), "event": "Kauf " + ", ".join(prods)}])

    # ---------- Grid
    def _run_grid(self, strat: Strategy, start, end, initial) -> Result:
        C, P = self.costs, strat.params
        initial = initial or self.initial
        eng, st = self._new_state(initial)
        i0, i1 = self._window(start, end)
        prods = [p for p in P["products"] if p in self.frames]
        grids: dict[str, dict] = {}
        trades: list[Trade] = []
        eq = np.full(i1 - i0, np.nan)
        expo = np.zeros(i1 - i0)
        rej: Counter = Counter()
        events: list[dict] = []
        oid = 0
        min_spacing = P["min_edge_mult"] * 2 * C.maker_fee

        def liquidate(pid, ts, price, reason):
            g = grids.pop(pid)
            for lv in g["levels"]:
                if lv["qty"] > 0:
                    proceeds = lv["qty"] * price
                    fee = proceeds * C.taker_fee
                    pnl = proceeds - fee - lv["cost"]
                    st.cash += proceeds - fee
                    trades.append(Trade(strat.key, pid, "grid", str(lv["ts"]), str(ts), lv["px"], price, lv["qty"], pnl,
                                        pnl / lv["cost"], lv["fee"] + fee, 0, reason, "Grid-Kauf", "range"))
                    eng.on_trade_closed(st, ts, pnl)
            st.cash += g["reserve"]
            events.append({"ts": str(ts), "event": f"Grid {pid} beendet: {reason}"})

        for k, i in enumerate(range(i0, i1)):
            ts = self.index[i]
            for pid in list(grids):
                g = grids[pid]
                b = self.frames[pid].iloc[i]
                if np.isnan(b.open):
                    liquidate(pid, ts, self._last_close(pid, i), "Markt nicht handelbar")
                    continue
                if g.get("stop"):
                    liquidate(pid, ts, b.open * (1 - C.slippage), g["stop"])
                    continue
                for lv in g["levels"]:
                    if lv["qty"] == 0 and b.low < lv["buy"] and g["reserve"] >= lv["eur"] * (1 + C.maker_fee):
                        fee = lv["eur"] * C.maker_fee
                        g["reserve"] -= lv["eur"] + fee
                        lv.update(qty=lv["eur"] / lv["buy"], cost=lv["eur"] + fee, fee=fee, px=lv["buy"], ts=ts, bar=i)
                    elif lv["qty"] > 0 and lv["bar"] < i and b.high > lv["sell"]:
                        proceeds = lv["qty"] * lv["sell"]
                        fee = proceeds * C.maker_fee
                        pnl = proceeds - fee - lv["cost"]
                        g["reserve"] += proceeds - fee
                        trades.append(Trade(strat.key, pid, "grid", str(lv["ts"]), str(ts), lv["px"], lv["sell"], lv["qty"], pnl,
                                            pnl / lv["cost"], lv["fee"] + fee, i - lv["bar"], "Grid-Verkauf", "Grid-Kauf", "range"))
                        eng.on_trade_closed(st, ts, pnl)
                        lv.update(qty=0.0, cost=0.0)
            mv = {}
            for pid, g in grids.items():
                c = self.frames[pid].close.iloc[i]
                mv[pid] = g["reserve"] + sum(lv["qty"] * c for lv in g["levels"])
            st.open_positions = mv
            equity = st.cash + sum(mv.values())
            eq[k] = equity
            expo[k] = sum(sum(lv["qty"] for lv in g["levels"]) * self.frames[p].close.iloc[i] for p, g in grids.items()) / equity
            for e in eng.on_bar(st, ts, equity):
                events.append({"ts": str(ts), "event": e})
            if i == i1 - 1:
                for pid in list(grids):
                    liquidate(pid, ts, self.frames[pid].close.iloc[i] * (1 - C.slippage), "Testfenster-Ende")
                eq[k] = st.cash
                break
            paused = st.paused_until is not None and ts < st.paused_until
            for pid in prods:
                f = self.frames[pid].iloc[i]
                m_reg = self.market.regime.iloc[i]
                if pid in grids:
                    g = grids[pid]
                    if f.regime != "range" or m_reg in ("bear", "extreme"):
                        g["stop"] = f"Regimewechsel ({f.regime})"
                    elif f.close < g["floor"]:
                        g["stop"] = "Grid-Stop unterschritten"
                    elif paused:
                        g["stop"] = "Risk-Engine-Pause"
                    elif f.close > g["anchor"] * (1 + 2 * g["s"]) and all(lv["qty"] == 0 for lv in g["levels"]):
                        g["stop"] = "Neuzentrierung"
                    continue
                if f.regime != "range" or m_reg in ("bear", "extreme") or not f.tradable or np.isnan(f.close):
                    continue
                s = max(P["atr_mult"] * f.atr_pct, min_spacing)
                n = P["levels"]
                oid += 1
                intent = OrderIntent(pid, "BUY", ts, f.close, s * (n + 1), f"{strat.key}-{oid}", strat.key, "Grid-Start",
                                     bar_move_pct=f.bar_move, vol_eur_24h=f.vol_eur_24h, data_ts=ts)
                d = eng.check(st, intent)
                per_level = d.size_eur / n
                if not d.approved or per_level < C.min_order_eur:
                    for r in d.reasons or ["Grid-Stufe unter Mindestorder"]:
                        rej[r.split(" (")[0].split(":")[0]] += 1
                    continue
                st.cash -= d.size_eur
                grids[pid] = {"anchor": f.close, "s": s, "reserve": d.size_eur, "floor": f.close * (1 - (n + 1) * s),
                              "levels": [{"buy": f.close * (1 - j * s), "sell": f.close * (1 - (j - 1) * s), "eur": per_level,
                                          "qty": 0.0, "cost": 0.0, "fee": 0.0, "bar": -1} for j in range(1, n + 1)]}
        equity = pd.Series(eq, index=self.index[i0:i1]).ffill()
        return Result(strat.key, strat.label, strat.config.to_dict(), equity, trades,
                      pd.Series(expo, index=self.index[i0:i1]), rej, [], events)
