"""③ 검색 쿼리 (1차: BM25 + 필터). ES 요청 본문만 만든다. 보내는 건 serving/search/client/es_client.py.

| 상황 | 쿼리 |
| --- | --- |
| 조건 추출 키워드가 있음 | 키워드로 BM25 (빼는 조건은 검색어에 안 넣음, 필터의 must_not 으로) |
| 조건 추출이 비었고 필터도 없음 (추출 실패 등) | 질문 원문으로 BM25 |
| 필터만 있음 ("로판 웹툰 추천") | 필터 안 전체. 점수 없음 → 최근 등록 순 (인기 순위는 아직 색인에 없음) |
| 기준 작품이 있음 ("이거랑 비슷한 거") | 기준 작품의 태그 · 줄거리 · 제목으로 more_like_this, 기준 작품 자신은 필터가 뺌 |
| 찾는 작품이 있음 ("○○ 어디서 봐") | 그 작품을 맨 위로 (ids 높은 점수) |

필드 가중치(TEXT_FIELDS)는 초안. 평가 세트(EV-03)로 숫자를 보고 조정한다.
"""

import re

from serving.search.filters import build_filters
from serving.search.models import SearchState

ALIAS = "works_ai"
# indexing/es_index.py 의 TEXT_FIELDS 와 같다 (tests/search/test_es_client.py 가 확인)
TEXT_FIELDS = ("title^3", "title.bigram", "nicknames^3", "nicknames.bigram", "authors^2",
               "tags.text^2", "description")
MLT_FIELDS = ("tags.text", "description", "title")
SOURCE = ("work_id", "title", "description", "tags", "genres", "work_type", "platforms", "adult", "authors")
TARGET_BOOST = 100.0


# "○○ 말고 · 빼고 · 없는" 같은 빼는 말. 원문 검색으로 떨어졌을 때만 쓴다 (조건 추출이 되면 exclude_keywords 로 처리)
NEGATIONS = ("말고", "빼고", "제외하고", "제외", "아닌", "아니고", "없는", "없이", "싫어", "싫고", "별로")
# 빼는 말 바로 앞이 이런 말이면 한 단어 더 앞이 진짜 대상이다 ("피폐한 거 말고" → 피폐한)
FILLERS = ("거", "것", "건", "걸", "작품", "애", "쪽", "류", "느낌")
_PARTICLE = re.compile(r"(은|는|이|가|을|를|도|만)$")


def drop_negated(text: str) -> str:
    """원문에서 빼 달라는 말과 그 대상을 지운다. BM25 는 "말고" 를 무시하고 "피폐" 를 찾는 말로 쓰기 때문.
    완벽하지 않은 규칙이고, 조건 추출이 실패했을 때만 쓴다."""
    words = text.split()
    keep = [True] * len(words)
    for i, word in enumerate(words):
        if not any(word.startswith(n) for n in NEGATIONS):
            continue
        keep[i] = False
        j = i - 1
        if j >= 0 and _PARTICLE.sub("", words[j]) in FILLERS:
            keep[j] = False
            j -= 1
        if j >= 0:
            keep[j] = False
    return " ".join(w for w, k in zip(words, keep) if k)


def query_text(state: SearchState) -> str:
    """BM25 에 넣을 말. 조건 추출이 정리한 키워드가 먼저고, 아무 조건도 못 뽑았으면 질문 원문 (빼는 말은 지움)."""
    c = state.conditions
    if c.keywords:
        return " ".join(c.keywords)
    extracted = (c.work_types or c.vague_work_types or c.genres or c.platforms or c.exclude_keywords or c.exclude_work_ids
                 or c.reference_work_ids or c.target_titles or c.reference_titles or c.refers_to_shown)
    return "" if extracted else drop_negated(state.request.question)


def text_clause(text: str) -> dict:
    return {"multi_match": {"query": text, "fields": list(TEXT_FIELDS), "type": "best_fields"}}


# 키워드가 있으면 기준 작품 비슷함은 보조 점수. 안 그러면 예로 든 작품의 설정이 앞서 준 단서(태그)를 덮는다
MLT_BOOST_WITH_KEYWORDS = 0.3


def more_like(work_ids: tuple[int, ...], boost: float = 1.0) -> dict:
    return {"more_like_this": {"fields": list(MLT_FIELDS), "boost": boost,
                               "like": [{"_index": ALIAS, "_id": str(i)} for i in work_ids],
                               "min_term_freq": 1, "min_doc_freq": 2, "max_query_terms": 30}}


def build_query(state: SearchState, size: int) -> dict:
    filters = build_filters(state)
    should: list[dict] = []
    text = query_text(state)
    if text:
        should.append(text_clause(text))
    if state.reference_work_ids:
        should.append(more_like(state.reference_work_ids,
                                MLT_BOOST_WITH_KEYWORDS if state.conditions.keywords else 1.0))
    if state.target_work_ids:
        should.append({"ids": {"values": [str(i) for i in state.target_work_ids], "boost": TARGET_BOOST}})

    if should:
        query = filters.bool_query(should=should)
        # 장르 · 유형 · 플랫폼을 말했으면 그 안의 작품은 다 후보가 될 수 있다. 키워드는 순위만 올리고 거르지 않는다
        # (키워드까지 맞아야 하면 "BL 웹툰 + 초딩공" 처럼 후보가 몇 개만 남는다). 아무 조건이 없으면 키워드가 맞아야 한다
        c = state.conditions
        narrowed = bool(c.genres or c.work_types or c.vague_work_types or c.platforms)
        query["bool"]["minimum_should_match"] = 0 if narrowed else 1
        sort = None
    else:
        query = filters.bool_query(must={"match_all": {}})
        sort = [{"work_id": "desc"}]
    body = {"query": query, "size": size, "_source": list(SOURCE)}
    if sort:
        body["sort"] = sort
    return body


def shown_referent_query(state: SearchState) -> dict | None:
    """ "그 육아물" 처럼 보여 준 작품을 특징으로 가리킬 때, 보여 준 작품 안에서 키워드로 한 작품을 고르는 쿼리."""
    c = state.conditions
    shown = list(dict.fromkeys([*state.request.context.shown_work_ids,
                                *(i for t in state.request.context.turns for i in t.work_ids)]))
    if not c.refers_to_shown or not c.keywords or not shown:
        return None
    return {"query": {"bool": {"must": text_clause(" ".join(c.keywords)),
                               "filter": [{"ids": {"values": [str(i) for i in shown]}}]}},
            "size": 1, "_source": False}


def title_queries(title: str) -> list[dict]:
    """제목 → 작품 찾기. 정확히 → 구절 → 2글자 조각 80% 순으로 시도한다 (오타 · 띄어쓰기 차이까지)."""
    exact = {"bool": {"should": [{"term": {"title.raw": title.lower()}},
                                 {"term": {"nicknames.raw": title.lower()}}]}}
    phrase = {"multi_match": {"query": title, "fields": ["title", "nicknames"], "type": "phrase"}}
    fuzzy = {"multi_match": {"query": title, "fields": ["title.bigram", "nicknames.bigram"],
                             "minimum_should_match": "80%"}}
    return [{"query": q, "size": size, "_source": ["title"]} for q, size in ((exact, 5), (phrase, 5), (fuzzy, 5))]


def same_title(title: str) -> str:
    return "".join(ch for ch in (title or "").lower() if ch.isalnum())


def pick_title_hits(hits: list[dict]) -> list[int]:
    """제목 찾기 결과에서 1등과 제목이 같은 작품(웹툰판 · 웹소설판)만. 비슷하게만 맞은 다른 작품은 버린다."""
    if not hits:
        return []
    top = same_title(hits[0]["_source"].get("title", ""))
    return [int(h["_id"]) for h in hits if same_title(h["_source"].get("title", "")) == top]
