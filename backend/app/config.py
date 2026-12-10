"""Настройки приложения. Всё берётся из переменных окружения (или файла backend/.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


def _load_dotenv(path: Path) -> None:
    """Минимальный загрузчик .env, чтобы не тянуть лишнюю зависимость."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BACKEND_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    # Какой генератор использовать:
    #   "gigachat" — боевой (нужен GIGACHAT_CREDENTIALS);
    #   "mock"     — офлайн-генератор из шаблонов, для разработки и тестов без ключа;
    #   "auto"     — gigachat, если задан ключ, иначе mock.
    llm_provider: str = os.getenv("LLM_PROVIDER", "auto").lower()

    # GigaChat
    gigachat_credentials: str = os.getenv("GIGACHAT_CREDENTIALS", "")
    gigachat_scope: str = os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")
    gigachat_model: str = os.getenv("GIGACHAT_MODEL", "GigaChat-2-Max")
    gigachat_base_url: str = os.getenv("GIGACHAT_BASE_URL", "")  # пусто = адрес по умолчанию из SDK
    gigachat_auth_url: str = os.getenv("GIGACHAT_AUTH_URL", "")
    gigachat_verify_ssl: bool = _bool("GIGACHAT_VERIFY_SSL_CERTS", True)
    gigachat_ca_bundle: str = os.getenv("GIGACHAT_CA_BUNDLE_FILE", "")
    gigachat_temperature: float = float(os.getenv("GIGACHAT_TEMPERATURE", "0.9"))

    # Надёжность генерации
    generation_timeout_s: float = float(os.getenv("GENERATION_TIMEOUT_S", "45"))
    generation_attempts: int = int(os.getenv("GENERATION_ATTEMPTS", "3"))  # 1 попытка + 2 повтора
    generation_total_budget_s: float = float(os.getenv("GENERATION_TOTAL_BUDGET_S", "110"))  # ребёнок не ждёт дольше
    llm_concurrency: int = int(os.getenv("LLM_CONCURRENCY", "1"))  # у физлиц GigaChat = 1 поток
    queue_wait_s: float = float(os.getenv("QUEUE_WAIT_S", "60"))

    # Лимиты
    generations_per_hour: int = int(os.getenv("GENERATIONS_PER_HOUR", "15"))
    publishes_per_hour: int = int(os.getenv("PUBLISHES_PER_HOUR", "10"))
    # На площадке хакатона все сидят за одним IP (NAT) — лимиты по IP намеренно щедрые
    registrations_per_hour_per_ip: int = int(os.getenv("REGISTRATIONS_PER_HOUR_PER_IP", "60"))
    logins_per_10min_per_ip: int = int(os.getenv("LOGINS_PER_10MIN_PER_IP", "100"))
    logins_per_10min_per_nick: int = int(os.getenv("LOGINS_PER_10MIN_PER_NICK", "8"))

    # Хранилище и пути
    db_path: str = os.getenv("DB_PATH", str(BACKEND_DIR / "data" / "igrodelka.db"))
    themes_dir: str = os.getenv("THEMES_DIR", str(BACKEND_DIR / "themes"))
    banned_words_path: str = os.getenv("BANNED_WORDS_PATH", str(BACKEND_DIR / "banned_words.txt"))
    frontend_dir: str = os.getenv("FRONTEND_DIR", str(PROJECT_DIR / "frontend"))


settings = Settings()
