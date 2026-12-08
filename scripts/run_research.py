"""Forschungslauf. Gebühren: --maker/--taker explizit, sonst Gebührenstufe aus der Portfolioanalyse (DB), sonst Standard."""
import argparse
from pathlib import Path

from cbpm.config import CostModel, costs_from_fee_tier
from cbpm.research import run_all

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--maker", type=float)
    ap.add_argument("--taker", type=float)
    a = ap.parse_args()
    if a.maker is not None and a.taker is not None:
        costs = costs_from_fee_tier({"maker_fee_rate": a.maker, "taker_fee_rate": a.taker}, CostModel())
    else:
        try:
            from cbpm.store import Store
            costs = costs_from_fee_tier((Store().get("portfolio_analysis") or {}).get("fee_tier"))
        except Exception:
            costs = CostModel()
    print(f"Kosten: Maker {costs.maker_fee} · Taker {costs.taker_fee} · Slippage {costs.slippage}", flush=True)
    rep = run_all(Path(__file__).resolve().parents[1] / "reports", costs=costs)
    print("Champion:", rep["champion"])
