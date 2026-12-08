"""Datenqualitätsprüfung für OHLCV-Reihen."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import pandas as pd


@dataclass
class QualityReport:
    product_id: str
    bars: int
    first: str
    last: str
    expected_bars: int
    missing_bars: int
    missing_pct: float
    max_gap_bars: int
    duplicates: int
    ohlc_violations: int
    nonpositive_prices: int
    zero_volume_bars: int
    extreme_moves: int  # |Rendite| > Schwelle innerhalb einer Kerze
    ok: bool
    notes: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def check(df: pd.DataFrame, product_id: str, bar_seconds: int, extreme_threshold: float = 0.25) -> QualityReport:
    notes: list[str] = []
    if df.empty:
        return QualityReport(product_id, 0, "", "", 0, 0, 100.0, 0, 0, 0, 0, 0, 0, False, ["keine Daten"])
    idx = df.index
    freq = pd.Timedelta(seconds=bar_seconds)
    expected = int((idx[-1] - idx[0]) / freq) + 1
    dups = int(idx.duplicated().sum())
    gaps = (idx.to_series().diff() / freq).fillna(1)
    max_gap = int(gaps.max()) - 1 if len(gaps) else 0
    missing = max(expected - (len(df) - dups), 0)
    ohlc_bad = int(((df.high < df[["open", "close"]].max(axis=1)) | (df.low > df[["open", "close"]].min(axis=1)) | (df.high < df.low)).sum())
    nonpos = int((df[["open", "high", "low", "close"]] <= 0).any(axis=1).sum())
    zero_vol = int((df.volume <= 0).sum())
    rets = df.close.pct_change().abs()
    extreme = int((rets > extreme_threshold).sum())
    missing_pct = 100.0 * missing / expected if expected else 0.0
    ok = ohlc_bad == 0 and nonpos == 0 and dups == 0 and missing_pct < 2.0
    if missing_pct >= 2.0:
        notes.append(f"{missing_pct:.1f}% fehlende Kerzen – Coinbase liefert keine Kerze ohne Umsatz; Liquidität prüfen")
    if max_gap > 6:
        notes.append(f"größte Lücke {max_gap} Kerzen")
    if extreme:
        notes.append(f"{extreme} Kerzen mit >{extreme_threshold:.0%} Bewegung – manuell prüfen")
    return QualityReport(product_id, len(df), str(idx[0]), str(idx[-1]), expected, missing, round(missing_pct, 3),
                         max_gap, dups, ohlc_bad, nonpos, zero_vol, extreme, ok, notes)


def fill_gaps(df: pd.DataFrame, bar_seconds: int) -> pd.DataFrame:
    """Lücken (Kerzen ohne Umsatz) mit flacher Kerze auf Vorschlusskurs und Volumen 0 auffüllen.
    Nutzt nur Vergangenheitswerte (kein Look-ahead)."""
    full = pd.date_range(df.index[0], df.index[-1], freq=pd.Timedelta(seconds=bar_seconds), tz="UTC")
    out = df.reindex(full)
    c = out.close.ffill()
    for col in ("open", "high", "low"):
        out[col] = out[col].fillna(c)
    out["close"] = c
    out["volume"] = out.volume.fillna(0.0)
    out.index.name = "ts"
    return out
