"""Every test runs against temporary files: never the real database, settings or mail password."""
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config, db  # noqa: E402

_TMP = Path(tempfile.mkdtemp(prefix="ilanradar-test-"))
db.DB_PATH = _TMP / "import.db"  # app.server runs init_db() at import time
config.SETTINGS_PATH = _TMP / "settings.json"
config.MAIL_SECRET_PATH = _TMP / "mail_secret.json"


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(db.SCHEMA)
    yield c
    c.close()


@pytest.fixture
def tmpdb(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(config, "MAIL_SECRET_PATH", tmp_path / "mail_secret.json")
    db.init_db()
    return tmp_path
