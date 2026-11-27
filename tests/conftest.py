import pytest
from fastapi.testclient import TestClient

from app.database import Database
from app.main import create_app
from app.service import InventoryService


@pytest.fixture
def database(tmp_path):
    database = Database(tmp_path / "inventory.sqlite3")
    database.initialize()
    return database


@pytest.fixture
def inventory(database):
    return InventoryService(database)


@pytest.fixture
def client(database):
    with TestClient(create_app(database.path), base_url="http://localhost") as client:
        yield client
