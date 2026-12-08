"""Portfolioanalyse des bestehenden Coinbase-Portfolios (READ-ONLY).

Quellen (eine davon):
  a) Read-only-API-Schlüssel in COINBASE_API_KEY_NAME / COINBASE_API_PRIVATE_KEY (bzw. *_FILE)
  b) Coinbase-Transaktionsbericht als CSV:  --csv pfad/zum/report.csv  (+ optional --balances balances.json)
Ergebnis wird in der Datenbank gespeichert und im Dashboard (Tab Portfolio/Steuern) angezeigt.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from cbpm.data.coinbase_public import PublicClient
from cbpm.portfolio.analysis import analyze
from cbpm.portfolio.importer import from_v3_fills, parse_coinbase_csv
from cbpm.portfolio.tax import Ledger, Tx
from cbpm.store import Store


def v2_to_tx(t: dict) -> Tx | None:
    kind = {"buy": "BUY", "advanced_trade_fill": None, "sell": "SELL", "staking_reward": "STAKING_REWARD", "inflation_reward": "STAKING_REWARD",
            "send": None, "trade": None}.get(t.get("type"), None)
    amt = float(t["amount"]["amount"])
    asset = t["amount"]["currency"]
    native = t.get("native_amount", {})
    eur = abs(float(native["amount"])) if native.get("currency") == "EUR" else None
    ts = pd.Timestamp(t["created_at"])
    if t.get("type") == "send":
        kind = "RECEIVE" if amt > 0 else "SEND"
    elif t.get("type") == "trade":  # Convert: Vorzeichen bestimmt Richtung
        kind = "BUY" if amt > 0 else "SELL"
    elif t.get("type") == "advanced_trade_fill":
        kind = "BUY" if amt > 0 else "SELL"
    if kind is None:
        return None
    return Tx(ts, kind, asset, abs(amt), eur, 0.0, t.get("id", ""), t.get("type", ""))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    ap.add_argument("--balances", help="JSON {asset: {qty, staked}} – nur bei CSV-Modus ohne API")
    a = ap.parse_args()
    pub = PublicClient()
    balances: dict = {}
    txs: list[Tx] = []
    warnings: list[str] = []
    fee_info = None
    if a.csv:
        txs, warnings = parse_coinbase_csv(Path(a.csv).read_text(encoding="utf-8-sig"))
        if a.balances:
            balances = json.loads(Path(a.balances).read_text())
    else:
        from cbpm.broker.auth import CdpKey
        from cbpm.broker.readonly import ReadOnlyClient
        cli = ReadOnlyClient(CdpKey.from_env())
        perms = cli.verify_permissions()
        print(f"Schlüsselrechte OK: view={perms.can_view} trade={perms.can_trade} transfer={perms.can_transfer} portfolio={perms.portfolio_type}")
        for acc in cli.accounts():
            cur = acc["currency"]
            qty = float(acc["available_balance"]["value"]) + float((acc.get("hold") or {}).get("value", 0))
            if qty > 0:
                balances.setdefault(cur, {"qty": 0.0, "staked": 0.0})["qty"] += qty
        fee_info = cli.transaction_summary().get("fee_tier")
        for acc in cli.v2_accounts():
            for t in cli.v2_transactions(acc["id"]):
                tx = v2_to_tx(t)
                if tx:
                    txs.append(tx)
    ledger = Ledger().process(txs)
    ledger.warnings = warnings + ledger.warnings
    products = {p["product_id"]: p for p in pub.products("EUR")}
    prices, vol24, daily = {}, {}, {}
    now = int(pd.Timestamp.now(tz="UTC").timestamp()) // 86400 * 86400
    for asset in list(balances) + ["BTC"]:
        pid = f"{asset}-EUR"
        if pid in products:
            prices[asset] = float(products[pid]["price"])
            vol24[pid] = float(products[pid].get("approximate_quote_24h_volume") or 0)
            daily[pid] = pub.candles(pid, "ONE_DAY", now - 86400 * 400, now)
    res = analyze(balances, ledger if txs else None, prices, daily, vol24)
    res["fee_tier"] = fee_info
    db = Store()
    db.put("portfolio_analysis", res)
    db.put("tax_export", ledger.export_rows())
    print(json.dumps({k: res[k] for k in ("total_value_eur", "tax")}, indent=1, default=str, ensure_ascii=False))
    for h in res["holdings"]:
        print(f"{h['asset']:6s} {h['value_eur'] or 0:10.2f} €  {h['klass_label']:28s} | " + " · ".join(h["reasons"][:3]))


if __name__ == "__main__":
    main()
