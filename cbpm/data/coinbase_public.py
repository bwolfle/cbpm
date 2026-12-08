"""Öffentliche Coinbase-Advanced-Marktdaten (keine Authentifizierung nötig).

Endpunkt: GET /api/v3/brokerage/market/products/{product_id}/candles
Limit: max. 350 Kerzen pro Anfrage, öffentliche Endpunkte ~10 req/s pro IP, 1 s Cache.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import pandas as pd
import requests

BASE = "https://api.coinbase.com/api/v3/brokerage"
GRANULARITY_SECONDS = {
    "FIFTEEN_MINUTE": 900,
    "ONE_HOUR": 3600,
    "FOUR_HOUR": 14400,
    "ONE_DAY": 86400,
}
MAX_CANDLES = 350


@dataclass
class PublicClient:
    timeout: float = 15.0
    min_interval: float = 0.2  # bewusst unter dem Rate Limit bleiben
    max_retries: int = 4
    _last: float = 0.0

    def _get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(self.max_retries):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                r = requests.get(BASE + path, params=params, timeout=self.timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    raise requests.HTTPError(f"HTTP {r.status_code}")
                r.raise_for_status()
                return r.json()
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError):
                if attempt == self.max_retries - 1:
                    raise
                time.sleep(2 ** attempt)
        raise RuntimeError("unreachable")

    def products(self, quote: str = "EUR") -> list[dict]:
        d = self._get("/market/products", {"product_type": "SPOT"})
        return [p for p in d["products"] if p["quote_currency_id"] == quote]

    def product(self, product_id: str) -> dict:
        return self._get(f"/market/products/{product_id}")

    def best_bid_ask(self, product_id: str) -> dict:
        return self._get(f"/market/product_book", {"product_id": product_id, "limit": 50})

    def candles(self, product_id: str, granularity: str, start: int, end: int) -> pd.DataFrame:
        """Lädt Kerzen im Intervall [start, end) in Blöcken à 350 Stück."""
        step = GRANULARITY_SECONDS[granularity]
        rows: list[dict] = []
        t = start
        while t < end:
            t_end = min(t + step * MAX_CANDLES, end)
            d = self._get(
                f"/market/products/{product_id}/candles",
                {"granularity": granularity, "start": t, "end": t_end - 1, "limit": MAX_CANDLES},
            )
            rows.extend(d.get("candles", []))
            t = t_end
        return candles_to_frame(rows)


def candles_to_frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["start"].astype(int), unit="s", utc=True)
    df = df.drop(columns=["start"]).set_index("ts").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df[["open", "high", "low", "close", "volume"]].astype(float)
