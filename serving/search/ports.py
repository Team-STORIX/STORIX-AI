"""검색 도메인의 인터페이스(Protocol). 구현은 serving/search/client/ 와 serving/core/catalog.py.

Python Protocol 은 상속 없이 메서드 모양만 맞으면 그 타입으로 본다.
"""

from typing import Protocol

from schemas.search import ChatContext
from serving.search.models import Candidate, ExtractResult, SearchState


class Catalog(Protocol):
    """serving.core.catalog.Catalog 중 파이프라인이 쓰는 부분. 파이프라인이 BE 클라이언트(httpx)를 import 하지 않게"""

    def names(self, kind: str) -> list[str]: ...

    def label(self, kind: str, name: str) -> str: ...

    @property
    def selectable_works_types(self) -> list[str]: ...


class ConditionExtractor(Protocol):
    async def extract(self, question: str, context: ChatContext) -> ExtractResult: ...


class CandidateFinder(Protocol):
    async def find(self, state: SearchState) -> list[Candidate]:
        """조건(state.conditions) · 제목 찾기 결과 · 정책(state.request.policy)으로 후보를 찾는다."""
        ...

    async def resolve_titles(self, titles: tuple[str, ...], strict: bool = False) -> dict[str, list[int]]:
        """질문에 나온 제목 → 작품 ID. strict 면 정확히 · 구절만 (조각 비슷함은 안 봄). 제목 · 별칭에 띄어쓰기 · 일부 차이까지 맞춘다 (오타로 WORK_NOT_FOUND 가 나지 않게).
        못 찾은 제목은 빠진다."""
        ...
