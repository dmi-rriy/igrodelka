from __future__ import annotations

from typing import Any, Protocol


class ProviderError(RuntimeError):
    """Сбой внешнего API (сеть, авторизация, лимиты). Генератор сделает повтор."""


class Provider(Protocol):
    name: str

    async def generate_game_text(self, params: dict[str, Any], theme: dict[str, Any] | None) -> str:
        """Вернуть сырой текст ответа модели (ожидается JSON игры)."""

    async def parse_idea_text(self, text: str, themes: list[dict[str, Any]]) -> str:
        """Вернуть сырой текст ответа модели (ожидается JSON {theme_id, theme_title, hero, goal})."""
