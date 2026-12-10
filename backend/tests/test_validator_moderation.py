import json

import pytest

from app.moderation import check_text
from app.prompts import EXAMPLE_GAME
from app.validator import GameValidationError, extract_json, normalize_game, validate_llm_output


def test_extract_json_from_markdown_and_trailing_commas():
    text = 'Вот игра:\n```json\n{"a": 1, "b": [1, 2,],}\n```\nУдачи!'
    assert extract_json(text) == {"a": 1, "b": [1, 2]}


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
])
def test_moderation_allows_normal_kid_text(text):
    assert check_text(text).ok
