"""JWT-Authentifizierung für die Coinbase Advanced Trade API (CDP API Keys).

Pro Request wird ein kurzlebiges JWT (2 Minuten) erzeugt:
  header: {"kid": <key_name>, "nonce": <random>}, alg ES256 (ECDSA) bzw. EdDSA (Ed25519)
  payload: {"sub": <key_name>, "iss": "cdp", "nbf": now, "exp": now+120, "uri": "<METHOD> api.coinbase.com<path>"}
Quelle: docs.cdp.coinbase.com (Advanced Trade → API Key Authentication). Vor Produktivbetrieb erneut prüfen.

Secrets: werden ausschließlich aus Umgebungsvariablen bzw. Docker-Secret-Dateien gelesen,
nie geloggt, nie in Exceptions ausgegeben.
"""
from __future__ import annotations

import base64
import os
import secrets
import time
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

HOST = "api.coinbase.com"


class SecretError(RuntimeError):
    pass


def _read_secret(name: str) -> str | None:
    """Liest NAME aus der Umgebung oder aus der Datei in NAME_FILE (Docker/Coolify Secrets)."""
    val = os.environ.get(name)
    if val:
        return val
    f = os.environ.get(f"{name}_FILE")
    if f and Path(f).is_file():
        return Path(f).read_text().strip()
    return None


class CdpKey:
    def __init__(self, key_name: str, private_key: str):
        self.key_name = key_name
        self._key, self.alg = self._load(private_key)

    def __repr__(self) -> str:  # niemals Schlüsselmaterial ausgeben
        return f"CdpKey(name=…{self.key_name[-6:]}, alg={self.alg})"

    @staticmethod
    def _load(pk: str):
        pk = pk.strip().strip('"').strip("'").replace("\\n", "\n").strip()
        if "BEGIN" in pk:
            key = serialization.load_pem_private_key(pk.encode(), password=None)
        else:  # Ed25519-Schlüssel als Base64 (64 Byte: seed+pub oder 32 Byte seed)
            raw = base64.b64decode(pk)
            key = ed25519.Ed25519PrivateKey.from_private_bytes(raw[:32])
        if isinstance(key, ec.EllipticCurvePrivateKey):
            return key, "ES256"
        if isinstance(key, ed25519.Ed25519PrivateKey):
            return key, "EdDSA"
        raise SecretError("Nicht unterstützter Schlüsseltyp (erwartet ECDSA P-256 oder Ed25519)")

    @classmethod
    def from_env(cls) -> "CdpKey":
        name, pk = _read_secret("COINBASE_API_KEY_NAME"), _read_secret("COINBASE_API_PRIVATE_KEY")
        if not name or not pk:
            raise SecretError("COINBASE_API_KEY_NAME / COINBASE_API_PRIVATE_KEY (oder *_FILE) nicht gesetzt")
        return cls(name.strip().strip('"').strip("'"), pk)

    def token(self, method: str, path: str, now: int | None = None) -> str:
        now = int(now or time.time())
        payload = {"sub": self.key_name, "iss": "cdp", "nbf": now, "exp": now + 120,
                   "uri": f"{method.upper()} {HOST}{path}"}
        return jwt.encode(payload, self._key, algorithm=self.alg,
                          headers={"kid": self.key_name, "nonce": secrets.token_hex(16)})
