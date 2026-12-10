"""Темы игр лежат в backend/themes/*.json и отделены от кода и интерфейса (ФТ-7).
Чтобы добавить тему — положите новый JSON-файл и перезапустите сервер. Код менять не нужно."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import settings

REQUIRED = ("id", "title", "emoji", "heroes", "goals", "prompt_hint")


@lru_cache(maxsize=1)
def load_themes() -> dict[str, dict[str, Any]]:
    themes: dict[str, dict[str, Any]] = {}
    for path in sorted(Path(settings.themes_dir).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        missing = [key for key in REQUIRED if key not in data]
        if missing:
            raise ValueError(f"Тема {path.name}: нет полей {missing}")
        themes[data["id"]] = data
    if not themes:
        raise ValueError(f"В {settings.themes_dir} нет ни одной темы")
    return themes


def public_themes() -> list[dict[str, Any]]:
    """То, что видит интерфейс (без служебного поля mock)."""
    return [{k: v for k, v in t.items() if k != "mock"} for t in load_themes().values()]


def get_theme(theme_id: str | None) -> dict[str, Any] | None:
    return load_themes().get(theme_id or "")
