// Игроделка — PWA без сборки: чистый JS-модуль.
import { applyChoice, loseHint, startState } from "./engine.js";

const app = document.getElementById("app");
const toastEl = document.getElementById("toast");
const DIFFICULTIES = [
  { id: "easy", title: "Легко", emoji: "🐣" },
  { id: "normal", title: "Обычно", emoji: "🙂" },
  { id: "hard", title: "Трудно", emoji: "🔥" },
];
const LOADING_TIPS = [
  "Волшебник придумывает сюжет",
  "Прячет предметы по сценам",
  "Расставляет звёзды",
  "Проверяет, что игру можно пройти",
];

// ---------- состояние ----------
const S = {
  token: null,
  nickname: null,
  themes: [],
  pictures: [],
  provider: null,
  draft: null,       // параметры создаваемой игры
  record: null,      // текущая игра (ответ сервера)
  play: null,        // состояние прохождения
  editFrom: null,    // правка: исходная запись
};

const store = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) { try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* приватный режим */ } },
};

// ---------- утилиты ----------
const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function toast(text, ms = 2600) {
  toastEl.textContent = text;
  toastEl.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => toastEl.classList.remove("show"), ms);
}

class ApiError extends Error {
  constructor(status, message, retry = false) { super(message); this.status = status; this.retry = retry; }
}

async function api(path, { method = "GET", body, timeout = 20000 } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const res = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json", ...(S.token ? { Authorization: `Bearer ${S.token}` } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      signal: ctrl.signal,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      let message = typeof data.detail === "string" ? data.detail : "Что-то пошло не так";
      if (Array.isArray(data.detail)) message = "Проверь, всё ли заполнено 🙂";
      if (res.status === 401 && S.token && path !== "/api/me") {
        // сессия устарела: сразу на экран входа; промис не завершаем, чтобы вызывающий код не нарисовал ошибку поверх
        logout(true);
        toast("Нужно войти ещё раз");
        return new Promise(() => {});
      }
      throw new ApiError(res.status, message, Boolean(data.retry ?? res.status >= 500));
    }
    return data;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err.name === "AbortError") throw new ApiError(0, "Волшебник думает слишком долго. Попробуем ещё раз?", true);
    throw new ApiError(0, "Нет связи с сервером. Проверь интернет и попробуй ещё раз.", true);
  } finally {
    clearTimeout(timer);
  }
}

// render(html, handlers): элементы с data-act="имя" вызывают handlers[имя](элемент)
function render(html, handlers = {}) {
  app.innerHTML = html;
  app.querySelectorAll("[data-act]").forEach((el) => {
    const fn = handlers[el.dataset.act];
    if (!fn) return;
    const evt = el.tagName === "FORM" ? "submit" : "click";
    el.addEventListener(evt, (e) => { if (evt === "submit") e.preventDefault(); fn(el, e); });
  });
  window.scrollTo(0, 0);
}

function go(name) {
  try { history.pushState({ view: name }, "", `#${name}`); } catch { /* ignore */ }
}
window.addEventListener("popstate", () => { if (S.token) viewHome(false); });

const themeById = (id) => S.themes.find((t) => t.id === id);
const themeEmoji = (draft) => themeById(draft.theme)?.emoji || "✨";
const themeTitle = (draft) => themeById(draft.theme)?.title || draft.themeTitle || "Своя тема";
const demoChip = () => (S.provider === "mock" ? `<span class="chip demo" title="Ключ GigaChat не подключён">🧪 демо-генератор</span>` : "");
const backBtn = `<button class="back" data-act="back" aria-label="Назад">←</button>`;

// ---------- озвучка (для тех, кто ещё плохо читает) ----------
function speak(text) {
  try {
    if (!("speechSynthesis" in window)) return toast("Этот браузер не умеет читать вслух");
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "ru-RU";
    u.rate = 0.95;
    speechSynthesis.speak(u);
  } catch { /* ignore */ }
}

// =========================================================
// Вход: псевдоним + 3 картинки (без персональных данных)
// =========================================================
function viewAuth(mode = "register", error = "") {
  const picked = viewAuth.picked || [];
  const slots = [0, 1, 2].map((i) => `<span>${picked[i] != null ? S.pictures[picked[i]] : ""}</span>`).join("");
  render(
    `
    <div class="center" style="margin:18px 0 20px">
      <div class="big-emoji">🎮✨</div>
      <h1>Игроделка</h1>
      <p class="muted">Придумай свою игру, поиграй и покажи друзьям!</p>
    </div>
    <div class="tabs" role="tablist">
      <button class="${mode === "register" ? "active" : ""}" data-act="mode" data-mode="register">Я новенький</button>
      <button class="${mode === "login" ? "active" : ""}" data-act="mode" data-mode="login">Я уже играл</button>
    </div>
    <form class="stack" data-act="submit" style="margin-top:16px">
      <label class="stack"><b>${mode === "register" ? "Придумай псевдоним" : "Твой псевдоним"}</b>
        <input type="text" id="nick" maxlength="16" autocomplete="off" placeholder="Например, КосмоКот" value="${esc(viewAuth.nick || "")}">
      </label>
      <p class="muted">Не пиши настоящее имя, телефон или адрес — здесь все играют под псевдонимами.</p>
      <b>${mode === "register" ? "Выбери 3 картинки — это твой секретный код" : "Нажми свои 3 картинки"}</b>
      <div class="slots">${slots}</div>
      <div class="pictures">${S.pictures.map((p, i) => `<button type="button" data-act="pick" data-i="${i}" class="${picked.includes(i) ? "picked" : ""}" aria-label="картинка ${i + 1}">${p}</button>`).join("")}</div>
      ${picked.length ? `<button type="button" class="btn secondary small" data-act="clear">Стереть картинки</button>` : ""}
      ${error ? `<div class="error-box">${esc(error)}</div>` : ""}
      <button class="btn" type="submit">${mode === "register" ? "Поехали! 🚀" : "Войти"}</button>
    </form>`,
    {
      mode: (el) => { viewAuth.picked = []; viewAuth(el.dataset.mode); },
      pick: (el) => {
        viewAuth.nick = document.getElementById("nick").value;
        const list = viewAuth.picked || [];
        if (list.length < 3) viewAuth.picked = [...list, Number(el.dataset.i)];
        viewAuth(mode);
      },
      clear: () => { viewAuth.nick = document.getElementById("nick").value; viewAuth.picked = []; viewAuth(mode); },
      submit: async () => {
        const nickname = document.getElementById("nick").value.trim();
        viewAuth.nick = nickname;
        if (nickname.length < 3) return viewAuth(mode, "Псевдоним — минимум 3 буквы");
        if ((viewAuth.picked || []).length !== 3) return viewAuth(mode, "Выбери 3 картинки");
        try {
          const data = await api(mode === "register" ? "/api/register" : "/api/login", { method: "POST", body: { nickname, secret: viewAuth.picked } });
          S.token = data.token;
          S.nickname = data.nickname;
          store.set("token", data.token);
          store.set("nickname", data.nickname);
          viewAuth.picked = [];
          viewAuth.nick = "";
          viewHome();
        } catch (err) {
          viewAuth.picked = [];
          viewAuth(mode, err.message);
        }
      },
    }
  );
}

function logout(show = true) {
  S.token = null;
  S.nickname = null;
  store.set("token", null);
  store.set("nickname", null);
  if (show) viewAuth("login");
}

// =========================================================
// Главная
// =========================================================
function viewHome(push = true) {
  if (!S.token) return viewAuth("login");
  if (push) go("home");
  render(
    `
    <div class="topbar"><span class="chip">👤 ${esc(S.nickname)}</span><span class="spacer"></span>${demoChip()}</div>
    <div class="card hero-card">
      <div class="big-emoji">🧙‍♂️</div>
      <h2>Привет, ${esc(S.nickname)}!</h2>
      <p class="muted">Расскажи идею — и волшебник превратит её в игру.</p>
    </div>
    <div class="stack" style="margin-top:16px">
      <button class="btn" data-act="create">✨ Создать игру</button>
      <button class="btn warm" data-act="voice">🎤 Сказать идею голосом</button>
      <button class="btn secondary" data-act="feed">🎮 Игры друзей</button>
      <button class="btn secondary" data-act="mine">📁 Мои игры</button>
      <button class="btn secondary small" data-act="logout">Выйти</button>
    </div>`,
    {
      create: () => { S.draft = { difficulty: "normal" }; S.editFrom = null; viewPickTheme(); },
      voice: () => { S.draft = { difficulty: "normal" }; S.editFrom = null; viewVoice(); },
      feed: () => viewFeed(),
      mine: () => viewMine(),
      logout: () => logout(),
    }
  );
}

// =========================================================
// Создание: тема → герой → цель → итог (минимум нажатий)
// =========================================================
function viewPickTheme() {
  go("theme");
  render(
    `
    <div class="topbar">${backBtn}<span class="title">Где будет игра?</span></div>
    <div class="grid">
      ${S.themes.map((t) => `<button class="tile ${S.draft.theme === t.id ? "selected" : ""}" data-act="theme" data-id="${esc(t.id)}"><span class="emoji">${esc(t.emoji)}</span><span class="label">${esc(t.title)}</span></button>`).join("")}
      <button class="tile add" data-act="own"><span class="emoji">✏️</span><span class="label">Своя тема</span></button>
    </div>
    ${S.editFrom ? "" : `<div class="stack" style="margin-top:16px">
      <button class="btn warm" data-act="voice">🎤 Сказать идею голосом</button>
      <button class="btn secondary" data-act="text">💬 Написать идею словами</button>
    </div>`}`,
    {
      back: () => (S.editFrom ? viewEdit() : viewHome()),
      theme: (el) => {
        const changed = S.draft.theme !== el.dataset.id;
        S.draft.theme = el.dataset.id;
        S.draft.themeTitle = null;
        if (changed && !S.editFrom) { S.draft.hero = null; S.draft.goal = null; }
        S.editFrom ? viewEdit() : viewPickHero();
      },
      own: () => askText("Как называется твоя тема?", "Например: Динозавры, Школа волшебников", 40, (value) => {
        S.draft.theme = "custom";
        S.draft.themeTitle = value;
        S.editFrom ? viewEdit() : viewPickHero();
      }, viewPickTheme),
      voice: () => viewVoice(),
      text: () => viewTextIdea(),
    }
  );
}

// Для своей темы предлагаем универсальных героев и цели, чтобы не заставлять ребёнка печатать
const GENERIC = {
  heroes: [
    { title: "смелый котёнок", emoji: "🐱" }, { title: "весёлый робот", emoji: "🤖" },
    { title: "девочка-изобретательница", emoji: "👧" }, { title: "маленький дракончик", emoji: "🐲" },
  ],
  goals: [
    { title: "найти сокровище", emoji: "💎" }, { title: "помочь другу", emoji: "🤝" },
    { title: "спасти праздник", emoji: "🎉" }, { title: "разгадать тайну", emoji: "🔍" },
  ],
};

function pickList(kind) {
  const key = kind === "hero" ? "heroes" : "goals";
  const theme = themeById(S.draft.theme);
  return (theme ? theme[key] : GENERIC[key]) || [];
}

function heroEmoji(draft) {
  const all = [...(themeById(draft.theme)?.heroes || []), ...GENERIC.heroes];
  return all.find((h) => h.title === draft.hero)?.emoji || "🦸";
}

function viewPickHero() {
  go("hero");
  const heroes = pickList("hero");
  render(
    `
    <div class="topbar">${backBtn}<span class="title">Кто герой?</span></div>
    <div class="grid">
      ${heroes.map((h) => `<button class="tile ${S.draft.hero === h.title ? "selected" : ""}" data-act="hero" data-v="${esc(h.title)}"><span class="emoji">${esc(h.emoji)}</span><span class="label">${esc(h.title)}</span></button>`).join("")}
      <button class="tile add" data-act="own"><span class="emoji">✏️</span><span class="label">Свой герой</span></button>
    </div>`,
    {
      back: () => (S.editFrom ? viewEdit() : viewPickTheme()),
      hero: (el) => { S.draft.hero = el.dataset.v; S.draft.heroEmoji = null; S.editFrom ? viewEdit() : viewPickGoal(); },
      own: () => askText("Кто твой герой?", "Например: маленький динозавр Гоша", 40, (v) => { S.draft.hero = v; S.editFrom ? viewEdit() : viewPickGoal(); }, viewPickHero),
    }
  );
}

function viewPickGoal() {
  go("goal");
  const goals = pickList("goal");
  render(
    `
    <div class="topbar">${backBtn}<span class="title">Что нужно сделать?</span></div>
    <div class="grid">
      ${goals.map((g) => `<button class="tile ${S.draft.goal === g.title ? "selected" : ""}" data-act="goal" data-v="${esc(g.title)}"><span class="emoji">${esc(g.emoji)}</span><span class="label">${esc(g.title)}</span></button>`).join("")}
      <button class="tile add" data-act="own"><span class="emoji">✏️</span><span class="label">Своя цель</span></button>
    </div>`,
    {
      back: () => (S.editFrom ? viewEdit() : viewPickHero()),
      goal: (el) => { S.draft.goal = el.dataset.v; S.editFrom ? viewEdit() : viewSummary(); },
      own: () => askText("Что должен сделать герой?", "Например: найти дорогу к вулкану", 80, (v) => { S.draft.goal = v; S.editFrom ? viewEdit() : viewSummary(); }, viewPickGoal),
    }
  );
}

function difficultyHtml(current) {
  return `<div class="segmented">${DIFFICULTIES.map((d) => `<button class="${current === d.id ? "active" : ""}" data-act="diff" data-id="${d.id}"><span class="emoji">${d.emoji}</span>${d.title}</button>`).join("")}</div>`;
}

function summaryHtml(draft, editable) {
  const line = (emoji, label, value, act) =>
    `<div class="line"><span class="emoji">${emoji}</span><div><small>${label}</small><b>${esc(value || "—")}</b></div>${editable ? `<button data-act="${act}">поменять</button>` : ""}</div>`;
  return `<div class="summary">
      ${line(themeEmoji(draft), "Тема", themeTitle(draft), "chTheme")}
      ${line(heroEmoji(draft), "Герой", draft.hero, "chHero")}
      ${line("🎯", "Цель", draft.goal, "chGoal")}
      ${draft.idea ? line("💬", "Твоя идея", draft.idea, "chIdea") : ""}
    </div>`;
}

function viewSummary() {
  go("summary");
  render(
    `
    <div class="topbar">${backBtn}<span class="title">Твоя игра</span><span class="spacer"></span>${demoChip()}</div>
    ${summaryHtml(S.draft, true)}
    <h3 style="margin-top:18px">Сложность</h3>
    ${difficultyHtml(S.draft.difficulty)}
    <div style="margin-top:20px"><button class="btn" data-act="create">🪄 Создать игру!</button></div>`,
    {
      back: () => viewPickGoal(),
      chTheme: () => viewPickTheme(),
      chHero: () => viewPickHero(),
      chGoal: () => viewPickGoal(),
      chIdea: () => viewTextIdea(),
      diff: (el) => { S.draft.difficulty = el.dataset.id; viewSummary(); },
      create: () => createGame(),
    }
  );
}

function askText(title, placeholder, max, onDone, onBack) {
  render(
    `
    <div class="topbar">${backBtn}<span class="title">${esc(title)}</span></div>
    <form class="stack" data-act="ok">
      <input type="text" id="val" maxlength="${max}" placeholder="${esc(placeholder)}" autocomplete="off">
      <div id="err"></div>
      <button class="btn" type="submit">Готово</button>
    </form>`,
    {
      back: () => onBack(),
      ok: () => {
        const value = document.getElementById("val").value.trim();
        if (value.length < 2) { document.getElementById("err").innerHTML = `<div class="error-box">Напиши чуть подробнее 🙂</div>`; return; }
        onDone(value);
      },
    }
  );
  setTimeout(() => document.getElementById("val")?.focus(), 50);
}

// ---------- идея словами / голосом → тема, герой, цель ----------
function viewTextIdea(error = "") {
  go("idea");
  render(
    `
    <div class="topbar">${backBtn}<span class="title">Расскажи свою идею</span></div>
    <form class="stack" data-act="ok">
      <textarea id="idea" maxlength="200" placeholder="Например: хочу игру, где кот-пожарный спасает котят на крыше">${esc(S.draft.idea || "")}</textarea>
      ${error ? `<div class="error-box">${esc(error)}</div>` : ""}
      <button class="btn" type="submit">Дальше ➜</button>
    </form>`,
    {
      back: () => viewPickTheme(),
      ok: () => {
        const text = document.getElementById("idea").value.trim();
        if (text.length < 5) return viewTextIdea("Напиши хотя бы пару слов 🙂");
        understandIdea(text, viewTextIdea);
      },
    }
  );
}

function viewVoice(error = "") {
  go("voice");
  const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Rec) {
    toast("Этот браузер не умеет слушать. Напиши идею словами 🙂", 3500);
    return viewTextIdea();
  }
  render(
    `
    <div class="topbar">${backBtn}<span class="title">Скажи свою идею</span></div>
    <div class="card center stack">
      <p>Нажми на кнопку и скажи, про что игра.<br><span class="muted">Например: «Хочу игру про дракона, который ищет друзей»</span></p>
      <button class="mic" data-act="listen" id="mic" aria-label="Говорить">🎤</button>
      <p id="heard" class="muted" style="min-height:48px"></p>
      ${error ? `<div class="error-box">${esc(error)}</div>` : ""}
    </div>
    <div style="margin-top:14px"><button class="btn secondary" data-act="text">💬 Лучше напишу словами</button></div>`,
    {
      back: () => viewHome(),
      text: () => viewTextIdea(),
      listen: () => {
        const mic = document.getElementById("mic");
        const heard = document.getElementById("heard");
        let finalText = "";
        let rec;
        try {
          rec = new Rec();
        } catch {
          return viewTextIdea("Не получилось включить микрофон. Напиши идею словами.");
        }
        rec.lang = "ru-RU";
        rec.interimResults = true;
        rec.maxAlternatives = 1;
        rec.onstart = () => { mic.classList.add("listening"); heard.textContent = "Слушаю…"; };
        rec.onresult = (e) => {
          let interim = "";
          finalText = "";
          for (const r of e.results) (r.isFinal ? (finalText += r[0].transcript) : (interim += r[0].transcript));
          heard.textContent = `«${finalText || interim}»`;
          if (!finalText) finalText = interim;
        };
        rec.onerror = (e) => {
          mic.classList.remove("listening");
          const msg = e.error === "not-allowed" ? "Разреши доступ к микрофону в настройках браузера" : "Не расслышал. Попробуй ещё раз!";
          viewVoice(msg);
        };
        rec.onend = () => {
          mic.classList.remove("listening");
          if (finalText.trim().length >= 3) understandIdea(finalText.trim(), viewVoice);
        };
        rec.start();
      },
    }
  );
}

async function understandIdea(text, onError) {
  viewLoading("Волшебник слушает твою идею");
  try {
    const parsed = await api("/api/parse-idea", { method: "POST", body: { text }, timeout: 60000 });
    S.draft = { ...S.draft, theme: parsed.theme, themeTitle: parsed.theme === "custom" ? parsed.themeTitle : null, hero: parsed.hero, goal: parsed.goal, idea: parsed.idea };
    viewSummary();
  } catch (err) {
    onError(err.message);
  }
}

// =========================================================
// Генерация
// =========================================================
function viewLoading(title = LOADING_TIPS[0]) {
  render(`<div class="loader"><div><div class="wand">🪄</div><h2 id="tip"><span>${esc(title)}</span><span class="dots"></span></h2><p class="muted">Обычно это занимает 10–30 секунд</p></div></div>`);
  let i = 0;
  clearInterval(viewLoading.timer);
  viewLoading.timer = setInterval(() => {
    const tip = document.getElementById("tip");
    if (!tip) return clearInterval(viewLoading.timer);
    i = (i + 1) % LOADING_TIPS.length;
    tip.firstElementChild.textContent = LOADING_TIPS[i];
  }, 3500);
}

function viewError(message, onRetry, onBack) {
  clearInterval(viewLoading.timer);
  render(
    `
    <div class="loader"><div class="stack">
      <div class="big-emoji">🙈</div>
      <h2>Ой, не получилось</h2>
      <p>${esc(message)}</p>
      ${onRetry ? `<button class="btn" data-act="retry">🔁 Попробовать ещё</button>` : ""}
      <button class="btn secondary" data-act="back">Назад</button>
    </div></div>`,
    { retry: () => onRetry(), back: () => onBack() }
  );
}

function draftBody(draft) {
  return {
    theme: draft.theme,
    themeTitle: draft.theme === "custom" ? draft.themeTitle : null,
    hero: draft.hero,
    goal: draft.goal,
    idea: draft.idea || null,
    difficulty: draft.difficulty || "normal",
  };
}

async function createGame() {
  if (!S.draft.theme || !S.draft.hero || !S.draft.goal) return toast("Выбери тему, героя и цель");
  viewLoading();
  try {
    const record = await api("/api/games", { method: "POST", body: draftBody(S.draft), timeout: 150000 });
    clearInterval(viewLoading.timer);
    startPlay(record);
  } catch (err) {
    if (err.status === 400) { toast(err.message, 4000); return viewSummary(); }
    viewError(err.message, err.retry ? createGame : null, viewSummary);
  }
}

// =========================================================
// Игра
// =========================================================
function startPlay(record) {
  S.record = record;
  S.play = startState(record.game);
  if (!record.mine && record.status === "published") api(`/api/games/${record.id}/play`, { method: "POST" }).catch(() => {});
  viewIntro();
}

function statusHtml(state) {
  return `<div class="status">
    <span class="pill">⚡ ${state.energy}</span>
    <span class="pill">⭐ ${state.stars}</span>
    <span class="pill">🎒 ${state.items.length ? state.items.map(esc).join(", ") : "пусто"}</span>
  </div>`;
}

function headHtml() {
  const { record, play } = S;
  return `<div class="game-head" style="--theme:${esc(record.theme?.color || "#5b4bff")}">
    <div class="row"><span style="font-size:28px">${esc(record.theme?.emoji || "🎮")}</span><h2 style="margin:0">${esc(record.game.title)}</h2></div>
    <div class="muted" style="color:#fffd">автор: ${esc(record.author)} · версия ${record.version}</div>
    ${statusHtml(play)}
  </div>`;
}

function goalText(game) {
  const parts = [];
  if (game.win.needItems?.length) parts.push(`найди 🎒 ${game.win.needItems.map(esc).join(" и ")}`);
  if (game.win.minStars) parts.push(`собери ⭐ ${game.win.minStars}`);
  parts.push("не потеряй всю энергию ⚡");
  return "Чтобы победить: " + parts.join(", ") + ".";
}

function viewIntro() {
  go("play");
  const { record } = S;
  const color = esc(record.theme?.color || "#5b4bff");
  render(
    `
    <div class="topbar">${backBtn}<span class="spacer"></span>${record.provider === "mock" ? demoChipAlways() : ""}${record.version > 1 ? `<span class="badge">Версия ${record.version}</span>` : ""}</div>
    <div style="--theme:${color}">
      ${headHtml()}
      <div class="card stack" style="margin-top:14px">
        <p><b>Герой:</b> ${esc(record.params.hero)}<br><b>Цель:</b> ${esc(record.params.goal)}</p>
        <div class="goal-box">${goalText(record.game)}</div>
        <button class="btn" data-act="start" style="background:var(--theme)">▶ Начать</button>
      </div>
    </div>`,
    { back: () => leaveGame(), start: () => viewScene() }
  );
}

function demoChipAlways() { return `<span class="chip demo">🧪 демо-генератор</span>`; }

function progressHtml(index, total) {
  return `<div class="progress">${Array.from({ length: total }, (_, i) => `<i class="${i <= index ? "done" : ""}"></i>`).join("")}</div>`;
}

function viewScene() {
  const { record, play } = S;
  const scene = record.game.scenes[play.scene];
  const color = esc(record.theme?.color || "#5b4bff");
  render(
    `
    <div class="topbar">${backBtn}<span class="title">Сцена ${play.scene + 1} из ${record.game.scenes.length}</span></div>
    <div style="--theme:${color}">
      ${headHtml()}
      ${progressHtml(play.scene, record.game.scenes.length)}
      <div class="card">
        <div class="row" style="align-items:flex-start"><p class="scene-text" style="flex:1">${esc(scene.text)}</p><button class="speak" data-act="speak" aria-label="Прочитать вслух">🔊</button></div>
        <div class="choices">
          ${scene.choices.map((c, i) => `<button class="btn choice" data-act="choose" data-i="${i}"><span class="num">${i + 1}</span><span>${esc(c.text)}</span></button>`).join("")}
        </div>
      </div>
    </div>`,
    {
      back: () => leaveGame(),
      speak: () => speak(scene.text + ". " + scene.choices.map((c, i) => `Вариант ${i + 1}: ${c.text}`).join(". ")),
      choose: (el) => {
        const result = applyChoice(record.game, play, Number(el.dataset.i));
        S.play = result.state;
        viewReaction(result);
      },
    }
  );
}

function deltaHtml(delta) {
  const out = [];
  if (delta.energy) out.push(`<span class="${delta.energy > 0 ? "plus" : "minus"}">⚡ ${delta.energy > 0 ? "+" : ""}${delta.energy}</span>`);
  if (delta.stars) out.push(`<span class="plus">⭐ +${delta.stars}</span>`);
  if (delta.item) out.push(`<span class="plus">🎒 + ${esc(delta.item)}</span>`);
  if (!out.length) out.push(`<span>ничего не изменилось</span>`);
  return `<div class="delta">${out.join("")}</div>`;
}

function viewReaction({ choice, delta }) {
  const { record, play } = S;
  const color = esc(record.theme?.color || "#5b4bff");
  render(
    `
    <div class="topbar">${backBtn}</div>
    <div style="--theme:${color}">
      ${headHtml()}
      <div class="card reaction stack" style="margin-top:14px">
        <p><b>Ты выбрал:</b> ${esc(choice.text)}</p>
        ${choice.reaction ? `<p>${esc(choice.reaction)}</p>` : ""}
        ${deltaHtml(delta)}
        <button class="btn" data-act="next" style="background:var(--theme)">${play.finished ? "Чем всё закончилось? ➜" : "Дальше ➜"}</button>
      </div>
    </div>`,
    { back: () => leaveGame(), next: () => (play.finished ? viewEnd() : viewScene()) }
  );
}

function viewEnd() {
  const { record, play } = S;
  const win = play.outcome === "win";
  const mine = record.mine;
  const published = record.status === "published";
  render(
    `
    <div class="card hero-card stack">
      <div class="big-emoji">${win ? "🏆" : "🌧️"}</div>
      <h2>${win ? "Победа!" : "Не получилось…"}</h2>
      <p>${esc(win ? record.game.win.text : record.game.lose.text)}</p>
      ${win ? "" : `<div class="goal-box">${esc(loseHint(record.game, play))}</div>`}
      ${statusHtml(play).replace('class="status"', 'class="status" style="justify-content:center"').replaceAll("pill", "chip")}
    </div>
    <div class="stack" style="margin-top:16px">
      <button class="btn" data-act="again">🔁 Играть снова</button>
      ${mine ? `<button class="btn warm" data-act="edit">🛠️ Изменить игру</button>` : ""}
      ${mine && !published ? `<button class="btn ok" data-act="publish">📢 Опубликовать для всех</button>` : ""}
      ${mine && published ? `<div class="card center"><b>✅ Игра опубликована</b><br><span class="muted">Её видят все в «Играх друзей»</span></div>` : ""}
      <button class="btn secondary" data-act="feed">🎮 Игры друзей</button>
      <button class="btn secondary" data-act="home">🏠 Домой</button>
    </div>`,
    {
      again: () => { S.play = startState(record.game); viewScene(); },
      edit: () => { S.editFrom = record; S.draft = { ...record.params }; viewEdit(); },
      publish: () => publishGame(),
      feed: () => viewFeed(),
      home: () => viewHome(),
    }
  );
}

function leaveGame() {
  S.record?.mine ? viewHome() : viewFeed();
}

async function publishGame() {
  viewLoading("Проверяем игру перед публикацией");
  try {
    const record = await api(`/api/games/${S.record.id}/publish`, { method: "POST" });
    clearInterval(viewLoading.timer);
    S.record = { ...S.record, ...record, mine: true };
    toast("Игра опубликована! 🎉");
    viewEnd();
  } catch (err) {
    clearInterval(viewLoading.timer);
    viewError(err.message, null, viewEnd);
  }
}

// =========================================================
// Правка: поменять параметры → новая версия
// =========================================================
function viewEdit() {
  go("edit");
  const from = S.editFrom;
  const changed = ["theme", "themeTitle", "hero", "goal", "idea", "difficulty"].filter((k) => (S.draft[k] || null) !== (from.params[k] || null));
  render(
    `
    <div class="topbar">${backBtn}<span class="title">Изменить игру</span></div>
    <p class="muted">Поменяй что хочешь — получится версия ${from.version + 1}.</p>
    ${summaryHtml(S.draft, true)}
    <h3 style="margin-top:18px">Сложность</h3>
    ${difficultyHtml(S.draft.difficulty)}
    ${changed.length ? `<p class="muted" style="margin-top:12px">Изменено: ${changed.map((k) => ({ theme: "тема", themeTitle: "тема", hero: "герой", goal: "цель", idea: "идея", difficulty: "сложность" }[k])).filter((v, i, a) => a.indexOf(v) === i).join(", ")}</p>` : ""}
    <div style="margin-top:16px"><button class="btn" data-act="save" ${changed.length ? "" : "disabled"}>🪄 Сделать новую версию</button></div>`,
    {
      back: () => { S.draft = null; S.editFrom = null; viewEnd(); },
      chTheme: () => viewPickTheme(),
      chHero: () => viewPickHero(),
      chGoal: () => viewPickGoal(),
      chIdea: () => askText("Новая идея", "Что добавить в игру?", 200, (v) => { S.draft.idea = v; viewEdit(); }, viewEdit),
      diff: (el) => { S.draft.difficulty = el.dataset.id; viewEdit(); },
      save: () => saveEdit(changed),
    }
  );
}

async function saveEdit(changed) {
  const body = {};
  for (const key of changed) body[key] = S.draft[key] ?? null;
  if (changed.includes("theme") && S.draft.theme === "custom") body.themeTitle = S.draft.themeTitle;
  viewLoading("Волшебник переделывает игру");
  try {
    const record = await api(`/api/games/${S.editFrom.id}/edit`, { method: "POST", body, timeout: 150000 });
    clearInterval(viewLoading.timer);
    S.editFrom = null;
    S.draft = null;
    toast(`Готова версия ${record.version}!`);
    startPlay({ ...record, mine: true });
  } catch (err) {
    if (err.status === 400) { toast(err.message, 4000); return viewEdit(); }
    viewError(err.message, err.retry ? () => saveEdit(changed) : null, viewEdit);
  }
}

// =========================================================
// Лента и мои игры
// =========================================================
async function viewFeed() {
  go("feed");
  render(`<div class="topbar">${backBtn}<span class="title">Игры друзей</span></div><div class="loader"><div class="wand">🎮</div></div>`, { back: () => viewHome() });
  try {
    const { items } = await api("/api/feed");
    render(
      `
      <div class="topbar">${backBtn}<span class="title">Игры друзей</span><span class="spacer"></span><button class="back" data-act="reload" aria-label="Обновить">↻</button></div>
      ${items.length ? "" : `<div class="card center"><div class="big-emoji">🌱</div><p>Пока здесь пусто. Создай игру и опубликуй её первым!</p></div>`}
      <div class="stack">
        ${items.map((g) => `
          <button class="card feed-item" data-act="open" data-id="${esc(g.id)}">
            <span class="icon" style="background:${esc(g.theme.color || "#5b4bff")}22">${esc(g.theme.emoji)}</span>
            <span style="flex:1">
              <b>${esc(g.title)}</b><br>
              <span class="meta">${esc(g.theme.title)} · автор ${esc(g.author)}${g.mine ? " (ты)" : ""}</span><br>
              <span class="badge">v${g.version}</span> <span class="meta">▶ ${g.plays}</span>
            </span>
          </button>`).join("")}
      </div>`,
      {
        back: () => viewHome(),
        reload: () => viewFeed(),
        open: async (el) => {
          try {
            const record = await api(`/api/games/${el.dataset.id}`);
            startPlay(record);
          } catch (err) { toast(err.message); }
        },
      }
    );
  } catch (err) {
    viewError(err.message, viewFeed, viewHome);
  }
}

async function viewMine() {
  go("mine");
  try {
    const { items } = await api("/api/my-games");
    render(
      `
      <div class="topbar">${backBtn}<span class="title">Мои игры</span></div>
      ${items.length ? "" : `<div class="card center"><div class="big-emoji">📭</div><p>У тебя пока нет игр.</p></div>`}
      <div class="stack">
        ${items.map((g) => `
          <button class="card feed-item" data-act="open" data-id="${esc(g.id)}">
            <span class="icon" style="background:${esc(g.theme.color || "#5b4bff")}22">${esc(g.theme.emoji)}</span>
            <span style="flex:1"><b>${esc(g.title)}</b><br>
              <span class="badge">v${g.version}</span> <span class="badge ${g.status === "published" ? "pub" : ""}">${g.status === "published" ? "опубликована" : "черновик"}</span>
            </span>
          </button>`).join("")}
      </div>
      <div style="margin-top:16px"><button class="btn" data-act="create">✨ Создать новую</button></div>`,
      {
        back: () => viewHome(),
        create: () => { S.draft = { difficulty: "normal" }; S.editFrom = null; viewPickTheme(); },
        open: async (el) => {
          try {
            const record = await api(`/api/games/${el.dataset.id}`);
            startPlay({ ...record, mine: true });
          } catch (err) { toast(err.message); }
        },
      }
    );
  } catch (err) {
    viewError(err.message, viewMine, viewHome);
  }
}

// =========================================================
// Старт
// =========================================================
async function boot() {
  render(`<div class="loader"><div class="wand">🎮</div></div>`);
  try {
    const data = await api("/api/themes");
    S.themes = data.themes;
    S.pictures = data.pictures;
    S.provider = data.provider;
  } catch (err) {
    return viewError(err.message, boot, boot);
  }
  S.token = store.get("token");
  S.nickname = store.get("nickname");
  if (S.token) {
    try {
      const me = await api("/api/me");
      S.nickname = me.nickname;
      return viewHome();
    } catch { logout(false); }
  }
  viewAuth("register");
}

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("sw.js").catch(() => {}));
}
boot();
