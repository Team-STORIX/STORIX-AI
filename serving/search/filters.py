"""② 필터. 정책(policy.py)과 조건 추출 결과를 ES bool 쿼리의 filter · must_not 으로 바꾼다.

무엇을 넣고 뺄지는 policy.py 가 정하고, 여기는 ES 모양만 만든다.
필드 이름은 indexing/works_ai_index.json 과 같다 (tests/search/test_filters.py 가 확인).
"""

from dataclasses import dataclass, field

from serving.search.models import SearchState
from serving.search.policy import excluded_ids, include_adult, work_types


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
