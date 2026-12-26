"""증분 색인 API. POST /internal/index/works 로 작품 적재 · 수정 · 삭제를 받아 검색 색인에 바로 반영한다."""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from schemas.events import ErrorCode
from schemas.index import IndexWorksRequest, IndexWorksResponse
from serving.core.errors import error_body
from serving.core.security import require_internal_token
from serving.indexing.dependencies import get_catalog, get_indexer
from serving.indexing.exceptions import IndexUnavailable
from serving.indexing.ports import Catalog, WorkIndexer
from serving.indexing.service import index_works

router = APIRouter(prefix="/internal/index", dependencies=[Depends(require_internal_token)])


@router.post("/works", response_model=IndexWorksResponse, response_model_by_alias=True)
async def index_works_api(
    request: IndexWorksRequest,
    indexer: WorkIndexer = Depends(get_indexer),
    catalog: Catalog = Depends(get_catalog),
) -> IndexWorksResponse | JSONResponse:
    try:
        return await index_works(request, indexer, catalog)
    except IndexUnavailable:
        # 요청 전체를 다시 보내도 결과가 같아서 Spring 이 그대로 다시 보내면 된다
        return JSONResponse(error_body(ErrorCode.SEARCH_UNAVAILABLE, "검색 색인에 연결할 수 없어요"), status_code=503)
