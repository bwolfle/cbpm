# Deployment auf dem netcup-VPS (Coolify)

Getroffene Entscheidungen (jeweils die risikoärmste Option):

| Thema | Entscheidung | Begründung |
|-------|--------------|------------|
| Dashboard-Zugang | **Nicht öffentlich.** Port nur auf `127.0.0.1` (Standard) oder auf die Tailscale-IP des VPS | Keine Angriffsfläche im Internet; Token-Auth ist zusätzliche zweite Schicht |
| Benachrichtigungen | **Aus** (bis ein eigener ntfy-Server bereitsteht) | Keine Portfolio-Daten an Drittanbieter |
| Coinbase-Schlüssel | Erst Read-only (`View`), IP-Allowlist, eigenes Bot-Portfolio | Kein Transfer, kein Trade möglich |
| Risikobudget | Unverändert 1 % pro Trade | Höhere Werte nur mit ausdrücklicher Freigabe |
| Echtgeld | Gesperrt (kein Order-Code vorhanden) | Freigabe nach Stufe-2-Kriterien |

## Schritte (einmalig, ca. 15 Minuten)

1. **GitHub**: privates Repo `cbpm` anlegen, Code pushen (oder Claude nach Verbinden von GitHub pushen lassen).
2. **Coolify** → Projekt → *New Resource* → *Docker Compose* → privates Repo wählen → `docker-compose.yml`.
3. **Environment Variables** (als *secret* markieren):
   * `DASHBOARD_TOKEN` = Ausgabe von `python3 -c "import secrets;print(secrets.token_urlsafe(32))"`
4. **Keine Domain** für den Dienst `api` setzen. Deploy.
5. Zugriff:
   * **SSH-Tunnel** (ohne weitere Software): `ssh -L 8787:127.0.0.1:8787 user@vps` → `http://localhost:8787`
   * **Tailscale** (iPhone/iPad/Mac komfortabel): Tailscale auf VPS + Geräten, in `docker-compose.yml` beim Dienst `api`
     `127.0.0.1:8787:8000` durch `<tailscale-ip>:8787:8000` ersetzen → `http://100.x.y.z:8787`
   * Hinweis: Port 8000 ist auf Coolify-Servern durch Coolify selbst belegt, daher 8787.
6. Beide Dienste müssen in Coolify „healthy“ werden; der Worker hat dafür bis zu 15 Minuten Anlaufzeit
   (Historie-Download beim Erststart). Logs des Workers zeigen jeden Zyklus mit Zeitstempel.
7. Prüfen: Dashboard → System zeigt `ok`, die letzte Kerze ist höchstens 4 h alt. Beim ersten Start lädt der Worker die Historie seit 2020 (ca. 2–3 Min.).

## Später: Read-only-API-Schlüssel (Portfolioanalyse)

1. Coinbase → Einstellungen → *Portfolios*: Portfolio **„Bot“** anlegen (leer lassen, kein Geld verschieben).
2. https://portal.cdp.coinbase.com → *API Keys* → *Create*: Portfolio = Standardportfolio (für die Analyse des Bestands),
   Rechte **nur View**, Signatur **ECDSA**, IP-Allowlist = öffentliche VPS-IP.
3. In Coolify (Dienst `worker`) als Secrets: `COINBASE_API_KEY_NAME`, `COINBASE_API_PRIVATE_KEY` (PEM inkl. Zeilenumbrüche oder mit `\n`).
4. Coolify-Terminal im Worker: `python -m scripts.analyze_portfolio` → Dashboard → Portfolio/Steuern.

Der Client bricht ab, wenn der Schlüssel Transfer- oder Handelsrechte hat.

## Betrieb

* Backups: Coolify → Volume `cbpm-data` sichern (SQLite + Kerzen, wenige MB).
* Not-Aus: Dashboard-Button (hält das Paper Trading an; später auch die Live-Execution).
* Updates: Push auf `main` → Coolify redeploy. Strategieänderungen nur als neue Version (Versionsnummer im Bot).
