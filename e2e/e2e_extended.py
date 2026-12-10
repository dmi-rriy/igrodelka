"""Расширенный прогон: все сценарии интерфейса, кроме основного цикла."""
import sqlite3
import os
import sys

from playwright.sync_api import sync_playwright

BASE = "http://localhost:8000"
BROKEN = "http://localhost:8002"   # сервер с MOCK_BROKEN=true
OUT = os.getenv("E2E_OUT", "e2e_shots")
DB = os.getenv("E2E_DB", "/tmp/igro_e2e.db")  # база основного сервера (для проверки устаревшей сессии)
results, errors = [], []


def check(name, cond, extra=""):
    results.append((name, bool(cond), extra))


def shot(page, name):
    page.screenshot(path=f"{OUT}/{name}.png", full_page=True)


def new_page(browser, tag):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, locale="ru-RU")
    page = ctx.new_page()
    page.on("console", lambda m: m.type == "error" and "favicon" not in m.text and errors.append(f"{tag}: {m.text}"))
    page.on("pageerror", lambda e: errors.append(f"{tag} pageerror: {e}"))
    return page


def register(page, nick, pics, base=BASE):
    page.goto(base)
    page.wait_for_selector("#nick")
    page.fill("#nick", nick)
    for i in pics:
        page.click(f'[data-act="pick"][data-i="{i}"]')
    page.click('button[type="submit"]')
    page.wait_for_selector("text=Создать игру")


with sync_playwright() as p:
    os.makedirs(OUT, exist_ok=True)
    browser = p.chromium.launch(executable_path=os.getenv("CHROME_PATH") or None, args=["--no-sandbox"])

    # B. Своя тема + универсальные герои и цели
    a = new_page(browser, "A")
    register(a, "Динозаврик", [0, 1, 2])
    a.click('[data-act="create"]')
    a.click('[data-act="own"]')
    a.fill("#val", "Динозавры")
    a.click('button[type="submit"]')
    a.wait_for_selector('[data-act="hero"]')
    check("B своя тема: предложены универсальные герои", a.locator('[data-act="hero"]').count() == 4)
    shot(a, "B_custom_heroes")
    a.click('[data-act="hero"] >> nth=3')
    a.click('[data-act="goal"] >> nth=0')
    a.wait_for_selector("text=Твоя игра")
    check("B сводка: тема «Динозавры»", "Динозавры" in a.inner_text("#app"))
    check("B сводка: эмодзи героя 🐲", "🐲" in a.inner_text("#app"))
    a.click('[data-act="create"]')
    a.wait_for_selector('[data-act="start"]', timeout=30000)
    check("B игра своей темы создана, значок ✨", "✨" in a.inner_text("#app") and "маленький дракончик" in a.inner_text("#app"))

    # H. Правка только сложности — мгновенно, версия 2
    a.click('[data-act="start"]')
    for _ in range(3):
        a.wait_for_selector('[data-act="choose"]')
        a.click('[data-act="choose"] >> nth=1')
        a.wait_for_selector('[data-act="next"]')
        done = "закончилось" in a.inner_text('[data-act="next"]')
        a.click('[data-act="next"]')
        if done:
            break
    a.wait_for_selector('[data-act="edit"]')
    a.click('[data-act="edit"]')
    save_disabled = a.get_attribute('[data-act="save"]', "disabled") is not None
    check("H без изменений кнопка «новая версия» неактивна", save_disabled)
    a.click('[data-act="diff"][data-id="easy"]')
    a.click('[data-act="save"]')
    a.wait_for_selector("text=Версия 2", timeout=15000)
    check("H правка сложности → версия 2, энергия 4", "⚡ 4" in a.inner_text("#app"))

    # C. Идея словами → разбор → сводка
    a.click('[data-act="back"]')
    a.wait_for_selector('[data-act="create"]')
    a.click('[data-act="create"]')
    a.click('[data-act="text"]')
    a.fill("#idea", "хочу игру про осьминога который ищет клад на дне моря")
    a.click('button[type="submit"]')
    a.wait_for_selector("text=Твоя игра", timeout=20000)
    txt = a.inner_text("#app")
    check("C идея словами → тема «Подводный мир»", "Подводный мир" in txt, txt[:120])
    shot(a, "C_idea_summary")

    # D. Модерация в интерфейсе: телефон в своём герое
    a.click('[data-act="chHero"]')
    a.click('[data-act="own"]')
    a.fill("#val", "Вася 8 988 123 45 67")
    a.click('button[type="submit"]')
    a.wait_for_selector('[data-act="goal"]')
    a.click('[data-act="goal"] >> nth=0')
    a.click('[data-act="create"]')
    a.wait_for_function("() => document.getElementById('toast').textContent.includes('Так нельзя')", timeout=10000)
    toast = a.inner_text("#toast")
    check("D телефон в герое → понятный отказ, остаёмся на сводке", "Так нельзя" in toast and "Твоя игра" in a.inner_text("#app"), toast)
    shot(a, "D_moderation")

    # I. Нет распознавания речи → ввод текстом
    a.click('[data-act="back"]')
    check("D2 «назад» со сводки → выбор цели", a.locator('[data-act="goal"]').count() >= 1)
    a.goto(BASE)
    a.wait_for_selector('[data-act="voice"]')
    a.evaluate("() => { window.SpeechRecognition = undefined; window.webkitSpeechRecognition = undefined; }")
    a.click('[data-act="voice"]')
    a.wait_for_selector("#idea", timeout=5000)
    check("I без микрофона → открывается ввод текстом", a.locator("#idea").count() == 1)

    # F. Вход с другого устройства тем же псевдонимом → мои игры
    b = new_page(browser, "B")
    b.goto(BASE)
    b.wait_for_selector("#nick")
    b.click('[data-act="mode"][data-mode="login"]')
    b.fill("#nick", "динозаврик")          # другой регистр
    for i in [0, 1, 2]:
        b.click(f'[data-act="pick"][data-i="{i}"]')
    b.click('button[type="submit"]')
    b.wait_for_selector("text=Создать игру")
    b.click('[data-act="mine"]')
    b.wait_for_selector('[data-act="open"]')
    mine_txt = b.inner_text("#app")
    check("F вход с 2-го устройства (другой регистр ника) → видны свои игры, v2", "v2" in mine_txt, mine_txt[:150])
    shot(b, "F_my_games")

    # F2. Неверные картинки
    c = new_page(browser, "C")
    c.goto(BASE)
    c.wait_for_selector("#nick")
    c.click('[data-act="mode"][data-mode="login"]')
    c.fill("#nick", "Динозаврик")
    for i in [5, 6, 7]:
        c.click(f'[data-act="pick"][data-i="{i}"]')
    c.click('button[type="submit"]')
    c.wait_for_selector(".error-box")
    check("F2 неверный код → понятная ошибка", "не подходят" in c.inner_text(".error-box"))

    # G. Устаревший токен → экран входа (не экран ошибки)
    con = sqlite3.connect(DB)
    con.execute("UPDATE users SET token = 'revoked' WHERE nick_key = 'динозаврик'")
    con.commit()
    con.close()
    b.click('[data-act="back"]')
    b.wait_for_selector('[data-act="feed"]')
    b.click('[data-act="feed"]')
    b.wait_for_selector("#nick", timeout=5000)
    check("G устаревший токен → экран входа", b.locator("#nick").count() == 1 and "Ой" not in b.inner_text("#app"))

    # E. Сломанный генератор → экран ошибки с повтором, без падения
    e = new_page(browser, "E")
    register(e, "Ломастер", [3, 4, 5], base=BROKEN)
    e.click('[data-act="create"]')
    e.click('[data-act="theme"][data-id="forest"]')
    e.click('[data-act="hero"] >> nth=0')
    e.click('[data-act="goal"] >> nth=0')
    e.click('[data-act="create"]')
    e.wait_for_selector("text=Ой, не получилось", timeout=30000)
    has_retry = e.locator('[data-act="retry"]').count() == 1
    shot(e, "E_generator_error")
    e.click('[data-act="retry"]')
    e.wait_for_selector("text=Ой, не получилось", timeout=30000)
    e.click('[data-act="back"]')
    e.wait_for_selector("text=Твоя игра")
    check("E сбой генератора → «Ой, не получилось» + повтор + назад к сводке", has_retry)

    # K. Кнопка «назад» браузера → главная
    e.goto(BROKEN)
    e.wait_for_selector('[data-act="feed"]')
    e.click('[data-act="feed"]')
    e.wait_for_selector("text=Игры друзей")
    e.go_back()
    e.wait_for_selector('[data-act="create"]', timeout=5000)
    check("K «назад» браузера → главная", True)

    browser.close()

ok = all(r[1] for r in results)
for name, passed, extra in results:
    print(("✅" if passed else "❌"), name, "" if passed else f"| {extra}")
print("console errors:", [x for x in errors if "503" not in x and "400" not in x and "401" not in x])
print("ALL OK" if ok else "SOME FAILED")
