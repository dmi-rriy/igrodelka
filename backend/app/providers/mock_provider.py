"""Офлайн-генератор из шаблонов — для разработки, тестов и работы без ключа GigaChat.

Это НЕ нейросеть: он собирает квест из словаря темы (поле "mock" в themes/*.json),
героя и цели. Интерфейс помечает такие игры значком «демо-генератор».
MOCK_BROKEN=true — имитировать сломанный ответ (для проверки обработки сбоев).
MOCK_DELAY_S=2   — имитировать долгую генерацию (для проверки очереди).
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import time
from typing import Any

from ..themes import load_themes

GENERIC = {
    "places": ["таинственная тропинка", "старый мост", "высокая башня", "тихая долина"],
    "items": ["волшебный ключ", "карта сокровищ", "фонарик", "компас"],
    "obstacles": ["запертая дверь", "густой туман", "крутой обрыв", "хитрая загадка"],
    "helpers": ["мудрая сова", "весёлый гном", "добрый великан", "говорящий кот"],
}


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


class MockProvider:
    name = "mock"

    async def generate_game_text(self, params: dict[str, Any], theme: dict[str, Any] | None) -> str:
        delay = float(os.getenv("MOCK_DELAY_S", "0") or 0)  # имитация долгой генерации (для нагрузочной проверки)
        if delay:
            await asyncio.sleep(delay)
        if os.getenv("MOCK_BROKEN", "").lower() in {"1", "true", "yes"}:
            return "Извините, я не могу придумать игру {битый json"
        seed = f"{params.get('theme')}|{params.get('hero')}|{params.get('goal')}|{params.get('idea')}|{time.time_ns()}"
        rnd = random.Random(seed)
        vocab = (theme or {}).get("mock") or GENERIC
        hero = params.get("hero") or "герой"
        goal = params.get("goal") or "найти сокровище"
        idea = params.get("idea")
        place1, place2, place3 = rnd.sample(vocab["places"], 3)
        item = rnd.choice(vocab["items"])
        obstacle1, obstacle2 = rnd.sample(vocab["obstacles"], 2)
        helper = rnd.choice(vocab["helpers"])
        intro = f"Однажды {hero} решил(а) {goal}." + (f" А ещё: {idea}." if idea else "")

        game = {
            "title": f"{_cap(hero)}: {goal}",
            "scenes": [
                {
                    "text": f"{intro} Путь начинается у места под названием {place1}. Рядом блестит {item}, но добраться туда мешает {obstacle1}.",
                    "choices": [
                        {"text": f"Добыть: {item}", "effect": {"energy": -1, "addItem": item}, "reaction": f"Получилось! Теперь в рюкзаке есть {item}."},
                        {"text": f"Позвать на помощь: {helper}", "effect": {"stars": 1}, "reaction": f"{_cap(helper)} пришёл и подарил звезду за дружелюбие."},
                        {"text": "Пройти мимо", "effect": {"energy": 1}, "reaction": "Сил прибавилось, но вдруг эта вещь была нужна?"},
                    ],
                },
                {
                    "text": f"Дальше дорога ведёт через {place2}. Впереди {obstacle2}!",
                    "choices": [
                        {"text": "Идти напрямик", "effect": {"energy": -1, "stars": 2}, "reaction": "Было трудно, но очень смело!"},
                        {"text": "Поискать обходной путь", "effect": {"stars": 1}, "reaction": "Дольше, зато спокойнее."},
                    ],
                },
                {
                    "text": f"Цель совсем близко — это {place3}. Осталось сделать последний шаг, чтобы {goal}.",
                    "choices": [
                        {"text": "Подумать и действовать осторожно", "effect": {"stars": 1}, "reaction": "Отличная мысль!"},
                        {"text": "Торопиться изо всех сил", "effect": {"energy": -2, "stars": 1}, "reaction": "Ох, сил осталось совсем мало…"},
                        {"text": f"Вернуться за предметом: {item}", "effect": {"energy": -1, "addItem": item}, "reaction": "Лучше поздно, чем никогда!"},
                    ],
                },
            ],
            "win": {"needItems": [item], "minStars": rnd.choice([1, 2]), "text": f"Ура! {_cap(hero)} смог(ла) {goal}. Это настоящая победа!"},
            "lose": {"text": f"{_cap(hero)} устал(а) и вернулся домой. Попробуй ещё раз — в этот раз всё получится!"},
        }
        rnd.shuffle(game["scenes"][0]["choices"])
        rnd.shuffle(game["scenes"][1]["choices"])
        rnd.shuffle(game["scenes"][2]["choices"])
        return json.dumps(game, ensure_ascii=False)

    async def parse_idea_text(self, text: str, themes: list[dict[str, Any]]) -> str:
        low = text.lower()
        keywords = {
            "space": ["космос", "ракет", "планет", "звезд", "звёзд", "робот", "инопланет"],
            "forest": ["лес", "лис", "ёж", "еж", "заяц", "зайч", "сов", "медвед", "грибы"],
            "kingdom": ["замок", "принцесс", "рыцар", "дракон", "корол", "фея", "волшеб"],
            "detective": ["детектив", "сыщик", "загадк", "тайн", "пропал", "улик"],
            "ocean": ["море", "океан", "рыб", "кит", "осьминог", "подвод", "клад"],
        }
        theme_id = next((tid for tid, words in keywords.items() if any(w in low for w in words) and tid in load_themes()), "custom")
        theme = load_themes().get(theme_id)
        hero = next((h["title"] for h in (theme or {}).get("heroes", []) if any(len(w) > 3 and w[:4] in low for w in h["title"].split())), None)
        # цель: та, чьё ключевое слово (по корню из 4 букв) встречается во фразе; иначе первая цель темы
        goals = (theme or {}).get("goals", [])
        goal = next((g["title"] for g in goals if any(len(w) > 3 and w[:4] in low for w in g["title"].split())), None)
        return json.dumps(
            {
                "theme_id": theme_id,
                "theme_title": theme["title"] if theme else "Моя тема",
                "hero": hero or (theme["heroes"][0]["title"] if theme else "смелый герой"),
                "goal": goal or (goals[0]["title"] if goals else "исполнить свою мечту"),
            },
            ensure_ascii=False,
        )
