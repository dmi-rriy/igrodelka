"""GigaChat через официальный SDK (pip install gigachat).

Нужны переменные окружения (см. backend/.env.example):
  GIGACHAT_CREDENTIALS — ключ авторизации из личного кабинета Studio;
  GIGACHAT_SCOPE       — GIGACHAT_API_PERS для физлиц;
  GIGACHAT_MODEL       — например GigaChat-2 (Lite) или GigaChat-2-Max;
  GIGACHAT_CA_BUNDLE_FILE — путь к сертификату НУЦ Минцифры (или GIGACHAT_VERIFY_SSL_CERTS=false только для разработки).
"""
from __future__ import annotations

from typing import Any

from gigachat import GigaChat

from ..config import settings
from ..prompts import IDEA_SYSTEM_PROMPT, SYSTEM_PROMPT, idea_user_prompt, user_prompt
from .base import ProviderError


class GigaChatProvider:
    name = "gigachat"

    def __init__(self) -> None:
        if not settings.gigachat_credentials:
            raise ProviderError("Не задан GIGACHAT_CREDENTIALS")
        kwargs: dict[str, Any] = dict(
            credentials=settings.gigachat_credentials,
            scope=settings.gigachat_scope,
            model=settings.gigachat_model,
            verify_ssl_certs=settings.gigachat_verify_ssl,
            timeout=settings.generation_timeout_s,
        )
        if settings.gigachat_ca_bundle:
            kwargs["ca_bundle_file"] = settings.gigachat_ca_bundle
        self.client = GigaChat(**kwargs)

    async def _ask(self, system: str, user: str, temperature: float, max_tokens: int) -> str:
        payload = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            response = await self.client.achat(payload)
        except Exception as exc:  # сеть, 401, 429, 5xx — всё превращаем в понятную ошибку провайдера
            raise ProviderError(f"GigaChat: {type(exc).__name__}: {exc}") from exc
        try:
            choice = response.choices[0]
        except (AttributeError, IndexError) as exc:
            raise ProviderError("GigaChat: пустой ответ") from exc
        if getattr(choice, "finish_reason", None) == "blacklist":
            # сработал встроенный фильтр GigaChat — считаем ответ негодным
            raise ProviderError("GigaChat: ответ заблокирован фильтром")
        return choice.message.content or ""

    async def generate_game_text(self, params: dict[str, Any], theme: dict[str, Any] | None) -> str:
        return await self._ask(SYSTEM_PROMPT, user_prompt(params, theme), settings.gigachat_temperature, 2000)

    async def parse_idea_text(self, text: str, themes: list[dict[str, Any]]) -> str:
        return await self._ask(IDEA_SYSTEM_PROMPT, idea_user_prompt(text, themes), 0.2, 200)
