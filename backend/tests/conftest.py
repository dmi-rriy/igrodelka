import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["LLM_PROVIDER"] = "mock"
os.environ["GIGACHAT_CREDENTIALS"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app import db, generator  # noqa: E402
from app.config import settings  # noqa: E402
from app.providers import get_provider  # noqa: E402
from app.themes import load_themes  # noqa: E402


def set_setting(name, value):
    object.__setattr__(settings, name, value)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    set_setting("llm_provider", "mock")
    set_setting("generation_timeout_s", 2.0)
    set_setting("generations_per_hour", 15)
    get_provider.cache_clear()
    load_themes.cache_clear()
    generator._semaphore = None
    db.reset_for_tests(str(tmp_path / "test.db"))
    from app.main import app

    with TestClient(app) as c:
        yield c


def register(client, nickname, secret=(0, 1, 2)):
    res = client.post("/api/register", json={"nickname": nickname, "secret": list(secret)})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def new_game(client, headers, **params):
    body = {"theme": "space", "hero": "робот Бип", "goal": "подготовить экспедицию", "difficulty": "normal", **params}
    res = client.post("/api/games", json=body, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()
