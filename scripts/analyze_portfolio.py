"""Portfolioanalyse des bestehenden Coinbase-Portfolios (READ-ONLY).

Quellen (eine davon):
  a) Read-only-API-Schlüssel in COINBASE_API_KEY_NAME / COINBASE_API_PRIVATE_KEY (bzw. *_FILE)
  b) Coinbase-Transaktionsbericht als CSV:  --csv pfad/zum/report.csv  (+ optional --balances balances.json)
Ergebnis wird in der Datenbank gespeichert und im Dashboard (Tab Portfolio/Steuern) angezeigt.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import pandas as pd

from cbpm.data.coinbase_public import PublicClient
from cbpm.portfolio.analysis import analyze
from cbpm.portfolio.importer import from_v3_fills, parse_coinbase_csv
from cbpm.portfolio.tax import Ledger, Tx
from cbpm.store import Store


# Zuordnung der Coinbase-v2-Transaktionstypen (Vorzeichen von amount bestimmt Zu-/Abgang)
V2_SIGNED_TRADE = {"trade", "advanced_trade_fill", "retail_simple_dust"}  # Tausch/Fill/Dust: + = Kauf, - = Verkauf
V2_INCOME = {"staking_reward", "inflation_reward", "interest", "earn_payout", "incentives_rewards_payout", "reward"}
V2_INTERNAL = {"exchange_deposit", "exchange_withdrawal", "pro_deposit", "pro_withdrawal", "vault_withdrawal", "vault_deposit",
               "staking_transfer", "unstaking_transfer", "transfer", "fiat_deposit", "fiat_withdrawal", "request"}


def v2_to_tx(t: dict, unknown: Counter | None = None) -> Tx | None:
    """Wandelt eine v2-Transaktion in ein Tx-Objekt; None für interne/Fiat-Vorgänge. Unbekannte Typen werden gezählt."""
    typ = t.get("type", "")
    amt = float(t["amount"]["amount"])
    asset = t["amount"]["currency"]
    if amt == 0 or asset == "EUR" or typ in V2_INTERNAL:
        return None
    native = t.get("native_amount") or {}
    eur = abs(float(native["amount"])) if native.get("currency") == "EUR" else None
    ts = pd.Timestamp(t["created_at"])
    if typ == "buy" or (typ in V2_SIGNED_TRADE and amt > 0):
        kind = "BUY"
    elif typ == "sell" or (typ in V2_SIGNED_TRADE and amt < 0):
        kind = "SELL"
    elif typ in V2_INCOME:
        kind = "STAKING_REWARD"
    elif typ == "send":
        kind = "RECEIVE" if amt > 0 else "SEND"
    else:
        if unknown is not None:
            unknown[typ] += 1
        return None
    return Tx(ts, kind, asset, abs(amt), eur, 0.0, t.get("id", ""), typ)


def collect_from_api(cli) -> tuple[dict, list[Tx], list[str], dict | None]:
    """Liest Salden (v3), Gebührenstufe (v3) und vollständige Historie (v2). Nur GET-Aufrufe."""
    perms = cli.verify_permissions()
    print(f"Schlüsselrechte OK: view={perms.can_view} trade={perms.can_trade} transfer={perms.can_transfer} portfolio={perms.portfolio_type}", flush=True)
    balances: dict = {}
    for acc in cli.accounts():
        cur = acc["currency"]
        qty = float(acc["available_balance"]["value"]) + float((acc.get("hold") or {}).get("value", 0))
        if qty > 0:
            balances.setdefault(cur, {"qty": 0.0, "staked": 0.0})["qty"] += qty
    try:
        fee_info = cli.transaction_summary().get("fee_tier")
    except Exception as e:  # nicht kritisch
        fee_info = {"fehler": str(e)[:200]}
    txs: list[Tx] = []
    unknown: Counter = Counter()
    warnings: list[str] = []
    v2acc = cli.v2_accounts()
    print(f"{len(v2acc)} Konten, lade Historie …", flush=True)
    for acc in v2acc:
        for t in cli.v2_transactions(acc["id"]):
            tx = v2_to_tx(t, unknown)
            if tx:
                txs.append(tx)
    for typ, n in unknown.most_common():
        warnings.append(f"{n}× unbekannter Transaktionstyp '{typ}' nicht berücksichtigt – bitte prüfen (ggf. CSV-Import)")
    if any(tx.eur_value is None for tx in txs):
        warnings.append(f"{sum(tx.eur_value is None for tx in txs)} Transaktionen ohne EUR-Wert (andere Kontowährung) – Anschaffungskosten dort unbekannt")
    warnings.append("Hinweis: v2-Käufe enthalten die Gebühr nicht separat; Anschaffungskosten ggf. leicht zu niedrig (konservativ für Verlust, nicht für Gewinn) – mit CSV-Bericht abgleichen")
    print(f"{len(txs)} steuerlich relevante Transaktionen gelesen", flush=True)
    return balances, txs, warnings, fee_info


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
        balances, txs, warnings, fee_info = collect_from_api(cli)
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
