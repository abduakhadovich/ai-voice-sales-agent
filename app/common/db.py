"""Kichik SQLite yordamchisi.

Laboratoriyada PostgreSQL o'rniga SQLite ishlatiladi (o'rnatish shart emas).
Jadval tuzilmasi PDF 9-bo'limidagi bilan bir xil, shuning uchun keyinchalik
PostgreSQL'ga ko'chirish oson.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path, schema: str):
        self.path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(schema)

    def execute(self, sql: str, params: tuple | dict = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, params)
            return cur.lastrowid

    def one(self, sql: str, params: tuple | dict = ()) -> dict | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def all(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def reset(self, tables: list[str]) -> None:
        with self._lock:
            for t in tables:
                if not re.fullmatch(r"[a-z_]+", t):
                    raise ValueError(f"Noto'g'ri jadval nomi: {t!r}")
                self._conn.execute(f"DELETE FROM {t}")  # nosec B608 - nom yuqorida tekshirildi


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def loads(text: str | None, default=None):
    if not text:
        return default
    return json.loads(text)
