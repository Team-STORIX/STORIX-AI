"""증분 색인: 값 확인 · 중복 · 넣기와 지우기가 겹칠 때 · 실패 작품 모으기 (ES 없이)."""

import asyncio

from schemas.index import IndexWork, IndexWorksRequest
from serving.core.catalog import load_catalog_file
from serving.indexing.service import index_works
from tests.conftest import CATALOG_FILE

CATALOG = load_catalog_file(CATALOG_FILE)
WEBTOON = CATALOG.names("works_type")[0]
GENRE = CATALOG.names("genre")[0]
PLATFORM = CATALOG.names("platform")[0]


def work(work_id: int, title: str = "작품", **overrides) -> IndexWork:
    fields = {"work_id": work_id, "title": title, "genres": [GENRE], "work_type": WEBTOON, "platforms": [PLATFORM],
              "adult": False}
    return IndexWork.model_validate({**fields, **overrides})


class FakeIndexer:
    def __init__(self, failed_upserts=(), failed_deletes=()):
        self.upserted: list[IndexWork] = []
        self.deleted: list[int] = []
        self._failed_upserts, self._failed_deletes = list(failed_upserts), list(failed_deletes)

    async def upsert(self, works):
        self.upserted += works
        return [w.work_id for w in works if w.work_id in self._failed_upserts]

    async def delete(self, work_ids):
        self.deleted += work_ids
        return [i for i in work_ids if i in self._failed_deletes]


def run(request: IndexWorksRequest, indexer: FakeIndexer):
    return asyncio.run(index_works(request, indexer, CATALOG))


def test_upserts_and_deletes():
    indexer = FakeIndexer()
    response = run(IndexWorksRequest(upserts=[work(1), work(2)], delete_work_ids=[3]), indexer)

    assert [w.work_id for w in indexer.upserted] == [1, 2] and indexer.deleted == [3]
    assert (response.indexed, response.deleted, response.failed_work_ids) == (2, 1, [])


def test_unknown_genre_or_platform_is_not_indexed():
    indexer = FakeIndexer()
    response = run(IndexWorksRequest(upserts=[work(1), work(2, genres=["NOT_A_GENRE"]),
                                              work(3, platforms=["NOT_A_PLATFORM"])]), indexer)

    assert [w.work_id for w in indexer.upserted] == [1]
    assert response.indexed == 1 and response.failed_work_ids == [2, 3]


def test_same_work_twice_keeps_last():
    indexer = FakeIndexer()
    response = run(IndexWorksRequest(upserts=[work(1, "옛 제목"), work(1, "새 제목")]), indexer)

    assert [w.title for w in indexer.upserted] == ["새 제목"] and response.indexed == 1


def test_delete_wins_over_upsert():
    indexer = FakeIndexer()
    response = run(IndexWorksRequest(upserts=[work(1), work(2)], delete_work_ids=[1, 1]), indexer)

    assert [w.work_id for w in indexer.upserted] == [2] and indexer.deleted == [1]
    assert (response.indexed, response.deleted) == (1, 1)


def test_failed_works_are_reported():
    indexer = FakeIndexer(failed_upserts=[2], failed_deletes=[4])
    response = run(IndexWorksRequest(upserts=[work(1), work(2)], delete_work_ids=[3, 4]), indexer)

    assert (response.indexed, response.deleted, response.failed_work_ids) == (1, 1, [2, 4])


def test_empty_request_does_not_call_es():
    class NoCall:
        async def upsert(self, works):
            raise AssertionError

        async def delete(self, work_ids):
            raise AssertionError

    response = asyncio.run(index_works(IndexWorksRequest(), NoCall(), CATALOG))
    assert (response.indexed, response.deleted, response.failed_work_ids) == (0, 0, [])
