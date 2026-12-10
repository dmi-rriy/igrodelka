"""Лимиты вызовов: скользящее окно по таблице events (переживает перезапуск сервера)."""
from __future__ import annotations

from fastapi import HTTPException

from . import db


def check_limit(user_key: str, kind: str, limit: int, window_s: int, message: str) -> None:
    since = db.now() - window_s
    row = db.query_one(
        "SELECT COUNT(*) AS n FROM events WHERE user_key = ? AND kind = ? AND created_at > ?",
        (user_key, kind, since),
    )
    if row and row["n"] >= limit:
        raise HTTPException(429, message)


def count(user_key: str, kind: str) -> None:
    db.execute("INSERT INTO events (user_key, kind, created_at) VALUES (?, ?, ?)", (user_key, kind, db.now()))


def check_and_count(user_key: str, kind: str, limit: int, window_s: int, message: str) -> None:
    check_limit(user_key, kind, limit, window_s, message)
    count(user_key, kind)
