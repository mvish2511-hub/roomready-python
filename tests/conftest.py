"""Every test gets its own SQLite file, a fixed clock it can move, and the seed files from the repo."""
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from roomready.app import create_app
from roomready.clock import FixedClock, get_clock
from roomready.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 9, 28, 10, 40, tzinfo=timezone.utc)      # Monday, twenty to eleven: the guest in 214 leaves
P = "/properties/harbour-view"


def make_settings(tmp_path: Path, **overrides) -> Settings:
    db = (tmp_path / "roomready-test.db").as_posix()
    values = {"database_url": f"sqlite:///{db}","seed_dir": str(ROOT / "seed")}
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture
def clock()-> FixedClock:
    return FixedClock(T0)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def app(settings, clock):
    app = create_app(settings)
    app.dependency_overrides[get_clock] = lambda: clock
    return app


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def db(app):
    """A fresh session factory for looking at rows the API wrote."""
    return app.state.sessionmaker


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def checkout(client, room: str = "214", at: str | None = None, arrival_at: str | None = None) -> dict:
    body = {"room": room, "at": at or iso(T0)}
    if arrival_at:
        body["arrival_at"] = arrival_at
    r = client.post("/checkouts", json=body)
    assert r.status_code == 201, r.text
    return r.json()



def room(client, no="214") -> dict:
    r = client.get(f"{P}/rooms/{no}")
    assert r.status_code == 200, r.text
    return r.json()
