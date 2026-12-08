"""Lädt historische 4h-Kerzen für das Handelsuniversum und prüft die Datenqualität.

Aufruf: python -m scripts.fetch_history [--start 2020-01-01]
"""
from __future__ import annotations

import argparse
import json
import time

import pandas as pd

from cbpm.config import UNIVERSE
from cbpm.data import quality, store
from cbpm.data.coinbase_public import GRANULARITY_SECONDS, PublicClient


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2020-01-01")
    ap.add_argument("--granularity", default="FOUR_HOUR")
    ap.add_argument("--products", nargs="*", default=UNIVERSE)
    a = ap.parse_args()
    cli = PublicClient()
    start = int(pd.Timestamp(a.start, tz="UTC").timestamp())
    step = GRANULARITY_SECONDS[a.granularity]
    end = (int(time.time()) // step) * step  # nur abgeschlossene Kerzen
    reports = []
    for pid in a.products:
        t0 = time.time()
        df = cli.candles(pid, a.granularity, start, end)
        store.save(df, pid, a.granularity)
        rep = quality.check(df, pid, step)
        reports.append(rep.to_dict())
        print(f"{pid}: {len(df)} Kerzen {rep.first[:10]}..{rep.last[:10]} fehlend={rep.missing_pct}% ok={rep.ok} ({time.time()-t0:.0f}s)", flush=True)
    out = store.DATA_DIR / "quality_report.json"
    out.write_text(json.dumps(reports, indent=2, ensure_ascii=False))
    print("Bericht:", out)


if __name__ == "__main__":
    main()
