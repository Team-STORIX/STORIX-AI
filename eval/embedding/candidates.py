"""AI-03a 임베딩 모델 후보.

ES kNN 1단계 검색에 넣을 단일 벡터(dense) 모델만 고른다. 상업적 사용이 가능한 라이선스만 넣는다.
점수 참고값은 KURE-v2 모델 카드의 MTEB(kor, v2) 검색 9개 평균 nDCG@10 (저자 자체 비교표, 2026).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    key: str
    name: str  # Hugging Face 모델 이름
    params: str
    dims: int
    license: str
    note: str
    query_prompt: str = ""  # 질문 앞에 붙이는 글
    doc_prompt: str = ""  # 작품 글 앞에 붙이는 글
    query_prompt_name: str | None = None  # 모델 설정(model.prompts)에 있으면 이 이름을 쓰고, 없으면 query_prompt


CANDIDATES: list[Candidate] = [
    Candidate(
        key="bge-m3",
        name="BAAI/bge-m3",
        params="568M",
        dims=1024,
        license="MIT",
        note="기준선. 문서에 적힌 후보. MTEB(kor) 0.7509",
    ),
    Candidate(
        key="kure-v1",
        name="nlpai-lab/KURE-v1",
        params="568M",
        dims=1024,
        license="MIT",
        note="bge-m3 한국어 검색 미세조정. MTEB(kor) 0.7616",
    ),
    Candidate(
        key="arctic-ko",
        name="dragonkue/snowflake-arctic-embed-l-v2.0-ko",
        params="568M",
        dims=1024,
        license="Apache-2.0",
        note="arctic-embed-l-v2.0 한국어 미세조정. 1B 미만 단일 벡터 중 MTEB(kor) 최고 0.7653",
        query_prompt="query: ",
        query_prompt_name="query",
    ),
    Candidate(
        key="qwen3-0.6b",
        name="Qwen/Qwen3-Embedding-0.6B",
        params="596M",
        dims=1024,
        license="Apache-2.0",
        note="다국어 최신 계열. 차원을 줄여 써도 됨(MRL). 질문에 지시문을 붙임",
        query_prompt=(
            "Instruct: Given a Korean reader's request, retrieve web novels or webtoons "
            "whose description matches it\nQuery:"
        ),
    ),
    Candidate(
        key="e5-small",
        name="intfloat/multilingual-e5-small",
        params="118M",
        dims=384,
        license="MIT",
        note="가장 가벼운 기준. 서버 메모리 하한 확인용",
        query_prompt="query: ",
        doc_prompt="passage: ",
    ),
]

# 시간이 남으면 같이 볼 후보 (--models 로 지정)
EXTRA: list[Candidate] = [
    Candidate(
        key="e5-base",
        name="intfloat/multilingual-e5-base",
        params="278M",
        dims=768,
        license="MIT",
        note="중간 크기",
        query_prompt="query: ",
        doc_prompt="passage: ",
    ),
    Candidate(
        key="bge-m3-ko",
        name="dragonkue/BGE-m3-ko",
        params="568M",
        dims=1024,
        license="Apache-2.0",
        note="bge-m3 한국어 미세조정. MTEB(kor) 0.7547",
    ),
]

BY_KEY = {c.key: c for c in CANDIDATES + EXTRA}
