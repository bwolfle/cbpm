"""Tages-, Wochen- und Monatszusammenfassungen (einmal je Periode, gedrosselt)."""
from __future__ import annotations

import pandas as pd

from . import notify
from .store import Store


def _period_keys(now: pd.Timestamp) -> dict[str, str]:
    iso = now.isocalendar()
    return {"Tag": str(now.date()), "Woche": f"{iso.year}-W{iso.week:02d}", "Monat": now.strftime("%Y-%m")}


def build(db: Store, period: str) -> str:
    p = db.get("paper", {})
    bots = p.get("bots", {})
    lines = [f"Paper Trading seit {str(p.get('start', ''))[:10]} · BTC-Phase: {p.get('regimes', {}).get('BTC-EUR', '–')}"]
    ranked = sorted(bots.items(), key=lambda kv: -(kv[1].get("metrics", {}).get("final_equity") or 0))
    for k, b in ranked:
        m = b.get("metrics", {})
        lines.append(f"{k.split('_')[0]:4s} {m.get('final_equity', 100):7.2f} € ({m.get('net_return_pct', 0):+.2f} %) · Trades {m.get('trades', 0)} · offen {len(b.get('open_positions', []))}")
    pauses = [f"{k}: {b['risk_state']['pause_reason']}" for k, b in bots.items() if b.get("risk_state", {}).get("pause_reason")]
    if pauses:
        lines.append("Risiko: " + "; ".join(pauses[:5]))
    if db.get("kill_switch"):
        lines.append("NOT-AUS AKTIV")
    return "\n".join(lines)


def maybe_send(db: Store, now: pd.Timestamp | None = None) -> list[str]:
    now = now or pd.Timestamp.now(tz="UTC")
    sent = db.get("reports_sent", {})
    out = []
    for period, key in _period_keys(now).items():
        if sent.get(period) == key:
            continue
        text = build(db, period)
        hist = db.get("reports", [])
        hist.append({"period": period, "key": key, "ts": str(now), "text": text})
        db.put("reports", hist[-120:])
        notify.send(f"cbpm Bericht ({period}) {key}", text, key=f"report-{period}-{key}", min_interval_s=0, priority="low")
        sent[period] = key
        out.append(period)
    db.put("reports_sent", sent)
    return out
