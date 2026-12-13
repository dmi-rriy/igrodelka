"""Проверка и «мягкая починка» игры, которую вернул генератор.

Порядок:
  1. extract_json  — достать JSON из ответа модели (модель любит ```json ... ``` и пояснения вокруг).
  2. normalize_game — привести к формату шаблона: обрезать лишнее, ограничить числа, проверить поля.
  3. balance_game   — перебрать все пути (до 27) и убедиться, что есть и победа, и поражение;
                      если нет — попробовать поправить условие победы, иначе отклонить.
Любая неисправимая проблема → GameValidationError → генератор делает повтор.
"""
from __future__ import annotations

import json
import re

import json_repair
from typing import Any

from .engine import DIFFICULTY_ENERGY, outcomes

MAX_TITLE = 70
MAX_SCENE_TEXT = 500
MAX_CHOICE_TEXT = 120
MAX_REACTION = 220
MAX_END_TEXT = 400
MAX_ITEM = 40


class GameValidationError(ValueError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


# ---------- 1. Достаём JSON из текста ----------

def extract_json(text: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        raise GameValidationError(["пустой ответ генератора"])
    cleaned = re.sub(r"```(?:json)?", "", text, flags=re.IGNORECASE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise GameValidationError(["в ответе нет JSON"])
    candidate = cleaned[start : end + 1]
    for attempt in (candidate, re.sub(r",\s*([}\]])", r"\1", candidate)):  # 2-я попытка: убрать висячие запятые
        try:
            data = json.loads(attempt, strict=False)  # strict=False: переносы строк внутри текста допустимы
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    # 3-я попытка: «починка» типичных ошибок моделей — кавычки внутри текста, комментарии, обрезанный конец.
    # Неполную игру всё равно отсеет normalize_game (нужно ровно 3 сцены и все поля).
    try:
        data = json_repair.loads(candidate)
        if isinstance(data, dict) and data:
            return data
    except Exception:  # noqa: BLE001 — библиотека может бросить что угодно на мусоре
        pass
    raise GameValidationError([f"JSON не разбирается: {candidate[:120]!r}…"])


# ---------- 2. Нормализация ----------

def _text(value: Any, limit: int, what: str, problems: list[str]) -> str:
    if not isinstance(value, str) or not value.strip():
        problems.append(f"нет текста: {what}")
        return ""
    value = re.sub(r"(\*\*|__|`)", "", value)  # markdown-выделение модели не нужно в детском интерфейсе
    value = re.sub(r"\s+", " ", value).strip()
    if len(value) > limit:
        cut = value[:limit]
        # обрезаем по концу предложения, если получается
        dot = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
        value = cut[: dot + 1] if dot > limit * 0.5 else cut.rstrip() + "…"
    return value


def _int(value: Any, lo: int, hi: int, default: int = 0) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, number))


def _item(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = re.sub(r"\s+", " ", value).strip().strip(".!").lower()
    return value[:MAX_ITEM] or None


def _key(item: str) -> str:
    return item.lower().replace("ё", "е")


def normalize_game(raw: dict[str, Any], difficulty: str = "normal") -> dict[str, Any]:
    problems: list[str] = []
    if not isinstance(raw, dict):
        raise GameValidationError(["игра — не объект"])

    title = _text(raw.get("title"), MAX_TITLE, "название", problems)

    raw_scenes = raw.get("scenes")
    if not isinstance(raw_scenes, list) or len(raw_scenes) < 3:
        raise GameValidationError(["нужно ровно 3 сцены"])

    scenes = []
    for n, raw_scene in enumerate(raw_scenes[:3], start=1):
        if not isinstance(raw_scene, dict):
            raise GameValidationError([f"сцена {n} — не объект"])
        text = _text(raw_scene.get("text"), MAX_SCENE_TEXT, f"сцена {n}", problems)
        raw_choices = raw_scene.get("choices")
        if not isinstance(raw_choices, list) or len(raw_choices) < 2:
            raise GameValidationError([f"в сцене {n} меньше 2 выборов"])
        choices = []
        for k, raw_choice in enumerate(raw_choices[:3], start=1):
            if not isinstance(raw_choice, dict):
                problems.append(f"сцена {n}, выбор {k} — не объект")
                continue
            effect = raw_choice.get("effect") if isinstance(raw_choice.get("effect"), dict) else {}
            choice = {
                "text": _text(raw_choice.get("text"), MAX_CHOICE_TEXT, f"сцена {n}, выбор {k}", problems),
                "effect": {
                    "energy": _int(effect.get("energy", 0), -2, 2),
                    "stars": _int(effect.get("stars", 0), 0, 2),
                },
            }
            item = _item(effect.get("addItem"))
            if item:
                choice["effect"]["addItem"] = item
            reaction = raw_choice.get("reaction")
            if isinstance(reaction, str) and reaction.strip():
                choice["reaction"] = _text(reaction, MAX_REACTION, "реакция", problems)
            choices.append(choice)
        if len(choices) < 2:
            problems.append(f"в сцене {n} меньше 2 корректных выборов")
        texts = [c["text"].lower() for c in choices]
        if len(set(texts)) != len(texts):
            problems.append(f"в сцене {n} одинаковые варианты")
        if len({json.dumps(c["effect"], sort_keys=True) for c in choices}) == 1:
            problems.append(f"в сцене {n} все выборы ни на что не влияют по-разному")
        scenes.append({"id": n, "text": text, "choices": choices})

    raw_win = raw.get("win") if isinstance(raw.get("win"), dict) else {}
    raw_lose = raw.get("lose") if isinstance(raw.get("lose"), dict) else {}

    # предмет из условия победы ищем среди тех, что можно получить (без учёта регистра и ё/е)
    obtainable = {_key(c["effect"]["addItem"]): c["effect"]["addItem"] for s in scenes for c in s["choices"] if c["effect"].get("addItem")}
    raw_need = raw_win.get("needItems") if isinstance(raw_win.get("needItems"), list) else []
    need_items: list[str] = []
    for value in raw_need[:2]:
        item = _item(value)
        found = obtainable.get(_key(item)) if item else None
        if found and found not in need_items:
            need_items.append(found)  # недостижимые предметы молча выбрасываем — это «починка»

    win = {
        "needItems": need_items,
        "minStars": _int(raw_win.get("minStars", 0), 0, 6),
        "text": _text(raw_win.get("text"), MAX_END_TEXT, "текст победы", problems),
    }
    lose = {"text": _text(raw_lose.get("text"), MAX_END_TEXT, "текст поражения", problems)}

    if problems:
        raise GameValidationError(problems)

    return {
        "title": title,
        "start": {"energy": DIFFICULTY_ENERGY.get(difficulty, 3), "stars": 0, "items": []},
        "scenes": scenes,
        "win": win,
        "lose": lose,
    }


# ---------- 3. Баланс ----------

# Желаемая доля победных путей: игра не должна быть ни невозможной, ни «без проигрыша».
WIN_SHARE_TARGET = {"easy": 0.4, "normal": 0.25, "hard": 0.12}


# Ниже этой доли побед игра считается слишком трудной и генератор пробует ещё раз
MIN_WIN_SHARE = {"easy": 0.3, "normal": 0.2, "hard": 0.1}


def win_share(game: dict[str, Any]) -> float:
    meta = game.get("meta") or {}
    return meta.get("winPaths", 0) / meta["paths"] if meta.get("paths") else 0.0


def min_win_share(difficulty: str) -> float:
    return MIN_WIN_SHARE.get(difficulty, MIN_WIN_SHARE["normal"])


def ease_game(game: dict[str, Any], difficulty: str) -> dict[str, Any]:
    """Слишком трудную игру делаем проходимее без новой генерации (это быстрее повтора на 10–15 с).
    Шаги по очереди, пока доля побед не дойдёт до минимума, а проигрыш остаётся возможным:
      1) снизить требование по звёздам до 0;
      2) если нужно два предмета — оставить один (второй становится бонусом).
    Возвращает новую игру (исходную не меняет)."""
    target = min_win_share(difficulty)
    current = json.loads(json.dumps(game))

    def ok(candidate: dict[str, Any]) -> tuple[bool, dict[str, int]]:
        result = outcomes(candidate)
        return bool(result["win"] and result["lose"]), result

    while current["win"]["minStars"] > 0 and win_share(current) < target:
        trial = json.loads(json.dumps(current))
        trial["win"]["minStars"] -= 1
        valid, result = ok(trial)
        if not valid:
            break
        current = _with_meta(trial, result)
    if win_share(current) < target and len(current["win"]["needItems"]) > 1:
        # оставляем предмет, который встречается в большем числе вариантов (его проще найти)
        counts = {item: sum(c["effect"].get("addItem") == item for s in current["scenes"] for c in s["choices"])
                  for item in current["win"]["needItems"]}
        keep = max(current["win"]["needItems"], key=lambda item: counts[item])
        trial = json.loads(json.dumps(current))
        trial["win"]["needItems"] = [keep]
        valid, result = ok(trial)
        if valid:
            current = _with_meta(trial, result)
            # предмет убрали — возвращаем требование по звёздам, пока игра остаётся проходимой
            while current["win"]["minStars"] < game["win"]["minStars"]:
                trial = json.loads(json.dumps(current))
                trial["win"]["minStars"] += 1
                valid, result = ok(trial)
                if not valid or result["win"] / (result["win"] + result["lose"]) < target:
                    break
                current = _with_meta(trial, result)
    return current


def _difficulty_of(game: dict[str, Any]) -> str:
    energy = game["start"]["energy"]
    return next((d for d, e in DIFFICULTY_ENERGY.items() if e == energy), "normal")


def balance_game(game: dict[str, Any]) -> dict[str, Any]:
    """Гарантирует, что в игре есть хотя бы один путь к победе и хотя бы один к поражению,
    и что победить не слишком трудно для выбранной сложности."""
    result = outcomes(game)
    if result["win"] and result["lose"]:
        return _with_meta(game, _soften(game, result))

    win = game["win"]
    if result["lose"] == 0:
        # Проиграть невозможно — поднимаем планку по звёздам.
        for min_stars in range(win["minStars"] + 1, 7):
            win["minStars"] = min_stars
            result = outcomes(game)
            if result["win"] and result["lose"]:
                return _with_meta(game, result)
    else:
        # Выиграть невозможно — снижаем требования.
        for min_stars in range(win["minStars"] - 1, -1, -1):
            win["minStars"] = min_stars
            result = outcomes(game)
            if result["win"]:
                break
        while not result["win"] and win["needItems"]:
            win["needItems"].pop()
            result = outcomes(game)
        if result["win"] and result["lose"]:
            return _with_meta(game, result)

    raise GameValidationError(["в игре нет одновременно пути к победе и пути к поражению"])


def _soften(game: dict[str, Any], result: dict[str, int]) -> dict[str, int]:
    """Если побед слишком мало — понемногу снижаем minStars, пока остаётся шанс проиграть."""
    target = WIN_SHARE_TARGET[_difficulty_of(game)]
    win = game["win"]
    floor = 1 if win["minStars"] >= 1 else 0  # звёзды должны что-то значить
    while win["minStars"] > floor and result["win"] / (result["win"] + result["lose"]) < target:
        win["minStars"] -= 1
        candidate = outcomes(game)
        if not candidate["lose"]:
            win["minStars"] += 1
            break
        result = candidate
    return result


def _with_meta(game: dict[str, Any], result: dict[str, int]) -> dict[str, Any]:
    game["meta"] = {"paths": result["win"] + result["lose"], "winPaths": result["win"]}
    return game


def validate_llm_output(text: str, difficulty: str = "normal") -> dict[str, Any]:
    return balance_game(normalize_game(extract_json(text), difficulty))


def rebalance_for_difficulty(game: dict[str, Any], difficulty: str) -> dict[str, Any]:
    """Правка без генерации: сменить сложность и заново проверить баланс."""
    clean = {k: v for k, v in game.items() if k != "meta"}
    clean = json.loads(json.dumps(clean))  # глубокая копия
    clean["start"]["energy"] = DIFFICULTY_ENERGY.get(difficulty, 3)
    return balance_game(clean)
