"""Заполнить ленту демонстрационными играми (для видео и очного показа).

Создаёт несколько игроков и публикует от их имени по игре на разные темы — через тот же API,
что и приложение: генерация GigaChat, проверка, модерация, публикация. Сервер должен быть запущен.

    python seed_feed.py                          # локальный сервер http://localhost:8000
    python seed_feed.py https://ваш-адрес        # задеплоенный сервер

Код-картинки у всех демо-игроков одинаковый: 🐶🐱🦊 (первые три картинки).
"""
import sys
import time

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
SECRET = [0, 1, 2]

DEMO = [
    ("Звёздный Ёж", {"theme": "space", "hero": "инопланетянин Зук", "goal": "найти новую планету", "difficulty": "normal"}),
    ("Лисичка", {"theme": "forest", "hero": "лисёнок Рыжик", "goal": "найти дорогу домой", "difficulty": "easy"}),
    ("Морская Звезда", {"theme": "ocean", "hero": "черепашонок Тото", "goal": "проводить китёнка к маме", "difficulty": "normal"}),
    ("Профессор Сова", {"theme": "detective", "hero": "профессор Енот", "goal": "разгадать тайну старого музея", "difficulty": "normal"}),
    ("Фея Мила", {"theme": "kingdom", "hero": "волшебница Мила", "goal": "расколдовать заколдованный сад", "difficulty": "hard"}),
    ("Динозаврик", {"theme": "custom", "themeTitle": "Динозавры", "hero": "динозаврик Гоша",
                    "goal": "найти потерянное яйцо", "idea": "в долине вулканов живут добрые динозавры", "difficulty": "easy"}),
]


def token_for(client: httpx.Client, nickname: str) -> str:
    res = client.post("/api/register", json={"nickname": nickname, "secret": SECRET})
    if res.status_code == 409:  # уже есть — входим
        res = client.post("/api/login", json={"nickname": nickname, "secret": SECRET})
    res.raise_for_status()
    return res.json()["token"]


def main() -> None:
    with httpx.Client(base_url=BASE, timeout=150) as client:
        health = client.get("/api/health").json()
        print(f"Сервер {BASE}: генератор {health['provider']}, готов: {health.get('generatorReady')}")
        if health["provider"] != "gigachat":
            print("⚠️  Генератор не GigaChat (демо-режим) — проверьте backend/.env. Продолжаю всё равно.")
        published = 0
        for nickname, params in DEMO:
            started = time.monotonic()
            try:
                headers = {"Authorization": f"Bearer {token_for(client, nickname)}"}
                res = client.post("/api/games", json=params, headers=headers)
                if res.status_code != 200:
                    print(f"❌ {nickname}: генерация — {res.status_code} {res.json().get('detail')}")
                    continue
                game = res.json()
                res = client.post(f"/api/games/{game['id']}/publish", headers=headers)
                if res.status_code != 200:
                    print(f"❌ {nickname}: публикация — {res.status_code} {res.json().get('detail')}")
                    continue
                published += 1
                print(f"✅ {nickname}: «{game['game']['title']}» ({time.monotonic() - started:.0f} с)")
            except httpx.HTTPError as exc:
                print(f"❌ {nickname}: {type(exc).__name__}: {exc}")
        print(f"\nОпубликовано {published} из {len(DEMO)}. Откройте «Игры друзей» в приложении.")


if __name__ == "__main__":
    main()
