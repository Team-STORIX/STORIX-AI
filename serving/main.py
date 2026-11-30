from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

import anthropic
from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import StreamingResponse

from schemas.search import SearchStreamRequest
from serving.catalog import load_catalog
from serving.logs import bind, setup_logging
from serving.config import Settings, get_settings
from serving.pipeline.answer import Answerer, ClaudeAnswerer
from serving.pipeline.extract import ClaudeConditionExtractor, ConditionExtractor
from serving.pipeline.run import run_search
from serving.pipeline.search import CandidateFinder, NotReadyCandidateFinder
from serving.search_es import EsCandidateFinder, es_client
from serving.security import require_internal_token
from serving.sse import sse_stream


@lru_cache
def get_anthropic_client() -> anthropic.AsyncAnthropic:
    # 스트림 전체 시간은 파이프라인의 answer_timeout_seconds 가 자른다. 여기서는 연결 · 조각 사이만
    return anthropic.AsyncAnthropic(timeout=anthropic.Timeout(60.0, connect=5.0), max_retries=1)


def get_candidate_finder(request: Request) -> CandidateFinder:
    return request.app.state.finder


def get_extractor(request: Request) -> ConditionExtractor:
    # 시스템 프롬프트 · 출력 스키마는 catalog 로만 정해져서 기동 때 한 번 만든다
    return request.app.state.extractor


def get_answerer(settings: Settings = Depends(get_settings)) -> Answerer:
    return ClaudeAnswerer(get_anthropic_client(), settings)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # 작품 enum 카탈로그. 못 받으면 기동 실패
    app.state.catalog = await load_catalog(get_settings())
    app.state.extractor = ClaudeConditionExtractor(get_anthropic_client(), get_settings(), app.state.catalog)
    es = es_client(settings) if (settings := get_settings()).es_url else None
    app.state.finder = EsCandidateFinder(es, app.state.catalog, settings) if es else NotReadyCandidateFinder()
    try:
        yield
    finally:
        if es is not None:
            await es.close()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="STORIX-AI", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "UP", "pipelineVersion": get_settings().pipeline_version}

    @app.get("/internal/ping", dependencies=[Depends(require_internal_token)])
    def internal_ping() -> dict[str, str]:
        return {"status": "OK"}

    @app.post("/internal/search/stream", dependencies=[Depends(require_internal_token)])
    async def search_stream(
        request: SearchStreamRequest,
        settings: Settings = Depends(get_settings),
        extractor: ConditionExtractor = Depends(get_extractor),
        finder: CandidateFinder = Depends(get_candidate_finder),
        answerer: Answerer = Depends(get_answerer),
        trace_id: str | None = Header(default=None, alias="X-Trace-Id", max_length=128),
    ) -> StreamingResponse:
        # 이 요청 안의 로그(조건 추출 · 답변 · SSE)에 같이 붙는다. BE MDC 와 같은 키라 traceId · messageId 로 Spring 로그와 이어 본다
        bind(traceId=trace_id, messageId=request.message_id, chatId=request.chat_id,
             pipelineVersion=settings.pipeline_version)
        events = run_search(request, extractor, finder, answerer, settings)
        return StreamingResponse(
            sse_stream(events, settings.heartbeat_seconds),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


app = create_app()
