from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from serving.core.config import get_settings

CATALOG_FILE = Path(__file__).parent / "fixtures" / "works_catalog.json"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("STORIX_AI_INTERNAL_TOKEN", "test-token")
    monkeypatch.setenv("STORIX_AI_CATALOG_FILE", str(CATALOG_FILE))
    monkeypatch.delenv("STORIX_AI_ES_URL", raising=False)
    get_settings.cache_clear()
    from serving.main import create_app

    # with 로 열어야 lifespan(카탈로그 · 추출기 · 검색 준비)이 돈다
    with TestClient(create_app()) as test_client:
        yield test_client
    get_settings.cache_clear()
