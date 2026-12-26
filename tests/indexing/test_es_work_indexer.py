"""증분 색인을 ES 에 실제로 (ES 있을 때만). 넣기 · 덮어쓰기 · 지우기 · 없는 작품 지우기 · 별칭 없을 때."""

import asyncio
import os
import uuid

import pytest

from indexing import es_index
from indexing.es_index import create_index, point_alias
from schemas.index import IndexWork
from serving.core.config import Settings
from serving.indexing.exceptions import IndexUnavailable
from tests.indexing.test_index_service import work

ES_URL = os.environ.get("STORIX_AI_TEST_ES_URL")


def indexer():
    from serving.indexing.client.es_client import EsWorkIndexer
    from serving.search.client.es_client import es_client

    return EsWorkIndexer(es_client(Settings(internal_token="t", es_url=ES_URL)))


def call(method: str, arg):
    async def go():
        i = indexer()
        try:
            return await getattr(i, method)(arg)
        finally:
            await i._es.close()
    return asyncio.run(go())


@pytest.fixture
def sync_es():
    if not ES_URL:
        pytest.skip("STORIX_AI_TEST_ES_URL 없음")
    from elasticsearch import Elasticsearch

    es = Elasticsearch(ES_URL)
    if es.indices.exists_alias(name=es_index.ALIAS):
        pytest.skip("이 ES 에 이미 works_ai 별칭이 있어 건드리지 않는다")
    yield es
    es.close()


@pytest.fixture
def alias_index(sync_es):
    name = create_index(sync_es, f"test_{uuid.uuid4().hex[:8]}")
    point_alias(sync_es, name)
    yield name
    sync_es.indices.delete(index=name)


def test_upsert_overwrite_and_delete(sync_es, alias_index):
    assert call("upsert", [work(1, "옛 제목"), work(2)]) == []
    assert call("upsert", [work(1, "새 제목")]) == []
    sync_es.indices.refresh(index=alias_index)
    assert sync_es.count(index=alias_index)["count"] == 2
    source = sync_es.get(index=alias_index, id="1")["_source"]
    assert IndexWork.model_validate(source).title == "새 제목"

    # 999 는 원래 없던 작품이라 지운 것으로 본다
    assert call("delete", [2, 999]) == []
    sync_es.indices.refresh(index=alias_index)
    assert sync_es.count(index=alias_index)["count"] == 1


def test_no_alias_is_unavailable(sync_es):
    # 별칭 없이 쓰면 ES 가 별칭 이름으로 인덱스를 새로 만들어 버리므로 막아야 한다
    with pytest.raises(IndexUnavailable):
        call("upsert", [work(1)])
    assert not sync_es.indices.exists(index=es_index.ALIAS)
