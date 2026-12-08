"""Steuerlogik für privat gehaltene Kryptowerte in Deutschland (Stand 12/2026, KEINE Steuerberatung).

Grundlagen (BMF-Schreiben vom 06.03.2025 „Einzelfragen zur ertragsteuerrechtlichen Behandlung bestimmter
Kryptowerte“, § 23 Abs. 1 Nr. 2 EStG, § 22 Nr. 3 EStG):
* Private Veräußerungsgeschäfte: steuerpflichtig, wenn zwischen Anschaffung und Veräußerung NICHT mehr als
  ein Jahr liegt. Danach steuerfrei.
* Freigrenze (keine Freibetrag!) für § 23 EStG: 1.000 € pro Jahr ab VZ 2024 (davor 600 €). Wird sie auch
  nur um 1 € überschritten, ist der GESAMTE Gewinn steuerpflichtig. Gilt für alle privaten
  Veräußerungsgeschäfte des Jahres zusammen (nicht nur Krypto).
* Tausch Krypto→Krypto ist Veräußerung + Anschaffung zum Marktwert.
* Verbrauchsfolge: FIFO (BMF), wallet-/kontenbezogen. OFFEN: ob Coinbase-Unterportfolios eigene
  „Wallets“ im Sinne des BMF sind → mit Steuerberater klären.
* Staking-Rewards: sonstige Einkünfte § 22 Nr. 3 EStG zum Marktwert bei Zufluss (Freigrenze 256 €);
  Reward-Coins haben eigene Anschaffung/Haltefrist ab Zufluss; keine Verlängerung auf 10 Jahre.
* Gebühren mindern den Veräußerungsgewinn bzw. erhöhen die Anschaffungskosten.
* REFORM-HINWEIS: Ein BMF-Referentenentwurf (12/2026) sieht 25 % Abgeltungsteuer für ab dem 01.01.2027
  angeschaffte Kryptowerte vor (Haltefrist entfiele). Noch NICHT beschlossen – Status vor jedem
  Jahreswechsel prüfen. Bestände vor 2027 sollen laut Entwurf unter altem Recht bleiben.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field

import pandas as pd

FREIGRENZE_23 = {2023: 600.0}  # ab 2024: 1000
FREIGRENZE_22_3 = 256.0


def freigrenze_23(year: int) -> float:
    return FREIGRENZE_23.get(year, 1000.0 if year >= 2024 else 600.0)


@dataclass
class Tx:
    ts: pd.Timestamp
    kind: str  # BUY SELL STAKING_REWARD RECEIVE SEND MIGRATE_OUT MIGRATE_IN FIAT_DEPOSIT FIAT_WITHDRAWAL
    asset: str
    qty: float
    eur_value: float | None  # Marktwert/Kaufpreis in EUR ohne Gebühr; None = unbekannt
    fee_eur: float = 0.0
    ref: str = ""
    note: str = ""


@dataclass
class Lot:
    asset: str
    acquired: pd.Timestamp
    qty: float
    cost_eur: float | None  # None = Anschaffungskosten unbekannt
    source: str
    ref: str = ""

    def tax_free_from(self) -> pd.Timestamp:
        return self.acquired + pd.DateOffset(years=1) + pd.Timedelta(days=1)


@dataclass
class Disposal:
    ts: pd.Timestamp
    asset: str
    qty: float
    proceeds_eur: float
    cost_eur: float | None
    gain_eur: float | None
    acquired: pd.Timestamp
    holding_days: int
    taxable: bool
    ref: str = ""
    note: str = ""


@dataclass
class Ledger:
    lots: dict[str, deque] = field(default_factory=lambda: defaultdict(deque))
    disposals: list[Disposal] = field(default_factory=list)
    income: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    # ---------- Verarbeitung
    def process(self, txs: list[Tx]) -> "Ledger":
        order = {"MIGRATE_OUT": 0, "MIGRATE_IN": 1}  # bei gleichem Zeitstempel erst Abgang, dann Zugang
        pending: list[Lot] = []  # aus einer Token-Umstellung abgegebene Lots, warten auf den Zugang
        unknown_in: dict[str, list[Tx]] = defaultdict(list)
        for t in sorted(txs, key=lambda x: (x.ts, order.get(x.kind, 2))):
            if t.asset == "EUR":
                continue
            if t.kind == "BUY":
                cost = None if t.eur_value is None else t.eur_value + t.fee_eur
                self.lots[t.asset].append(Lot(t.asset, t.ts, t.qty, cost, "Kauf", t.ref))
            elif t.kind == "STAKING_REWARD":
                if t.eur_value is None:
                    self.warnings.append(f"{t.ts.date()} {t.asset}: Staking-Reward ohne EUR-Wert")
                label = "§22 Nr.3 Prämie (Coinbase Earn o. ä.)" if t.note == "reward" else "§22 Nr.3 Staking"
                self.income.append({"ts": t.ts, "asset": t.asset, "qty": t.qty, "eur": t.eur_value, "kind": label})
                self.lots[t.asset].append(Lot(t.asset, t.ts, t.qty, t.eur_value, "Prämie" if t.note == "reward" else "Staking-Reward", t.ref))
            elif t.kind == "RECEIVE":
                unknown_in[t.asset].append(t)
                self.lots[t.asset].append(Lot(t.asset, t.ts, t.qty, None, "Eingang (Herkunft unbekannt)", t.ref))
            elif t.kind == "MIGRATE_OUT":
                pending.extend(self._take_lots(t))
            elif t.kind == "MIGRATE_IN":
                if not pending:
                    unknown_in[t.asset].append(t)
                    self.lots[t.asset].append(Lot(t.asset, t.ts, t.qty, None, "Token-Umstellung (Herkunft unbekannt)", t.ref))
                    continue
                total = sum(l.qty for l in pending)
                for l in pending:  # Mengenverhältnis der Umstellung übernehmen, Anschaffungsdatum/-kosten bleiben
                    self.lots[t.asset].append(Lot(t.asset, l.acquired, t.qty * l.qty / total, l.cost_eur,
                                                  f"Token-Umstellung von {l.asset}", l.ref))
                self.warnings.append(f"{t.ts.date()} Token-Umstellung {pending[0].asset}→{t.asset}: Anschaffungsdaten übernommen "
                                     "(nicht als Veräußerung gewertet – steuerlich mit Berater bestätigen)")
                pending = []
            elif t.kind == "SEND":
                self._consume(t, disposal=False)
                self.warnings.append(f"{t.ts.date()} {t.asset}: Ausgang {t.qty} als Transfer (keine Veräußerung) behandelt – prüfen")
            elif t.kind == "SELL":
                self._consume(t, disposal=True)
        for asset, ins in unknown_in.items():  # zusammengefasst statt einer Zeile je Eingang
            qty = sum(t.qty for t in ins)
            last = max(t.ts for t in ins)
            free = last + pd.DateOffset(years=1) + pd.Timedelta(days=1) <= pd.Timestamp.now(tz=last.tz)
            dates = sorted({str(t.ts.date()) for t in ins})
            span = dates[0] if len(dates) == 1 else f"{dates[0]} bis {dates[-1]}"
            self.warnings.append(f"{asset}: {len(ins)} Eingang/Eingänge ({qty:.8g}, {span}) ohne bekannte Anschaffungskosten"
                                 + (" – Haltefrist abgelaufen, bei Verkauf steuerfrei; Kosten nur für die Dokumentation relevant"
                                    if free else " – bitte Herkunft/Kaufbeleg ergänzen (Gewinn sonst nicht ermittelbar)"))
        return self

    def _take_lots(self, t: Tx) -> list[Lot]:
        """Entnimmt t.qty FIFO als Lots (für Token-Umstellungen), ohne Veräußerung."""
        out, remaining, q = [], t.qty, self.lots[t.asset]
        while remaining > 1e-12 and q:
            lot = q[0]
            take = min(remaining, lot.qty)
            cost = None if lot.cost_eur is None else lot.cost_eur * take / lot.qty
            out.append(Lot(lot.asset, lot.acquired, take, cost, lot.source, lot.ref))
            if cost is not None:
                lot.cost_eur -= cost
            lot.qty -= take
            remaining -= take
            if lot.qty <= 1e-12:
                q.popleft()
        if remaining > 1e-12:
            out.append(Lot(t.asset, t.ts, remaining, None, "Umstellung ohne bekannten Bestand", t.ref))
        return out

    def _consume(self, t: Tx, disposal: bool) -> None:
        remaining = t.qty
        q = self.lots[t.asset]
        price = None if t.eur_value is None else t.eur_value / t.qty
        fee_per_unit = t.fee_eur / t.qty if t.qty else 0.0
        while remaining > 1e-12:
            if not q:
                self.warnings.append(f"{t.ts.date()} {t.asset}: Abgang {remaining:.8f} ohne vorhandenen Bestand (Historie unvollständig)")
                if disposal:
                    self.disposals.append(Disposal(t.ts, t.asset, remaining, (price or 0) * remaining, None, None, t.ts, 0, True, t.ref, "Anschaffung unbekannt"))
                return
            lot = q[0]
            take = min(remaining, lot.qty)
            cost = None if lot.cost_eur is None else lot.cost_eur * take / lot.qty
            if disposal:
                proceeds = None if price is None else (price - fee_per_unit) * take
                gain = None if (proceeds is None or cost is None) else proceeds - cost
                held = (t.ts - lot.acquired).days
                taxable = not (t.ts >= lot.tax_free_from())
                self.disposals.append(Disposal(t.ts, t.asset, take, proceeds or 0.0, cost, gain, lot.acquired, held, taxable, t.ref,
                                               "" if gain is not None else "Gewinn nicht ermittelbar (Kosten unbekannt)"))
            if lot.cost_eur is not None:
                lot.cost_eur -= cost
            lot.qty -= take
            remaining -= take
            if lot.qty <= 1e-12:
                q.popleft()

    # ---------- Auswertungen
    def holdings(self) -> dict[str, list[Lot]]:
        return {a: list(q) for a, q in self.lots.items() if sum(l.qty for l in q) > 1e-12}

    def year_summary(self, year: int) -> dict:
        ds = [d for d in self.disposals if d.ts.year == year and d.taxable]
        known = [d.gain_eur for d in ds if d.gain_eur is not None]
        gain = sum(known)
        unknown = sum(1 for d in ds if d.gain_eur is None)
        fg = freigrenze_23(year)
        inc = sum((i["eur"] or 0) for i in self.income if i["ts"].year == year)
        return {
            "year": year, "taxable_disposals": len(ds), "net_gain_23_eur": round(gain, 2), "freigrenze_23": fg,
            "freigrenze_headroom_eur": round(fg - gain, 2) if gain < fg else 0.0,
            "taxable_23": gain >= fg, "unknown_cost_disposals": unknown,
            "tax_free_disposals": sum(1 for d in self.disposals if d.ts.year == year and not d.taxable),
            "staking_income_eur": round(inc, 2), "taxable_22_3": inc >= FREIGRENZE_22_3,
            "hinweis": "Freigrenze gilt für ALLE privaten Veräußerungsgeschäfte des Jahres zusammen; andere Geschäfte (z. B. Gold, andere Börsen) sind hier nicht enthalten.",
        }

    # Sicherheitspuffer: andere private Veräußerungsgeschäfte (außerhalb Coinbase) sind unbekannt.
    FREIGRENZE_PUFFER = 0.8

    def simulate_sale(self, asset: str, qty: float, price_eur: float, ts: pd.Timestamp, fee_rate: float = 0.006) -> dict:
        """Steuerliche Vorabprüfung eines Verkaufs, ohne den Bestand zu verändern."""
        remaining, rows = qty, []
        for lot in self.lots.get(asset, []):
            if remaining <= 1e-12:
                break
            take = min(remaining, lot.qty)
            cost = None if lot.cost_eur is None else lot.cost_eur * take / lot.qty
            proceeds = take * price_eur * (1 - fee_rate)
            taxable = not (ts >= lot.tax_free_from())
            rows.append({"acquired": str(lot.acquired.date()), "qty": take, "cost_eur": cost,
                         "gain_eur": None if cost is None else proceeds - cost, "taxable": taxable,
                         "tax_free_from": str(lot.tax_free_from().date()),
                         "days_to_tax_free": max((lot.tax_free_from() - ts).days, 0)})
            remaining -= take
        taxable_gain = sum(r["gain_eur"] for r in rows if r["taxable"] and r["gain_eur"] is not None)
        ys = self.year_summary(ts.year)
        new_total = ys["net_gain_23_eur"] + taxable_gain
        warnings = []
        if any(r["cost_eur"] is None for r in rows):
            warnings.append("Anschaffungskosten teilweise unbekannt – Steuerwirkung nicht vollständig bestimmbar")
        if ys["net_gain_23_eur"] < ys["freigrenze_23"] <= new_total:
            warnings.append(f"Verkauf würde die Freigrenze von {ys['freigrenze_23']:.0f} € überschreiten → GESAMTER Jahresgewinn steuerpflichtig")
        elif new_total >= self.FREIGRENZE_PUFFER * ys["freigrenze_23"] and ys["net_gain_23_eur"] < ys["freigrenze_23"]:
            warnings.append(f"Jahresgewinn erreicht ≥ {self.FREIGRENZE_PUFFER:.0%} der Freigrenze – andere private Veräußerungsgewinne (außerhalb Coinbase) könnten zur Überschreitung führen")
        soon = [r for r in rows if r["taxable"] and 0 < r["days_to_tax_free"] <= 60]
        if soon:
            warnings.append(f"{len(soon)} Lot(s) werden in ≤ 60 Tagen steuerfrei – Verkauf ggf. verschieben")
        if remaining > 1e-12:
            warnings.append(f"Bestand nicht ausreichend (fehlend {remaining:.8f})")
        return {"asset": asset, "qty": qty, "price_eur": price_eur, "lots": rows,
                "taxable_gain_eur": round(taxable_gain, 2),
                "tax_free_qty": sum(r["qty"] for r in rows if not r["taxable"]),
                "year_gain_after_eur": round(new_total, 2), "warnings": warnings}

    def simulate_swap(self, from_asset: str, qty: float, from_price_eur: float, to_asset: str, to_price_eur: float,
                      ts: pd.Timestamp, fee_rate: float = 0.006) -> dict:
        """Tausch A→B (einzige erlaubte Aktion im Bestandsportfolio): steuerlich Veräußerung von A + Neuanschaffung von B.
        Die Gebühr fällt je Seite an (bei Weg über EUR/USDC zweimal)."""
        sale = self.simulate_sale(from_asset, qty, from_price_eur, ts, fee_rate)
        proceeds = sum(r["qty"] for r in sale["lots"]) * from_price_eur * (1 - fee_rate)
        to_qty = proceeds * (1 - fee_rate) / to_price_eur if to_price_eur > 0 else 0.0
        new_free = ts + pd.DateOffset(years=1) + pd.Timedelta(days=1)
        warnings = list(sale["warnings"])
        if sale["tax_free_qty"] > 0:
            warnings.append(f"{sale['tax_free_qty']:.8g} {from_asset} sind bereits steuerfrei – nach dem Tausch beginnt für "
                            f"{to_asset} eine NEUE Haltefrist (steuerfrei erst ab {new_free.date()})")
        return {**sale, "to_asset": to_asset, "to_qty": to_qty, "to_value_eur": round(to_qty * to_price_eur, 2),
                "fees_eur": round(qty * from_price_eur - to_qty * to_price_eur, 2),
                "to_tax_free_from": str(new_free.date()), "warnings": warnings, "new_capital_eur": 0.0}

    def export_rows(self) -> list[dict]:
        rows = [{**asdict(d), "ts": str(d.ts), "acquired": str(d.acquired), "art": "Veräußerung §23"} for d in self.disposals]
        rows += [{"ts": str(i["ts"]), "asset": i["asset"], "qty": i["qty"], "proceeds_eur": i["eur"], "art": i["kind"]} for i in self.income]
        return sorted(rows, key=lambda r: r["ts"])
