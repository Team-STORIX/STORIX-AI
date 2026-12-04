"""② 필터: 19금 · 유형 · 장르 · 플랫폼 · 서재 · 보여 준 작품 · 빼는 소재. ES 가 있으면 실제로 걸러 본다."""

import os
import uuid

import pytest

from indexing.es_index import create_index, index_body
from schemas.index import IndexWork
from schemas.search import ChatContext, SearchPolicy, SearchStreamRequest
from serving.search.service.conditions import Adult, Conditions
from serving.search.service.filters import build_filters, excluded_ids, work_types
from serving.search.service.state import SearchState

PROPERTIES = index_body()["mappings"]["properties"]


def state(conditions=Conditions(), adult_default=False, policy_types=(), library=(), shown=(),
          target=(), reference=()) -> SearchState:
    request = SearchStreamRequest(
        chat_id=1, message_id=2, user_id=3, question="q",
        policy=SearchPolicy(adult_default=adult_default, adult_verified=True, work_types=list(policy_types),
                            excluded_work_ids=list(library)),
        context=ChatContext(shown_work_ids=list(shown)),
    )
    return SearchState(request=request, conditions=conditions, target_work_ids=tuple(target),
                       reference_work_ids=tuple(reference))


def fields_used(filters) -> set[str]:
    out = set()
    for clause in filters.filter + filters.must_not:
        for body in clause.values():
            out |= {key for key in body if key != "values"}
    return out


def test_fields_exist_in_mapping():
    s = state(Conditions(work_types=("A",), genres=("G",), platforms=("P",), exclude_keywords=("피폐",)),
              library=(1,))
    for name in fields_used(build_filters(s)):
        top, *sub = name.split(".")
        node = PROPERTIES[top]
        if sub:
            node = node["fields"][sub[0]]
        assert node, name


@pytest.mark.parametrize(("stated", "default", "filtered"), [
    (Adult.UNSPECIFIED, False, True), (Adult.UNSPECIFIED, True, False),
    (Adult.INCLUDE, False, False), (Adult.EXCLUDE, True, True),
])
def test_adult_filter_follows_question_then_setting(stated, default, filtered):
    filters = build_filters(state(Conditions(adult=stated), adult_default=default)).filter
    assert ({"term": {"adult": False}} in filters) is filtered


def test_work_types_question_overrides_setting():
    assert work_types(state(policy_types=("WEBTOON",))) == ["WEBTOON"]
    assert work_types(state(Conditions(work_types=("WEBNOVEL",)), policy_types=("WEBTOON",))) == ["WEBNOVEL"]
    assert work_types(state()) == []


def test_no_conditions_means_only_adult_filter():
    filters = build_filters(state(adult_default=True))
    assert filters.filter == [] and filters.must_not == []


def test_genre_platform_terms():
    filters = build_filters(state(Conditions(genres=("G1", "G2"), platforms=("P1",)), adult_default=True)).filter
    assert {"terms": {"genres": ["G1", "G2"]}} in filters
    assert {"terms": {"platforms": ["P1"]}} in filters


def test_excluded_ids_library_shown_reference_but_keep_target():
    s = state(Conditions(exclude_work_ids=(5,)), library=(1, 2), shown=(3, 4, 5, 9), target=(4,), reference=(9, 3))
    assert excluded_ids(s) == [1, 2, 5, 3, 9]


def test_library_wins_over_target():
    assert 1 in excluded_ids(state(library=(1,), target=(1,)))


def test_exclude_keywords_go_to_must_not_tags():
    must_not = build_filters(state(Conditions(exclude_keywords=("피폐",)))).must_not
    assert {"match": {"tags.text": {"query": "피폐", "operator": "and"}}} in must_not


def test_bool_query_merges_clauses():
    query = build_filters(state(library=(7,))).bool_query(must={"match_all": {}}, should=[])
    assert query["bool"]["must"] == {"match_all": {}}
    assert "should" not in query["bool"]
    assert query["bool"]["must_not"] == [{"ids": {"values": ["7"]}}]


ES_URL = os.environ.get("STORIX_AI_TEST_ES_URL")


@pytest.fixture
def es():
    if not ES_URL:
        pytest.skip("STORIX_AI_TEST_ES_URL 없음")
    from elasticsearch import Elasticsearch

    client = Elasticsearch(ES_URL)
    name = create_index(client, f"test_{uuid.uuid4().hex[:8]}")
    docs = [
        dict(work_id=1, title="a", tags=["육아물"], genres=["G1"], work_type="WEBTOON", platforms=["P1"], adult=False),
        dict(work_id=2, title="b", tags=["피폐물", "육아물"], genres=["G1"], work_type="WEBTOON", platforms=["P2"],
             adult=False),
        dict(work_id=3, title="c", tags=["육아물"], genres=["G2"], work_type="WEBNOVEL", platforms=["P1"], adult=True),
        dict(work_id=4, title="d", tags=["힐링"], genres=["G1"], work_type="WEBTOON", platforms=["P1"], adult=False),
    ]
    for doc in docs:
        client.index(index=name, id=str(doc["work_id"]), document=IndexWork.model_validate(doc).model_dump(mode="json"))
    client.indices.refresh(index=name)
    yield client, name
    client.indices.delete(index=name)


def hits(es, s: SearchState) -> set[int]:
    client, name = es
    result = client.search(index=name, query=build_filters(s).bool_query(must={"match_all": {}}))
    return {int(h["_id"]) for h in result["hits"]["hits"]}


def test_es_filters(es):
    assert hits(es, state()) == {1, 2, 4}  # 19금 빠짐
    assert hits(es, state(adult_default=True)) == {1, 2, 3, 4}
    assert hits(es, state(Conditions(work_types=("WEBNOVEL",), adult=Adult.INCLUDE))) == {3}
    assert hits(es, state(Conditions(genres=("G1",), platforms=("P1",)))) == {1, 4}
    assert hits(es, state(Conditions(exclude_keywords=("피폐",)))) == {1, 4}
    assert hits(es, state(library=(1,), shown=(4,))) == {2}
