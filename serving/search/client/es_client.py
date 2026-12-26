"""③ 검색을 ES(works_ai 별칭)로. CandidateFinder 구현. 쿼리 본문은 serving/search/query.py 가 만든다.

ES 에 연결이 안 되거나 인덱스가 없으면 SearchUnavailable → SSE error(SEARCH_UNAVAILABLE).
"""

import logging

from elasticsearch import ApiError, AsyncElasticsearch, TransportError

from serving.core.catalog import Catalog
from serving.core.config import Settings
from serving.search.query import ALIAS, build_query, pick_title_hits, shown_referent_query, title_queries
from serving.search.exceptions import SearchUnavailable
from serving.search.models import Candidate, SearchState

log = logging.getLogger(__name__)

# ApiError: ES 가 오류로 응답 (401 · 403 권한, 404 별칭 없음, 400 …). TransportError: 연결 실패 · 시간 초과
ES_ERRORS = (ApiError, TransportError)


def es_client(settings: Settings) -> AsyncElasticsearch:
    auth = None
    if settings.es_user and settings.es_password:
        auth = (settings.es_user, settings.es_password.get_secret_value())
    return AsyncElasticsearch(settings.es_url, basic_auth=auth, request_timeout=settings.es_timeout_seconds,
                              retry_on_timeout=False, max_retries=1)


class EsCandidateFinder:
    def __init__(self, es: AsyncElasticsearch, catalog: Catalog, settings: Settings):
        self._es = es
        self._catalog = catalog
        self._size = settings.search_size

    async def _search(self, body: dict) -> list[dict]:
        try:
            response = await self._es.search(index=ALIAS, **body)
        except ES_ERRORS as e:
            log.warning("ES 검색 실패: %s", e.__class__.__name__,
                        extra={"fields": {"esStatus": getattr(e, "status_code", None)}})
            raise SearchUnavailable("ES 검색 실패") from e
        return response["hits"]["hits"]

    async def find(self, state: SearchState) -> list[Candidate]:
        # "그 육아물" → 보여 준 작품 안에서 먼저 한 작품을 골라 기준 작품으로
        if (referent := shown_referent_query(state)) is not None:
            for hit in await self._search(referent):
                work_id = int(hit["_id"])
                if work_id not in state.reference_work_ids:
                    state.reference_work_ids = (*state.reference_work_ids, work_id)
        state.search_summary = self._summary(state)
        hits = await self._search(build_query(state, self._size))
        return [self._candidate(hit["_source"]) for hit in hits]

    async def resolve_titles(self, titles: tuple[str, ...], strict: bool = False) -> dict[str, list[int]]:
        found: dict[str, list[int]] = {}
        for title in titles:
            queries = title_queries(title)
            for body in (queries[:2] if strict else queries):
                hits = await self._search(body)
                if hits:
                    found[title] = pick_title_hits(hits)
                    break
        return found

    def _summary(self, state: SearchState) -> str:
        """답변 모델에 넘길 이번 검색 조건. 대화 전체에서 쌓인 단서를 사람이 읽는 말로."""
        c = state.conditions
        parts = []
        if c.work_types:
            parts.append("유형 " + ", ".join(self._label("works_type", t) for t in c.work_types))
        if c.genres:
            parts.append("장르 " + ", ".join(self._label("genre", g) for g in c.genres))
        if c.platforms:
            parts.append("플랫폼 " + ", ".join(self._label("platform", p) for p in c.platforms))
        if c.keywords:
            parts.append("찾는 소재 · 분위기 " + ", ".join(c.keywords))
        if c.exclude_keywords:
            parts.append("빼 달라고 한 것 " + ", ".join(c.exclude_keywords))
        if c.reference_titles:
            parts.append("예로 든 작품 " + ", ".join(c.reference_titles))
        elif state.from_favorites:
            parts.append("사용자의 관심 작품과 비슷한 작품을 찾음")
        elif state.from_preferred:
            parts.append("질문에 단서가 없어 사용자가 튜토리얼에서 고른 작품과 비슷한 작품을 찾음")
        elif state.reference_work_ids:
            parts.append("이전에 보여 준 작품 중 비슷하게 찾을 작품이 있음")
        return " · ".join(parts)

    def _label(self, kind: str, name: str) -> str:
        try:
            return self._catalog.label(kind, name)
        except KeyError:
            return name

    def _candidate(self, source: dict) -> Candidate:
        genres = source.get("genres") or []
        return Candidate(
            work_id=int(source["work_id"]),
            title=source.get("title", ""),
            works_type=self._label("works_type", source.get("work_type", "")),
            genre=self._label("genre", genres[0]) if genres else None,
            description=source.get("description", ""),
            tags=tuple(source.get("tags") or ()),
            adult=bool(source.get("adult")),
            platforms=tuple(self._label("platform", p) for p in source.get("platforms") or ()),
            authors=tuple(source.get("authors") or ()),
        )
