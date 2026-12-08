# Vorab registrierte Challenger-Hypothesen v0.2.0

Festgelegt am 2026-12-08, **bevor** diese Varianten implementiert oder getestet wurden.
Sie wurden nach Sichtung der v0.1-Ergebnisse formuliert. Deshalb gilt:

* Ein Backtest auf historischen Daten (≤ 08.12.2026) ist für diese Varianten **nur informativ (post-hoc)**
  und zählt NICHT für die Freigabe.
* Für die Freigabe zählen ausschließlich Daten **ab 09.12.2026** (Paper Trading / Forward-Test),
  bewertet mit den unveränderten Kriterien aus `FREIGABEKRITERIEN.md`, Stufe 2.
* Parameter sind fest und werden während des Forward-Tests nicht optimiert.

| ID | Basis | Änderung | Begründung | Feste Parameter |
|----|-------|----------|------------|-----------------|
| I2 | I – Regime-Allokation | Hysterese: Einstieg erst bei BTC-Schluss > EMA100 × 1,02; Ausstieg bei < EMA100 × 0,98 oder Regime bear/extreme | v0.1 wechselte zu oft (101 Trades); Gebühren fraßen den Vorteil | EMA 100, Band ±2 % |
| I2M | I2 | Einstieg als Maker-Limit-Order zum Vortagesschluss (nur gefüllt, wenn das Tief darunter fällt) | Gebühren 0,40 % statt 0,60 % + keine Slippage; Risiko: verpasste Einstiege | wie I2 |
| H2M | H – Daily Trend | Einstieg als Maker-Limit-Order | wie oben | wie H v0.1 |

Risikobudget unverändert (1 % pro Trade, max. 30 % Position, max. 60 % Kapitalbindung).

Mehrfachtest-Hinweis: Mit v0.1 (9 Varianten) und v0.2 (3 Varianten) werden 12 Hypothesen geprüft. Zusätzlich
zum p-Wert des Kriteriums 8 wird informativ ein Bonferroni-korrigierter p-Wert (p × 12) ausgewiesen.
