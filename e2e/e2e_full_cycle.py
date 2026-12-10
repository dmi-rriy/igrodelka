"""Сквозной прогон полного цикла в браузере: два пользователя, два «устройства»."""
import os
import sys

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
OUT = os.getenv("E2E_OUT", "e2e_shots")
errors = []


def shot(page, name):
    page.screenshot(path=f"{OUT}/{name}.png", full_page=True)


def register(page, nick, pics):
    page.goto(BASE)
    page.wait_for_selector("#nick")
    page.fill("#nick", nick)
    for i in pics:
        page.click(f'[data-act="pick"][data-i="{i}"]')
    page.click('button[type="submit"]')
    page.wait_for_selector("text=Создать игру")


def play_to_end(page, prefix):
    page.click('[data-act="start"]')
    for n in range(3):
        page.wait_for_selector('[data-act="choose"]')
        if n == 0:
            shot(page, f"{prefix}_scene1")
        page.click('[data-act="choose"] >> nth=0')
        page.wait_for_selector('[data-act="next"]')
        if n == 0:
            shot(page, f"{prefix}_reaction1")
        finished = "закончилось" in page.inner_text('[data-act="next"]')
        page.click('[data-act="next"]')
        if finished:
            break
    page.wait_for_selector("text=Играть снова")
    shot(page, f"{prefix}_end")


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.getenv("CHROME_PATH") or None, args=["--no-sandbox"])
    os.makedirs(OUT, exist_ok=True)
    phone = dict(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, locale="ru-RU")

    # ---------- Устройство 1: автор ----------
    a = browser.new_context(**phone).new_page()
    a.on("console", lambda m: m.type == "error" and errors.append(f"A: {m.text}"))
    a.on("pageerror", lambda e: errors.append(f"A pageerror: {e}"))
    a.goto(BASE)
    a.wait_for_selector("#nick")
    shot(a, "01_auth")
    register(a, "КосмоКот", [0, 4, 8])
    shot(a, "02_home")

    a.click('[data-act="create"]')
    shot(a, "03_theme")
    a.click('[data-act="theme"][data-id="space"]')
    a.click('[data-act="hero"] >> nth=0')
    shot(a, "04_goal")
    a.click('[data-act="goal"] >> nth=0')
    shot(a, "05_summary")
    a.click('[data-act="create"]')
    a.wait_for_selector('[data-act="start"]', timeout=60000)
    shot(a, "06_intro")
    play_to_end(a, "07_v1")

    # правка: сменить героя → версия 2
    a.click('[data-act="edit"]')
    a.wait_for_selector("text=Изменить игру")
    a.click('[data-act="chHero"]')
    a.click('[data-act="hero"] >> nth=3')
    shot(a, "08_edit")
    a.click('[data-act="save"]')
    a.wait_for_selector("text=Версия 2", timeout=60000)
    shot(a, "09_v2_intro")
    play_to_end(a, "10_v2")

    a.click('[data-act="publish"]')
    a.wait_for_selector("text=Игра опубликована", timeout=30000)
    shot(a, "11_published")

    # ---------- Устройство 2: другой ребёнок ----------
    b = browser.new_context(**phone).new_page()
    b.on("console", lambda m: m.type == "error" and errors.append(f"B: {m.text}"))
    b.on("pageerror", lambda e: errors.append(f"B pageerror: {e}"))
    register(b, "Лисичка", [1, 2, 3])
    b.click('[data-act="feed"]')
    b.wait_for_selector('[data-act="open"]')
    shot(b, "12_feed_other_user")
    b.click('[data-act="open"] >> nth=0')
    b.wait_for_selector('[data-act="start"]')
    shot(b, "13_other_intro")
    play_to_end(b, "14_other")
    has_edit = b.locator('[data-act="edit"]').count()

    # ---------- модерация в интерфейсе ----------
    b.click('[data-act="home"]')
    b.click('[data-act="create"]')
    b.click('[data-act="own"]')
    b.fill("#val", "пиши мне в телеграм @lisa")
    b.click('button[type="submit"]')
    b.click('[data-act="hero"] >> nth=0') if b.locator('[data-act="hero"]').count() else None
    browser.close()

print("errors:", errors)
print("other user sees edit button:", has_edit)
