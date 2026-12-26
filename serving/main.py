"""앱 조립. 설정 · 로그를 켜고, 기동 때 구현체(ES · Claude)를 만들어 app.state 에 두고, 라우터(대화 · 증분 색인)를 붙인다."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from serving.chat.api import router as chat_router
from serving.chat.dependencies import get_anthropic_client
from serving.core.catalog import load_catalog
from serving.core.config import get_settings
from serving.core.errors import install as install_error_handlers
from serving.core.logs import setup_logging
from serving.core.security import require_internal_token
from serving.indexing.api import router as indexing_router
from serving.indexing.client.es_client import EsWorkIndexer
from serving.indexing.client.fallback import NotReadyWorkIndexer
from serving.search.client.fallback import NotReadyCandidateFinder
from serving.search.client.claude_extractor import ClaudeConditionExtractor
from serving.search.client.es_client import EsCandidateFinder, es_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # 작품 enum 카탈로그. 못 받으면 기동 실패
    app.state.catalog = await load_catalog(get_settings())
    app.state.extractor = ClaudeConditionExtractor(get_anthropic_client(), get_settings(), app.state.catalog)
    es = es_client(settings) if (settings := get_settings()).es_url else None
    app.state.finder = EsCandidateFinder(es, app.state.catalog, settings) if es else NotReadyCandidateFinder()
    app.state.indexer = EsWorkIndexer(es) if es else NotReadyWorkIndexer()
    try:
        yield
    finally:
        if es is not None:
            await es.close()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="STORIX-AI", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    install_error_handlers(app)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "UP", "pipelineVersion": get_settings().pipeline_version}

    @app.get("/internal/ping", dependencies=[Depends(require_internal_token)])
    def internal_ping() -> dict[str, str]:
        return {"status": "OK"}

    app.include_router(chat_router)
    app.include_router(indexing_router)
    return app


app = create_app()
