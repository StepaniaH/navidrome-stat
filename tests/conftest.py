import pytest

from src.listenbrainz_ingest import playing_now_store

pytest_plugins = ("pytest_asyncio",)


@pytest.fixture(autouse=True)
def _reset_playing_now_store():
    playing_now_store.reset()
    yield
    playing_now_store.reset()


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "test.db")


@pytest.fixture
def isolated_db(db_path, monkeypatch):
    monkeypatch.setattr("src.config.DATABASE_PATH", db_path)
    return db_path
