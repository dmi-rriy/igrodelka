// Игровой движок шаблона «Квест из трёх сцен».
// Те же правила — в backend/app/engine.py. Описание: docs/game-rules.md

export function startState(game) {
  return {
    energy: game.start.energy,
    stars: game.start.stars || 0,
    items: [...(game.start.items || [])],
    scene: 0,          // индекс текущей сцены
    finished: false,
    outcome: null,     // "win" | "lose"
  };
}

export function applyChoice(game, state, choiceIndex) {
  const choice = game.scenes[state.scene].choices[choiceIndex];
  const effect = choice.effect || {};
  const next = {
    ...state,
    energy: state.energy + (effect.energy || 0),
    stars: state.stars + (effect.stars || 0),
    items: effect.addItem && !state.items.includes(effect.addItem) ? [...state.items, effect.addItem] : [...state.items],
  };
  const delta = {
    energy: effect.energy || 0,
    stars: effect.stars || 0,
    item: effect.addItem && !state.items.includes(effect.addItem) ? effect.addItem : null,
  };
  if (next.energy <= 0) {
    return { state: { ...next, finished: true, outcome: "lose" }, choice, delta };
  }
  if (state.scene + 1 >= game.scenes.length) {
    return { state: { ...next, finished: true, outcome: isWin(game, next) ? "win" : "lose" }, choice, delta };
  }
  return { state: { ...next, scene: state.scene + 1 }, choice, delta };
}

export function isWin(game, state) {
  const win = game.win;
  return (
    state.energy > 0 &&
    (win.needItems || []).every((item) => state.items.includes(item)) &&
    state.stars >= (win.minStars || 0)
  );
}

// Подсказка, почему не получилось (для экрана поражения)
export function loseHint(game, state) {
  if (state.energy <= 0) return "Закончилась энергия ⚡ — выбирай, где отдохнуть.";
  const missing = (game.win.needItems || []).filter((item) => !state.items.includes(item));
  if (missing.length) return `Не хватило предмета: ${missing.join(", ")} 🎒`;
  if (state.stars < (game.win.minStars || 0)) return `Нужно звёзд: ${game.win.minStars} ⭐, а собрано ${state.stars}.`;
  return "";
}
