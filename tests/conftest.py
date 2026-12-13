"""Shared pytest fixtures using a deterministic throwaway SQLite seed database."""

import shutil
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.seed_db import build_seed_db


@pytest.fixture(scope="session")
def seed_db_path(tmp_path_factory) -> Path:
    """Build one deterministic throwaway DB for read-only tests across the session."""
    db_file = tmp_path_factory.mktemp("finanzas_seed") / "seed_test.db"
    build_seed_db(db_file, target_transactions=2400, seed=42)
    return db_file


@pytest.fixture()
def use_seed_db(seed_db_path, monkeypatch) -> Path:
    """Point config.DB_PATH and data.DB_PATH at the read-only session seed DB."""
    import config
    import data

    monkeypatch.setenv("FINANZAS_DB_PATH", str(seed_db_path))
    monkeypatch.setattr(config, "DB_PATH", seed_db_path)
    monkeypatch.setattr(data, "DB_PATH", seed_db_path)
    data.limpiar_cache()
    yield seed_db_path
    data.limpiar_cache()


@pytest.fixture()
def writable_seed_db(seed_db_path, tmp_path, monkeypatch) -> Path:
    """Isolated writable copy of the seed DB for mutation tests."""
    import config
    import data

    dst = tmp_path / "writable_seed.db"
    shutil.copy2(seed_db_path, dst)
    monkeypatch.setenv("FINANZAS_DB_PATH", str(dst))
    monkeypatch.setattr(config, "DB_PATH", dst)
    monkeypatch.setattr(data, "DB_PATH", dst)
    data.limpiar_cache()
    yield dst
    data.limpiar_cache()
