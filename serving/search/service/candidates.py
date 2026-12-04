"""②③ 필터 · 검색. AI-07 에서 ES 하이브리드 검색으로 state.candidates 를 채운다."""

import re
from dataclasses import replace
from typing import Protocol

from serving.search.service.state import Candidate, SearchState


class SearchUnavailable(Exception):
    """검색을 할 수 없을 때. SSE error(SEARCH_UNAVAILABLE) 로 끝난다."""


class CandidateFinder(Protocol):
    async def find(self, state: SearchState) -> list[Candidate]:
        """조건(state.conditions) · 제목 찾기 결과 · 정책(state.request.policy)으로 후보를 찾는다."""
        ...

    async def resolve_titles(self, titles: tuple[str, ...], strict: bool = False) -> dict[str, list[int]]:
        """질문에 나온 제목 → 작품 ID. strict 면 정확히 · 구절만 (조각 비슷함은 안 봄). 제목 · 별칭에 띄어쓰기 · 일부 차이까지 맞춘다 (오타로 WORK_NOT_FOUND 가 나지 않게).
        못 찾은 제목은 빠진다."""
        ...


class NotReadyCandidateFinder:
    """검색(AI-07)이 붙기 전 자리. 항상 SearchUnavailable."""

    async def find(self, state: SearchState) -> list[Candidate]:
        raise SearchUnavailable("검색이 아직 연결되지 않았다")

    async def resolve_titles(self, titles: tuple[str, ...], strict: bool = False) -> dict[str, list[int]]:
        raise SearchUnavailable("검색이 아직 연결되지 않았다")


def include_adult(state: SearchState) -> bool:
    """19금 작품을 후보에 넣을지. 질문 · 대화에서 말한 조건이 먼저고, 없으면 챗봇 설정."""
    stated = state.conditions.stated_adult
    if stated is not None:
        return stated
    return state.request.policy.adult_default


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
