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
               "staking_transfer", "unstaking_transfer", "transfer", "fiat_deposit", "fiat_withdrawal", "request",
               "retail_eth2_deprecation"}  # ETH2→ETH-Umstellung: nach Alias ETH2=ETH ein reiner Umbuchungsvorgang
V2_SEND_LIKE = {"send", "tx"}  # On-Chain-Ein-/Ausgänge (tx = Altformat)
V2_MIGRATION = {"asset_migration"}  # Token-Umstellung 1:1 (z. B. MATIC→POL): Lots inkl. Haltefrist werden übertragen
ASSET_ALIAS = {"ETH2": "ETH"}  # gestaktes ETH2 ist wirtschaftlich ETH (Coinbase hat ETH2 in ETH zurückgeführt)


def _is_reward(t: dict) -> bool:
    """Eingänge von Coinbase selbst (Coinbase Earn/Lernprämien, Kampagnen) sind Einkünfte, kein Kauf unbekannter Herkunft."""
    d = t.get("details") or {}
    frm = t.get("from") or {}
    text = " ".join(str(x) for x in (t.get("description"), d.get("title"), d.get("subtitle"), d.get("header"), frm.get("name"))).lower()
    return any(k in text for k in ("coinbase earn", "earn", "reward", "prämie", "belohnung"))


def v2_to_tx(t: dict, unknown: Counter | None = None) -> Tx | None:
    """Wandelt eine v2-Transaktion in ein Tx-Objekt; None für interne/Fiat-Vorgänge. Unbekannte Typen werden gezählt."""
    typ = t.get("type", "")
    amt = float(t["amount"]["amount"])
    asset = ASSET_ALIAS.get(t["amount"]["currency"], t["amount"]["currency"])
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
    elif typ in V2_SEND_LIKE:
        if amt > 0 and _is_reward(t):
            return Tx(ts, "STAKING_REWARD", asset, abs(amt), eur, 0.0, t.get("id", ""), "reward")
        kind = "RECEIVE" if amt > 0 else "SEND"
    elif typ in V2_MIGRATION:
        kind = "MIGRATE_IN" if amt > 0 else "MIGRATE_OUT"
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
    seen: set[str] = set()
    for acc in v2acc:
        for t in cli.v2_transactions(acc["id"]):
            tid = t.get("id")
            if tid and tid in seen:  # doppelte Lieferung durch Paginierung/Konten nicht doppelt zählen
                continue
            seen.add(tid)
            tx = v2_to_tx(t, unknown)
            if tx:
                txs.append(tx)
    for typ, n in unknown.most_common():
        warnings.append(f"{n}× unbekannter Transaktionstyp '{typ}' nicht berücksichtigt – bitte prüfen (ggf. CSV-Import)")
    if any(tx.eur_value is None for tx in txs):
        warnings.append(f"{sum(tx.eur_value is None for tx in txs)} Transaktionen ohne EUR-Wert (andere Kontowährung) – Anschaffungskosten dort unbekannt")
    warnings.append("Hinweis: v2-Käufe enthalten die Gebühr nicht separat; Anschaffungskosten dadurch eher zu niedrig, Gewinne eher zu hoch ausgewiesen (steuerlich vorsichtig) – für die Steuererklärung mit CSV-Bericht abgleichen")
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
    # Bewertung: EUR-Paar bevorzugt, sonst USDC/USD-Paar × USDC-EUR-Kurs (als "über USD bewertet" markiert)
    all_products = {p["product_id"]: p for p in pub._get("/market/products", {"product_type": "SPOT"})["products"]
                    if not p.get("trading_disabled")}
    usdc_eur = float(all_products["USDC-EUR"]["price"]) if "USDC-EUR" in all_products else None
    prices, vol24, daily, priced_via = {}, {}, {}, {}
    now = int(pd.Timestamp.now(tz="UTC").timestamp()) // 86400 * 86400
    for asset in list(balances) + ["BTC"]:
        pid = f"{asset}-EUR"
        if pid in all_products and float(all_products[pid].get("price") or 0) > 0:
            prices[asset] = float(all_products[pid]["price"])
            vol24[pid] = float(all_products[pid].get("approximate_quote_24h_volume") or 0)
            daily[pid] = pub.candles(pid, "ONE_DAY", now - 86400 * 400, now)
            continue
        for q in ("USDC", "USD"):
            alt = f"{asset}-{q}"
            if alt in all_products and usdc_eur and float(all_products[alt].get("price") or 0) > 0:
                prices[asset] = float(all_products[alt]["price"]) * usdc_eur
                priced_via[asset] = alt
                break
    for a, alt in priced_via.items():
        warnings.append(f"{a}: kein EUR-Markt – Wert über {alt} × USDC-EUR ({usdc_eur}) geschätzt; Verkauf nur über USDC möglich (Tausch = steuerliche Veräußerung)")
    unpriced = [a for a in balances if a not in prices and a != "EUR"]
    if unpriced:
        warnings.append(f"Nicht bewertbar (kein Markt auf Coinbase): {', '.join(unpriced)} – im Gesamtwert nicht enthalten")
    ledger.warnings = warnings + [w for w in ledger.warnings if w not in warnings]
    res = analyze(balances, ledger if txs else None, prices, daily, vol24)
    res["fee_tier"] = fee_info
    res["capital_policy"] = {"new_capital_allowed": False, "funding": "self_financed",
                             "text": "Kein neues Kapital: nach Freigabe nur Tausch, Käufe nur aus eigenen Verkaufserlösen. "
                                     "Jeder Tausch ist steuerlich eine Veräußerung; für den neuen Coin beginnt die Haltefrist neu."}
    res["priced_via"] = priced_via
    res["unpriced"] = unpriced
    db = Store()
    db.put("portfolio_analysis", res)
    db.put("tax_export", ledger.export_rows())
    t = res.get("tax") or {}
    print("\n=== ÜBERSICHT ===")
    print(f"Gesamtwert (bewertbar): {res['total_value_eur']:.2f} €")
    print("Kapitalregel: kein neues Kapital – nach Freigabe nur Tausch (Käufe nur aus eigenen Verkaufserlösen)")
    if fee_info:
        print(f"Gebührenstufe: Maker {fee_info.get('maker_fee_rate')} · Taker {fee_info.get('taker_fee_rate')}"
              f" · Stufe {fee_info.get('pricing_tier', '?')}")
    if t:
        print(f"Steuer {t['year']}: §23-Gewinn {t['net_gain_23_eur']} € (Freigrenze {t['freigrenze_23']:.0f} €) · Staking {t['staking_income_eur']} €")
    print("\n=== BESTÄNDE ===")
    for h in res["holdings"]:
        val = "nicht bewertbar" if h["value_eur"] is None else f"{h['value_eur']:.2f} €"
        print(f"{h['asset']:10s} {val:>16s}  {h['klass_label']:26s} | " + " · ".join(h["reasons"][:4]))
    print(f"\n=== WARNUNGEN ({len(res['warnings'])}) ===")
    for w in res["warnings"]:
        print("- " + w)


if __name__ == "__main__":
    main()
