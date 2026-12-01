from pathlib import Path

import pytest

from infra_tracker import config, db
from infra_tracker.config import get_project

FIX = Path(__file__).parent / "fixtures"


def fixture_text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.fixture
def project():
    return get_project("jagtial-karimnagar-nh563")


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    from infra_tracker import places
    monkeypatch.setattr(places, "ORIGINALS", tmp_path / "originals" / "geonames")  # never the real downloads
    return db.get_engine(f"sqlite:///{tmp_path / 'test.db'}")
