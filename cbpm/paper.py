"""Paper Trading (Forward-Test) unter realen Marktbedingungen – ohne echte Orders.

Prinzip: Ab `paper_start` werden ausschließlich NEUE Marktdaten verarbeitet. Bei jeder abgeschlossenen
4h-Kerze wird die (deterministische) Engine für alle Bots ab paper_start fortgeschrieben. Da dieselbe
Engine wie im Backtest genutzt wird, sind Paper- und Backtest-Ergebnisse direkt vergleichbar.
Zusätzlich werden reale Spreads/Orderbuchtiefe gemessen, um die Slippage-Annahme zu prüfen.
"""
from __future__ import annotations

import time
import traceback

import pandas as pd

from . import notify
from .backtest import Backtester, prepare, resample_daily
from .config import UNIVERSE, RiskLimits
from .data import store as cstore
from .data.coinbase_public import GRANULARITY_SECONDS, PublicClient, candles_to_frame
from .metrics import compute
from .research import EXIT_ALLOC, EXIT_GRID_1D, EXIT_GRID_4H
from .store import Store
from .strategies import (AdaptiveHybrid, Breakout, BuyAndHold, Cash, DailyTrend, GridTrading, MeanReversion,
                         RegimeAllocation, RegimeAllocationHyst, TrendFollowing, maker_variant)
from . import reports

STEP = GRANULARITY_SECONDS["FOUR_HOUR"]


def bots():
    """Versionierte Paper-Bots (v0.1.0 = Default-Parameter, erste Exit-Variante des Gitters)."""
    return [(TrendFollowing().with_params(exits=EXIT_GRID_4H[1]), "4h"), (MeanReversion().with_params(exits=EXIT_GRID_4H[1]), "4h"),
            (Breakout().with_params(exits=EXIT_GRID_4H[1]), "4h"), (AdaptiveHybrid().with_params(exits=EXIT_GRID_4H[1]), "4h"),
            (GridTrading(), "4h"), (DailyTrend().with_params(exits=EXIT_GRID_1D[0]), "1D"),
            (RegimeAllocation().with_params(exits=EXIT_ALLOC[0]), "1D"),
            (RegimeAllocationHyst().with_params(exits=EXIT_ALLOC[0]), "1D"),
            (maker_variant(RegimeAllocationHyst().with_params(exits=EXIT_ALLOC[0]), "I2M_regime_hyst_maker", "I2M – I2 mit Maker-Einstieg (v0.2)"), "1D"),
            (maker_variant(DailyTrend().with_params(exits=EXIT_GRID_1D[0]), "H2M_daily_trend_maker", "H2M – Daily Trend mit Maker-Einstieg (v0.2)"), "1D"),
            (BuyAndHold(), "4h"), (Cash(), "4h")]


class PaperRunner:
    def __init__(self, db: Store | None = None, client: PublicClient | None = None):
        self.db = db or Store()
        self.cli = client or PublicClient()

    def update_candles(self) -> dict[str, pd.DataFrame]:
        now = (int(time.time()) // STEP) * STEP
        out = {}
        for pid in UNIVERSE:
            try:
                df = cstore.load(pid, "FOUR_HOUR")
                start = int(df.index[-1].timestamp()) + STEP
            except FileNotFoundError:
                # Erststart: vollständige Historie (Regime braucht >= 200 Tageskerzen Vorlauf)
                df, start = None, int(pd.Timestamp("2020-01-01", tz="UTC").timestamp())
            if start < now:
                new = self.cli.candles(pid, "FOUR_HOUR", start, now)
                df = new if df is None else pd.concat([df, new])
                df = df[~df.index.duplicated(keep="last")].sort_index()
                cstore.save(df, pid, "FOUR_HOUR")
            out[pid] = df
        return out

    def sample_spreads(self) -> None:
        for pid in UNIVERSE:
            b = self.cli.best_bid_ask(pid)
            pb = b.get("pricebook", {})
            bids, asks = pb.get("bids", []), pb.get("asks", [])
            if not bids or not asks:
                continue
            bid, ask = float(bids[0]["price"]), float(asks[0]["price"])
            mid = (bid + ask) / 2
            depth = sum(float(a["price"]) * float(a["size"]) for a in asks if float(a["price"]) <= mid * 1.005)
            self.db.add_spread(pid, (ask - bid) / mid * 1e4, depth)

    def run_cycle(self, force: bool = False) -> dict:
        if self.db.get("kill_switch", False):
            self.db.put("status", {"state": "halted", "ts": time.time(), "message": "Not-Aus aktiv – Paper-Trading angehalten"})
            return {"halted": True}
        raw = self.update_candles()
        last_bar = max(df.index[-1] for df in raw.values())
        data_age_h = (pd.Timestamp.now(tz="UTC") - (last_bar + pd.Timedelta(seconds=STEP))).total_seconds() / 3600
        try:
            self.sample_spreads()
        except Exception as e:  # Spread-Messung ist nicht kritisch
            self.db.event("warn", "spread", f"Spread-Messung fehlgeschlagen: {e}")
        if not force and self.db.get("last_processed_bar") == str(last_bar):
            self.db.put("status", {"state": "ok", "ts": time.time(), "last_bar": str(last_bar), "data_age_h": round(data_age_h, 2)})
            return {"skipped": True}
        start = self.db.get("paper_start")
        if not start:
            start = str((last_bar + pd.Timedelta(seconds=STEP)).ceil("D"))  # nächster voller Tag: nur neue Daten
            self.db.put("paper_start", start)
            self.db.event("info", "paper", f"Paper Trading gestartet ab {start}")
        from .config import costs_from_fee_tier
        costs = costs_from_fee_tier((self.db.get("portfolio_analysis") or {}).get("fee_tier"))
        d4 = prepare(raw)
        d1 = prepare(resample_daily(raw), max_fill_bars=1, bar_seconds=86400)
        bt4 = Backtester(d4, costs=costs)
        bt1 = Backtester(d1, costs=costs, limits=RiskLimits(pause_bars_after_losses=2), bar_seconds=86400)
        prev = self.db.get("paper", {}).get("bots", {})
        snapshot = {}
        for strat, tf in bots():
            bt = bt4 if tf == "4h" else bt1
            if bt.index[-1] < Backtester._ts(start):
                continue
            r = bt.run(strat, start=start, close_at_end=False)
            tdf = r.trades_df()
            m = compute(r.equity, tdf, r.exposure, 100.0) if len(r.equity) else {}
            snapshot[strat.key] = {
                "label": strat.label, "timeframe": tf, "version": strat.version, "config": strat.config.to_dict(),
                "metrics": m, "equity": [[str(i), round(float(x), 2)] for i, x in r.equity.resample("1D").last().dropna().items()],
                "trades": tdf.tail(200).to_dict("records") if len(tdf) else [], "open_positions": r.open_positions,
                "pending_orders": r.pending_orders, "decisions": r.decisions[-100:], "rejections": dict(r.rejections),
                "rejection_samples": r.rejection_samples[-100:], "events": r.events[-50:], "risk_state": r.risk_state,
            }
            n_prev = len(prev.get(strat.key, {}).get("trades", []))
            for t in snapshot[strat.key]["trades"][n_prev:]:
                notify.send(f"Paper {strat.key}: {t['product_id']} geschlossen", f"{t['exit_reason']}: {t['pnl_eur']:+.2f} € ({t['pnl_pct']:+.2%})", key=f"t{t['exit_ts']}{strat.key}", min_interval_s=0)
        regimes = {pid: d4[pid].regime.iloc[-1] for pid in d4}
        self.db.put("paper", {"costs": costs.__dict__, "start": start, "last_bar": str(last_bar), "updated": time.time(), "regimes": regimes, "bots": snapshot})
        self.db.put("last_processed_bar", str(last_bar))
        try:
            reports.maybe_send(self.db)
        except Exception as e:
            self.db.event("warn", "report", f"Bericht fehlgeschlagen: {e}")
        self.db.put("status", {"state": "ok", "ts": time.time(), "last_bar": str(last_bar), "data_age_h": round(data_age_h, 2)})
        return {"processed": str(last_bar), "bots": len(snapshot)}


def monthly_research(db: Store) -> None:
    """Monatlicher Walk-Forward-Neulauf. Ändert NICHTS automatisch: ein neuer Champion wird nur vorgeschlagen."""
    import os
    from pathlib import Path
    from .config import costs_from_fee_tier
    from .research import run_all
    month = pd.Timestamp.now(tz="UTC").strftime("%Y-%m")
    if os.environ.get("CBPM_MONTHLY_RESEARCH") != "1" or db.get("research_month") == month:
        return
    db.put("research_month", month)
    old = db.get("champion") or {}
    rep = run_all(Path(__file__).resolve().parents[1] / "reports", include_risk_variant=True,
                  costs=costs_from_fee_tier((db.get("portfolio_analysis") or {}).get("fee_tier")))
    new = rep["champion"]
    db.put("champion", new)
    db.event("info", "research", f"Monatlicher Walk-Forward abgeschlossen: Champion {new['key']}")
    if old and old.get("key") != new["key"]:
        msg = f"Vorgeschlagene Strategieänderung: {old.get('key')} → {new['key']}. {new['reason']} Keine automatische Umstellung – Freigabe erforderlich."
        db.event("warn", "proposal", msg)
        notify.send("cbpm: Strategievorschlag", msg, key=f"proposal-{month}", min_interval_s=0)


def _heartbeat() -> None:
    from .store import DB_PATH
    hb = DB_PATH.parent / "worker.heartbeat"
    hb.parent.mkdir(parents=True, exist_ok=True)
    hb.write_text(str(time.time()))


def _log(msg: str) -> None:
    print(f"{pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M:%S} UTC | {msg}", flush=True)


def loop(interval_s: int = 900) -> None:
    """Dauerbetrieb im Container: alle 15 Minuten prüfen, ob eine neue 4h-Kerze abgeschlossen ist."""
    r = PaperRunner()
    failures = 0
    _log(f"Worker gestartet (Intervall {interval_s}s, Modus PAPER – keine Echtgeld-Orders)")
    while True:
        _heartbeat()
        try:
            _log("Zyklus: Kerzen aktualisieren …")
            res = r.run_cycle()
            failures = 0
            _log(f"Zyklus fertig: {res}")
            if res.get("processed"):
                r.db.event("info", "paper", f"Kerze {res['processed']} verarbeitet")
                monthly_research(r.db)
            _heartbeat()
        except Exception as e:
            _log(f"FEHLER im Zyklus: {e}")
            failures += 1
            r.db.event("error", "paper", f"Zyklus fehlgeschlagen ({failures}x): {e}", {"tb": traceback.format_exc()[-2000:]})
            r.db.put("status", {"state": "degraded" if failures < 3 else "error", "ts": time.time(), "message": str(e)[:300]})
            if failures == 3:
                notify.send("cbpm: technisches Problem", f"3 Fehlversuche in Folge: {e}", key="tech", priority="high")
        time.sleep(interval_s)
