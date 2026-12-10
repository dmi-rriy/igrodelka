"""Быстрая проверка, что GigaChat подключён и генерирует корректные игры.

Запуск (из папки backend, после заполнения .env):
    python check_gigachat.py            # 2 разные игры
    python check_gigachat.py 5          # 5 игр — посмотреть, как часто нужен повтор
    python check_gigachat.py 3 --full   # показать игры целиком: все сцены, варианты, последствия
    python check_gigachat.py --models   # какие модели доступны вашему ключу
    GIGACHAT_MODEL=GigaChat-2-Pro python check_gigachat.py 3   # сравнить с другой моделью
"""
import asyncio
import sys
import time

from app.config import settings
from app.generator import GenerationError, generate_game
from app.providers import get_provider
from app.themes import load_themes
from app.validator import win_share

IDEAS = [
    {"theme": "space", "hero": "робот Бип", "goal": "подготовить экспедицию"},
    {"theme": "ocean", "hero": "осьминожка Окта", "goal": "найти затонувший клад"},
    {"theme": "forest", "hero": "ёжик Колючка", "goal": "разбудить весну"},
    {"theme": "kingdom", "hero": "маленький дракон Искра", "goal": "помириться с рыцарем"},
    {"theme": "detective", "hero": "пёс-детектив Шарик", "goal": "найти пропавший торт"},
]


def effect_text(effect: dict) -> str:
    parts = []
    if effect.get("energy"):
        parts.append(f"⚡{effect['energy']:+d}")
    if effect.get("stars"):
        parts.append(f"⭐+{effect['stars']}")
    if effect.get("addItem"):
        parts.append(f"🎒+{effect['addItem']}")
    return " ".join(parts) or "—"


def print_full(game: dict) -> None:
    print(f"   Старт: ⚡{game['start']['energy']}")
    for scene in game["scenes"]:
        print(f"   [{scene['id']}] {scene['text']}")
        for i, choice in enumerate(scene["choices"], 1):
            print(f"       {i}) {choice['text']}  →  {effect_text(choice['effect'])}")
    win = game["win"]
    print(f"   Победа: предметы {win['needItems'] or '—'}, звёзд ≥ {win['minStars']} — «{win['text']}»")
    print(f"   Поражение: «{game['lose']['text']}»")


async def list_models() -> None:
    provider = get_provider()
    if provider.name != "gigachat" or provider.client is None:
        print("GigaChat не настроен:", getattr(provider, "init_error", "нет ключа"))
        return
    models = await provider.client.aget_models()
    print("Доступные модели (значение для GIGACHAT_MODEL):")
    for model in models.data:
        print("  -", model.id_)


async def main(count: int, full: bool) -> None:
    provider = get_provider()
    print(f"Провайдер: {provider.name}  модель: {settings.gigachat_model if provider.name == 'gigachat' else '-'}")
    if provider.name != "gigachat":
        print("⚠️  Ключ не задан: заполните GIGACHAT_CREDENTIALS в backend/.env (см. .env.example)")
    ok, shares, times = 0, [], []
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
        elapsed = time.monotonic() - started
        shares.append(win_share(game))
        times.append(elapsed)
        print(f"\n✅ «{game['title']}» — {elapsed:.1f} с, попыток: {result['attempts']}, "
              f"путей к победе: {game['meta']['winPaths']} из {game['meta']['paths']} ({win_share(game):.0%})")
        if full:
            print_full(game)
        else:
            print("   Сцена 1:", game["scenes"][0]["text"][:160])
            print("   Чтобы победить:", game["win"]["needItems"], "звёзд ≥", game["win"]["minStars"])
    print(f"\nИтого: {ok} из {count} игр сгенерировано успешно")
    if ok:
        print(f"Среднее время: {sum(times) / ok:.1f} с, средняя доля победных путей: {sum(shares) / ok:.0%}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--models" in sys.argv:
        asyncio.run(list_models())
    else:
        asyncio.run(main(int(args[0]) if args else 2, "--full" in sys.argv))
