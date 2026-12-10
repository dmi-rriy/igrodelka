"""Проверки из раздела 5 кейса («проверка — ожидание — результат») и функциональные требования ФТ-1…ФТ-7."""
import asyncio
import json

from app import db
from app.engine import all_paths, outcomes, play_path
from app.providers import get_provider
from app.providers.base import ProviderError

from .conftest import new_game, register, set_setting


def scene_texts(record):
    return " ".join(s["text"] for s in record["game"]["scenes"])


# ---------- 1. Два разных запроса создают разные игры (ФТ-2, ФТ-4) ----------

def test_two_different_ideas_give_different_games(client):
    h = register(client, "Тестер")
    a = new_game(client, h, theme="space", hero="робот Бип", goal="подготовить экспедицию")
    b = new_game(client, h, theme="ocean", hero="осьминожка Окта", goal="найти затонувший клад")
    assert a["game"]["title"] != b["game"]["title"]
    assert scene_texts(a) != scene_texts(b)
    assert "осьминожка Окта" in scene_texts(b) and "осьминожка Окта" not in scene_texts(a)
    assert a["game"]["win"]["needItems"] != b["game"]["win"]["needItems"]


def test_custom_theme_and_idea(client):
    h = register(client, "Фантазёр")
    rec = new_game(client, h, theme="custom", themeTitle="Динозавры", hero="динозаврик Гоша", goal="найти маму", idea="динозаврик потерялся в джунглях")
    assert rec["theme"]["title"] == "Динозавры"
    assert "динозаврик Гоша" in scene_texts(rec)


# ---------- 2. Игра завершается: есть победа и проигрыш (ФТ-3) ----------

def test_every_game_has_win_and_lose_and_always_ends(client):
    h = register(client, "Игрок")
    for theme in ["space", "forest", "kingdom", "detective", "ocean"]:
        for difficulty in ["easy", "normal", "hard"]:
            game = new_game(client, h, theme=theme, difficulty=difficulty)["game"]
            result = outcomes(game)
            assert result["win"] >= 1 and result["lose"] >= 1, (theme, difficulty, result)
            for path in all_paths(game):  # каждый путь заканчивается победой или поражением
                assert play_path(game, path)[0] in {"win", "lose"}


# ---------- 3. Правка применяется и видна в новой версии (ФТ-3) ----------

def test_edit_hero_creates_new_version_with_new_content(client):
    h = register(client, "Редактор")
    v1 = new_game(client, h)
    res = client.post(f"/api/games/{v1['id']}/edit", json={"hero": "кот-астронавт Мурзик"}, headers=h)
    assert res.status_code == 200, res.text
    v2 = res.json()
    assert v2["version"] == 2 and v2["familyId"] == v1["familyId"]
    assert v2["params"]["hero"] == "кот-астронавт Мурзик"
    assert "кот-астронавт Мурзик" in scene_texts(v2)


def test_edit_difficulty_only_changes_start_energy_without_llm(client, monkeypatch):
    h = register(client, "Сложность")
    v1 = new_game(client, h, difficulty="normal")

    async def boom(*args, **kwargs):
        raise AssertionError("генерация не должна вызываться при смене только сложности")

    monkeypatch.setattr(get_provider(), "generate_game_text", boom)
    v2 = client.post(f"/api/games/{v1['id']}/edit", json={"difficulty": "easy"}, headers=h).json()
    assert v2["version"] == 2
    assert v2["game"]["start"]["energy"] == 4 and v1["game"]["start"]["energy"] == 3
    assert v2["game"]["scenes"] == v1["game"]["scenes"]


def test_edit_without_changes_rejected(client):
    h = register(client, "Ленивец")
    v1 = new_game(client, h)
    assert client.post(f"/api/games/{v1['id']}/edit", json={}, headers=h).status_code == 400


# ---------- 4. Сбой генератора обрабатывается без падения ----------

def test_broken_json_is_retried_then_reported(client, monkeypatch):
    h = register(client, "Сбой")
    calls = {"n": 0}

    async def broken(*args, **kwargs):
        calls["n"] += 1
        return "Конечно! Вот игра: {это не json"

    monkeypatch.setattr(get_provider(), "generate_game_text", broken)
    res = client.post("/api/games", json={"theme": "space", "hero": "робот", "goal": "лететь"}, headers=h)
    assert res.status_code == 503
    assert res.json()["retry"] is True and "Попробуй ещё раз" in res.json()["detail"]
    assert calls["n"] == 3  # 1 попытка + 2 повтора
    assert client.get("/api/health").status_code == 200  # приложение живо


def test_second_attempt_succeeds(client, monkeypatch):
    h = register(client, "Повтор")
    provider = get_provider()
    original = provider.generate_game_text
    calls = {"n": 0}

    async def flaky(params, theme):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ProviderError("сеть упала")
        return await original(params, theme)

    monkeypatch.setattr(provider, "generate_game_text", flaky)
    res = client.post("/api/games", json={"theme": "forest", "hero": "ёжик", "goal": "найти дом"}, headers=h)
    assert res.status_code == 200 and res.json()["attempts"] == 2


def test_timeout_is_handled(client, monkeypatch):
    h = register(client, "Таймаут")
    set_setting("generation_timeout_s", 0.2)

    async def slow(*args, **kwargs):
        await asyncio.sleep(2)
        return "{}"

    monkeypatch.setattr(get_provider(), "generate_game_text", slow)
    res = client.post("/api/games", json={"theme": "space", "hero": "робот", "goal": "лететь"}, headers=h)
    assert res.status_code == 503 and res.json()["retry"] is True


def test_unbalanced_game_is_rejected(client, monkeypatch):
    h = register(client, "Баланс")
    impossible = {
        "title": "Невозможная игра",
        "scenes": [{"text": f"Сцена {i}", "choices": [{"text": "А", "effect": {"energy": -2}}, {"text": "Б", "effect": {"energy": -1}}]} for i in range(3)],
        "win": {"needItems": [], "minStars": 0, "text": "Победа"},
        "lose": {"text": "Поражение"},
    }

    async def bad(*args, **kwargs):
        return json.dumps(impossible, ensure_ascii=False)

    monkeypatch.setattr(get_provider(), "generate_game_text", bad)
    res = client.post("/api/games", json={"theme": "space", "hero": "робот", "goal": "лететь"}, headers=h)
    assert res.status_code == 503


# ---------- 5. Неподходящий контент не публикуется (ФТ-6) ----------

def test_contacts_and_bad_words_rejected_in_input(client):
    h = register(client, "Модерация")
    for idea in ["мой номер +7 988 123-45-67", "пиши мне в телеграм @vasya", "заходи на mysite.ru", "дракон говорит с*ка"]:
        res = client.post("/api/games", json={"theme": "space", "hero": "робот", "goal": "лететь", "idea": idea}, headers=h)
        assert res.status_code == 400, idea


def test_bad_game_is_not_published(client):
    h = register(client, "Хитрец")
    rec = new_game(client, h)
    game = rec["game"]
    game["scenes"][1]["text"] = "Пиши мне на почту vasya@mail.ru"
    db.execute("UPDATE games SET game = ? WHERE id = ?", (json.dumps(game, ensure_ascii=False), rec["id"]))
    res = client.post(f"/api/games/{rec['id']}/publish", headers=h)
    assert res.status_code == 400
    feed = client.get("/api/feed", headers=h).json()["items"]
    assert all(item["id"] != rec["id"] for item in feed)


def test_broken_format_is_not_published(client):
    h = register(client, "Ломатель")
    rec = new_game(client, h)
    db.execute("UPDATE games SET game = ? WHERE id = ?", (json.dumps({"title": "x"}), rec["id"]))
    assert client.post(f"/api/games/{rec['id']}/publish", headers=h).status_code == 400


# ---------- Общая платформа: публикация и запуск другим пользователем (ФТ-5) ----------

def test_publish_and_other_user_plays(client):
    author = register(client, "Автор", (1, 2, 3))
    friend = register(client, "Друг", (4, 5, 6))
    rec = new_game(client, author)

    # черновик чужим не виден
    assert client.get(f"/api/games/{rec['id']}", headers=friend).status_code == 404

    pub = client.post(f"/api/games/{rec['id']}/publish", headers=author).json()
    assert pub["status"] == "published"

    feed = client.get("/api/feed", headers=friend).json()["items"]
    item = next(i for i in feed if i["id"] == rec["id"])
    assert item["author"] == "Автор" and item["mine"] is False

    game = client.get(f"/api/games/{rec['id']}", headers=friend).json()
    assert game["game"] == rec["game"] and game["mine"] is False
    client.post(f"/api/games/{rec['id']}/play", headers=friend)
    assert client.get("/api/feed", headers=friend).json()["items"][0]["plays"] == 1

    # чужую игру нельзя ни менять, ни публиковать
    assert client.post(f"/api/games/{rec['id']}/edit", json={"hero": "кот"}, headers=friend).status_code == 403
    assert client.post(f"/api/games/{rec['id']}/publish", headers=friend).status_code == 403


def test_publishing_new_version_replaces_old_in_feed(client):
    h = register(client, "Версии")
    v1 = new_game(client, h)
    client.post(f"/api/games/{v1['id']}/publish", headers=h)
    v2 = client.post(f"/api/games/{v1['id']}/edit", json={"difficulty": "hard"}, headers=h).json()
    client.post(f"/api/games/{v2['id']}/publish", headers=h)
    feed = client.get("/api/feed", headers=h).json()["items"]
    assert [i["version"] for i in feed if i["id"] in (v1["id"], v2["id"])] == [2]


# ---------- Вход без персональных данных (ФТ-1) ----------

def test_auth_without_personal_data(client):
    res = client.post("/api/register", json={"nickname": "КосмоКот", "secret": [0, 4, 8]})
    assert res.status_code == 200 and set(res.json()) == {"nickname", "token"}
    assert client.post("/api/register", json={"nickname": "космокот", "secret": [1, 2, 3]}).status_code == 409
    assert client.post("/api/login", json={"nickname": "КосмоКот", "secret": [1, 2, 3]}).status_code == 401
    assert client.post("/api/login", json={"nickname": "КосмоКот", "secret": [0, 4, 8]}).status_code == 200
    assert client.post("/api/register", json={"nickname": "Вася89881234567", "secret": [0, 1, 2]}).status_code == 400
    assert client.post("/api/register", json={"nickname": "Котик", "secret": [0, 1]}).status_code == 400
    assert client.get("/api/feed").status_code == 401


def test_login_bruteforce_limited(client):
    register(client, "Защита", (0, 1, 2))
    codes = [client.post("/api/login", json={"nickname": "Защита", "secret": [3, 3, 3]}).status_code for _ in range(10)]
    assert 429 in codes


# ---------- Лимиты вызовов ----------

def test_generation_rate_limit(client):
    set_setting("generations_per_hour", 3)
    h = register(client, "Торопыга")
    codes = [client.post("/api/games", json={"theme": "space", "hero": "робот", "goal": "лететь"}, headers=h).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


# ---------- Голосовой ввод: фраза → тема, герой, цель ----------

def test_parse_idea(client):
    h = register(client, "Голос")
    res = client.post("/api/parse-idea", json={"text": "хочу игру про ракету и далёкие планеты"}, headers=h).json()
    assert res["theme"] == "space" and res["hero"] and res["goal"]
    bad = client.post("/api/parse-idea", json={"text": "мой номер 89881234567"}, headers=h)
    assert bad.status_code == 400 and bad.json()["retry"] is False


# ---------- Темы отделены от кода (ФТ-7) ----------

def test_new_theme_is_picked_up_from_file(client, tmp_path):
    from app.themes import load_themes

    themes_dir = tmp_path / "themes"
    themes_dir.mkdir()
    (themes_dir / "dino.json").write_text(json.dumps({
        "id": "dino", "title": "Динозавры", "emoji": "🦕", "prompt_hint": "Мир динозавров",
        "heroes": [{"title": "динозаврик Гоша", "emoji": "🦖"}], "goals": [{"title": "найти яйцо", "emoji": "🥚"}],
    }, ensure_ascii=False), encoding="utf-8")
    set_setting("themes_dir", str(themes_dir))
    load_themes.cache_clear()
    try:
        ids = [t["id"] for t in client.get("/api/themes").json()["themes"]]
        assert ids == ["dino"]
        h = register(client, "Дино")
        rec = new_game(client, h, theme="dino", hero="динозаврик Гоша", goal="найти яйцо")
        assert rec["theme"]["emoji"] == "🦕"
    finally:
        from app.config import BACKEND_DIR

        set_setting("themes_dir", str(BACKEND_DIR / "themes"))
        load_themes.cache_clear()


# ---------- Контроль проходимости: слишком трудные игры ----------

def _hard_game(title):
    """Корректная, но трудная игра: предмет есть только в одном из трёх вариантов первой сцены."""
    return {
        "title": title,
        "scenes": [
            {"text": "Сцена 1", "choices": [
                {"text": "Взять ключ", "effect": {"energy": -1, "addItem": "ключ"}},
                {"text": "Отдохнуть", "effect": {"energy": 1}},
                {"text": "Пойти дальше", "effect": {"stars": 1}}]},
            {"text": "Сцена 2", "choices": [
                {"text": "Рискнуть", "effect": {"energy": -2, "stars": 2}},
                {"text": "Осторожно", "effect": {"stars": 1}},
                {"text": "Бежать", "effect": {"energy": -1}}]},
            {"text": "Сцена 3", "choices": [
                {"text": "Прыгнуть", "effect": {"energy": -2, "stars": 1}},
                {"text": "Подумать", "effect": {"stars": 1}},
                {"text": "Ждать", "effect": {"energy": -1}}]},
        ],
        "win": {"needItems": ["ключ"], "minStars": 2, "text": "Победа"},
        "lose": {"text": "Поражение"},
    }


def _easy_game(title):
    game = _hard_game(title)
    for scene in game["scenes"]:
        scene["choices"][1]["effect"] = {"stars": 1, "addItem": "ключ"}
    return game


def test_too_hard_game_is_retried(client, monkeypatch):
    h = register(client, "Проходимость")
    answers = [_hard_game("Трудная"), _easy_game("Лёгкая")]

    async def gen(*args, **kwargs):
        return json.dumps(answers.pop(0), ensure_ascii=False)

    monkeypatch.setattr(get_provider(), "generate_game_text", gen)
    rec = client.post("/api/games", json={"theme": "space", "hero": "робот", "goal": "лететь"}, headers=h).json()
    assert rec["attempts"] == 2 and rec["game"]["title"] == "Лёгкая"


def test_best_of_attempts_returned_instead_of_error(client, monkeypatch):
    h = register(client, "ЛучшаяИзТрёх")

    async def gen(*args, **kwargs):
        return json.dumps(_hard_game("Всегда трудная"), ensure_ascii=False)

    monkeypatch.setattr(get_provider(), "generate_game_text", gen)
    res = client.post("/api/games", json={"theme": "space", "hero": "робот", "goal": "лететь"}, headers=h)
    assert res.status_code == 200, res.text
    game = res.json()["game"]
    assert outcomes(game)["win"] >= 1 and outcomes(game)["lose"] >= 1
