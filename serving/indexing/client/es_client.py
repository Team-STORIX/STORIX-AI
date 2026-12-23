"""WorkIndexer 의 ES 구현. 별칭 works_ai 가 가리키는 인덱스에 쓴다.

문서 모양은 전체 색인(indexing/full_index.py)과 같다: _id = 작품 ID, _source = IndexWork.
ES 에 연결이 안 되거나 별칭이 없으면 IndexUnavailable. 별칭 없이 쓰면 ES 가 works_ai 라는 보통 인덱스를 새로 만들어
전체 색인이 별칭을 붙이지 못하게 되므로, 먼저 별칭을 확인하고 bulk 에도 require_alias 를 건다.
"""

import logging

from elasticsearch import ApiError, AsyncElasticsearch, TransportError
from elasticsearch.helpers import async_streaming_bulk

from schemas.index import IndexWork
from serving.indexing.exceptions import IndexUnavailable
from serving.search.query import ALIAS

log = logging.getLogger(__name__)

# ApiError: ES 가 오류로 응답 (401 · 403 권한, 404 별칭 없음, 400 …). TransportError: 연결 실패 · 시간 초과
ES_ERRORS = (ApiError, TransportError)


class EsWorkIndexer:
    def __init__(self, es: AsyncElasticsearch):
        self._es = es

    async def _bulk(self, actions: list[dict], ok_statuses: tuple[int, ...] = ()) -> list[int]:
        failed: list[int] = []
        try:
            if not await self._es.indices.exists_alias(name=ALIAS):
                log.warning("별칭 %s 가 없어 색인하지 않음", ALIAS)
                raise IndexUnavailable(f"별칭 {ALIAS} 없음")
            async for ok, item in async_streaming_bulk(self._es, actions, chunk_size=500, raise_on_error=False,
                                                       max_retries=1, require_alias=True):
                (op, result), = item.items()
                if not ok and result.get("status") not in ok_statuses:
                    log.warning("색인 실패", extra={"fields": {"op": op, "workId": result.get("_id"),
                                                             "status": result.get("status")}})
                    failed.append(int(result["_id"]))
        except ES_ERRORS as e:
            log.warning("ES 색인 실패: %s", e.__class__.__name__,
                        extra={"fields": {"esStatus": getattr(e, "status_code", None)}})
            raise IndexUnavailable("ES 색인 실패") from e
        return failed

    async def upsert(self, works: list[IndexWork]) -> list[int]:
        return await self._bulk([{"_op_type": "index", "_index": ALIAS, "_id": str(w.work_id),
                                  "_source": w.model_dump(mode="json")} for w in works])

    async def delete(self, work_ids: list[int]) -> list[int]:
        # 원래 없던 작품(404)은 지운 것으로 본다
        return await self._bulk([{"_op_type": "delete", "_index": ALIAS, "_id": str(i)} for i in work_ids],
                                ok_statuses=(404,))
