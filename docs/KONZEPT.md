# Coinbase Portfolio Manager – Konzept, Befunde und Plan

Stand: 08.12.2026 · Version 0.1.0 · Phase: **Forschung + Paper Trading (kein Echtgeld, keine Order-Funktion im Code)**

---

## 1. Kritische Bewertung des Gesamtkonzepts (Sicht quantitativer Trader)

Das Konzept ist in Struktur und Sicherheitsdenken gut: Risk Engine vor jeder Order, Champion-Challenger,
Cash als Benchmark, Freigabestufen, keine LLM-Abhängigkeit im Handelsbetrieb. Die **ökonomischen Annahmen**
halten einem Test aber nur teilweise stand. Die wichtigsten Punkte, jeweils durch eigene Backtests belegt
(Abschnitt 4):

| # | Schwachstelle | Befund / Beleg | Konsequenz |
|---|---------------|----------------|------------|
| 1 | **Gebühren vs. Kapital** | Round-Trip kostet 0,8–1,3 % (Taker 0,60 % + Slippage je Seite). Bei 4h-Swing-Trades ist die durchschnittliche Bewegung kleiner. Ohne Kosten hat Bot A einen Profit Factor von 1,5; mit Kosten liegt er bei 0,44. | Kurzfristiges Trading (15 min/1 h/4 h) ist bei Retail-Gebühren strukturell unprofitabel. Fokus auf **Tageskerzen, wenige Trades, große Bewegungen**. |
| 2 | **SL 2 % / TP 5 %** | Nach Kosten effektiv ca. −3,2 % / +3,8 %. Ein 4h-ATR von 1,5–2 % löst den Stop durch reines Rauschen aus; Trefferquote 30–38 %. | Stops müssen volatilitätsbasiert sein (ATR), ohne fixes Take-Profit. Siehe Bot H. |
| 3 | **1 % Risiko pro Trade × breite Stops** | Ein sinnvoller Tages-Stop (3 × ATR ≈ 10–15 %) ergibt nur ca. 7 % Positionsgröße. Die Rendite bleibt dann bei ≈ 1–2 % p. a., also 1–2 € pro Jahr auf 100 €. | Der **Risikobudget-Regler** ist die eigentliche Renditestellschraube. Das ist Ihre Entscheidung, keine technische. |
| 4 | **„Regelmäßige realisierte Gewinne“** | Robuste Krypto-Strategien (Trendfolge) haben 25–40 % Trefferquote und wenige, große Gewinner. Regelmäßigkeit und positive Erwartung widersprechen sich hier. | Zielgröße umstellen auf risikobereinigte Rendite über ≥ 12 Monate. |
| 5 | **Statistische Aussagekraft** | Eine Tagesstrategie macht ≈ 0,6–1,7 Trades pro Monat. In 8 Wochen Paper Trading entstehen also nur 1–4 Trades, und darüber ist keine P&L-Aussage möglich. | Paper Trading prüft primär **Ausführungstreue** (Spreads, Fills, Technik). Die P&L-Beurteilung braucht ≥ 30 Trades, voraussichtlich 12+ Monate. |
| 6 | **Multiple Testing / Overfitting** | 9 Bots × Parametergitter = viele Hypothesen. Zufallstreffer werden wahrscheinlich. | Kriterien wurden **vor** dem ersten Test festgelegt und committet (`docs/FREIGABEKRITERIEN.md`). Bewertet wird nur Out-of-Sample (Walk-Forward). Die Ergebnisse habe ich nicht nachträglich „schöngetunt“. |
| 7 | **Liquidität der EUR-Märkte** | Außer BTC, ETH, SOL und XRP sind die EUR-Paare dünn. LTC/LINK haben nur 2–4 Tsd. € Orderbuchtiefe in ±0,5 %. | Das Universum ist faktisch klein. USDC-Paare wären liquider, bringen aber EUR/USD-Risiko und mehr Steuerkomplexität (Tausch = Veräußerung). |
| 8 | **Survivorship Bias** | Das Universum besteht aus *heute* liquiden Coins; XRP war 2021–2023 auf Coinbase nicht handelbar. | Lücken werden als „nicht handelbar“ modelliert und nicht aufgefüllt. Restbias ist dokumentiert. |
| 9 | **Steuern** | Steuerfreie Bestände (> 1 Jahr) werden durch Verkauf und Rückkauf steuerpflichtig, weil die Haltefrist neu beginnt. Die 1.000-€-Freigrenze ist eine **Frei*grenze***: Wird sie um 1 € überschritten, ist der gesamte Gewinn steuerpflichtig. | Das Bestandsportfolio nur mit Steuer-Vorabprüfung anfassen (implementiert: `Ledger.simulate_sale`). |
| 10 | **Steuerreform 2027 (offen)** | Ein BMF-Referentenentwurf sieht 25 % Abgeltungsteuer für ab 01.01.2027 angeschaffte Kryptowerte vor. Der Grünen-Entwurf wurde am 08.10.2026 im Bundestag abgelehnt; der Regierungsentwurf ist noch nicht beschlossen. | Käufe ab 2027 könnten die Haltefrist-Option verlieren. Bestände von vor 2027 sollen laut Entwurf altes Recht behalten. Das stärkt das Argument, **steuerfreie Altbestände nicht unnötig umzuschichten**. |
| 11 | **Trennung der Bestände** | Laufen Bot und Altbestand im selben Konto, verbraucht FIFO beim Bot-Verkauf die *ältesten* Lots (Ihre Altbestände). | Empfehlung: **eigenes Coinbase-Portfolio für den Bot** mit darauf beschränktem API-Schlüssel. Die technische Trennung ist dann erzwungen. Ob Unterportfolios steuerlich eigene „Wallets“ sind, ist offen und mit dem Steuerberater zu klären. |
| 12 | **Größter Hebel liegt beim Bestand** | 1.000 € Bestand gegenüber 100 € Bot-Kapital. Buy & Hold BTC/ETH lag im OOS-Zeitraum bei −43 % (max. DD 69 %), die Regime-Allokation bei +2,4 % (DD 7,5 %). | Der wirtschaftlich relevanteste Baustein ist ein **Regime-Overlay für den Bestand** (Risiko in Bärenphasen reduzieren). Das erfolgt nur über Empfehlungen und nur mit Freigabe. |

**Erwartungsmanagement:** Mit 100 € und vernünftigem Risiko sind realistisch einige Euro pro Jahr zu
erwarten, nicht einige Euro pro Woche. Das System ist wertvoll als **Risikokontrolle, Disziplin und
Entscheidungshilfe für den 1.000-€-Bestand**, nicht als Einkommensquelle.

## 2. Coinbase Advanced Trade API – Möglichkeiten und Einschränkungen (recherchiert 12/2026)

| Thema | Stand | Quelle / Verifikation |
|-------|-------|-----------------------|
| Authentifizierung | CDP API Keys, pro Request ein JWT (2 min gültig). Header `kid` + `nonce`, Payload `sub`, `iss="cdp"`, `nbf`, `exp`, `uri="GET api.coinbase.com/…"`. ECDSA (ES256), Ed25519 wird ebenfalls unterstützt (vor Live prüfen). | docs.cdp.coinbase.com, implementiert in `cbpm/broker/auth.py`, Unit-Test der JWT-Struktur |
| Öffentliche Marktdaten | `/api/v3/brokerage/market/…` **ohne Auth**, 1 s Cache, max. 350 Kerzen/Request; Granularitäten 1m … 1D inkl. **FOUR_HOUR** | **Live getestet** (BTC-EUR 15.200 4h-Kerzen seit 2020) |
| Orderbuch | `/market/product_book` öffentlich, liefert `spread_bps` | **Live getestet** (BTC-EUR ≈ 3–5 bp) |
| Rate Limits | REST privat ≈ 30 req/s, öffentlich ≈ 10 req/s pro IP (Sekundärquellen; offizielles Changelog nennt 20 req/s). WebSocket: 750 Verbindungen/s/IP, 8 unauth. Nachrichten/s | Client drosselt auf 5 req/s |
| Schlüsselrechte prüfbar | `GET /api/v3/brokerage/key_permissions` → `can_view`, `can_trade`, `can_transfer`, `portfolio_uuid` | Der Client **verweigert den Start** bei `can_transfer` und in der Read-only-Phase auch bei `can_trade` |
| Gebühren | Maker/Taker, Stufe stündlich aus 30-Tage-Volumen. Help Center: < 10 k$ → 0,40 % / 0,60 %. Sekundärquellen: seit 16.09.2026 EU-Einstieg 0,25 % / 0,50 %. **Widersprüchlich** | Konservativ 0,40/0,60 modelliert. Der echte Satz kommt nach Schlüsselerstellung aus `GET /transaction_summary` |
| Mindestorder | `quote_min_size` = 1 € bei allen EUR-Paaren; `base_increment` je Produkt | Live aus Produkt-API |
| Ordertypen | Market IOC, Limit GTC/GTD/FOK (inkl. post-only), Stop-Limit, Bracket (TP/SL) | Vor Live-Phase gegen aktuelle Doku verifizieren |
| Portfolios | Unterportfolios; API-Schlüssel können auf ein Portfolio beschränkt werden | Basis für die technische Trennung Bot/Bestand |
| Historie | v3 `orders/historical/fills` (Advanced) + v2 `accounts/{id}/transactions` (App-Käufe, Staking, Converts, Sends) | Beide implementiert, CSV-Import als Fallback |
| Einschränkungen | Stop-Orders sind **keine garantierte Verlustgrenze** (Gaps; Stop-Limit kann unausgeführt bleiben). Keine Kerze ohne Umsatz → Lücken in dünnen Märkten | Backtest füllt Gaps zum schlechteren Eröffnungskurs |

## 3. Systemarchitektur

```
                 ┌──────────────── VPS (netcup, Debian 13, Coolify/Traefik) ────────────────┐
 iPhone/iPad/Mac │  Traefik (TLS, BasicAuth/IP-Allowlist o. VPN)                             │
 ─────HTTPS────► │     │                                                                     │
                 │  ┌──▼───────────┐   SQLite (Volume cbpm-data)   ┌───────────────────────┐ │
                 │  │ api          │◄────────── kv/events/spreads ─┤ worker (Paper-Loop)   │ │
                 │  │ FastAPI +    │                               │ alle 15 min:          │ │
                 │  │ Dashboard    │  reports/research_latest.json │ Kerzen-Update →       │ │
                 │  │ (Token-Auth) │◄──────────────────────────────┤ Spreads → Engine →    │ │
                 │  └──────────────┘                               │ Snapshot → Notify     │ │
                 │                                                 └─────────┬─────────────┘ │
                 └───────────────────────────────────────────────────────────┼───────────────┘
                                                                             │ HTTPS (nur GET)
                              api.coinbase.com  (öffentliche Marktdaten; später Read-only-Key)
```

Module (`cbpm/`):

| Modul | Aufgabe |
|-------|---------|
| `data/` | Öffentlicher Coinbase-Client (Pagination, Retry, Drosselung), Ablage, **Datenqualitätsprüfung** |
| `indicators.py`, `regime.py` | EMA/RSI/MACD/ADX/ATR/Bollinger/Donchian/Volumen, kausal; Marktphasen bull/bear/range/extreme/unclear auf Tagesbasis, erst nach Tagesschluss gültig |
| `strategies/` | Bots A–I. Strategien liefern nur Signale und kennen weder Kontostand noch Order-API |
| `risk.py` | **Zentrale Risk Engine**: Positionsgröße inkl. Kosten, Limits, Korrelation, Pausen, Not-Aus, Daten-/API-/Abgleichsschutz, doppelte Orders. Limits sind unveränderliche (frozen) Konfiguration |
| `backtest.py` | Ereignisgetriebene Multi-Asset-Engine; **identisch für Backtest und Paper** |
| `research.py` | Walk-Forward, Parameterstabilität, Stresstests, Phasenanalyse, automatische Kriterienprüfung, Champion-Wahl |
| `paper.py` | Forward-Test ab Startdatum, Spread-Messung, Benachrichtigung |
| `broker/` | JWT-Auth, **Read-only-Client** (ohne jede Order-/Transfermethode, per Test abgesichert) |
| `portfolio/` | Steuer-Ledger (FIFO, Haltefrist, Freigrenzen, Staking), CSV/API-Import, Klassifizierung, Berechtigungen pro Coin (Standard: eingefroren) |
| `api/` | FastAPI + mobiloptimiertes Dashboard (7 Bereiche, Not-Aus, Begründungen inkl. abgelehnter Trades) |

Ressourcen: ein Python-Prozess je Container; ein Paper-Zyklus dauert ca. 30–60 s pro 4h-Kerze. SQLite reicht aus;
PostgreSQL bringt hier keinen Mehrwert.

**Spätere Live-Execution (noch nicht gebaut, erst nach Freigabe):** separates Modul `broker/execution.py`
mit Limit-first-Orders (post-only), `client_order_id` für Idempotenz, Bracket-/Stop-Orders an der Börse
(Schutz auch bei Systemausfall) und Abgleich mit der Börse vor jedem Zyklus. Ein Abgleichsfehler
blockiert über `RiskState.reconciled` alle neuen Positionen.

## 4. Ergebnisse der ersten Testreihe (echte Coinbase-Daten 2020–12/2026)

Methode: 8 EUR-Märkte, 4h-Kerzen (Tageskerzen aggregiert). Walk-Forward mit 365 Tagen Training,
91 Tagen Test und Schritt 91 Tage; die Testfenster sind verkettet (**OOS 01.01.2022 – 08.12.2026**). Kosten:
**tatsächliche Gebührenstufe des Kontos (Intro): Taker 0,50 %, Maker 0,25 %**, Slippage 0,05 % je Seite
(per read-only-API am 08.12.2026 ermittelt; vorher pauschal 0,60/0,40 % – diese Annahme läuft jetzt als Stressszenario
„Standard 0,40/0,60“ mit). Startkapital je 100 €.

| Bot | TF | OOS netto | Max DD | Sharpe | Trades | PF | Gebühren | Kriterien |
|-----|----|-----------|--------|--------|--------|----|----------|-----------|
| F – Buy & Hold BTC/ETH | 4h | −42,3 % | 68,6 % | 0,08 | 0 | – | 0,00 € | – |
| G – Cash (EUR) | – | ±0,0 % | 0,0 % | – | 0 | – | 0,00 € | – |
| A – Trend Following | 4h | −8,8 % | 11,3 % | −0,65 | 61 | 0,63 | 12,12 € | 3/10 |
| B – Mean Reversion | 4h | −20,1 % | 20,9 % | −1,38 | 75 | 0,36 | 13,15 € | 2/10 |
| C – Breakout | 4h | −33,4 % | 34,1 % | −1,41 | 139 | 0,52 | 26,42 € | 2/10 |
| D – Adaptive Hybrid | 4h | −21,1 % | 22,3 % | −1,10 | 136 | 0,53 | 20,24 € | 2/10 |
| E – Grid Trading | 4h | −4,5 % | 4,7 % | −0,83 | 299 | 0,49 | 3,92 € | 3/10 |
| H – Daily Trend | 1D | +1,1 % | 6,9 % | 0,08 | 38 | 1,07 | 2,93 € | 6/10 |
| **I – Regime-Allokation BTC/ETH** | 1D | **+3,6 %** | **7,2 %** | 0,21 | 101 | 1,18 | 6,19 € | **8/10** |
| I* – wie I, 5 % Risiko/Trade (*nur Info*) | 1D | +24,0 % | 25,2 % | 0,35 | 94 | 1,24 | 31,30 € | 8/10 |
| I2 – I mit Hysterese (v0.2, *post-hoc*) | 1D | +6,8 % | 7,7 % | 0,33 | 48 | 1,38 | 3,11 € | 9/10 |
| I2M – I2 mit Maker-Einstieg (v0.2, *post-hoc*) | 1D | +7,7 % | 7,5 % | 0,37 | 48 | 1,44 | 2,35 € | 9/10 |
| H2M – H mit Maker-Einstieg (v0.2, *post-hoc*) | 1D | +1,8 % | 6,6 % | 0,12 | 38 | 1,12 | 2,15 € | 7/10 |

**Effekt des echten Tarifs:** Alle Strategien verbessern sich leicht (I2M +6,8 → +7,7 %), an der Rangfolge und am
Grundbefund ändert sich nichts: Die 4h-Strategien bleiben auch mit niedrigeren Gebühren klar negativ (Profit Factor
0,36–0,63) – die Gebühren waren nicht ihr einziges Problem, die Signale haben nach Kosten keinen Vorteil. I2/I2M
verfehlen weiterhin nur die Signifikanz (p = 0,19–0,22). Die Bewertung von I2/I2M erfolgt weiterhin nur auf
Forward-Daten ab 09.12.2026.

**v0.2-Nachtrag (08.12.2026):** Die vor der Implementierung registrierten Hypothesen (`docs/HYPOTHESEN_v0.2.md`)
verbessern Bot I deutlich. Die Hysterese halbiert die Trades (101 → 48) und hebt den Profit Factor von 1,12 auf
1,34. **Alle 9 Nachbarparameter** (EMA 80/100/120 × Band 1/2/3 %) sind über 2021–2026 positiv (+15 bis +22 %), und auch
bei doppelten Gebühren bleibt das Ergebnis bei +11 %. Einziges verfehltes Kriterium: Signifikanz (p = 0,21–0,24;
Bonferroni-korrigiert nicht signifikant). Da die Varianten nach Sichtung der v0.1-Ergebnisse entworfen wurden,
zählt dieser Test **nicht** für die Freigabe. Bewertet werden I2/I2M ausschließlich auf Forward-Daten ab 09.12.2026.

**Champion laut vorab festgelegten Regeln: Cash.** Keine Strategie erfüllt alle Kriterien.
Bot I scheitert an Profit Factor (1,18 < 1,2) und Signifikanz (p = 0,32). Weitere Befunde:

* Die 4h-Strategien A–E verlieren nach Kosten in jeder Konfiguration, auch mit dem EU-Tarif 0,25/0,50.
  Vor Kosten haben A und C einen kleinen Vorteil. Der Engpass sind also die Kosten, nicht die Signale.
* Der Gebührentarif ist eine Schlüsselgröße: I* erzielt +22 % mit 0,40/0,60, aber +51 % mit 0,25/0,50.
* Die Risk Engine greift sichtbar: Bei extremen oder bärischen Regimen handelt kein Bot (0 Trades in den
  Krisenfenstern LUNA und FTX).
* Aktuelle Lage (08.12.2026): BTC/ETH-Tagesregime **extreme**, alle Altcoins **bear**. Neue Positionen sind gesperrt.

Volle Details (Kriterienmatrix, Stresstests, Parameterwahl je Fenster, Trades): `reports/research_latest.json`
bzw. Dashboard → Strategien.

## 5. Konkrete Handelsstrategie für Ihr Kapital

1. **Jetzt:** kein Echtgeldhandel. Champion ist Cash. Paper Trading läuft für alle Bots parallel
   (A–I, Versionen 0.1.0).
2. **Leitkandidat:** Bot I2M (Regime-Allokation BTC/ETH auf Tagesbasis mit Hysterese und Maker-Einstieg; Basis: Bot I). Er hält BTC/ETH, solange das
   BTC-Tagesregime freundlich ist, sonst EUR. Positionsgrößen kommen aus der Risk Engine, Ausstieg
   bei Regimewechsel. Er handelt wenig, ist gebührenarm und reduziert Drawdowns stark.
3. **Challenger v0.2.0 (umgesetzt, im Paper Trading aktiv; Bewertung NUR auf Daten ab 09.12.2026):** I2 (Hysterese),
   I2M (I2 + Maker-Einstieg), H2M (Daily Trend + Maker-Einstieg). Volatilitäts-Targeting wurde verworfen: Unter der
   1-%-Risikoregel kann es Positionen nur verkleinern.
4. **Bestandsportfolio:** Analyse und Klassifizierung sind vorbereitet. Umschichtungen nur als Vorschlag,
   bevorzugt aus steuerfreien Lots, mit Prüfung der Freigrenze und der Reform 2027.
   **Kapitalregel (Vorgabe vom 08.12.2026):** Es kommt kein neues Kapital hinzu. Auch nach Freigabe ist nur
   **Tauschen** erlaubt: Jeder Kauf muss aus Erlösen eigener Verkäufe finanziert sein; EUR/USDC dienen nur als
   Zwischenschritt oder Parkposition (z. B. Regime-Overlay). Auch das künftige Bot-Kapital entsteht nur durch Tausch
   vorhandener Coins, nicht durch Einzahlung. Umgesetzt in `Permissions.may_buy` (Kauf ≤ verfügbare Erlöse),
   `Ledger.simulate_swap` (Steuerwirkung + neue Haltefrist) und der Risk-Engine-Prüfung `self_financed`.
   Folge: Jeder Tausch ist steuerlich eine Veräußerung. Ihre Bestände sind heute zu 96–100 % steuerfrei; nach einem
   Tausch läuft für den neuen Coin wieder ein Jahr Haltefrist. Tausch-Vorschläge müssen diesen Nachteil also
   klar übertreffen.
5. **Ihre Entscheidung, sobald Echtgeld ansteht:** das Risikobudget pro Trade. Bei 1 % ist das System sicher,
   aber renditeschwach. Höhere Werte steigern Rendite *und* Drawdown etwa proportional (siehe I*).

## 6. Priorisierter Entwicklungsplan

| Phase | Inhalt | Status |
|-------|--------|--------|
| 0 | Konzeptprüfung, API-Recherche, vorab registrierte Kriterien | ✅ erledigt |
| 1 | Datenpipeline + Qualitätsprüfung, Indikatoren, Regime, Risk Engine, Backtester, Bots A–I, Walk-Forward, Stresstests | ✅ erledigt (34 Tests grün) |
| 2 | Paper-Trading-Worker, Spread-Messung, SQLite, Dashboard, Not-Aus, Docker/Compose | ✅ Code fertig · ⏳ Deployment auf VPS (GitHub-Verbindung + Coolify-Schritte, siehe `docs/DEPLOYMENT.md`) · Docker-Build hier nicht prüfbar (Docker Hub 429) |
| 3 | Read-only-Schlüssel → Portfolioanalyse, Gebührenstufe, Steuer-Ledger mit echter Historie | ⏳ wartet auf Schlüssel oder CSV |
| 4 | v0.2-Challenger (vorab registriert), Stabilitätsgitter für feste Parameter, Bonferroni-Hinweis, monatlicher Walk-Forward mit Champion-*Vorschlag* | ✅ erledigt (37 Tests grün) |
| 5 | Tages-/Wochen-/Monatsberichte (Dashboard), Benachrichtigungskanal | ✅ Berichte · Kanal bewusst aus (keine Daten an Dritte), ntfy/Telegram vorbereitet |
| 6 | Execution-Modul (Limit/Bracket, Idempotenz, Abgleich), separates Bot-Portfolio, Trade-Key | 🔒 erst nach Erfüllung Stufe 2 + Ihrer Freigabe |
| 7 | Echtgeld mit 100 € | 🔒 nur nach ausdrücklicher Freigabe |

Getroffene Betriebsentscheidungen (risikoärmste Option): siehe `docs/DEPLOYMENT.md`. Dashboard nicht öffentlich,
Benachrichtigungen aus, Risiko 1 %/Trade, Freigrenzen-Warnung ab 80 %.

## 7. Erfolgskriterien

Siehe `docs/FREIGABEKRITERIEN.md` (Stufe 1 Backtest→Paper, Stufe 2 Paper→Echtgeld, Stufe 3 automatischer
Rückfall). Wirtschaftliches Ziel: über rollierende 12 Monate eine **höhere risikobereinigte Rendite als
Buy & Hold und Cash**, mit max. 10 % Drawdown des aktiven Kapitals.

## 8. Vorbereitung der Portfolioanalyse

Implementiert in `scripts/analyze_portfolio.py`:
1. Schlüssel prüfen (nur `can_view`), Salden aus v3 `accounts` (inkl. Hold), Gebührenstufe aus `transaction_summary`
2. Vollständige Historie aus v2-Transaktionen (Käufe, Verkäufe, Converts, Staking, Ein-/Ausgänge)
3. FIFO-Lots, Ø-Anschaffungskosten, realisierte/unrealisierte Gewinne, steuerfreie Menge, nächstes Steuerfrei-Datum
4. Marktdaten: Wert, Gewicht, EUR-Liquidität, Volatilität, Korrelation, relative Stärke ggü. BTC, EMA200
5. Klassifizierung (6 Klassen) mit Begründung. Unbekannte Anschaffungskosten werden als unbekannt
   ausgewiesen und nie geschätzt.

Alternativ ohne API: Coinbase → Profil → Berichte → Transaktionsverlauf (CSV): `python -m scripts.analyze_portfolio --csv report.csv --balances balances.json`.

## 9. Bekannte Einschränkungen

* Backtest auf Kerzenbasis: Intrabar-Reihenfolge unbekannt (deshalb konservativ: Stop vor TP), kein echtes Orderbuch-Matching.
* Gebührensatz ist bis zur Schlüsselprüfung eine Annahme (konservativ).
* Universum mit Survivorship Bias; der Testzeitraum 2022–2026 ist überwiegend bärisch bzw. seitwärts für BTC/ETH in EUR.
* Steuerlogik ist eine Hilfe und **keine Steuerberatung**. Offen sind: Wallet-Begriff bei Coinbase-Unterportfolios, Reform 2027.
* Der Paper-Modus nutzt Kerzen-Fills plus gemessene Spreads, keine echten Orders. Abweichungen zu Live-Fills werden erst in Phase 6 messbar.
* Docker-Image wurde hier nicht gebaut (Docker-Hub-Ratenlimit in der Sandbox); Python-Stack und API lokal getestet.

## Quellen

* Coinbase Advanced Fees: https://help.coinbase.com/en/coinbase/trading-and-funding/advanced-trade/advanced-trade-fees
* Gebührenänderung 09/2026 (Sekundärquelle): https://www.securities.io/coinbase-lowers-advanced-trading-fees-with-tiers-starting-at-10-000/
* Public Candles: https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/public/get-public-product-candles
* Rate Limits: https://docs.cdp.coinbase.com/advanced-trade/docs/rate-limits · Changelog: https://docs.cloud.coinbase.com/advanced-trade/docs/changelog
* WebSocket Limits: https://docs.cdp.coinbase.com/coinbase-app/advanced-trade-apis/websocket/websocket-rate-limits.md
* BMF-Schreiben 06.03.2025: https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Einkommensteuer/2025-03-06-einzelfragen-kryptowerte.html
* Bundestag, Ablehnung Haltefrist-Abschaffung (Okt. 2026): https://www.bundestag.de/dokumente/textarchiv/2026/kw42-pa-petitionen-1221702 · Drucksache 21/5752: https://dserver.bundestag.de/btd/21/057/2105752.pdf
