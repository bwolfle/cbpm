import subprocess
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from cbpm.broker import readonly
from cbpm.broker.auth import CdpKey

ROOT = Path(__file__).resolve().parents[1]


def test_jwt_structure():
    k = ec.generate_private_key(ec.SECP256R1())
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    key = CdpKey("organizations/o/apiKeys/k", pem)
    tok = key.token("GET", "/api/v3/brokerage/accounts", now=1_000_000)
    h = jwt.get_unverified_header(tok)
    assert h["alg"] == "ES256" and h["kid"] == "organizations/o/apiKeys/k" and h["nonce"]
    p = jwt.decode(tok, k.public_key(), algorithms=["ES256"], options={"verify_exp": False, "verify_nbf": False})
    assert p["uri"] == "GET api.coinbase.com/api/v3/brokerage/accounts" and p["iss"] == "cdp" and p["exp"] - p["nbf"] == 120
    assert "BEGIN" not in repr(key)


def test_readonly_client_has_no_order_methods():
    names = [n.lower() for n in dir(readonly.ReadOnlyClient)]
    for bad in ("create_order", "place", "cancel", "withdraw", "transfer", "send", "post"):
        assert not any(bad in n for n in names), bad


def test_permission_guard(monkeypatch):
    c = readonly.ReadOnlyClient.__new__(readonly.ReadOnlyClient)
    c.allow_trade_permission = False
    for perms, should_fail in [({"can_view": True, "can_trade": False, "can_transfer": True}, True),
                               ({"can_view": True, "can_trade": True, "can_transfer": False}, True),
                               ({"can_view": True, "can_trade": False, "can_transfer": False}, False)]:
        monkeypatch.setattr(c, "_get", lambda path, params=None, p=perms: p)
        if should_fail:
            with pytest.raises(readonly.PermissionViolation):
                c.verify_permissions()
        else:
            assert c.verify_permissions().can_view


def test_no_secrets_in_repo():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    assert not any(f.endswith((".pem", ".env", ".key")) for f in out)
    for f in out:
        p = ROOT / f
        if p.suffix in (".py", ".md", ".yml", ".yaml", ".json", ".toml", ".html") and p.exists():
            marker = "BEGIN " + "EC PRIVATE KEY"
            assert marker not in p.read_text(errors="ignore"), f


def test_no_live_order_endpoint_in_codebase():
    for p in (ROOT / "cbpm").rglob("*.py"):
        assert "/api/v3/brokerage/orders\"" not in p.read_text() and "requests.post(f\"https://{HOST}" not in p.read_text(), p
