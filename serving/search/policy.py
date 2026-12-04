"""추천 정책. 무엇을 후보에 넣고 빼는지는 여기서만 정한다. filters.py 는 이 결과를 ES 쿼리로 바꾸기만 한다.

모델에게 "빼라"고 말로 맡기지 않고 검색 필터로 확실히 지킨다. 값은 Spring 이 매 질문 넘긴 정책(`request.policy`)과 조건 추출 결과만 쓴다.
Spring · 기획이 보는 원본 표는 docs/architecture/api-contract.md 의 19금 규칙.

| 정책 | 기준 | 함수 |
| --- | --- | --- |
| 19금 | 성인 인증(`adultVerified`) 전이면 항상 뺀다 (추천 용도라 미성년자가 볼 수 없는 작품은 추천하지 않음). 인증됐으면 질문에서 말한 조건 → 없으면 챗봇 설정(`adultDefault`) | `include_adult` |
| 19금 요청이 막힘 | 인증 전인데 "19금도" 라고 함 → 답변 앞에 안내(`chat/fixed_text.ADULT_NOTICE_TEXT`) | `adult_blocked` |
| 19금만 요청 | 막혔고 다른 단서가 없음(작품 유형만 말한 것 포함) → 검색 없이 안내 + 다른 단서 묻기(NO_RESULT) | `only_adult_asked` |
| 작품 유형 | 질문에서 말한 유형 → 없으면 챗봇 설정 | `work_types` |
| 장르 · 플랫폼 | 질문 조건만 | (filters.py 가 그대로) |
| 서재 작품 | Spring 값(`excludedWorkIds`)만, 항상 뺀다 | `excluded_ids` |
| 보여 준 · 빼 달라고 한 · 기준 작품 | 대화 맥락 · 질문 조건으로 뺀다. 제목으로 찾는 작품(target)은 다시 보여 줘도 됨 | `excluded_ids` |
| 빼는 소재 · 분위기 | 질문 조건. 태그에 있으면 뺀다 | (filters.py 가 그대로) |
"""

from serving.search.models import SearchState


def include_adult(state: SearchState) -> bool:
    """19금 작품을 후보에 넣을지. 성인 인증 전이면 항상 뺀다 (미성년자가 볼 수 없는 작품은 추천하지 않음).
    인증됐으면 질문 · 대화에서 말한 조건이 먼저고, 없으면 챗봇 설정."""
    if not state.request.policy.adult_verified:
        return False
    stated = state.conditions.stated_adult
    if stated is not None:
        return stated
    return state.request.policy.adult_default


def adult_blocked(state: SearchState) -> bool:
    """19금을 달라고 했는데 성인 인증 전이라 뺐을 때. 답변 앞에 안내를 붙인다."""
    return state.conditions.stated_adult is True and not state.request.policy.adult_verified


def only_adult_asked(state: SearchState) -> bool:
    """막힌 19금 말고는 찾을 단서가 없을 때. 작품 유형만 말한 경우("19금 웹툰 추천해줘")도 단서 없음으로 본다.
    이때는 일반 작품을 아무거나 주지 않고 안내 후 다른 단서를 묻는다."""
    c = state.conditions
    clues = (c.keywords or c.genres or c.platforms or c.reference_titles or c.target_titles
             or c.reference_work_ids or c.refers_to_shown)
    return adult_blocked(state) and not clues


def work_types(state: SearchState) -> list[str]:
    stated = list(state.conditions.work_types)
    return stated or [str(t) for t in state.request.policy.work_types]


def excluded_ids(state: SearchState) -> list[int]:
    """후보에서 뺄 작품. 서재 · 빼 달라고 한 작품 · 이미 보여 준 작품 · 기준 작품 자신. 찾는 작품은 남긴다."""
    request, conditions = state.request, state.conditions
    out: list[int] = []
    for work_id in (*request.policy.excluded_work_ids, *conditions.exclude_work_ids):
        if work_id not in out:
            out.append(work_id)
    keep = set(state.target_work_ids) - set(request.policy.excluded_work_ids) - set(conditions.exclude_work_ids)
    for work_id in (*request.context.shown_work_ids, *state.reference_work_ids):
        if work_id not in out and work_id not in keep:
            out.append(work_id)
    return out
