"""Read-only Coinbase-Client. Enthält bewusst KEINE Methoden zum Platzieren/Stornieren von Orders
oder für Transfers. Prüft beim Start die Schlüsselrechte (GET /api/v3/brokerage/key_permissions).
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import requests

from .auth import HOST, CdpKey


class PermissionViolation(RuntimeError):
    pass


@dataclass
class KeyPermissions:
    can_view: bool
    can_trade: bool
    can_transfer: bool
    portfolio_uuid: str
    portfolio_type: str


class ReadOnlyClient:
    def __init__(self, key: CdpKey, timeout: float = 15.0, allow_trade_permission: bool = False):
        self.key = key
        self.timeout = timeout
        self.allow_trade_permission = allow_trade_permission
        self.permissions: KeyPermissions | None = None

    def _get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(4):
            tok = self.key.token("GET", path)
            r = requests.get(f"https://{HOST}{path}", params=params, timeout=self.timeout,
                             headers={"Authorization": f"Bearer {tok}"})
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            if r.status_code >= 400:
                # Keine Header/Token in Fehlermeldungen
                raise requests.HTTPError(f"Coinbase {path}: HTTP {r.status_code}: {r.text[:200]}")
            return r.json()
        raise RuntimeError("unreachable")

    # ---------- Sicherheitsprüfung
    def verify_permissions(self) -> KeyPermissions:
        d = self._get("/api/v3/brokerage/key_permissions")
        p = KeyPermissions(bool(d.get("can_view")), bool(d.get("can_trade")), bool(d.get("can_transfer")),
                           d.get("portfolio_uuid", ""), d.get("portfolio_type", ""))
        if p.can_transfer:
            raise PermissionViolation("API-Schlüssel hat Transfer-/Auszahlungsrechte – Start verweigert. Bitte Schlüssel ohne 'Transfer' neu erstellen.")
        if p.can_trade and not self.allow_trade_permission:
            raise PermissionViolation("API-Schlüssel hat Handelsrechte, Phase ist aber READ-ONLY – Start verweigert.")
        if not p.can_view:
            raise PermissionViolation("API-Schlüssel hat keine Leserechte.")
        self.permissions = p
        return p

    def _paginate(self, path: str, key: str, params: dict | None = None, cursor_param: str = "cursor") -> list[dict]:
        out, params = [], dict(params or {})
        while True:
            d = self._get(path, params)
            out.extend(d.get(key, []))
            cur = d.get("cursor")
            if not d.get("has_next") or not cur:
                return out
            params[cursor_param] = cur

    # ---------- Advanced Trade v3
    def accounts(self) -> list[dict]:
        return self._paginate("/api/v3/brokerage/accounts", "accounts", {"limit": 250})

    def portfolios(self) -> list[dict]:
        return self._get("/api/v3/brokerage/portfolios").get("portfolios", [])

    def portfolio_breakdown(self, uuid: str) -> dict:
        return self._get(f"/api/v3/brokerage/portfolios/{uuid}").get("breakdown", {})

    def fills(self, product_id: str | None = None) -> list[dict]:
        params = {"limit": 250}
        if product_id:
            params["product_ids"] = product_id
        return self._paginate("/api/v3/brokerage/orders/historical/fills", "fills", params)

    def transaction_summary(self) -> dict:
        """Enthält fee_tier (maker_fee_rate, taker_fee_rate) und 30-Tage-Volumen."""
        return self._get("/api/v3/brokerage/transaction_summary", {"product_type": "SPOT"})

    # ---------- Coinbase App v2 (vollständige Historie inkl. einfacher Käufe, Staking, Ein-/Auszahlungen)
    def v2_accounts(self) -> list[dict]:
        out, path = [], "/v2/accounts?limit=100"
        while path:
            d = self._get(path.split("?")[0], dict(p.split("=") for p in path.split("?")[1].split("&")) if "?" in path else None)
            out.extend(d.get("data", []))
            path = (d.get("pagination") or {}).get("next_uri")
        return out

    def v2_transactions(self, account_id: str) -> list[dict]:
        out, path = [], f"/v2/accounts/{account_id}/transactions?limit=100"
        while path:
            base, _, q = path.partition("?")
            d = self._get(base, dict(p.split("=", 1) for p in q.split("&")) if q else None)
            out.extend(d.get("data", []))
            path = (d.get("pagination") or {}).get("next_uri")
        return out
