import json

import pytest

from app.moderation import check_text
from app.prompts import EXAMPLE_GAME
from app.validator import GameValidationError, extract_json, normalize_game, validate_llm_output


def test_extract_json_from_markdown_and_trailing_commas():
    text = 'Вот игра:\n```json\n{"a": 1, "b": [1, 2,],}\n```\nУдачи!'
    assert extract_json(text) == {"a": 1, "b": [1, 2]}


@pytest.mark.parametrize("broken", [
    '{"a": "Конёк шепчет: "Рядом карта!"", "b": 1}',  # кавычки внутри текста
    '{"a": "Конёк", // комментарий\n "b": 1}',          # комментарий
    '{"a": "перенос\nстроки", "b": 1}',                # перенос строки внутри текста
])
def test_extract_json_repairs_typical_llm_mistakes(broken):
    data = extract_json(broken)
    assert data["b"] == 1 and isinstance(data["a"], str)


def test_truncated_game_still_rejected():
    text = json.dumps(EXAMPLE_GAME, ensure_ascii=False)
    with pytest.raises(GameValidationError):
        validate_llm_output(text[: len(text) // 2])  # обрезанный ответ чинится в JSON, но игра неполная


def test_example_game_valid():
    game = validate_llm_output(json.dumps(EXAMPLE_GAME, ensure_ascii=False))
    assert game["meta"]["winPaths"] >= 1 and game["meta"]["paths"] > game["meta"]["winPaths"]


def test_unreachable_item_is_removed_and_numbers_clamped():
    raw = json.loads(json.dumps(EXAMPLE_GAME))
    raw["win"]["needItems"] = ["звёздная карта", "несуществующий меч"]
    raw["scenes"][0]["choices"][0]["effect"]["energy"] = -10
    game = normalize_game(raw)
    assert game["win"]["needItems"] == ["звёздная карта"]
    assert game["scenes"][0]["choices"][0]["effect"]["energy"] == -2


def test_too_few_scenes_rejected():
    raw = json.loads(json.dumps(EXAMPLE_GAME))
    raw["scenes"] = raw["scenes"][:2]
    with pytest.raises(GameValidationError):
        normalize_game(raw)


def test_choices_without_consequences_rejected():
    raw = json.loads(json.dumps(EXAMPLE_GAME))
    for c in raw["scenes"][1]["choices"]:
        c["effect"] = {}
    with pytest.raises(GameValidationError):
        normalize_game(raw)


def test_game_where_you_cannot_lose_gets_rebalanced():
    raw = json.loads(json.dumps(EXAMPLE_GAME))
    for scene in raw["scenes"]:
        for c in scene["choices"]:
            c["effect"] = {"stars": 1 if c is scene["choices"][0] else 0, "energy": 0}
    raw["win"] = {"needItems": [], "minStars": 0, "text": "Победа!"}
    game = validate_llm_output(json.dumps(raw, ensure_ascii=False))
    assert 0 < game["meta"]["winPaths"] < game["meta"]["paths"]


@pytest.mark.parametrize("text", [
    "позвони 8-988-123-45-67", "e-mail: kid@mail.ru", "https://example.com", "мой ник @superkid",
    "добавь меня вконтакте", "блять", "п.и.з.д.а", "xyй", "fuck you", "порно", "с*ка", "б**дь", "сууука",
])
def test_moderation_blocks(text):
    assert not check_text(text).ok


@pytest.mark.parametrize("text", [
    "Робот Бип нашёл звёздную карту!", "Белка прыгнула на сухой сук", "Лиса спряталась под кроватью",
    "Принцесса и дракон стали друзьями", "Собрать 3 звезды за 2 хода", "сыщица Варя",
    "Собери мандарины под ёлкой", "Хулиган-ветер унёс шапку", "Голые ветки качались", "Ёжик сделал педикюр",
    "Кот-астронавт Мурзик", "Скучная дорога", "Колючий стебель", "Попытка номер два",
    "**Ура!** Победа", "Окта нашла **бутылку**", "**Уборка** в **лесу**", "5*3=15",
])
def test_moderation_allows_normal_kid_text(text):
    assert check_text(text).ok


def test_markdown_removed_from_game_texts():
    raw = json.loads(json.dumps(EXAMPLE_GAME))
    raw["scenes"][0]["text"] = "**Ура!** Бип нашёл __карту__"
    game = normalize_game(raw)
    assert game["scenes"][0]["text"] == "Ура! Бип нашёл карту"


def _c(text, energy=0, stars=0, item=None):
    effect = {"energy": energy, "stars": stars}
    if item:
        effect["addItem"] = item
    return {"text": text, "effect": effect}


def test_ease_game_makes_guessing_game_playable():
    """Игра-угадайка из реального ответа GigaChat: 1 победный путь из 12."""
    from app.validator import ease_game, win_share

    raw = {"title": "Шарик ищет торт", "scenes": [
        {"text": "Кухня", "choices": [_c("Шкафчики", -1), _c("Холодильник", item="след шоколада")]},
        {"text": "Гостиная", "choices": [_c("Диван", -1), _c("Отпечатки", item="чашка чая"), _c("Запах", 1)]},
        {"text": "Сад", "choices": [_c("Спрашивать", -1), _c("Доказательства", stars=2)]}],
        "win": {"needItems": ["след шоколада", "чашка чая"], "minStars": 1, "text": "Победа"}, "lose": {"text": "Увы"}}
    game = validate_llm_output(json.dumps(raw, ensure_ascii=False))
    assert win_share(game) < 0.2
    eased = ease_game(game, "normal")
    assert win_share(eased) >= 0.2 and eased["meta"]["winPaths"] < eased["meta"]["paths"]
    assert len(eased["win"]["needItems"]) == 1 and eased["win"]["minStars"] == 1  # звёзды вернулись
    assert game["win"]["needItems"] == ["след шоколада", "чашка чая"]  # исходная игра не изменилась
