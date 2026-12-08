"""Persistenz (SQLite, stdlib). Volume: /app/data in Docker."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

DB_PATH = Path(os.environ.get("CBPM_DB", Path(__file__).resolve().parents[1] / "data" / "cbpm.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts REAL, level TEXT, kind TEXT, message TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS spreads (ts REAL, product_id TEXT, spread_bps REAL, depth_eur REAL);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);
"""


class Store:
    def __init__(self, path: Path = DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._c() as c:
            c.executescript(SCHEMA)

    def _c(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.execute("PRAGMA journal_mode=WAL")
        return c

    def put(self, k: str, v) -> None:
        with self._c() as c:
            c.execute("INSERT OR REPLACE INTO kv VALUES (?,?,?)", (k, json.dumps(v, default=str, ensure_ascii=False), time.time()))

    def get(self, k: str, default=None):
        with self._c() as c:
            r = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def event(self, level: str, kind: str, message: str, data: dict | None = None) -> None:
        with self._c() as c:
            c.execute("INSERT INTO events(ts,level,kind,message,data) VALUES (?,?,?,?,?)",
                      (time.time(), level, kind, message, json.dumps(data or {}, default=str, ensure_ascii=False)))

    def events(self, limit: int = 100) -> list[dict]:
        with self._c() as c:
            rows = c.execute("SELECT ts,level,kind,message FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"ts": r[0], "level": r[1], "kind": r[2], "message": r[3]} for r in rows]

    def add_spread(self, pid: str, bps: float, depth: float) -> None:
        with self._c() as c:
            c.execute("INSERT INTO spreads VALUES (?,?,?,?)", (time.time(), pid, bps, depth))

    def spread_stats(self, days: int = 7) -> dict:
        with self._c() as c:
            rows = c.execute("SELECT product_id, AVG(spread_bps), MAX(spread_bps), COUNT(*), AVG(depth_eur) FROM spreads WHERE ts>? GROUP BY product_id",
                             (time.time() - days * 86400,)).fetchall()
        return {r[0]: {"avg_bps": round(r[1], 2), "max_bps": round(r[2], 2), "samples": r[3], "avg_depth_eur": round(r[4] or 0)} for r in rows}
