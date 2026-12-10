"""Провайдеры генерации. Чтобы подключить другой API (YandexGPT, OpenAI-совместимый и т.д.),
напишите класс с методами generate_game_text / parse_idea_text и добавьте его в get_provider()."""
from __future__ import annotations

from functools import lru_cache

from ..config import settings
from .base import Provider


@lru_cache(maxsize=1)
def get_provider() -> Provider:
    name = settings.llm_provider
    if name == "auto":
        name = "gigachat" if settings.gigachat_credentials else "mock"
    if name == "gigachat":
        from .gigachat_provider import GigaChatProvider

        return GigaChatProvider()
    from .mock_provider import MockProvider

    return MockProvider()
