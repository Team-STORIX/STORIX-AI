"""바깥 연결이 없을 때 쓰는 빈 구현. ES 주소가 없거나(검색 불가), 조건 추출 없이 돌릴 때(테스트 · 비교)."""

from schemas.search import ChatContext
from serving.search.exceptions import SearchUnavailable
from serving.search.models import Candidate, ExtractResult, SearchState


class NoConditionExtractor:
    """조건 추출 없이 질문 원문으로만 검색할 때 (테스트 · 비교 실험)."""

    async def extract(self, question: str, context: ChatContext) -> ExtractResult:
        return ExtractResult()


class NotReadyCandidateFinder:
    """검색(AI-07)이 붙기 전 자리. 항상 SearchUnavailable."""

    async def find(self, state: SearchState) -> list[Candidate]:
        raise SearchUnavailable("검색이 아직 연결되지 않았다")

    async def resolve_titles(self, titles: tuple[str, ...], strict: bool = False) -> dict[str, list[int]]:
        raise SearchUnavailable("검색이 아직 연결되지 않았다")
