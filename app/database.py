from __future__ import annotations

import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any


class AlertDatabase:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    price REAL NOT NULL,
                    vwap REAL NOT NULL,
                    diff_pct REAL NOT NULL,
                    alerted_at TEXT NOT NULL,
                    above_since TEXT,
                    session_start TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_symbol ON alerts(symbol)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_alerted_at ON alerts(alerted_at)")
            conn.commit()

    def insert_alert(
        self,
        *,
        symbol: str,
        price: float,
        vwap: float,
        diff_pct: float,
        alerted_at: str,
        above_since: str | None,
        session_start: str,
    ) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO alerts(symbol, price, vwap, diff_pct, alerted_at, above_since, session_start)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (symbol, price, vwap, diff_pct, alerted_at, above_since, session_start),
            )
            conn.commit()
            return int(cur.lastrowid)

    def latest_alerts(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, symbol, price, vwap, diff_pct, alerted_at, above_since, session_start
                FROM alerts
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]

    def count_alerts(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM alerts").fetchone()
            return int(row["c"])
