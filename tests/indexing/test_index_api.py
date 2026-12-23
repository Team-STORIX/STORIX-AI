"""POST /internal/index/works: 토큰 · 응답 모양 · ES 없을 때 503 · 요청 크기 제한."""

from serving.core.catalog import load_catalog_file
from serving.indexing.dependencies import get_indexer
from tests.conftest import CATALOG_FILE

CATALOG = load_catalog_file(CATALOG_FILE)
WORK = {"workId": 1, "title": "작품", "genres": [CATALOG.names("genre")[0]],
        "workType": CATALOG.names("works_type")[0], "platforms": [CATALOG.names("platform")[0]], "adult": False}
TOKEN = {"X-Internal-Token": "test-token"}


class FakeIndexer:
    async def upsert(self, works):
        return []

    async def delete(self, work_ids):
        return []


def test_requires_token(client):
    assert client.post("/internal/index/works", json={"upserts": [WORK]}).status_code == 401


def test_indexes_and_answers_in_camel_case(client):
    client.app.dependency_overrides[get_indexer] = FakeIndexer
    response = client.post("/internal/index/works", json={"upserts": [WORK], "deleteWorkIds": [2]}, headers=TOKEN)

    assert response.status_code == 200
    assert response.json() == {"indexed": 1, "deleted": 1, "failedWorkIds": []}


def test_no_es_is_503_search_unavailable(client):
    # conftest 는 STORIX_AI_ES_URL 을 지워서 빈 구현(NotReadyWorkIndexer)이 들어간다
    response = client.post("/internal/index/works", json={"upserts": [WORK]}, headers=TOKEN)

    assert response.status_code == 503
    assert response.json()["code"] == "SEARCH_UNAVAILABLE"


def test_too_many_works_is_422(client):
    response = client.post("/internal/index/works", json={"deleteWorkIds": list(range(501))}, headers=TOKEN)

    assert response.status_code == 422 and response.json()["fields"] == ["body.deleteWorkIds"]
