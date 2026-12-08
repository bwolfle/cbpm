"""FastAPI-Backend für das Dashboard. Zugriffsschutz: Bearer-Token (DASHBOARD_TOKEN) + empfohlen
zusätzlich Traefik BasicAuth/IP-Allowlist bzw. privater Zugang (Tailscale/WireGuard)."""
from __future__ import annotations

import csv
import hmac
import io
import json
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__
from ..broker.auth import _read_secret
from ..config import CostModel, RiskLimits, costs_from_fee_tier  # noqa: F401
from ..portfolio.permissions import Permissions
from ..store import Store

ROOT = Path(__file__).resolve().parents[2]
STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(title="Coinbase Portfolio Manager", version=__version__, docs_url=None, redoc_url=None)
db = Store()


def auth(authorization: str | None = Header(default=None)) -> None:
    token = _read_secret("DASHBOARD_TOKEN")
    if not token:
        if os.environ.get("CBPM_ALLOW_NO_TOKEN") == "1":
            return
        raise HTTPException(503, "DASHBOARD_TOKEN nicht gesetzt – Zugriff gesperrt")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, token):
        raise HTTPException(401, "nicht autorisiert")


@app.get("/api/health")
def health():
    st = db.get("status", {})
    return {"ok": st.get("state") in ("ok", None), "version": __version__}


@app.get("/api/status", dependencies=[Depends(auth)])
def status():
    return {"version": __version__, "status": db.get("status", {}), "kill_switch": db.get("kill_switch", False),
            "mode": "PAPER (keine Echtgeld-Orders möglich)", "paper_start": db.get("paper_start"),
            "limits": RiskLimits().__dict__, "costs": costs_from_fee_tier((db.get("portfolio_analysis") or {}).get("fee_tier")).__dict__, "events": db.events(50),
            "spreads_7d": db.spread_stats(7), "reports": db.get("reports", [])[-30:], "champion": db.get("champion"), "permissions": json.loads(json.dumps(Permissions.load(), default=lambda o: o.__dict__))}


def _generated(p: Path) -> str:
    try:
        with p.open() as f:
            head = f.read(200)
        return head.split('"generated": "', 1)[1].split('"', 1)[0]
    except Exception:
        return ""


@app.get("/api/research", dependencies=[Depends(auth)])
def research():
    # Neuester Bericht gewinnt: Volume (monatlicher Lauf im Worker) oder mit dem Image ausgelieferter Bericht.
    cands = [q for q in (ROOT / "reports" / "research_latest.json", ROOT / "reports_seed" / "research_latest.json") if q.exists()]
    p = max(cands, key=_generated, default=None)
    if p is None:
        raise HTTPException(404, "Noch kein Forschungsbericht – scripts/run_research.py ausführen")
    return FileResponse(p, media_type="application/json")


@app.get("/api/paper", dependencies=[Depends(auth)])
def paper():
    return db.get("paper", {})


@app.get("/api/portfolio", dependencies=[Depends(auth)])
def portfolio():
    return db.get("portfolio_analysis", {"holdings": [], "warnings": ["Noch keine Portfoliodaten – Read-only-API-Schlüssel oder CSV-Import erforderlich"]})


@app.get("/api/tax/export.csv", dependencies=[Depends(auth)])
def tax_export():
    rows = db.get("tax_export", [])
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=sorted({k for r in rows for k in r}), delimiter=";")
        w.writeheader()
        w.writerows(rows)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=cbpm_steuerexport.csv"})


class KillSwitch(BaseModel):
    active: bool
    reason: str = ""


@app.post("/api/killswitch", dependencies=[Depends(auth)])
def killswitch(k: KillSwitch):
    db.put("kill_switch", k.active)
    db.event("critical" if k.active else "info", "killswitch", ("Not-Aus AKTIVIERT" if k.active else "Not-Aus aufgehoben") + (f": {k.reason}" if k.reason else ""))
    return {"kill_switch": k.active}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
