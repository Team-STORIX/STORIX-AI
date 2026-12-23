"""ES 가 오류로 응답하면(403 권한 등) 검색 · 증분 색인 모두 '쓸 수 없음' 으로 끝난다 (500 이 아니라). ES 없이."""

import asyncio
from types import SimpleNamespace

import pytest
from elastic_transport import ApiResponseMeta, HttpHeaders, NodeConfig
from elasticsearch import AuthorizationException

from serving.indexing.client.es_client import EsWorkIndexer
from serving.indexing.exceptions import IndexUnavailable
from serving.search.client import es_client as search_client
from serving.search.exceptions import SearchUnavailable
from tests.indexing.test_index_service import work


def forbidden() -> AuthorizationException:
    meta = ApiResponseMeta(status=403, http_version="1.1", headers=HttpHeaders(), duration=0.0,
                           node=NodeConfig("http", "localhost", 9200))
    return AuthorizationException("security_exception", meta=meta, body={})


class ForbiddenEs:
    def __init__(self):
        async def deny(*args, **kwargs):
            raise forbidden()
        self.indices = SimpleNamespace(exists_alias=deny)
        self.search = deny


def test_indexer_turns_es_403_into_unavailable():
    with pytest.raises(IndexUnavailable):
        asyncio.run(EsWorkIndexer(ForbiddenEs()).upsert([work(1)]))


def test_search_turns_es_403_into_unavailable():
    finder = search_client.EsCandidateFinder.__new__(search_client.EsCandidateFinder)
    finder._es = ForbiddenEs()
    with pytest.raises(SearchUnavailable):
        asyncio.run(finder._search({"query": {"match_all": {}}}))


def test_api_answers_503_on_es_403(client):
    from serving.indexing.dependencies import get_indexer

    client.app.dependency_overrides[get_indexer] = lambda: EsWorkIndexer(ForbiddenEs())
    body = {"upserts": [work(1).model_dump(mode="json", by_alias=True)]}
    response = client.post("/internal/index/works", json=body, headers={"X-Internal-Token": "test-token"})
    assert response.status_code == 503 and response.json()["code"] == "SEARCH_UNAVAILABLE"
