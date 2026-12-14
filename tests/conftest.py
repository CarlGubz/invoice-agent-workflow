import os
from pathlib import Path

import pytest

SAMPLES = Path(__file__).parent.parent / "sample_invoices"


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """Fresh ERP and checkpoint databases for every test; offline extractor."""
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("ERP_DB_PATH", str(tmp_path / "erp.db"))
    monkeypatch.setenv("CHECKPOINT_DB_PATH", str(tmp_path / "checkpoints.db"))
    from app.config import get_settings

    get_settings.cache_clear()
    from app import erp

    erp.init_erp()
    yield
    get_settings.cache_clear()


@pytest.fixture
def sample():
    return lambda name: (SAMPLES / name).read_text()


os.environ.setdefault("LLM_PROVIDER", "fake")
