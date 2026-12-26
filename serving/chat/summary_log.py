"""질문 하나가 끝날 때 남기는 요약 로그 한 줄의 필드와 단계 시간 재기. 질문 원문 · 키워드 글자는 남기지 않는다."""

import time
from contextlib import contextmanager

from schemas.events import DoneEvent, ErrorEvent, SearchEvent
from serving.search.models import SearchState
from serving.search.policy import adult_request_blocked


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
            "offTopic": c.off_topic, "inappropriate": c.inappropriate, "workTypes": list(c.work_types), "vagueWorkTypes": list(c.vague_work_types), "genres": list(c.genres),
            "platforms": list(c.platforms), "adult": c.adult.value, "adultBlocked": adult_request_blocked(state), "purpose": c.purpose.value,
            "keywords": len(c.keywords),
            "excludeKeywords": len(c.exclude_keywords), "referenceWorks": len(state.reference_work_ids),
            "excludeWorks": len(c.exclude_work_ids), "refersToShown": c.refers_to_shown,
            "refersToFavorites": c.refers_to_favorites, "favorites": len(state.request.policy.favorite_work_ids),
            "targetTitles": len(c.target_titles), "targetFound": len(state.target_work_ids),
        },
        "candidates": len(state.candidates),
        "recommended": works,
        "usage": [u.model_dump(mode="json", by_alias=True) for u in state.usage],
    }
