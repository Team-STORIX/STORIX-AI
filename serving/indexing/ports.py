"""증분 색인 도메인의 인터페이스(Protocol). 구현은 serving/indexing/client/."""

from typing import Protocol

from schemas.index import IndexWork


class Catalog(Protocol):
    """serving.core.catalog.Catalog 중 색인이 쓰는 부분"""

    def names(self, kind: str) -> list[str]: ...


class WorkIndexer(Protocol):
    async def upsert(self, works: list[IndexWork]) -> list[int]:
        """작품 ID 를 문서 ID 로 덮어쓴다. 넣지 못한 작품 ID 를 돌려준다."""
        ...

    async def delete(self, work_ids: list[int]) -> list[int]:
        """문서를 지운다. 원래 없던 작품은 지운 것으로 본다. 지우지 못한 작품 ID 를 돌려준다."""
        ...
