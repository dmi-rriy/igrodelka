"""Интеграционный тест GigaChat-провайдера через НАСТОЯЩИЙ HTTP-путь SDK gigachat.

Поднимаем поддельный GigaChat API (OAuth + /chat/completions) на localhost и проверяем:
что именно отправляет наш код и как он переживает ответы любого качества.
Настоящий ключ не нужен.
"""
import asyncio
import json
import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import generator
from app.config import settings
from app.generator import GenerationError, generate_game, parse_idea
from app.prompts import EXAMPLE_GAME
from app.providers import get_provider
from app.themes import load_themes

from .conftest import set_setting

STATE = {"mode": "ok", "requests": []}
fake = FastAPI()


@fake.post("/api/v2/oauth")
async def oauth(request: Request):
    STATE["requests"].append({"oauth": (await request.body()).decode(), "auth": request.headers.get("authorization"),
                              "rquid": request.headers.get("rquid")})
    return {"access_token": "fake-token", "expires_at": int(time.time() * 1000) + 30 * 60 * 1000}


@fake.post("/v1/chat/completions")
async def chat(request: Request):
    body = await request.json()
    STATE["requests"].append({"chat": body, "auth": request.headers.get("authorization")})
    mode = STATE["mode"]
    if mode in ("401", "500"):
        return JSONResponse({"status": int(mode), "message": "fake"}, status_code=int(mode))
    content, finish = json.dumps(EXAMPLE_GAME, ensure_ascii=False), "stop"
    if mode == "fenced":
        content = "Вот игра!\n```json\n" + content + "\n```\nУдачи!"
    elif mode == "broken":
        content = "Не могу { сломано"
    elif mode == "blacklist":
        content, finish = "Не люблю менять тему разговора.", "blacklist"
    if "Фраза ребёнка" in body["messages"][-1]["content"]:
        content = json.dumps({"theme_id": "ocean", "theme_title": "Подводный мир", "hero": "кит Гоша", "goal": "найти маму"}, ensure_ascii=False)
    return {"choices": [{"message": {"role": "assistant", "content": content}, "index": 0, "finish_reason": finish}],
            "created": int(time.time()), "model": "GigaChat-2-Max:fake", "object": "chat.completion",
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


@pytest.fixture(scope="module")
def fake_gigachat():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(fake, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture()
def gigachat(fake_gigachat, client):
    saved = {k: getattr(settings, k) for k in ("llm_provider", "gigachat_credentials", "gigachat_base_url", "gigachat_auth_url", "generation_timeout_s")}
    set_setting("llm_provider", "gigachat")
    set_setting("gigachat_credentials", "ZmFrZTpmYWtl")
    set_setting("gigachat_base_url", f"{fake_gigachat}/v1")
    set_setting("gigachat_auth_url", f"{fake_gigachat}/api/v2/oauth")
    set_setting("generation_timeout_s", 10.0)
    get_provider.cache_clear()
    generator._semaphore = None
    STATE["mode"], STATE["requests"] = "ok", []
    yield
    for k, v in saved.items():
        set_setting(k, v)
    get_provider.cache_clear()


def run(coro):
    return asyncio.run(coro)


def space():
    return {"theme": "space", "hero": "робот Бип", "goal": "найти планету", "difficulty": "normal"}


def test_request_format(gigachat):
    result = run(generate_game(space(), load_themes()["space"]))
    assert result["provider"] == "gigachat" and result["attempts"] == 1
    oauth = next(r for r in STATE["requests"] if "oauth" in r)
    assert oauth["oauth"] == "scope=GIGACHAT_API_PERS" and oauth["auth"] == "Basic ZmFrZTpmYWtl" and oauth["rquid"]
    chat = next(r for r in STATE["requests"] if "chat" in r)
    body = chat["chat"]
    assert chat["auth"] == "Bearer fake-token"
    assert body["model"] == settings.gigachat_model
    assert body["profanity_check"] is True
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert "робот Бип" in body["messages"][1]["content"] and "найти планету" in body["messages"][1]["content"]


def test_fenced_json_accepted(gigachat):
    STATE["mode"] = "fenced"
    assert run(generate_game(space(), load_themes()["space"]))["attempts"] == 1


@pytest.mark.parametrize("mode,calls", [("broken", 3), ("blacklist", 3), ("500", 3), ("401", 1)])
def test_failures_handled(gigachat, mode, calls):
    STATE["mode"] = mode
    with pytest.raises(GenerationError) as err:
        run(generate_game(space(), load_themes()["space"]))
    assert err.value.status == 503
    assert sum(1 for r in STATE["requests"] if "chat" in r) == calls  # 401 — без бесполезных повторов


def test_parse_idea_via_gigachat(gigachat):
    result = run(parse_idea("хочу игру про кита, который ищет маму"))
    assert result == {"theme": "ocean", "themeTitle": "Подводный мир", "hero": "кит Гоша", "goal": "найти маму",
                      "idea": "хочу игру про кита, который ищет маму"}


def test_full_api_cycle_with_gigachat(gigachat, client):
    from .conftest import register

    h = register(client, "ГигаТестер")
    res = client.post("/api/games", json=space(), headers=h)
    assert res.status_code == 200 and res.json()["provider"] == "gigachat"
    assert client.get("/api/health").json()["provider"] == "gigachat"
