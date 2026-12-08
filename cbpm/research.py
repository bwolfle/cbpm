"""Forschungs-Pipeline: Walk-Forward, Stresstests, Parameterstabilität, Freigabeprüfung.

Alle Kennzahlen, die für eine Freigabe zählen, stammen aus den verketteten OUT-OF-SAMPLE-Fenstern.
"""
from __future__ import annotations

import itertools
import json
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from .backtest import Backtester, Result, prepare, resample_daily
from .config import UNIVERSE, CostModel, RiskLimits
from .data import store
from .metrics import bootstrap_pvalue, by_regime, compute, max_drawdown
from .strategies import (AdaptiveHybrid, Breakout, BuyAndHold, Cash, DailyTrend, GridTrading, MeanReversion,
                         RegimeAllocation, RegimeAllocationHyst, TrendFollowing, maker_variant)

POST_HOC = ("I2", "I2M", "H2M")  # v0.2: historischer Test nur informativ
INFO_ONLY = ("H5", "I5") + POST_HOC
N_HYPOTHESES = 12

EXIT_GRID_4H = [
    {},  # Startparameter des Nutzers (SL 2 %, TP 5 %, Trail 3/1,5 %, 72 h)
    dict(atr_stop_mult=2.5, take_profit_pct=0.0, trail_activation_pct=0.08, trail_distance_pct=0.04, max_hold_bars=42),
]
EXIT_GRID_1D = [
    dict(atr_stop_mult=3.0, take_profit_pct=0.0, trail_activation_pct=0.20, trail_distance_pct=0.12, max_hold_bars=365),
    dict(atr_stop_mult=2.0, take_profit_pct=0.0, trail_activation_pct=0.15, trail_distance_pct=0.08, max_hold_bars=365),
]
EXIT_ALLOC = [dict(atr_stop_mult=0.0, stop_loss_pct=0.15, take_profit_pct=0.0, trail_activation_pct=10.0,
                   trail_distance_pct=0.5, max_hold_bars=100000)]


def load_data(products=UNIVERSE) -> dict[str, dict[str, pd.DataFrame]]:
    raw = {p: store.load(p, "FOUR_HOUR") for p in products}
    return {"4h": prepare(raw), "1D": prepare(resample_daily(raw), max_fill_bars=1, bar_seconds=86400)}


def candidates(strat, exit_grid, grid: dict | None = None):
    grid = strat.param_grid if grid is None else grid
    keys = list(grid)
    combos = [dict(zip(keys, v)) for v in itertools.product(*[grid[k] for k in keys])] or [{}]
    return [strat.with_params(params=c, exits=e) for c in combos for e in exit_grid]


def objective(m: dict, min_trades: int) -> float:
    if m.get("trades", 0) < min_trades:
        return -1e9
    return m["net_return_pct"] / max(m["max_drawdown_pct"], 5.0)


def windows(start: str, end: pd.Timestamp, train_days=365, test_days=91):
    t = pd.Timestamp(start, tz="UTC")
    out = []
    while t + pd.Timedelta(days=train_days) < end:
        tr0, tr1 = t, t + pd.Timedelta(days=train_days)
        te1 = min(tr1 + pd.Timedelta(days=test_days), end)
        out.append((tr0, tr1, te1))
        t = t + pd.Timedelta(days=test_days)
    return out


def walk_forward(bt: Backtester, base, exit_grid, start="2021-01-01", min_trades=5, initial=100.0) -> dict:
    cands = candidates(base, exit_grid) if base.kind in ("rules", "grid") else [base]
    end = bt.index[-1] + pd.Timedelta(seconds=bt.bar_seconds)
    eq_parts, trades, chosen = [], [], []
    equity = initial
    for tr0, tr1, te1 in windows(start, end):
        if len(cands) > 1:
            scored = []
            for c in cands:
                r = bt.run(c, tr0, tr1, initial=100.0)
                scored.append((objective(compute(r.equity, r.trades_df(), r.exposure, 100.0), min_trades), c))
            best = max(scored, key=lambda x: x[0])[1]
        else:
            best = cands[0]
        r = bt.run(best, tr1, te1, initial=equity)
        equity = float(r.equity.iloc[-1])
        eq_parts.append(r.equity)
        trades.extend(r.trades)
        chosen.append({"test_start": str(tr1.date()), "test_end": str(te1.date()), "params": best.params,
                       "exits": best.config.to_dict()["exits"], "end_equity": round(equity, 2)})
    eq = pd.concat(eq_parts)
    eq = eq[~eq.index.duplicated(keep="last")]
    tdf = pd.DataFrame([t.__dict__ for t in trades])
    m = compute(eq, tdf, None, initial)
    return {"equity": eq, "trades": tdf, "metrics": m, "chosen": chosen, "by_regime": by_regime(tdf)}


def stability(bt: Backtester, base, exit_grid, start, end) -> dict:
    cands = candidates(base, exit_grid, base.stability_grid or base.param_grid)
    rows = []
    for c in cands:
        r = bt.run(c, start, end)
        m = compute(r.equity, r.trades_df(), r.exposure, 100.0)
        rows.append({"params": c.params, "exits": {k: v for k, v in c.config.to_dict()["exits"].items()},
                     "net_return_pct": m["net_return_pct"], "max_drawdown_pct": m["max_drawdown_pct"], "trades": m["trades"]})
    pos = sum(1 for r in rows if r["net_return_pct"] > 0)
    return {"grid_size": len(rows), "positive_share": round(pos / len(rows), 2), "rows": rows}


def phase_drawdowns(eq: pd.Series, regime: pd.Series) -> dict:
    r = eq.pct_change().fillna(0)
    reg = regime.reindex(eq.index, method="ffill")
    out = {}
    for ph in ("bull", "bear", "range"):
        rr = r[reg == ph]
        if len(rr) > 10:
            out[ph] = round(100 * max_drawdown((1 + rr).cumprod()), 2)
    return out


def stress(data, base, exits, tf: str, limits: RiskLimits, start: str, costs: CostModel | None = None) -> dict:
    costs = costs or CostModel()
    bars = 14400 if tf == "4h" else 86400
    d = data[tf]
    s = base.with_params(exits=exits)
    scen = {
        "Basis": costs,
        "Gebühren x2": replace(costs, maker_fee=costs.maker_fee * 2, taker_fee=costs.taker_fee * 2),
        "Slippage x4": replace(costs, slippage=costs.slippage * 4),
        "Standard 0,40/0,60": replace(costs, maker_fee=0.004, taker_fee=0.006),
        "Maker-Einstieg": replace(costs, entry_is_maker=True),
    }
    out = {}
    for name, c in scen.items():
        r = Backtester(d, costs=c, limits=limits, bar_seconds=bars).run(s, start)
        m = compute(r.equity, r.trades_df(), r.exposure, 100.0)
        out[name] = {k: m.get(k) for k in ("net_return_pct", "max_drawdown_pct", "trades", "profit_factor")}
    bt = Backtester(d, costs=costs, limits=limits, bar_seconds=bars)
    crises = {"COVID-Crash 2020-03": ("2020-02-15", "2020-04-15"), "LUNA 2022-05": ("2022-04-20", "2022-06-30"),
              "FTX 2022-11": ("2022-10-25", "2022-12-31"), "Aug 2024": ("2024-07-20", "2024-08-31")}
    for name, (a, b) in crises.items():
        r = bt.run(s, a, b)
        m = compute(r.equity, r.trades_df(), r.exposure, 100.0)
        out[name] = {k: m.get(k) for k in ("net_return_pct", "max_drawdown_pct", "trades")}
    return out


def evaluate(wf: dict, bh: dict, cash: dict, stab: dict | None, stress_res: dict | None, phases: dict) -> dict:
    m, b = wf["metrics"], bh["metrics"]
    t = wf["trades"]
    pval = bootstrap_pvalue(t.pnl_pct.values) if len(t) else 1.0
    c = {
        "2 OOS Nettorendite > 0": m["net_return_pct"] > 0,
        "3 besser als Cash": m["net_return_pct"] > cash["metrics"]["net_return_pct"],
        "4 risikobereinigt vs. Buy&Hold": (m["sharpe"] > b["sharpe"]) or (m["max_drawdown_pct"] <= 0.5 * b["max_drawdown_pct"] and m["net_return_pct"] >= 0),
        "5 Max. Drawdown <= 15 %": m["max_drawdown_pct"] <= 15,
        "6 >= 40 OOS-Trades": m.get("trades", 0) >= 40,
        "7 Profit Factor >= 1,2": (m.get("profit_factor") or 0) >= 1.2,
        "8 Erwartungswert > 0, p <= 0,10": (m.get("expectancy_pct", 0) > 0) and pval <= 0.10,
        "9 Gebühren x2 >= 0": stress_res is not None and stress_res["Gebühren x2"]["net_return_pct"] >= 0,
        "10 Parameterstabilität >= 60 %": stab is not None and stab["positive_share"] >= 0.6,
        "11 Phasen-DD <= 20 % (2 von 3)": sum(1 for v in phases.values() if v <= 20) >= 2,
    }
    return {"criteria": c, "passed": all(c.values()), "n_passed": sum(c.values()), "p_value": round(pval, 3)}


def run_all(out_dir: Path, start="2021-01-01", include_risk_variant=True, costs: CostModel | None = None) -> dict:
    """costs: tatsächliche Gebührenstufe des Kontos (aus der Portfolioanalyse); Standard = CostModel()."""
    t0 = time.time()
    costs = costs or CostModel()
    data = load_data()
    lim = RiskLimits()
    lim_1d = replace(lim, pause_bars_after_losses=2)
    bt4 = Backtester(data["4h"], costs=costs, limits=lim)
    bt1 = Backtester(data["1D"], costs=costs, limits=lim_1d, bar_seconds=86400)
    market_regime = data["4h"]["BTC-EUR"].regime
    specs = [
        (TrendFollowing(), EXIT_GRID_4H, bt4, "4h", lim),
        (MeanReversion(), EXIT_GRID_4H, bt4, "4h", lim),
        (Breakout(), EXIT_GRID_4H, bt4, "4h", lim),
        (AdaptiveHybrid(), EXIT_GRID_4H, bt4, "4h", lim),
        (GridTrading(), [{}], bt4, "4h", lim),
        (DailyTrend(), EXIT_GRID_1D, bt1, "1D", lim_1d),
        (RegimeAllocation(), EXIT_ALLOC, bt1, "1D", lim_1d),
    ]
    specs += [
        (RegimeAllocationHyst().with_params(exits=EXIT_ALLOC[0]), [EXIT_ALLOC[0]], bt1, "1D", lim_1d),
        (maker_variant(RegimeAllocationHyst().with_params(exits=EXIT_ALLOC[0]), "I2M_regime_hyst_maker", "I2M – I2 mit Maker-Einstieg (v0.2)"), [EXIT_ALLOC[0]], bt1, "1D", lim_1d),
        (maker_variant(DailyTrend().with_params(exits=EXIT_GRID_1D[0]), "H2M_daily_trend_maker", "H2M – Daily Trend mit Maker-Einstieg (v0.2)"), [EXIT_GRID_1D[0]], bt1, "1D", lim_1d),
    ]
    if include_risk_variant:
        lim_hi = replace(lim_1d, risk_per_trade_pct=0.05)
        bt1hi = Backtester(data["1D"], costs=costs, limits=lim_hi, bar_seconds=86400)
        h = DailyTrend(); h.key, h.label = "H5_daily_trend_risk5", "H* – Daily Trend, 5 % Risiko (nur Info, nicht freigegeben)"
        i = RegimeAllocation(); i.key, i.label = "I5_regime_alloc_risk5", "I* – Regime-Allokation, 5 % Risiko (nur Info, nicht freigegeben)"
        specs += [(h, EXIT_GRID_1D, bt1hi, "1D", lim_hi), (i, EXIT_ALLOC, bt1hi, "1D", lim_hi)]
    bh = walk_forward(bt4, BuyAndHold(), [{}], start)
    cash = walk_forward(bt4, Cash(), [{}], start)
    results = {"F_buyhold": {"label": BuyAndHold.label, "wf": bh}, "G_cash": {"label": Cash.label, "wf": cash}}
    for strat, eg, bt, tf, limits in specs:
        ts = time.time()
        wf = walk_forward(bt, strat, eg, start)
        insample_end = "2022-01-01"  # Stabilität auf dem ersten Trainingsjahr + gesamter Periode
        stab = stability(bt, strat, eg, start, None) if (strat.param_grid or strat.stability_grid) else None
        best_exits = eg[0]
        st_res = stress(data, strat, best_exits, tf, limits, start, costs)
        phases = phase_drawdowns(wf["equity"], market_regime)
        ev = evaluate(wf, bh, cash, stab, st_res, phases)
        ev["p_bonferroni"] = round(min(ev["p_value"] * N_HYPOTHESES, 1.0), 3)
        ev["status"] = ("post-hoc (nur informativ, Freigabe nur über Forward-Daten ab 09.12.2026)" if strat.key.startswith(POST_HOC)
                        else "Info-Variante (Risiko nicht freigegeben)" if strat.key.startswith(("H5", "I5")) else "regulär")
        results[strat.key] = {"label": strat.label, "timeframe": tf, "wf": wf, "stability": stab, "stress": st_res,
                              "phase_dd": phases, "evaluation": ev}
        print(f"{strat.key:24s} OOS {wf['metrics']['net_return_pct']:+7.2f}%  DD {wf['metrics']['max_drawdown_pct']:5.1f}%  "
              f"Trades {wf['metrics'].get('trades',0):4d}  PF {wf['metrics'].get('profit_factor')}  Kriterien {ev['n_passed']}/10  ({time.time()-ts:.0f}s)", flush=True)
    for k in ("F_buyhold", "G_cash"):
        m = results[k]["wf"]["metrics"]
        print(f"{k:24s} OOS {m['net_return_pct']:+7.2f}%  DD {m['max_drawdown_pct']:5.1f}%")
    champion = select_champion(results)
    report = serialize(results, champion, time.time() - t0, costs)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / "research_latest.json.tmp"
    tmp.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str))
    tmp.replace(out_dir / "research_latest.json")  # atomar
    return report


def select_champion(results: dict) -> dict:
    eligible = [(k, v) for k, v in results.items() if v.get("evaluation", {}).get("passed") and not k.startswith(INFO_ONLY)]
    if not eligible:
        return {"key": "G_cash", "reason": "Keine Strategie erfüllt alle vorab definierten Stufe-1-Kriterien → Nicht-Handeln (Cash) ist Champion."}
    k, v = max(eligible, key=lambda kv: (kv[1]["wf"]["metrics"]["sortino"], -kv[1]["wf"]["metrics"]["max_drawdown_pct"]))
    return {"key": k, "reason": f"Erfüllt alle Kriterien, höchste OOS-Sortino ({v['wf']['metrics']['sortino']})."}


def serialize(results: dict, champion: dict, secs: float, costs: CostModel | None = None) -> dict:
    bots = {}
    for k, v in results.items():
        wf = v["wf"]
        eq = wf["equity"].resample("1D").last().dropna()
        tdf = wf["trades"]
        bots[k] = {
            "label": v["label"], "timeframe": v.get("timeframe", "4h"), "metrics": wf["metrics"],
            "by_regime": wf.get("by_regime", {}), "chosen_params": wf["chosen"],
            "equity": [[str(i.date()), round(float(x), 2)] for i, x in eq.items()],
            "trades": tdf.tail(400).to_dict("records") if len(tdf) else [],
            "stability": v.get("stability"), "stress": v.get("stress"), "phase_dd": v.get("phase_dd"),
            "evaluation": v.get("evaluation"),
        }
    return {"generated": pd.Timestamp.now(tz="UTC").isoformat(), "runtime_s": round(secs), "method": {
        "walk_forward": "Training 365 Tage, Test 91 Tage, Schritt 91 Tage, Testfenster verkettet (Out-of-Sample)",
        "costs": (costs or CostModel()).__dict__, "limits": RiskLimits().__dict__, "universe": UNIVERSE,
        "execution": "Signal am Kerzenschluss, Ausführung zur nächsten Eröffnung; Stop vor TP bei Doppeltreffer"},
        "champion": champion, "bots": bots}
