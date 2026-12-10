"""Игровой движок шаблона «Квест из трёх сцен».

Те же правила реализованы на фронтенде в frontend/engine.js — их нужно менять одновременно.
Описание правил: docs/game-rules.md

Правила:
  * Состояние: energy (энергия ⚡), stars (звёзды ⭐), items (рюкзак 🎒).
  * Сцены проходятся по порядку 1 → 2 → 3, в каждой игрок делает один выбор.
  * Выбор меняет состояние: energy += effect.energy, stars += effect.stars, items += effect.addItem.
  * Если energy стала <= 0 — сразу поражение.
  * После третьей сцены победа, если в рюкзаке есть все win.needItems и stars >= win.minStars.
    Иначе — поражение.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Any

DIFFICULTY_ENERGY = {"easy": 4, "normal": 3, "hard": 2}


@dataclass
class State:
    energy: int
    stars: int = 0
    items: list[str] = field(default_factory=list)


def apply_effect(state: State, effect: dict[str, Any]) -> State:
    items = list(state.items)
    add = effect.get("addItem")
    if add and add not in items:
        items.append(add)
    return State(
        energy=state.energy + int(effect.get("energy", 0)),
        stars=state.stars + int(effect.get("stars", 0)),
        items=items,
    )


def is_win(game: dict[str, Any], state: State) -> bool:
    win = game["win"]
    return (
        state.energy > 0
        and all(item in state.items for item in win.get("needItems", []))
        and state.stars >= int(win.get("minStars", 0))
    )


def play_path(game: dict[str, Any], path: tuple[int, ...]) -> tuple[str, State]:
    """Проиграть путь (индексы выборов в каждой сцене). Возвращает ('win'|'lose', состояние)."""
    start = game["start"]
    state = State(energy=int(start["energy"]), stars=int(start.get("stars", 0)), items=list(start.get("items", [])))
    for scene, choice_idx in zip(game["scenes"], path):
        state = apply_effect(state, scene["choices"][choice_idx].get("effect", {}))
        if state.energy <= 0:
            return "lose", state
    return ("win" if is_win(game, state) else "lose"), state


def all_paths(game: dict[str, Any]) -> list[tuple[int, ...]]:
    return list(product(*[range(len(s["choices"])) for s in game["scenes"]]))


def outcomes(game: dict[str, Any]) -> dict[str, int]:
    """Сколько путей ведёт к победе и сколько к поражению (максимум 3*3*3 = 27 путей)."""
    result = {"win": 0, "lose": 0}
    for path in all_paths(game):
        outcome, _ = play_path(game, path)
        result[outcome] += 1
    return result
