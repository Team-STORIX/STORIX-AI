"""추천 정책. 무엇을 후보에 넣고 빼는지는 여기서만 정한다. filters.py 는 이 결과를 ES 쿼리로 바꾸기만 한다.

모델에게 "빼라"고 말로 맡기지 않고 검색 필터로 확실히 지킨다. 값은 Spring 이 매 질문 넘긴 정책(`request.policy`)과 조건 추출 결과만 쓴다.
기획 원본: AI 작품 검색 도입 > 04 작품 추천 규칙 · 02 상황별 응답 문구. Spring 에 맞춘 표는 docs/architecture/api-contract.md 의 19금 규칙.

| 정책 | 기준 | 함수 |
| --- | --- | --- |
| 19금 | 성인 인증(`adultVerified`) + 19금 작품 추천 켬(`adultDefault`)일 때만 넣는다. 질문에서 "19금 빼고" 라고 하면 그 질문은 뺀다 | `include_adult` |
| 19금 직접 요청 | 질문에서 19금을 달라고 했는데 인증 전 · 설정 꺼짐 → 검색 없이 고정 문구(`chat/fixed_text.ADULT_REQUIRED_TEXT` · `ADULT_SETTING_OFF_TEXT`, NO_RESULT). 질문이 설정을 넘지 않는다 | `adult_request_blocked` |
| 관심 작품 | "내 관심 작품이랑 비슷한" 질문이면 최근 관심 작품(`favoriteWorkIds`, 최대 5개)을 기준 작품으로 비슷한 작품을 찾는다. 관심 작품 자신은 결과에서 뺀다. 관심 작품이 없으면 검색 없이 안내(`chat/fixed_text.FAVORITES_EMPTY_TEXT`, NO_RESULT) | `favorite_reference` · `favorites_missing` |
| 선호 작품 (튜토리얼) | 질문에 단서(소재 · 분위기 · 장르 · 플랫폼 · 기준 작품 · 제목)가 없으면 튜토리얼에서 고른 서재 작품(`preferredWorkId`)을 기준 작품으로 비슷한 작품을 찾는다. 단서가 있으면 질문 우선 | `preferred_reference` |
| 작품 유형 | 질문에서 분명히 말한 유형 → 없으면 챗봇 설정. "만화" 는 만화 유형(출판만화)으로 분명히 말한 것 (챗봇 설정에 없어도). "소설" · "책" 처럼 모호한 말은 그 말이 가리킬 수 있는 유형(조건 추출) 중 챗봇 설정과 겹치는 것만 (설정 [웹툰, 웹소설] + "소설" → 웹소설). 겹치는 게 없으면 설정 그대로, 설정이 없으면(상관없음) 그 말이 가리키는 유형 전부 | `work_types` |
| 장르 · 플랫폼 | 질문 조건만 | (filters.py 가 그대로) |
| 서재 작품 | Spring 값(`excludedWorkIds`). 작품 추천(`purpose=RECOMMEND`)일 때만 뺀다. 작품 찾기면 이미 본 작품을 찾는 경우가 많아 남긴다. 애매하면 작품 찾기 | `excluded_ids` |
| 보여 준 · 빼 달라고 한 · 기준 작품 | 대화 맥락 · 질문 조건으로 뺀다. 제목으로 찾는 작품(target)은 다시 보여 줘도 됨 | `excluded_ids` |
| 빼는 소재 · 분위기 | 질문 조건. 태그에 있으면 뺀다 | (filters.py 가 그대로) |
"""

from enum import StrEnum

from serving.search.models import Purpose, SearchState


class AdultBlock(StrEnum):
    NOT_VERIFIED = "NOT_VERIFIED"  # 성인 인증 전
    SETTING_OFF = "SETTING_OFF"  # 인증했지만 19금 작품 추천을 꺼 둠


def include_adult(state: SearchState) -> bool:
    """19금 작품을 후보에 넣을지. 성인 인증 + 19금 추천 켬일 때만. 질문에서 "19금 빼고" 라고 하면 그 질문은 뺀다.
    질문에서 19금을 달라고 해도 설정을 넘지 않는다 (막히는 경우는 adult_request_blocked)."""
    policy = state.request.policy
    return policy.adult_verified and policy.adult_default and state.conditions.stated_adult is not False


def adult_request_blocked(state: SearchState) -> AdultBlock | None:
    """질문에서 19금을 직접 달라고 했는데 줄 수 없을 때 이유. 이때는 검색하지 않고 안내 문구만 낸다."""
    if state.conditions.stated_adult is not True:
        return None
    policy = state.request.policy
    if not policy.adult_verified:
        return AdultBlock.NOT_VERIFIED
    if not policy.adult_default:
        return AdultBlock.SETTING_OFF
    return None


# 관심 작품이 많으면 최근 것 몇 개만 기준으로 (more_like_this 가 너무 넓어지지 않게)
FAVORITE_REFERENCE_LIMIT = 5


def favorite_reference(state: SearchState) -> tuple[int, ...]:
    """'내 관심 작품이랑 비슷한' 질문이면 최근 관심 작품을 비슷한 작품 찾기의 기준으로."""
    if not state.conditions.refers_to_favorites:
        return ()
    return tuple(state.request.policy.favorite_work_ids[:FAVORITE_REFERENCE_LIMIT])


def favorites_missing(state: SearchState) -> bool:
    """관심 작품을 기준으로 찾아 달라는데 관심 작품이 하나도 없을 때. 검색하지 않고 안내한다."""
    return state.conditions.refers_to_favorites and not state.request.policy.favorite_work_ids


def preferred_reference(state: SearchState) -> int | None:
    """질문에 단서가 없으면 튜토리얼에서 고른 작품을 비슷한 작품 찾기의 기준으로. 작품 유형만 말한 건 단서가 아니다 ("웹툰 추천해 줘")."""
    c = state.conditions
    clues = (c.keywords or c.genres or c.platforms or c.reference_titles or c.target_titles or c.reference_work_ids
             or c.refers_to_shown or c.refers_to_favorites or state.reference_work_ids or state.target_work_ids)
    return None if clues else state.request.policy.preferred_work_id


def work_types(state: SearchState) -> list[str]:
    c = state.conditions
    setting = [str(t) for t in state.request.policy.work_types]
    if c.work_types:
        return list(c.work_types)
    if not setting:
        return list(c.vague_work_types)
    return [t for t in setting if t in c.vague_work_types] or setting


def excluded_ids(state: SearchState) -> list[int]:
    """후보에서 뺄 작품. 서재(작품 추천일 때만) · 빼 달라고 한 작품 · 이미 보여 준 작품 · 기준 작품 자신. 찾는 작품은 남긴다."""
    request, conditions = state.request, state.conditions
    library = request.policy.excluded_work_ids if conditions.purpose is Purpose.RECOMMEND else []
    out: list[int] = []
    for work_id in (*library, *conditions.exclude_work_ids):
        if work_id not in out:
            out.append(work_id)
    keep = set(state.target_work_ids) - set(library) - set(conditions.exclude_work_ids)
    for work_id in (*request.context.shown_work_ids, *state.reference_work_ids):
        if work_id not in out and work_id not in keep:
            out.append(work_id)
    return out
