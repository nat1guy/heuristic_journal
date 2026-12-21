import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.main import create_app


@pytest.fixture
def client():
    app = create_app(Settings(db_path=":memory:"))
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db(client):
    with Session(client.app.state.engine) as s:
        yield s
