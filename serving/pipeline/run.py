"""질문 하나를 SSE 이벤트 흐름으로. ① extract → 제목 찾기 → ②③ search → ⑦ answer 순서로 state 를 넘긴다.

progress → token(여러 번) → works → done, 실패하면 error 로 끝난다."""

import asyncio
import logging
import time
from contextlib import contextmanager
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
from serving.config import Settings
from serving.pipeline.answer import AnswerDone, Answerer, TextDelta, to_recommended
from serving.pipeline.extract import ConditionExtractor, extract
from serving.pipeline.search import CandidateFinder, SearchUnavailable, resolve_titles, search, work_not_found
from serving.pipeline.state import SearchState

log = logging.getLogger(__name__)

NO_CANDIDATE_TEXT = "딱 맞는 작품을 못 찾았어요. 장르나 분위기, 기억나는 장면을 조금 더 알려 주시겠어요?"
# 모델이 아니라 서버 고정 문구 (범위 밖 · 작품 없음은 LLM 답변을 만들지 않는다)
OFF_TOPIC_TEXT = "저는 웹툰 · 웹소설 작품 찾기를 도와드려요. 찾고 싶은 작품의 장르나 줄거리, 기억나는 장면을 알려 주세요."
WORK_NOT_FOUND_TEXT = "말씀하신 작품을 STORIX 에서 찾지 못했어요. 작품 추가를 요청해 주시면 확인해 볼게요."


@contextmanager
def timed(timings: dict[str, int], stage: str):
    started = time.monotonic()
    try:
        yield
    finally:
        timings[stage] = int((time.monotonic() - started) * 1000)


def summary_fields(state: SearchState, last: SearchEvent | None, works: int, timings: dict[str, int],
                   elapsed_ms: int) -> dict:
    """질문 하나의 요약 로그. 질문 원문 · 키워드 글자는 남기지 않는다 (길이 · enum 값 · 건수만)."""
    c = state.conditions
    if isinstance(last, DoneEvent):
        result = {"status": last.status.value}
    elif isinstance(last, ErrorEvent):
        result = {"status": "ERROR", "errorCode": last.code.value}
    else:
        result = {"status": "CANCELLED"}  # Spring 이 끊었거나 중간에 멈춤
    return {
        **result,
        "elapsedMs": elapsed_ms,
        "stageMs": timings,
        "questionLength": len(state.request.question),
        "historyTurns": len(state.request.context.turns),
        "conditions": {
            "offTopic": c.off_topic, "workTypes": list(c.work_types), "genres": list(c.genres),
            "platforms": list(c.platforms), "adult": c.adult.value, "keywords": len(c.keywords),
            "excludeKeywords": len(c.exclude_keywords), "referenceWorks": len(state.reference_work_ids),
            "excludeWorks": len(c.exclude_work_ids), "refersToShown": c.refers_to_shown,
            "targetTitles": len(c.target_titles), "targetFound": len(state.target_work_ids),
        },
        "candidates": len(state.candidates),
        "recommended": works,
        "usage": [u.model_dump(mode="json", by_alias=True) for u in state.usage],
    }


async def run_search(request: SearchStreamRequest, extractor: ConditionExtractor, finder: CandidateFinder,
                     answerer: Answerer, settings: Settings) -> AsyncIterator[SearchEvent]:
    """_run 의 이벤트를 그대로 넘기고, 끝날 때(끊겨도) 요약 로그 한 줄을 남긴다."""
    started = time.monotonic()
    state = SearchState(request=request)
    timings: dict[str, int] = {}
    last: SearchEvent | None = None
    works = 0
    try:
        async for event in _run(state, extractor, finder, answerer, settings, timings, started):
            if isinstance(event, (DoneEvent, ErrorEvent)):
                last = event
            elif isinstance(event, WorksEvent):
                works = len(event.recommended_works)
            yield event
    finally:
        elapsed = int((time.monotonic() - started) * 1000)
        log.info("search finished", extra={"fields": summary_fields(state, last, works, timings, elapsed)})


async def _run(state: SearchState, extractor: ConditionExtractor, finder: CandidateFinder, answerer: Answerer,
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

    if state.conditions.off_topic:
        for event in fixed(OFF_TOPIC_TEXT, ResultStatus.OFF_TOPIC):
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
            state = await search(state, finder)
    except SearchUnavailable:
        yield ErrorEvent(code=ErrorCode.SEARCH_UNAVAILABLE, message="검색을 할 수 없어요", usage=state.usage)
        return

    candidates = state.candidates
    if not candidates:
        for event in fixed(NO_CANDIDATE_TEXT, ResultStatus.NO_RESULT):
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
