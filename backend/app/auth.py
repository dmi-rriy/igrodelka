"""Вход без персональных данных (ФТ-1).

Ребёнок придумывает псевдоним и «картинку-пароль» — 3 картинки из 9 (например 🐶🦊🐼).
Никаких email, телефона, имени, возраста. На устройстве хранится только токен сессии.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from typing import Any

from fastapi import Header, HTTPException

from . import db
from .config import settings
from .moderation import check_text
from .ratelimit import check_and_count

PICTURES = ["🐶", "🐱", "🦊", "🐸", "🐼", "🐵", "🦄", "🐙", "🐝"]
NICK_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9 _\-]{3,16}$")
_PEPPER = "igrodelka-v1"  # соль сервиса; для продакшна вынести в переменную окружения


def _hash_secret(nickname: str, secret: list[int]) -> str:
    raw = "-".join(str(int(i)) for i in secret).encode()
    salt = (_PEPPER + nickname.lower()).encode()
    return hashlib.pbkdf2_hmac("sha256", raw, salt, 50_000).hex()


def validate_nickname(nickname: str) -> str:
    nickname = re.sub(r"\s+", " ", (nickname or "").strip())
    if not NICK_RE.match(nickname):
        raise HTTPException(400, "Псевдоним: от 3 до 16 букв или цифр 🙂")
    if re.search(r"\d{4,}", nickname):
        raise HTTPException(400, "В псевдониме не должно быть длинных чисел")
    moderation = check_text(nickname)
    if not moderation.ok:
        raise HTTPException(400, "Такой псевдоним нельзя, придумай другой")
    return nickname


def validate_secret(secret: list[int]) -> list[int]:
    if not isinstance(secret, list) or len(secret) != 3 or not all(isinstance(i, int) and 0 <= i < len(PICTURES) for i in secret):
        raise HTTPException(400, "Выбери 3 картинки — это твой секретный код")
    return secret


def register(nickname: str, secret: list[int], ip: str) -> dict[str, Any]:
    check_and_count(f"ip:{ip}", "register", limit=settings.registrations_per_hour_per_ip, window_s=3600, message="Слишком много новых игроков с этого устройства, подожди немного")
    nickname = validate_nickname(nickname)
    secret = validate_secret(secret)
    if db.query_one("SELECT id FROM users WHERE nick_key = ?", (nickname.lower(),)):
        raise HTTPException(409, "Такой псевдоним уже занят — придумай другой или войди")
    token = secrets.token_urlsafe(24)
    db.execute(
        "INSERT INTO users (nickname, nick_key, secret_hash, token, created_at) VALUES (?, ?, ?, ?, ?)",
        (nickname, nickname.lower(), _hash_secret(nickname, secret), token, db.now()),
    )
    return {"nickname": nickname, "token": token}


def login(nickname: str, secret: list[int], ip: str) -> dict[str, Any]:
    nickname = re.sub(r"\s+", " ", (nickname or "").strip())
    secret = validate_secret(secret)
    check_and_count(f"nick:{nickname.lower()}", "login", limit=settings.logins_per_10min_per_nick, window_s=600, message="Много попыток входа. Отдохни 10 минут и попробуй снова")
    check_and_count(f"ip:{ip}", "login", limit=settings.logins_per_10min_per_ip, window_s=600, message="Много попыток входа. Подожди немного")
    row = db.query_one("SELECT * FROM users WHERE nick_key = ?", (nickname.lower(),))
    if not row or not secrets.compare_digest(row["secret_hash"], _hash_secret(row["nickname"], secret)):
        raise HTTPException(401, "Псевдоним или картинки не подходят")
    return {"nickname": row["nickname"], "token": row["token"]}


def current_user(authorization: str = Header(default="")) -> dict[str, Any]:
    token = authorization.removeprefix("Bearer ").strip()
    row = db.query_one("SELECT id, nickname FROM users WHERE token = ?", (token,)) if token else None
    if not row:
        raise HTTPException(401, "Нужно войти")
    return {"id": row["id"], "nickname": row["nickname"]}
