"""③ 검색: 쿼리 본문 (키워드 · 원문 · 필터만 · 기준 작품 · 찾는 작품), ES 로 실제 검색 · 제목 찾기 (ES 있을 때만)."""

import asyncio
import os
import uuid

import pytest

from indexing import es_index
from indexing.es_index import create_index, point_alias
from schemas.index import IndexWork
from schemas.search import ChatContext, ChatTurn, SearchPolicy, SearchStreamRequest
from serving.core.catalog import load_catalog_file
from serving.core.config import Settings
from serving.search import query
from serving.search.models import Adult, Conditions
from serving.search.query import build_query, query_text, shown_referent_query, title_queries
from serving.search.exceptions import SearchUnavailable
from serving.search.models import SearchState
from tests.conftest import CATALOG_FILE

CATALOG = load_catalog_file(CATALOG_FILE)
WEBTOON, WEBNOVEL = CATALOG.names("works_type")[:2]
G1, G2 = CATALOG.names("genre")[:2]
P1, P2 = CATALOG.names("platform")[:2]


def state(question="질문", conditions=Conditions(), shown=(), turns=(), target=(), reference=(),
          adult_default=False) -> SearchState:
    request = SearchStreamRequest(
        chat_id=1, message_id=2, user_id=3, question=question,
        policy=SearchPolicy(adult_default=adult_default, adult_verified=True),
        context=ChatContext(shown_work_ids=list(shown), turns=list(turns)),
    )
    return SearchState(request=request, conditions=conditions, target_work_ids=tuple(target),
                       reference_work_ids=tuple(reference))


# 쿼리 본문


def test_text_fields_match_indexing():
    assert query.TEXT_FIELDS == es_index.TEXT_FIELDS
    assert query.ALIAS == es_index.ALIAS


def test_keywords_win_over_question():
    assert query_text(state("피폐한 거 말고 육아물", Conditions(keywords=("육아",), exclude_keywords=("피폐",)))) == "육아"


def test_question_used_only_when_nothing_extracted():
    assert query_text(state("은발 꼬마")) == "은발 꼬마"
    assert query_text(state("로판 웹툰", Conditions(genres=(G1,)))) == ""


def test_filter_only_query_is_match_all_sorted():
    body = build_query(state("로판", Conditions(genres=(G1,))), size=20)
    assert body["query"]["bool"]["must"] == {"match_all": {}}
    assert body["sort"] == [{"work_id": "desc"}] and body["size"] == 20


def test_reference_and_target_go_to_should():
    body = build_query(state(conditions=Conditions(keywords=("밝은",)), target=(7,), reference=(8,)), size=5)
    should = body["query"]["bool"]["should"]
    assert body["query"]["bool"]["minimum_should_match"] == 1
    assert any("more_like_this" in c for c in should)
    assert {"ids": {"values": ["7"], "boost": query.TARGET_BOOST}} in should
    assert "sort" not in body


def test_shown_referent_needs_flag_keywords_and_shown():
    turns = [ChatTurn(role="assistant", text="", work_ids=[11, 12])]
    yes = shown_referent_query(state(conditions=Conditions(refers_to_shown=True, keywords=("육아",)), turns=turns))
    assert yes["query"]["bool"]["filter"] == [{"ids": {"values": ["11", "12"]}}]
    assert shown_referent_query(state(conditions=Conditions(refers_to_shown=True), turns=turns)) is None
    assert shown_referent_query(state(conditions=Conditions(keywords=("육아",)), turns=turns)) is None


def test_title_queries_go_exact_phrase_fuzzy():
    bodies = title_queries("전독시")
    assert "term" in bodies[0]["query"]["bool"]["should"][0]
    assert bodies[1]["query"]["multi_match"]["type"] == "phrase"
    assert bodies[2]["query"]["multi_match"]["minimum_should_match"] == "80%"


# ES 로 실제 검색 (가짜 작품, 실제 작품 데이터는 쓰지 않음)

ES_URL = os.environ.get("STORIX_AI_TEST_ES_URL")
DOCS = [
    dict(work_id=1, title="은발 꼬마의 육아 일기", nicknames=["은꼬"], description="은발 꼬마를 키우는 따뜻한 육아물",
         tags=["육아물", "힐링"], genres=[G1], work_type=WEBTOON, platforms=[P1], adult=False, authors=["가나"]),
    dict(work_id=2, title="북부 공작가의 막내", description="공작가 막내를 키우는 육아물, 집착 피폐",
         tags=["육아물", "피폐물"], genres=[G1], work_type=WEBTOON, platforms=[P2], adult=False),
    dict(work_id=3, title="검의 길", description="회귀한 검사가 복수하는 이야기", tags=["회귀", "복수"],
         genres=[G2], work_type=WEBNOVEL, platforms=[P1], adult=False),
    dict(work_id=4, title="밤의 계약", description="계약 결혼과 복수", tags=["계약결혼"], genres=[G1],
         work_type=WEBNOVEL, platforms=[P1], adult=True),
    dict(work_id=5, title="황녀님의 육아 사정", description="황녀가 아기를 키우는 육아물", tags=["육아물", "힐링"],
         genres=[G1], work_type=WEBTOON, platforms=[P1], adult=False),
]


@pytest.fixture(scope="module")
def finder():
    if not ES_URL:
        pytest.skip("STORIX_AI_TEST_ES_URL 없음")
    from elasticsearch import Elasticsearch

    from serving.search.client.es_client import EsCandidateFinder, es_client

    sync = Elasticsearch(ES_URL)
    if sync.indices.exists_alias(name=es_index.ALIAS):
        pytest.skip("이 ES 에 이미 works_ai 별칭이 있어 건드리지 않는다")
    name = create_index(sync, f"test_{uuid.uuid4().hex[:8]}")
    for doc in DOCS:
        sync.index(index=name, id=str(doc["work_id"]), document=IndexWork.model_validate(doc).model_dump(mode="json"))
    sync.indices.refresh(index=name)
    point_alias(sync, name)
    settings = Settings(internal_token="t", es_url=ES_URL, search_size=10)
    yield lambda: EsCandidateFinder(es_client(settings), CATALOG, settings)
    sync.indices.delete(index=name)


def find(make, s: SearchState) -> list[int]:
    async def go():
        f = make()
        try:
            return [c.work_id for c in await f.find(s)]
        finally:
            await f._es.close()
    return asyncio.run(go())


def resolve(make, *titles) -> dict:
    async def go():
        f = make()
        try:
            return await f.resolve_titles(titles)
        finally:
            await f._es.close()
    return asyncio.run(go())


def test_keyword_search_and_candidate_labels(finder):
    ids = find(finder, state(conditions=Conditions(keywords=("육아",))))
    assert set(ids) == {1, 2, 5}

    async def first():
        f = finder()
        try:
            return (await f.find(state(conditions=Conditions(keywords=("은발",)))))[0]
        finally:
            await f._es.close()
    candidate = asyncio.run(first())
    assert candidate.work_id == 1
    assert candidate.works_type == CATALOG.label("works_type", WEBTOON)
    assert candidate.platforms == (CATALOG.label("platform", P1),) and candidate.authors == ("가나",)


def test_negative_keyword_does_not_leak(finder):
    # "피폐한 거 말고 육아물": 원문 BM25 면 2 가 위로 오지만, 조건 추출이 피폐를 빼면 2 가 없다
    # 질문 원문을 그대로 BM25 에 넣으면 "말고" 는 무시되고 피폐가 찾는 말이 돼 2 가 1등
    raw = find(finder, state("q", Conditions(keywords=("피폐한 거 말고 육아물",))))
    assert raw[0] == 2
    # 조건 추출이 실패해 원문으로 떨어져도 빼는 말은 지우고 검색한다
    assert find(finder, state("피폐한 거 말고 육아물"))[0] != 2
    extracted = find(finder, state("피폐한 거 말고 육아물", Conditions(keywords=("육아",), exclude_keywords=("피폐",))))
    assert 2 not in extracted and set(extracted) == {1, 5}


def test_filters_and_adult(finder):
    assert find(finder, state(conditions=Conditions(keywords=("복수",)))) == [3]  # 19금 4 는 설정으로 빠짐
    assert set(find(finder, state(conditions=Conditions(keywords=("복수",), adult=Adult.INCLUDE), adult_default=True))) == {3, 4}
    assert find(finder, state(conditions=Conditions(genres=(G1,), work_types=(WEBTOON,), platforms=(P2,)))) == [2]


def test_reference_work_finds_similar_not_itself(finder):
    ids = find(finder, state(conditions=Conditions(reference_work_ids=(1,)), reference=(1,), shown=(1,)))
    assert 1 not in ids and ids[0] == 5


def test_refers_to_shown_picks_referent_then_similar(finder):
    turns = [ChatTurn(role="assistant", text="이런 작품은요", work_ids=[3, 1])]
    s = state("그 육아물이랑 비슷한 거", Conditions(refers_to_shown=True, keywords=("육아",)), shown=(3, 1), turns=turns)
    ids = find(finder, s)
    assert s.reference_work_ids == (1,)
    assert 1 not in ids and 3 not in ids and ids[0] == 5


def test_target_work_comes_first(finder):
    assert find(finder, state(conditions=Conditions(keywords=("육아",)), target=(5,)))[0] == 5


def test_resolve_titles_exact_alias_spacing_and_missing(finder):
    found = resolve(finder, "검의 길", "은꼬", "황녀님의육아사정", "없는 작품 제목")
    assert found["검의 길"] == [3]
    assert found["은꼬"] == [1]
    assert found["황녀님의육아사정"] == [5]  # 띄어쓰기 없이 말해도
    assert "없는 작품 제목" not in found


def test_es_down_is_search_unavailable():
    from serving.search.client.es_client import EsCandidateFinder, es_client

    settings = Settings(internal_token="t", es_url="http://127.0.0.1:9", es_timeout_seconds=0.5)

    async def go():
        f = EsCandidateFinder(es_client(settings), CATALOG, settings)
        try:
            await f.find(state(conditions=Conditions(keywords=("육아",))))
        finally:
            await f._es.close()

    with pytest.raises(SearchUnavailable):
        asyncio.run(go())


@pytest.mark.parametrize(("question", "expected"), [
    ("피폐한 거 말고 밝은 육아물", "밝은 육아물"),
    ("BL 빼고 판타지 소설 추천", "판타지 소설 추천"),
    ("집착남주 없는 로판", "로판"),
    ("19금은 싫어 로맨스", "로맨스"),
    ("은발 꼬마 육아물", "은발 꼬마 육아물"),
    ("말고", ""),
])
def test_drop_negated(question, expected):
    from serving.search.query import drop_negated
    assert drop_negated(question) == expected


def test_raw_question_fallback_drops_negated_words():
    assert query_text(state("피폐한 거 말고 육아물")) == "육아물"


def test_keywords_only_rank_inside_narrowed_filters():
    narrowed = build_query(state(conditions=Conditions(keywords=("초딩공",), genres=(G1,))), size=20)
    assert narrowed["query"]["bool"]["minimum_should_match"] == 0
    free = build_query(state(conditions=Conditions(keywords=("초딩공",))), size=20)
    assert free["query"]["bool"]["minimum_should_match"] == 1


def test_pick_title_hits_keeps_same_title_only():
    from serving.search.query import pick_title_hits
    hits = [{"_id": "1", "_source": {"title": "헤테로 연프에서 전애인과 만날 확률"}},
            {"_id": "2", "_source": {"title": "헤테로 연프에서 전애인과 만날확률"}},
            {"_id": "3", "_source": {"title": "헤테로 연프 외전"}}]
    assert pick_title_hits(hits) == [1, 2]
    assert pick_title_hits([]) == []


def test_reference_weight_drops_when_keywords():
    with_kw = build_query(state(conditions=Conditions(keywords=("초딩공",)), reference=(8,)), size=5)
    mlt = next(c for c in with_kw["query"]["bool"]["should"] if "more_like_this" in c)
    assert mlt["more_like_this"]["boost"] == query.MLT_BOOST_WITH_KEYWORDS
    only_ref = build_query(state(reference=(8,)), size=5)
    mlt = next(c for c in only_ref["query"]["bool"]["should"] if "more_like_this" in c)
    assert mlt["more_like_this"]["boost"] == 1.0


def test_answer_prompt_has_search_summary():
    from serving.answer.prompt import user_turn
    text = user_turn("q", [], ChatContext(), SearchPolicy(adult_default=False, adult_verified=True), "장르 BL · 찾는 소재 · 분위기 초딩공")
    assert "[이번 검색 조건] 장르 BL" in text


def test_preferred_work_finds_similar_when_no_clues(finder):
    from serving.search.candidates import find_candidates

    s = state(conditions=Conditions())
    s.request = s.request.model_copy(update={"policy": s.request.policy.model_copy(update={"preferred_work_id": 1})})

    async def go():
        f = finder()
        try:
            return [c.work_id for c in (await find_candidates(s, f)).candidates]
        finally:
            await f._es.close()

    ids = asyncio.run(go())
    assert 1 not in ids and ids[0] == 5  # test_reference_work_finds_similar_not_itself 와 같은 기준


def test_favorite_works_find_similar_and_exclude_themselves(finder):
    from serving.search.candidates import find_candidates

    s = state(conditions=Conditions(refers_to_favorites=True))
    s.request = s.request.model_copy(update={"policy": s.request.policy.model_copy(update={"favorite_work_ids": [1]})})

    async def go():
        f = finder()
        try:
            return [c.work_id for c in (await find_candidates(s, f)).candidates]
        finally:
            await f._es.close()

    ids = asyncio.run(go())
    assert 1 not in ids and ids[0] == 5
