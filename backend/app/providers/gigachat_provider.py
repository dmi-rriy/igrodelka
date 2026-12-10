"""GigaChat через официальный SDK (pip install gigachat).

Нужны переменные окружения (см. backend/.env.example):
  GIGACHAT_CREDENTIALS    — ключ авторизации из личного кабинета Studio;
  GIGACHAT_SCOPE          — GIGACHAT_API_PERS для физлиц;
  GIGACHAT_MODEL          — GigaChat-2 (Lite) | GigaChat-2-Pro | GigaChat-2-Max;
  GIGACHAT_CA_BUNDLE_FILE — путь к russian_trusted_root_ca_pem.crt (сертификат НУЦ Минцифры с gosuslugi.ru/crt).
                            Он ДОБАВЛЯЕТСЯ к стандартным сертификатам (certifi), а не заменяет их.
  GIGACHAT_VERIFY_SSL_CERTS=false — только для локальной разработки, если сертификата нет.
"""
from __future__ import annotations

import ssl
from typing import Any

import certifi
from gigachat import GigaChat
from gigachat.exceptions import AuthenticationError, BadRequestError, ForbiddenError, NotFoundError

from ..config import settings
from ..prompts import IDEA_SYSTEM_PROMPT, SYSTEM_PROMPT, idea_user_prompt, user_prompt
from .base import ProviderError


def _ssl_context(extra_ca_file: str) -> ssl.SSLContext:
    """Стандартные корневые сертификаты + сертификат Минцифры.
    Если передать SDK только ca_bundle_file, httpx будет доверять ТОЛЬКО этому файлу."""
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        context.load_verify_locations(cafile=extra_ca_file)
    except (FileNotFoundError, ssl.SSLError) as exc:
        raise ProviderError(f"Не удалось загрузить сертификат {extra_ca_file}: {exc}") from exc
    return context


class GigaChatProvider:
    name = "gigachat"

    def __init__(self) -> None:
        kwargs: dict[str, Any] = dict(
            credentials=settings.gigachat_credentials,
            scope=settings.gigachat_scope,
            model=settings.gigachat_model,
            verify_ssl_certs=settings.gigachat_verify_ssl,
            timeout=settings.generation_timeout_s,
        )
        if settings.gigachat_base_url:
            kwargs["base_url"] = settings.gigachat_base_url
        if settings.gigachat_auth_url:
            kwargs["auth_url"] = settings.gigachat_auth_url
        self.client = None
        self.init_error: str | None = None
        try:
            if settings.gigachat_ca_bundle and settings.gigachat_verify_ssl:
                kwargs["ssl_context"] = _ssl_context(settings.gigachat_ca_bundle)
            self.client = GigaChat(**kwargs)
        except Exception as exc:  # приложение должно открываться даже при ошибке настройки — ошибку покажем при генерации
            self.init_error = f"GigaChat не настроен: {exc}"

    async def _ask(self, system: str, user: str, temperature: float, max_tokens: int) -> str:
        if self.client is None:
            raise ProviderError(self.init_error or "GigaChat не настроен", retryable=False)
        payload = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "profanity_check": True,  # встроенная цензура GigaChat — второй уровень защиты поверх moderation.py
        }
        try:
            response = await self.client.achat(payload)
        except (AuthenticationError, ForbiddenError, NotFoundError, BadRequestError) as exc:
            # неверный ключ / scope / имя модели — повторять бессмысленно
            raise ProviderError(f"GigaChat: {type(exc).__name__} (проверьте ключ, scope и модель): {exc}", retryable=False) from exc
        except Exception as exc:  # сеть, 429, 5xx — всё превращаем в понятную ошибку провайдера
            raise ProviderError(f"GigaChat: {type(exc).__name__}: {exc}") from exc
        try:
            choice = response.choices[0]
        except (AttributeError, IndexError, TypeError) as exc:
            raise ProviderError("GigaChat: пустой ответ") from exc
        if getattr(choice, "finish_reason", None) == "blacklist":
            # сработал встроенный фильтр GigaChat — считаем ответ негодным
            raise ProviderError("GigaChat: ответ заблокирован фильтром")
        return getattr(choice.message, "content", None) or ""

    async def generate_game_text(self, params: dict[str, Any], theme: dict[str, Any] | None) -> str:
        return await self._ask(SYSTEM_PROMPT, user_prompt(params, theme), settings.gigachat_temperature, 2500)

    async def parse_idea_text(self, text: str, themes: list[dict[str, Any]]) -> str:
        return await self._ask(IDEA_SYSTEM_PROMPT, idea_user_prompt(text, themes), 0.2, 300)
