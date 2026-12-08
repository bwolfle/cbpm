"""Import der Transaktionshistorie: Coinbase-CSV-Bericht (Fallback) oder API v2/v3."""
from __future__ import annotations

import csv
import io
import re

import pandas as pd

from .tax import Tx

TYPE_MAP = {
    "buy": "BUY", "advanced trade buy": "BUY", "advance trade buy": "BUY",
    "sell": "SELL", "advanced trade sell": "SELL", "advance trade sell": "SELL",
    "staking income": "STAKING_REWARD", "rewards income": "STAKING_REWARD", "inflation reward": "STAKING_REWARD",
    "learning reward": "STAKING_REWARD", "coinbase earn": "STAKING_REWARD",
    "receive": "RECEIVE", "send": "SEND",
    "deposit": "FIAT_DEPOSIT", "withdrawal": "FIAT_WITHDRAWAL",
}
INTERNAL = {"retail staking transfer", "retail unstaking transfer", "pro deposit", "pro withdrawal", "exchange deposit", "exchange withdrawal"}


def _num(s: str | None) -> float | None:
    if s is None or str(s).strip() == "":
        return None
    v = re.sub(r"[^0-9,.\-]", "", str(s))
    if v.count(",") and v.count("."):
        v = v.replace(",", "")
    elif v.count(",") == 1 and len(v.split(",")[1]) != 3:
        v = v.replace(",", ".")
    else:
        v = v.replace(",", "")
    return float(v) if v not in ("", "-", ".") else None


def parse_coinbase_csv(text: str) -> tuple[list[Tx], list[str]]:
    """Parst den Coinbase-Transaktionsbericht (CSV). Kopfzeilen vor der Tabelle werden übersprungen."""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if "Transaction Type" in l and "Asset" in l), None)
    if start is None:
        raise ValueError("Unbekanntes CSV-Format: Spalte 'Transaction Type' nicht gefunden")
    rows = csv.DictReader(io.StringIO("\n".join(lines[start:])))
    txs, warnings = [], []
    for r in rows:
        typ = (r.get("Transaction Type") or "").strip().lower()
        asset = (r.get("Asset") or "").strip().upper()
        ts = pd.Timestamp(r.get("Timestamp")).tz_convert("UTC") if pd.Timestamp(r.get("Timestamp")).tzinfo else pd.Timestamp(r.get("Timestamp"), tz="UTC")
        qty = abs(_num(r.get("Quantity Transacted")) or 0.0)
        cur = (r.get("Price Currency") or r.get("Spot Price Currency") or "").strip().upper()
        sub = _num(r.get("Subtotal"))
        fee = _num(r.get("Fees and/or Spread")) or 0.0
        notes = r.get("Notes") or ""
        ref = r.get("ID") or ""
        eur = abs(sub) if (sub is not None and cur == "EUR") else None
        if cur and cur != "EUR":
            warnings.append(f"{ts.date()} {asset}: Preiswährung {cur} – EUR-Umrechnung erforderlich")
        if typ in INTERNAL:
            continue
        if typ == "convert":
            m = re.search(r"Converted\s+([\d.,]+)\s+(\w+)\s+to\s+([\d.,]+)\s+(\w+)", notes)
            if not m:
                warnings.append(f"{ts.date()}: Convert ohne lesbare Notiz – übersprungen")
                continue
            q_out, a_out, q_in, a_in = _num(m.group(1)), m.group(2).upper(), _num(m.group(3)), m.group(4).upper()
            txs.append(Tx(ts, "SELL", a_out, q_out, eur, fee, ref, "Tausch (Abgang)"))
            txs.append(Tx(ts, "BUY", a_in, q_in, eur, 0.0, ref, "Tausch (Zugang)"))
            continue
        kind = TYPE_MAP.get(typ)
        if kind is None:
            warnings.append(f"{ts.date()} {asset}: unbekannter Typ '{typ}' – manuell prüfen")
            continue
        if kind in ("FIAT_DEPOSIT", "FIAT_WITHDRAWAL"):
            continue
        txs.append(Tx(ts, kind, asset, qty, eur, fee if kind in ("BUY", "SELL") else 0.0, ref, notes[:120]))
    return txs, warnings


def from_v3_fills(fills: list[dict]) -> list[Tx]:
    """Advanced-Trade-Fills (nur EUR-Quote-Paare direkt bewertbar)."""
    out = []
    for f in fills:
        base, quote = f["product_id"].split("-")
        size = float(f["size"])
        price = float(f["price"])
        qty = size if not f.get("size_in_quote") else size / price
        value = qty * price
        fee = float(f.get("commission") or 0)
        ts = pd.Timestamp(f["trade_time"])
        if quote != "EUR":
            out.append(Tx(ts, "BUY" if f["side"] == "BUY" else "SELL", base, qty, None, 0.0, f.get("entry_id", ""), f"Quote {quote}: EUR-Wert fehlt"))
            continue
        out.append(Tx(ts, "BUY" if f["side"] == "BUY" else "SELL", base, qty, value, fee, f.get("entry_id", ""), "Advanced Trade"))
    return out
