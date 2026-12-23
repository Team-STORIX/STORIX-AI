"""ES 주소가 없을 때 쓰는 빈 구현. 항상 IndexUnavailable."""

from schemas.index import IndexWork
from serving.indexing.exceptions import IndexUnavailable


class NotReadyWorkIndexer:
    async def upsert(self, works: list[IndexWork]) -> list[int]:
        raise IndexUnavailable("ES 가 연결되지 않았다")

    async def delete(self, work_ids: list[int]) -> list[int]:
        raise IndexUnavailable("ES 가 연결되지 않았다")
