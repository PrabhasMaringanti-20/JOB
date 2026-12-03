import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    """Every test gets its own SQLite DB and output dir."""
    from jobpilot import config, db, pipeline

    monkeypatch.setenv("JOBPILOT_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    config.settings.cache_clear()
    db._engines.clear()
    monkeypatch.setattr(pipeline, "OUTPUT_DIR", tmp_path / "output")
    yield
    config.settings.cache_clear()
    db._engines.clear()


@pytest.fixture
def example_resume():
    return json.loads((ROOT / "profiles/example/resume.json").read_text())


@pytest.fixture
def example_cand():
    from jobpilot.config import load_candidate

    return load_candidate("example")
