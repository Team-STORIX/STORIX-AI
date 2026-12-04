"""검색 API. POST /internal/search/stream 을 받아 질문 처리(service.usecase)를 SSE 로 내보낸다.

구현체(ES · Claude)는 기동 때 serving/main.py 의 lifespan 이 만들어 app.state 에 둔다.
여기 의존성 함수가 그걸 꺼내 넘긴다 (Spring 의 @Bean 주입 자리).
"""

from functools import lru_cache

import anthropic
from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse

from schemas.search import SearchStreamRequest
from serving.core.config import Settings, get_settings
from serving.core.logs import bind
from serving.core.security import require_internal_token
from serving.search.api.sse import sse_stream
from serving.search.client.claude_answerer import ClaudeAnswerer
from serving.search.service.answer import Answerer
from serving.search.service.candidates import CandidateFinder
from serving.search.service.extract import ConditionExtractor
from serving.search.service.usecase import handle_question

router = APIRouter(prefix="/internal/search", dependencies=[Depends(require_internal_token)])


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


@router.post("/stream")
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
    events = handle_question(request, extractor, finder, answerer, settings)
    return StreamingResponse(
        sse_stream(events, settings.heartbeat_seconds),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
