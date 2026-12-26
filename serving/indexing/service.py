"""증분 색인 한 번. 작품 적재 · 수정 · 삭제 때 Spring 이 부른다 (POST /internal/index/works).

- 장르 · 플랫폼 값이 catalog 에 없는 작품은 넣지 않고 failedWorkIds 로 돌려준다 (검색 필터에 안 걸리는 문서가 생기지 않게)
- 같은 요청에 같은 작품이 여러 번 있으면 마지막 것만 넣는다
- 넣을 작품과 지울 작품에 같은 ID 가 있으면 지운다 (삭제가 마지막 상태)
- 같은 요청을 다시 보내도 결과가 같다. Spring 은 실패한 작품만 다시 보내면 된다
"""

import logging

from schemas.index import IndexWork, IndexWorksRequest, IndexWorksResponse
from serving.indexing.ports import Catalog, WorkIndexer

log = logging.getLogger(__name__)


def unknown_values(work: IndexWork, catalog: Catalog) -> bool:
    return bool(set(work.genres) - set(catalog.names("genre"))
                or set(work.platforms) - set(catalog.names("platform")))


async def index_works(request: IndexWorksRequest, indexer: WorkIndexer, catalog: Catalog) -> IndexWorksResponse:
    deletes = list(dict.fromkeys(request.delete_work_ids))
    latest = {w.work_id: w for w in request.upserts}
    candidates = [w for w in latest.values() if w.work_id not in set(deletes)]
    rejected = [w.work_id for w in candidates if unknown_values(w, catalog)]
    upserts = [w for w in candidates if w.work_id not in rejected]

    failed_upserts = await indexer.upsert(upserts) if upserts else []
    failed_deletes = await indexer.delete(deletes) if deletes else []

    response = IndexWorksResponse(
        indexed=len(upserts) - len(failed_upserts),
        deleted=len(deletes) - len(failed_deletes),
        failed_work_ids=list(dict.fromkeys([*rejected, *failed_upserts, *failed_deletes])),
    )
    log.info("index finished", extra={"fields": {
        "indexed": response.indexed, "deleted": response.deleted, "rejected": len(rejected),
        "failed": len(response.failed_work_ids),
    }})
    return response
