import pytest
from fastapi.testclient import TestClient

from app import config, db

TOKEN = "test-token"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "INGEST_TOKEN", TOKEN)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.reset_engine(f"sqlite:///{tmp_path / 'test.db'}")
    from app.main import app
    with TestClient(app) as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        yield c
    db.reset_engine()
