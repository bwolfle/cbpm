"""Lokale Ablage von Kerzen als Parquet/CSV (ressourcenschonend, reproduzierbar)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def path_for(product_id: str, granularity: str, data_dir: Path = DATA_DIR) -> Path:
    return data_dir / "candles" / f"{product_id}_{granularity}.csv.gz"


def save(df: pd.DataFrame, product_id: str, granularity: str, data_dir: Path = DATA_DIR) -> Path:
    p = path_for(product_id, granularity, data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(p, compression="gzip")
    return p


def load(product_id: str, granularity: str, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    p = path_for(product_id, granularity, data_dir)
    df = pd.read_csv(p, index_col="ts", parse_dates=["ts"])
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    return df.astype(float)
