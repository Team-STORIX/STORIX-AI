"""③ 검색을 ES(works_ai 별칭)로. CandidateFinder 구현. 쿼리 본문은 serving/pipeline/query.py 가 만든다.

ES 에 연결이 안 되거나 인덱스가 없으면 SearchUnavailable → SSE error(SEARCH_UNAVAILABLE).
"""

import logging

from elasticsearch import AsyncElasticsearch, ConnectionError, ConnectionTimeout, NotFoundError, TransportError

from serving.catalog import Catalog
from serving.config import Settings
from serving.pipeline.query import ALIAS, build_query, shown_referent_query, title_queries
from serving.pipeline.search import SearchUnavailable
from serving.pipeline.state import Candidate, SearchState

log = logging.getLogger(__name__)

ES_ERRORS = (ConnectionError, ConnectionTimeout, NotFoundError, TransportError)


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
            log.warning("ES 검색 실패: %s", e.__class__.__name__)
            raise SearchUnavailable("ES 검색 실패") from e
        return response["hits"]["hits"]

    async def find(self, state: SearchState) -> list[Candidate]:
        # "그 육아물" → 보여 준 작품 안에서 먼저 한 작품을 골라 기준 작품으로
        if (referent := shown_referent_query(state)) is not None:
            for hit in await self._search(referent):
                work_id = int(hit["_id"])
                if work_id not in state.reference_work_ids:
                    state.reference_work_ids = (*state.reference_work_ids, work_id)
        hits = await self._search(build_query(state, self._size))
        return [self._candidate(hit["_source"]) for hit in hits]

    async def resolve_titles(self, titles: tuple[str, ...]) -> dict[str, list[int]]:
        found: dict[str, list[int]] = {}
        for title in titles:
            for body in title_queries(title):
                hits = await self._search(body)
                if hits:
                    found[title] = [int(hit["_id"]) for hit in hits]
                    break
        return found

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
