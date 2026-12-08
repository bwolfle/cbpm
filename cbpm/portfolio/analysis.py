"""Analyse und Klassifizierung des bestehenden Portfolios.

Klassen: 1 Langfristig halten · 2 Aktiv handeln · 3 Teilweise handeln · 4 Umschichtung prüfen
         5 Verkauf prüfen · 6 Ausschließlich beobachten
Jede Klassifizierung ist eine EMPFEHLUNG mit Begründung, keine Aktion.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from ..config import STABLECOINS, UNIVERSE
from .tax import Ledger

CLASSES = {1: "Langfristig halten", 2: "Aktiv handeln", 3: "Teilweise handeln", 4: "Umschichtung prüfen",
           5: "Verkauf prüfen", 6: "Ausschließlich beobachten"}
CORE = {"BTC", "ETH"}


@dataclass
class Holding:
    asset: str
    qty: float
    staked_qty: float = 0.0
    price_eur: float | None = None
    value_eur: float | None = None
    weight: float | None = None
    avg_cost_eur: float | None = None
    cost_known_share: float = 0.0
    unrealized_eur: float | None = None
    tax_free_qty: float = 0.0
    ledger_qty: float = 0.0
    next_tax_free_date: str | None = None
    eur_market: bool = False
    vol_eur_24h: float | None = None
    volatility_ann: float | None = None
    corr_btc: float | None = None
    rs_btc_90d: float | None = None
    above_ema200: bool | None = None
    klass: int = 6
    klass_label: str = ""
    reasons: list[str] = field(default_factory=list)


def market_stats(daily: pd.DataFrame, btc: pd.DataFrame) -> dict:
    c = daily.close.dropna()
    if len(c) < 30:
        return {}
    r = c.pct_change().dropna()
    rb = btc.close.pct_change().reindex(r.index)
    ema200 = c.ewm(span=200, adjust=False).mean()
    look = min(90, len(c) - 1)
    rs = (c.iloc[-1] / c.iloc[-1 - look]) / (btc.close.iloc[-1] / btc.close.reindex(c.index).iloc[-1 - look]) - 1
    return {"volatility_ann": float(r.tail(90).std() * np.sqrt(365)), "corr_btc": float(r.tail(90).corr(rb.tail(90))),
            "rs_btc_90d": float(rs), "above_ema200": bool(c.iloc[-1] > ema200.iloc[-1]) if len(c) >= 200 else None}


def classify(h: Holding, now: pd.Timestamp) -> Holding:
    R = h.reasons
    if h.asset in STABLECOINS or h.asset == "EUR":
        h.klass = 1
        R.append("Stablecoin/EUR: Liquiditätsreserve, kein Kursrisiko ggü. EUR (USD-Stablecoins: Wechselkursrisiko)")
        return h
    if not h.eur_market or (h.vol_eur_24h is not None and h.vol_eur_24h < 50_000):
        h.klass = 6 if (h.weight or 0) < 0.10 else 4
        R.append("Kein oder sehr illiquider EUR-Markt auf Coinbase → für Bot-Handel ungeeignet")
        if h.klass == 4:
            R.append(f"Gewichtung {h.weight:.0%} in illiquidem Asset → Konzentrations-/Ausstiegsrisiko")
    elif h.asset in CORE:
        h.klass = 1
        R.append("Kernposition mit höchster Liquidität; langfristige Basis")
        if h.weight and h.weight > 0.6:
            R.append(f"Gewichtung {h.weight:.0%} hoch – für Krypto die risikoärmste Konzentration; Risikosteuerung besser über "
                     "Regime-Overlay (Anteil in Bärenphasen reduzieren) als über Handel")
    elif f"{h.asset}-EUR" in UNIVERSE:
        h.klass = 3
        R.append("Liquider EUR-Markt im Handelsuniversum → teilweise für Strategien nutzbar")
    else:
        h.klass = 6
        R.append("EUR-Markt vorhanden, aber außerhalb des getesteten Handelsuniversums")
    weak = (h.rs_btc_90d is not None and h.rs_btc_90d < -0.25) and h.above_ema200 is False
    if weak and h.asset not in CORE:
        h.klass = 4 if h.klass != 6 else 6
        R.append(f"Relative Schwäche ggü. BTC ({h.rs_btc_90d:+.0%}/90 T) und unter EMA200 → Umschichtung prüfen")
    if h.weight and h.weight > 0.35 and h.asset not in CORE:
        h.klass = 4
        R.append(f"Klumpenrisiko: {h.weight:.0%} Gewicht in einem Altcoin")
    if h.volatility_ann and h.volatility_ann > 1.2:
        R.append(f"Sehr hohe Volatilität ({h.volatility_ann:.0%} p. a.)")
    # Steuer
    if h.qty > 0 and h.ledger_qty <= 1e-12 and h.asset != "EUR":
        R.append("Steuerstatus unbekannt: keine Anschaffung in der Historie gefunden (z. B. Eingang von extern) – Kaufbeleg/CSV ergänzen")
    elif h.qty > 0:
        share_free = min(h.tax_free_qty / h.qty, 1.0)
        R.append(f"{share_free:.0%} des Bestands steuerfrei veräußerbar (Haltefrist > 1 Jahr)")
        if share_free < 1 and h.next_tax_free_date:
            R.append(f"Nächstes Lot steuerfrei ab {h.next_tax_free_date}")
        if h.klass in (4, 5) and share_free < 0.5:
            R.append("Steuerpflichtige Lots überwiegen → Umschichtung erst nach Haltefrist oder Freigrenzen-Prüfung")
    if h.cost_known_share < 1:
        R.append(f"Anschaffungskosten nur für {h.cost_known_share:.0%} der Menge bekannt (keine Schätzung)")
    if h.staked_qty > 0:
        R.append(f"{h.staked_qty} gestaked/gebunden – Unstaking-Fristen beachten")
    h.klass_label = CLASSES[h.klass]
    return h


def analyze(balances: dict[str, dict], ledger: Ledger | None, prices: dict[str, float], daily: dict[str, pd.DataFrame],
            vol24: dict[str, float], now: pd.Timestamp | None = None) -> dict:
    """balances: asset -> {"qty":..., "staked":...}; prices: asset -> EUR-Preis; daily: product_id -> Tageskerzen."""
    now = now or pd.Timestamp.now(tz="UTC")
    lots = ledger.holdings() if ledger else {}
    hs = []
    recon: list[str] = []
    for a, b in balances.items():
        qty = float(b.get("qty", 0)) + float(b.get("staked", 0))
        if qty <= 0:
            continue
        h = Holding(a, qty, float(b.get("staked", 0)))
        h.price_eur = 1.0 if a == "EUR" else prices.get(a)
        h.value_eur = None if h.price_eur is None else qty * h.price_eur
        pid = f"{a}-EUR"
        h.eur_market = pid in daily or a in ("EUR",)
        if h.price_eur is None and a != "EUR":
            R_unpriced = "Kein Marktpreis auf Coinbase ermittelbar – im Gesamtwert nicht enthalten"
            h.reasons.append(R_unpriced)
        h.vol_eur_24h = vol24.get(pid)
        if pid in daily and "BTC-EUR" in daily:
            for k, v in market_stats(daily[pid], daily["BTC-EUR"]).items():
                setattr(h, k, v)
        L = lots.get(a, [])
        known = [l for l in L if l.cost_eur is not None]
        kq = sum(l.qty for l in known)
        h.cost_known_share = min(kq / qty, 1.0) if qty else 0
        ledger_qty = sum(l.qty for l in L)
        h.ledger_qty = ledger_qty
        diff = ledger_qty - qty
        if ledger and a != "EUR" and abs(diff) > max(1e-8, 0.001 * qty):
            diff_eur = abs(diff) * h.price_eur if h.price_eur else None
            if diff_eur is not None and diff_eur < 1.0:  # Bagatelle: Netzwerkgebühren/Rundung, steuerlich unerheblich
                recon.append(f"Info: {a} Historie weicht um {diff:+.8f} (≈ {diff_eur:.2f} €) vom Kontostand ab – "
                             "vermutlich nicht einzeln gebuchte Netzwerkgebühren/Rundung, unerheblich")
            else:
                recon.append(f"{a}: Historie ergibt {ledger_qty:.8f}, Kontostand {qty:.8f} (Differenz {diff:+.8f}"
                             + (f", ≈ {diff_eur:.2f} €" if diff_eur is not None else "") + ") – "
                             "fehlende/abweichende Transaktionen; Steuerangaben für dieses Asset prüfen")
        if kq > 0:
            h.avg_cost_eur = sum(l.cost_eur for l in known) / kq
            if h.price_eur:
                h.unrealized_eur = kq * h.price_eur - sum(l.cost_eur for l in known)
        h.tax_free_qty = sum(l.qty for l in L if now >= l.tax_free_from())
        pending = sorted(l.tax_free_from() for l in L if now < l.tax_free_from())
        h.next_tax_free_date = str(pending[0].date()) if pending else None
        hs.append(h)
    total = sum(h.value_eur or 0 for h in hs)
    for h in hs:
        h.weight = (h.value_eur or 0) / total if total else None
        classify(h, now)
    # Korrelationsmatrix
    pids = [f"{h.asset}-EUR" for h in hs if f"{h.asset}-EUR" in daily]
    corr = {}
    if len(pids) > 1:
        rets = pd.DataFrame({p: daily[p].close.pct_change() for p in pids}).tail(90)
        corr = rets.corr().round(2).to_dict()
    return {"generated": str(now), "total_value_eur": round(total, 2),
            "holdings": [asdict(h) for h in sorted(hs, key=lambda x: -(x.value_eur or 0))], "correlation_90d": corr,
            "tax": ledger.year_summary(now.year) if ledger else None,
            "reconciliation": recon,
            "warnings": recon + (ledger.warnings[-50:] if ledger else ["Keine Transaktionshistorie geladen – Steuer-/Kostenangaben fehlen"])}
