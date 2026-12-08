"""Performance-Kennzahlen. Sharpe/Sortino auf Tagesrenditen, annualisiert mit 365 Tagen, risikofreier Zins 0."""
from __future__ import annotations

import numpy as np
import pandas as pd


def max_drawdown(eq: pd.Series) -> float:
    return float((1 - eq / eq.cummax()).max()) if len(eq) else 0.0


def bootstrap_pvalue(x: np.ndarray, n: int = 5000, seed: int = 7) -> float:
    """Einseitiger p-Wert für H0: Erwartungswert ≤ 0 (zentrierter Bootstrap)."""
    if len(x) < 5:
        return 1.0
    rng = np.random.default_rng(seed)
    m = x.mean()
    xc = x - m
    boots = rng.choice(xc, size=(n, len(x)), replace=True).mean(axis=1)
    return float((boots >= m).mean())


def compute(eq: pd.Series, trades: pd.DataFrame, exposure: pd.Series | None = None, initial: float | None = None) -> dict:
    eq = eq.dropna()
    if eq.empty:
        return {}
    initial = initial or float(eq.iloc[0])
    daily = eq.resample("1D").last().dropna()
    r = daily.pct_change().dropna()
    days = max((eq.index[-1] - eq.index[0]).days, 1)
    net = float(eq.iloc[-1] / initial - 1)
    cagr = (1 + net) ** (365 / days) - 1 if net > -1 else -1
    sd = r.std()
    dn = r[r < 0].std()
    out = {
        "start": str(eq.index[0].date()), "end": str(eq.index[-1].date()), "days": days,
        "final_equity": round(float(eq.iloc[-1]), 2),
        "net_return_pct": round(100 * net, 2),
        "cagr_pct": round(100 * cagr, 2),
        "max_drawdown_pct": round(100 * max_drawdown(eq), 2),
        "sharpe": round(float(r.mean() / sd * np.sqrt(365)), 2) if sd and sd > 0 else 0.0,
        "sortino": round(float(r.mean() / dn * np.sqrt(365)), 2) if dn and dn > 0 else 0.0,
        "exposure_pct": round(100 * float(exposure.mean()), 1) if exposure is not None and len(exposure) else 0.0,
    }
    n = len(trades)
    if n:
        pnl = trades.pnl_eur.values
        wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
        gross_profit, gross_loss = wins.sum(), -losses.sum()
        out.update({
            "trades": n,
            "trades_per_month": round(n / (days / 30.44), 2),
            "realized_pnl_eur": round(float(pnl.sum()), 2),
            "win_rate_pct": round(100 * len(wins) / n, 1),
            "profit_factor": round(min(float(gross_profit / gross_loss), 99.0), 2) if gross_loss > 0 else 99.0,  # 99 = keine Verluste
            "expectancy_eur": round(float(pnl.mean()), 4),
            "expectancy_pct": round(100 * float(trades.pnl_pct.mean()), 3),
            "avg_win_pct": round(100 * float(trades.pnl_pct[pnl > 0].mean()), 2) if len(wins) else 0.0,
            "avg_loss_pct": round(100 * float(trades.pnl_pct[pnl <= 0].mean()), 2) if len(losses) else 0.0,
            "fees_eur": round(float(trades.fees_eur.sum()), 2),
            "fees_pct_of_initial": round(100 * float(trades.fees_eur.sum()) / initial, 2),
            "avg_bars_held": round(float(trades.bars_held.mean()), 1),
            "p_value_expectancy": round(bootstrap_pvalue(trades.pnl_pct.values), 3),
            "exit_reasons": trades.exit_reason.value_counts().to_dict(),
        })
    else:
        out.update({"trades": 0, "trades_per_month": 0, "realized_pnl_eur": 0.0, "win_rate_pct": 0.0, "profit_factor": 0.0,
                    "expectancy_eur": 0.0, "expectancy_pct": 0.0, "fees_eur": 0.0, "fees_pct_of_initial": 0.0,
                    "p_value_expectancy": 1.0})
    return out


def by_regime(trades: pd.DataFrame) -> dict:
    if trades.empty:
        return {}
    g = trades.groupby("regime").pnl_eur
    return {k: {"trades": int(v.count()), "pnl_eur": round(float(v.sum()), 2)} for k, v in g}
