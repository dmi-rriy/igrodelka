"""Общее хранилище игр и пользователей (SQLite). Один файл — легко развернуть и перенести."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .config import settings

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    nickname    TEXT NOT NULL,
    nick_key    TEXT NOT NULL UNIQUE,   -- nickname.lower(): SQLite NOCASE не понимает кириллицу
    secret_hash TEXT NOT NULL,          -- хеш картинок-пароля (не персональные данные)
    token       TEXT NOT NULL UNIQUE,
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS games (
    id           TEXT PRIMARY KEY,
    family_id    TEXT NOT NULL,        -- все версии одной игры
    version      INTEGER NOT NULL,
    author_id    INTEGER NOT NULL REFERENCES users(id),
    params       TEXT NOT NULL,        -- JSON: тема, герой, цель, идея, сложность
    game         TEXT NOT NULL,        -- JSON игры по шаблону
    provider     TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'draft',   -- draft | published
    plays        INTEGER NOT NULL DEFAULT 0,
    created_at   REAL NOT NULL,
    published_at REAL
);
CREATE INDEX IF NOT EXISTS idx_games_status ON games(status, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_games_family ON games(family_id, version);
CREATE TABLE IF NOT EXISTS events (
    user_key   TEXT NOT NULL,
    kind       TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events ON events(user_key, kind, created_at);
"""


def connect() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(settings.db_path, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript(SCHEMA)
    return _conn


def reset_for_tests(path: str) -> None:
    global _conn
    if _conn is not None:
        _conn.close()
    _conn = None
    object.__setattr__(settings, "db_path", path)
    connect()


def execute(sql: str, args: tuple = ()) -> sqlite3.Cursor:
    with _lock:
        conn = connect()
        cur = conn.execute(sql, args)
        conn.commit()
        return cur


def query(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    with _lock:
        return connect().execute(sql, args).fetchall()


def query_one(sql: str, args: tuple = ()) -> sqlite3.Row | None:
    rows = query(sql, args)
    return rows[0] if rows else None


# ---------- игры ----------

def game_row_to_dict(row: sqlite3.Row, nickname: str | None = None) -> dict[str, Any]:
    return {
        "id": row["id"],
        "familyId": row["family_id"],
        "version": row["version"],
        "author": nickname,
        "params": json.loads(row["params"]),
        "game": json.loads(row["game"]),
        "provider": row["provider"],
        "status": row["status"],
        "plays": row["plays"],
        "createdAt": row["created_at"],
        "publishedAt": row["published_at"],
    }


def now() -> float:
    return time.time()
