"""② 필터. 조건 추출 결과 · Spring 정책으로 ES bool 쿼리의 filter · must_not 을 만든다.

필터는 점수와 상관없이 후보에서 아예 뺀다. 모델에게 "빼라"고 말로 맡기지 않고 여기서 확실히 지킨다.

| 무엇 | 근거 | 우선순위 |
| --- | --- | --- |
| 19금 | 질문 조건 → 없으면 챗봇 설정 (`include_adult`) | 질문 먼저 |
| 작품 유형 | 질문 조건 → 없으면 챗봇 설정 | 질문 먼저 |
| 장르 · 플랫폼 | 질문 조건만 | |
| 서재 | Spring 값만 (`policy.excluded_work_ids`) | 항상 |
| 이미 보여 준 · 빼 달라고 한 작품 | 대화 맥락 · 질문 조건 | 찾는 작품(target)은 다시 보여 줘도 됨 |
| 빼는 소재 · 분위기 | 질문 조건. 태그에 있으면 뺀다 | |

필드 이름은 indexing/works_ai_index.json 과 같다 (tests/test_filters.py 가 확인).
"""

from dataclasses import dataclass, field

from serving.search.service.candidates import include_adult
from serving.search.service.state import SearchState


@dataclass(frozen=True)
class SearchFilters:
    filter: list[dict] = field(default_factory=list)
    must_not: list[dict] = field(default_factory=list)

    def bool_query(self, **clauses) -> dict:
        """검색 쿼리(must · should)에 필터를 붙인 ES bool 쿼리."""
        body = {key: value for key, value in clauses.items() if value}
        if self.filter:
            body["filter"] = self.filter
        if self.must_not:
            body["must_not"] = self.must_not
        return {"bool": body}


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


def build_filters(state: SearchState) -> SearchFilters:
    conditions = state.conditions
    filters: list[dict] = []
    must_not: list[dict] = []

    if not include_adult(state):
        filters.append({"term": {"adult": False}})
    if types := work_types(state):
        filters.append({"terms": {"work_type": types}})
    if conditions.genres:
        filters.append({"terms": {"genres": list(conditions.genres)}})
    if conditions.platforms:
        filters.append({"terms": {"platforms": list(conditions.platforms)}})

    if ids := excluded_ids(state):
        must_not.append({"ids": {"values": [str(i) for i in ids]}})
    for keyword in conditions.exclude_keywords:
        must_not.append({"match": {"tags.text": {"query": keyword, "operator": "and"}}})

    return SearchFilters(filter=filters, must_not=must_not)
