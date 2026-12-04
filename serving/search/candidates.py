"""②③ 후보 찾기 단계. 질문에 나온 제목 → 작품 ID, 조건으로 후보 찾기, 19금 포함 여부."""

import re
from dataclasses import replace

from serving.search.models import SearchState
from serving.search.ports import CandidateFinder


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


# "○○ 같은 작품", "○○ 처럼", "○○ 랑 비슷한" 의 ○○. 문장처럼 생긴 제목은 조건 추출이 제목인 줄 모를 수 있다
_EXAMPLE = re.compile(r"^[\"'「『]?(.{4,60}?)[\"'」』]?\s*(?:이랑|랑|과|와)?\s*(?:같은|처럼|비슷한)")


def example_title(question: str) -> str | None:
    match = _EXAMPLE.search(question.strip())
    return match.group(1).strip() if match else None


async def resolve_titles(state: SearchState, finder: CandidateFinder) -> SearchState:
    """질문에 나온 제목을 작품 ID 로. 이전 대화에서 가리킨 작품과 합친다.
    조건 추출이 제목을 못 뽑았어도 "○○ 같은 작품" 의 ○○ 가 실제 제목이면 기준 작품으로 쓴다."""
    conditions = state.conditions
    if not (conditions.target_titles or conditions.reference_titles):
        phrase = example_title(state.request.question)
        if phrase and (hit := (await finder.resolve_titles((phrase,), strict=True)).get(phrase)):
            # 제목 글자가 검색어로 남으면 제목의 설정 말(예: 헤테로 · 연프)이 앞서 준 단서를 덮는다
            state.conditions = conditions = replace(
                conditions, reference_titles=(phrase,),
                keywords=tuple(k for k in conditions.keywords if k not in phrase))
    titles = conditions.target_titles + conditions.reference_titles
    found = await finder.resolve_titles(titles) if titles else {}

    def ids(names: tuple[str, ...], base: tuple[int, ...] = ()) -> tuple[int, ...]:
        out = list(base)
        for name in names:
            out += [work_id for work_id in found.get(name, []) if work_id not in out]
        return tuple(out)

    state.target_work_ids = ids(conditions.target_titles)
    state.reference_work_ids = ids(conditions.reference_titles, conditions.reference_work_ids)
    found_titles = [t for t in conditions.reference_titles if found.get(t)]
    if found_titles and conditions.keywords:
        state.conditions = replace(conditions, keywords=tuple(
            k for k in conditions.keywords if not any(k in t for t in found_titles)))
    return state


def work_not_found(state: SearchState) -> bool:
    """제목을 말하고 그 작품 자체를 찾는데 DB 에 하나도 없을 때."""
    return bool(state.conditions.target_titles) and not state.target_work_ids


async def find_candidates(state: SearchState, finder: CandidateFinder) -> SearchState:
    state.candidates = await finder.find(state)
    return state
