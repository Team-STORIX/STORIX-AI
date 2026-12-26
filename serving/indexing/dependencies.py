"""증분 색인 API 가 쓰는 구현체를 꺼내 주는 의존성 함수. 구현체는 serving/main.py 의 lifespan 이 app.state 에 둔다."""

from fastapi import Request

from serving.indexing.ports import Catalog, WorkIndexer


def get_indexer(request: Request) -> WorkIndexer:
    return request.app.state.indexer


def get_catalog(request: Request) -> Catalog:
    return request.app.state.catalog
