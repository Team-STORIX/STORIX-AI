"""질문 하나를 SSE 이벤트 흐름으로. ① extract → 제목 찾기 → ②③ search → ⑦ answer 순서로 state 를 넘긴다.

progress → token(여러 번) → works → done, 실패하면 error 로 끝난다."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator

import anthropic

from schemas.events import (
    DoneEvent,
    ErrorCode,
    ErrorEvent,
    ProgressEvent,
    ProgressStep,
    ResultStatus,
    SearchEvent,
    TokenEvent,
    WorksEvent,
)
from schemas.search import SearchStreamRequest
from serving.answer.models import AnswerDone, TextDelta
from serving.answer.ports import Answerer
from serving.answer.service import to_recommended
from serving.chat.fixed_text import (
    ADULT_REQUIRED_TEXT,
    ADULT_SETTING_OFF_TEXT,
    FAVORITES_EMPTY_TEXT,
    INAPPROPRIATE_TEXT,
    OFF_TOPIC_TEXT,
    WORK_NOT_FOUND_TEXT,
    no_result_text,
)
from serving.chat.summary_log import summary_fields, timed
from serving.core.config import Settings
from serving.search.candidates import find_candidates, resolve_titles, work_not_found
from serving.search.exceptions import SearchUnavailable
from serving.search.extract import extract
from serving.search.models import SearchState
from serving.search.policy import AdultBlock, adult_request_blocked, favorites_missing
from serving.search.ports import CandidateFinder, ConditionExtractor

log = logging.getLogger(__name__)


async def handle_question(request: SearchStreamRequest, extractor: ConditionExtractor, finder: CandidateFinder,
                     answerer: Answerer, settings: Settings) -> AsyncIterator[SearchEvent]:
    """_run 의 이벤트를 그대로 넘기고, 끝날 때(끊겨도) 요약 로그 한 줄을 남긴다."""
    started = time.monotonic()
    state = SearchState(request=request)
    timings: dict[str, int] = {}
    last: SearchEvent | None = None
    works = 0
    try:
        async for event in _steps(state, extractor, finder, answerer, settings, timings, started):
            if isinstance(event, (DoneEvent, ErrorEvent)):
                last = event
            elif isinstance(event, WorksEvent):
                works = len(event.recommended_works)
            yield event
    finally:
        elapsed = int((time.monotonic() - started) * 1000)
        log.info("search finished", extra={"fields": summary_fields(state, last, works, timings, elapsed)})


async def _steps(state: SearchState, extractor: ConditionExtractor, finder: CandidateFinder, answerer: Answerer,
               settings: Settings, timings: dict[str, int], started: float) -> AsyncIterator[SearchEvent]:
    request = state.request

    def elapsed_ms() -> int:
        return int((time.monotonic() - started) * 1000)

    yield ProgressEvent(step=ProgressStep.SEARCHING, message="작품 찾는 중…")
    with timed(timings, "extract"):
        state = await extract(state, extractor)

    def fixed(text: str, status: ResultStatus) -> list[SearchEvent]:
        return [TokenEvent(text=text),
                WorksEvent(recommended_works=[], candidate_work_ids=[], pipeline_version=settings.pipeline_version),
                DoneEvent(status=status, usage=state.usage, elapsed_ms=elapsed_ms())]

    # 부적절한 입력이 먼저 (범위 밖보다 우선). 상태는 범위 밖과 같게 OFF_TOPIC
    if state.conditions.inappropriate:
        for event in fixed(INAPPROPRIATE_TEXT, ResultStatus.OFF_TOPIC):
            yield event
        return

    if state.conditions.off_topic:
        for event in fixed(OFF_TOPIC_TEXT, ResultStatus.OFF_TOPIC):
            yield event
        return

    # 19금을 직접 달라고 했는데 줄 수 없으면 검색하지 않고 안내만 (정책은 search/policy.py)
    if block := adult_request_blocked(state):
        text = ADULT_REQUIRED_TEXT if block is AdultBlock.NOT_VERIFIED else ADULT_SETTING_OFF_TEXT
        for event in fixed(text, ResultStatus.NO_RESULT):
            yield event
        return

    if favorites_missing(state):
        for event in fixed(FAVORITES_EMPTY_TEXT, ResultStatus.NO_RESULT):
            yield event
        return

    try:
        with timed(timings, "resolveTitles"):
            state = await resolve_titles(state, finder)
        if work_not_found(state):
            for event in fixed(WORK_NOT_FOUND_TEXT, ResultStatus.WORK_NOT_FOUND):
                yield event
            return
        with timed(timings, "search"):
            state = await find_candidates(state, finder)
    except SearchUnavailable:
        yield ErrorEvent(code=ErrorCode.SEARCH_UNAVAILABLE, message="검색을 할 수 없어요", usage=state.usage)
        return

    candidates = state.candidates
    if not candidates:
        for event in fixed(no_result_text(state.conditions.keywords), ResultStatus.NO_RESULT):
            yield event
        return

    yield ProgressEvent(step=ProgressStep.FOUND, message=f"후보 {len(candidates)}개 찾음")
    done: AnswerDone | None = None
    answer_started = time.monotonic()
    try:
        async with asyncio.timeout(settings.answer_timeout_seconds):
            async for item in answerer.stream(request.question, candidates, request.context, request.policy,
                                            state.search_summary):
                if isinstance(item, TextDelta):
                    # 답변 첫 글자까지 시간 (사용자가 기다리는 시간)
                    timings.setdefault("answerFirstToken", int((time.monotonic() - answer_started) * 1000))
                    yield TokenEvent(text=item.text)
                else:
                    done = item
                    timings["answer"] = int((time.monotonic() - answer_started) * 1000)
    except (TimeoutError, anthropic.APITimeoutError):
        yield ErrorEvent(code=ErrorCode.TIMEOUT, message="답변이 늦어져 멈췄어요", usage=state.usage)
        return
    except (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError):
        log.warning("Claude 호출 실패", exc_info=True)
        yield ErrorEvent(code=ErrorCode.LLM_UNAVAILABLE, message="답변 모델에 연결하지 못했어요", usage=state.usage)
        return
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        # API 키 · 권한 문제. 사용자 요청 탓이 아니라 서버 설정이라 연결 실패로 알리고 오류로 남긴다
        log.exception("Claude API 키 · 권한 오류 (ANTHROPIC_API_KEY 확인)")
        yield ErrorEvent(code=ErrorCode.LLM_UNAVAILABLE, message="답변 모델에 연결하지 못했어요", usage=state.usage)
        return
    except anthropic.APIStatusError:
        log.exception("Claude 요청 거절")
        yield ErrorEvent(code=ErrorCode.INTERNAL, message="답변을 만들지 못했어요", usage=state.usage)
        return
    except ValueError:
        # 스트리밍 중 SDK 가 도구 입력 JSON 을 아예 읽지 못했을 때
        log.exception("recommend_works 입력을 읽지 못함")
        yield ErrorEvent(code=ErrorCode.INTERNAL, message="답변을 만들지 못했어요", usage=state.usage)
        return

    if done is None:
        yield ErrorEvent(code=ErrorCode.INTERNAL, message="답변을 만들지 못했어요", usage=state.usage)
        return

    works = [] if done.refused else to_recommended(done.picks, candidates)
    yield WorksEvent(recommended_works=works, candidate_work_ids=[c.work_id for c in candidates],
                     pipeline_version=settings.pipeline_version)
    if done.refused:
        status = ResultStatus.OFF_TOPIC
    elif works:
        status = ResultStatus.OK
    else:
        status = ResultStatus.NO_RESULT
    state.usage.extend(done.usage)
    yield DoneEvent(status=status, usage=state.usage, elapsed_ms=elapsed_ms())
