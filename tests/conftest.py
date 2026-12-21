import pytest

from modules import database


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Fresh isolated SQLite database for each test."""
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setattr(database, "BACKUP_DIR", tmp_path / "backups")
    database.initialize_database()
    return database
