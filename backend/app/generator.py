"""Оркестрация генерации: очередь → вызов модели с таймаутом → проверка → повтор.

Приложение никогда не падает из-за модели: любая проблема превращается в GenerationError
с понятным ребёнку сообщением, а интерфейс показывает кнопку «Попробовать ещё».
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from .config import settings
from .moderation import check_game, check_many
from .providers import get_provider
from .providers.base import ProviderError
from .providers.mock_provider import MockProvider
from .themes import load_themes, public_themes
from .validator import GameValidationError, extract_json, validate_llm_output

log = logging.getLogger("igrodelka.generator")
_semaphore: asyncio.Semaphore | None = None


def _sem() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(max(1, settings.llm_concurrency))
    return _semaphore


class GenerationError(RuntimeError):
    """status=503 + retry — сбой генератора (покажем «Попробовать ещё»);
    status=400 — проблема во вводе ребёнка (повтор не поможет, нужно исправить текст)."""

    def __init__(self, message: str, details: list[str] | None = None, busy: bool = False, status: int = 503):
        super().__init__(message)
        self.details = details or []
        self.busy = busy
        self.status = status


async def _call_limited(coro_factory):
    """Вызов модели через очередь (у физлиц GigaChat — один поток) и с таймаутом."""
    try:
        await asyncio.wait_for(_sem().acquire(), timeout=settings.queue_wait_s)
    except asyncio.TimeoutError as exc:
        raise GenerationError("Сейчас очень много желающих. Попробуй через минутку!", busy=True) from exc
    try:
        return await asyncio.wait_for(coro_factory(), timeout=settings.generation_timeout_s)
    finally:
        _sem().release()


async def generate_game(params: dict[str, Any], theme: dict[str, Any] | None) -> dict[str, Any]:
    provider = get_provider()
    problems: list[str] = []
    started = time.monotonic()
    for attempt in range(1, settings.generation_attempts + 1):
        elapsed = time.monotonic() - started
        if attempt > 1 and elapsed + settings.generation_timeout_s > settings.generation_total_budget_s:
            problems.append(f"общий лимит времени {settings.generation_total_budget_s:.0f} с исчерпан")
            break
        try:
            text = await _call_limited(lambda: provider.generate_game_text(params, theme))
            game = validate_llm_output(text, params.get("difficulty", "normal"))
            moderation = check_game(game)
            if not moderation.ok:
                raise GameValidationError([f"модерация: {', '.join(moderation.reasons)}"])
            log.info("generated ok: provider=%s attempt=%s %.1fs", provider.name, attempt, time.monotonic() - started)
            return {"game": game, "provider": provider.name, "attempts": attempt}
        except asyncio.TimeoutError:
            problems.append(f"попытка {attempt}: таймаут {settings.generation_timeout_s:.0f} с")
        except ProviderError as exc:
            problems.append(f"попытка {attempt}: {exc}")
            log.warning("generation problem: %s", problems[-1])
            if not exc.retryable:
                break
            if attempt < settings.generation_attempts:
                await asyncio.sleep(min(2.0 * attempt, 4.0))
            continue
        except GameValidationError as exc:
            problems.append(f"попытка {attempt}: {exc}")
        log.warning("generation problem: %s", problems[-1])
    raise GenerationError("Волшебник задумался и не смог придумать игру. Попробуй ещё раз!", problems)


async def parse_idea(text: str) -> dict[str, Any]:
    """Фраза ребёнка (голос или текст) → тема, герой, цель."""
    moderation = check_many([text])
    if not moderation.ok:
        raise GenerationError(moderation.message(), status=400)
    themes = public_themes()
    provider = get_provider()
    data: dict[str, Any] | None = None
    for _ in range(2):
        try:
            raw = await _call_limited(lambda: provider.parse_idea_text(text, themes))
            candidate = extract_json(raw)
            if all(isinstance(candidate.get(k), str) and candidate[k].strip() for k in ("theme_id", "hero", "goal")):
                data = candidate
                break
        except (asyncio.TimeoutError, ProviderError, GameValidationError) as exc:
            log.warning("idea parse problem: %s", exc)
        except GenerationError:
            raise
    if data is None:
        # запасной разбор по ключевым словам, чтобы голосовой ввод работал даже при сбое модели
        data = json.loads(await MockProvider().parse_idea_text(text, themes))
    theme_id = data["theme_id"] if data["theme_id"] in load_themes() else "custom"
    result = {
        "theme": theme_id,
        "themeTitle": (load_themes()[theme_id]["title"] if theme_id != "custom" else str(data.get("theme_title") or "Моя тема"))[:40],
        "hero": data["hero"].strip()[:40],
        "goal": data["goal"].strip()[:80],
        "idea": text.strip()[:200],
    }
    if not check_many(result.values()).ok:
        raise GenerationError("Давай придумаем идею по-другому 🙂", status=400)
    return result
