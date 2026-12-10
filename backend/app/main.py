"""Игроделка — API и раздача PWA.

Запуск:  cd backend && uvicorn app.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import json
import logging
import secrets
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, db
from .config import settings
from .generator import GenerationError, generate_game, parse_idea
from .moderation import check_game, check_many
from .providers import get_provider
from .ratelimit import check_and_count, check_limit, count
from .themes import get_theme, load_themes, public_themes
from .validator import GameValidationError, rebalance_for_difficulty

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = FastAPI(title="Игроделка API", version="1.0")


# ---------- модели запросов ----------

class Credentials(BaseModel):
    nickname: str = Field(max_length=40)
    secret: list[int]


class IdeaIn(BaseModel):
    text: str = Field(min_length=2, max_length=300)


class GameParams(BaseModel):
    theme: str = Field(max_length=30)                  # id темы или "custom"
    themeTitle: Optional[str] = Field(default=None, max_length=40)
    hero: str = Field(min_length=2, max_length=40)
    goal: str = Field(min_length=2, max_length=80)
    idea: Optional[str] = Field(default=None, max_length=200)
    difficulty: Literal["easy", "normal", "hard"] = "normal"


class EditIn(BaseModel):
    theme: Optional[str] = Field(default=None, max_length=30)
    themeTitle: Optional[str] = Field(default=None, max_length=40)
    hero: Optional[str] = Field(default=None, min_length=2, max_length=40)
    goal: Optional[str] = Field(default=None, min_length=2, max_length=80)
    idea: Optional[str] = Field(default=None, max_length=200)
    difficulty: Optional[Literal["easy", "normal", "hard"]] = None


# ---------- служебное ----------

def _ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def _check_params(params: dict[str, Any]) -> dict[str, Any] | None:
    theme = get_theme(params["theme"])
    if theme is None:
        if params["theme"] != "custom" or not (params.get("themeTitle") or "").strip():
            raise HTTPException(400, "Выбери тему или напиши свою")
    moderation = check_many([params.get("themeTitle") or "", params["hero"], params["goal"], params.get("idea") or ""])
    if not moderation.ok:
        raise HTTPException(400, moderation.message())
    return theme


def _prompt_params(params: dict[str, Any]) -> dict[str, Any]:
    return {**params, "theme_title": params.get("themeTitle")}


def _save_game(user: dict, family_id: str, version: int, params: dict, result: dict) -> dict[str, Any]:
    game_id = secrets.token_urlsafe(8)
    db.execute(
        "INSERT INTO games (id, family_id, version, author_id, params, game, provider, status, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (game_id, family_id, version, user["id"], json.dumps(params, ensure_ascii=False),
         json.dumps(result["game"], ensure_ascii=False), result["provider"], "draft", db.now()),
    )
    record = _load(game_id)
    record["attempts"] = result.get("attempts", 0)
    return record


def _load(game_id: str) -> dict[str, Any]:
    row = db.query_one(
        "SELECT g.*, u.nickname FROM games g JOIN users u ON u.id = g.author_id WHERE g.id = ?", (game_id,)
    )
    if not row:
        raise HTTPException(404, "Игра не найдена")
    record = db.game_row_to_dict(row, row["nickname"])
    record["authorId"] = row["author_id"]
    return record


def _theme_view(params: dict[str, Any]) -> dict[str, Any]:
    theme = get_theme(params.get("theme"))
    if theme:
        return {"id": theme["id"], "title": theme["title"], "emoji": theme["emoji"], "color": theme.get("color")}
    return {"id": "custom", "title": params.get("themeTitle") or "Своя тема", "emoji": "✨", "color": "#7a5cff"}


def _public(record: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in record.items() if k != "authorId"}
    out["theme"] = _theme_view(record["params"])
    out["mine"] = record["authorId"] == user["id"]
    return out


@app.exception_handler(GenerationError)
async def _generation_error(_: Request, exc: GenerationError):
    logging.getLogger("igrodelka").warning("generation failed: %s | %s", exc, exc.details)
    return JSONResponse(status_code=exc.status, content={"detail": str(exc), "retry": exc.status >= 500, "busy": exc.busy})


# ---------- API ----------

@app.get("/api/health")
def health():
    provider = get_provider()
    error = getattr(provider, "init_error", None)
    return {"ok": True, "provider": provider.name, "generatorReady": error is None, "generatorError": error,
            "themes": len(load_themes())}


@app.get("/api/themes")
def themes():
    return {"themes": public_themes(), "pictures": auth.PICTURES, "provider": get_provider().name}


@app.post("/api/register")
def register(body: Credentials, request: Request):
    return auth.register(body.nickname, body.secret, _ip(request))


@app.post("/api/login")
def login(body: Credentials, request: Request):
    return auth.login(body.nickname, body.secret, _ip(request))


@app.get("/api/me")
def me(user=Depends(auth.current_user)):
    return {"nickname": user["nickname"]}


@app.post("/api/parse-idea")
async def api_parse_idea(body: IdeaIn, user=Depends(auth.current_user)):
    check_limit(f"user:{user['id']}", "idea", limit=settings.generations_per_hour * 2, window_s=3600,
                message="Волшебник устал слушать. Отдохни немного 🙂")
    result = await parse_idea(body.text)
    count(f"user:{user['id']}", "idea")
    return result


@app.post("/api/games")
async def create_game(body: GameParams, user=Depends(auth.current_user)):
    params = body.model_dump()
    theme = _check_params(params)
    check_limit(f"user:{user['id']}", "generate", limit=settings.generations_per_hour, window_s=3600,
                message="Волшебник устал и отдыхает. Попробуй через час или поиграй в игры друзей!")
    result = await generate_game(_prompt_params(params), theme)
    count(f"user:{user['id']}", "generate")  # неудачные попытки лимит не тратят
    return _public(_save_game(user, secrets.token_urlsafe(8), 1, params, result), user)


@app.post("/api/games/{game_id}/edit")
async def edit_game(game_id: str, body: EditIn, user=Depends(auth.current_user)):
    old = _load(game_id)
    if old["authorId"] != user["id"]:
        raise HTTPException(403, "Менять можно только свои игры")
    changes = {k: v for k, v in body.model_dump().items() if v is not None and v != old["params"].get(k)}
    if not changes:
        raise HTTPException(400, "Ничего не изменилось — поменяй хотя бы что-нибудь")
    params = {**old["params"], **changes}
    theme = _check_params(params)
    last = db.query_one("SELECT MAX(version) AS v FROM games WHERE family_id = ?", (old["familyId"],))
    version = (last["v"] or 1) + 1

    if set(changes) == {"difficulty"}:
        # Только сложность — генерация не нужна: меняем стартовую энергию и заново проверяем баланс.
        try:
            game = rebalance_for_difficulty(old["game"], params["difficulty"])
        except GameValidationError:
            game = None
        if game is not None:
            return _public(_save_game(user, old["familyId"], version, params, {"game": game, "provider": old["provider"]}), user)

    check_limit(f"user:{user['id']}", "generate", limit=settings.generations_per_hour, window_s=3600,
                message="Волшебник устал и отдыхает. Попробуй позже!")
    result = await generate_game(_prompt_params(params), theme)
    count(f"user:{user['id']}", "generate")
    return _public(_save_game(user, old["familyId"], version, params, result), user)


@app.post("/api/games/{game_id}/publish")
def publish(game_id: str, user=Depends(auth.current_user)):
    record = _load(game_id)
    if record["authorId"] != user["id"]:
        raise HTTPException(403, "Публиковать можно только свои игры")
    # Повторная проверка перед публикацией: формат и содержание (ФТ-6)
    try:
        rebalance_for_difficulty(record["game"], record["params"].get("difficulty", "normal"))
    except (GameValidationError, KeyError, TypeError):
        raise HTTPException(400, "Эта игра сломана, её нельзя опубликовать")
    moderation = check_many([*(str(v) for v in record["params"].values() if v)])
    game_moderation = check_game(record["game"])
    if not moderation.ok or not game_moderation.ok:
        reasons = moderation.reasons + game_moderation.reasons
        raise HTTPException(400, "Игру нельзя опубликовать: " + ", ".join(dict.fromkeys(reasons)))
    check_and_count(f"user:{user['id']}", "publish", limit=settings.publishes_per_hour, window_s=3600,
                    message="Слишком много публикаций. Попробуй позже!")
    db.execute("UPDATE games SET status='draft', published_at=NULL WHERE family_id = ? AND id != ?", (record["familyId"], game_id))
    db.execute("UPDATE games SET status='published', published_at=? WHERE id = ?", (db.now(), game_id))
    return _public(_load(game_id), user)


@app.get("/api/feed")
def feed(limit: int = 50, user=Depends(auth.current_user)):
    rows = db.query(
        "SELECT g.*, u.nickname FROM games g JOIN users u ON u.id = g.author_id "
        "WHERE g.status = 'published' ORDER BY g.published_at DESC LIMIT ?",
        (max(1, min(limit, 100)),),
    )
    items = []
    for row in rows:
        record = db.game_row_to_dict(row, row["nickname"])
        items.append({
            "id": record["id"], "title": record["game"]["title"], "author": record["author"],
            "version": record["version"], "plays": record["plays"], "theme": _theme_view(record["params"]),
            "hero": record["params"].get("hero"), "goal": record["params"].get("goal"),
            "difficulty": record["params"].get("difficulty"), "mine": row["author_id"] == user["id"],
            "publishedAt": record["publishedAt"], "provider": record["provider"],
        })
    return {"items": items}


@app.get("/api/my-games")
def my_games(user=Depends(auth.current_user)):
    rows = db.query(
        "SELECT g.*, u.nickname FROM games g JOIN users u ON u.id = g.author_id WHERE g.author_id = ? "
        "AND g.version = (SELECT MAX(version) FROM games g2 WHERE g2.family_id = g.family_id) ORDER BY g.created_at DESC",
        (user["id"],),
    )
    return {"items": [{"id": r["id"], "title": json.loads(r["game"])["title"], "version": r["version"], "status": r["status"],
                       "theme": _theme_view(json.loads(r["params"]))} for r in rows]}


@app.get("/api/games/{game_id}")
def get_game(game_id: str, user=Depends(auth.current_user)):
    record = _load(game_id)
    if record["status"] != "published" and record["authorId"] != user["id"]:
        raise HTTPException(404, "Игра не найдена")
    return _public(record, user)


@app.post("/api/games/{game_id}/play")
def count_play(game_id: str, user=Depends(auth.current_user)):
    db.execute("UPDATE games SET plays = plays + 1 WHERE id = ? AND status = 'published' AND author_id != ?", (game_id, user["id"]))
    return {"ok": True}


# ---------- PWA ----------
_frontend = Path(settings.frontend_dir)
if _frontend.exists():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
