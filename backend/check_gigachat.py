"""Быстрая проверка, что GigaChat подключён и генерирует корректные игры.

Запуск (из папки backend, после заполнения .env):
    python check_gigachat.py            # 2 разные игры
    python check_gigachat.py 5          # 5 игр — посмотреть, как часто нужен повтор
"""
import asyncio
import json
import sys
import time

from app.config import settings
from app.generator import GenerationError, generate_game
from app.providers import get_provider
from app.themes import load_themes

IDEAS = [
    {"theme": "space", "hero": "робот Бип", "goal": "подготовить экспедицию"},
    {"theme": "ocean", "hero": "осьминожка Окта", "goal": "найти затонувший клад"},
    {"theme": "forest", "hero": "ёжик Колючка", "goal": "разбудить весну"},
    {"theme": "kingdom", "hero": "маленький дракон Искра", "goal": "помириться с рыцарем"},
    {"theme": "detective", "hero": "пёс-детектив Шарик", "goal": "найти пропавший торт"},
]


async def main(count: int) -> None:
    provider = get_provider()
    print(f"Провайдер: {provider.name}  модель: {settings.gigachat_model if provider.name == 'gigachat' else '-'}")
    if provider.name != "gigachat":
        print("⚠️  Ключ не задан: заполните GIGACHAT_CREDENTIALS в backend/.env (см. .env.example)")
    ok = 0
    for i in range(count):
        params = {**IDEAS[i % len(IDEAS)], "difficulty": "normal"}
        started = time.monotonic()
        try:
            result = await generate_game(params, load_themes()[params["theme"]])
        except GenerationError as exc:
            print(f"\n❌ {params['hero']}: {exc}")
            for detail in exc.details:
                print("   -", detail)
            continue
        ok += 1
        game = result["game"]
        print(f"\n✅ «{game['title']}» — {time.monotonic() - started:.1f} с, попыток: {result['attempts']}, "
              f"путей к победе: {game['meta']['winPaths']} из {game['meta']['paths']}")
        print("   Сцена 1:", game["scenes"][0]["text"][:160])
        print("   Чтобы победить:", json.dumps(game["win"], ensure_ascii=False))
    print(f"\nИтого: {ok} из {count} игр сгенерировано успешно")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 2))
