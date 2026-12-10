"""Базовая проверка содержания (ФТ-6).

Запрещаем:
  * личные контакты: телефоны, e-mail, @ники, мессенджеры, просьбы «напиши/позвони мне»;
  * внешние ссылки и домены;
  * слова из стоп-листа banned_words.txt (мат, взрослые темы, жестокость).
Стоп-лист проверяется по «нормализованному» тексту: латиница-двойники → кириллица,
0→о, 3→з, удаление точек/звёздочек внутри слов, сжатие повторов букв («бляяя» → «бля»).
Для демо этого достаточно (так сказано в кейсе); для продакшна нужна ещё ML-модерация.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from .config import settings

PHONE_RE = re.compile(r"(?:\+?\d[\s\-().]{0,2}){7,}")
EMAIL_RE = re.compile(r"[\w.+-]+\s*(?:@|\(at\)|\[at\])\s*[\w-]+\s*\.\s*[a-zа-я]{2,}", re.IGNORECASE)
URL_RE = re.compile(
    r"(https?://|www\.|\b[\w-]+\s?\.\s?(ru|рф|com|net|org|io|me|su|info|xyz|online|site|tk|gg|ly|cc|link|app|dev|pro)\b)",
    re.IGNORECASE,
)
HANDLE_RE = re.compile(r"(?<![\w.])@[\w_]{3,}")
CONTACT_WORDS = [
    "телеграм", "телеграмм", "тг канал", "t.me", "telegram", "whatsapp", "ватсап", "вотсап", "вацап",
    "viber", "вайбер", "вконтакте", "vk.com", "instagram", "инстаграм", "инста", "discord", "дискорд",
    "tiktok", "тикток", "max мессенджер", "snapchat",
    "мой номер", "мой телефон", "номер телефона", "мой адрес", "где ты живешь", "где ты живёшь",
    "напиши мне", "позвони мне", "добавь меня", "скинь фото", "пришли фото", "скинь адрес",
    "мой пароль", "твой пароль",
]

_LOOKALIKE = str.maketrans({
    "a": "а", "b": "в", "e": "е", "k": "к", "m": "м", "h": "н", "o": "о", "p": "р", "c": "с",
    "t": "т", "y": "у", "x": "х", "u": "и", "r": "г", "0": "о", "3": "з", "4": "ч", "6": "б",
    "@": "а", "ё": "е",
})


def _collapse(text: str) -> str:
    return re.sub(r"([^*#])\1+", r"\1", text)  # повторы букв сжимаем, звёздочки-маски — нет


def normalize_for_words(text: str) -> str:
    """Текст для проверки по стоп-листу (кириллица)."""
    text = text.lower()
    text = re.sub(r"(?<=\w)[.\-_~'`]+(?=\w)", "", text)  # х.у.й, б-л-я → убрать разделители
    text = text.translate(_LOOKALIKE)
    return _collapse(text)


@dataclass
class ModerationResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    matches: list[str] = field(default_factory=list)  # что именно сработало — только для логов, ребёнку не показываем

    def message(self) -> str:
        return "Так нельзя: " + ", ".join(dict.fromkeys(self.reasons)) + ". Исправь, пожалуйста 🙂"


MASK_CHARS = "*#"


@lru_cache(maxsize=1)
def _banned_words() -> list[tuple[str, bool]]:
    """(слово, точное?) — для проверки слов со звёздочками: «с*ка», «б**дь»."""
    path = Path(settings.banned_words_path)
    if not path.exists():
        return []
    out = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip().lower()
        if line:
            out.append((_collapse(line.lstrip("=").replace("ё", "е")), line.startswith("=")))
    return out


def _masked_hit(norm_text: str) -> str | None:
    """Слова, где буквы заменены звёздочками: «с*ка», «б**дь».
    Звёздочки по краям слова — это markdown-выделение (**Ура!**), а не маскировка: их отбрасываем.
    Первая буква должна быть настоящей, масок — не больше двух и не больше половины слова."""
    for raw in re.findall(r"[\w*#]+", norm_text):
        token = raw.strip(MASK_CHARS)
        masks = sum(token.count(c) for c in MASK_CHARS)
        if not masks or masks > 2 or masks * 2 > len(token):
            continue
        for word, exact in _banned_words():
            if (exact and len(token) != len(word)) or len(token) < len(word):
                continue
            if all(t in MASK_CHARS or t == w for t, w in zip(token, word)):
                return f"{token}≈{word}"
    return None


@lru_cache(maxsize=1)
def _banned_patterns() -> tuple[list[re.Pattern], list[re.Pattern]]:
    """Строки файла: `корень` — запрещено слово, начинающееся с корня; `=слово` — только точное слово.
    Латинские слова проверяются по исходному тексту, кириллические — по нормализованному."""
    cyr, lat = [], []
    path = Path(settings.banned_words_path)
    if not path.exists():
        return cyr, lat
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip().lower()
        if not line:
            continue
        exact = line.startswith("=")
        word = line.lstrip("=")
        is_latin = bool(re.fullmatch(r"[a-z ]+", word))
        if not is_latin:
            word = _collapse(word.replace("ё", "е"))
        pattern = re.compile(r"(?<![\w])" + re.escape(word) + (r"(?![\w])" if exact else ""))
        (lat if is_latin else cyr).append(pattern)
    return cyr, lat


def check_text(text: str) -> ModerationResult:
    reasons: list[str] = []
    if not text:
        return ModerationResult(True)
    low = text.lower()
    if PHONE_RE.search(text):
        reasons.append("номера телефонов")
    if EMAIL_RE.search(text):
        reasons.append("электронная почта")
    if URL_RE.search(text):
        reasons.append("ссылки на сайты")
    if HANDLE_RE.search(text):
        reasons.append("ники из соцсетей")
    if any(word in low for word in CONTACT_WORDS):
        reasons.append("контакты и мессенджеры")
    cyr, lat = _banned_patterns()
    norm = normalize_for_words(text)
    matches = [m.group(0) for p in cyr if (m := p.search(norm))] + [m.group(0) for p in lat if (m := p.search(low))]
    masked = _masked_hit(norm)
    if masked:
        matches.append(masked)
    if matches:
        reasons.append("грубые или недетские слова")
    return ModerationResult(not reasons, reasons, matches)


def check_many(texts: Iterable[str]) -> ModerationResult:
    reasons: list[str] = []
    matches: list[str] = []
    for text in texts:
        result = check_text(text or "")
        reasons.extend(result.reasons)
        matches.extend(result.matches)
    return ModerationResult(not reasons, list(dict.fromkeys(reasons)), matches)


def game_texts(game: dict[str, Any]) -> list[str]:
    texts = [game.get("title", "")]
    for scene in game.get("scenes", []):
        texts.append(scene.get("text", ""))
        for choice in scene.get("choices", []):
            texts += [choice.get("text", ""), choice.get("reaction", ""), choice.get("effect", {}).get("addItem") or ""]
    texts += [game.get("win", {}).get("text", ""), game.get("lose", {}).get("text", "")]
    texts += game.get("win", {}).get("needItems", [])
    return texts


def check_game(game: dict[str, Any]) -> ModerationResult:
    return check_many(game_texts(game))
