"""대화 API. POST /internal/search/stream 으로 질문 하나를 받아 처리(service.handle_question) 결과를 SSE 로 내보낸다."""

from fastapi import APIRouter, Depends, Header
from fastapi.responses import StreamingResponse

from schemas.search import SearchStreamRequest
from serving.answer.service import Answerer
from serving.chat.dependencies import get_answerer, get_candidate_finder, get_extractor
from serving.chat.service import handle_question
from serving.chat.sse import sse_stream
from serving.core.config import Settings, get_settings
from serving.core.logs import bind
from serving.core.security import require_internal_token
from serving.search.candidates import CandidateFinder
from serving.search.extract import ConditionExtractor

router = APIRouter(prefix="/internal/search", dependencies=[Depends(require_internal_token)])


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
