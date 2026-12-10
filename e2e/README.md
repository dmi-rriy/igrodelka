# Браузерные тесты (Playwright)

Проверяют интерфейс на мобильном экране так, как его видит ребёнок.

```bash
pip install playwright && python -m playwright install chromium
cd backend
# основной сервер (офлайн-генератор, чистая база)
LLM_PROVIDER=mock DB_PATH=/tmp/igro_e2e.db uvicorn app.main:app --port 8000 &
# второй сервер со «сломанным» генератором — для проверки экрана ошибки
LLM_PROVIDER=mock MOCK_BROKEN=true GENERATION_ATTEMPTS=2 DB_PATH=/tmp/igro_b.db uvicorn app.main:app --port 8002 &
cd ../e2e
python e2e_full_cycle.py   # вход → создание → игра → правка (v2) → публикация → другой игрок играет из ленты
python e2e_extended.py     # 15 сценариев: своя тема, идея словами, модерация, сбой генератора, вход со 2-го устройства…
```
Перед повторным запуском удалите базы `/tmp/igro_e2e.db*` и `/tmp/igro_b.db*` (ники уже заняты).
Скриншоты сохраняются в `e2e_shots/`.
