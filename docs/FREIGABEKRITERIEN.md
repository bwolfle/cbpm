# Objektive Freigabekriterien (vorab festgelegt)

> Festgelegt am 2026-12-08 **vor** dem ersten Backtest. Der Git-Commit dieser Datei ist
> zeitlich vor allen Ergebnisdateien. Änderungen an diesen Kriterien sind nur mit eigener,
> begründeter Versionierung zulässig und gelten erst für **neue** Strategieversionen.

## Stufe 1 – Backtest → Paper Trading

Eine Strategie(version) darf ins Paper Trading, wenn **alle** Punkte erfüllt sind:

| # | Kriterium | Schwelle |
|---|-----------|----------|
| 1 | Datenqualität aller genutzten Märkte | < 2 % fehlende Kerzen im genutzten Zeitraum, keine OHLC-Verletzungen |
| 2 | **Out-of-Sample** (verkettete Walk-Forward-Testfenster) Nettorendite nach Gebühren & Slippage | > 0 |
| 3 | OOS Nettorendite vs. Cash (Bot G) | besser |
| 4 | OOS risikobereinigt vs. Buy & Hold (Bot F) | höhere Sharpe **oder** max. Drawdown ≤ 50 % von Buy & Hold bei Rendite ≥ 0 |
| 5 | OOS Max. Drawdown | ≤ 15 % |
| 6 | OOS Anzahl Trades | ≥ 40 |
| 7 | OOS Profit Factor | ≥ 1,2 |
| 8 | Statistik: Erwartungswert pro Trade (netto) | > 0 mit einseitigem Bootstrap-p ≤ 0,10 |
| 9 | Stresstest Gebühren × 2 | Nettorendite ≥ 0 |
| 10 | Parameterstabilität | ≥ 60 % der Nachbarparameter im Gitter mit Nettorendite > 0 |
| 11 | Mindestens 2 von 3 Marktphasen (Bull/Bear/Range) | kein Phasen-Drawdown > 20 % |

## Stufe 2 – Paper Trading → Echtgeld (nur nach ausdrücklicher Freigabe durch den Nutzer)

| # | Kriterium | Schwelle |
|---|-----------|----------|
| 1 | Dauer | ≥ 8 Wochen, verlängert bis ≥ 30 abgeschlossene Trades |
| 2 | Nettorendite Paper | > 0 und innerhalb des 90-%-Bootstrap-Intervalls der OOS-Erwartung |
| 3 | Max. Drawdown Paper | ≤ 10 % |
| 4 | Abweichung simulierte vs. Backtest-Fills (Slippage) | ≤ Annahme × 1,5 |
| 5 | Technischer Betrieb | ≥ 99 % Verfügbarkeit, 0 doppelte Orders, 0 unbehandelte Abgleichsfehler |
| 6 | Risk Engine | alle Limits mindestens einmal im Test ausgelöst und korrekt behandelt (Unit- oder Live-Test) |
| 7 | Sicherheit | API-Key ohne Transfer/Withdraw-Rechte, auf separates Bot-Portfolio beschränkt, IP-Allowlist |

## Stufe 3 – Laufender Echtgeldbetrieb (automatischer Rückfall auf Paper)

* Live-Drawdown > 10 % → Not-Aus, nur manuelle Wiederaufnahme.
* Rollierende 30 Trades mit Profit Factor < 0,9 → Strategie wird deaktiviert, Challenger-Prüfung.
* Champion-Wechsel nur, wenn Challenger ≥ 8 Wochen Paper parallel lief und Kriterien Stufe 2 erfüllt.

## Champion-Auswahl (Rangfolge)

1. Muss Stufe-1-Kriterien erfüllen (sonst kein Champion – dann ist **Cash/Nicht-Handeln** Champion).
2. Rang nach OOS-Sortino, Tie-Breaker: geringerer Max. Drawdown, dann geringere Gebührenquote.
3. Kurzfristige Gewinne (< 3 Monate) zählen nicht.
