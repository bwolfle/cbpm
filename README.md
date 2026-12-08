# cbpm – Coinbase Portfolio Manager

Adaptives, risikokontrolliertes Spot-System für Coinbase Advanced. **Aktuelle Phase: Forschung + Paper Trading.**
Der Code enthält keine Funktion, die echte Orders sendet.

* Konzept, Befunde, Plan: [`docs/KONZEPT.md`](docs/KONZEPT.md)
* Vorab festgelegte Freigabekriterien: [`docs/FREIGABEKRITERIEN.md`](docs/FREIGABEKRITERIEN.md)
* Deployment & getroffene Entscheidungen: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)
* Vorab registrierte v0.2-Hypothesen: [`docs/HYPOTHESEN_v0.2.md`](docs/HYPOTHESEN_v0.2.md)
* Letzter Forschungsbericht: `reports/research_latest.json`

## Schnellstart (lokal)

```bash
pip install -r requirements-dev.txt
python -m scripts.fetch_history --start 2020-01-01   # öffentliche Kerzen + Qualitätsbericht
python -m pytest -q                                   # 37 Tests
python -m cbpm research                               # Walk-Forward aller Bots (~10 min)
python -m cbpm paper-once                             # ein Paper-Zyklus
DASHBOARD_TOKEN=geheim python -m cbpm api             # http://localhost:8000 (im Container: Host-Port 8787)
```

## Deployment (Coolify)

1. Privates GitHub-Repo in Coolify als **Docker Compose**-Ressource hinzufügen (`docker-compose.yml`).
2. Variablen verschlüsselt in Coolify setzen: `DASHBOARD_TOKEN` (Pflicht), optional `NTFY_URL` / Telegram.
3. Domain nur über VPN oder mit Traefik-BasicAuth + IP-Allowlist veröffentlichen.
4. Nach dem ersten Start im Worker-Container einmalig: `python -m scripts.fetch_history` (sonst lädt der Worker die letzten ~330 Tage).

## Coinbase-API-Schlüssel (erst Phase 3)

CDP-Portal → API-Key: Recht **nur „View“**, kein Trade, **kein Transfer**, IP-Allowlist = VPS-IP. Signaturalgorithmus ECDSA.
Schlüssel ausschließlich als Coolify-Secret (`COINBASE_API_KEY_NAME`, `COINBASE_API_PRIVATE_KEY`) hinterlegen, nie im Chat oder Repo.
Beim Start prüft `verify_permissions()` die Rechte und bricht bei Transfer- oder Handelsrechten ab.

## Struktur

```
cbpm/        data · indicators · regime · strategies (A–I) · risk · backtest · research · paper · broker · portfolio · api
scripts/     fetch_history · run_research · analyze_portfolio
tests/       Look-ahead, Ausführung, Risk Engine, Steuer/FIFO, CSV-Import, Sicherheit
```
